#!/usr/bin/env python3
"""Explicit summary identities; directory names never establish provenance."""

import argparse
import csv
import io
import os
from pathlib import Path
import sys
import tarfile

from seed import digest, load, PROFILES, HEX
import storage
import supervisor


FIELDS = ("seed_manifest_sha256", "seed_profile", "matrix_id", "plan_sha256", "plan_repetition")


def make(matrix_id, plan_sha256, seed=None):
    profiles = {profile: seed["profiles"][profile]["manifest_sha256"] if seed else "fresh"
                for profile in PROFILES}
    if not HEX.fullmatch(plan_sha256) or any(value != "fresh" and not HEX.fullmatch(value)
                                           for value in profiles.values()):
        raise ValueError("invalid attempt identity")
    return dict(matrix_id=matrix_id, plan_sha256=plan_sha256, profiles=profiles)


def expected(context, profile="full", repetition="1"):
    return dict(seed_manifest_sha256=context["profiles"][profile], seed_profile=profile,
                matrix_id=context["matrix_id"], plan_sha256=context["plan_sha256"], plan_repetition=repetition)


def matches(row, context, repetition="1"):
    return all(row.get(key) == value for key, value in expected(context, repetition=repetition).items())


def catalog_seed(catalog):
    value = load(catalog)
    return dict(catalog_sha256=digest(catalog), profiles=value["profiles"])


def bind(directory, plan, catalog, environment=None):
    from preflight import plan_digest
    from supervisor import write_json
    selected = catalog_seed(catalog) if catalog else None
    if environment is not None:
        approved = load(environment).get("seed")
        if ((approved is None) != (selected is None)
                or selected is not None and (approved["catalog_sha256"] != selected["catalog_sha256"]
                    or any(approved["profiles"][profile]["manifest_sha256"] !=
                           selected["profiles"][profile]["manifest_sha256"] for profile in PROFILES))):
            raise ValueError("seed_matrix_catalog_changed_after_preflight")
    context = make(Path(directory).name, plan_digest(plan), selected)
    write_json(Path(directory) / "attempt-context.json", context)
    return context


def actual(directory):
    directory = Path(directory)
    profile = "smoke" if os.environ.get("FSCMP_SMOKE") == "1" else "full"
    manifest = directory / "seed-manifest.json"
    catalog = os.environ.get("FSCMP_SEED_CATALOG")
    if catalog and not manifest.exists():
        raise ValueError("seed_matrix_attempt_manifest_missing")
    value = dict(seed_manifest_sha256="fresh", seed_profile=profile, matrix_id="", plan_sha256="", plan_repetition="")
    if manifest.exists():
        value.update(seed_manifest_sha256=digest(manifest), seed_profile=load(manifest)["profile"])
    context = os.environ.get("FSCMP_ATTEMPT_CONTEXT")
    if context:
        repetition = os.environ.get("FSCMP_PLAN_REPETITION", "")
        if not repetition.isdigit() or int(repetition) < 1:
            raise ValueError("matrix attempt repetition missing")
        bound = expected(load(context), profile, repetition)
        if any(value[key] != bound[key] for key in ("seed_manifest_sha256", "seed_profile")):
            raise ValueError("seed_matrix_attempt_identity_mismatch")
        value.update(matrix_id=bound["matrix_id"], plan_sha256=bound["plan_sha256"], plan_repetition=repetition)
    return value


def resume(rows, directory, context, header=None, archive=True, strict=False, record=False):
    directory = Path(directory)
    states = {tuple(row): dict(attempts=0, failures=set(), success=False) for row in rows}
    summary = directory / "matrix-summary.csv"
    aggregate_header = ["repetition", "attempt", *header] if header else None
    existing, recorded, additions = [], set(), []
    if summary.exists():
        with summary.open(newline="") as stream:
            reader = csv.DictReader(stream)
            if strict and reader.fieldnames != aggregate_header:
                raise ValueError("matrix summary header mismatch")
            existing = list(reader)
    for row in existing:
        repetition = row.get("repetition", "")
        if not matches(row, context, repetition):
            if strict:
                raise ValueError("matrix summary identity is missing or differs; use a new matrix ID")
            continue
        recorded.add(row["run_id"])
        state = states.get((row.get("config"), row.get("test"), repetition))
        if state is not None:
            state["attempts"] += 1
            if row.get("status") != "ok":
                state["failures"].add(row["run_id"])
    for source_summary in directory.parent.glob("*/summary.csv"):
        source = source_summary.parent
        try:
            with source_summary.open(newline="") as stream:
                reader = csv.DictReader(stream)
                if header is not None and reader.fieldnames != header:
                    continue
                values = list(reader)
            if len(values) != 1:
                continue
            row = values[0]
            repetition = row.get("plan_repetition", "")
            state = states.get((row.get("config"), row.get("test"), repetition))
            if state is None or not matches(row, context, repetition) or row.get("run_id") != source.name:
                continue
            result = supervisor.published(source_summary)
            if not result or result["status"] == "ok" and not supervisor.matrix_ok(source_summary, 0):
                continue
            if archive:
                saved = storage.load_json(source / storage.STATE)
                if saved.get("complete") is not True or saved.get("cleaned") is not True:
                    continue
                manifest = storage.verify_archive(saved["archive"], saved["manifest_sha256"])
                storage.verify_source(source, manifest, cleaned=True)
            if row["run_id"] not in recorded:
                recorded.add(row["run_id"])
                state["attempts"] += 1
                additions.append(dict(row, repetition=repetition, attempt=str(state["attempts"])))
            if row["status"] == "ok":
                state["success"] = True
            else:
                state["failures"].add(row["run_id"])
        except (OSError, ValueError, KeyError, TypeError, tarfile.TarError):
            continue
    if record and additions:
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=aggregate_header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(existing + additions)
        supervisor.atomic_write(summary, output.getvalue().encode())
    for state in states.values():
        state["failures"] = len(state["failures"])
    return states


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    binding = commands.add_parser("bind")
    binding.add_argument("directory", type=Path)
    binding.add_argument("plan", type=Path)
    binding.add_argument("--environment", type=Path)
    current = commands.add_parser("actual")
    current.add_argument("directory", type=Path)
    checking = commands.add_parser("check")
    checking.add_argument("context", type=Path)
    checking.add_argument("summary", type=Path)
    checking.add_argument("--aggregate", action="store_true")
    checking.add_argument("--repetition", default="1")
    checking.add_argument("--config")
    checking.add_argument("--test")
    checking.add_argument("--quiet", action="store_true")
    output = commands.add_parser("expected")
    output.add_argument("context", type=Path)
    output.add_argument("--repetition", default="1")
    indexing = commands.add_parser("index")
    indexing.add_argument("context", type=Path)
    indexing.add_argument("plan", type=Path)
    indexing.add_argument("--header", required=True)
    indexing.add_argument("--unarchived", action="store_true")
    args = parser.parse_args()
    if args.operation == "bind":
        bind(args.directory, args.plan, os.environ.get("FSCMP_SEED_CATALOG"), args.environment)
    elif args.operation == "index":
        from preflight import read_plan
        states = resume(read_plan(args.plan), args.context.parent, load(args.context), args.header.split(","),
                        archive=not args.unarchived, strict=True, record=True)
        for row, state in states.items():
            print("\t".join((*row, str(state["attempts"]), str(state["failures"]), str(int(state["success"])))))
    elif args.operation == "check":
        with args.summary.open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        valid = not (not args.aggregate and len(rows) != 1) and all(
                matches(row, load(args.context), row.get("repetition", "") if args.aggregate else args.repetition)
                and (args.config is None or row.get("config") == args.config)
                and (args.test is None or row.get("test") == args.test) for row in rows)
        if not valid:
            if args.quiet:
                return 1
            raise ValueError("seed_matrix_summary_identity_missing_or_mismatch")
    else:
        value = (actual(args.directory) if args.operation == "actual"
                 else expected(load(args.context), repetition=args.repetition))
        print(",".join(value[key] for key in FIELDS))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"attempt identity: {error}", file=sys.stderr)
        raise SystemExit(1)
