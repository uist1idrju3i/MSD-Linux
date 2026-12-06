#!/usr/bin/env python3
"""Read-only evidence inventories and byte-preserving, explicit text exports."""

import argparse
import codecs
import fnmatch
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tarfile


SCHEMA = "fs-compare-evidence/1"
SECRET = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    rb"(?im:\b(?:pin|recovery(?:_key)?)[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9+/=_-]{4,})")
PRIVATE = ("*credential*", "*.key", "shadow", "id_rsa", "id_ed25519")
RESERVED = {"_export.json", "_SHA256SUMS"}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(value).hexdigest()


def safe_name(name):
    path = PurePosixPath(name)
    if (not name or path.is_absolute() or ".." in path.parts or "\\" in name
            or path.as_posix() in ("", ".")):
        raise ValueError("unsafe evidence member")
    return path.as_posix()


def source_path(source):
    source = Path(source)
    if source.is_symlink():
        raise ValueError("symlink source is not allowed")
    return source.resolve(strict=True)


def file_hash(path):
    with open_regular(path) as stream:
        return scan(stream)["sha256"]


def open_regular(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise ValueError("evidence must be a regular file")
    return os.fdopen(descriptor, "rb")


def scan(stream):
    sha = hashlib.sha256()
    decoder = codecs.getincrementaldecoder("utf-8")("strict")
    text, sensitive, size, tail = True, False, 0, b""
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        size += len(block)
        sha.update(block)
        sensitive = sensitive or bool(SECRET.search(tail + block))
        tail = block[-256:]
        if text:
            try:
                decoder.decode(block)
                text = b"\0" not in block
            except UnicodeDecodeError:
                text = False
    if text:
        try:
            decoder.decode(b"", True)
        except UnicodeDecodeError:
            text = False
    return dict(sha256=sha.hexdigest(), size=size, text=text, sensitive=sensitive)


def members(source):
    source = source_path(source)
    if source.is_dir():
        for path in sorted(source.rglob("*")):
            name = safe_name(path.relative_to(source).as_posix())
            info = path.lstat()
            if stat.S_ISREG(info.st_mode):
                with open_regular(path) as stream:
                    yield name, "file", stream
            else:
                kind = "directory" if stat.S_ISDIR(info.st_mode) else "nonregular"
                yield name, kind, None
    else:
        seen = set()
        with tarfile.open(source, "r|*") as archive:
            for member in archive:
                if member.isdir() and member.name in (".", "./"):
                    continue
                name = safe_name(member.name)
                if name in seen:
                    raise ValueError("duplicate archive member")
                seen.add(name)
                if member.isfile():
                    with archive.extractfile(member) as stream:
                        yield name, "file", stream
                else:
                    yield name, "directory" if member.isdir() else "nonregular", None


def inventory(source):
    source = source_path(source)
    initial = file_hash(source) if source.is_file() else None
    entries = []
    for name, kind, stream in members(source):
        row = dict(path=name, type=kind)
        if source.is_dir():
            path = source / name
            info = path.lstat()
            row["mode"] = stat.S_IMODE(info.st_mode)
            if path.is_symlink():
                row["link"] = os.readlink(path)
        if stream is not None:
            row.update(scan(stream))
        entries.append(row)
    entries.sort(key=lambda row: row["path"])
    if initial is not None and file_hash(source) != initial:
        raise ValueError("source changed during inventory")
    return dict(schema=SCHEMA, source=str(source),
                kind="archive" if initial is not None else "directory",
                sha256=initial if initial is not None else digest(canonical(entries)),
                entries=entries)


def verify(record):
    if record.get("schema") != SCHEMA or inventory(record["source"]) != record:
        raise ValueError("evidence inventory mismatch")
    return record


def read_selected(source, names):
    wanted = set(names)
    result = {}
    for name, kind, stream in members(source):
        if name in wanted:
            if kind != "file":
                raise ValueError("selected evidence is not a regular file")
            result[name] = stream.read()
    if set(result) != wanted:
        raise ValueError("missing selected evidence")
    return result


def coverage_selection(record, member, source_prefix):
    member = safe_name(member)
    if not source_prefix.endswith("/"):
        raise ValueError("source prefix must end in /")
    coverage = json.loads(read_selected(record["source"], [member])[member])
    entries = {row["path"]: row for row in record["entries"]}
    probes = coverage["probes"]
    if not probes:
        raise ValueError("empty coverage")
    keys, selected, references = set(), {member}, 0
    for probe in probes:
        key = (probe["config"], probe["path"])
        if key in keys or probe["ok"] is not True or not probe["evidence"]:
            raise ValueError("incomplete or duplicate coverage")
        keys.add(key)
        for path, expected in probe["evidence"].items():
            if not path.startswith(source_prefix):
                raise ValueError("unmapped evidence path")
            name = safe_name(path[len(source_prefix):])
            if entries.get(name, {}).get("sha256") != expected:
                raise ValueError("coverage evidence hash mismatch")
            selected.add(name)
            references += 1
    return dict(inventory_sha256=digest(canonical(record)), members=sorted(selected),
                coverage=dict(member=member, count=len(keys), matched_references=references,
                              source_prefix=source_prefix))


def outside(destination, source):
    destination = Path(destination).resolve()
    source = source_path(source)
    if destination == source or (source.is_dir() and destination.is_relative_to(source)):
        raise ValueError("output must be outside the evidence source")


def write_new(path, content):
    with Path(path).open("xb") as stream:
        os.chmod(path, 0o600)
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def export_text(record, selection, destination):
    outside(destination, record["source"])
    verify(record)
    if selection.get("inventory_sha256") != digest(canonical(record)):
        raise ValueError("selection is for a different inventory")
    names = selection["members"]
    if not names or len(names) != len(set(names)):
        raise ValueError("empty or duplicate selection")
    entries = {row["path"]: row for row in record["entries"]}
    for name in names:
        if safe_name(name) != name or name in RESERVED:
            raise ValueError("unsafe or reserved export name")
        row = entries.get(name, {})
        if (row.get("type") != "file" or row.get("text") is not True or row.get("sensitive") is not False
                or any(fnmatch.fnmatch(part.lower(), pattern)
                       for part in PurePosixPath(name).parts for pattern in PRIVATE)):
            raise ValueError("nontext, private or invalid export member")
    destination = Path(destination)
    destination.mkdir(mode=0o700)
    exported = []
    for name, kind, stream in members(record["source"]):
        if name not in names:
            continue
        if kind != "file":
            raise ValueError("export source changed")
        path = destination / name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        sha = hashlib.sha256()
        with path.open("xb") as output:
            os.chmod(path, 0o600)
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                output.write(block)
                sha.update(block)
            output.flush()
            os.fsync(output.fileno())
        if sha.hexdigest() != entries[name]["sha256"]:
            raise ValueError("source changed during export")
        exported.append(dict(source_member=name, output=name, sha256=sha.hexdigest(),
                             size=path.stat().st_size))
    verify(record)
    if len(exported) != len(names):
        raise ValueError("incomplete export")
    write_new(destination / "_SHA256SUMS", "".join(
        f'{row["sha256"]}  {row["output"]}\n' for row in sorted(exported, key=lambda row: row["output"])).encode())
    report = dict(schema=SCHEMA, source_sha256=record["sha256"],
                  inventory_sha256=digest(canonical(record)), selection=selection,
                  exported=exported, excluded=[row["path"] for row in record["entries"]
                                               if row["path"] not in names], complete=True)
    write_new(destination / "_export.json", canonical(report) + b"\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    inspect = commands.add_parser("inventory")
    inspect.add_argument("--source", type=Path, required=True)
    inspect.add_argument("--out", type=Path, required=True)
    inspect.add_argument("--coverage")
    inspect.add_argument("--source-prefix")
    inspect.add_argument("--selection-out", type=Path)
    for action in ("verify", "export-text"):
        command = commands.add_parser(action)
        command.add_argument("--inventory", type=Path, required=True)
        if action == "export-text":
            command.add_argument("--selection", type=Path, required=True)
            command.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "inventory":
        outside(args.out, args.source)
        if any((args.coverage, args.source_prefix, args.selection_out)) and not all(
                (args.coverage, args.source_prefix, args.selection_out)):
            raise ValueError("coverage, source-prefix and selection-out are required together")
        record = inventory(args.source)
        if args.selection_out:
            outside(args.selection_out, args.source)
            selected = coverage_selection(record, args.coverage, args.source_prefix)
            write_new(args.selection_out, canonical(selected) + b"\n")
        write_new(args.out, canonical(record) + b"\n")
    else:
        record = json.loads(args.inventory.read_text())
        if args.action == "verify":
            verify(record)
        else:
            export_text(record, json.loads(args.selection.read_text()), args.destination)
    print("evidence: verified")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError):
        print("evidence: invalid or incomplete evidence; no completed export", file=sys.stderr)
        sys.exit(2)
