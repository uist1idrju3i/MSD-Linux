import json
import re

from capture_diagnostics import instrument as metadata_instrument


def redact(data, credentials):
    values = [(value, b'<PW>') for value in
              [credentials.password, *credentials.passwords]]
    values += [(value, b'<PIN>') for value in [credentials.pin, *credentials.pins]]
    for value, marker in sorted(values, key=lambda item: len(item[0]), reverse=True):
        if value:
            data = data.replace(value, marker)
    if credentials.recovery:
        groups = [credentials.recovery[i:i + 4] for i in range(0, 32, 4)]
        data = re.sub(rb'[\s-]*'.join(re.escape(group) for group in groups),
                      b'<RECOVERY>', data, flags=re.I)
    return data


def instrument(serial, path):
    metadata_instrument(serial, path)
    original_capture, original_session = serial.Capture, serial.Session

    class TracedCapture(original_capture):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.input_events = []

        def check(self, final=False):
            try:
                return super().check(final=final)
            except serial.PrivacyError:
                context_path = path.with_name(path.stem + '-context.json')
                if path.exists() and not context_path.exists():
                    metadata = json.loads(path.read_text())
                    channel = metadata['channel']
                    text = redact(bytes(self.channels.get(channel, b'')), self.credentials)
                    lines = text.splitlines()
                    first = max(1, metadata['line'] - 10)
                    context = [dict(line=index + 1, text=lines[index].decode(
                        'utf-8', errors='backslashreplace')) for index in range(
                            first - 1, min(len(lines), metadata['line'] + 10))]
                    with context_path.open('x') as stream:
                        json.dump(dict(metadata=metadata, context=context,
                                       input_events=self.input_events), stream, indent=2)
                        stream.write('\n')
                raise

    class TracedSession(original_session):
        def event(self, **fields):
            self.capture.input_events.append(dict(
                serial_bytes=len(self.text), cursor=self.cursor,
                cursor_line=self.text[:self.cursor].count(b'\n') + 1,
                auth=self.auth, account_step=self.account_step, **fields))

        def receive(self, marker, timeout):
            prompt = marker.decode('ascii') if marker in (
                b'login:', b'Password:', b'$ ', serial.SUDO_PROMPT,
                *serial.PASSWORD_PROMPTS) else 'other'
            self.event(event='wait', prompt=prompt)
            result = super().receive(marker, timeout)
            self.event(event='observed', prompt=prompt)
            return result

        def _send(self, value):
            credentials = self.capture.credentials
            kind = ('PW' if value in [credentials.password, *credentials.passwords]
                    else 'PIN' if value in [credentials.pin, *credentials.pins]
                    else 'RECOVERY' if value == credentials.recovery
                    else 'username' if value in (b'muromi', b'root') else 'other')
            self.event(event='send', value=kind)
            return super()._send(value)

    serial.Capture, serial.Session = TracedCapture, TracedSession
    return serial
