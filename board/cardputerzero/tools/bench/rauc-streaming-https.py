#!/usr/bin/env python3
"""Loopback-only HTTPS Range fixture, with faults armed after signed info."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import re
import socket
import ssl
import threading
import time


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, payload, cert, key):
        super().__init__(("127.0.0.1", 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
        self.socket = context.wrap_socket(self.socket, server_side=True)
        self.payload = payload
        self.mode = "range"
        self.events = []
        self.started = time.monotonic()
        self.lock = threading.Lock()
        self.indexes = {}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def do_GET(self):
        server = self.server
        with server.lock:
            event = dict(seconds=time.monotonic() - server.started, path=self.path,
                         range=self.headers.get("Range"), mode=server.mode,
                         status=None, body_bytes=0, complete=False)
            server.events.append(event)
        if self.path in server.indexes:
            status, body, headers = 200, server.indexes[self.path], {}
        elif self.path != "/uist1idrju3i/MSD-Linux/releases/download/fixture/update.raucb":
            status, body, headers = 404, b"unknown fixture", {}
        elif server.mode == "403":
            status, body, headers = 403, b"fixture forbidden", {}
        elif server.mode == "429":
            status, body, headers = 429, b"fixture rate limit", {"Retry-After": "1"}
        elif server.mode == "200":
            status, body, headers = 200, server.payload, {}
        else:
            match = re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers.get("Range", ""))
            if not match or not 0 <= int(match[1]) <= int(match[2]) or int(match[1]) >= len(server.payload):
                status, body, headers = 416, b"closed valid Range required", {}
            else:
                start, end = map(int, match.groups())
                end = min(end, len(server.payload) - 1)
                status, body = 206, memoryview(server.payload)[start:end + 1]
                headers = {"Content-Range": f"bytes {start}-{end}/{len(server.payload)}",
                           "Accept-Ranges": "bytes"}
        event["status"] = status
        try:
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Connection", "close")
            self.end_headers()
            limit = min(max(0, len(body) - 1), 4096) if event["mode"] == "disconnect" else len(body)
            for offset in range(0, limit, 4096):
                chunk = body[offset:min(offset + 4096, limit)]
                self.wfile.write(chunk)
                event["body_bytes"] += len(chunk)
            event["complete"] = limit == len(body)
            if limit != len(body):
                self.connection.shutdown(socket.SHUT_RDWR)
        except (BrokenPipeError, ConnectionResetError, OSError) as error:
            event["error"] = type(error).__name__
        finally:
            self.close_connection = True


@contextmanager
def serving(payload, cert, key):
    server = Server(payload, cert, key)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
