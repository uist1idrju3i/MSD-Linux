#!/usr/bin/env python3
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    source = args.build.resolve() / 'build/msd-ntpsec-1.2.6'
    target = args.out.resolve()
    shutil.copytree(source, target, ignore=shutil.ignore_patterns('build', '.stamp_*', '.lock-waf*'))
    path = target / 'ntpd/ntp_loopfilter.c'
    old = path.read_text()
    anchor = '\tdouble\tfreq_adj;\n'
    assert old.count(anchor) == 1
    diagnostic = '''
    static struct timespec last_trace;
    struct timespec trace_now;
    if (clock_gettime(CLOCK_MONOTONIC, &trace_now) == 0 &&
        trace_now.tv_sec - last_trace.tv_sec >= 30) {
        last_trace = trace_now;
        msyslog(LOG_INFO, "NTS_TRACE mono=%lld uptime=%lu state=%d freq_cnt=%d pll=%d kern=%d offset=%.9f jitter=%.9f drift=%.9f poll=%d",
                (long long)trace_now.tv_sec, (unsigned long)current_time, state,
                freq_cnt, clock_ctl.pll_control, clock_ctl.kern_enable, clock_offset,
                clkstate.clock_jitter, loop_data.drift_comp, clkstate.sys_poll);
    }
'''
    path.write_text(old.replace(anchor, anchor + diagnostic))
    metadata = {'source_sha256': hashlib.sha256(old.encode()).hexdigest(),
                'instrumented_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                'states': {'NSET': 1, 'FSET': 2, 'SPIK': 3, 'FREQ': 4, 'SYNC': 5}}
    (target / 'trace-source.json').write_text(json.dumps(metadata, indent=2) + '\n')
    compiler = str(args.build.resolve() / 'host/bin/aarch64-linux-gcc')
    subprocess.run(['./waf', 'configure', '--prefix=/usr', '--libdir=/usr/lib',
                    '--cross-compiler=' + compiler,
                    '--cross-cflags=-D_LARGEFILE_SOURCE -D_LARGEFILE64_SOURCE -D_FILE_OFFSET_BITS=64 -Os -g0 -D_FORTIFY_SOURCE=3 -std=gnu99',
                    '--cross-ldflags=', '--notests', '--enable-early-droproot', '--enable-seccomp',
                    '--disable-debug-gdb', '--disable-mdns-registration', '--enable-pylib=none',
                    '--nopyc', '--nopyo', '--nopycache', '--disable-doc', '--disable-manpage'],
                   cwd=target, check=True)
    subprocess.run(['./waf', 'build', '-j2'], cwd=target, check=True)
    binary = target / 'build/main/ntpd/ntpd'
    subprocess.run([str(args.build.resolve() / 'host/bin/aarch64-linux-strip'), str(binary)], check=True)
    print('TRACE_NTPD_SHA256=' + hashlib.sha256(binary.read_bytes()).hexdigest())


if __name__ == '__main__':
    main()
