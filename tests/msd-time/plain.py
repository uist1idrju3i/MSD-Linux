#!/usr/bin/env python3
import argparse
import json
from pathlib import Path
import socket
import struct
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--counts', type=Path, required=True)
    args = parser.parse_args()
    requests = 0
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as server:
        server.bind(('0.0.0.0', 123))
        args.counts.write_text(json.dumps(dict(requests=requests)) + '\n')
        while True:
            data, address = server.recvfrom(2048)
            if len(data) < 48 or data[0] & 7 != 3:
                continue
            requests += 1
            now = time.time() + 2208988800
            stamp = struct.pack('!II', int(now), int((now % 1) * 2**32))
            reply = bytearray(48)
            reply[:4] = bytes((0x24, 2, 6, 0xec))
            reply[8:12] = struct.pack('!I', 65536)
            reply[12:16] = b'TEST'
            reply[16:24] = stamp
            reply[24:32] = data[40:48]
            reply[32:40] = reply[40:48] = stamp
            args.counts.write_text(json.dumps(dict(requests=requests)) + '\n')
            server.sendto(reply, address)


if __name__ == '__main__':
    main()
