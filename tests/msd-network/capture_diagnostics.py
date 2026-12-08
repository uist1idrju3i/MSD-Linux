import json
import re


RULES = {
    "capture limit exceeded": "capture-limit",
    "unexpected recovery display notice": "recovery-notice",
    "unexpected recovery display": "recovery-display",
    "incomplete recovery display": "incomplete-display",
    "PIN echo detected": "pin-echo",
    "login password disclosure detected": "password-echo",
    "recovery disclosure detected": "recovery-echo",
    "missing recovery display": "missing-display",
}


def report(capture, error, path):
    if path.exists():
        return
    rule = RULES.get(str(error), "unclassified")
    record = dict(rule=rule, channel="unknown", line=0, category=rule,
                  stage=getattr(capture, "diagnostic_stage", "unknown"))
    values = []
    if rule == "pin-echo":
        values = [capture.credentials.pin, *capture.credentials.pins]
    elif rule == "password-echo":
        values = [capture.credentials.password, *capture.credentials.passwords]
    elif rule == "recovery-echo" and capture.credentials.recovery:
        key = capture.credentials.recovery
        groups = [key[i:i + 4] for i in range(0, 32, 4)]
        values = [key, b" ".join(groups), b"-".join(groups)]
    for channel, data in capture.channels.items():
        if channel == "serial" and capture.display is not None:
            start, end = capture.display
            data = data[:start] + b"*" * (end - start) + data[end:]
        for number, line in enumerate(bytes(data).splitlines(), 1):
            if not any((value.lower() in line.lower()) if rule == "recovery-echo"
                       else (value in line) for value in values):
                continue
            category = "other"
            if re.match(rb"^(Name|Uid|Gid|Groups|Cap\w+|NoNewPrivs|Seccomp):", line):
                category = "process-status"
            elif b"DUID" in line:
                category = "duid"
            elif any(line.strip().lower() == value.lower() for value in values):
                category = "credential-only"
            elif b"sudo" in line or b"MSD_SUDO_" in line:
                category = "administration-command"
            record.update(channel=channel, line=number, category=category)
            break
        if record["line"]:
            break
    with path.open("x") as stream:
        json.dump(record, stream)
        stream.write("\n")


def instrument(serial, path):
    original_capture = serial.Capture
    original_session = serial.Session

    class DiagnosticCapture(original_capture):
        def check(self, final=False):
            try:
                return super().check(final=final)
            except serial.PrivacyError as error:
                report(self, error, path)
                raise

        def feed(self, channel, data):
            try:
                return super().feed(channel, data)
            except serial.PrivacyError as error:
                report(self, error, path)
                raise

    class DiagnosticSession(original_session):
        def admin(self, operation, timeout=30):
            self.capture.diagnostic_stage = (
                operation if operation in self.admin_commands else "unknown-operation")
            return super().admin(operation, timeout)

        def verify_busybox_auth(self, timeout=30):
            self.capture.diagnostic_stage = "busybox-authentication"
            return super().verify_busybox_auth(timeout)

        def login(self, *args, **kwargs):
            self.capture.diagnostic_stage = "login"
            return super().login(*args, **kwargs)

        def pump(self, timeout=0.05):
            try:
                return super().pump(timeout)
            except serial.PrivacyError as error:
                report(self.capture, error, path)
                raise

    serial.Capture = DiagnosticCapture
    serial.Session = DiagnosticSession
    return serial
