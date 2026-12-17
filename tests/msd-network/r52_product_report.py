"""Retain product timings, monitor outcomes and write counters."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import statistics

import r52_report as reference


def observation(text, run, regime, path, result):
    rows = reference.observation(text, run, regime, path, result,
                                 backends=("product",), require_dump=False)
    active = {}
    first_fault = re.search(r"^R52_FAULT_BEGIN fault=\w+ uptime=(\d+(?:\.\d+)?)", text, re.M)
    fault_ms = float(first_fault[1]) * 1000 if first_fault else float("inf")
    for number, line in enumerate(text.splitlines(), 1):
        if not line.startswith(("R48_MONITOR ", "48_MONITOR ")):
            continue
        fields = dict(re.findall(r"(\w+)=([^\s]+)", line))
        pid, call = fields["pid"], fields["call"]
        if call == "check-budget":
            active[pid] = int(fields["result"])
        elif call == "check-done":
            budget = active.pop(pid, None)
            if budget is None or not 0 < budget <= 5000:
                raise ValueError("missing or unexpected check budget")
            status, stamp = int(fields["errno"]), int(fields["uptime_ms"])
            if not result and status and stamp < fault_ms:
                raise ValueError("monitor failure before negative controls")
            rows.append(dict(run=run, regime=regime, kind="monitor", pid=pid,
                             stage=str(budget), status=status, start_us=stamp * 1000,
                             elapsed_us=int(fields["elapsed_ms"]) * 1000,
                             file=str(path), line=number))
        elif call == "SIGKILL" and pid in active and not result:
            raise ValueError("firewall child exceeded monitor deadline")
    for marker in ("R52_PRODUCT_START_SECTORS", "DUAL_FINAL_SECTORS"):
        matches = re.findall(r"^" + marker + r"=(\d+)\r?$", text, re.M)
        if len(matches) != 1 and not result:
            raise ValueError("missing or repeated write counter")
        if matches:
            rows.append(dict(run=run, regime=regime, kind="write", id=marker, status=int(matches[0])))
    if not result:
        counters = [r["status"] for r in rows if r["kind"] == "write"]
        if len(set(counters)) != 1:
            raise ValueError("unexpected persistent write")
        if not any(r["kind"] == "monitor" for r in rows):
            raise ValueError("missing monitor measurements")
        if len(re.findall(r"^HWSIM_CASE [^\r\n]*status=PASS\b", text, re.M)) != 3:
            raise ValueError("missing successful connects")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sequential", type=Path, required=True)
    parser.add_argument("--parallel", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rows, manifest = [], {}
    for regime, directories in (("sequential", [args.sequential]), ("parallel", args.parallel)):
        for base in directories:
            directory = base / "qemu"
            paths = [directory / name for name in ("guest.log", "result.json", "metadata.json")]
            result = json.loads(paths[1].read_text())
            rows.extend(observation(paths[0].read_text(errors="replace"), base.name,
                                    regime, paths[0], result["status"]))
            manifest[base.name] = dict(result=result, metadata=json.loads(paths[2].read_text()),
                sha256={str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths})
    with args.out.with_suffix(".csv").open("x", newline="") as stream:
        writer = csv.DictWriter(stream, reference.FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    args.out.with_suffix(".json").write_text(json.dumps(manifest, indent=2) + "\n")
    failures = sum(data["result"]["status"] != 0 for data in manifest.values())
    successful = {name for name, data in manifest.items() if data["result"]["status"] == 0}
    print(f"R52_PRODUCT_DATA runs={len(manifest)} failures={failures} rows={len(rows)}")
    for regime in ("sequential", "parallel"):
        for kind in ("check", "monitor"):
            values = sorted(r["elapsed_us"] / 1000 for r in rows if r["run"] in successful and r["regime"] == regime
                and r["kind"] == kind and not r["status"]
                and (kind == "monitor" or r["round"] > 0))
            if values:
                print(f"R52_PRODUCT_TIME regime={regime} kind={kind} n={len(values)} "
                      f"min_ms={min(values):.3f} median_ms={statistics.median(values):.3f} "
                      f"max_ms={max(values):.3f}")
    raise SystemExit(bool(failures))


if __name__ == "__main__":
    main()
