#!/usr/bin/env python3
import argparse
import csv
import hashlib
import sys
from collections import defaultdict
from pathlib import Path

PHASES = ("normal", "reconnect", "error", "stop")
ROLES = (
    "msd-dns-launch", "dns-probe", "unbound", "msd-time-launch", "ntpd",
    "network-guard-wifi", "network-guard-dhcp", "msd-network-launch",
    "msd-firewall-monitor", "msd-firewall", "msd-wifi", "wpa_supplicant",
    "dhcpcd", "dhcpcd-manager", "dhcpcd-privileged", "dhcpcd-network",
    "dhcpcd-control", "dhcpcd-bpf", "rauc", "rauc-nbd", "syslogd", "klogd",
    "watchdog", "mdev",
)


def sets(text):
    calls = defaultdict(set)
    roles, parents, execs = {}, {}, defaultdict(set)
    direct = set()
    phases, errors = set(), set()
    for line in text:
        fields = line.split()
        if not fields:
            continue
        event, *data = fields
        if event == "SURVEY_PHASE":
            phases.add(data[0])
        elif event in ("SURVEY_TRACE_ERRORS", "SURVEY_ABI"):
            errors.add(data[0])
        elif event == "SURVEY_PID":
            phase, tid, name, *_ = data
            roles[phase, tid] = name
        elif event in ("SURVEY_CHILD", "SURVEY_THREAD"):
            phase, pid, tid = data
            parents[phase, tid] = (phase, pid)
            if event == "SURVEY_CHILD":
                direct.add((phase, tid))
        elif event == "SURVEY_EXEC":
            phase, tid, name = data
            execs[phase, tid].add(name)
        elif event == "SURVEY_CALL":
            phase, tid, call = data
            calls[phase, tid].add(call)

    def role(key, seen):
        if key in seen:
            return "unattributed"
        if execs[key]:
            return next(iter(execs[key])) if len(execs[key]) == 1 else "multiple-exec"
        if key in roles:
            return roles[key]
        if key in parents:
            ancestor = role(parents[key], seen | {key})
            if (key in direct and ancestor == "msd-dns-launch"
                    and {"landlock_restrict_self", "socket"} <= calls[key]):
                return "dns-probe"
            if key in direct and ancestor == "msd-dns-launch":
                return "dns-child-unclassified"
            if key in direct and ancestor == "dhcpcd-privileged":
                return "dhcpcd-privileged-child"
            return ancestor
        return "unattributed"

    result = defaultdict(set)
    for (phase, tid), names in calls.items():
        result[phase, role((phase, tid), set())].update(names)
    if "SURVEY_DONE=1" not in text:
        errors.update(phases)
    return result, phases, errors


def rows(slot, data, wanted=ROLES, phases_wanted=PHASES):
    sets_by_role, phases, errors = sets(data.decode().splitlines())
    origin = hashlib.sha256(data).hexdigest()
    for phase in phases_wanted:
        observed = {role for observed_phase, role in sets_by_role if observed_phase == phase}
        for role in sorted(set(wanted) | observed):
            calls = ";".join(sorted(sets_by_role.get((phase, role), ())))
            status = ("not-run" if phase not in phases else "partial" if phase in errors
                      else "observed" if calls else "not-observed")
            digest = hashlib.sha256(calls.encode()).hexdigest() if calls else ""
            yield slot, phase, role, status, calls, digest, origin


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--slot-a", type=Path, required=True)
    parser.add_argument("--slot-b", type=Path, required=True)
    parser.add_argument("--rauc-a", type=Path)
    parser.add_argument("--rauc-b", type=Path)
    parser.add_argument("--earlier-wired", action="append", nargs=3, default=[],
                        metavar=("TRIAL", "SLOT", "LOG"))
    args = parser.parse_args()
    output = csv.writer(sys.stdout, lineterminator="\n")
    output.writerow(("trial", "slot", "phase", "role", "status", "syscalls", "set_sha256", "log_sha256"))
    for slot, path in (("A", args.slot_a), ("B", args.slot_b)):
        output.writerows(("wired", *row) for row in rows(slot, path.read_bytes()))
    for trial, slot, path in args.earlier_wired:
        output.writerows((trial, *row) for row in rows(slot, Path(path).read_bytes()))
    for slot, path in (("A", args.rauc_a), ("B", args.rauc_b)):
        if path is not None:
            output.writerows(("rauc-info", *row) for row in rows(
                slot, path.read_bytes(), ("rauc", "rauc-nbd")))


if __name__ == "__main__":
    main()
