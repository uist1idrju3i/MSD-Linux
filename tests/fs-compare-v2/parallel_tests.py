"""PR4B fixtures: isolated processes, atomic reservations, offline comparison and reuse."""

import copy
from contextlib import contextmanager
import errno
import hashlib
import io
import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from __main__ import M, P, S, V2, ROOT, fixture
import compare as C
import parallel_resources as R
import rootfs_cache as K
import smoke_runner as W
import smoke_storage
import seed
import timing


IMAGE_ID = "sha256:" + "a" * 64
IMAGE_PLATFORM = dict(Os="linux", Architecture="amd64", Variant="")


class ParallelPlatforms(unittest.TestCase):
    @contextmanager
    def approval(self, root, store="containerd", named=True):
        output, cache = root / "build", root / "cache"
        output.mkdir()
        cache.mkdir()
        artifact = cache / "fixture.squashfs"
        artifact.write_bytes(b"fixture")
        spec = ParallelResources().specification(root, 1)
        spec["image"] = "fixture/image@sha256:" + "c" * 64
        image = dict(Id="sha256:" + ("c" if store == "containerd" else "b") * 64,
                     RepoDigests=[spec["image"]], Os="linux", Architecture="arm64", Variant="v8")
        if store == "containerd":
            image["Descriptor"] = dict(mediaType="application/vnd.oci.image.manifest.v1+json",
                                       digest="sha256:" + "c" * 64)
        if not named:
            spec["image"] = image["Id"]
        def docker(arguments):
            if arguments[:2] == ["image", "inspect"]:
                return json.dumps(image)
            raise AssertionError(f"network metadata operation forbidden: {arguments[0]}")
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(W, "docker", side_effect=docker) as control, \
                mock.patch.object(W, "resource_check", return_value=dict(rootless=True)), \
                mock.patch.object(K, "reuse_build", return_value={}), \
                mock.patch.object(K, "inputs", return_value={}), \
                mock.patch.object(K, "cached", return_value=artifact):
            yield spec, output, image, control

    def test_actual_platform_is_approved_and_used_for_worker(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            with self.approval(Path(temporary)) as (spec, output, image, control):
                inspect = mock.Mock(return_value=dict(capacity_rootfs_bytes=1))
                plan = W.create_plan([("E1", "smoke", "1")], spec, output, 1, inspect)
                self.assertEqual(plan["identity"]["image_platform"],
                                 dict(Os="linux", Architecture="arm64", Variant="v8"))
                self.assertEqual(plan["identity"]["image_id"], image["Id"])
                self.assertNotIn("image_repo_digests", plan["identity"])
                self.assertEqual(plan["identity"]["image_ref_digest"], spec["image"].split("@")[-1])
                self.assertEqual(inspect.call_args.args[1]["image"], image["Id"])
                call = next(call.args[0] for call in control.call_args_list
                            if call.args[0][:2] == ["image", "inspect"])
                self.assertNotIn("--platform", call)
                command = W.container_command("fixture", plan, spec["workers"][0], output / "task")
                self.assertIn(image["Id"], command)
                self.assertEqual(command[command.index("--platform") + 1], "linux/arm64/v8")
                env = W.docker_environment()
                self.assertNotIn("DOCKER_DEFAULT_PLATFORM", env)
                self.assertNotIn("DOCKER_DEFAULT_PLATFORM=", " ".join(command))

    def test_classic_image_id_and_containerd_single_manifest_are_supported(self):
        for store, named in (("classic", False), ("containerd", False), ("containerd", True)):
            with self.subTest(store=store, named=named), tempfile.TemporaryDirectory(dir=ROOT) as temporary:
                with self.approval(Path(temporary), store, named) as (spec, output, image, control):
                    del image["Variant"]
                    plan = W.create_plan([("E1", "smoke", "1")], spec, output, 1,
                                         mock.Mock(return_value=dict(capacity_rootfs_bytes=1)))
                    self.assertEqual(plan["identity"]["image_id"], image["Id"])
                    self.assertEqual(plan["identity"]["image_platform"]["Variant"], "")
                    self.assertEqual(plan["identity"]["image_ref_digest"], spec["image"].split("@")[-1])
                    self.assertTrue(all(call.args[0][:2] == ["image", "inspect"]
                                        for call in control.call_args_list))

    def test_classic_named_ref_is_rejected_with_image_id_guidance(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            with self.approval(Path(temporary), "classic", True) as (spec, output, image, control):
                with self.assertRaisesRegex(ValueError, "sha256:<image ID>"):
                    W.resolve_image(spec["image"])

    def test_invalid_image_metadata_and_inspection_failure_stop_approval(self):
        for invalid in ("Id", "Os", "Architecture", "Variant", "missing-ref", "inspection-error"):
            with self.subTest(invalid=invalid), tempfile.TemporaryDirectory(dir=ROOT) as temporary:
                with self.approval(Path(temporary)) as (spec, output, image, control):
                    if invalid == "inspection-error":
                        control.side_effect = subprocess.CalledProcessError(1, ["docker", "image", "inspect"])
                    elif invalid == "missing-ref":
                        image["Id"] = "sha256:" + "d" * 64
                        image["RepoDigests"] = []
                    else:
                        image[invalid] = [] if invalid == "Variant" else ""
                    inspection = mock.Mock(return_value=dict(capacity_rootfs_bytes=1))
                    with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                        W.create_plan([("E1", "smoke", "1")], spec, output, 1, inspection)
                    inspection.assert_not_called()
        for descriptor in ([], {}, dict(mediaType="unknown", digest="sha256:" + "c" * 64)):
            with self.subTest(descriptor=descriptor), tempfile.TemporaryDirectory(dir=ROOT) as temporary:
                with self.approval(Path(temporary)) as (spec, output, image, control):
                    image["Descriptor"] = descriptor
                    with self.assertRaises(ValueError):
                        W.create_plan([("E1", "smoke", "1")], spec, output, 1,
                                      mock.Mock(return_value=dict(capacity_rootfs_bytes=1)))

    def test_containerd_indexes_and_manifest_lists_are_rejected_for_named_and_bare_refs(self):
        for named in (False, True):
            for media_type in ("application/vnd.oci.image.index.v1+json",
                               "application/vnd.docker.distribution.manifest.list.v2+json"):
                with self.subTest(named=named, media_type=media_type), \
                        tempfile.TemporaryDirectory(dir=ROOT) as temporary:
                    with self.approval(Path(temporary), named=named) as (spec, output, image, control):
                        image["Descriptor"]["mediaType"] = media_type
                        with self.assertRaisesRegex(ValueError, "platform別のmanifest digestを指定してください"):
                            W.create_plan([("E1", "smoke", "1")], spec, output, 1,
                                          mock.Mock(return_value=dict(capacity_rootfs_bytes=1)))

    def test_platform_change_stops_before_reservation_or_worker(self):
        for store in ("classic", "containerd"):
            for change in (dict(Os="freebsd"), dict(Architecture="amd64"), dict(Variant="v9"),
                           dict(Id="sha256:" + "d" * 64)):
                with self.subTest(store=store, change=change), tempfile.TemporaryDirectory(dir=ROOT) as temporary:
                    root = Path(temporary)
                    with self.approval(root, store, store != "classic") as (spec, output, image, control):
                        rows = [("E1", "smoke", "1")]
                        inspection = mock.Mock(return_value=dict(capacity_rootfs_bytes=1))
                        original = W.create_plan
                        plan = original(rows, spec, output, 1, inspection)
                        image.update(change)
                        with mock.patch.object(W, "create_plan",
                                               side_effect=lambda *args: original(*args, inspect=inspection)), \
                                mock.patch.object(R, "reserve", side_effect=AssertionError("reservation reached")), \
                                self.assertRaises(ValueError):
                            W.run(plan, root / "parent", rows, W.fingerprint(plan))
                        self.assertFalse((root / "parent").exists())

    def test_returned_id_is_opaque_and_ref_digest_may_be_proven_by_repo_digests(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            with self.approval(Path(temporary)) as (spec, output, image, control):
                image["Id"] = "sha256:" + "d" * 64
                record = W.resolve_image(spec["image"])
                self.assertEqual(record["image_id"], image["Id"])
                self.assertEqual(record["image_ref_digest"], spec["image"].split("@")[-1])

    def test_recorded_ref_digest_mismatch_stops_before_reservation(self):
        for store in ("classic", "containerd"):
            with self.subTest(store=store), tempfile.TemporaryDirectory(dir=ROOT) as temporary:
                root = Path(temporary)
                with self.approval(root, store, store != "classic") as (spec, output, image, control):
                    rows = [("E1", "smoke", "1")]
                    inspection = mock.Mock(return_value=dict(capacity_rootfs_bytes=1))
                    original = W.create_plan
                    plan = original(rows, spec, output, 1, inspection)
                    plan["identity"]["image_ref_digest"] = "sha256:" + "e" * 64
                    with mock.patch.object(W, "create_plan",
                                           side_effect=lambda *args: original(*args, inspect=inspection)), \
                            mock.patch.object(R, "reserve", side_effect=AssertionError("reservation reached")), \
                            self.assertRaises(ValueError):
                        W.run(plan, root / "parent", rows, W.fingerprint(plan))
                    self.assertFalse((root / "parent").exists())

    def test_repo_digest_aliases_do_not_invalidate_approved_identity(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            root = Path(temporary)
            with self.approval(root) as (spec, output, image, control):
                rows = [("E1", "smoke", "1")]
                inspection = mock.Mock(return_value=dict(capacity_rootfs_bytes=1))
                original = W.create_plan
                plan = original(rows, spec, output, 1, inspection)
                image["RepoDigests"].append("another/image@" + image["Id"])
                with mock.patch.object(W, "create_plan",
                                       side_effect=lambda *args: original(*args, inspect=inspection)), \
                        mock.patch.object(R, "reserve", side_effect=InterruptedError("revalidation passed")), \
                        self.assertRaisesRegex(InterruptedError, "revalidation passed"):
                    W.run(plan, root / "parent", rows, W.fingerprint(plan))

    def test_alias_only_changes_leave_plan_identity_and_approval_unchanged(self):
        for store in ("classic", "containerd"):
            with self.subTest(store=store), tempfile.TemporaryDirectory(dir=ROOT) as temporary:
                with self.approval(Path(temporary), store, store != "classic") as (spec, output, image, control):
                    rows = [("E1", "smoke", "1")]
                    inspection = mock.Mock(return_value=dict(capacity_rootfs_bytes=1))
                    left = W.create_plan(rows, spec, output, 1, inspection)
                    image["RepoTags"] = ["new/name:tag"]
                    image["RepoDigests"] = [spec["image"]] if "@" in spec["image"] else []
                    image["RepoDigests"].append("another/image@sha256:" + "f" * 64)
                    right = W.create_plan(rows, spec, output, 1, inspection)
                    self.assertEqual(left["identity"], right["identity"])
                    self.assertEqual(W.fingerprint(left), W.fingerprint(right))
                    self.assertNotIn("image_repo_digests", left["identity"])
                    self.assertNotIn("image_repo_tags", left["identity"])


def reserve_child(path, owner, queue):
    try:
        R.reserve(path, owner, {"/fixture": 1}, floor=0,
                  probe=lambda _: ("device", 1), cpus=[0])
        queue.put(True)
    except (OSError, ValueError):
        queue.put(False)


def store_child(source, row, root, queue):
    try:
        smoke_storage.store(Path(source), row, Path(root))
        queue.put(True)
    except (OSError, ValueError):
        queue.put(False)


def cache_child(directory, value, source, queue):
    try:
        K.publish(directory, value, source)
        queue.put(True)
    except (OSError, ValueError):
        queue.put(False)


class ParallelResources(unittest.TestCase):
    def test_ledger_name_never_collides_with_its_lock(self):
        with tempfile.TemporaryDirectory() as temporary:
            for name in ("ledger.lock", "ledger", "ledger.json", "ledger.other"):
                with self.subTest(name=name):
                    ledger = Path(temporary) / name
                    R.reserve(ledger, "fixture", {}, cpus=[0])
                    self.assertEqual(M.load_json(ledger)["schema"], R.LEDGER)
                    self.assertTrue(ledger.with_name(ledger.name + ".lock").is_file())
                    with self.assertRaises(ValueError):
                        R.reserve(ledger, "fixture", {}, cpus=[0])
                    R.release(ledger, "fixture", True)
                    self.assertEqual(M.load_json(ledger)["reservations"], {})

    def test_atomic_device_cpu_ram_reservations_and_release(self):
        with tempfile.TemporaryDirectory() as temporary:
            ledger = Path(temporary) / "ledger.json"
            queue = multiprocessing.Queue()
            children = [multiprocessing.Process(target=reserve_child, args=(ledger, str(i), queue))
                        for i in range(4)]
            for child in children:
                child.start()
            for child in children:
                child.join(10)
                self.assertEqual(child.exitcode, 0)
            self.assertEqual(sum(queue.get(timeout=5) for _ in children), 1)
            owner = next(iter(M.load_json(ledger)["reservations"]))
            with self.assertRaisesRegex(ValueError, "reaping"):
                R.release(ledger, owner, False)
            R.release(ledger, owner, True)
            with self.assertRaises(ValueError):
                R.release(ledger, owner, True)
            with self.assertRaises(ValueError):
                R.reserve(ledger, "ram", {}, memory=2, ram_free=1)
            R.reserve(ledger, "disk", {"/a": 2, "/b": 2}, floor=0,
                      probe=lambda _: ("device", 4))
            with self.assertRaises(OSError):
                R.reserve(ledger, "over", {"/c": 1}, floor=0, probe=lambda _: ("device", 4))
            self.assertEqual(len(M.load_json(ledger)["reservations"]), 1)

    def specification(self, root, jobs=2):
        return dict(schema="fs-compare-worker-resources/1", image="sha256:" + "a" * 64,
                    host_cpus=[0], host_memory_bytes=S.GIB, archive=str(root / "archives"),
                    ledger=str(root / "ledger.json"), rootfs_cache=str(root / "cache"),
                    workers=[dict(cpus=[i + 1], memory_bytes=2 * S.GIB, disk_bytes=12 * S.GIB,
                                  directory=str(root / f"w{i}")) for i in range(jobs)])

    def test_resource_shortages_and_no_quota_are_explicit(self):
        engine = dict(ID="fixture", CgroupVersion="2", SecurityOptions=["name=rootless"])
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            root = Path(temporary)
            value = self.specification(root)
            policy = W.resource_check(value, 2, {0, 1, 2}, 10 * S.GIB, engine)
            self.assertEqual(policy["disk_isolation"], "not-strict-no-quota")
            self.assertTrue(policy["rootless"])
            for change in ("cpu", "memory", "existing", "overlap", "relative", "engine"):
                item, machine = copy.deepcopy(value), copy.deepcopy(engine)
                if change == "cpu":
                    item["workers"][1]["cpus"] = [1]
                elif change == "memory":
                    item["workers"][0]["memory_bytes"] = 20 * S.GIB
                elif change == "existing":
                    item["workers"][0]["directory"] = str(root)
                elif change == "overlap":
                    item["archive"] = str(root / "w0/archive")
                elif change == "relative":
                    item["archive"] = "relative/archive"
                else:
                    machine["CgroupVersion"] = "1"
                with self.subTest(change=change), self.assertRaises(ValueError):
                    W.resource_check(item, 2, {0, 1, 2}, 10 * S.GIB, machine)
            with self.assertRaises(ValueError):
                W.resource_check(value, 0, {0}, 1, engine)

    def test_measurements_keep_raw_values_and_scope(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            identity = {"fixture": "same"}
            with R.Sampler([root], identity, 0.01) as sampler:
                (root / "file").write_bytes(b"x" * 8192)
                sampler.sample()
            report = sampler.report()
            self.assertGreaterEqual(report["observed_peak_bytes"], 8192)
            self.assertEqual(report["free_space_scope"], "whole-filesystem-not-worker")
            result = R.capacity_report([report], identity, 4, 100000)
            self.assertEqual(result["reserved_bytes"], 400000)
            self.assertFalse(result["peak_is_upper_bound"])
            for values, selected in (([], identity), ([report], {"other": "identity"}),
                                     ([dict(report, samples=[])], identity),
                                     ([dict(report, complete=False)], identity)):
                with self.assertRaises(ValueError):
                    R.capacity_report(values, selected, 1, 1)

    def test_shared_objects_race_corruption_and_enospc(self):
        with tempfile.TemporaryDirectory() as temporary:
            source, objects = Path(temporary) / "source", Path(temporary) / "objects"
            source.mkdir()
            objects.mkdir()
            (source / "file").write_bytes(b"raw fixture bytes\n")
            row = dict(path="file", size=(source / "file").stat().st_size,
                       sha256=hashlib.sha256((source / "file").read_bytes()).hexdigest())
            queue = multiprocessing.Queue()
            children = [multiprocessing.Process(target=store_child, args=(source, row, objects, queue))
                        for _ in range(4)]
            for child in children:
                child.start()
            for child in children:
                child.join(10)
                self.assertEqual(child.exitcode, 0)
            self.assertTrue(all(queue.get(timeout=5) for _ in children))
            (objects / row["sha256"]).write_bytes(b"corrupt")
            with self.assertRaises(ValueError):
                smoke_storage.store(source, row, objects)
            (objects / row["sha256"]).unlink()
            with mock.patch.object(smoke_storage.shutil, "copyfileobj",
                                   side_effect=OSError(errno.ENOSPC, "fixture")), self.assertRaises(OSError):
                smoke_storage.store(source, row, objects)
            self.assertFalse((objects / row["sha256"]).exists())


class ParallelReuse(unittest.TestCase):
    def test_cache_publish_reuse_changed_inputs_and_corruption(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "rootfs"
            source.write_bytes(b"derived rootfs fixture")
            value = dict(schema=K.SCHEMA, files={"source": "a"}, row="E1")
            queue = multiprocessing.Queue()
            children = [multiprocessing.Process(target=cache_child,
                        args=(root / "cache", value, source, queue)) for _ in range(4)]
            for child in children:
                child.start()
            for child in children:
                child.join(10)
                self.assertEqual(child.exitcode, 0)
            self.assertTrue(all(queue.get(timeout=5) for _ in children))
            target = K.publish(root / "cache", value, source)
            self.assertEqual(K.cached(root / "cache", value).read_bytes(), source.read_bytes())
            self.assertEqual(K.publish(root / "cache", value, source), target)
            with self.assertRaises(OSError):
                K.cached(root / "cache", dict(value, row="E2"))
            target.chmod(0o644)
            target.write_bytes(b"corrupt")
            with self.assertRaises(ValueError):
                K.cached(root / "cache", value)

    def test_build_reuse_never_calls_build_or_registers_new_provenance(self):
        with mock.patch("seed.provenance", return_value={"source": "recorded"}) as check, \
                mock.patch.object(subprocess, "run", side_effect=AssertionError("external command")):
            self.assertEqual(K.reuse_build("/fixture"), {"source": "recorded"})
            check.assert_called_once_with(Path("/fixture/fs-compare/build-provenance.json"), Path("/fixture"))
        with tempfile.TemporaryDirectory() as temporary:
            environment = dict(os.environ, OUTPUT_DIR=str(Path(temporary) / "missing"))
            result = subprocess.run([str(V2 / "fs-compare-build.sh"), "--reuse-only"],
                                    env=environment, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(Path(environment["OUTPUT_DIR"]).exists())

    def test_cache_prepare_uses_only_rootfs_tools_and_is_reused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "base"
            source.write_bytes(b"fixture")
            for relative in ("host/bin/unsquashfs", "host/bin/mksquashfs",
                             "fs-compare/replay-log", "fs-compare/fs-compare-workload"):
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(relative.encode())
            calls = []
            def run(command, **kwargs):
                calls.append(command)
                if "-d" in command:
                    Path(command[command.index("-d") + 1]).mkdir()
                if command[0].endswith("mksquashfs"):
                    Path(command[2]).write_bytes(b"packed fixture")
                return subprocess.CompletedProcess(command, 0, "Compression zstd\nBlock size 131072\n", "")
            row = K.configuration_row("E1")
            target = K.prepare(root / "cache", source, root, row, "sha256:" + "a" * 64, run)
            self.assertEqual(target.read_bytes(), b"packed fixture")
            self.assertEqual(len(calls), 3)
            K.prepare(root / "cache", source, root, row, "sha256:" + "a" * 64,
                      mock.Mock(side_effect=AssertionError("repacked cache")))
            self.assertTrue(K.configuration_row("P001").startswith("P001\t"))
            target.with_suffix(".json").unlink()
            unused = mock.Mock(side_effect=AssertionError("rebuilt incomplete cache"))
            with self.assertRaises(ValueError):
                K.prepare(root / "cache", source, root, row, "sha256:" + "a" * 64, unused)
            unused.assert_not_called()
            with self.assertRaises(OSError):
                K.cached(root / "cache", K.inputs(source, root, row, "sha256:" + "a" * 64))


class ParallelComparison(unittest.TestCase):
    def test_saved_aliases_are_ignored_but_different_image_id_is_rejected(self):
        left = self.values()
        right = copy.deepcopy(left)
        right["jobs"] = 4
        identity = dict(image_id=IMAGE_ID, image_ref_digest=IMAGE_ID, image_platform=IMAGE_PLATFORM)
        left["identity"].update(identity, image_repo_digests=["old/name@" + IMAGE_ID],
                                image_repo_tags=["old/name:tag"])
        right["identity"].update(identity, image_repo_digests=["new/name@" + IMAGE_ID],
                                 image_repo_tags=["new/name:tag"])
        verify = lambda record, case, identity: dict(outcome="pass", phases=["run"])
        self.assertTrue(C.compare_values(left, right, 48, verify)["equivalent"])
        right["identity"]["image_id"] = "sha256:" + "e" * 64
        with self.assertRaises(ValueError):
            C.compare_values(left, right, 48, verify)

    def test_required_supervisor_log_cannot_be_deleted_or_omitted_from_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "trial"
            import smoke_profile
            text = (M.MARKERS["run"] + "\nmsd.fscmp: environment_ok kernel=fixture\n"
                    f"msd.fscmp: SMOKE_PROFILE sha256={smoke_profile.fingerprint()}\n")
            fixture(source, text=text)
            (source / "launcher.log").write_text("")
            supervisor_log = source / "supervisor-run.log"
            supervisor_log.write_text("")
            M.finalize(source, "smoke", 0)
            case = dict(config="E1", path=P.registry()[0][0], repetition="1", expected="pass")
            record = dict(config="E1", path="smoke", repetition="1", expected="pass", phases=["run"],
                          path_definition=case["path"], unsupported=None, run=str(source), test="smoke",
                          child_status=0, ok=True,
                          evidence={str(path): P.digest(path) for path in source.iterdir() if path.is_file()})
            identity = {"environment": {"kernel_release": "fixture"}}
            with mock.patch.object(C.preflight, "covered", return_value=True):
                self.assertEqual(C.verify_record(record, case, identity)["outcome"], "pass")
                supervisor_log.unlink()
                with self.assertRaises((OSError, ValueError)):
                    C.verify_record(record, case, identity)
                supervisor_log.write_text("")
                del record["evidence"][str(supervisor_log)]
                with self.assertRaises(ValueError):
                    C.verify_record(record, case, identity)
                record["evidence"][str(supervisor_log)] = "0" * 64
                with self.assertRaises(ValueError):
                    C.verify_record(record, case, identity)

    def values(self, count=48):
        path = dict(path="smoke", test="smoke", phases="run", points="none")
        cases = [dict(config="E1", path=path, repetition=str(i + 1), expected="pass") for i in range(count)]
        records = [dict(config="E1", path="smoke", repetition=case["repetition"], expected="pass",
                        raw_seq=100 + i, elapsed_seconds=1.123) for i, case in enumerate(cases)]
        return dict(schema=W.RESULT, jobs=1, identity={"fixture": "same"}, complete=True, cases=cases, records=records)

    def test_fake_48_case_equivalence_preserves_raw_differences_and_rejects_failures(self):
        left = self.values()
        right = copy.deepcopy(left)
        right["jobs"] = 4
        right["records"][0]["raw_seq"] = 999
        right["records"].reverse()
        verify = lambda record, case, identity: dict(outcome=record.get("outcome", "pass"), phases=["run"])
        result = C.compare_values(left, right, 48, verify)
        self.assertTrue(result["equivalent"])
        self.assertEqual(result["left_raw"]["records"][0]["raw_seq"], 100)
        self.assertEqual(result["right_raw"]["records"][-1]["raw_seq"], 999)
        for change in ("missing", "duplicate", "identity", "failure", "incomplete"):
            bad = copy.deepcopy(left)
            bad["jobs"] = 4
            if change == "missing":
                bad["records"].pop()
            elif change == "duplicate":
                bad["records"][1] = bad["records"][0]
            elif change == "identity":
                bad["identity"] = {}
            elif change == "failure":
                bad["records"][0]["outcome"] = "fail"
            else:
                bad["complete"] = False
            with self.subTest(change=change), self.assertRaises(ValueError):
                C.compare_values(left, bad, 48, verify)
        with self.assertRaises(ValueError):
            C.compare_values(left, self.values(0), 48, verify)
        both_bad = copy.deepcopy(left)
        both_bad["records"][0]["outcome"] = "fail"
        other_bad = dict(both_bad, jobs=4)
        with self.assertRaises(ValueError):
            C.compare_values(both_bad, other_bad, 48, verify)

    def test_real_safety_evidence_is_checked_not_just_the_saved_ok(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "trial"
            import smoke_profile
            text = (M.MARKERS["run"] + "\nmsd.fscmp: environment_ok kernel=fixture\n"
                    f"msd.fscmp: SMOKE_PROFILE sha256={smoke_profile.fingerprint()}\n")
            fixture(source, text=text)
            (source / "launcher.log").write_text("")
            (source / "supervisor-run.log").write_text("")
            M.finalize(source, "smoke", 0)
            case = dict(config="E1", path=P.registry()[0][0], repetition="1", expected="pass")
            record = dict(config="E1", path="smoke", repetition="1", expected="pass", phases=["run"],
                          path_definition=case["path"], unsupported=None, run=str(source), test="smoke",
                          child_status=0, ok=True,
                          evidence={str(path): P.digest(path) for path in source.iterdir() if path.is_file()})
            with mock.patch.object(C.preflight, "covered", return_value=True):
                self.assertEqual(C.verify_record(record, case, {"environment": {"kernel_release": "fixture"}})
                                 ["outcome"], "pass")
                proof = M.load_json(source / "phase-run.json")
                proof["reaped"] = False
                M.write_json(source / "phase-run.json", proof)
                with self.assertRaises(ValueError):
                    C.verify_record(record, case, {"environment": {"kernel_release": "fixture"}})


class ParallelRunner(unittest.TestCase):
    def run_fixture(self, root, launch=None):
        spec = ParallelResources().specification(root, 1)
        spec["workers"][0]["disk_bytes"] = 1
        rows = [("E1", "smoke", "1")]
        cases = [dict(config="E1", path=dict(path="smoke", test="smoke", phases="run", points="none"),
                      repetition="1", expected="pass")]
        plan = dict(schema=W.SCHEMA, resources=spec, cases=cases, jobs=1,
                    identity=dict(plan_sha256=hashlib.sha256(P.plan_bytes(rows)).hexdigest(),
                                  environment={}, image_id=IMAGE_ID, image_platform=IMAGE_PLATFORM),
                    variables={}, policy={"rootless": True},
                    output="/fixture-build", read_only_mounts=[])
        def docker(arguments):
            if arguments[0] == "create":
                task = M.load_json(arguments[-1])
                M.write_json(task["result"], dict(identity=task["identity"], cases=task["cases"],
                                                  config="E1", records=[]))
            return ""
        process = mock.Mock(returncode=0)
        process.poll.return_value = 0
        with mock.patch.object(W, "docker", side_effect=docker), \
                mock.patch.object(W, "stopped", return_value=True), \
                mock.patch.object(W, "available_memory", return_value=1 << 50), \
                mock.patch.object(W, "resource_check", return_value=plan["policy"]), \
                mock.patch.object(W, "create_plan", return_value=plan), \
                mock.patch.object(W.subprocess, "Popen", side_effect=launch, return_value=process), \
                mock.patch.object(C, "indexed"):
            return W.run(plan, root / "parent", rows, W.fingerprint(plan))

    def test_docker_context_is_preserved_for_attach(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary, \
                mock.patch.dict(os.environ, DOCKER_CONTEXT="fixture-remote",
                                DOCKER_CONFIG="/fixture-config", DOCKER_TLS_VERIFY="1",
                                DOCKER_CERT_PATH="/fixture-certificates"):
            control = mock.Mock(return_value=mock.Mock(stdout="{}"))
            W.docker(["info"], runner=control)
            def launch(arguments, **kwargs):
                self.assertEqual(kwargs["env"].get("DOCKER_CONTEXT"), "fixture-remote")
                self.assertEqual(kwargs["env"], control.call_args.kwargs["env"])
                result = mock.Mock(returncode=0)
                result.poll.return_value = 0
                return result
            self.run_fixture(Path(temporary), launch)

    def test_docker_cli_auth_allowlist_is_shared_and_not_forwarded_to_container(self):
        allowed = dict(PATH="/fixture-client-bin", HOME="/fixture-client-home", USER="fixture-user",
                       LOGNAME="fixture-user", DOCKER_HOST="ssh://fixture-daemon",
                       DOCKER_CONTEXT="fixture-context", DOCKER_CONFIG="/fixture-docker-config",
                       DOCKER_CERT_PATH="/fixture-certificates", DOCKER_TLS_VERIFY="1", DOCKER_TLS="1",
                       DOCKER_API_VERSION="1.47", SSH_AUTH_SOCK="/fixture-agent/socket",
                       XDG_RUNTIME_DIR="/fixture-runtime", HTTPS_PROXY="http://fixture-proxy",
                       NO_PROXY="fixture-daemon", SSL_CERT_FILE="/fixture-ca.pem")
        ambient = dict(allowed, DOCKER_UNLISTED_FEATURE="must-not-pass",
                       FSCMP_UNRELATED_VARIABLE="must-not-pass")
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary, \
                mock.patch.dict(os.environ, ambient, clear=True):
            root = Path(temporary)
            spec = ParallelResources().specification(root, 1)
            def cli(arguments, **kwargs):
                self.assertEqual(kwargs["env"].get("SSH_AUTH_SOCK"), allowed["SSH_AUTH_SOCK"])
                self.assertEqual(kwargs["env"], allowed)
                return mock.Mock(stdout=json.dumps(dict(CgroupVersion="2", ID="fixture",
                                                       SecurityOptions=["rootless"])))
            control = mock.Mock(side_effect=cli)
            original = W.docker
            with mock.patch.object(W, "docker", side_effect=lambda args: original(args, runner=control)):
                self.assertEqual(W.resource_check(spec, 1, allowed={0, 1}, memory=1 << 50)
                                 ["engine_id"], "fixture")
            def launch(arguments, **kwargs):
                self.assertEqual(kwargs["env"], allowed)
                result = mock.Mock(returncode=0)
                result.poll.return_value = 0
                return result
            self.run_fixture(root, launch)
            plan = dict(resources=spec, variables={"PATH": "/worker-bin", "FSCMP_SMOKE": "1"},
                        identity=dict(image_id=IMAGE_ID, image_platform=IMAGE_PLATFORM),
                        policy={"rootless": True}, output="/build", read_only_mounts=[])
            command = W.container_command("fixture", plan, spec["workers"][0], root / "task")
            forwarded = dict(command[index + 1].split("=", 1) for index, argument in enumerate(command)
                             if argument == "--env")
            for key in allowed:
                if key not in ("PATH", "HOME"):
                    self.assertNotIn(key, forwarded)
                    with self.subTest(forbidden=key), self.assertRaises(ValueError):
                        W.container_command("fixture", dict(plan, variables={key: allowed[key]}),
                                            spec["workers"][0], root / "task")
            self.assertEqual(forwarded["HOME"], "/tmp")
            self.assertEqual(forwarded["PATH"], "/worker-bin")
            self.assertNotIn(allowed["SSH_AUTH_SOCK"], " ".join(command))
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(W.docker_environment(), {"PATH": "/usr/bin:/bin", "HOME": ""})

    def test_initial_cut_test_mount_rejection_is_unsupported_not_timeout(self):
        source = (V2 / "fs-compare.sh").read_text()
        function = source.split("wait_for_marker()\n{\n", 1)[1].split("\n}\n", 1)[0]
        failure = source.split('if ! wait_for_marker "$start_marker" "$start_marker_timeout"; then\n',
                               1)[1].split("\n\t\tfi", 1)[0]
        signature = "EXT4-fs (loop0): can't mount with journal_async_commit in data=ordered mode"
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            for test in ("T2", "T3"):
                for fault in ("known", "timeout", "io"):
                    with self.subTest(test=test, fault=fault):
                        directory = Path(temporary) / f"{test}-{fault}"
                        directory.mkdir()
                        path = next(row for row in P.registry()[0] if row["test"] == test)
                        run = directory / f"probe-P012-{path['path']}"
                        run.mkdir()
                        log = run / "qemu-run.log"
                        log.write_text(signature + ("\nmsd.fscmp: error=mount_failed\n"
                                                    if fault != "timeout" else "\n") +
                                       ("I/O error\n" if fault == "io" else ""))
                        script = ("wait_for_marker() {\n" + function + "\n}\n"
                                  "stop_vm() { :; }\nsleep() { SECONDS=$((SECONDS + 1)); }\n"
                                  'VM_PID=; start_marker=fixture; start_marker_timeout=0\n'
                                  'if ! wait_for_marker "$start_marker" "$start_marker_timeout"; then\n'
                                  + failure + "\nfi\n")
                        child = subprocess.run(["bash"], input=script, text=True, capture_output=True,
                                               env=dict(os.environ, CURRENT_LOG=str(log), QEMU_LOG=str(log)))
                        self.assertEqual(child.returncode, 1)
                        (run / "host.log").write_text(child.stderr)
                        (run / "supervisor-run.log").write_text("")
                        phase = dict(reaped=True, mode="abort", error=None, returncode=0, fallback=[])
                        M.write_json(run / "phase-run.json", phase)
                        errors = M.aggregate_errors([("run", log), ("host", run / "host.log")], test)
                        errors.append(dict(category="process", phase="run", expected=False,
                                           text="phase status: " + json.dumps(phase)))
                        (run / "errors.jsonl").write_text("".join(json.dumps(row) + "\n" for row in errors))
                        def finish(run, test, status, launcher):
                            (run / "launcher.log").write_bytes(launcher.read_bytes())
                            return {}
                        with mock.patch.object(P.storage, "run_child", return_value=mock.Mock(returncode=1)), \
                                mock.patch.object(P.storage, "finish", side_effect=finish), \
                                mock.patch.object(P.storage, "check_capacity"):
                            record = P._run_probe(directory, "P012", path, {"kernel_release": "fixture"},
                                                  Path("/fixture-build"))
                        self.assertEqual(record["unsupported"], [signature] if fault == "known" else None)
                        if fault == "known":
                            self.assertEqual(record["phases"], ["run"])
                            case = dict(config="P012", path=path, repetition="1", expected="unsupported")
                            record.update(repetition="1", expected="unsupported", path_definition=path)
                            with mock.patch.object(C.preflight, "covered", return_value=True):
                                self.assertEqual(C.verify_record(record, case, {})["outcome"], "unsupported")

    def test_signal_after_reservation_publication_returns_parent_and_worker_resources(self):
        for owner_prefix in ("parent-", "smoke-"):
            with self.subTest(owner=owner_prefix), tempfile.TemporaryDirectory(dir=ROOT) as temporary:
                root = Path(temporary)
                real_write = R.write_json
                sent = False
                def write(path, value):
                    nonlocal sent
                    real_write(path, value)
                    if not sent and any(owner.startswith(owner_prefix) for owner in value["reservations"]):
                        sent = True
                        os.kill(os.getpid(), W.signal.SIGTERM)
                previous = W.signal.signal(W.signal.SIGTERM, W.interrupt)
                try:
                    with mock.patch.object(R, "write_json", side_effect=write), \
                            self.assertRaises(InterruptedError):
                        self.run_fixture(root)
                finally:
                    W.signal.signal(W.signal.SIGTERM, previous)
                self.assertTrue(sent)
                self.assertEqual(M.load_json(root / "ledger.json")["reservations"], {})

    def test_approval_mounts_every_seed_profile_and_inspection_uses_worker_uid(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output, cache = root / "build", root / "cache"
            output.mkdir()
            cache.mkdir()
            artifact = cache / "fixture.squashfs"
            artifact.write_bytes(b"fixture")
            catalog, credentials = root / "catalog.json", root / "credentials"
            credentials.mkdir(mode=0o700)
            directories = {profile: root / profile for profile in seed.PROFILES}
            for directory in directories.values():
                directory.mkdir(mode=0o500)
            catalog.write_text(json.dumps(dict(schema=seed.SCHEMA,
                profiles={profile: dict(directory=str(directory), manifest_sha256="a" * 64)
                          for profile, directory in directories.items()})))
            spec = ParallelResources().specification(root, 1)
            policy = dict(rootless=False, engine_id="fixture")
            inspection = mock.Mock(return_value=dict(capacity_rootfs_bytes=1))
            with mock.patch.dict(os.environ, FSCMP_SEED_CATALOG=str(catalog),
                                 FSCMP_SEED_CREDENTIAL_STORE=str(credentials)), \
                    mock.patch.object(W, "resource_check", return_value=policy), \
                    mock.patch.object(W, "resolve_image",
                                      return_value=dict(image_id=IMAGE_ID, image_platform=IMAGE_PLATFORM)), \
                    mock.patch.object(seed, "select", side_effect=AssertionError("host seed verification")), \
                    mock.patch.object(K, "reuse_build", return_value={}), \
                    mock.patch.object(K, "inputs", return_value={}), \
                    mock.patch.object(K, "cached", return_value=artifact):
                plan = W.create_plan([("E1", "smoke", "1")], spec, output, 1, inspection)
            for directory in directories.values():
                self.assertIn(str(directory), plan["read_only_mounts"])
            self.assertEqual(inspection.call_args.args[-1], policy)
            with mock.patch.object(W, "docker", return_value="{}") as docker:
                W.inspect_environment(output, dict(spec, platform="linux/amd64"),
                                      {}, plan["read_only_mounts"], policy)
            command = docker.call_args.args[0]
            self.assertEqual(command[command.index("--user") + 1], f"{os.getuid()}:{os.getgid()}")
            catalog.write_text("{}")
            with self.assertRaises(ValueError):
                W.seed_mounts(catalog, [])

    def test_timing_records_explicit_worker_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with mock.patch.dict(os.environ, FSCMP_WORKER_ID="cpus-7"):
                collector = timing.Collector(root)
                collector.finish("ok")
            self.assertEqual(M.load_json(root / "timing.json")["worker_id"], "cpus-7")

    def test_four_real_fixture_processes_and_single_parent_coverage_writer(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            root = Path(temporary)
            engine = root / "engine"
            engine.mkdir()
            binary = root / "docker"
            binary.write_text(f"""#!{sys.executable}
import json, os, pathlib, socket, sys, time
name = sys.argv[-1]
task = json.loads(pathlib.Path({str(engine)!r}, name).read_text())
private = pathlib.Path(task["worker"]["directory"]) / "scratch"
os.chdir(private)
os.umask(0o077)
for file in ("clone.img", "private.dtb", "credential"):
    pathlib.Path(file).write_text(str(os.getpid()))
peer = socket.socket(socket.AF_UNIX)
peer.bind("qmp.sock")
started = time.monotonic()
time.sleep(1)
records = [dict(config=c["config"], path=c["path"]["path"], repetition=c["repetition"],
                expected=c["expected"], pid=os.getpid(), started=started, ended=time.monotonic())
           for c in task["cases"]]
pathlib.Path(task["result"]).write_text(json.dumps(dict(
    identity=task["identity"], cases=task["cases"], config=task["cases"][0]["config"], records=records)))
peer.close()
pathlib.Path("qmp.sock").unlink()
""")
            binary.chmod(0o755)
            path = dict(path="smoke", test="smoke", phases="run", points="none")
            rows = [(config, "smoke", str(i + 1)) for config in ("E1", "E2", "E3", "E4")
                    for i in range(12)]
            cases = [dict(config=config, path=path, repetition=repetition, expected="pass")
                     for config, _, repetition in rows]
            identity = dict(plan_sha256=hashlib.sha256(P.plan_bytes(rows)).hexdigest(), environment={},
                            image_id=IMAGE_ID, image_platform=IMAGE_PLATFORM)
            snapshots = []
            for jobs in (1, 4):
                target = root / f"jobs-{jobs}"
                target.mkdir()
                spec = ParallelResources().specification(target, jobs)
                for worker in spec["workers"]:
                    worker["disk_bytes"] = 1
                plan = dict(schema=W.SCHEMA, resources=spec, cases=cases, identity=identity, jobs=jobs,
                            variables={}, policy={"rootless": True}, output="/fixture-build",
                            read_only_mounts=[])
                def docker(arguments):
                    if arguments[0] == "create":
                        name = arguments[arguments.index("--name") + 1]
                        (engine / name).write_bytes(Path(arguments[-1]).read_bytes())
                    return ""
                real_write = W.write_json
                writers = []
                parent = os.getpid()
                def write(destination, value):
                    if Path(destination).name == "smoke-coverage.json":
                        writers.append(os.getpid())
                        if value["complete"]:
                            self.assertEqual(M.load_json(spec["ledger"])["reservations"], {})
                    return real_write(destination, value)
                with mock.patch.dict(os.environ, {"PATH": str(root) + ":" + os.environ["PATH"]}), \
                        mock.patch.object(W, "docker", side_effect=docker), \
                        mock.patch.object(W, "stopped", return_value=True), \
                        mock.patch.object(W, "available_memory", return_value=1 << 50), \
                        mock.patch.object(W, "resource_check", return_value=plan["policy"]), \
                        mock.patch.object(W, "create_plan", return_value=plan), \
                        mock.patch.object(W, "write_json", side_effect=write), \
                        mock.patch.object(C, "indexed"):
                    output = W.run(plan, target / "parent", rows, W.fingerprint(plan))
                saved = M.load_json(output)
                self.assertTrue(saved["complete"])
                self.assertEqual(len(saved["records"]), 48)
                self.assertEqual(set(writers), {parent})
                self.assertNotIn(parent, {record["pid"] for record in saved["records"]})
                self.assertEqual(M.load_json(Path(spec["ledger"]))["reservations"], {})
                snapshots.append(saved)
                private_values = []
                for worker in spec["workers"]:
                    private = Path(worker["directory"]) / "scratch"
                    private_values.append((private / "private.dtb").read_text())
                    self.assertEqual((private / "credential").stat().st_mode & 0o777, 0o600)
                    self.assertFalse((private / "qmp.sock").exists())
                self.assertEqual(len(set(private_values)), jobs)
            samples = {record["config"]: record for record in snapshots[1]["records"]}.values()
            self.assertLess(max(record["started"] for record in samples),
                            min(record["ended"] for record in samples))
            verify = lambda record, case, identity: dict(outcome="pass", phases=["run"])
            self.assertTrue(C.compare_values(*snapshots, 48, verify)["equivalent"])

    def test_worker_arguments_and_unreaped_cleanup(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            spec = ParallelResources().specification(root, 1)
            plan = dict(resources=spec, variables={"FSCMP_SMOKE": "1"}, policy={"rootless": True},
                        identity=dict(image_id=IMAGE_ID, image_platform=IMAGE_PLATFORM),
                        output="/build", read_only_mounts=["/source", "/build"])
            command = W.container_command("fixture", plan, spec["workers"][0], root / "task")
            for option in ("--cpuset-cpus", "--memory", "--memory-swap", "--network",
                           "--read-only", "--cap-drop", "--pull"):
                self.assertIn(option, command)
            self.assertIn("never", command)
            self.assertNotIn("/var/run/docker.sock", " ".join(command))
            state = dict(created=True, reserved=True, name="fixture", owner="fixture",
                         process=mock.Mock(), log=io.StringIO())
            with mock.patch.object(W, "stopped", return_value=False), mock.patch.object(W, "docker"), \
                    mock.patch.object(R, "release") as release, self.assertRaises(ValueError):
                W.dispose(state, root / "ledger", kill=True)
            release.assert_not_called()
            self.assertTrue(state["reserved"])
            for sig in (W.signal.SIGINT, W.signal.SIGTERM, W.signal.SIGHUP):
                with self.assertRaises(InterruptedError):
                    W.interrupt(sig, None)
            state["log"] = io.StringIO()
            with mock.patch.object(W, "stopped", return_value=True), mock.patch.object(W, "docker"), \
                    mock.patch.object(R, "release") as release:
                W.dispose(state, root / "ledger", kill=True)
                W.dispose(state, root / "ledger", kill=True)
            release.assert_called_once_with(root / "ledger", "fixture", True)

    def test_plan_parser_distinguishes_selected_path_and_rejects_empty_or_duplicate(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "plan.tsv"
            path.write_text("E1\tT1-sample-selected\t1\n")
            self.assertEqual(W.read_plan(path), [("E1", "T1-sample-selected", "1")])
            for text in ("", "E1\tunknown\t1\n", "E1\tsmoke\t1\nE1\tsmoke\t1\n"):
                path.write_text(text)
                with self.assertRaises(ValueError):
                    W.read_plan(path)

    def test_approval_mismatch_is_rejected_before_any_process(self):
        with mock.patch.object(W.subprocess, "Popen", side_effect=AssertionError("spawned")):
            with self.assertRaises(ValueError):
                W.run({"schema": W.SCHEMA}, Path("/unused"), [], "bad")
