import struct


def counts(data):
    if len(data) < 24 or data[:4] != b'\xd4\xc3\xb2\xa1' or struct.unpack_from('<I', data, 20)[0] != 1:
        raise ValueError('expected little-endian Ethernet PCAP')
    offset = 24
    result = dict(packets=0, plaintext53=0, dot853=0)
    while offset < len(data):
        if offset + 16 > len(data):
            raise ValueError('truncated PCAP header')
        length = struct.unpack_from('<I', data, offset + 8)[0]
        packet = data[offset + 16:offset + 16 + length]
        if len(packet) != length:
            raise ValueError('truncated packet')
        offset += 16 + length
        result['packets'] += 1
        if len(packet) < 14:
            raise ValueError('short Ethernet header')
        protocol = struct.unpack_from('!H', packet, 12)[0]
        payload = packet[14:]
        if protocol == 0x800:
            if len(payload) < 20 or payload[0] >> 4 != 4:
                raise ValueError('short IPv4 packet')
            if int.from_bytes(payload[6:8], 'big') & 0x3fff:
                raise ValueError('fragmented IPv4 not counted')
            transport, payload = payload[9], payload[(payload[0] & 15) * 4:]
        elif protocol == 0x86dd:
            if len(payload) < 40 or payload[0] >> 4 != 6:
                raise ValueError('short IPv6 packet')
            transport, payload = payload[6], payload[40:]
            while transport in (0, 43, 44, 51, 60):
                if len(payload) < 8:
                    raise ValueError('short IPv6 extension header')
                if transport == 44:
                    if int.from_bytes(payload[2:4], 'big') & 0xfff9:
                        raise ValueError('fragmented IPv6 not counted')
                    length = 8
                else:
                    length = (payload[1] + (2 if transport == 51 else 1)) * (4 if transport == 51 else 8)
                if len(payload) < length:
                    raise ValueError('truncated IPv6 extension header')
                transport, payload = payload[0], payload[length:]
        else:
            continue
        if transport in (6, 17):
            if len(payload) < 4:
                raise ValueError('short transport header')
            source, destination = struct.unpack_from('!HH', payload)
            result['plaintext53'] += int(53 in (source, destination))
            result['dot853'] += int(transport == 6 and 853 in (source, destination))
    return result
