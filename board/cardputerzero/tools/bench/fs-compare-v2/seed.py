#!/usr/bin/env python3
"""Sealed fs-compare seed artifacts; verification and cloning never boot a VM."""

import argparse
import contextlib
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
SCHEMA = "fs-compare-seed/1"
BUILD_SCHEMA = "fs-compare-build/1"
PROFILES = ("full", "smoke")
IMAGE_BYTES = 8 * 1024 ** 3
HEX = re.compile(r"[0-9a-f]{64}\Z")
ID = re.compile(r"[0-9a-f]{32}\Z")
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z")
REQUIRED_INPUTS = (".config", "images/Image", "images/bcm2710-rpi-3-b.dtb",
                   "images/rootfs.squashfs", "images/sdcard.img",
                   "fs-compare/fs-compare-workload", "fs-compare/replay-log",
                   "fs-compare/replay-log.provenance")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"),
                       ensure_ascii=True, allow_nan=False) + "\n").encode()


def fingerprint(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def unique(pairs):
    value = {}
    for key, item in pairs:
        require(key not in value, "seed_manifest_duplicate")
        value[key] = item
    return value


@contextlib.contextmanager
def regular(path, mode=None):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode), "seed_file_type")
        if mode is not None:
            allowed = (0o400, 0o444) if mode == 0o400 else (mode,)
            require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) in allowed
                    and info.st_nlink == 1, "seed_permissions")
        yield fd
    finally:
        os.close(fd)


def digest_fd(fd):
    os.lseek(fd, 0, os.SEEK_SET)
    sha = hashlib.sha256()
    before = time.monotonic()
    total = 0
    while chunk := os.read(fd, 1024 * 1024):
        sha.update(chunk)
        total += len(chunk)
        if time.monotonic() - before >= 2:
            print(f"seed: hashing {total} bytes / hash照合中。中断できます。", file=sys.stderr)
            before = time.monotonic()
    return sha.hexdigest()


def digest(path):
    with regular(path) as fd:
        return digest_fd(fd)


def load(path):
    try:
        with regular(path) as fd, os.fdopen(os.dup(fd), encoding="utf-8") as stream:
            value = json.load(stream, object_pairs_hook=unique,
                              parse_constant=lambda _: require(False, "seed_manifest_invalid"))
        require(isinstance(value, dict), "seed_manifest_invalid")
        return value
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("seed_manifest_missing_or_invalid") from error


def write(path, value, mode=0o600):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "wb") as stream:
        stream.write(canonical(value))
        stream.flush()
        os.fsync(stream.fileno())


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def private_directory(path, readonly=False):
    path = Path(path)
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == (0o500 if readonly else 0o700),
            "seed_store_permissions")
    return path.resolve()


def outside(path, roots):
    path = Path(path).resolve()
    require(not any(path == Path(root).resolve() or path.is_relative_to(Path(root).resolve())
                    for root in roots), "seed_private_store_in_archive")


def git(*args, directory=ROOT):
    return subprocess.check_output(["git", "-C", str(directory), *args], text=True).strip()


def source_identity():
    require(not git("status", "--porcelain", "--untracked-files=no"), "seed_source_dirty")
    buildroot = ROOT / "vendor/buildroot"
    require(not git("status", "--porcelain", "--untracked-files=no", directory=buildroot),
            "seed_buildroot_dirty")
    version = re.search(r"^(?:export\s+)?BR2_VERSION\s*:?=\s*(.+)$",
                        (buildroot / "Makefile").read_text(), re.M)
    require(version is not None, "seed_buildroot_version")
    return dict(commit=git("rev-parse", "HEAD"),
                buildroot=dict(commit=git("rev-parse", "HEAD", directory=buildroot),
                               version=version[1].strip()))


def inputs(output):
    output = Path(output).resolve()
    paths = list(REQUIRED_INPUTS)
    for pattern in ("build/linux*/.config", "build/linux*/include/config/kernel.release",
                    "build/busybox*/.config"):
        matches = list(output.glob(pattern))
        require(len(matches) == 1, "seed_build_config_missing")
        paths.append(str(matches[0].relative_to(output)))
    return {name: digest(output / name) for name in paths}


def harness():
    paths = [path for path in HERE.iterdir() if path.is_file()]
    paths += [ROOT / "board/cardputerzero/qemu" / name for name in
              ("run-qemu.sh", "serial-session.py", "boot-test.py")]
    return {str(path.relative_to(ROOT)): digest(path) for path in sorted(paths)}


def provenance_start(path, output):
    output = Path(output)
    source = source_identity()
    previous = output / "fs-compare/build-provenance.json"
    existing = list(output.glob("build/*/.stamp_target_installed"))
    if (output / "images/sdcard.img").exists() or existing:
        record = provenance(previous, output)
        require(record["source"] == source, "seed_build_requires_fresh_output")
    write(path, dict(schema=BUILD_SCHEMA, source=source))


def provenance_finish(start, output):
    value = load(start)
    require(value == dict(schema=BUILD_SCHEMA, source=source_identity()), "seed_build_source_changed")
    value.update(files=inputs(output))
    target = Path(output) / "fs-compare/build-provenance.json"
    temporary = target.with_name(".build-provenance." + secrets.token_hex(8))
    write(temporary, value)
    os.replace(temporary, target)
    sync_directory(target.parent)


def provenance(path, output):
    value = load(path)
    require(set(value) == {"schema", "source", "files"} and value["schema"] == BUILD_SCHEMA,
            "seed_build_provenance_invalid")
    require(value["files"] == inputs(output), "seed_build_artifact_mismatch")
    source = value["source"]
    require(set(source) == {"commit", "buildroot"} and re.fullmatch(r"[0-9a-f]{40}", source["commit"])
            and re.fullmatch(r"[0-9a-f]{40}", source["buildroot"]["commit"])
            and bool(source["buildroot"]["version"]), "seed_build_provenance_invalid")
    return value


def facts_valid(value):
    require(set(value) == {"kernel", "luks", "btrfs", "mount", "version", "slots", "partition_table",
                           "partitions", "rootfs", "clean"}, "seed_facts_invalid")
    require(bool(value["kernel"]), "seed_kernel_mismatch")
    luks = value["luks"]
    require(luks["type"] == "LUKS2", "seed_not_luks2")
    require(luks["label"] == "ready", "seed_data_pending" if luks["label"] == "pending" else "seed_data_unknown")
    require(luks["keyslots"] == [0, 1], "seed_pin_disabled_or_invalid_slots")
    require(UUID.fullmatch(luks["uuid"]) is not None, "seed_luks_uuid")
    fs = value["btrfs"]
    require(UUID.fullmatch(fs["uuid"]) is not None, "seed_btrfs_uuid")
    require(fs["checksum"] == "xxhash64" and fs["data"] == fs["metadata"] == "DUP",
            "seed_btrfs_profile")
    require(set(value["mount"]) >= {"noatime", "nodev", "nosuid", "compress=zstd:3"},
            "seed_mount_options")
    version = value["version"]
    require(re.fullmatch(r"[1-9][0-9]*", version["image"]) is not None
            and version["floor"] == "format=1\nversion=" + version["image"] + "\n",
            "seed_version_floor")
    slots = value["slots"]
    require(slots["current"] == slots["primary"] == "A" and slots["tryboot"] == 0
            and slots["pending"] == "" and slots["trying"] == ""
            and slots["A"] == "good" and slots["B"] in ("good", "bad")
            and isinstance(slots["bootstate"], str), "seed_slot_state")
    partitions = value["partitions"]
    table = value["partition_table"]
    require(set(table) == {"label", "id", "sector_size"} and table["label"] == "dos"
            and table["sector_size"] == 512 and re.fullmatch(r"0x[0-9a-f]{8}", table["id"]),
            "seed_partition_table")
    require(len(partitions) == 7 and [row["number"] for row in partitions] == list(range(1, 8)),
            "seed_partition_layout")
    for row in partitions:
        require(set(row) == {"number", "start", "sectors", "type"}
                and type(row["start"]) is int and row["start"] > 0
                and type(row["sectors"]) is int and row["sectors"] > 0
                and row["start"] + row["sectors"] <= IMAGE_BYTES // 512
                and bool(row["type"]), "seed_partition_layout")
    require(all(partitions[n]["start"] + partitions[n]["sectors"] == IMAGE_BYTES // 512
                for n in (3, 6)), "seed_partition_not_expanded")
    require(partitions[3]["start"] < partitions[4]["start"] < partitions[5]["start"] < partitions[6]["start"],
            "seed_partition_layout")
    require(set(value["rootfs"]) == {"A", "B"}
            and all(HEX.fullmatch(item) for item in value["rootfs"].values()), "seed_rootfs_hash")
    require(value["clean"] is True, "seed_previous_trial_data")


def manifest_valid(value):
    require(set(value) == {"schema", "id", "profile", "build", "harness", "image",
                           "facts", "proofs", "credential_ref", "approval", "boot", "creator"}, "seed_manifest_fields")
    require(value["schema"] == SCHEMA, "seed_schema_mismatch")
    require(ID.fullmatch(value["id"]) is not None and value["profile"] in PROFILES,
            "seed_identity_invalid")
    require(value["credential_ref"] == value["id"], "seed_credential_reference")
    require(set(value["image"]) == {"sha256", "bytes"}
            and HEX.fullmatch(value["image"]["sha256"]) is not None
            and type(value["image"]["bytes"]) is int and value["image"]["bytes"] == IMAGE_BYTES,
            "seed_image_size")
    require(HEX.fullmatch(value["approval"]) is not None, "seed_approval_missing")
    creator = value["creator"]
    require(set(creator) == {"commit", "uid", "created_ns"}
            and re.fullmatch(r"[0-9a-f]{40}", creator["commit"])
            and type(creator["uid"]) is int and creator["uid"] >= 0
            and type(creator["created_ns"]) is int and creator["created_ns"] > 0, "seed_creator_invalid")
    require(set(value["boot"]) == {"dtb_sha256", "tools"}
            and HEX.fullmatch(value["boot"]["dtb_sha256"]) is not None, "seed_boot_invalid")
    facts_valid(value["facts"])
    require(set(value["proofs"]) == {"initial", "cold"}
            and all(HEX.fullmatch(item) for item in value["proofs"].values()), "seed_proofs_invalid")


def verify(directory, expected, output):
    directory = private_directory(directory, readonly=True)
    require(HEX.fullmatch(expected) is not None, "seed_manifest_hash_missing")
    with regular(directory / "manifest.json", 0o400) as fd:
        require(digest_fd(fd) == expected, "seed_manifest_hash_mismatch")
    value = load(directory / "manifest.json")
    try:
        require({path.name for path in directory.iterdir()} ==
                {"manifest.json", "sdcard.img", "boot.dtb", "initial.json", "cold.json", "initial.log", "cold.log"},
                "seed_bundle_members")
        for path in directory.iterdir():
            with regular(path, 0o400):
                pass
        manifest_valid(value)
        require(value["harness"] == harness(), "seed_harness_mismatch")
        require(value["boot"]["tools"] == tools(output), "seed_host_tools_changed")
        require(digest(directory / "boot.dtb") == value["boot"]["dtb_sha256"], "seed_dtb_mismatch")
        require(value["build"] == provenance(Path(output) / "fs-compare/build-provenance.json", output),
                "seed_build_mismatch")
        for stage, sha in value["proofs"].items():
            path = directory / f"{stage}.json"
            with regular(path, 0o400) as fd:
                require(digest_fd(fd) == sha, "seed_proof_hash_mismatch")
            proof = load(path)
            require(proof == dict(facts=value["facts"], authenticated=True, unmounted=True,
                                  qmp_quit=True, reaped=True, returncode=0,
                                  image_sha256=value["image"]["sha256"],
                                  log_sha256=digest(directory / f"{stage}.log")), "seed_proof_invalid")
        with regular(directory / "sdcard.img", 0o400) as fd:
            require(os.fstat(fd).st_size == value["image"]["bytes"]
                    and digest_fd(fd) == value["image"]["sha256"], "seed_hash_mismatch")
        return value
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("seed_manifest_invalid") from error


def clone(directory, expected, output, destination, receipt, copy_mode="auto"):
    value = verify(directory, expected, output)
    destination, receipt = Path(destination), Path(receipt)
    require(copy_mode in ("auto", "always", "never"), "seed_copy_mode")
    require(not destination.exists() and not destination.is_symlink()
            and not receipt.exists() and not receipt.is_symlink(), "seed_clone_exists")
    outside(destination, [directory])
    private_directory(destination.parent)
    image = Path(directory) / "sdcard.img"
    fd = os.open(image, os.O_RDONLY | os.O_NOFOLLOW)
    target_fd = None
    try:
        before = os.fstat(fd)
        require(digest_fd(fd) == value["image"]["sha256"], "seed_changed")
        target_fd = os.open(destination, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        subprocess.run(["cp", f"--reflink={copy_mode}", "--sparse=always", "--",
                        f"/proc/self/fd/{fd}", f"/proc/self/fd/{target_fd}"],
                       pass_fds=(fd, target_fd), check=True)
        os.chmod(destination, 0o600)
        with regular(destination, 0o600) as target:
            after = os.fstat(target)
            require((after.st_dev, after.st_ino) ==
                    (os.fstat(target_fd).st_dev, os.fstat(target_fd).st_ino), "seed_clone_alias")
            require((before.st_dev, before.st_ino) != (after.st_dev, after.st_ino), "seed_clone_alias")
            require(after.st_size == value["image"]["bytes"]
                    and digest_fd(target) == value["image"]["sha256"], "seed_clone_hash")
            os.fsync(target)
        require(digest_fd(fd) == value["image"]["sha256"], "seed_changed")
        write(receipt, dict(schema=SCHEMA, seed_id=value["id"], manifest_sha256=expected,
                            image_sha256=value["image"]["sha256"], profile=value["profile"],
                            device=after.st_dev, inode=after.st_ino, copy_mode=copy_mode))
        return value
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    finally:
        if target_fd is not None:
            os.close(target_fd)
        os.close(fd)


def profile_dtb(output, profile, destination):
    require(profile in PROFILES, "seed_profile")
    output = Path(output)
    shutil.copyfile(output / "images/bcm2710-rpi-3-b.dtb", destination)
    tool = str(output / "host/bin/fdtput")
    for node in (["/cam1_regulator", "/soc/serial@7e215040"] if profile == "smoke" else []):
        subprocess.run([tool, "-t", "s", str(destination), node, "status", "disabled"], check=True)
    subprocess.run([tool, "-p", "-c", str(destination), "/chosen/bootloader"], check=True)
    for key, value in (("partition", "2"), ("tryboot", "0")):
        subprocess.run([tool, "-t", "x", str(destination), "/chosen/bootloader", key, value], check=True)
    subprocess.run([tool, "-t", "s", str(destination), "/soc/serial@7e201000/bluetooth",
                    "status", "disabled"], check=True)


def safe_environment(output):
    for name in os.environ:
        require(not name.startswith(("LD_", "BASH_FUNC_"))
                and (not name.startswith("QEMU_") or name == "QEMU_LOG_DIR")
                and name not in {"QEMU_DRIVE_FILE", "QEMU_DRIVE_FORMAT", "QEMU_EXTRA_ARGS",
                                 "QEMU_EXTRA_APPEND", "BASH_ENV", "ENV", "KERNEL_IMAGE",
                                 "DTB_IMAGE", "ROOT_DEVICE", "ROOT_FSTYPE"}, "seed_drive_override")
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("QEMU_", "FSCMP_", "MSD_"))}
    env.update(OUTPUT_DIR=str(Path(output).resolve()), QEMU_COPY_IMAGE="0", QEMU_MACHINE="raspi3b",
               QEMU_DTB_BLUETOOTH="1", QEMU_HASH_IMAGE="0")
    return env


def tools(output):
    qemu = shutil.which("qemu-system-aarch64")
    require(qemu is not None, "seed_qemu_binary_missing")
    records = {}
    for name, path in (("qemu", qemu), ("fdtput", Path(output) / "host/bin/fdtput")):
        resolved = Path(path).resolve(strict=True)
        records[name] = dict(path=str(resolved), sha256=digest(resolved))
    return records


def plan(output, build, profile, store, credentials, destination):
    from storage import persistent
    require(profile in PROFILES, "seed_profile")
    output = Path(output).resolve()
    store = persistent(private_directory(store))
    credentials = persistent(private_directory(credentials))
    outside(store, [ROOT, output, credentials])
    outside(credentials, [ROOT, output, store])
    safe_environment(output)
    value = dict(schema=SCHEMA, output=str(output), profile=profile, store=str(store),
                 credential_store=str(credentials), build=provenance(build, output),
                 harness=harness(), source=source_identity(), image_bytes=IMAGE_BYTES, tools=tools(output))
    write(destination, value)
    return fingerprint(value)


@contextlib.contextmanager
def creation_signals():
    cancelled = False

    def interrupt(_number, _frame):
        nonlocal cancelled
        if not cancelled:
            cancelled = True
            raise ValueError("seed_interrupted")

    handlers = {number: signal.signal(number, interrupt)
                for number in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM)}
    try:
        yield
    finally:
        for number, handler in handlers.items():
            signal.signal(number, handler)


@creation_signals()
def create(plan_path, approval, boot=None):
    from seed_vm import boot_seed
    from storage import persistent

    value = load(plan_path)
    require(fingerprint(value) == approval, "seed_plan_not_approved")
    require(set(value) == {"schema", "output", "profile", "store", "credential_store", "build",
                           "harness", "source", "image_bytes", "tools"}
            and value["schema"] == SCHEMA and value["image_bytes"] == IMAGE_BYTES,
            "seed_plan_invalid")
    output = Path(value["output"])
    require(value["source"] == source_identity() and value["harness"] == harness(), "seed_source_changed")
    require(value["build"] == provenance(output / "fs-compare/build-provenance.json", output),
            "seed_build_mismatch")
    store = persistent(private_directory(value["store"]))
    master = persistent(private_directory(value["credential_store"]))
    outside(master, [ROOT, output, store])
    outside(store, [ROOT, output, master])
    safe_environment(output)
    require(value["tools"] == tools(output), "seed_host_tools_changed")
    require(shutil.disk_usage(store).free >= 2 * IMAGE_BYTES, "seed_insufficient_space")
    identifier = secrets.token_hex(16)
    stage = store / (".creating-" + identifier)
    target = store / identifier
    credential = master / (identifier + ".json")
    image = stage / "sdcard.img"
    published = False
    boot = boot or boot_seed
    try:
        stage.mkdir(mode=0o700)
        subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--",
                        str(output / "images/sdcard.img"), str(image)], check=True)
        os.chmod(image, 0o600)
        require(digest(image) == value["build"]["files"]["images/sdcard.img"], "seed_source_image_changed")
        with image.open("r+b") as stream:
            require(stream.seek(0, os.SEEK_END) <= IMAGE_BYTES, "seed_source_image_size")
            stream.truncate(IMAGE_BYTES)
        dtb = stage / "boot.dtb"
        profile_dtb(output, value["profile"], dtb)
        first = boot(image, output, credential, True, stage / "initial.log", dtb)
        facts_valid(first)
        with image.open("rb") as stream:
            os.fsync(stream.fileno())
        sha = digest(image)
        os.chmod(image, 0o400)
        with tempfile.TemporaryDirectory(prefix=".cold-", dir=store) as temporary:
            cold = Path(temporary) / "sdcard.img"
            subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--", str(image), str(cold)], check=True)
            os.chmod(cold, 0o600)
            require(digest(cold) == sha, "seed_cold_clone_hash")
            second = boot(cold, output, credential, False, stage / "cold.log", dtb)
        require(first == second and digest(image) == sha, "seed_cold_state_mismatch")
        proofs = {}
        for name in ("initial", "cold"):
            path = stage / (name + ".json")
            write(path, dict(facts=first, authenticated=True, unmounted=True, qmp_quit=True,
                             reaped=True, returncode=0, image_sha256=sha,
                             log_sha256=digest(stage / (name + ".log"))))
            proofs[name] = digest(path)
        result = dict(schema=SCHEMA, id=identifier, profile=value["profile"], build=value["build"],
                      harness=value["harness"], image=dict(sha256=sha, bytes=IMAGE_BYTES), facts=first,
                      proofs=proofs, credential_ref=identifier, approval=approval,
                      boot=dict(dtb_sha256=digest(dtb), tools=value["tools"]),
                      creator=dict(commit=value["source"]["commit"], uid=os.getuid(), created_ns=time.time_ns()))
        manifest_valid(result)
        write(stage / "manifest.json", result)
        manifest_sha256 = fingerprint(result)
        secret = load(credential)
        for path in stage.iterdir():
            if path != image:
                data = path.read_bytes()
                key = secret["recovery"].encode()
                groups = [key[start:start + 4] for start in range(0, 32, 4)]
                require(secret["pin"].encode() not in data
                        and not re.search(rb"[\s-]*".join(groups), data, re.I), "seed_privacy")
        for path in stage.iterdir():
            os.chmod(path, 0o400)
            with path.open("rb") as stream:
                os.fsync(stream.fileno())
        sync_directory(master)
        sync_directory(stage)
        os.chmod(stage, 0o500)
        os.rename(stage, target)
        sync_directory(store)
        published = True
        return dict(id=identifier, manifest_sha256=manifest_sha256)
    finally:
        if not published:
            for number in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
                signal.signal(number, signal.SIG_IGN)
            if target.exists() and not stage.exists():
                os.rename(target, stage)
            credential.unlink(missing_ok=True)
            if stage.exists():
                os.chmod(stage, 0o700)
                for path in stage.iterdir():
                    if path.suffix != ".log":
                        path.unlink()
                os.rename(stage, store / (".failed-" + identifier))
                sync_directory(store)


def select(catalog, profile, output):
    value = load(catalog)
    require(set(value) == {"schema", "profiles"} and value["schema"] == SCHEMA
            and set(value["profiles"]) == set(PROFILES), "seed_catalog_invalid")
    selected = value["profiles"][profile]
    require(set(selected) == {"directory", "manifest_sha256"}, "seed_catalog_invalid")
    require(Path(selected["directory"]).is_absolute(), "seed_catalog_path")
    manifest = verify(selected["directory"], selected["manifest_sha256"], output)
    require(manifest["profile"] == profile, "seed_profile_mismatch")
    return selected, manifest


def working_credentials(directory, manifest, store, destination, archive_roots):
    import supervisor

    store = private_directory(store)
    outside(store, [ROOT, directory, *archive_roots])
    private_directory(Path(destination).parent)
    outside(destination, [ROOT, directory, *archive_roots])
    identifier = manifest["credential_ref"]
    require(ID.fullmatch(identifier) is not None, "seed_credential_reference")
    secret = supervisor.credentials(store / (identifier + ".json"), Path(directory), False,
                                    supervisor.serial_helpers())
    write(destination, dict(pin=secret.pin.decode(), recovery=secret.recovery.decode()))


def trial(catalog, output, run, credential_store, credential_file, profile):
    import storage

    safe_environment(output)
    selected, manifest = select(catalog, profile, output)
    if os.environ.get("FSCMP_ENVIRONMENT_FILE"):
        approved = load(os.environ["FSCMP_ENVIRONMENT_FILE"])["seed"]
        require(approved["catalog_sha256"] == digest(catalog)
                and approved["profiles"][profile] == dict(manifest_sha256=selected["manifest_sha256"],
                                                          id=manifest["id"], image=manifest["image"]),
                "seed_approved_environment_mismatch")
    run = Path(run)
    outside(selected["directory"], [run.parent, output, storage.archive_root(run)])
    os.chmod(run, 0o700)
    clone(selected["directory"], selected["manifest_sha256"], output,
          run / "sdcard.img", run / "seed-origin.json")
    write(run / "seed-manifest.json", manifest)
    working_credentials(selected["directory"], manifest, credential_store, credential_file,
                        [run.parent, output, storage.archive_root(run)])


def trial_contract(run):
    run = Path(run)
    manifest = load(run / "seed-manifest.json")
    manifest_valid(manifest)
    facts = manifest["facts"]
    part = facts["partitions"][4]
    with regular(run / "sdcard.img", 0o600) as fd:
        os.lseek(fd, part["start"] * 512, os.SEEK_SET)
        sha = hashlib.sha256()
        remaining = part["sectors"] * 512
        while remaining:
            chunk = os.read(fd, min(remaining, 1024 ** 2))
            require(bool(chunk), "seed_trial_rootfs_truncated")
            sha.update(chunk)
            remaining -= len(chunk)
        facts["rootfs"]["A"] = sha.hexdigest()
    nonce = secrets.token_hex(16)
    write(run / "seed-contract.json", dict(schema=SCHEMA, nonce=nonce, facts=facts, boot=manifest["boot"]))
    return nonce


def matrix_attempts(directory):
    from preflight import registry
    paths, configs, variants = registry()
    tests = "|".join(re.escape(row["test"]) for row in paths)
    configurations = "|".join(map(re.escape, (*configs, *variants)))
    pattern = re.compile(re.escape(directory.name) + rf"-(?:{tests})-(?:{configurations})-r[1-9][0-9]*-[0-9]+(?:\.host\.log)?")
    return [path for path in directory.parent.iterdir() if pattern.fullmatch(path.name)]


def matrix_identity(directory, catalog, commit=True, environment=None):
    from supervisor import atomic_write
    directory = Path(directory)
    current = dict(schema=SCHEMA, catalog_sha256=digest(catalog) if catalog else None)
    saved = directory / "seed-identity.json"
    sources = matrix_attempts(directory)
    summary = directory / "matrix-summary.csv"
    with summary.open() if summary.exists() else contextlib.nullcontext([]) as stream:
        history = bool(sources) or bool(list(csv.DictReader(stream)))
    require(not saved.is_symlink(), "seed_matrix_identity_invalid")
    previous = load(saved) if saved.exists() else None
    if previous is not None:
        require(previous == current or not history, "seed_matrix_identity_mismatch")
    elif history:
        prior = directory.with_name(directory.name + ".preflight") / "environment.json"
        seeded = prior.exists() and load(prior).get("seed") is not None
        seeded = seeded or any((source / name).exists() for source in sources
                               for name in ("seed-origin.json", "seed-manifest.json"))
        require(not catalog and not seeded, "seed_matrix_identity_missing")
    if not commit:
        return
    if environment is not None:
        approved = load(environment).get("seed")
        approved = approved["catalog_sha256"] if approved is not None else None
        require(approved == current["catalog_sha256"], "seed_matrix_catalog_changed_after_preflight")
    if previous == current:
        return
    atomic_write(saved, canonical(current))
    sync_directory(directory)


def dispose(directory, expected, master_store, confirmation):
    directory = private_directory(directory, readonly=True)
    master_store = private_directory(master_store)
    require(digest(directory / "manifest.json") == expected, "seed_manifest_hash_mismatch")
    value = load(directory / "manifest.json")
    manifest_valid(value)
    require(confirmation == value["id"] == directory.name, "seed_dispose_not_approved")
    outside(master_store, [ROOT, directory])
    master = master_store / (value["id"] + ".json")
    with regular(master, 0o600):
        pass
    retired = directory.with_name(".retiring-" + directory.name)
    os.rename(directory, retired)
    sync_directory(directory.parent)
    master.unlink()
    sync_directory(master_store)
    os.chmod(retired, 0o700)
    shutil.rmtree(retired)
    sync_directory(directory.parent)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    start = commands.add_parser("build-start")
    start.add_argument("path", type=Path)
    start.add_argument("output", type=Path)
    finish = commands.add_parser("build-finish")
    finish.add_argument("start", type=Path)
    finish.add_argument("output", type=Path)
    prepare = commands.add_parser("plan")
    for name in ("output-dir", "build-provenance", "seed-store", "credential-store", "out"):
        prepare.add_argument("--" + name, type=Path, required=True)
    prepare.add_argument("--profile", choices=PROFILES, required=True)
    generate = commands.add_parser("create")
    generate.add_argument("--plan", type=Path, required=True)
    generate.add_argument("--confirm-plan-sha256", required=True)
    for name in ("verify", "clone"):
        command = commands.add_parser(name)
        command.add_argument("--seed", type=Path, required=True)
        command.add_argument("--expect-manifest-sha256", required=True)
        command.add_argument("--output-dir", type=Path, required=True)
        if name == "clone":
            command.add_argument("--destination", type=Path, required=True)
            command.add_argument("--receipt", type=Path, required=True)
            command.add_argument("--copy-mode", choices=("auto", "reflink", "copy"), default="auto")
    prepare_trial = commands.add_parser("trial")
    for name in ("catalog", "output-dir", "run", "credential-store", "credential-file"):
        prepare_trial.add_argument("--" + name, type=Path, required=True)
    prepare_trial.add_argument("--profile", choices=PROFILES, required=True)
    contract = commands.add_parser("contract")
    contract.add_argument("run", type=Path)
    matrix = commands.add_parser("matrix-identity")
    matrix.add_argument("directory", type=Path)
    matrix.add_argument("--commit", action="store_true")
    matrix.add_argument("--environment", type=Path)
    retire = commands.add_parser("dispose")
    retire.add_argument("--seed", type=Path, required=True)
    retire.add_argument("--expect-manifest-sha256", required=True)
    retire.add_argument("--credential-store", type=Path, required=True)
    retire.add_argument("--confirm-id", required=True)
    args = parser.parse_args()
    if args.operation == "build-start":
        provenance_start(args.path, args.output)
    elif args.operation == "build-finish":
        provenance_finish(args.start, args.output)
    elif args.operation == "plan":
        print(plan(args.output_dir, args.build_provenance, args.profile, args.seed_store,
                   args.credential_store, args.out))
    elif args.operation == "create":
        print(json.dumps(create(args.plan, args.confirm_plan_sha256), sort_keys=True))
    elif args.operation == "verify":
        print(verify(args.seed, args.expect_manifest_sha256, args.output_dir)["id"])
    elif args.operation == "clone":
        clone(args.seed, args.expect_manifest_sha256, args.output_dir, args.destination,
              args.receipt, {"auto": "auto", "reflink": "always", "copy": "never"}[args.copy_mode])
    elif args.operation == "trial":
        trial(args.catalog, args.output_dir, args.run, args.credential_store, args.credential_file,
              args.profile)
    elif args.operation == "contract":
        print(trial_contract(args.run))
    elif args.operation == "matrix-identity":
        matrix_identity(args.directory, os.environ.get("FSCMP_SEED_CATALOG"),
                        commit=args.commit, environment=args.environment)
    elif args.operation == "dispose":
        dispose(args.seed, args.expect_manifest_sha256, args.credential_store, args.confirm_id)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        reason = str(error) if re.fullmatch(r"seed_[a-z_]+", str(error)) else "seed_io_or_format_failure"
        print(f"seed: {reason} / 生成・検証を拒否しました。",
              file=sys.stderr)
        sys.exit(1)
