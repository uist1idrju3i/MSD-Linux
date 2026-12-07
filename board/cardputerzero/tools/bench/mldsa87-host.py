#!/usr/bin/env python3
"""Probe disposable ML-DSA-87 PKI with an unmodified host RAUC."""

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import struct
import subprocess
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rauc', type=Path, required=True)
    parser.add_argument('--openssl', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    os.umask(0o077)
    rauc, openssl = str(args.rauc.resolve()), str(args.openssl.resolve())
    metadata = {'commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
                'platform': platform.platform(), 'cpu': platform.processor(), 'commands': [],
                'binaries': {p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
                             for p in (rauc, openssl)}}
    rows = []

    def run(variant, label, command, repeat=0):
        start = time.perf_counter()
        result = subprocess.run(list(map(str, command)), capture_output=True, timeout=60)
        elapsed = time.perf_counter() - start
        log = f'{variant}-{label}-{repeat}.log'
        (output / log).write_bytes(result.stdout + result.stderr)
        metadata['commands'].append({'variant': variant, 'stage': label, 'repeat': repeat,
                                     'argv': list(map(str, command)), 'exit': result.returncode,
                                     'log': log})
        rows.append([f'{variant}-{label}-{repeat}', variant, repeat, label + '_seconds',
                     f'{elapsed:.9f}', 's', str(result.returncode == 0).lower(),
                     f'exit={result.returncode}; log={log}'])
        print(f'{variant} {label} {repeat}: exit={result.returncode} seconds={elapsed:.6f}', flush=True)
        return result

    run('tools', 'openssl-version', [openssl, 'version', '-a'])
    run('tools', 'rauc-version', [rauc, '--version'])
    run('tools', 'rauc-ldd', ['ldd', rauc])
    fixture = os.urandom(16384)
    metadata['fixture_sha256'] = hashlib.sha256(fixture).hexdigest()
    for variant, algorithm in [('mldsa87', ['-algorithm', 'ML-DSA-87']),
                               ('p384', ['-algorithm', 'EC', '-pkeyopt', 'ec_paramgen_curve:P-384'])]:
        work = output / variant
        work.mkdir()
        root_key, leaf_key = work / 'root.key', work / 'release.key'
        ca, cert = work / 'root.pem', work / 'release.pem'
        for label, key in [('root', root_key), ('release', leaf_key)]:
            result = run(variant, label + '-key', [openssl, 'genpkey', *algorithm, '-out', key])
            if result.returncode:
                raise RuntimeError('Key generation failed; inspect logs')
        digest = ['-sha384'] if variant == 'p384' else []
        commands = [
            ('root-cert', [openssl, 'req', '-new', '-x509', '-key', root_key, *digest,
                           '-days', '2', '-subj', '/CN=MSD Disposable Host Root',
                           '-addext', 'basicConstraints=critical,CA:TRUE,pathlen:0',
                           '-addext', 'keyUsage=critical,keyCertSign,cRLSign', '-out', ca]),
            ('release-csr', [openssl, 'req', '-new', '-key', leaf_key,
                             '-subj', '/CN=MSD Disposable Host Release', '-out', work / 'release.csr']),
        ]
        for label, command in commands:
            if run(variant, label, command).returncode:
                raise RuntimeError('PKI setup failed; inspect logs')
        extensions = work / 'release.ext'
        extensions.write_text('basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n'
                              'extendedKeyUsage=codeSigning\n')
        command = [openssl, 'x509', '-req', '-in', work / 'release.csr', '-CA', ca,
                   '-CAkey', root_key, '-set_serial', '2', '-days', '1', *digest,
                   '-extfile', extensions, '-out', cert]
        if run(variant, 'release-cert', command).returncode:
            raise RuntimeError('Certificate issuance failed; inspect logs')
        run(variant, 'chain', [openssl, 'verify', '-CAfile', ca, cert])
        run(variant, 'certificate-text', [openssl, 'x509', '-in', cert, '-text', '-noout'])
        content = work / 'content'
        content.mkdir()
        (content / 'rootfs.img').write_bytes(fixture)
        (content / 'manifest.raucm').write_text('[update]\ncompatible=msd-host-proof\nversion=1\n'
                                             '[bundle]\nformat=verity\n'
                                             '[image.rootfs]\nfilename=rootfs.img\n')
        config = work / 'system.conf'
        config.write_text('[system]\ncompatible=msd-host-proof\nbootloader=noop\n'
                          f'data-directory={work}/data\n[keyring]\npath={ca}\n'
                          'check-purpose=codesign\n')
        with config.open('a') as stream:
            for number, name in enumerate(('A', 'B')):
                slot = work / f'slot-{name}.img'
                slot.write_bytes(bytes(1048576))
                stream.write(f'[slot.rootfs.{number}]\ndevice={slot}\ntype=raw\nbootname={name}\n')
        bundle = work / 'test.raucb'
        result = run(variant, 'bundle', [rauc, '-c', config, '--cert', cert, '--key', leaf_key,
                                       'bundle', '--mksquashfs-args=-processors 1', content, bundle])
        metadata[variant] = {'bundle_exit': result.returncode}
        if not result.returncode:
            data = bundle.read_bytes()
            size = struct.unpack('>Q', data[-8:])[0]
            cms = work / 'bundle.cms'
            cms.write_bytes(data[-8-size:-8])
            metadata[variant].update(bundle_bytes=len(data), cms_bytes=size)
            run(variant, 'cms-print', [openssl, 'cms', '-cmsout', '-print', '-inform', 'DER', '-in', cms])
            for number in range(1, 6):
                run(variant, 'info', [rauc, '-c', config, 'info', bundle], number)
            run(variant, 'extract', [rauc, '-c', config, 'extract', bundle, work / 'extracted'])
            run(variant, 'extract-trusted', [rauc, '-c', config, 'extract', '--trust-environment',
                                           bundle, work / 'extracted-trusted'])
            other_ca = output / ('p384' if variant == 'mldsa87' else 'mldsa87') / 'root.pem'
            if other_ca.exists():
                run(variant, 'wrong-ca', [rauc, '--keyring', other_ca, 'info', bundle])
            run(variant, 'install', [rauc, '-c', config, 'install', '--override-boot-slot=A', bundle])
        detached = work / 'detached.der'
        direct = run(variant, 'cms-explicit', [openssl, 'cms', '-sign', '-binary',
                     '-in', content / 'rootfs.img', '-signer', cert, '-inkey', leaf_key,
                     '-md', 'sha512' if variant == 'mldsa87' else 'sha384',
                     '-outform', 'DER', '-out', detached])
        if not direct.returncode:
            run(variant, 'explicit-print', [openssl, 'cms', '-cmsout', '-print', '-inform',
                                          'DER', '-in', detached])
            for number in range(1, 6):
                run(variant, 'cms-verify', [openssl, 'cms', '-verify', '-binary', '-inform', 'DER',
                     '-in', detached, '-content', content / 'rootfs.img', '-CAfile', ca,
                     '-purpose', 'any', '-out', os.devnull], number)
        signature = work / 'raw.sig'
        run(variant, 'raw-sign', [openssl, 'pkeyutl', '-sign', '-rawin', '-in', content / 'rootfs.img',
                                '-inkey', leaf_key, '-out', signature])
        if signature.exists():
            metadata[variant]['raw_signature_bytes'] = signature.stat().st_size
    p384, ml = output / 'p384', output / 'mldsa87'
    if (p384 / 'bundle.cms').exists():
        manifest, cms = ml / 'signed-manifest', ml / 'inline.der'
        result = run('manual', 'manifest', [openssl, 'cms', '-verify', '-inform', 'DER',
                     '-in', p384 / 'bundle.cms', '-CAfile', p384 / 'root.pem', '-purpose', 'any',
                     '-out', manifest])
        if result.returncode == 0:
            result = run('manual', 'sign', [openssl, 'cms', '-sign', '-binary', '-nodetach',
                         '-nosmimecap', '-in', manifest, '-signer', ml / 'release.pem',
                         '-inkey', ml / 'release.key', '-md', 'sha512', '-outform', 'DER', '-out', cms])
            if result.returncode == 0:
                data = (p384 / 'test.raucb').read_bytes()
                size = struct.unpack('>Q', data[-8:])[0]
                signed = cms.read_bytes()
                bundle = ml / 'manual.raucb'
                bundle.write_bytes(data[:-8-size] + signed + struct.pack('>Q', len(signed)))
                metadata['manual'] = {'cms_bytes': len(signed), 'bundle_bytes': bundle.stat().st_size}
                run('manual', 'cms-print', [openssl, 'cms', '-cmsout', '-print', '-inform', 'DER', '-in', cms])
                for number in range(1, 6):
                    run('manual', 'info', [rauc, '-c', ml / 'system.conf', 'info', bundle], number)
                run('manual', 'wrong-ca', [rauc, '--keyring', p384 / 'root.pem', 'info', bundle])
                run('manual', 'extract', [rauc, '-c', ml / 'system.conf', 'extract',
                                         '--trust-environment', bundle, ml / 'manual-extracted'])
                corrupt = ml / 'corrupt.raucb'
                payload = bytearray(bundle.read_bytes())
                payload[100] ^= 1
                corrupt.write_bytes(payload)
                run('manual', 'corrupt-extract', [rauc, '-c', ml / 'system.conf', 'extract',
                         '--trust-environment', corrupt, ml / 'corrupt-extracted'])
                run('manual', 'install', [rauc, '-c', ml / 'system.conf', 'install',
                                         '--override-boot-slot=A', bundle])
    with (output / 'results.csv').open('x', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(['run_id', 'variant', 'repeat', 'metric', 'value', 'unit', 'valid', 'note'])
        writer.writerows(rows)
    (output / 'metadata.json').write_text(json.dumps(metadata, indent=2) + '\n')


if __name__ == '__main__':
    main()
