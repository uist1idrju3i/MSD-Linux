#!/usr/bin/env python3
"""Read-only comparison of smoke verdicts and safety evidence, retaining raw differences."""

import argparse
import json
from pathlib import Path
import sys

import preflight
import smoke_runner
import supervisor
import timing
from evidence import canonical, write_new
from supervisor import load_json


def case_key(case):
    path = case["path"]["path"] if isinstance(case["path"], dict) else case["path"]
    return case["config"], path, case["repetition"]


@timing.offline
def verify_record(record, case, identity):
    if case_key(record) != case_key(case) or record.get("expected") != case["expected"]:
        raise ValueError("record differs from approved case")
    config, path, _ = case_key(case)
    if record.get("skipped"):
        if record["skipped"] != "known-unsupported":
            raise ValueError("unknown skip reason")
        return dict(outcome="skipped", phases=[])
    if record.get("path_definition") != case["path"]:
        raise ValueError("path definition changed")
    certificate = dict(schema=preflight.SCHEMA, identity=identity, probes=[record],
                       excluded=[config] if record["unsupported"] else [])
    if not preflight.covered(certificate, identity, [(config, case["path"])]):
        raise ValueError("smoke archive or evidence hash mismatch")
    if record["unsupported"] and (not record["phases"] or
            record["phases"] != case["path"]["phases"].split(",")[:len(record["phases"])]):
        raise ValueError("unsupported result must prove the executed phase prefix")
    directory = Path(record["run"])
    logs = [directory / "host.log", *(directory / f"qemu-{phase}.log" for phase in record["phases"])]
    required = [*logs, directory / "launcher.log",
                *(directory / f"supervisor-{phase}.log" for phase in record["phases"]),
                *directory.glob("supervisor-*.log")]
    if any(not file.is_file() or record.get("evidence", {}).get(str(file)) != preflight.digest(file)
           for file in required):
        raise ValueError("required log missing from evidence or hash mismatch")
    text = "\n".join(file.read_text(errors="replace") for file in logs)
    if record["unsupported"]:
        records = [json.loads(line) for line in (directory / "errors.jsonl").read_text().splitlines()]
        if preflight.unsupported(config, records, text, record["child_status"]) != record["unsupported"]:
            raise ValueError("unsupported result no longer matches exact known failure")
        for phase in record["phases"]:
            proof = load_json(directory / f"phase-{phase}.json")
            if proof.get("reaped") is not True:
                raise ValueError("unsupported worker was not reaped")
        return dict(outcome="unsupported", phases=record["phases"], known_unsupported=True)
    previous = load_json(directory / "result.json")
    result, _, _ = supervisor.evaluate(directory, record["test"], previous["driver_status"])
    if (record["ok"] is not True or record["child_status"] != 0 or result["status"] != "ok"
            or not preflight.profile_evidence(record["test"], directory, record["phases"], text)):
        raise ValueError("unexpected failure or incomplete safety evidence")
    kernel = identity["environment"]["kernel_release"]
    if any(f"msd.fscmp: environment_ok kernel={kernel}" not in
           (directory / f"qemu-{phase}.log").read_text(errors="replace") for phase in record["phases"]):
        raise ValueError("environment marker mismatch")
    phase_fields = ("phase", "test", "mode", "reaped", "qmp_quit", "returncode",
                    "error", "fallback", "cut_intent", "cut_sent", "marker")
    return dict(outcome="pass", phases=[{key: result["phases"][phase].get(key) for key in phase_fields}
                                       for phase in record["phases"]])


def indexed(value, expected_count, verify=verify_record):
    if value.get("schema") != smoke_runner.RESULT or value.get("complete") is not True:
        raise ValueError("incomplete or unknown parallel smoke result")
    cases, records = value["cases"], value["records"]
    if len(cases) != expected_count or len(records) != expected_count:
        raise ValueError("missing or unexpected cases")
    planned = {case_key(case): case for case in cases}
    if len(planned) != len(cases):
        raise ValueError("duplicate planned case")
    found, semantics, excluded = {}, {}, set()
    for record in records:
        key = case_key(record)
        if key in found or key not in planned:
            raise ValueError("duplicate or unplanned result")
        case = planned[key]
        if record.get("skipped") and key[0] not in excluded:
            raise ValueError("skip without prior unsupported evidence")
        semantic = verify(record, case, value["identity"])
        expected = case["expected"]
        if semantic["outcome"] != expected:
            raise ValueError("result differs from predeclared expected outcome")
        if semantic["outcome"] == "unsupported":
            excluded.add(key[0])
        found[key], semantics[key] = record, semantic
    return planned, found, semantics


def compare_values(left, right, count, verify=verify_record):
    if count < 1 or left.get("jobs") != 1 or right.get("jobs") != 4:
        raise ValueError("comparison requires nonempty one-worker and four-worker results")
    identity = smoke_runner.identity_inputs(left["identity"])
    if identity != smoke_runner.identity_inputs(right["identity"]):
        raise ValueError("smoke input identities differ")
    lp, lr, ls = indexed(left, count, verify)
    rp, rr, rs = indexed(right, count, verify)
    if lp != rp or ls != rs:
        raise ValueError("case, verdict, path or safety conditions differ")
    differences = []
    for key in sorted(lr):
        raw = []
        for record in (lr[key], rr[key]):
            value = dict(record)
            if record.get("run") and not record.get("skipped"):
                source = Path(record["run"])
                value["summary_csv"] = (source / "summary.csv").read_bytes().decode("utf-8")
                value["phase_json"] = {phase: (source / f"phase-{phase}.json").read_bytes().decode("utf-8")
                                       for phase in record["phases"]}
            raw.append(value)
        lraw, rraw = raw
        differences.append(dict(case=list(key), fields={
            name: dict(left=lraw.get(name), right=rraw.get(name))
            for name in sorted(set(lraw) | set(rraw)) if lraw.get(name) != rraw.get(name)}))
    return dict(schema="fs-compare-parallel-comparison/1", equivalent=True, count=count,
                identity=identity, raw_differences=differences,
                left_raw=left, right_raw=right)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--left", type=Path, required=True)
    parser.add_argument("--right", type=Path, required=True)
    parser.add_argument("--expect-cases", type=int, default=48)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    roots = [path.resolve(strict=True) for path in (args.left, args.right)]
    target = args.output.resolve()
    if target.exists() or any(target == root or target.is_relative_to(root) for root in roots):
        raise ValueError("comparison output must be new and outside both inputs")
    paths = [root / "smoke-coverage.json" for root in roots]
    before = [path.read_bytes() for path in paths]
    left, right = map(json.loads, before)
    try:
        result = compare_values(left, right, args.expect_cases)
    except (OSError, ValueError, KeyError, TypeError) as error:
        result = dict(schema="fs-compare-parallel-comparison/1", equivalent=False,
                      validation_error=str(error), left_raw=left, right_raw=right)
    if before != [path.read_bytes() for path in paths]:
        raise ValueError("comparison inputs changed")
    if result["equivalent"]:
        indexed(left, args.expect_cases)
        indexed(right, args.expect_cases)
    target.mkdir()
    write_new(target / "comparison.json", canonical(result) + b"\n")
    print(f"equivalent={str(result['equivalent']).lower()} cases={args.expect_cases}")
    return 0 if result["equivalent"] else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"fs-compare-compare: {error}", file=sys.stderr)
        sys.exit(1)
