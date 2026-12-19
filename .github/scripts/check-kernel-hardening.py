#!/usr/bin/env python3
import argparse
import json
from pathlib import Path
import sys


FIELDS = ("type", "option_name", "desired_val")


def read_checks(path, report):
    rows = json.loads(path.read_text())
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{path}: expected a nonempty list of checks")
    checks = {}
    for row in rows:
        if report:
            if not isinstance(row, dict) or not set((*FIELDS, "check_result_bool")) <= row.keys():
                raise ValueError(f"{path}: missing check fields")
            row = [row[field] for field in (*FIELDS, "check_result_bool")]
        if (not isinstance(row, list) or len(row) != 4
                or not all(isinstance(value, str) and value for value in row[:3])
                or type(row[3]) is not bool):
            raise ValueError(f"{path}: invalid check: {row!r}")
        key = tuple(row[:3])
        if key in checks:
            raise ValueError(f"{path}: duplicate check: {key}")
        checks[key] = row[3]
    return checks


def main():
    parser = argparse.ArgumentParser(description="Gate kernel hardening against a pinned baseline.")
    parser.add_argument("baseline", type=Path)
    parser.add_argument("reports", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        baseline = read_checks(args.baseline, report=False)
    except (OSError, ValueError) as error:
        print(f"Invalid kernel hardening baseline: {error}", file=sys.stderr)
        return 1
    failed = False
    for path in args.reports:
        print(f"## Kernel hardening checker: {path.name}")
        try:
            checks = read_checks(path, report=True)
        except (OSError, ValueError) as error:
            print(f"\nInvalid or missing report: {error}\n")
            failed = True
            continue
        print(f"\n- OK: {sum(checks.values())}")
        print(f"- FAIL: {len(checks) - sum(checks.values())}\n")
        for title, keys in (
            ("Missing check", baseline.keys() - checks.keys()),
            ("Unexpected check", checks.keys() - baseline.keys()),
            ("Regression", {key for key in baseline.keys() & checks.keys()
                            if baseline[key] and not checks[key]}),
            ("Baseline FAIL", {key for key in baseline.keys() & checks.keys()
                               if not baseline[key] and not checks[key]}),
        ):
            for kind, option, expected in sorted(keys):
                print(f"- {title}: `{kind}:{option}` (expected `{expected}`)")
            if keys and title != "Baseline FAIL":
                failed = True
        print()
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
