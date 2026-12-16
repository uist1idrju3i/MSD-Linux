"""Summarize startup controls separately from NTS recovery measurements."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re


def observation(text, status):
    text = text.replace("\r", "")
    failed = re.search(r"^R48_S45_FAILED status=(\d+)", text, re.M)
    success = bool(re.search(r"^Starting RAM-only wired and Wi-Fi network: 100%\.$", text, re.M))
    if failed and success:
        raise ValueError("contradictory startup markers")
    if not failed and not success:
        raise ValueError("missing startup result")
    if failed and not status:
        raise ValueError("startup failure with successful process")
    return dict(s45_status=int(failed[1]) if failed else 0,
                timeout_kills=len(re.findall(r"call=SIGKILL ", text)),
                wait_statuses="|".join(re.findall(r"call=waitpid result=\d+ errno=(\d+)", text)),
                client_poll_ms="|".join(re.findall(r"line=185 call=poll .*?elapsed_ms=(\d+)", text)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("runs", type=Path, nargs="+")
    args = parser.parse_args()
    rows, manifest = [], {}
    for path in args.runs:
        if path.name in manifest:
            raise ValueError("duplicate run")
        qemu = path / "qemu"
        row = dict(run=path.name)
        if (qemu / "metadata.json").exists():
            metadata = json.loads((qemu / "metadata.json").read_text())
            result = json.loads((qemu / "result.json").read_text())
            text = (qemu / "guest.log").read_text()
            row.update(kind="startup-only" if metadata.get("startup_only") else "nts-sequential",
                       process_status=result["status"], seconds=result["seconds"],
                       **observation(text, result["status"]))
            manifest[path.name] = dict(metadata=metadata, result=result, sha256={})
        else:
            log = path.with_suffix(".log")
            if "policy source drift" not in log.read_text():
                raise ValueError("unrecognized construction failure")
            row.update(kind="construction-failure", process_status=1)
            manifest[path.name] = dict(sha256={})
        for p in sorted(path.rglob("*")):
            if p.is_file() and p.suffix in (".log", ".json", ".c"):
                manifest[path.name]["sha256"][str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
        rows.append(row)
    with args.out.with_suffix(".csv").open("x", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("run kind process_status seconds s45_status "
                                                    "timeout_kills wait_statuses client_poll_ms").split(),
                                lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    args.out.with_suffix(".json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"R48_STARTUP_DATA rows={len(rows)} failures={sum(r.get('s45_status', 0) != 0 for r in rows)}")


if __name__ == "__main__":
    main()
