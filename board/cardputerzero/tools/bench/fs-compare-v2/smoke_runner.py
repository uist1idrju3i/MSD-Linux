#!/usr/bin/env python3
"""Approved, process-isolated smoke workers; only the parent publishes coverage."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import uuid

import parallel_resources as resources
import preflight
import rootfs_cache
import smoke_profile
import seed
import storage
from supervisor import load_json, write_json


HERE = Path(__file__).resolve().parent
SCHEMA = "fs-compare-smoke-plan/1"
RESULT = "fs-compare-parallel-result/1"
DOCKER_CLI_ENVIRONMENT = (
    "PATH", "HOME", "USER", "LOGNAME", "XDG_RUNTIME_DIR", "SSH_AUTH_SOCK",
    "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_CERT_PATH", "DOCKER_DEFAULT_PLATFORM",
    "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_API_VERSION", "DOCKER_CUSTOM_HEADERS",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "no_proxy",
)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def read_plan(path):
    paths, _, _ = preflight.registry()
    selected = {entry["path"]: entry for entry in paths}
    rows = []
    for line in Path(path).resolve(strict=True).read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        fields = line.split("\t")
        if len(fields) != 3:
            raise ValueError("smoke plan requires config, path and repetition")
        config, path_id, repetition = fields
        if path_id not in selected or not re.fullmatch(r"[1-9][0-9]*", repetition):
            raise ValueError("unknown smoke path or invalid repetition")
        preflight.validate(config, selected[path_id]["test"])
        if tuple(fields) in rows:
            raise ValueError("duplicate smoke case")
        rows.append(tuple(fields))
    if not rows:
        raise ValueError("empty smoke plan")
    return rows


def docker_environment():
    environment = {key: os.environ[key] for key in DOCKER_CLI_ENVIRONMENT if key in os.environ}
    environment.setdefault("PATH", "/usr/bin:/bin")
    environment.setdefault("HOME", "")
    return environment


def docker(arguments, runner=subprocess.run):
    return runner(["docker", *arguments], check=True, capture_output=True, text=True,
                  env=docker_environment()).stdout


def available_memory():
    values = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
    available = int(values["MemAvailable"].split()[0]) * 1024
    maximum = Path("/sys/fs/cgroup/memory.max")
    current = Path("/sys/fs/cgroup/memory.current")
    if maximum.exists() and maximum.read_text().strip() != "max":
        available = min(available, int(maximum.read_text()) - int(current.read_text()))
    return available


def platform_name(value):
    return "/".join(value[key] for key in ("Os", "Architecture", "Variant") if value[key])


def resolve_image(image):
    requested = os.environ.get("DOCKER_DEFAULT_PLATFORM", "")
    platforms = None
    if "@sha256:" in image and not requested:
        manifest = json.loads(docker(["manifest", "inspect", image]))
        if not isinstance(manifest, dict):
            raise ValueError("invalid image manifest")
        if "manifests" in manifest:
            entries = manifest["manifests"]
            if not isinstance(entries, list) or not entries:
                raise ValueError("empty or invalid image index")
            platforms = set()
            for entry in entries:
                if not isinstance(entry, dict):
                    raise ValueError("invalid image index entry")
                annotations = entry.get("annotations", {})
                if not isinstance(annotations, dict):
                    raise ValueError("invalid image index annotations")
                if annotations.get("vnd.docker.reference.type") == "attestation-manifest":
                    continue
                selected = entry.get("platform", {})
                if (not isinstance(selected, dict)
                        or any(not isinstance(selected.get(key), str) or selected[key] in ("", "unknown")
                               for key in ("os", "architecture"))
                        or not isinstance(selected.get("variant", ""), str)
                        or entry.get("mediaType") in (
                            "application/vnd.oci.image.index.v1+json",
                            "application/vnd.docker.distribution.manifest.list.v2+json")):
                    raise ValueError("unknown or nested platform requires DOCKER_DEFAULT_PLATFORM")
                platforms.add((selected["os"], selected["architecture"], selected.get("variant", "")))
            if len(platforms) != 1:
                raise ValueError("multiple or unknown platforms require DOCKER_DEFAULT_PLATFORM")
        elif (manifest.get("schemaVersion") != 2 or not isinstance(manifest.get("config"), dict)
              or not re.fullmatch(r"sha256:[0-9a-f]{64}", str(manifest["config"].get("digest", "")))):
            raise ValueError("unrecognized image manifest; specify DOCKER_DEFAULT_PLATFORM")
    arguments = ["image", "inspect", "--format", "{{json .}}"]
    if requested:
        arguments += ["--platform", requested]
    value = json.loads(docker([*arguments, image]))
    if not isinstance(value, dict) or not re.fullmatch(r"sha256:[0-9a-f]{64}", str(value.get("Id", ""))):
        raise ValueError("image inspection must identify a single immutable image")
    actual = {key: value.get(key, "") for key in ("Os", "Architecture", "Variant")}
    if any(not isinstance(part, str) or (part and not re.fullmatch(r"[a-z0-9_.-]+", part))
           for part in actual.values()) or any(actual[key] in ("", "unknown") for key in ("Os", "Architecture")):
        raise ValueError("invalid image platform")
    if platforms is not None:
        selected = next(iter(platforms))
        if ((actual["Os"], actual["Architecture"]) != selected[:2]
                or (actual["Variant"] and selected[2] and actual["Variant"] != selected[2])):
            raise ValueError("resolved image platform differs from index")
    return dict(image_id=value["Id"], image_platform=actual)


def resource_check(value, jobs, allowed=None, memory=None, engine=None):
    if value.get("schema") != "fs-compare-worker-resources/1":
        raise ValueError("unknown resource schema")
    if not re.fullmatch(r"(?:sha256:|[^@\s]+@sha256:)[0-9a-f]{64}", value["image"]):
        raise ValueError("development image must be pinned by digest")
    workers = value["workers"]
    if not 1 <= jobs == len(workers):
        raise ValueError("one explicit resource assignment per worker required")
    allowed = set(os.sched_getaffinity(0) if allowed is None else allowed)
    used = set(value["host_cpus"])
    if not used or not used <= allowed:
        raise ValueError("host CPU reservation unavailable")
    memory_total = storage.positive(value["host_memory_bytes"])
    paths = []
    for worker in workers:
        cpus = worker["cpus"]
        if (not cpus or any(type(cpu) is not int for cpu in cpus)
                or len(set(cpus)) != len(cpus) or set(cpus) & used or not set(cpus) <= allowed):
            raise ValueError("overlapping or unavailable worker cpuset")
        used.update(cpus)
        if worker["memory_bytes"] < 2 * storage.GIB or worker.get("quota_bytes") is not None:
            raise ValueError("worker requires at least 2 GiB RAM; quota enforcement is not configured")
        memory_total += storage.positive(worker["memory_bytes"])
        storage.positive(worker["disk_bytes"])
        path = storage.persistent(worker["directory"])
        if str(path) != worker["directory"] or path.exists():
            raise ValueError("worker directory must be new and canonical")
        paths.append(path)
    archive = storage.persistent(value["archive"])
    ledger = storage.persistent(value["ledger"])
    if str(archive) != value["archive"] or str(ledger) != value["ledger"]:
        raise ValueError("canonical absolute archive and ledger paths required")
    if archive == ledger or archive in ledger.parents or ledger in archive.parents:
        raise ValueError("archive and ledger paths overlap")
    if not archive.parent.is_dir() or not ledger.parent.is_dir():
        raise ValueError("archive and ledger parents must exist")
    for index, path in enumerate(paths):
        if not path.parent.is_dir() or any(path == other or path in other.parents or other in path.parents
                                          for other in [*paths[:index], archive, ledger]):
            raise ValueError("worker, archive and ledger paths must be independent")
    if memory_total > (available_memory() if memory is None else memory):
        raise ValueError("insufficient host RAM")
    engine = json.loads(docker(["info", "--format", "{{json .}}"])) if engine is None else engine
    if str(engine.get("CgroupVersion")) != "2" or any(
            "No memory limit" in warning or "No cpuset" in warning
            for warning in engine.get("Warnings") or []):
        raise ValueError("Docker cgroup v2 CPU and memory enforcement required")
    return dict(engine_id=engine["ID"], rootless=any("rootless" in item
                for item in engine.get("SecurityOptions", [])),
                disk_isolation="not-strict-no-quota", quota_bytes=None)


def inspect_environment(output, value, variables, mounts, policy):
    arguments = ["run", "--rm", "--pull", "never", "--platform", value["platform"],
                 "--network", "none", "--read-only", "--cap-drop", "ALL",
                 "--security-opt", "no-new-privileges", "--tmpfs", "/tmp:rw,nosuid,nodev"]
    arguments += ["--user", "0:0" if policy["rootless"] else f"{os.getuid()}:{os.getgid()}"]
    for source in mounts:
        arguments += ["--mount", f"type=bind,source={source},target={source},readonly"]
    for key, val in variables.items():
        arguments += ["--env", f"{key}={val}"]
    arguments += ["--env", f"FSCMP_ARCHIVE_DIR={value['archive']}",
                  value["image"], "python3", str(HERE / "smoke_runner.py"), "inspect", str(output),
                  "--run-directory", str(Path(value["workers"][0]["directory"]) / "probe")]
    return json.loads(docker(arguments))


def seed_mounts(catalog, roots):
    value = load_json(catalog)
    if (not isinstance(value, dict) or set(value) != {"schema", "profiles"}
            or value["schema"] != seed.SCHEMA or set(value["profiles"]) != set(seed.PROFILES)):
        raise ValueError("invalid seed catalog")
    mounts = []
    for selected in value["profiles"].values():
        if (set(selected) != {"directory", "manifest_sha256"}
                or not seed.HEX.fullmatch(selected["manifest_sha256"])):
            raise ValueError("invalid seed catalog entry")
        directory = seed.private_directory(selected["directory"], readonly=True)
        if str(directory) != selected["directory"]:
            raise ValueError("canonical absolute seed path required")
        seed.outside(directory, roots)
        mounts.append(str(directory))
    return mounts


def create_plan(rows, value, output, jobs, inspect=inspect_environment):
    output = Path(output).resolve(strict=True)
    policy = resource_check(value, jobs)
    image = resolve_image(value["image"])
    build = rootfs_cache.reuse_build(output)
    paths = preflight.registry()[0]
    cases = []
    for config, path_id, repetition in rows:
        selected = next(path for path in paths if path["path"] == path_id)
        cases.append(dict(config=config, path=selected, repetition=repetition,
                          expected=value.get("expected", {}).get(f"{config}/{path_id}/{repetition}", "pass")))
    if not cases or any(case["expected"] not in ("pass", "unsupported", "skipped") for case in cases):
        raise ValueError("unknown expected outcome")
    variables = dict(PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                     LC_ALL="C", PYTHONUNBUFFERED="1", FSCMP_SMOKE="1")
    mounts = [str(preflight.ROOT), str(output)]
    for name in ("FSCMP_SEED_CATALOG", "FSCMP_SEED_CREDENTIAL_STORE"):
        if os.environ.get(name):
            path = Path(os.environ[name]).resolve(strict=True)
            variables[name] = str(path)
            mounts.append(str(path))
    if "FSCMP_SEED_CATALOG" in variables:
        mounts += seed_mounts(variables["FSCMP_SEED_CATALOG"], [
            preflight.ROOT, output, value["archive"], *(worker["directory"] for worker in value["workers"])])
    cache = Path(value["rootfs_cache"]).resolve(strict=True)
    if not cache.is_dir() or str(cache) != value["rootfs_cache"]:
        raise ValueError("derived rootfs cache required")
    variables.update(FSCMP_ROOTFS_CACHE=str(cache), FSCMP_CACHE_IMAGE=value["image"])
    mounts.append(str(cache))
    cache_keys = {}
    template = rootfs_cache.inputs(output / "images/rootfs.squashfs", output, "", value["image"])
    for config in sorted({case["config"] for case in cases}):
        metadata = dict(template, row=rootfs_cache.configuration_row(config))
        artifact = rootfs_cache.cached(cache, metadata)
        cache_keys[config] = dict(key=rootfs_cache.key(metadata), sha256=rootfs_cache.digest(artifact))
    for worker in value["workers"]:
        mutable = Path(worker["directory"])
        if mutable.is_relative_to(output) or mutable.is_relative_to(cache):
            raise ValueError("worker may not modify shared build or cache")
    selected = dict(value, image=image["image_id"], platform=platform_name(image["image_platform"]))
    env = inspect(output, selected, variables, sorted(set(mounts)), policy)
    minimum = 10 * storage.GIB + 3 * storage.positive(env["capacity_rootfs_bytes"]) + smoke_profile.load()["log_limit"]
    if any(worker["disk_bytes"] < minimum for worker in value["workers"]):
        raise ValueError(f"worker disk reservation below conservative floor: {minimum}")
    identity = dict(plan_sha256=hashlib.sha256(preflight.plan_bytes(rows)).hexdigest(),
                    environment=env, profile_sha256=smoke_profile.fingerprint(),
                    build=build,
                    seed=env.get("seed", "fresh"), image=value["image"], rootfs_cache=cache_keys, **image)
    return dict(schema=SCHEMA, jobs=jobs, cases=cases, resources=value, policy=policy,
                output=str(output), identity=identity, variables=variables,
                read_only_mounts=sorted(set(mounts)))


def container_command(name, plan, worker, task):
    value = plan["resources"]
    root = Path(worker["directory"])
    command = ["create", "--pull", "never", "--platform", platform_name(plan["identity"]["image_platform"]),
               "--name", name, "--network", "none", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges", "--read-only",
               "--cpuset-cpus", ",".join(map(str, worker["cpus"])),
               "--memory", str(worker["memory_bytes"]), "--memory-swap", str(worker["memory_bytes"]),
               "--pids-limit", "256", "--user",
               "0:0" if plan["policy"]["rootless"] else f"{os.getuid()}:{os.getgid()}",
               "--tmpfs", f"/tmp:rw,nosuid,nodev,mode=1777,size={worker['memory_bytes'] // 4}",
               "--workdir", str(root / "scratch")]
    for source in plan["read_only_mounts"]:
        command += ["--mount", f"type=bind,source={source},target={source},readonly"]
    for source in (root, Path(value["archive"])):
        command += ["--mount", f"type=bind,source={source},target={source}"]
    variables = dict(plan["variables"], TMPDIR="/tmp", HOME="/tmp",
                     OUTPUT_DIR=plan["output"], QEMU_LOG_DIR=str(root / "output"),
                     FSCMP_ARCHIVE_DIR=value["archive"],
                     FSCMP_WORKER_ID="cpus-" + "-".join(map(str, worker["cpus"])),
                     FSCMP_ENVIRONMENT_FILE=str(root / "environment.json"),
                     FSCMP_PLAN_FILE=str(root / "requested-plan.tsv"))
    if any(key in variables for key in DOCKER_CLI_ENVIRONMENT if key not in ("PATH", "HOME")):
        raise ValueError("Docker client environment may not be forwarded to workers")
    for key, val in sorted(variables.items()):
        if "," in key or "\n" in val:
            raise ValueError("invalid worker environment")
        command += ["--env", f"{key}={val}"]
    command += [plan["identity"]["image_id"], "python3", str(HERE / "smoke_runner.py"), "worker", str(task)]
    return command


def stopped(name):
    state = json.loads(docker(["inspect", "--format", "{{json .State}}", name]))
    return state.get("Running") is False and state.get("Pid") == 0


def interrupt(signum, _frame):
    raise InterruptedError(f"smoke interrupted by signal {signum}")


def reserve(state, ledger, requests, **limits):
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGHUP, signal.SIGINT, signal.SIGTERM})
    try:
        resources.reserve(ledger, state["owner"], requests, **limits)
        state["reserved"] = True
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)


def dispose(state, ledger, kill=False):
    try:
        if state["created"]:
            if kill and not stopped(state["name"]):
                docker(["kill", state["name"]])
            if state["process"] is not None:
                state["process"].wait(timeout=30)
            if not stopped(state["name"]):
                raise ValueError("container not proven reaped; reservation retained")
        if state["reserved"]:
            resources.release(ledger, state["owner"], True)
            state["reserved"] = False
        if state["created"]:
            docker(["rm", state["name"]])
            state["created"] = False
    finally:
        if state["log"] is not None:
            state["log"].close()


def run(plan, directory, rows, confirmation):
    if plan.get("schema") != SCHEMA or fingerprint(plan) != confirmation:
        raise ValueError("approved plan hash mismatch")
    if hashlib.sha256(preflight.plan_bytes(rows)).hexdigest() != plan["identity"]["plan_sha256"]:
        raise ValueError("requested plan changed")
    policy = resource_check(plan["resources"], plan["jobs"])
    if policy != plan["policy"] or create_plan(rows, plan["resources"], plan["output"], plan["jobs"]) != plan:
        raise ValueError("approved inputs or resource policy changed")
    directory = storage.persistent(directory)
    mutable = [Path(worker["directory"]) for worker in plan["resources"]["workers"]]
    mutable += [Path(plan["resources"][name]) for name in ("archive", "ledger")]
    if any(directory == path or directory in path.parents or path in directory.parents for path in mutable):
        raise ValueError("parent publication directory must be outside worker mounts")
    directory.mkdir(parents=True, exist_ok=False)
    archive = Path(plan["resources"]["archive"])
    archive.mkdir(exist_ok=True)
    write_json(directory / "approved-plan.json", plan)
    groups = {}
    for case in plan["cases"]:
        groups.setdefault(case["config"], []).append(case)
    queue = list(groups.values())
    active, results = {}, []
    ledger = Path(plan["resources"]["ledger"])
    parent_owner = f"parent-{uuid.uuid4().hex}"
    parent = dict(owner=parent_owner, reserved=False)
    handlers = {sig: signal.signal(sig, interrupt) for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)}
    try:
        reserve(parent, ledger, {}, cpus=plan["resources"]["host_cpus"],
                memory=plan["resources"]["host_memory_bytes"], ram_free=available_memory())
        workers = []
        for index, worker in enumerate(plan["resources"]["workers"]):
            root = Path(worker["directory"])
            root.mkdir(mode=0o700)
            for name in ("scratch", "output"):
                (root / name).mkdir()
            write_json(root / "environment.json", plan["identity"]["environment"])
            (root / "requested-plan.tsv").write_bytes(preflight.plan_bytes(rows))
            workers.append((index, worker))
        while queue or active:
            for index, worker in workers:
                if not queue or index in active:
                    continue
                cases = queue.pop(0)
                owner = f"smoke-{uuid.uuid4().hex}"
                name = owner
                root = Path(worker["directory"])
                task = root / f"{owner}.json"
                state = dict(name=name, owner=owner, worker=worker, process=None, log=None,
                             created=False, reserved=False)
                active[index] = state
                reserve(state, ledger, {str(root): worker["disk_bytes"],
                                        str(archive): worker["disk_bytes"]},
                        cpus=worker["cpus"], memory=worker["memory_bytes"],
                        ram_free=available_memory())
                write_json(task, dict(cases=cases, worker=worker, identity=plan["identity"],
                                     environment=plan["identity"]["environment"],
                                     result=str(root / f"{owner}.result.json"), output=plan["output"]))
                docker(container_command(name, plan, worker, task))
                state["created"] = True
                log = (root / f"{owner}.log").open("x")
                state["log"] = log
                state["process"] = subprocess.Popen(["docker", "start", "--attach", name], stdout=log,
                                                      stderr=subprocess.STDOUT,
                                                      env=docker_environment())
                state["result"] = root / f"{owner}.result.json"
            completed = [index for index, state in active.items()
                         if state["process"] is not None and state["process"].poll() is not None]
            for index in completed:
                state = active[index]
                state["process"].wait()
                if not stopped(state["name"]):
                    raise ValueError("worker container not proven stopped")
                if state["process"].returncode:
                    raise ValueError(f"smoke worker failed; see {state['name']}")
                value = load_json(state["result"])
                if value["identity"] != plan["identity"] or value["cases"] != groups[value["config"]]:
                    raise ValueError("worker result identity mismatch")
                from compare import indexed
                indexed(dict(schema=RESULT, complete=True, cases=value["cases"],
                             records=value["records"], identity=plan["identity"]), len(value["cases"]))
                results.extend(value["records"])
                write_json(directory / "smoke-coverage.json",
                           dict(schema=RESULT, jobs=plan["jobs"], identity=plan["identity"], cases=plan["cases"],
                                complete=False, records=results))
                dispose(state, ledger)
                del active[index]
            if not completed and active:
                time.sleep(0.05)
    finally:
        for sig in handlers:
            signal.signal(sig, signal.SIG_IGN)
        cleanup_errors = []
        for state in active.values():
            try:
                dispose(state, ledger, kill=True)
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
                cleanup_errors.append(f"{state['owner']}: {error}")
        if not cleanup_errors and parent["reserved"]:
            try:
                resources.release(ledger, parent_owner, True)
            except (OSError, ValueError, KeyError, TypeError) as error:
                cleanup_errors.append(f"{parent_owner}: {error}")
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
        if cleanup_errors:
            raise ValueError(f"worker cleanup failed; reservations retained: {cleanup_errors}")
    write_json(directory / "smoke-coverage.json",
               dict(schema=RESULT, jobs=plan["jobs"], identity=plan["identity"], cases=plan["cases"],
                    complete=True, records=results))
    return directory / "smoke-coverage.json"


def worker(task_path):
    task = load_json(task_path)
    worker = task["worker"]
    if set(os.sched_getaffinity(0)) != set(worker["cpus"]):
        raise ValueError("worker cpuset not enforced")
    maximum = Path("/sys/fs/cgroup/memory.max").read_text().strip()
    if maximum == "max" or int(maximum) > worker["memory_bytes"]:
        raise ValueError("worker RAM limit not enforced")
    root = Path(worker["directory"])
    records, excluded = [], False
    sampler = resources.Sampler([root / "scratch", root / "output", Path("/tmp")], task["identity"])
    shared = [Path(os.environ["FSCMP_ARCHIVE_DIR"]), Path(os.environ["FSCMP_ROOTFS_CACHE"])]
    shared_before = resources.usage(shared)
    try:
        with sampler:
            for case in task["cases"]:
                identity = {key: case[key] for key in ("config", "repetition", "expected")}
                identity["path"] = case["path"]["path"]
                if excluded:
                    records.append(dict(**identity, skipped="known-unsupported"))
                    continue
                directory = root / "output" / f"case-{uuid.uuid4().hex}"
                directory.mkdir()
                record = preflight._run_probe(directory, case["config"], case["path"],
                                               task["environment"], Path(task["output"]))
                record.update(repetition=case["repetition"], path_definition=case["path"],
                              expected=case["expected"])
                records.append(record)
                if not record["ok"] and not record["unsupported"]:
                    raise ValueError("unexplained smoke failure")
                excluded = bool(record["unsupported"])
    finally:
        measurement = sampler.report()
        measurement.update(worker=worker, shared_before=shared_before, shared_after=resources.usage(shared),
                           shared_scope="whole-shared-store-not-worker")
        write_json(root / f"{Path(task_path).stem}.measurement.json", measurement)
    write_json(task["result"], dict(identity=task["identity"], cases=task["cases"],
                                   config=task["cases"][0]["config"], records=records))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("worker", "inspect"))
    parser.add_argument("task", type=Path)
    parser.add_argument("--run-directory", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "worker":
            worker(args.task)
        else:
            value = preflight.environment(args.task, run_directory=args.run_directory)
            value["capacity_rootfs_bytes"] = storage.unpacked_size(args.task)
            print(json.dumps(value))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"fs-compare-smoke: {error}", file=sys.stderr)
        sys.exit(1)
