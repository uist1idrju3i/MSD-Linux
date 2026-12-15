"""Summarize observed TCP/UDP flows, not TLS or NTS authentication."""
import ipaddress
import struct


def flows(data, ports=(853, 8853, 4460, 123)):
    if len(data) < 24 or data[:4] != b'\xd4\xc3\xb2\xa1' or struct.unpack_from('<I', data, 20)[0] != 1:
        raise ValueError("expected little-endian Ethernet PCAP")
    offset, result = 24, {}
    while offset < len(data):
        if offset + 16 > len(data):
            raise ValueError("truncated PCAP header")
        seconds, micros, length, _ = struct.unpack_from('<4I', data, offset)
        if micros >= 1_000_000:
            raise ValueError("invalid PCAP microseconds")
        offset += 16
        packet = data[offset:offset + length]
        offset += length
        if len(packet) != length or len(packet) < 14:
            raise ValueError("truncated Ethernet packet")
        ethertype = struct.unpack_from('!H', packet, 12)[0]
        ip = packet[14:]
        if ethertype == 0x800:
            if len(ip) < 20 or ip[0] >> 4 != 4 or (ip[0] & 15) < 5:
                raise ValueError("invalid IPv4 header")
            size = int.from_bytes(ip[2:4], 'big')
            header = (ip[0] & 15) * 4
            if size < header or size > len(ip) or int.from_bytes(ip[6:8], 'big') & 0x3fff:
                raise ValueError("truncated or fragmented IPv4 packet")
            protocol, body = ip[9], ip[header:size]
            source, destination = ip[12:16], ip[16:20]
        elif ethertype == 0x86dd:
            if len(ip) < 40 or ip[0] >> 4 != 6:
                raise ValueError("invalid IPv6 header")
            size = 40 + int.from_bytes(ip[4:6], 'big')
            if size > len(ip):
                raise ValueError("truncated IPv6 packet")
            protocol, body = ip[6], ip[40:size]
            source, destination = ip[8:24], ip[24:40]
            while protocol in (0, 43, 44, 51, 60):
                if len(body) < 8:
                    raise ValueError("truncated IPv6 extension")
                if protocol == 44:
                    if int.from_bytes(body[2:4], 'big') & 0xfff9:
                        raise ValueError("fragmented IPv6 packet")
                    size = 8
                else:
                    size = (body[1] + (2 if protocol == 51 else 1)) * (4 if protocol == 51 else 8)
                if size > len(body):
                    raise ValueError("truncated IPv6 extension")
                protocol, body = body[0], body[size:]
        else:
            continue
        if protocol not in (6, 17):
            continue
        if len(body) < (20 if protocol == 6 else 8):
            raise ValueError("truncated transport header")
        if protocol == 17 and int.from_bytes(body[4:6], 'big') != len(body):
            raise ValueError("invalid UDP length")
        sport, dport = struct.unpack_from('!HH', body)
        if sport not in ports and dport not in ports:
            continue
        start, end = (str(ipaddress.ip_address(source)), sport), (str(ipaddress.ip_address(destination)), dport)
        a, b = sorted((start, end))
        key = (protocol, a, b)
        timestamp = seconds + micros / 1_000_000
        flow = result.setdefault(key, dict(protocol="tcp" if protocol == 6 else "udp", a=a, b=b,
            first=timestamp, last=timestamp, packets_ab=0, packets_ba=0, bytes_ab=0, bytes_ba=0, syn=0, rst=0))
        header = (body[12] >> 4) * 4 if protocol == 6 else 8
        if header > len(body) or header < (20 if protocol == 6 else 8):
            raise ValueError("invalid transport header length")
        direction = "ab" if start == a else "ba"
        flow["packets_" + direction] += 1
        flow["bytes_" + direction] += len(body) - header
        flow["last"] = timestamp
        if protocol == 6:
            flow["syn"] += bool(body[13] & 2)
            flow["rst"] += bool(body[13] & 4)
    return list(result.values())
