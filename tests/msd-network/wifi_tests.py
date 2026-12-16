import fcntl
import hashlib
import os
from pathlib import Path
import pty
import select
import shutil
import signal
import socket
import struct
import subprocess
import tempfile
import termios
import threading
import time
import unittest


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


class Firewall:
    def __init__(self, path):
        path.parent.mkdir(mode=0o700)
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.socket.bind(str(path))
        self.socket.listen()
        self.socket.settimeout(0.1)
        self.running = True
        self.mode = "allow"
        self.requests = []
        self.wired = False
        self.generation = 17
        self.policy_delay = 0
        self.wire_on_connect = False
        self.policy_invalid = False
        self.thread = threading.Thread(target=self.loop)
        self.thread.start()

    def loop(self):
        while self.running:
            try:
                client, _ = self.socket.accept()
            except socket.timeout:
                continue
            with client:
                data = client.recv(64)
                if len(data) != 16:
                    continue
                operation, index, generation = struct.unpack("=IIQ", data)
                if operation == 6:
                    if self.policy_invalid:
                        continue
                    delay, self.policy_delay = self.policy_delay, 0
                    time.sleep(delay)
                    client.sendall(struct.pack("=IIQ", 7, 1 if self.wired else 0, 0))
                    continue
                self.requests.append((operation, index, generation))
                if operation == 2 and self.wire_on_connect:
                    self.wired = True
                    self.generation += 1
                reply = struct.pack("=IIQ", 5 if self.mode == "deny" else 4,
                                    index, generation + (self.mode == "stale"))
                if self.mode == "short":
                    reply = reply[:8]
                client.sendall(reply)

    def close(self):
        self.running = False
        self.thread.join(timeout=3)
        self.socket.close()


class Supplicant:
    def __init__(self, path):
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.socket.bind(str(path))
        path.chmod(0o770)
        self.socket.settimeout(0.1)
        self.commands = []
        self.monitors = []
        self.networks = {}
        self.current = -1
        self.next_id = 0
        self.state = "DISCONNECTED"
        self.mode = "ready"
        self.fail = ""
        self.running = True
        self.thread = threading.Thread(target=self.loop)
        self.thread.start()

    def close(self):
        self.running = False
        self.thread.join(timeout=3)
        self.socket.close()

    def send(self, text, target):
        try:
            self.socket.sendto(text.encode(), target)
        except (FileNotFoundError, ConnectionRefusedError, OSError):
            pass

    def event(self, text):
        for target in list(self.monitors):
            self.send("<3>" + text, target)

    def connect(self, network):
        time.sleep(0.03)
        if self.current != network:
            return
        self.event(f"CTRL-EVENT-SCAN-RESULTS id={network + 41}")
        if self.mode == "duplicates":
            self.event(f"CTRL-EVENT-SCAN-RESULTS id={network + 41}")
        if self.mode in ("missing", "nonpmf"):
            return
        if self.mode == "connected-first":
            self.state = "COMPLETED"
            self.event(f"CTRL-EVENT-CONNECTED - completed [id={network}]")
            self.event("SME: Trying to authenticate with 02:00:00:00:01:00")
            return
        self.state = "AUTHENTICATING"
        self.event("SME: Trying to authenticate with 02:00:00:00:01:00")
        if self.mode == "duplicates":
            self.event("SME: Trying to authenticate with 02:00:00:00:01:00")
        time.sleep(0.03)
        if self.current != network:
            return
        if self.mode == "reject":
            self.state = "DISCONNECTED"
            self.event("CTRL-EVENT-AUTH-REJECT bssid=02:00:00:00:01:00")
        elif self.mode == "wrong":
            self.event(f'CTRL-EVENT-SSID-TEMP-DISABLED id={network} ssid="fixture" reason=WRONG_KEY')
        else:
            self.state = "COMPLETED"
            self.event(f"CTRL-EVENT-CONNECTED - completed [id={network}]")
            if self.mode == "duplicates":
                self.event(f"CTRL-EVENT-CONNECTED - completed [id={network}]")

    def loop(self):
        while self.running:
            try:
                data, sender = self.socket.recvfrom(8192)
            except socket.timeout:
                continue
            except OSError:
                break
            command = data.decode()
            self.commands.append(command)
            words = command.split(" ", 3)
            reply = "OK\n"
            if self.fail and self.fail in command:
                reply = "FAIL\n"
            elif command == "ATTACH":
                self.monitors.append(sender)
            elif command == "ADD_NETWORK":
                network = self.next_id
                self.next_id += 1
                self.networks[network] = {}
                reply = f"{network}\n"
            elif words[0] == "SET_NETWORK":
                self.networks[int(words[1])][words[2]] = words[3]
            elif words[0] == "REMOVE_NETWORK":
                if words[1] == "all":
                    self.networks.clear()
                else:
                    self.networks.pop(int(words[1]), None)
            elif words[0] == "DISABLE_NETWORK":
                self.state = "DISCONNECTED"
                self.current = -1
            elif words[0] == "SELECT_NETWORK":
                self.current = int(words[1])
                self.send(reply, sender)
                threading.Thread(target=self.connect, args=(self.current,), daemon=True).start()
                continue
            elif command == "STATUS":
                identity = f"id={self.current}\n" if self.state == "COMPLETED" else ""
                reply = (f"bssid=02:00:00:00:01:00\n{identity}wpa_state={self.state}\n"
                         "pairwise_cipher=CCMP\nkey_mgmt=WPA2-PSK\npmf=2\n")
                if self.mode == "disconnected-status" and self.state == "COMPLETED":
                    self.state = "DISCONNECTED"
            elif words[0] == "GET_NETWORK" and words[2] == "disabled":
                reply = "0" if int(words[1]) == self.current else "1"
            elif command == "BSS FIRST":
                if self.mode == "missing":
                    reply = ""
                else:
                    ssid = bytes.fromhex(self.networks[self.current]["ssid"])
                    ies = bytes([0, len(ssid)]) + ssid
                    if self.mode != "nonpmf":
                        rsn = bytes.fromhex("0100000fac040100000fac040100000fac028000")
                        ies += bytes([48, len(rsn)]) + rsn
                    reply = "id=0\nie=" + ies.hex() + "\n"
            elif command.startswith("BSS NEXT-"):
                reply = ""
            self.send(reply, sender)


class WiFi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="wf-", dir="/dev/shm")
        cls.root = Path(cls.temporary.name)
        cls.runtime = cls.root / "run"
        cls.build = Path(tempfile.mkdtemp(prefix="wifi-build-"))
        cls.binary = cls.build / "msd-wifi"
        cls.fault = cls.build / "fault.so"
        cls.storage = tempfile.TemporaryDirectory(prefix="wifi-data-", dir="/run")
        cls.data = Path(cls.storage.name) / "data"
        options = ["cc", "-Wall", "-Wextra", "-Werror", "-O2", f'-DWIFI_RUN="{cls.runtime}"',
                   f'-DWIFI_DATA="{cls.data}"',
                   "-DWIFI_UID=0", "-DWIFI_SECOND=20", "-DWIFI_INPUT_TIMEOUT=800",
                   ]
        subprocess.run(options + [str(ROOT / "package/msd-network/wifi.c"), "-lcrypto", "-o", cls.binary], check=True)
        cls.unit = cls.build / "unit"
        subprocess.run(options + [str(HERE / "wifi-test.c"), "-lcrypto", "-o", cls.unit], check=True)
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC", str(HERE / "wifi-fault.c"),
                        "-ldl", "-o", cls.fault], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()
        cls.storage.cleanup()
        shutil.rmtree(cls.build)

    def setUp(self):
        (self.data / "etc").mkdir(parents=True, mode=0o700)
        self.runtime.mkdir()
        (self.runtime / "wifi/ctrl").mkdir(parents=True, mode=0o700)
        self.supplicant = Supplicant(self.runtime / "wifi/ctrl/wlan0")
        self.firewall = Firewall(self.runtime / "guard/control")
        self.processes = []

    def tearDown(self):
        for process, master in self.processes:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=4)
            os.close(master)
        path = self.runtime / "admin/control"
        if path.exists():
            with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
                try:
                    client.connect(str(path))
                    pid, _, _ = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                    os.kill(pid, signal.SIGTERM)
                except (ConnectionRefusedError, ProcessLookupError):
                    pass
            deadline = time.monotonic() + 4
            while path.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertFalse(path.exists(), "manager did not stop")
        self.supplicant.close()
        self.firewall.close()
        shutil.rmtree(self.runtime)
        shutil.rmtree(self.data)

    def environment(self, fault="ready"):
        return dict(os.environ, LD_PRELOAD=str(self.fault), MSD_WIFI_FAULT=fault)

    def command(self, command, fault="ready"):
        return subprocess.run([self.binary, command], env=self.environment(fault), capture_output=True, timeout=10)

    def spawn(self, fault="ready", operation="connect"):
        master, slave = pty.openpty()
        def session():
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
        arguments = operation if isinstance(operation, list) else [operation]
        process = subprocess.Popen([self.binary] + arguments, stdin=slave, stdout=slave, stderr=slave,
                                   preexec_fn=session, env=self.environment(fault), close_fds=True)
        os.close(slave)
        self.processes.append((process, master))
        return process, master

    def receive(self, process, master, marker=None, timeout=10):
        result = b""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if marker and marker in result:
                break
            readable, _, _ = select.select([master], [], [], 0.05)
            if readable:
                try:
                    data = os.read(master, 65536)
                except OSError:
                    break
                if not data:
                    break
                result += data
            elif process.poll() is not None:
                break
        if marker:
            self.assertIn(marker, result)
        return result

    def credentials(self, fault="ready", ssid=b'fixture"ssid', password=b'fixture"password'):
        process, master = self.spawn(fault)
        text = self.receive(process, master, b"SSID / ")
        self.assertFalse(termios.tcgetattr(master)[3] & termios.ECHO)
        os.write(master, ssid + b"\n")
        text += self.receive(process, master, b"Password / ")
        self.assertFalse(termios.tcgetattr(master)[3] & termios.ECHO)
        os.write(master, password + b"\n")
        text += self.receive(process, master)
        process.wait(timeout=5)
        self.assertNotIn(password, text)
        self.assertNotIn(ssid, text)
        self.assertTrue(termios.tcgetattr(master)[3] & termios.ECHO)
        return process, text

    def test_native_state_address_and_hardening(self):
        result = subprocess.run([self.unit], check=True, capture_output=True)
        self.assertIn(b"WIFI_NATIVE_STATE_ADDRESS_SECRETS=PASS", result.stdout)

    def saved_path(self):
        return self.data / "etc/msd-network/profile"

    def confirm_storage(self, operation, answer=b"y"):
        process, master = self.spawn(operation=operation)
        text = self.receive(process, master, b"Confirm [y/N]")
        os.write(master, answer + b"\n")
        text += self.receive(process, master)
        process.wait(timeout=5)
        self.assertNotIn(b'fixture"password', text)
        return process.returncode, text

    def test_save_confirmation_replace_and_generation_race(self):
        self.assertEqual(self.credentials()[0].returncode, 0)
        self.assertFalse(self.saved_path().exists())
        result, text = self.confirm_storage("save", b"")
        self.assertNotEqual(result, 0)
        self.assertFalse(self.saved_path().parent.exists())
        result, text = self.confirm_storage("save")
        self.assertEqual(result, 0, text)
        self.assertIn(b"filesystem synchronized", text)
        previous = self.saved_path().read_bytes()
        self.assertIn(b'fixture"password', previous)
        result, text = self.confirm_storage("save")
        self.assertEqual(result, 0, text)
        self.assertIn(b"will be replaced", text)
        self.assertEqual(previous, self.saved_path().read_bytes())
        process, master = self.spawn(operation="save")
        self.receive(process, master, b"Confirm [y/N]")
        self.command("disconnect")
        os.write(master, b"y\n")
        text = self.receive(process, master)
        process.wait(timeout=5)
        self.assertNotEqual(process.returncode, 0)
        self.assertIn(b"Profile changed", text)
        self.assertEqual(previous, self.saved_path().read_bytes())

    def test_forget_saved_rejects_replacement_during_confirmation(self):
        self.assertEqual(self.credentials()[0].returncode, 0)
        self.assertEqual(self.confirm_storage("save")[0], 0)
        process, master = self.spawn(operation=["forget", "--saved"])
        self.receive(process, master, b"Confirm [y/N]")
        self.assertEqual(self.credentials(password=b"replacement-secret")[0].returncode, 0)
        self.assertEqual(self.confirm_storage("save")[0], 0)
        replacement = self.saved_path().read_bytes()
        os.write(master, b"y\n")
        text = self.receive(process, master)
        process.wait(timeout=5)
        self.assertNotEqual(process.returncode, 0)
        self.assertIn(b"Profile changed", text)
        self.assertEqual(self.saved_path().read_bytes(), replacement)
        self.assertIn(b"RAM profile: absent", self.command("status").stdout)

    def test_failed_storage_reports_live_ram_profile(self):
        self.assertEqual(self.credentials()[0].returncode, 0)
        self.assertEqual(self.confirm_storage("save")[0], 0)
        for operation, present in (("save", True), (["forget", "--saved"], False)):
            process, master = self.spawn(operation=operation)
            self.receive(process, master, b"Confirm [y/N]")
            self.saved_path().parent.chmod(0o755)
            os.write(master, b"y\n")
            text = self.receive(process, master)
            process.wait(timeout=5)
            self.assertNotEqual(process.returncode, 0)
            self.assertIn(b"Storage failed /", text)
            marker = b"RAM profile: present" if present else b"RAM profile: absent"
            self.assertIn(marker, text)
            self.assertIn(marker, self.command("status").stdout)
            self.assertTrue(self.saved_path().exists())
            self.saved_path().parent.chmod(0o700)

    def test_forget_saved_cancel_still_erases_ram_then_delete(self):
        self.assertEqual(self.credentials()[0].returncode, 0)
        self.assertEqual(self.confirm_storage("save")[0], 0)
        previous = self.saved_path().read_bytes()
        result, text = self.confirm_storage(["forget", "--saved"], b"n")
        self.assertNotEqual(result, 0)
        self.assertIn(b"LUKS2", text)
        self.assertIn(b"RAM profile: absent", self.command("status").stdout)
        self.assertEqual(previous, self.saved_path().read_bytes())
        result, text = self.confirm_storage(["forget", "--saved"])
        self.assertEqual(result, 0, text)
        self.assertFalse(self.saved_path().exists())

    def test_restore_without_policy_change_connects_and_remains_once_only(self):
        path = self.saved_path()
        path.parent.mkdir(mode=0o700)
        path.write_bytes(b"MSDWIFI\x01" + bytes((4, 12)) + b"test".ljust(32, b"\0") +
                         b"test-secret!".ljust(64, b"\0"))
        path.chmod(0o600)
        self.assertEqual(self.command("restore").returncode, 0)
        self.await_status(b"Ready /")
        self.assertTrue(self.firewall.requests)
        self.command("disconnect")
        count = len(self.firewall.requests)
        self.command("restore")
        self.assertIn(b"RAM profile: absent", self.command("status").stdout)
        self.assertEqual(len(self.firewall.requests), count)

    def test_restore_once_while_wired_ready_and_disconnect(self):
        path = self.saved_path()
        path.parent.mkdir(mode=0o700)
        path.write_bytes(b"MSDWIFI\x01" + bytes((4, 12)) + b"test".ljust(32, b"\0") +
                         b"test-secret!".ljust(64, b"\0"))
        path.chmod(0o600)
        self.wired(True)
        self.assertEqual(self.command("restore").returncode, 0)
        self.await_status(b"RAM profile: present")
        text = self.await_status(b"Ready /")
        self.assertIn(b"Wired ready /", text)
        self.assertTrue(self.firewall.requests)
        self.command("disconnect")
        count = len(self.firewall.requests)
        self.command("restore")
        self.wired(True)
        self.wired(False)
        self.await_status(b"RAM profile: absent")
        self.assertEqual(len(self.firewall.requests), count)

    def assert_manual_stop_before_restore(self, operation, manager_started=False):
        path = self.saved_path()
        path.parent.mkdir(mode=0o700)
        saved = (b"MSDWIFI\x01" + bytes((4, 12)) + b"test".ljust(32, b"\0") +
                 b"test-secret!".ljust(64, b"\0"))
        path.write_bytes(saved)
        path.chmod(0o600)
        if manager_started:
            self.assertEqual(self.credentials()[0].returncode, 0)
        self.firewall.policy_invalid = True
        self.assertEqual(self.command(operation).returncode, 0)
        self.assertEqual((self.runtime / "admin/loaded").stat().st_mode & 0o777, 0o600)
        self.assertIn(b"RAM profile: absent", self.command("status").stdout)
        count = len(self.firewall.requests)
        self.firewall.policy_invalid = False
        control = self.runtime / "admin/control"
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
            client.connect(str(control))
            pid, _, _ = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            os.kill(pid, signal.SIGTERM)
        deadline = time.monotonic() + 4
        while control.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertFalse(control.exists())
        self.assertEqual(self.command("restore").returncode, 0)
        self.assertIn(b"RAM profile: absent", self.command("status").stdout)
        self.assertEqual(len(self.firewall.requests), count)
        self.assertEqual(path.read_bytes(), saved)

    def test_disconnect_before_manager_start_suppresses_restore(self):
        self.assert_manual_stop_before_restore("disconnect")

    def test_forget_before_manager_start_suppresses_restore(self):
        self.assert_manual_stop_before_restore("forget")

    def test_disconnect_before_first_restore_suppresses_restore(self):
        self.assert_manual_stop_before_restore("disconnect", manager_started=True)

    def test_forget_before_first_restore_suppresses_restore(self):
        self.assert_manual_stop_before_restore("forget", manager_started=True)

    def test_invalid_saved_profile_offline_without_cleanup(self):
        path = self.saved_path()
        path.parent.mkdir(mode=0o700)
        path.write_bytes(b"invalid")
        path.chmod(0o600)
        temporary = path.with_name("profile.tmp")
        temporary.write_bytes(b"unfinished")
        self.assertNotEqual(self.command("restore").returncode, 0)
        self.assertIn(b"RAM profile: absent", self.command("status").stdout)
        self.assertFalse(self.firewall.requests)
        self.assertEqual(temporary.read_bytes(), b"unfinished")

    def wired(self, value):
        self.firewall.wired = value
        self.firewall.generation += 1

    def await_status(self, marker):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            output = self.command("status").stdout
            if marker in output:
                return output
            time.sleep(0.02)
        self.fail(f"status did not contain {marker!r}")

    def test_wired_connect_retry_and_link_changes_preserve_ready_connection(self):
        process, _ = self.credentials()
        self.assertEqual(process.returncode, 0)
        self.wired(True)
        text = self.await_status(b"Wired ready /")
        self.assertIn("有線がready".encode(), text)
        self.assertIn(b"Ready /", text)
        self.assertIn(b"RAM profile: present", text)
        process, text = self.credentials(password=b"replacement-secret")
        self.assertEqual(process.returncode, 0)
        self.assertEqual(self.command("retry").returncode, 0)
        network = max(self.supplicant.networks)
        expected = hashlib.pbkdf2_hmac("sha1", b"replacement-secret", b'fixture"ssid', 4096, dklen=32).hex()
        self.assertEqual(self.supplicant.networks[network]["psk"], expected)
        before = len(self.supplicant.commands)
        self.wired(False)
        text = self.await_status(b"Wired not ready /")
        self.assertIn("有線はreadyではありません".encode(), text)
        self.assertIn(b"Ready /", text)
        self.assertEqual(len(self.supplicant.commands), before)

    def test_manual_disconnect_and_forget_disable_automatic_restore(self):
        for operation in ("disconnect", "forget"):
            with self.subTest(operation=operation):
                process, _ = self.credentials()
                self.assertEqual(process.returncode, 0)
                self.wired(True)
                self.await_status(b"Wired ready /")
                self.assertEqual(self.command(operation).returncode, 0)
                self.assertFalse(self.supplicant.networks)
                before = len(self.supplicant.commands)
                self.wired(False)
                self.await_status(b"Offline /")
                time.sleep(0.15)
                self.assertEqual(len(self.supplicant.commands), before)

    def test_wired_becoming_ready_at_connect_gate_does_not_block_connect(self):
        process, _ = self.credentials()
        self.assertEqual(process.returncode, 0)
        self.firewall.wire_on_connect = True
        process, _ = self.credentials(password=b"replacement-secret")
        self.assertEqual(process.returncode, 0)
        text = self.await_status(b"Wired ready /")
        self.assertIn(b"Ready /", text)
        self.firewall.wire_on_connect = False
        self.wired(False)
        self.assertEqual(self.command("retry").returncode, 0)
        expected = hashlib.pbkdf2_hmac("sha1", b"replacement-secret", b'fixture"ssid', 4096, dklen=32).hex()
        self.assertEqual(self.supplicant.networks[max(self.supplicant.networks)]["psk"], expected)

    def test_connect_does_not_depend_on_wired_status_query(self):
        self.firewall.policy_invalid = True
        process, _ = self.credentials()
        self.assertEqual(process.returncode, 0)
        status = self.command("status")
        self.assertIn(b"Wired status unavailable /", status.stdout)
        self.assertIn(b"Control unavailable /", status.stdout)
        self.firewall.policy_invalid = False
        self.assertIn(b"Ready /", self.command("status").stdout)

    def prepare_restore_without_control(self):
        self.prepare_saved_profile()
        self.supplicant.close()
        (self.runtime / "wifi/ctrl/wlan0").unlink()
        self.assertEqual(self.command("restore").returncode, 0)
        self.await_status(b"Restoring Wi-Fi /")

    def prepare_saved_profile(self):
        path = self.saved_path()
        path.parent.mkdir(mode=0o700)
        path.write_bytes(b"MSDWIFI\x01" + bytes((4, 12)) + b"test".ljust(32, b"\0") +
                         b"test-secret!".ljust(64, b"\0"))
        path.chmod(0o600)

    def test_restore_waits_for_restarted_control_within_overall_deadline(self):
        self.prepare_restore_without_control()
        path = self.runtime / "wifi/ctrl/wlan0"
        time.sleep(5.1)
        self.supplicant = Supplicant(path)
        self.await_status(b"Ready /")

    def test_restore_missing_control_expires_without_extending_overall_deadline(self):
        self.prepare_restore_without_control()
        time.sleep(6.2)
        text = self.await_status(b"Control unavailable /")
        self.assertIn(b"Use retry to reconnect.", text)
        self.assertIn(b"RAM profile: present", text)

    def test_restore_failure_reports_reason_and_manual_retry(self):
        self.prepare_saved_profile()
        self.wired(True)
        self.firewall.mode = "deny"
        self.command("restore")
        text = self.await_status(b"Control unavailable /")
        self.assertIn(b"Use retry to reconnect.", text)

    def test_ready_permissions_encoding_retry_disconnect_forget(self):
        process, text = self.credentials()
        self.assertEqual(process.returncode, 0)
        self.assertIn(b"Ready / ", text)
        self.assertIn(b"IPv4: available", text)
        self.assertIn(b"IPv6: unavailable", text)
        self.assertEqual((self.runtime / "admin").stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.runtime / "admin/control").stat().st_mode & 0o777, 0o600)
        settings = next(iter(self.supplicant.networks.values()))
        self.assertTrue(settings["ssid"] == b'fixture"ssid'.hex(), "SSID not hex encoded")
        self.assertTrue(settings["sae_password"] == b'fixture"password'.hex(), "SAE not hex encoded")
        expected = hashlib.pbkdf2_hmac("sha1", b'fixture"password', b'fixture"ssid', 4096, dklen=32).hex()
        self.assertTrue(settings["psk"] == expected, "incorrect derived PSK")
        self.assertEqual(settings["key_mgmt"], "SAE WPA-PSK")
        self.assertFalse(any("SAVE_CONFIG" in value or "\n" in value for value in self.supplicant.commands))
        self.assertEqual(self.command("disconnect").returncode, 0)
        self.assertIn(b"Offline /", self.command("status").stdout)
        self.assertIn(b"RAM profile: absent", self.command("status").stdout)
        self.assertNotEqual(self.command("retry").returncode, 0)
        process, _ = self.credentials()
        self.assertEqual(process.returncode, 0)
        self.assertEqual(self.command("forget").returncode, 0)
        self.assertFalse(self.supplicant.networks)
        self.assertIn(b"RAM profile: absent", self.command("status").stdout)
        self.assertNotEqual(self.command("retry").returncode, 0)

    def test_failure_categories_and_retry_budget(self):
        for mode, fault, message in (("missing", "none", b"AP not found /"),
                                     ("wrong", "none", b"Authentication failed /"),
                                     ("reject", "none", b"Authentication failed /"),
                                     ("nonpmf", "none", b"PMF required /"),
                                     ("noaddr", "none", b"Address acquisition failed /")):
            with self.subTest(mode=mode):
                self.supplicant.mode = mode
                before = sum(value.startswith("SELECT_NETWORK") for value in self.supplicant.commands)
                process, text = self.credentials(fault=fault)
                self.assertNotEqual(process.returncode, 0)
                self.assertIn(message, text)
                after = sum(value.startswith("SELECT_NETWORK") for value in self.supplicant.commands)
                self.assertEqual(after - before, 3)
                self.assertIn(b"Offline use remains available", text)
                self.assertLess(len(text), 100000)

    def test_event_permutations_and_duplicates(self):
        for mode in ("connected-first", "duplicates"):
            with self.subTest(mode=mode):
                self.supplicant.mode = mode
                process, text = self.credentials()
                self.assertEqual(process.returncode, 0)
                self.assertIn(b"Ready / ", text)
                self.assertEqual(self.command("forget").returncode, 0)

    def test_retained_address_without_connected_link_is_not_ready(self):
        self.supplicant.mode = "disconnected-status"
        process, text = self.credentials()
        self.assertNotEqual(process.returncode, 0)
        self.assertNotIn(b"Ready /", text)
        self.assertIn(b"Connection timed out /", text)
        self.assertEqual(sum(c.startswith("SELECT_NETWORK") for c in self.supplicant.commands), 3)

    def test_retained_address_with_new_connected_link_is_not_ready(self):
        process, text = self.credentials(fault="retained")
        self.assertNotEqual(process.returncode, 0)
        self.assertNotIn(b"Ready /", text)
        self.assertIn(b"Address acquisition failed /", text)
        self.assertEqual(sum(c.startswith("SELECT_NETWORK") for c in self.supplicant.commands), 3)

    def test_address_notification_before_link_is_not_ready(self):
        process, text = self.credentials(fault="prelink")
        self.assertEqual((self.runtime / "admin/control.bind-mode").read_text(), "600\n")
        self.assertNotEqual(process.returncode, 0)
        self.assertNotIn(b"Ready /", text)
        self.assertIn(b"Address acquisition failed /", text)

    def test_address_acquired_before_connected_event_processing_is_ready(self):
        process, text = self.credentials(fault="early")
        self.assertEqual(process.returncode, 0)
        self.assertIn(b"Ready /", text)

    def test_firewall_connect_retry_and_invalid_replies(self):
        process, _ = self.credentials()
        self.assertEqual(process.returncode, 0)
        self.assertEqual(self.command("retry").returncode, 0)
        self.assertEqual([r[0] for r in self.firewall.requests], [2, 3])
        self.assertTrue(all(index == 1 and generation > 0 for _, index, generation in self.firewall.requests))
        self.assertGreater(self.firewall.requests[1][2], self.firewall.requests[0][2])
        for mode in ("deny", "stale", "short"):
            with self.subTest(mode=mode):
                self.firewall.mode = mode
                previous = sum(c.startswith("SELECT_NETWORK") for c in self.supplicant.commands)
                self.assertNotEqual(self.command("retry").returncode, 0)
                self.assertEqual(sum(c.startswith("SELECT_NETWORK") for c in self.supplicant.commands), previous)
        (self.runtime / "guard/control").unlink()
        self.assertNotEqual(self.command("retry").returncode, 0)

    def test_clear_requests_erase_profile_with_invalid_policy(self):
        for operation in ("forget", "disconnect"):
            with self.subTest(operation=operation):
                self.firewall.policy_invalid = False
                process, _ = self.credentials()
                self.assertEqual(process.returncode, 0)
                self.firewall.policy_invalid = True
                result = self.command(operation)
                self.assertEqual(result.returncode, 0)
                self.assertIn(b"RAM profile: absent", result.stdout)
                self.firewall.policy_invalid = False
                self.assertNotEqual(self.command("retry").returncode, 0)

    def test_forget_erases_profile_without_monitor_socket(self):
        process, _ = self.credentials()
        self.assertEqual(process.returncode, 0)
        (self.runtime / "guard/control").unlink()
        result = self.command("forget")
        self.assertEqual(result.returncode, 0)
        self.assertIn(b"RAM profile: absent", result.stdout)

    def test_rollback(self):
        self.supplicant.fail = "sae_password"
        process, text = self.credentials()
        self.assertNotEqual(process.returncode, 0)
        self.assertIn(b"Control unavailable /", text)
        self.assertFalse(self.supplicant.networks)

    def test_tty_fail_closed(self):
        for fault in ("getattr", "flush", "setattr", "readback", "echo-readback", "background"):
            with self.subTest(fault=fault):
                process, master = self.spawn(fault)
                text = self.receive(process, master)
                process.wait(timeout=3)
                self.assertNotEqual(process.returncode, 0)
                self.assertNotIn(b"Password /", text)
                self.assertTrue(termios.tcgetattr(master)[3] & termios.ECHO)
                self.assertFalse(self.supplicant.commands)

    def test_eof_signal_and_timeout_restore_tty(self):
        for action in ("eof", "signal", "usr1", "alarm", "timeout"):
            with self.subTest(action=action):
                process, master = self.spawn()
                self.receive(process, master, b"SSID / ")
                os.write(master, b"fixture\n")
                self.receive(process, master, b"Password / ")
                if action == "eof":
                    os.write(master, b"\x04")
                elif action in ("signal", "usr1", "alarm"):
                    os.write(master, b"partial-sensitive")
                    process.send_signal({"signal": signal.SIGINT, "usr1": signal.SIGUSR1,
                                         "alarm": signal.SIGALRM}[action])
                text = self.receive(process, master)
                process.wait(timeout=3)
                self.assertNotEqual(process.returncode, 0)
                self.assertTrue(termios.tcgetattr(master)[3] & termios.ECHO)
                self.assertNotIn(b"Ready /", text)
                self.assertNotIn(b"partial-sensitive", text)
                self.assertFalse(self.supplicant.commands)

    def test_early_input_is_not_echoed(self):
        process, master = self.spawn("early")
        deadline = time.monotonic() + 2
        while termios.tcgetattr(master)[3] & termios.ECHO and time.monotonic() < deadline:
            time.sleep(0.002)
        self.assertFalse(termios.tcgetattr(master)[3] & termios.ECHO)
        os.write(master, b"early-sensitive\n")
        text = self.receive(process, master, b"Password / ")
        os.write(master, b"\x04")
        text += self.receive(process, master)
        process.wait(timeout=3)
        self.assertNotIn(b"early-sensitive", text)
        self.assertTrue(termios.tcgetattr(master)[3] & termios.ECHO)

    def test_root_requirement_invalid_command_and_permissions(self):
        result = self.command("status", fault="nonroot")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"Root required /", result.stderr)
        self.assertNotEqual(self.command("unknown").returncode, 0)
        (self.runtime / "admin").mkdir(mode=0o755)
        (self.runtime / "admin").chmod(0o755)
        self.assertNotEqual(self.command("status").returncode, 0)

    def test_process_arguments_status_and_ram_files_have_no_secrets(self):
        self.supplicant.mode = "missing"
        secret = b"argv-environment-secret-5739"
        process, master = self.spawn()
        self.receive(process, master, b"SSID / ")
        os.write(master, b"private-ssid-5739\n")
        self.receive(process, master, b"Password / ")
        os.write(master, secret + b"\n")
        self.receive(process, master, b"Connecting, attempt")
        self.assertEqual({path.name for path in (self.runtime / "wifi/ctrl").iterdir()}, {"wlan0"})
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
            client.connect(str(self.runtime / "admin/control"))
            manager, _, _ = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        for pid in (process.pid, manager):
            for field in ("cmdline", "environ"):
                try:
                    data = Path(f"/proc/{pid}/{field}").read_bytes()
                except PermissionError:
                    continue
                self.assertNotIn(secret, data)
                self.assertNotIn(b"private-ssid-5739", data)
        status = self.command("status")
        self.assertEqual(status.returncode, 0)
        self.assertNotIn(secret, status.stdout)
        self.assertNotIn(b"private-ssid-5739", status.stdout)
        self.assertEqual(self.command("forget").returncode, 0)
        for path in self.runtime.rglob("*"):
            if path.is_file():
                self.assertNotIn(secret, path.read_bytes())

    def test_forget_failure_is_not_reported_as_success(self):
        process, _ = self.credentials()
        self.assertEqual(process.returncode, 0)
        self.supplicant.fail = "REMOVE_NETWORK"
        self.assertNotEqual(self.command("forget").returncode, 0)
        self.assertTrue(self.supplicant.networks)
        self.supplicant.fail = ""
        self.assertEqual(self.command("forget").returncode, 0)
        self.assertFalse(self.supplicant.networks)

    def test_external_disconnect_and_forget_cancel_watchers(self):
        for operation in ("disconnect", "forget"):
            for watcher in ("connect", "retry"):
                with self.subTest(operation=operation, watcher=watcher):
                    if watcher == "retry":
                        self.supplicant.mode = "ready"
                        seeded, _ = self.credentials()
                        self.assertEqual(seeded.returncode, 0)
                    self.supplicant.mode = "missing"
                    process, master = self.spawn(operation=watcher)
                    if watcher == "connect":
                        self.receive(process, master, b"SSID / ")
                        os.write(master, b"fixture\n")
                        self.receive(process, master, b"Password / ")
                        os.write(master, b"fixture-password\n")
                    text = self.receive(process, master, b"Connecting, attempt")
                    result = self.command(operation)
                    text += self.receive(process, master)
                    process.wait(timeout=3)
                    self.assertEqual(result.returncode, 0)
                    self.assertNotEqual(process.returncode, 0)
                    self.assertIn(b"Cancelled / " + "中断".encode(), text)

    def test_empty_profile_and_empty_ssid(self):
        self.assertNotEqual(self.command("retry").returncode, 0)
        self.assertEqual(self.command("forget").returncode, 0)
        process, master = self.spawn()
        self.receive(process, master, b"SSID / ")
        os.write(master, b"\n")
        text = self.receive(process, master)
        process.wait(timeout=3)
        self.assertNotEqual(process.returncode, 0)
        self.assertNotIn(b"Password /", text)
        self.assertTrue(termios.tcgetattr(master)[3] & termios.ECHO)
