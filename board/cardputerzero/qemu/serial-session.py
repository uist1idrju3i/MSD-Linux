#!/usr/bin/env python3
"""RAM-only credentials and fail-closed serial capture for QEMU tests."""

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import selectors
import socket
import subprocess
import time
import sys


NOTICE = b"Write down this recovery key on paper and keep it outside the SD card.\n"
DISPLAY = re.compile(rb"([A-Z2-7]{4}(?: [A-Z2-7]{4}){7})\r?\n")
PASSWORD_PROMPTS = (b"Set a new password for muromi:", b"Enter the new password again:")
SUDO_PROMPT = b"[msd-sudo] Password: "
ADMIN_COMMANDS = {"data-health": ("/usr/sbin/msd-data-boot", "health"),
                  "powerfail-write": ("/bin/touch", "/data/.msd-powerfail-ro-check"),
                  "root-locked": ("/bin/grep", "-q", "^root:[*]:", "/etc/shadow"),
                  "policy-readonly": ("/usr/bin/awk", 'BEGIN {split("/etc/passwd /etc/group /etc/sudoers /etc/init.d /etc/ssl /usr/lib/rauc",p)} {for(i in p) if($5=="/" || $5==p[i] || index(p[i],$5 "/")==1) if(length($5)>=n[i]) {n[i]=length($5);ro[i]=($6~/(^|,)ro(,|$)/)}} END {bad=0;for(i in p) if(!ro[i]) {print "MSD_POLICY_FAILURE:" p[i];bad=1} exit bad}', "/proc/self/mountinfo"),
                  "no-nopasswd": ("/bin/grep", "-Eq", "NOPASSWD|!authenticate|rootpw|targetpw|runaspw", "/etc/sudoers"),
                  "root-shell": ("/usr/bin/id", "-u"),
                  "identity": ("/usr/bin/id", "-u")}


def require_development_image(image):
    try:
        table = json.loads(subprocess.check_output(
            ["sfdisk", "--json", str(image)], text=True, stderr=subprocess.DEVNULL))["partitiontable"]
        if table["unit"] != "sectors":
            raise ValueError("invalid partition units")
        offset = int(table["partitions"][4]["start"]) * int(table.get("sectorsize", 512))
        if offset <= 0:
            raise ValueError("invalid rootfs offset")
        release = subprocess.check_output(
            ["unsquashfs", "-cat", "-o", str(offset), str(image), "usr/lib/os-release"],
            text=True, stderr=subprocess.DEVNULL)
        if ("VARIANT_ID=dev" not in release.splitlines()
                or re.search(r'^PRETTY_NAME=".*-dev"$', release, re.M) is None):
            raise ValueError("missing development identity")
    except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.CalledProcessError):
        raise ValueError(f"development image required: {image}; build a separate development O=") from None


def legacy_root_login(send, receive):
    """Compatibility for explicitly selected legacy measurement images only."""
    send(b"root")
    receive(b"# ")


def root_dev_login(send, receive):
    send(b"root")
    receive(b"# ")
    send(b"stty -echo")
    receive(b"# ")
    marker = b"MSD_DEV_" + secrets.token_hex(12).encode()
    send(b"if test \"$(id -u)\" = 0 && "
         b"grep -qx VARIANT_ID=dev /usr/lib/os-release && "
         b"grep -q '^PRETTY_NAME=\".*-dev\"$' /usr/lib/os-release; then "
         b"printf '\\n" + marker + b":0:dev\\n'; else printf '\\n" + marker + b":rejected\\n'; fi")
    receive(marker + b":0:dev")


def stream_login(send, receive, mode="legacy-root"):
    if mode == "legacy-root":
        legacy_root_login(send, receive)
    elif mode == "root-dev":
        root_dev_login(send, receive)
    else:
        raise ValueError("stream login requires an explicit root mode")


class PrivacyError(ValueError):
    pass


class Credentials:
    def __init__(self):
        self.pin = secrets.token_hex(12).encode()
        self.password = secrets.token_hex(24).encode()
        self.passwords = [self.password]
        self.pins = [self.pin]
        self.recovery = None

    def replacement_password(self):
        value = secrets.token_hex(24).encode()
        self.passwords.append(value)
        return value

    def replace_pin(self):
        self.pin = secrets.token_hex(12).encode()
        self.pins.append(self.pin)


class Capture:
    def __init__(self, credentials, fresh, limit=8 * 1024 * 1024):
        if type(limit) is not int or limit <= 0:
            raise ValueError("invalid capture limit")
        self.limit = limit
        self.credentials = credentials
        self.fresh = fresh
        self.channels = {name: bytearray() for name in ("serial", "stdout", "stderr")}
        self.display = None
        self.failed = False
        self.diagnostics = []
        self.received = {name: [] for name in self.channels}
        self.password_matches = set()

    def event(self, kind, **fields):
        self.diagnostics.append(dict(kind=kind, monotonic_ns=time.monotonic_ns(), **fields))

    def password_diagnostic(self, channel, text, password):
        start = text.find(password)
        identity = (channel, start, len(password))
        if identity in self.password_matches:
            return
        self.password_matches.add(identity)
        controls = []
        for side, offset, context in (("before", max(0, start - 64), text[max(0, start - 64):start]),
                                      ("after", start + len(password), text[start + len(password):start + len(password) + 64])):
            for match in re.finditer(rb"[\x00-\x1f\x7f-\xff]+", context):
                run = match.group()
                controls.append(dict(side=side, offset=offset + match.start(), length=len(run),
                                     types=sorted(set("CR" if b == 13 else "LF" if b == 10 else
                                                      "ESC" if b == 27 else "DEL" if b == 127 else
                                                      "C0" if b < 32 else "non-ASCII" for b in run))))
        times = [stamp for end, stamp in self.received[channel] if end >= start + len(password)]
        self.event("password_match", channel=channel, start=start, end=start + len(password),
                   received_ns=times[0] if times else None, match="full-byte-string",
                   replacement="[REDACTED]", controls=controls)

    def feed(self, channel, data):
        if len(self.channels[channel]) + len(data) > self.limit:
            self.failed = True
            raise PrivacyError("capture limit exceeded")
        self.channels[channel].extend(data)
        stamp = time.monotonic_ns()
        self.received[channel].append((len(self.channels[channel]), stamp))
        if channel == "serial":
            text = bytes(self.channels[channel])
            previous = len(text) - len(data)
            for match in re.finditer(rb"Password:", text):
                if match.end() > previous:
                    self.event("password_prompt_received", offset=match.start(), received_ns=stamp)
        self.check()

    def check(self, final=False):
        for channel, data in self.channels.items():
            count = bytes(data).replace(b"\r\n", b"\n").count(NOTICE)
            if count and (channel != "serial" or not self.fresh or count != 1):
                self.failed = True
                raise PrivacyError("unexpected recovery display notice")
        serial = bytes(self.channels["serial"])
        normalized = serial.replace(b"\r\n", b"\n")
        if self.fresh and self.display is None and NOTICE in normalized:
            start = serial.index(b"Write down this recovery key")
            start = serial.index(b"\n", start) + 1
            match = DISPLAY.match(serial, start)
            if match:
                if self.credentials.recovery is not None:
                    self.failed = True
                    raise PrivacyError("unexpected recovery display")
                self.credentials.recovery = match[1].replace(b" ", b"")
                self.display = match.span(1)
            elif final:
                self.failed = True
                raise PrivacyError("incomplete recovery display")
        for channel, data in self.channels.items():
            text = bytes(data)
            if channel == "serial" and self.display is not None:
                a, b = self.display
                text = text[:a] + b"[recovery display removed]" + text[b:]
            if any(pin in text for pin in [self.credentials.pin, *self.credentials.pins]):
                self.failed = True
                raise PrivacyError("PIN echo detected")
            if any(password in text for password in [self.credentials.password, *self.credentials.passwords]):
                for password in [self.credentials.password, *self.credentials.passwords]:
                    if password in text:
                        self.password_diagnostic(channel, text, password)
                self.failed = True
                raise PrivacyError("login password disclosure detected")
            key = self.credentials.recovery
            if key:
                groups = [key[i:i + 4] for i in range(0, 32, 4)]
                for form in (key, b" ".join(groups), b"-".join(groups)):
                    if form.lower() in text.lower():
                        self.failed = True
                        raise PrivacyError("recovery disclosure detected")
                if re.search(rb"\s+".join(groups), text, re.I):
                    self.failed = True
                    raise PrivacyError("recovery disclosure detected")

    def render(self, channels=None):
        try:
            self.check(final=True)
        except PrivacyError:
            pass
        if self.failed:
            output = b"harness: secret disclosure or incomplete capture; transcript withheld\n"
            if self.password_matches:
                output += b"password: [REDACTED]\n" + json.dumps(self.diagnostics).encode() + b"\n"
            return output
        output = bytearray()
        for channel in channels or self.channels:
            data = self.channels[channel]
            text = bytes(data)
            if channel == "serial" and self.display is not None:
                a, b = self.display
                text = text[:a] + b"[recovery display removed]" + text[b:]
            output.extend(b"--- " + channel.encode() + b" ---\n" + text + b"\n")
        output.extend(b"harness: secret leakage check passed\n")
        return bytes(output)


class Session:
    def __init__(self, process, address, credentials, fresh, capture_limit=8 * 1024 * 1024,
                 account_setup=False, admin_commands=None):
        self.process = process
        self.address = address
        self.capture = Capture(credentials, fresh, capture_limit)
        self.selector = selectors.DefaultSelector()
        self.connection = None
        self.cursor = 0
        self.auth = 0
        self.fresh = fresh
        self.serial_eof = False
        self.before_authenticate = None
        self.data_auth_done = False
        self.account_setup_done = not account_setup
        self.account_setup = account_setup
        self.account_step = 0
        self.auth_cursor = 0
        self.login_mode = None
        self.recovery_unlock = False
        if admin_commands and ADMIN_COMMANDS.keys() & admin_commands.keys():
            raise ValueError("custom operations cannot replace fixed administration commands")
        self.admin_commands = dict(ADMIN_COMMANDS, **(admin_commands or {}))
        self.selector.register(process.stdout, selectors.EVENT_READ, "stdout")
        self.selector.register(process.stderr, selectors.EVENT_READ, "stderr")

    @property
    def text(self):
        return bytes(self.capture.channels["serial"])

    def send(self, value):
        if self.login_mode == "user":
            raise ValueError("user login exposes only fixed administration operations")
        self._send(value)

    def _send(self, value):
        if self.connection is None:
            raise ValueError("serial not connected")
        if value in [self.capture.credentials.password, *self.capture.credentials.passwords]:
            self.capture.event("password_send", serial_received=len(self.text))
        self.connection.sendall(value + b"\n")

    def authenticate(self):
        prompts = ((b"Set a new PIN (4-64 printable ASCII characters):",
                    b"Enter the new PIN again:",
                    b"Enter the recovery key to check your copy, or an empty line to skip:")
                   if self.fresh else (b"Enter PIN:",))
        values = ((self.capture.credentials.pin, self.capture.credentials.pin,
                   self.capture.credentials.recovery) if self.fresh else (self.capture.credentials.pin,))
        if self.recovery_unlock:
            prompts = (b"Enter PIN:", b"Use the recovery key? Type yes to confirm:", b"Enter recovery key:",
                       b"Set a new PIN (4-64 printable ASCII characters):", b"Enter the new PIN again:")
            values = (b"", b"yes", self.capture.credentials.recovery,
                      self.capture.credentials.pin, self.capture.credentials.pin)
        while self.auth < len(prompts) and prompts[self.auth] in self.text[self.auth_cursor:]:
            self.auth_cursor = self.text.index(prompts[self.auth], self.auth_cursor) + len(prompts[self.auth])
            value = values[self.auth]
            if value is None:
                raise PrivacyError("missing recovery display")
            self.send(value)
            self.auth += 1
        self.data_auth_done = self.auth == len(prompts)
        if self.account_setup and self.data_auth_done and not self.account_setup_done:
            while self.account_step < len(PASSWORD_PROMPTS):
                prompt = PASSWORD_PROMPTS[self.account_step]
                if prompt not in self.text[self.auth_cursor:]:
                    break
                self.auth_cursor = self.text.index(prompt, self.auth_cursor) + len(prompt)
                self.send(self.capture.credentials.password)
                self.account_step += 1
            self.account_setup_done = self.account_step == len(PASSWORD_PROMPTS)

    def login(self, mode, timeout=30, prompt_seen=False, rejected_password=None):
        if mode not in ("root-dev", "user"):
            raise ValueError("invalid login mode")
        if not self.fresh and self.account_step == 0:
            self.account_setup_done = True
        if not self.data_auth_done or not self.account_setup_done:
            raise ValueError("login before credential setup")
        if not prompt_seen:
            self.receive(b"login:", timeout)
        if rejected_password is not None:
            if mode != "user" or rejected_password == self.capture.credentials.password:
                raise ValueError("distinct old password and product user mode required")
            self.send(b"muromi")
            self.receive(b"Password:", timeout)
            self.send(rejected_password)
            self.receive(b"Login incorrect", timeout)
            self.receive(b"login:", timeout)
        if mode == "root-dev":
            root_dev_login(self.send, lambda marker: self.receive(marker, timeout))
            self.login_mode = mode
            return
        self.send(b"muromi")
        self.receive(b"Password:", timeout)
        self.send(self.capture.credentials.password)
        self.receive(b"$ ", timeout)
        self.send(b"stty -echo")
        self.receive(b"$ ", timeout)
        nonce = secrets.token_hex(12).encode()
        marker = b"MSD_LOGIN_" + nonce
        start = len(self.text)
        self.send(b"printf '\\n" + marker + b":%s:%s:%s\\n' \"$(id -u)\" \"$(id -g)\" "
                  b'"$(if grep -qx VARIANT_ID=dev /usr/lib/os-release && '
                  b"grep -q '^PRETTY_NAME=\".*-dev\"$' /usr/lib/os-release; then printf dev; "
                  b'else printf product; fi)"')
        self.receive(marker + b":", timeout)
        self.receive(b"\n", timeout)
        matches = re.findall(rb"(?:^|\n)" + marker + rb":(\d+):(\d+):(dev|product)\r?\n", self.text[start:])
        if len(matches) != 1 or matches[0][:2] != (b"1000", b"1000"):
            raise ValueError("login identity mismatch")
        self.login_mode = mode

    def change_password(self, timeout=30):
        if self.login_mode != "user":
            raise ValueError("product user login required")
        credentials = self.capture.credentials
        replacement = credentials.replacement_password()
        marker = b"MSD_PASSWD_" + secrets.token_hex(12).encode()
        start = len(self.text)
        self._send(b"/usr/bin/passwd; printf '\\n" + marker + b":%s\\n' \"$?\"")
        self.receive(b"Current password /", timeout)
        self._send(credentials.password)
        self.receive(b"Set a new password for muromi /", timeout)
        self._send(replacement)
        self.receive(b"Enter the new password again /", timeout)
        self._send(replacement)
        self.receive(b"Password saved /", timeout)
        self.receive(marker + b":", timeout)
        self.receive(b"\n", timeout)
        if re.findall(rb"(?:^|\n)" + marker + rb":(\d+)\r?\n", self.text[start:]) != [b"0"]:
            raise ValueError("password change failed")
        credentials.password = replacement

    def admin(self, operation, timeout=30):
        if self.login_mode != "user" or operation not in self.admin_commands:
            raise ValueError("unavailable product administration operation")
        nonce = secrets.token_hex(12).encode()
        marker = b"MSD_SUDO_" + nonce
        start = len(self.text)
        command = shlex.join(self.admin_commands[operation]).encode()
        options = b" -i" if operation == "root-shell" else b""
        redirect = b" 2>/dev/null" if operation == "powerfail-write" else b""
        self._send(b"sudo -k -p '" + SUDO_PROMPT + b"'" + options + b" -- " + command +
                  redirect + b"; printf '\\n" + marker + b":%s\\n' \"$?\"")
        self.receive(SUDO_PROMPT, timeout)
        self._send(self.capture.credentials.password)
        self.receive(marker + b":", timeout)
        self.receive(b"\n", timeout)
        statuses = re.findall(rb"(?:^|\n)" + marker + rb":(\d+)\r?\n", self.text[start:])
        if statuses != ([b"1"] if operation in ("powerfail-write", "no-nopasswd") else [b"0"]):
            raise ValueError("sudo administration failed")
        return self.text[start:]

    def upload_fixture(self, path, content, mode="700", timeout=120):
        destination = shlex.quote(path)
        checksum = shlex.quote(f"{hashlib.sha256(content).hexdigest()}  {path}")
        payload = base64.encodebytes(content).decode("ascii")
        script = (f"set -eu\nbase64 -d > {destination} <<'MSD_FIXTURE_EOF'\n"
                  f"{payload}MSD_FIXTURE_EOF\n"
                  f"printf '%s\\n' {checksum} | sha256sum -c -\n"
                  f"chmod {shlex.quote(mode)} {destination}")
        operation = "upload-fixture"
        self.admin_commands[operation] = ("/bin/sh", "-c", script)
        try:
            self.admin(operation, timeout)
        finally:
            del self.admin_commands[operation]

    def require_sudo_password(self, timeout=30):
        if self.login_mode != "user":
            raise ValueError("product user login required")
        marker = b"MSD_NOPASS_" + secrets.token_hex(12).encode()
        start = len(self.text)
        self._send(b"sudo -k -n -- /usr/bin/id -u >/dev/null 2>&1; "
                   b"printf '\\n" + marker + b":%s\\n' \"$?\"")
        self.receive(marker + b":", timeout)
        self.receive(b"\n", timeout)
        statuses = re.findall(rb"(?:^|\n)" + marker + rb":(\d+)\r?\n", self.text[start:])
        if statuses != [b"1"]:
            raise ValueError("sudo accepted without password or probe failed")

    def verify_busybox_auth(self, timeout=30):
        if self.login_mode != "user":
            raise ValueError("product user login required")
        start = len(self.text)
        marker = b"MSD_APPLET_" + secrets.token_hex(12).encode()
        self._send(b'mode=$(/bin/busybox stat -c %a /bin/busybox); su_rc=; passwd_rc=; '
                   b'if [ "$mode" = 755 ]; then /bin/busybox su root -c /usr/bin/id </dev/null; su_rc=$?; '
                   b'/bin/busybox passwd </dev/null; passwd_rc=$?; fi; '
                   b"printf '\\n" + marker + b":%s:%s:%s\\n' \"$mode\" \"$su_rc\" \"$passwd_rc\"")
        self.receive(marker + b":", timeout)
        self.receive(b"\n", timeout)
        text = self.text[start:]
        results = re.findall(rb"(?:^|\n)" + marker + rb":([^\r\n]*)\r?\n", text)
        if results != [b"755:1:1"] or text.count(b"must be suid to work properly") != 2:
            raise ValueError("BusyBox permissions or unprivileged applet rejection failed")

    def pump(self, timeout=0.05):
        if self.connection is None and self.address.exists():
            connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                connection.connect(str(self.address))
            except (ConnectionRefusedError, FileNotFoundError):
                connection.close()
            else:
                self.connection = connection
                self.selector.register(connection, selectors.EVENT_READ, "serial")
        for key, _ in self.selector.select(timeout):
            chunk = os.read(key.fileobj.fileno(), 65536)
            if not chunk:
                self.selector.unregister(key.fileobj)
                if key.data == "serial":
                    self.serial_eof = True
                continue
            self.capture.feed(key.data, chunk)
        if self.before_authenticate is not None:
            self.before_authenticate(self)
        self.authenticate()

    def receive(self, marker, timeout):
        deadline = time.monotonic() + timeout
        while marker not in self.text[self.cursor:]:
            if time.monotonic() >= deadline:
                raise TimeoutError("guest response deadline exceeded")
            self.pump()
            if self.process.poll() is not None:
                raise ValueError("QEMU exited before guest response")
        self.cursor = self.text.index(marker, self.cursor) + len(marker)
        if marker == b"Password:":
            self.capture.event("password_prompt_consumed", offset=self.cursor - len(marker))

    def drain(self):
        while self.selector.select(0):
            self.pump(0)

    def save(self, path, channels=None, exclusive=False):
        with path.with_suffix(path.suffix + ".diagnostic.json").open("x" if exclusive else "w") as diagnostic:
            json.dump(self.capture.diagnostics, diagnostic, indent=2)
            diagnostic.write("\n")
        with path.open("xb" if exclusive else "wb") as stream:
            stream.write(self.capture.render(channels))
        if self.capture.failed:
            raise PrivacyError("transcript withheld")

    def close(self):
        self.selector.close()
        if self.connection is not None:
            self.connection.close()
        self.process.stdout.close()
        self.process.stderr.close()


def main():
    if len(sys.argv) != 4 or sys.argv[1] != "legacy-root-fd":
        raise SystemExit("Only the PR1 legacy-root-fd compatibility adapter is available")
    descriptor = int(sys.argv[2])
    transcript = Path(sys.argv[3])
    start = transcript.stat().st_size

    def receive(marker):
        deadline = time.monotonic() + 30
        while marker not in transcript.read_bytes()[start:]:
            if time.monotonic() >= deadline:
                raise TimeoutError("legacy root login timed out")
            time.sleep(0.05)

    legacy_root_login(lambda value: os.write(descriptor, value + b"\r"), receive)


if __name__ == "__main__":
    main()
