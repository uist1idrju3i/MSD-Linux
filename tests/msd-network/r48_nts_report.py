"""Read continuous R48 samples without turning incomplete runs into successes."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import statistics

import dual_transport

FIELDS = ("run config status phase uptime peer leap stratum recv_good recv_bad ke_good ke_bad "
          "unsync offset_ms frequency_ppm clock_offset_ms clock_delay_ms sectors dstadr reach "
          "hpoll headway timer flash selections").split()


def values(text):
    return {m[1]: m[2].strip().strip('"') for m in re.finditer(
        r"(?:^|,\s*)(\w+)=(.*?)(?=,\s*\w+=|$)", text, re.S)}


def samples(text):
    result = []
    for match in re.finditer(r"^R48_SAMPLE phase=(\S+) uptime=([\d.]+)\n(.*?)(?=^R48_SAMPLE |\Z)",
                             text.replace("\r", ""), re.M | re.S):
        phase, uptime, body = match.groups()
        system = re.search(r"^NTP_SYSTEM=(.*?)(?=^KERNEL_TIME_STATE=)", body, re.M | re.S)
        kernel = re.search(r"^KERNEL_TIME_STATE=(-?\d+) STA_UNSYNC=(\d+)", body, re.M)
        if not system or not kernel:
            raise ValueError("missing system or kernel sample")
        v = values(system[1])
        row = dict(phase=phase, uptime=float(uptime), peer=int(v["peer"]),
                   leap=int(v["leap"]), stratum=int(v["stratum"]),
                   recv_good=int(v["nts_client_recv_good"]), recv_bad=int(v["nts_client_recv_bad"]),
                   ke_good=int(v["nts_ke_probes_good"]), ke_bad=int(v["nts_ke_probes_bad"]),
                   unsync=int(kernel[2]))
        clock = re.search(r"^R48_CLOCK offset_ms=([-\d.]+) delay_ms=([-\d.]+)", body, re.M)
        if clock:
            row.update(clock_offset_ms=float(clock[1]), clock_delay_ms=float(clock[2]))
        loop = re.search(r"^NTP_LOOP=(.*?)(?=^NTP_PEER |^NTP_PEER_QUERY_ERROR=|^R48_)", body, re.M | re.S)
        if loop:
            data = values(loop[1])
            row.update(offset_ms=float(data["offset"]), frequency_ppm=float(data["frequency"]))
        peers = []
        for p in re.finditer(r"^NTP_PEER id=(\d+) status=([0-9a-f]+) (.*?)(?=^NTP_PEER |^R48_|\Z)",
                             body, re.M | re.S):
            data = values(p[3])
            data["selection"] = str((int(p[2], 16) >> 8) & 7)
            data["association"] = p[1]
            peers.append(data)
        if len(peers) != 4:
            raise ValueError("expected four peer observations")
        peers.sort(key=lambda p: (p.get("srcadr", ""), p["association"]))
        for key in ("dstadr", "reach", "hpoll", "headway", "timer", "flash"):
            row[key] = "|".join(p[key] for p in peers)
        row["selections"] = "|".join(p["selection"] for p in peers)
        blocks = re.findall(r"^R48_BLOCK device=/sys/class/block/mmcblk0 sectors=(\d+)", body, re.M)
        if len(blocks) != 1:
            raise ValueError("missing or repeated block observation")
        row["sectors"] = int(blocks[0])
        for item in row.values():
            if isinstance(item, float) and not math.isfinite(item):
                raise ValueError("nonfinite observation")
        result.append(row)
    if not result:
        raise ValueError("no samples")
    return result


def summarize(rows, text, status):
    starts = re.findall(r"R48_DISCONNECT_BEGIN uptime=([\d.]+)", text)
    ends = re.findall(r"R48_DISCONNECT_END uptime=([\d.]+)", text)
    recovered = re.findall(r"R48_RECOVERED phase=wifi uptime=([\d.]+)", text)
    if len(starts) != 1 or len(ends) != 1 or len(recovered) != 1 or status:
        return dict(status="failed-or-incomplete", process_status=status)
    start, end, finish = float(starts[0]), float(ends[0]), float(recovered[0])
    wifi = [r for r in rows if r["phase"] == "wifi"]
    before = next(r for r in rows if r["phase"] == "before-cut")
    last = wifi[-1]
    if not last["peer"] or last["unsync"] or last["recv_good"] <= before["recv_good"]:
        raise ValueError("recovery marker contradicts observations")
    if sum(int(n) >= 4 for n in last["selections"].split("|")) < 3:
        raise ValueError("fewer than three selection survivors")
    if sum(p.startswith("10.77.") for p in last["dstadr"].split("|")) < 3:
        raise ValueError("recovery not on Wi-Fi")
    clock = [r for r in wifi if "clock_offset_ms" in r]
    result = dict(status="completed", recovery_s=finish-start, disconnect_s=end-start,
                  samples=len(wifi), peer_zero_samples=sum(not r["peer"] for r in wifi),
                  write_delta=last["sectors"]-before["sectors"],
                  good_delta=last["recv_good"]-before["recv_good"],
                  bad_delta=last["recv_bad"]-before["recv_bad"],
                  ke_delta=last["ke_good"]-before["ke_good"],
                  ke_bad_delta=last["ke_bad"]-before["ke_bad"],
                  max_sample_gap_s=max((b["uptime"]-a["uptime"] for a,b in zip(wifi,wifi[1:])), default=0),
                  clock_samples=len(clock))
    if clock:
        result.update(clock_first_ms=clock[0]["clock_offset_ms"], clock_last_ms=clock[-1]["clock_offset_ms"],
                      clock_change_ms=clock[-1]["clock_offset_ms"]-clock[0]["clock_offset_ms"],
                      clock_span_s=clock[-1]["uptime"]-clock[0]["uptime"],
                      clock_max_delay_ms=max(r["clock_delay_ms"] for r in clock),
                      clock_min_ms=min(r["clock_offset_ms"] for r in clock),
                      clock_max_ms=max(r["clock_offset_ms"] for r in clock))
    return result


def traffic(qemu):
    result = {}
    for name in ("wired", "wifi"):
        flows = [flow for flow in dual_transport.flows((qemu / (name + ".pcap")).read_bytes(), ports=(123,))
                 if flow["protocol"] == "udp" and flow["a"][1] == flow["b"][1] == 123]
        result[name] = dict(requests=sum(flow["packets_ab"] for flow in flows),
                            responses=sum(flow["packets_ba"] for flow in flows),
                            request_bytes=sum(flow["bytes_ab"] for flow in flows))
        if flows:
            result[name]["span_s"] = max(flow["last"] for flow in flows) - min(flow["first"] for flow in flows)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("runs", type=Path, nargs="+")
    args = parser.parse_args()
    rows, manifest = [], {}
    for path in args.runs:
        name = path.name
        if name in manifest:
            raise ValueError("duplicate run")
        qemu = path / "qemu"
        metadata = json.loads((qemu / "metadata.json").read_text())
        status = json.loads((qemu / "result.json").read_text())["status"]
        text = (qemu / "guest.log").read_text()
        try:
            data = samples(text)
        except (KeyError, ValueError):
            if status == 0:
                raise
            data = []
        summary = summarize(data, text, status)
        manifest[name] = dict(summary=summary, metadata=metadata, sha256={})
        if all((qemu / (name + ".pcap")).exists() for name in ("wired", "wifi")):
            manifest[name]["traffic"] = traffic(qemu)
        for p in sorted(qemu.glob("*")):
            if p.is_file() and p.suffix in (".log", ".json", ".pcap", ".c"):
                manifest[name]["sha256"][str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
        common = dict(run=name, config=metadata["config"], status=summary["status"])
        rows.extend(dict(common, **r) for r in data)
        if not data:
            rows.append(dict(common, phase="no-samples"))
    with args.out.with_suffix(".csv").open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    args.out.with_suffix(".json").write_text(json.dumps(manifest, indent=2) + "\n")
    for config in ("baseline", "poll4"):
        good = [r["summary"]["recovery_s"] for r in manifest.values()
                if r["metadata"]["config"] == config and r["summary"]["status"] == "completed"]
        if good:
            print(f"R48_RESULT config={config} n={len(good)} min={min(good):.2f} median={statistics.median(good):.2f} max={max(good):.2f}")
    print(f"R48_DATA rows={len(rows)} runs={len(manifest)}")


if __name__ == "__main__":
    main()
