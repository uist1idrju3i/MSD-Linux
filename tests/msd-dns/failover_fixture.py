"""Local stage-2 DoT fixture; never installed in the product."""
import http.server
import json
import socket
import socketserver
import ssl
import struct
import threading
import time

from dot_fixture import exact


def answer(query, profile, rcode=0):
    end = 12
    while query[end]:
        end += query[end] + 1
    end += 5
    kind = struct.unpack_from('!H', query, end - 4)[0]
    header = query[:2] + struct.pack('!5H', 0x8180 | rcode, 1, int(not rcode), 0, 0)
    if rcode:
        return header + query[12:end]
    data = (b'\0\0' + struct.pack('!5I', 1, 300, 300, 3600, 60) if kind == 6 else
            socket.inet_aton(f'198.51.100.{10 + profile}'))
    return (header + query[12:end] + b'\xc0\x0c' + struct.pack('!HHIH', kind, 1, 3600, len(data)) + data)


class TCP(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class Fixtures:
    def __init__(self, certificate, key, bad_certificate, bad_key):
        self.contexts = []
        for cert, private in ((certificate, key), (bad_certificate, bad_key)):
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_3
            ctx.load_cert_chain(cert, private)
            self.contexts.append(ctx)
        self.servers = [None] * 3
        self.ports = [0] * 3
        self.mode = ['good'] * 3
        self.events = []
        for index in range(3):
            self.start(index)

    def start(self, index):
        fixture = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                try:
                    self.request.settimeout(5)
                    mode = fixture.mode[index]
                    ctx = fixture.contexts[int(mode == 'bad')]
                    with ctx.wrap_socket(self.request, server_side=True) as stream:
                        while True:
                            query = exact(stream, struct.unpack('!H', exact(stream, 2))[0])
                            mode = fixture.mode[index]
                            rcode = {'refused': 5, 'nxdomain': 3, 'servfail': 2}.get(mode, 0)
                            fixture.events.append(dict(profile=index, mode=mode, query=query.hex(),
                                                       monotonic=time.monotonic()))
                            if query[12] == 0:
                                time.sleep(1)
                            response = answer(query, index, rcode)
                            stream.sendall(struct.pack('!H', len(response)) + response)
                except (OSError, ValueError, IndexError):
                    pass

        server = TCP(('0.0.0.0', self.ports[index]), Handler)
        self.ports[index] = server.server_address[1]
        self.servers[index] = server
        threading.Thread(target=server.serve_forever, daemon=True).start()

    def set_case(self, name):
        cases = dict(good=['good'] * 3, blocked853=['blocked', 'good', 'good'],
                     cloudflare=['blocked', 'blocked', 'good'], badcert=['bad', 'good', 'good'],
                     refused=['refused', 'good', 'good'], nxdomain=['nxdomain', 'good', 'good'],
                     servfail=['servfail', 'good', 'good'], down=['blocked'] * 3)
        modes = cases[name]
        for index, mode in enumerate(modes):
            self.mode[index] = mode
            if mode == 'blocked' and self.servers[index]:
                self.servers[index].shutdown()
                self.servers[index].server_close()
                self.servers[index] = None
            elif mode != 'blocked' and self.servers[index] is None:
                self.start(index)
        self.events.append(dict(case=name, monotonic=time.monotonic()))

    def control(self):
        fixture = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                name = self.path.lstrip('/')
                if name != 'events':
                    fixture.set_case(name)
                data = json.dumps(fixture.events if name == 'events' else dict(case=name)).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    def close(self):
        for server in self.servers:
            if server:
                server.shutdown()
                server.server_close()
