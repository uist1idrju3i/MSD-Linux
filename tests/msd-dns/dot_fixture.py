#!/usr/bin/env python3
"""Test-only authenticated DoT endpoint bridged to Google DoH, never shipped."""
import base64
import socket
import socketserver
import ssl
import struct
import urllib.request


def exact(stream, size):
    data = b''
    while len(data) < size:
        part = stream.recv(size - len(data))
        if not part:
            raise ConnectionError('short DNS frame')
        data += part
    return data


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class Server6(Server):
    address_family = socket.AF_INET6


def create(certificate, key, maximum=ssl.TLSVersion.TLSv1_3, ipv6=False):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.maximum_version = maximum
    context.load_cert_chain(str(certificate), str(key))

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            try:
                self.request.settimeout(30)
                with context.wrap_socket(self.request, server_side=True) as stream:
                    while True:
                        frame = exact(stream, 2)
                        query = exact(stream, struct.unpack('!H', frame)[0])
                        self.server.events.append(dict(family=6 if ipv6 else 4,
                                                       peer=self.client_address[0], size=len(query),
                                                       tls=stream.version()))
                        encoded = base64.urlsafe_b64encode(query).decode().rstrip('=')
                        request = urllib.request.Request('https://dns.google/dns-query?dns=' + encoded,
                                                         headers={'Accept': 'application/dns-message'})
                        with urllib.request.urlopen(request, timeout=20) as response:
                            answer = response.read(65536)
                        if len(answer) < 12 or len(answer) > 65535:
                            raise ValueError('invalid upstream frame')
                        stream.sendall(struct.pack('!H', len(answer)) + answer)
            except (OSError, ValueError) as error:
                print('DOT_FIXTURE connection ended:', type(error).__name__, flush=True)

    server = (Server6 if ipv6 else Server)(('::1' if ipv6 else '0.0.0.0', 0), Handler)
    server.events = []
    return server
