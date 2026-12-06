#!/usr/bin/env python3
"""Offline judgement: consume verified evidence, never execute saved code."""

import argparse
import csv
import io
import json
from pathlib import Path
import re
import sys
import tarfile
import tempfile
import time

import attempt_identity

import evidence
import seed
import storage
import supervisor
import timing


SCHEMA = "fs-compare-judgement/1"
CAPTURE_SCHEMA = "fs-compare-capture/1"
HERE = Path(__file__).resolve().parent


def rules_hash():
    names = ("judge.py", "supervisor.py", "boot-diagnostics.json", "paths.tsv")
    return evidence.digest(evidence.canonical({name: evidence.file_hash(HERE / name) for name in names}))


def object_json(path):
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError("JSON evidence must be an object")
    return value


def capture(directory, test, driver_status, judgement="inline"):
    directory = Path(directory)
    if judgement not in ("inline", "deferred"):
        raise ValueError("unknown judgement mode")
    value = dict(schema=CAPTURE_SCHEMA, run_id=directory.name, test=test,
                 driver_status=driver_status, judgement=judgement, status="unjudged",
                 rules_sha256=rules_hash())
    value["identity"] = attempt_identity.actual(directory)
    value["identity"]["harness_sha256"] = evidence.digest(evidence.canonical(seed.harness()))
    evidence.write_new(directory / "capture.json", evidence.canonical(value) + b"\n")
    return value


def wanted(name):
    path = Path(name)
    return len(path.parts) == 1 and (
        name in {"host.log", "launcher.log", "qemu-run.log", "qemu-verify.log", "phase-run.json",
                 "phase-verify.json", "summary.pending.csv", "result.json", "cut-intent.json",
                 "log-limit.json", "capture.json", "capture-completion.json", "result-before-archive.json",
                 "seed-manifest.json", "seed-origin.json", "run-meta.txt"}
        or (name.startswith("supervisor-") and name.endswith(".log")))


def snapshot(source, expected, destination, member_prefix=None):
    source = evidence.source_path(source)
    if member_prefix is not None:
        if source.is_dir():
            raise ValueError("member prefix requires an archive")
        prefix = evidence.safe_name(member_prefix.rstrip("/")) + "/"
        record = evidence.inventory(source)
        if record["sha256"] != expected:
            raise ValueError("legacy archive hash mismatch")
        names = [row["path"] for row in record["entries"] if row["path"].startswith(prefix)
                 and wanted(row["path"][len(prefix):])]
        payloads = {name[len(prefix):]: value for name, value in
                    evidence.read_selected(source, names).items()}
        identity = dict(kind="legacy-text-archive", sha256=expected, member_prefix=prefix)
        def verify():
            evidence.verify(record)
    elif source.is_dir():
        record = evidence.inventory(source)
        if record["sha256"] != expected:
            raise ValueError("input directory inventory hash mismatch")
        names = [row["path"] for row in record["entries"] if wanted(row["path"])]
        payloads = evidence.read_selected(source, names)
        identity = dict(kind="directory", sha256=expected, inventory_sha256=evidence.digest(evidence.canonical(record)))
        def verify():
            evidence.verify(record)
    else:
        if evidence.file_hash(source) != expected:
            raise ValueError("input archive hash mismatch")
        manifest = storage.verify_archive(source)
        rows = {row["path"]: row for row in manifest["entries"]}
        if manifest.get("mode"):
            payloads = {}
            for name, row in rows.items():
                if wanted(name):
                    if row["type"] not in ("file", "hardlink"):
                        raise ValueError("nonregular judgement evidence")
                    payloads[name] = (source.parent / "objects" / row["sha256"]).read_bytes()
        else:
            payloads = {}
            with tarfile.open(source, "r:*") as archive:
                for name, row in rows.items():
                    if wanted(name):
                        if row["type"] not in ("file", "hardlink"):
                            raise ValueError("nonregular judgement evidence")
                        payloads[name] = archive.extractfile(name).read()
        for name, payload in payloads.items():
            if evidence.digest(payload) != rows[name]["sha256"]:
                raise ValueError("judgement evidence changed")
        identity = dict(kind="archive", sha256=expected,
                        manifest_sha256=evidence.digest(storage.manifest_bytes(manifest)))
        def verify():
            if evidence.file_hash(source) != expected:
                raise ValueError("input archive changed")
            storage.verify_archive(source, identity["manifest_sha256"])
    for name, payload in payloads.items():
        evidence.write_new(destination / name, payload)
    return identity, verify


def execution_status(directory, row, capture_value):
    def status_of(value):
        status = value["driver_status"]
        if type(status) is not int:
            raise ValueError("invalid execution status")
        return status

    status = status_of(capture_value) if capture_value is not None else 0
    completion = directory / "capture-completion.json"
    if completion.exists():
        final = object_json(completion)
        if final.get("schema") != CAPTURE_SCHEMA:
            raise ValueError("unknown completion schema")
        status = status or status_of(final)
    if status:
        return status
    previous = directory / "result.json"
    if not previous.exists():
        if capture_value is not None:
            return 0
        raise ValueError("missing execution status")
    status = status_of(object_json(previous))
    if status != 1 or row.get("status") != "ok":
        return status
    original = object_json(directory / "result-before-archive.json")
    if (original.get("schema") != supervisor.SCHEMA or original.get("run_id") != row["run_id"]
            or original.get("test") != row["test"]):
        raise ValueError("invalid original judgement identity")
    if status_of(original) == 0 and original.get("status") == "fail:final_judge":
        return 0
    return status


@timing.offline
def adjudicate(source, expected, output, ruleset="recorded", member_prefix=None):
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("expected SHA-256 required")
    if ruleset not in ("recorded", "current"):
        raise ValueError("unknown ruleset")
    evidence.outside(output, source)
    if Path(output).exists() or Path(output).is_symlink():
        raise FileExistsError("judgement output already exists")
    started = time.monotonic_ns()
    with tempfile.TemporaryDirectory(prefix="fscmp-judge-") as temporary:
        directory = Path(temporary)
        identity, verify = snapshot(source, expected, directory, member_prefix)
        metadata = directory / "capture.json"
        capture_value = object_json(metadata) if metadata.exists() else None
        if capture_value is not None and capture_value.get("schema") != CAPTURE_SCHEMA:
            raise ValueError("unknown capture schema")
        active_rules = rules_hash()
        if ruleset == "recorded" and (capture_value is None or capture_value.get("rules_sha256") != active_rules):
            raise ValueError("recorded rules unavailable; explicitly select current rules")
        pending = directory / "summary.pending.csv"
        result, summary, errors, missing = None, None, [], []
        try:
            rows = list(csv.DictReader(io.StringIO(pending.read_text())))
            if len(rows) != 1:
                raise ValueError("one pending row required")
            row = rows[0]
            run_id, test = row["run_id"], row["test"]
            with (HERE / "paths.tsv").open() as stream:
                tests = {entry["test"] for entry in csv.DictReader(stream, delimiter="\t")}
            if (test not in tests or run_id in (".", "..")
                    or not re.fullmatch(r"[A-Za-z0-9._-]+", run_id)):
                raise ValueError("invalid pending identity")
            if capture_value and (capture_value["run_id"] != run_id or capture_value["test"] != test):
                raise ValueError("capture identity mismatch")
            phases = ["run", "verify"] if test in supervisor.CUT_MARKERS else ["run"]
            required = ["summary.pending.csv", "host.log"]
            required += [f"{kind}-{phase}.{suffix}" for phase in phases
                         for kind, suffix in (("qemu", "log"), ("phase", "json"))]
            if test in supervisor.CUT_MARKERS:
                required.append("cut-intent.json")
            missing = [name for name in required if not (directory / name).is_file()]
            for phase in phases:
                proof = directory / f"phase-{phase}.json"
                if proof.exists():
                    value = object_json(proof)
                    if value.get("schema") != supervisor.SCHEMA:
                        missing.append(f"unsupported-phase-{phase}")
            if not missing:
                status = execution_status(directory, row, capture_value)
                result, summary, errors = supervisor.evaluate(directory, test, status, run_id=run_id)
        except (OSError, ValueError, KeyError, TypeError, csv.Error):
            run_id, test = None, None
            missing.append("invalid-pending-or-phase-evidence")
        verdict = "unknown" if missing or result is None else ("pass" if result["status"] == "ok" else "fail")
        previous = directory / "result.json"
        previous_hash = evidence.file_hash(previous) if previous.exists() else None
        previous_value = object_json(previous) if previous.exists() else None
        report = dict(schema=SCHEMA, run_id=run_id, test=test, input=identity,
                      ruleset=dict(mode=ruleset, sha256=active_rules), verdict=verdict,
                      capture=capture_value,
                      missing=missing, result=result, previous_sha256=previous_hash,
                      previous_status=previous_value.get("status") if previous_value else None,
                      changed=(previous_value.get("status") != result["status"])
                      if previous_value and result else None,
                      findings=[dict(rule_id="final-evidence", file=error["file"],
                                     line=error["line"], verdict="pass" if error["expected"] else "fail",
                                     category=error["category"]) for error in errors],
                      elapsed_ns=None)
        verify()
        report["elapsed_ns"] = time.monotonic_ns() - started
        output = Path(output)
        output.mkdir(mode=0o700)
        if summary is not None:
            evidence.write_new(output / "summary.csv", summary)
        evidence.write_new(output / "judgement.json", evidence.canonical(report) + b"\n")
        return report


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "capture":
        parser = argparse.ArgumentParser(description="Record unjudged execution evidence")
        parser.add_argument("directory", type=Path)
        parser.add_argument("test")
        parser.add_argument("driver_status", type=int)
        parser.add_argument("--judgement", choices=("inline", "deferred"), default="inline")
        args = parser.parse_args(sys.argv[2:])
        capture(args.directory, args.test, args.driver_status, args.judgement)
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--expect-sha256", required=True)
    parser.add_argument("--ruleset", choices=("recorded", "current"), default="recorded")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--member-prefix")
    args = parser.parse_args()
    report = adjudicate(args.input, args.expect_sha256, args.output, args.ruleset, args.member_prefix)
    print(f'judge: {report["verdict"]}')
    return {"pass": 0, "fail": 1, "unknown": 2}[report["verdict"]]


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError):
        print("judge: invalid or unsupported evidence; source unchanged", file=sys.stderr)
        sys.exit(2)
