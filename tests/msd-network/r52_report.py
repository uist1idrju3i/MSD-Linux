"""Retain all R52 results, including warm-ups and unsuccessful runs."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import statistics

FIELDS = ("run", "regime", "kind", "id", "pid", "backend", "round", "stage",
          "status", "censored", "start_us", "elapsed_us", "cpu_us", "file", "line")


def observation(text, run, regime, path, result,
                backends=("original", "staged", "candidate"), require_dump=True):
    rows = [dict(run=run, regime=regime, kind="result", status=result)]
    times = {}
    for number, line in enumerate(text.split("\n"), 1):
        line = line.rstrip("\r")
        if not line.startswith(("R52_CHECK ", "R52_STAGE ", "R52_SHELL ", "R52_GATE ")):
            continue
        pairs = re.findall(r"(\w+)=([^\s]+)", line)
        values = dict(pairs)
        if len(values) != len(pairs):
            raise ValueError("duplicate fields")
        row = dict(run=run, regime=regime, file=str(path), line=number)
        if line.startswith("R52_CHECK "):
            backend = values["backend"]
            if backend not in backends:
                raise ValueError("unknown backend")
            for key in ("round", "status", "censored", "elapsed_us", "cpu_us"):
                row[key] = int(values[key])
                if row[key] < 0:
                    raise ValueError("negative measurement")
            row.update(kind="check", backend=backend, id=values["id"])
        elif line.startswith("R52_GATE "):
            row.update(kind="gate", id=values["fault"], status=values["status"])
        else:
            backend = "staged" if line.startswith("R52_SHELL ") else "candidate"
            stamp = int(round(float(values["uptime_s"]) * 1000000)) if backend == "staged" else int(values["uptime_us"])
            ident, phase, pid = values["id"], values["phase"], values.get("pid", "")
            group = (backend, ident, pid)
            if group in times:
                previous_phase, previous_stamp = times[group]
                if stamp < previous_stamp:
                    raise ValueError("non-monotonic measurement")
                row["elapsed_us"] = stamp - previous_stamp
                row["start_us"] = previous_stamp
                row["stage"] = previous_phase + ":" + phase
            else:
                row.update(stage=phase, start_us=stamp)
            times[group] = phase, stamp
            row.update(kind="stage", backend=backend, id=ident, pid=pid, status=values.get("status", ""))
        rows.append(row)
    checks = [row for row in rows if row["kind"] == "check"]
    identities = [row["id"] for row in checks]
    if len(identities) != len(set(identities)):
        raise ValueError("duplicate check")
    if result == 0:
        expected = {f"{i}-{backend}" for i in range(6) for backend in backends}
        if set(identities) != expected or any(row["status"] or row["censored"] for row in checks):
            raise ValueError("success without complete checks")
        if {row["id"] for row in rows if row["kind"] == "gate" and row["status"] == "closed"} != {"policy", "flush", "kill"}:
            raise ValueError("success without negative controls")
        if require_dump and "R52_DUMP_EQUAL" not in text:
            raise ValueError("missing dump equality")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sequential", type=Path, required=True)
    parser.add_argument("--parallel", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    all_rows, manifest = [], {}
    for regime, bases in (("sequential", [args.sequential]), ("parallel", args.parallel)):
        for base in bases:
            directory = base / "qemu"
            result = json.loads((directory / "result.json").read_text())
            log = directory / "guest.log"
            text = log.read_bytes().decode("utf-8", errors="replace")
            all_rows.extend(observation(text, base.name, regime, log, result["status"]))
            paths = [log, directory / "result.json", directory / "metadata.json"]
            manifest[base.name] = dict(result=result, metadata=json.loads(paths[-1].read_text()),
                sha256={str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths})
    with args.out.with_suffix(".csv").open("x", newline="") as stream:
        writer = csv.DictWriter(stream, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(all_rows)
    args.out.with_suffix(".json").write_text(json.dumps(manifest, indent=2, ensure_ascii=True) + "\n")
    successful = {name for name, data in manifest.items() if data["result"]["status"] == 0}
    failures = len(manifest) - len(successful)
    print(f"R52_DATA runs={len(manifest)} failures={failures} rows={len(all_rows)}")
    for regime in ("sequential", "parallel"):
        for backend in ("original", "staged", "candidate"):
            values = [r["elapsed_us"] / 1000 for r in all_rows if r["run"] in successful
                      and r["regime"] == regime and r["kind"] == "check"
                      and r["backend"] == backend and r["round"] > 0 and not r["status"] and not r["censored"]]
            if values:
                print(f"R52_TIME regime={regime} backend={backend} n={len(values)} "
                      f"min_ms={min(values):.3f} median_ms={statistics.median(values):.3f} max_ms={max(values):.3f}")
        for backend in ("staged", "candidate"):
            stages = sorted({r["stage"] for r in all_rows if r["kind"] == "stage" and r["backend"] == backend and ":" in r["stage"]})
            for stage in stages:
                values = [r["elapsed_us"] / 1000 for r in all_rows if r["kind"] == "stage"
                          and r["run"] in successful and r["regime"] == regime
                          and r["backend"] == backend and r["stage"] == stage
                          and r["id"] in {f"{i}-{backend}" for i in range(1, 6)}]
                if values:
                    print(f"R52_STAGE_TIME regime={regime} backend={backend} stage={stage} n={len(values)} "
                          f"median_ms={statistics.median(values):.3f} max_ms={max(values):.3f}")
    raise SystemExit(bool(failures))


if __name__ == "__main__":
    main()
