"""Recover successful exec arguments, with their working directories, from strace."""

from ast import literal_eval
import heapq
from pathlib import PurePosixPath
import posixpath
import re


PREFIX = re.compile(r"^(\d+)\s+\d+\.\d+\s+(.*)$")
RESUMED = re.compile(r"<\.\.\. (\w+) resumed>(.*)")
QUOTED = r'"(?:\\.|[^"\\])*"'
EXEC = re.compile(
    rf'^(?:execve\(|execveat\([^,]*,\s*)({QUOTED}), \[((?:{QUOTED}(?:, )?)*)\],'
)
FORK = re.compile(r"^(?:clone3?|v?fork)\(.*\)\s+= (\d+)$")
CHDIR = re.compile(rf'^chdir\(({QUOTED})\)\s+= 0$')
FCHDIR = re.compile(r"^fchdir\(\d+<(/.*)>\)\s+= 0$")
SUCCESS = re.compile(r"\)\s+= 0$")


def trace_calls(lines):
    pending = {}
    ready = []
    for number, line in enumerate(lines, 1):
        match = PREFIX.fullmatch(line.rstrip("\n"))
        if not match:
            raise ValueError(f"unrecognized trace line {number}")
        pid, call = int(match[1]), match[2]
        if call.endswith("<unfinished ...>"):
            if pid in pending:
                raise ValueError(f"second unfinished syscall at line {number}")
            pending[pid] = (number, call.removesuffix("<unfinished ...>").rstrip())
        elif resumed := RESUMED.fullmatch(call):
            first, start = pending.pop(pid)
            if not start.startswith(resumed[1] + "("):
                raise ValueError(f"unexpected resumed syscall at line {number}")
            heapq.heappush(ready, (first, pid, start + resumed[2]))
        elif not call.startswith(("--- ", "+++ ")):
            heapq.heappush(ready, (number, pid, call))
        if call.startswith("+++ "):
            pending.pop(pid, None)
            heapq.heappush(ready, (number, pid, call))
        limit = min((entry[0] for entry in pending.values()), default=number + 1)
        while ready and ready[0][0] < limit:
            yield heapq.heappop(ready)
    if pending:
        raise ValueError(f"unfinished syscalls at end of trace: {len(pending)}")


def cwd_path(cwd, path):
    return posixpath.normpath(posixpath.join(cwd, path))


def trace_execs(lines, initial_cwd):
    directories = {}
    last_exec = {}
    for number, pid, call in trace_calls(lines):
        if not directories:
            directories[pid] = [initial_cwd]
        if pid not in directories:
            raise ValueError(f"no working directory for pid {pid} at line {number}")
        cwd = directories[pid]
        if call.startswith("+++ "):
            del directories[pid]
            last_exec.pop(pid, None)
        elif fork := FORK.fullmatch(call):
            child = int(fork[1])
            directories[child] = cwd if "CLONE_FS" in call else cwd.copy()
            last_exec[child] = last_exec.get(pid)
        elif change := CHDIR.fullmatch(call):
            cwd[0] = cwd_path(cwd[0], literal_eval(change[1]))
        elif change := FCHDIR.fullmatch(call):
            cwd[0] = change[1]
        elif call.startswith(("execve(", "execveat(")) and SUCCESS.search(call):
            match = EXEC.match(call)
            if not match:
                raise ValueError(f"missing or truncated exec arguments at line {number}")
            path = literal_eval(match[1])
            args = literal_eval("[" + match[2] + "]")
            yield number, pid, cwd[0], path, args, last_exec.get(pid)
            last_exec[pid] = number


COMPILER = re.compile(r"(?:.*-)?(?:gcc|g\+\+|cc|c\+\+)(?:-\d+(?:\.\d+)*)?$")
LINKER = re.compile(r"(?:.*-)?(?:ld(?:\.bfd|\.gold|\.lld)?|collect2)$")


def command_kind(path, args):
    name = PurePosixPath(path).name.removesuffix(".br_real")
    if name in {"configure", "Configure"} or (
            name in {"sh", "bash", "dash"} and
            any(PurePosixPath(arg).name == "configure" for arg in args[1:3])):
        return "configure"
    if name == "perl" and len(args) > 1 and PurePosixPath(args[1]).name in {"configure", "Configure"}:
        return "configure"
    if (name == "waf" and args[1:2] == ["configure"]) or (
            re.fullmatch(r"python(?:\d+(?:\.\d+)?)?", name) and len(args) >= 3
            and PurePosixPath(args[1]).name == "waf" and args[2] == "configure"):
        return "configure"
    if name == "meson" and len(args) > 1 and args[1] == "setup":
        return "meson"
    if name == "cmake" and args[1:] and not args[1].startswith(("--", "-E", "-P")):
        return "cmake"
    if name == "dtc" and "-o" in args:
        return "dtc"
    if name in {"cc1", "cc1plus", "f951", "as"} or name.endswith("-as"):
        return "compile"
    if LINKER.fullmatch(name):
        return "link" if "-o" in args else None
    if COMPILER.fullmatch(name):
        if "-E" in args and "-o" in args and any(arg.endswith(".dts") for arg in args[1:]):
            return "dts-preprocess"
        if any(arg in args for arg in ("-c", "-S")):
            return "compile"
        if "-o" in args and not any(arg in args for arg in ("-E", "-M", "-MM")):
            return "link"
    return None


def command_output(kind, args):
    if kind not in {"link", "compile", "dtc", "dts-preprocess"} or "-o" not in args:
        return None
    index = args.index("-o") + 1
    return args[index] if index < len(args) else None
