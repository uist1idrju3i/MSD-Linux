#!/usr/bin/env python3
import os
from pathlib import Path
import stat
import struct
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
READY = ROOT / "board/cardputerzero/rootfs-overlay/etc/init.d/S98msd-ready"
BOOT_INFO = ROOT / "board/cardputerzero/rootfs-overlay/usr/libexec/msd/msd-boot-info"


class ReadyTests(unittest.TestCase):
    def run_ready(self, slot, partition=None, trial=None, cmdline="", sweep=False,
                  lcd=True, action="start", root_partition=None, development=False,
                  init_name="init", entries=0, ram=True, proc_available=True):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dt = root / "dt"
            dt.mkdir()
            for name, value in (("partition", partition), ("tryboot", trial)):
                if value is not None:
                    (dt / name).write_bytes(
                        value if isinstance(value, bytes) else struct.pack(">I", value)
                    )
            if not cmdline and partition in (2, 3):
                cmdline = f"rauc.slot={'A' if partition == 2 else 'B'}"
            (root / "cmdline").write_text(cmdline)
            (root / "os-release").write_text('PRETTY_NAME="MSD/Linux v0.1.0-dev"\nVARIANT_ID=dev\n' if development else '')
            proc = root / "proc"
            (proc / "1").mkdir(parents=True)
            (proc / "sys/kernel").mkdir(parents=True)
            (proc / "mounts").write_text(f"test {root} {'tmpfs' if ram else 'ext4'} rw 0 0\n")
            if proc_available:
                (proc / "1/comm").write_text(f"{init_name}\n")
                (proc / "sys/kernel/tainted").write_text("512\n")
                (proc / "meminfo").write_text("MemTotal: 100000 kB\nMemAvailable: 98765 kB\n")
                (proc / "uptime").write_text("34.99 12.00\n")
            pstore = root / "pstore"
            pstore.mkdir()
            (pstore / "directory").mkdir()
            for n in range(entries):
                (pstore / f"console-ramoops-{n}").touch()
            ready = root / "ready-script"
            source = READY.read_text().replace("/proc/", f"{proc}/")
            ready.write_text(source.replace("/sys/fs/pstore/", f"{pstore}/"))
            sys_block = root / "sys"
            for number in (5, 6):
                device = sys_block / f"mmcblk0p{number}"
                device.mkdir(parents=True)
                (device / "dev").write_text(f"179:{number}\n")
            for name in ("console", "kmsg", "tty1"):
                if name != "tty1" or lcd:
                    (root / name).touch()
            env = os.environ.copy()
            env.update({
                "PATH": str(root) + os.pathsep + env["PATH"],
                "MSD_READY_BOOT_INFO": str(BOOT_INFO),
                "MSD_RAUC_LIBEXEC_DIR": str(BOOT_INFO.parent),
                "MSD_RAUC_DT_DIR": str(dt),
                "MSD_RAUC_CMDLINE_PATH": str(root / "cmdline"),
                "MSD_RAUC_SYS_BLOCK_DIR": str(sys_block),
                "MSD_RAUC_ROOT_DEV": str(os.makedev(179, root_partition or (6 if partition == 3 else 5))),
                "MSD_READY_CMDLINE": str(root / "cmdline"),
                "MSD_READY_RUN_DIR": str(root),
                "MSD_READY_CONSOLE": str(root / "console"),
                "MSD_READY_KMSG": str(root / "kmsg"),
                "MSD_READY_TTY1": str(root / "tty1"),
                "MSD_READY_OS_RELEASE": str(root / "os-release"),
            })
            result = subprocess.run(["sh", str(ready), action], env=env,
                                    capture_output=True, text=True, check=True)
            self.assertEqual(result.stderr, "")
            self.assertEqual(result.stdout, "")
            expected = f"Boot from slot {slot}\nMSD/Linux ready\n"
            if development:
                expected = "MSD/Linux v0.1.0-dev\n" + expected
            console = (root / "console").read_text()
            kmsg = (root / "kmsg").read_text()
            log = root / "msd-boot-health.log"
            if action != "start":
                self.assertEqual(console + kmsg, "")
                self.assertFalse((root / "msd-ready").exists())
                self.assertFalse(log.exists())
                return
            self.assertTrue((root / "msd-ready").is_file())
            if ram:
                init = {"init": "busybox", "systemd": "systemd"}.get(init_name, "unknown")
                fields = f"init={init} pstore_entries={entries} kernel_tainted=512 mem_avail_kb=98765 uptime_s=34"
                if not proc_available:
                    fields = f"init=unknown pstore_entries={entries} kernel_tainted=unknown mem_avail_kb=unknown uptime_s=unknown"
                self.assertEqual(log.read_text(), f"slot={slot.split()[0]} {fields}\n")
                self.assertEqual(stat.S_IMODE(log.stat().st_mode), 0o600)
            else:
                self.assertFalse(log.exists())
            self.assertEqual(console, "" if sweep else expected)
            self.assertEqual(kmsg, expected.replace("Boot", "<6>Boot").replace(
                "MSD/Linux", "<6>MSD/Linux") if sweep else "")
            if lcd:
                self.assertEqual((root / "tty1").read_text(), expected)
            else:
                self.assertFalse((root / "tty1").exists())

    def test_three_way_slots_and_trials_ignore_misleading_root_token(self):
        for partition, slot in ((2, "A"), (3, "B")):
            for trial in (0, 1):
                with self.subTest(partition=partition, trial=trial):
                    self.run_ready(slot + (" (try)" if trial else ""),
                                   partition, trial, f"root=/dev/mmcblk0p5 rauc.slot={slot}")

    def test_cmdline_alone_cannot_claim_a_slot(self):
        for partition, slot in ((5, "A"), (6, "B")):
            with self.subTest(partition=partition):
                self.run_ready("?", cmdline=f"quiet root=/dev/mmcblk0p{partition} rauc.slot={slot} ro")

    def test_unknown_and_token_boundaries(self):
        for cmdline in ("", "root=/dev/mmcblk0p7", "root=PARTUUID=abc",
                        "notroot=/dev/mmcblk0p5", "root=/dev/mmcblk0p50",
                        "root=/dev/mmcblk0p5 root=unknown"):
            with self.subTest(cmdline=cmdline):
                self.run_ready("?", cmdline=cmdline)

    def test_malformed_or_incomplete_dt_does_not_fall_back(self):
        for partition, trial in ((b"", 0), (b"\x02", 1),
                                 (b"\x00\x00\x00\x02\x00", 0),
                                 (0x02000000, 0), (4, 1), (2, 2),
                                 (2, b"bad"), (2, None), (None, 1)):
            with self.subTest(partition=partition, trial=trial):
                self.run_ready("?", partition, trial, "root=/dev/mmcblk0p6 rauc.slot=B")

    def test_three_way_disagreements_do_not_claim_a_slot(self):
        self.run_ready("?", 2, 0, "rauc.slot=B", root_partition=5)
        self.run_ready("?", 2, 0, "rauc.slot=A", root_partition=6)

    def test_unknown_does_not_claim_trial(self):
        self.run_ready("?", partition=4, trial=1)

    def test_missing_tty1_is_not_created(self):
        self.run_ready("A", 2, 0, lcd=False)

    def test_sweep_preserves_kmsg_ready_path(self):
        self.run_ready("B (try)", 3, 1, "msd.sweep=1 rauc.slot=B", sweep=True)

    def test_stop_does_not_emit_or_mark_ready(self):
        self.run_ready("?", action="stop")

    def test_development_banner_comes_from_ro_release(self):
        self.run_ready("A", 2, 0, development=True)

    def test_systemd_summary_counts_pstore_records(self):
        self.run_ready("B", 3, 0, init_name="systemd", entries=2)

    def test_summary_skips_non_tmpfs(self):
        self.run_ready("A", 2, 0, ram=False)

    def test_missing_proc_values_do_not_block_ready(self):
        self.run_ready("A", 2, 0, proc_available=False)


if __name__ == "__main__":
    unittest.main()
