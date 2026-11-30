#!/usr/bin/env python3
"""Give each QEMU guest TCP connection its own unchanged host byte stream."""

import argparse
import os
import socket
import sys
import threading


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=os.environ.get("MSD_STREAMING_PORT"))
    args = parser.parse_args()
    if args.port is None or not 1 <= args.port <= 65535:
        parser.error("a loopback port in 1..65535 is required")
    with socket.create_connection(("127.0.0.1", args.port), timeout=10) as connection:
        connection.settimeout(None)

        def send():
            try:
                while data := os.read(0, 65536):
                    connection.sendall(data)
                connection.shutdown(socket.SHUT_WR)
            except OSError:
                pass

        threading.Thread(target=send, daemon=True).start()
        try:
            while data := connection.recv(65536):
                sys.stdout.buffer.write(data)
                sys.stdout.buffer.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
