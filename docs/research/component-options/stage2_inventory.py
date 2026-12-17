"""Collect and verify effective build evidence from an isolated product build."""

import argparse
from collections import Counter, defaultdict
import gzip
from hashlib import file_digest, sha256
import json
import lzma
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from stage2_trace import COMPILER, command_kind, command_output, cwd_path, trace_execs


ELF = b"\x7fELF"
CONFIG_FILES = {
    "config.log", "config.status", "CMakeCache.txt", "compile_commands.json",
    "intro-buildoptions.json", "meson-log.txt", "link.txt", "cross-compilation.conf",
    "configdata.pm", "build.ninja",
}
ARTIFACTS = ("Image", "kernel8.img", "rootfs.squashfs", "rootfs.tar", "sdcard.img",
             "boot.vfat", "bootsel.vfat", "bcm2710-rpi-cm0.dtb", "bcm2710-rpi-3-b.dtb",
             "msd-update.raucb")


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def summarize(domains):
    return {name: {"count": len(rows), "sha256": sha256(canonical(rows).encode()).hexdigest()}
            for name, rows in sorted(domains.items())}


def snapshot(domains):
    return {
        **summarize(domains),
        "principal-images": {name: domains["artifacts"][name] for name in ARTIFACTS
                             if name in domains["artifacts"]},
        "input-hashes": domains["inputs"],
        "elf-mapping-counts": dict(mapping_counts(domains)),
    }


def mapping_counts(domains):
    return Counter(row["mapping"]["method"] if row["mapping"] else "missing"
                   for domain in ("host-elf", "target-elf") for row in domains[domain].values())


def no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def compare(actual, expected):
    return {
        "missing": sorted(expected.keys() - actual.keys()),
        "extra": sorted(actual.keys() - expected.keys()),
        "invalid": sorted(name for name in expected.keys() & actual.keys()
                          if actual[name] != expected[name]),
    }


def trace_inventory(lines, initial_cwd, build_prefix, packages):
    domains = defaultdict(dict)
    link_outputs = defaultdict(dict)
    compile_outputs = defaultdict(dict)
    wrappers = {}
    drivers = {}
    for number, pid, cwd, program, args, previous_exec in trace_execs(lines, initial_cwd):
        path = cwd_path(cwd, program)
        package_prefix = build_prefix + "/build/"
        candidates = [cwd] if cwd.startswith(package_prefix) else [
            cwd_path(cwd, arg) for arg in [program, *args[1:]] if arg.startswith(package_prefix)]
        directories = {path.removeprefix(package_prefix).split("/", 1)[0] for path in candidates}
        directory = next(iter(directories)) if len(directories) == 1 else ""
        package, scope = packages.get(directory, ("buildroot", "build-system"))
        kind = command_kind(path, args)
        name = PurePosixPath(path).name
        driver = drivers.get(previous_exec)
        if driver and kind in {"compile", "link"} and scope == "build-system":
            package, scope = driver[:2]
        key = str(number)
        record = {"package": package, "package_scope": scope,
                  "cwd": cwd, "executable": program, "argv": args}
        if name == "install" and scope == "target" and len(args) >= 3:
            source, destination = (cwd_path(cwd, arg) for arg in args[-2:])
            if source in link_outputs and destination.startswith(build_prefix + "/target/"):
                domains["target-install-link"][key] = {
                    **record, "source": source.removeprefix(build_prefix + "/"),
                    "destination": destination.removeprefix(build_prefix + "/target/"),
                }
        if kind:
            command_scope = scope
            if kind in {"compile", "link"} and scope != "build-system":
                cross = (name.startswith("aarch64-") or "/host/opt/ext-toolchain/" in path)
                command_scope = "target" if cross else "host"
            domain = f"{command_scope}-{kind}"
            if driver and kind == "compile":
                record["driver_link"] = driver[2]
            domains[domain][key] = record
            if kind == "link" and COMPILER.fullmatch(name.removesuffix(".br_real")):
                drivers[number] = (package, scope, (domain, key))
            if output := command_output(kind, args):
                full_output = cwd_path(cwd, output)
                if kind in {"link", "compile"} and full_output.startswith(build_prefix + "/"):
                    outputs = link_outputs if kind == "link" else compile_outputs
                    outputs[full_output][name] = [domain, key]
        if name == "ccache" and driver:
            drivers[number] = driver
        if path.startswith(build_prefix + "/host/bin/") and name.startswith("aarch64-") and (
                COMPILER.fullmatch(name) or name.endswith("-cpp")):
            wrappers[pid] = (cwd, key, record)
        elif previous := wrappers.pop(pid, None):
            if path == build_prefix + "/host/bin/ccache":
                wrappers[pid] = previous
            if cwd == previous[0] and "/host/opt/ext-toolchain/bin/" in path:
                domains[f"{scope}-wrapper"][previous[1]] = {
                    "package": package, "caller": previous[2], "sdk_exec_line": key, "sdk": record,
                }
    return domains, link_outputs, compile_outputs


def package_metadata(out, packages):
    metadata = defaultdict(dict)
    owners = {"host": defaultdict(set), "target": defaultdict(set)}
    for directory, (package, scope) in sorted(packages.items()):
        tree = out / "build" / directory
        for scope_name, file in (("host", ".files-list-host.txt"), ("target", ".files-list.txt")):
            if (listing := tree / file).is_file():
                for line in listing.read_text().splitlines():
                    owner, name = line.split(",", 1)
                    owners[scope_name][name.removeprefix("./")].add(owner)
                metadata[f"{scope_name}-install-files"][listing.relative_to(out).as_posix()] = {
                    "package": package, "sha256": digest(listing),
                }
        for path in tree.rglob("*"):
            if not path.is_file() or path.is_symlink():
                continue
            if path.name in CONFIG_FILES or (path.name == ".config" and package in {"linux", "busybox"}):
                kind = f"{scope}-configure-files"
            elif path.name.startswith(".") and path.suffix == ".cmd" and package in {
                    "linux", "m5stack-cardputerzero"}:
                kind = "kernel-cmd"
            else:
                continue
            metadata[kind][path.relative_to(out).as_posix()] = {"package": package, "sha256": digest(path)}
    for path in sorted((out / "host/share/buildroot").glob("*.cmake")):
        metadata["target-configure-files"][path.relative_to(out).as_posix()] = {
            "package": "toolchain", "sha256": digest(path),
        }
    return metadata, owners


def is_elf(path):
    if path.is_symlink() or not path.is_file():
        return False
    with path.open("rb") as stream:
        return stream.read(4) == ELF


def elf_info(path, readelf):
    result = subprocess.check_output(
        [readelf, "-W", "-h", "-n", "-l", "-d", str(path)], text=True, encoding="utf-8", errors="replace")
    return {
        "build_id": next(iter(re.findall(r"Build ID: (\w+)", result)), ""),
        "machine": re.search(r"(?m)^\s*Machine:\s*(.+)$", result)[1],
        "type": re.search(r"(?m)^\s*Type:\s*(\w+)", result)[1],
        "needed": re.findall(r"Shared library: \[(.*?)\]", result),
        "interpreter": next(iter(re.findall(r"Requesting program interpreter: (.*?)\]", result)), ""),
    }


def linked_elfs(out, prefix, domains, link_outputs, compile_outputs, readelf):
    linked = defaultdict(list)
    installs = defaultdict(list)
    for key, row in domains.get("target-install-link", {}).items():
        installs[row["source"]].append((key, row))
    driver_compiles = defaultdict(set)
    for domain, records in domains.items():
        if domain.endswith("-compile"):
            for key, record in records.items():
                if ref := record.get("driver_link"):
                    driver_compiles[ref].add((domain, key))
    for path, commands in sorted(link_outputs.items()):
        relative = path.removeprefix(prefix + "/")
        local = out / relative
        if not is_elf(local):
            continue
        build_id = elf_info(local, readelf)["build_id"]
        compile_commands = set()
        for domain, key in commands.values():
            compile_commands.update(driver_compiles.get((domain, key), ()))
            row = domains[domain][key]
            for arg in row["argv"][1:]:
                if arg.startswith("-") or not arg.endswith((".o", ".os", ".obj")):
                    continue
                obj = cwd_path(row["cwd"], arg)
                compile_commands.update(tuple(ref) for ref in compile_outputs.get(obj, {}).values()
                                        if int(ref[1]) < int(key))
        evidence = {"path": relative, "commands": sorted(commands.values()),
                    "compile_candidates": sorted(compile_commands)}
        if build_id:
            linked["id", build_id].append(evidence)
        else:
            linked["bytes", digest(local)].append(evidence)
        for key, row in installs[relative]:
            linked["install", row["destination"], row["package"]].append({**evidence, "install": key})
    return linked


def package_trace(domains):
    coverage = defaultdict(Counter)
    for domain, rows in domains.items():
        for row in rows.values():
            coverage[row["package"]][domain] += 1
    return dict(sorted(coverage.items()))


def final_elfs(tree, work, readelf, include=None):
    for path in sorted(tree.rglob("*") if include is None else (tree / name for name in include)):
        name = path.relative_to(tree).as_posix()
        if not path.is_symlink() and path.is_file() and name.endswith(".ko.xz"):
            with lzma.open(path) as source, work.open("wb") as destination:
                shutil.copyfileobj(source, destination)
            if not is_elf(work):
                raise ValueError(f"not an ELF kernel module: {name}")
            record = elf_info(work, readelf)
            record["elf_sha256"] = digest(work)
        elif is_elf(path):
            record = elf_info(path, readelf)
            record["elf_sha256"] = digest(path)
        else:
            continue
        record["sha256"] = digest(path)
        yield name, record


def map_elf(name, record, owners, linked, modules, package_commands):
    if name.endswith((".ko", ".ko.xz")):
        module_name = PurePosixPath(name).name.removesuffix(".xz")
        commands = modules.get((module_name, record["build_id"]), [])
        return {"method": "kernel-build-id", **commands[0]} if len(commands) == 1 else None
    if matches := linked.get(("id", record["build_id"])):
        return {"method": "build-id", "outputs": matches}
    if matches := linked.get(("bytes", record["elf_sha256"])):
        return {"method": "same-bytes", "outputs": matches}
    if len(owners) == 1:
        owner = next(iter(owners))
        if len(matches := linked.get(("install", name, owner), [])) == 1:
            return {"method": "install-source", "package": owner, "outputs": matches}
        method = "prebuilt-sdk" if owner == "toolchain-external-bootlin" else "package-install"
        return {"method": method, "package": owner, "package_domains": sorted(package_commands.get(owner, ()))}
    return None


def kernel_modules(out, cmd_paths, readelf):
    modules = defaultdict(list)
    for path in cmd_paths:
        command = PurePosixPath(path)
        if not command.name.endswith(".ko.cmd"):
            continue
        module = command.with_name(command.name[1:-4])
        if is_elf(out / module) and (build_id := elf_info(out / module, readelf)["build_id"]):
            modules[(module.name, build_id)].append({"path": str(module), "cmd": path})
    return modules


def artifact_hashes(out):
    images = out / "images"
    return {path.relative_to(images).as_posix(): digest(path)
            for path in sorted(images.rglob("*")) if path.is_file() and not path.is_symlink()}


def overlay_evidence(domains, prefix):
    producers = defaultdict(list)
    for key, row in domains.get("target-dts-preprocess", {}).items():
        output = command_output("dts-preprocess", row["argv"])
        producers[cwd_path(row["cwd"], output)].append((key, row["package"]))
    overlays = {}
    missing = []
    output_prefix = prefix + "/images/"
    for key, row in domains.get("target-dtc", {}).items():
        args = row["argv"]
        output = cwd_path(row["cwd"], command_output("dtc", args))
        if not output.startswith(output_prefix + "overlays/") or not output.endswith(".dtbo"):
            continue
        name = output.removeprefix(output_prefix)
        input_path = cwd_path(row["cwd"], args[-1])
        candidates = [line for line, package in producers[input_path]
                      if package == row["package"] and int(line) < int(key)]
        if len(candidates) != 1 or name not in domains["artifacts"] or name in overlays:
            missing.append(f"overlay evidence:{name}")
            continue
        overlays[name] = {"sha256": domains["artifacts"][name], "dtc": key, "preprocess": candidates[0]}
    missing.extend(f"overlay evidence:{name}" for name in domains["artifacts"]
                   if name.startswith("overlays/") and name.endswith(".dtbo") and name not in overlays
                   and f"overlay evidence:{name}" not in missing)
    return overlays, missing


def extract_rootfs(image, tree):
    result = subprocess.run(
        ["unsquashfs", "-processors", "2", "-no-progress", "-no-xattrs",
         "-d", str(tree), str(image)],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
    )
    ownership_error = re.compile(r"set_attributes: failed to change uid and gids on .+, because Operation not permitted")
    errors = result.stderr.splitlines()
    if result.returncode and not (
            result.returncode == 2 and errors and all(ownership_error.fullmatch(line) for line in errors)):
        raise ValueError(f"unsquashfs failed ({result.returncode}): {result.stderr}")


def collect(out, prefix, initial_cwd, readelf):
    if (out / "build.exit").read_text().strip() != "0":
        raise ValueError("product build did not succeed")
    info = json.loads((out / "show-info.json").read_text(), object_pairs_hook=no_duplicate_keys)
    packages = {PurePosixPath(row["stamp_dir"]).name: (name, row["type"])
                for name, row in info.items() if row["type"] in {"host", "target"}}
    with (out / "exec.trace").open(encoding="ascii") as stream:
        domains, link_outputs, compile_outputs = trace_inventory(stream, initial_cwd, prefix, packages)
    package_commands = package_trace(domains)
    domains["package-trace"] = package_commands
    metadata, owners = package_metadata(out, packages)
    domains.update(metadata)
    modules = kernel_modules(out, domains["kernel-cmd"], readelf)
    linked = linked_elfs(out, prefix, domains, link_outputs, compile_outputs, readelf)
    missing = []
    with TemporaryDirectory() as directory:
        scratch = Path(directory)
        image = out / "images" / "rootfs.squashfs"
        extract_rootfs(image, scratch / "rootfs")
        for scope, tree, include in (("target", scratch / "rootfs", None),
                                     ("host", out / "host", sorted(owners["host"]))):
            for name, record in final_elfs(tree, scratch / "module.elf", readelf, include):
                mapping = map_elf(name, record, owners[scope][name], linked, modules, package_commands)
                if not mapping:
                    missing.append(f"{scope}:{name}")
                domains[f"{scope}-elf"][name] = {
                    **record, "mapping": mapping, "install_owners": sorted(owners[scope][name]),
                    "container": "rootfs.squashfs" if scope == "target" else None,
                }
    image = "build/linux-custom/arch/arm64/boot/Image"
    kernel_commands = sorted(path for path in domains["kernel-cmd"] if
                             PurePosixPath(path).name in {".vmlinux.unstripped.cmd", ".Image.cmd"})
    domains["kernel-elf"]["build/linux-custom/vmlinux"] = {
        **elf_info(out / "build/linux-custom/vmlinux", readelf),
        "sha256": digest(out / "build/linux-custom/vmlinux"),
        "cmd": kernel_commands,
        "artifacts": ["Image", "kernel8.img"],
    }
    domains["artifacts"] = artifact_hashes(out)
    domains["board-overlay"], overlay_missing = overlay_evidence(domains, prefix)
    missing.extend(overlay_missing)
    missing.extend(f"images:{name}" for name in ARTIFACTS if name not in domains["artifacts"])
    invalid = []
    if len(kernel_commands) != 2:
        missing.append("kernel Image/vmlinux command")
    if digest(out / image) != domains["artifacts"].get("Image"):
        invalid.append("images:Image")
    if "kernel8.img" in domains["artifacts"]:
        with gzip.open(out / "images/kernel8.img") as stream:
            if file_digest(stream, "sha256").hexdigest() != domains["artifacts"].get("Image"):
                invalid.append("images:kernel8.img")
    images = out / "images"
    for name in domains["artifacts"]:
        if is_elf(images / name):
            domains["image-elf"][name] = {**elf_info(images / name, readelf),
                                         "artifact": name, "mapping": "prebuilt-firmware"}
    domains["inputs"] = {name: digest(out / name) for name in (
        ".config", "build/linux-custom/.config", "exec.trace", "probe.trace", "show-info.json",
        "configure.log", "build.log", "build.exit")}
    for domain in (*(f"{scope}-{kind}" for scope in ("host", "target")
                     for kind in ("configure", "cmake", "meson", "compile", "link", "configure-files", "elf")),
                   "target-wrapper", "kernel-cmd", "image-elf", "board-overlay"):
        if not domains.get(domain):
            missing.append(domain)
    return domains, missing, invalid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--build-prefix", default="/work/output/component-audit-stage2")
    parser.add_argument("--initial-cwd", default="/work")
    parser.add_argument("--readelf", default="readelf")
    parser.add_argument("--detail", type=Path)
    parser.add_argument("--summary", type=Path)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    domains, missing, invalid = collect(args.output, args.build_prefix, args.initial_cwd, args.readelf)
    actual = snapshot(domains)
    errors = (compare(actual, json.loads(args.check.read_text(), object_pairs_hook=no_duplicate_keys)) if args.check
              else {"missing": [], "extra": [], "invalid": []})
    errors["missing"].extend(missing)
    errors["invalid"].extend(invalid)
    print("STAGE2_ELF_MAPPING", " ".join(f"{k}={v}" for k, v in sorted(mapping_counts(domains).items())))
    print(f"STAGE2_EVIDENCE_COVERAGE domains={len(domains)}",
          " ".join(f"{name}={len(values)}" for name, values in errors.items()))
    for name, values in errors.items():
        if values:
            print(name, *values, sep="\n")
    if args.detail:
        with args.detail.open("x", encoding="utf-8") as stream:
            stream.write(canonical(domains) + "\n")
    if args.summary:
        with args.summary.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(actual, indent=2) + "\n")
    return int(any(errors.values()))


if __name__ == "__main__":
    raise SystemExit(main())
