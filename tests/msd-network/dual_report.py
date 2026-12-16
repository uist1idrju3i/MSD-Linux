#!/usr/bin/env python3
"""Export observations without promoting a completed admin command to a passing test."""
import argparse
import csv
import hashlib
import json
import ipaddress
from pathlib import Path
import re
import struct

import dual_transport

FIELDS = ("run", "mode", "auth", "run_status", "kind", "phase", "value", "unit", "status", "raw", "evidence")


def router_advertisements(data):
    if len(data) < 24 or data[:4] not in (b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\xc3\xd4"):
        raise ValueError("unsupported or incomplete pcap header")
    endian = "<" if data[:4] == b"\xd4\xc3\xb2\xa1" else ">"
    if struct.unpack_from(endian + "I", data, 20)[0] != 1:
        raise ValueError("expected Ethernet capture")
    offset, number = 24, 0
    while offset < len(data):
        if offset + 16 > len(data):
            raise ValueError("incomplete pcap packet header")
        seconds, micros, size, _ = struct.unpack_from(endian + "4I", data, offset)
        packet = data[offset + 16:offset + 16 + size]
        if len(packet) != size:
            raise ValueError("incomplete pcap packet")
        offset += 16 + size
        number += 1
        if len(packet) < 70 or packet[12:14] != b"\x86\xdd" or packet[20] != 58 or packet[54] != 134:
            continue
        ra = packet[54:]
        lifetime = int.from_bytes(ra[6:8], "big")
        preference = {0: "medium", 8: "high", 24: "low"}.get(ra[5] & 24, "reserved")
        raw = (f"timestamp={seconds}.{micros:06d} source={ipaddress.IPv6Address(packet[22:38])} "
               f"preference={preference} lifetime={lifetime}")
        index = 16
        while index + 2 <= len(ra):
            length = ra[index + 1] * 8
            if not length or index + length > len(ra):
                raise ValueError("invalid RA option length")
            option = ra[index:index + length]
            if option[0] == 3 and length == 32:
                raw += (f" prefix={ipaddress.IPv6Address(option[16:32])}/{option[2]}"
                        f" valid={int.from_bytes(option[4:8], 'big')} preferred={int.from_bytes(option[8:12], 'big')}")
            index += length
        yield dict(kind="ra", phase="capture", value=lifetime, unit="s", status="observed", raw=raw, packet=number)


def observations(text):
    phase = "boot"
    for number, line in enumerate(text.replace("\r", "").splitlines(), 1):
        line = line.strip()
        if line.startswith("PERSIST_") and line.endswith("_WINDOW_BEGIN"):
            phase = line.removeprefix("PERSIST_").removesuffix("_WINDOW_BEGIN").lower()
        block = re.fullmatch(r"(/sys/class/block/mmcblk0(?:p[0-9]+)?/stat) ([0-9]+)", line)
        if block:
            yield dict(kind="block-counter", phase=phase, value=block[2], unit="sectors",
                       status="observed", raw=line, line=number)
        if line == "WIRED_USB_REMOVED=PASS":
            phase = "wifi"
        elif line == "WIRED_USB_RETURNED=PASS":
            phase = "wired"
        if line.startswith(("DUAL_SNAPSHOT ", "DUAL_SERVICES ", "DUAL_NTS ", "DUAL_NTS_BEGIN ")):
            match = re.search(r"phase=([^ ]+)", line)
            if match:
                phase = match[1]
        if line.startswith(("DUAL_", "HWSIM_", "PERSIST_", "DHCP_LIMITS_RA_SENT", "NTP_", "nts_", "KERNEL_", "DNS ", "DNS_TIMEOUT",
                            "DNS_PROFILE=", "CONNECTION ESTABLISHED", "Protocol version:", "Verification:")) or (
                "unbound[" in line and any(message in line for message in ("error:", "start of service", "service stopped"))):
            kind = line.split()[0].split("=")[0]
            values = dict(re.findall(r"([a-z_]+)=([^ ]+)", line))
            status = values.get("status", "observed")
            if values.get("query_status", "0") != "0":
                status = "failed"
            value, unit = "", ""
            persistent = re.fullmatch(r"(PERSIST_[A-Z_]*WRITES)=(?:([a-z-]+):)?([0-9]+)", line)
            if persistent:
                value, unit = persistent[3], "sectors"
                if persistent[2]:
                    values["phase"] = persistent[2]
            for name, measurement in (("elapsed_ms", "ms"), ("delta", "sectors"), ("progress_sectors", "sectors")):
                if name in values:
                    value, unit = values[name], measurement
                    break
            yield dict(kind=kind, phase=values.get("phase", phase), value=value, unit=unit,
                       status=status, raw=line, line=number)
        elif line.startswith(("inet ", "inet6 ", "default ", "nameserver ")) or re.match(r"^[0-9a-fA-F:.]+/\d+.* dev ", line):
            yield dict(kind="network", phase=phase, value="", unit="", status="observed", raw=line, line=number)


def artifact_directory(path):
    return path / "qemu" if (path / "qemu").is_dir() else path


def load_run(path):
    run_id = path.name
    path = artifact_directory(path)
    result_path = path / "result.json"
    metadata_path = path / "metadata.json"
    result = json.loads(result_path.read_text()) if result_path.exists() else {}
    metadata = json.loads(metadata_path.read_text()) if metadata_path.exists() else {}
    if metadata.get("runs"):
        rows = []
        for run in metadata["runs"]:
            name = run.get("name") or run["mode"] + "-" + run["phase"]
            common = dict(run=run_id + "-" + name, mode="product-persist",
                          auth=run.get("mode", "wpa2"), run_status=run["status"])
            rows.append(dict(common, kind="run", phase=run["phase"], value=run["seconds"], unit="s",
                             status="completed" if run["status"] == 0 else "failed",
                             raw=json.dumps(run, sort_keys=True), evidence=str(metadata_path)))
            for log in (path / name / "guest.log", path / name / "delete.log"):
                if log.exists():
                    for item in observations(log.read_text(errors="replace")):
                        number = item.pop("line")
                        rows.append(dict(common, **item, evidence=f"{log}:{number}"))
        return rows
    common = dict(run=run_id, mode=metadata.get("mode", "unknown"), auth=metadata.get("auth", "unknown"),
                  run_status=result.get("status", "incomplete"))
    rows = [dict(common, kind="run", phase="whole", value=result.get("seconds", ""), unit="s",
                 status="completed" if result.get("status") == 0 else "failed", raw="", evidence=str(result_path))]
    steps = path / "steps.json"
    if steps.exists():
        for step in json.loads(steps.read_text()):
            rows.append(dict(common, kind="admin", phase=step["step"], value=step["seconds"], unit="s",
                             status=step["status"], raw="command exit only", evidence=str(steps)))
    log = path / "guest.log"
    if log.exists():
        for item in observations(log.read_text(errors="replace")):
            number = item.pop("line")
            rows.append(dict(common, **item, evidence=f"{log}:{number}"))
    for capture in sorted(path.glob("*.pcap")):
        try:
            for item in router_advertisements(capture.read_bytes()):
                number = item.pop("packet")
                rows.append(dict(common, **item, evidence=f"{capture}:packet-{number}"))
            for flow in dual_transport.flows(capture.read_bytes()):
                rows.append(dict(common, kind="transport-flow", phase=capture.stem,
                                 value=flow["packets_ab"] + flow["packets_ba"], unit="packets", status="observed",
                                 raw=json.dumps(flow, sort_keys=True), evidence=str(capture)))
        except ValueError as error:
            rows.append(dict(common, kind="capture-error", phase="capture", value="", unit="", status="invalid",
                             raw=str(error), evidence=str(capture)))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("runs", type=Path, nargs="+")
    args = parser.parse_args()
    rows = [row for path in args.runs for row in load_run(path)]
    with args.out.open("x", newline="") as stream:
        writer = csv.DictWriter(stream, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    manifest = {}
    for path in args.runs:
        metadata_path = artifact_directory(path) / "metadata.json"
        result_path = artifact_directory(path) / "result.json"
        manifest[path.name] = dict(metadata=json.loads(metadata_path.read_text()) if metadata_path.exists() else {},
                                   result=json.loads(result_path.read_text()) if result_path.exists() else {}, artifacts={})
        for file in path.rglob("*"):
            if file.is_file() and (file.suffix in (".json", ".log", ".patch", ".pcap") or
                                  file.name in ("helper", "msd-monitor", "msd-wifi", "ps-read", "dns-query", "nts-query", "nts-detail", "nts-detail.c", "store-interact")):
                with file.open("rb") as stream:
                    manifest[path.name]["artifacts"][str(file.relative_to(path))] = hashlib.file_digest(stream, "sha256").hexdigest()
        process_log = path.with_suffix(".log")
        if process_log.is_file():
            with process_log.open("rb") as stream:
                manifest[path.name]["artifacts"]["../" + process_log.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    with args.out.with_suffix(".json").open("x") as stream:
        json.dump(manifest, stream, indent=2)
        stream.write("\n")
    print(f"DUAL_RAW runs={len(args.runs)} rows={len(rows)}")


if __name__ == "__main__":
    main()
