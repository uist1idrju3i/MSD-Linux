#!/usr/bin/env python3
"""Compare the research tables with an unpacked Unbound 1.26.3 release."""

import argparse
from collections import Counter
import csv
from pathlib import Path
import re
import subprocess


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TEMPLATES = {'--enable-FEATURE', '--disable-FEATURE', '--with-PACKAGE', '--without-PACKAGE'}
HEAD = re.compile(r'^@@UAHL@([^@]+)@([^@]+)@@[^\n]*\n', re.M)
SECTIONS = {'server', 'remote-control', 'stub-zone', 'forward-zone', 'auth-zone',
            'view', 'python', 'dynlib', 'dnscrypt', 'cachedb', 'dnstap', 'rpz', 'ipset'}


def help_options(text):
    result = {}
    active = []
    for line in text.splitlines():
        if line.startswith(' ' * 20):
            for token in active:
                result[token] += ' ' + line.strip()
        elif line.lstrip().startswith('-'):
            declaration = re.split(r'\s{2,}', line.strip(), maxsplit=1)[0]
            active = [x for x in re.findall(r'--[A-Za-z][\w-]*(?:=(?:short|recursive)\b)?|(?<!\w)-[hVqCn]\b', declaration)
                      if x not in {'--enable', '--with'}]
            for token in active:
                result[token] = line.strip()
        else:
            active = []
    for token in re.findall(r'--[A-Za-z][\w-]*(?:=(?:short|recursive)\b)?', text):
        if token not in {'--enable', '--with'} and token not in result:
            result[token] = next((value for value in result.values() if token in
                                  re.findall(r'--[A-Za-z][\w-]*(?:=(?:short|recursive)\b)?', value)),
                                 next(line.strip() for line in text.splitlines() if token in line))
    return result


def accepted_options(text):
    registered = re.search(r"^ac_user_opts='\n(.*?)\n'", text, re.M | re.S)
    dispatch = re.search(r'^  case \$ac_dashdash\$ac_option in\n(.*?)^done$', text, re.M | re.S)
    if not registered or not dispatch:
        raise ValueError('configure option registry or dispatch not found')
    result = {}
    for match in re.finditer(r'^(enable|with)_([a-z0-9_]+)$', registered[1], re.M):
        name = match[2].replace('_', '-')
        prefixes = ('enable', 'disable') if match[1] == 'enable' else ('with', 'without')
        for prefix in prefixes:
            result[f'--{prefix}-{name}'] = {
                'meaning_upstream': match[0],
                'source': f'configure:{text.count(chr(10), 0, registered.start(1) + match.start()) + 1}'}
    for match in re.finditer(r'^  (-[^\n]*(?:\\\n[^\n]*)*)\)\n', dispatch[1], re.M):
        header = re.sub(r'\\\n\s*', ' ', match[1])
        for token in re.findall(r'(?<![\w-])--?[A-Za-z][A-Za-z0-9_-]*(?=[\s|)=]|$)', header):
            result.setdefault(token, {
                'meaning_upstream': header,
                'source': f'configure:{text.count(chr(10), 0, dispatch.start(1) + match.start()) + 1}'})
    return result


def runtime_options(source):
    rst = (source / 'doc/unbound.conf.rst').read_text()
    headings = list(HEAD.finditer(rst))
    result = {}
    scope = {'remote': 'remote-control', 'stub': 'stub-zone', 'forward': 'forward-zone',
             'auth': 'auth-zone'}
    for i, match in enumerate(headings):
        section = match[1].removeprefix('unbound.conf').lstrip('.') or 'server'
        section = scope.get(section, section)
        block = rst[match.end():headings[i + 1].start() if i + 1 < len(headings) else len(rst)]
        key = (section, match[2])
        result[key] = {'meaning_upstream': re.sub(r'\s+', ' ', block.strip().split('\n\n')[0]),
                       'source': f'doc/unbound.conf.rst:{rst.count(chr(10), 0, match.start()) + 1}'}
    lexer = (source / 'util/configlexer.lex').read_text()
    documented = {key for _, key in result}
    for match in re.finditer(r'^(?:<INITIAL,val>)?([a-z][a-z0-9-]*)\{COLON\}[^\n]*', lexer, re.M):
        token = match[1]
        if token not in documented:
            result[('clause' if token in SECTIONS else 'lexer', token)] = {
                'meaning_upstream': match[0],
                'source': f'util/configlexer.lex:{lexer.count(chr(10), 0, match.start()) + 1}'}
    # The example and the generated man page are independent checks on the RST inventory.
    known = {key for _, key in result}
    example = (source / 'doc/example.conf.in').read_text()
    examples = set(re.findall(r'^\s*(?:#\s*)*([a-z][a-z0-9-]*):', example, re.M))
    man = (source / 'doc/unbound.conf.5.in').read_text()
    man_keys = set(re.findall(r'^\.B (?:\\fI\\%)?([a-z][a-z0-9]*(?:\\-[a-z0-9]+)*):', man, re.M))
    man_keys = {key.replace('\\-', '-') for key in man_keys}
    # Comments such as "example:" are not directives; the lexer decides the vocabulary.
    lexer_keys = set(re.findall(r'^(?:<INITIAL,val>)?([a-z][a-z0-9-]*)\{COLON\}', lexer, re.M))
    missing = ((examples & lexer_keys) | man_keys) - known
    if missing:
        raise ValueError(f'undocumented runtime tokens: {sorted(missing)}')
    return result


def inventory(source, buildroot):
    help_text = subprocess.run([str(source.resolve() / 'configure'), '--help'],
                               check=True, text=True, capture_output=True).stdout
    if not re.search(r'\bunbound 1\.26\.3 to adapt\b', help_text):
        raise ValueError('expected Unbound 1.26.3')
    build = {('configure-template' if key in TEMPLATES else 'configure', key):
             {'meaning_upstream': value, 'source': 'configure --help'}
             for key, value in help_options(help_text).items()}
    documented = {key for _, key in build}
    for token, data in accepted_options((source / 'configure').read_text()).items():
        if token not in documented:
            build[('configure-accepted', token)] = data
    env = help_text.split('Some influential environment variables:', 1)[1]
    for key, meaning in re.findall(r'^  ([A-Z][A-Z0-9_]*)\s{2,}([^\n]+)', env, re.M):
        build[('environment', key)] = {'meaning_upstream': meaning, 'source': 'configure --help'}
    for filename in ('Config.in', 'unbound.mk'):
        text = (buildroot / 'package/unbound' / filename).read_text()
        for token in sorted(set(re.findall(r'\bBR2_[A-Z0-9_]+\b', text))):
            build.setdefault(('Buildroot-Kconfig', token), {'meaning_upstream': token,
                             'source': f'package/unbound/{filename}'})
        if filename == 'unbound.mk':
            for token in sorted(set(re.findall(r'^(?:define )?(UNBOUND_[A-Z0-9_]+)(?:\s|$)', text, re.M))):
                build[('Buildroot-make', token)] = {'meaning_upstream': token,
                                                   'source': 'package/unbound/unbound.mk'}
            for token in sorted(set(re.findall(r'--[a-z][a-z0-9-]*', text))):
                build[('Buildroot-argument', token)] = {'meaning_upstream': token,
                                                       'source': 'package/unbound/unbound.mk'}
    return build, runtime_options(source)


def compare(expected, path):
    with path.open(newline='') as stream:
        rows = list(csv.DictReader(stream))
    keys = [(row['surface'], row['option']) for row in rows]
    missing = sorted(set(expected) - set(keys))
    extra = sorted(set(keys) - set(expected))
    duplicate = sorted(key for key, count in Counter(keys).items() if count != 1)
    invalid = []
    for row in rows:
        key = (row['surface'], row['option'])
        if any(not row.get(field, '').strip() for field in
               ('meaning_upstream', 'default', 'msd_value', 'reason', 'source', 'availability', 'version_delta')):
            invalid.append(key)
        if key in expected and any(row[field] != expected[key][field]
                                   for field in ('source', 'meaning_upstream')):
            invalid.append(key)
    return len(rows), missing, extra, duplicate, invalid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--buildroot', type=Path, default=ROOT / 'vendor/buildroot')
    parser.add_argument('--tables', type=Path, default=HERE)
    args = parser.parse_args()
    status = 0
    for family, expected in zip(('BUILD', 'RUNTIME'), inventory(args.source, args.buildroot)):
        path = args.tables / f'unbound-{family.lower()}-options.csv'
        rows, missing, extra, duplicate, invalid = compare(expected, path)
        print(f'UNBOUND_{family}_OPTION_COVERAGE rows={rows} missing={len(missing)} '
              f'extra={len(extra)} duplicate={len(duplicate)} invalid={len(invalid)}')
        for name, errors in [('missing', missing), ('extra', extra), ('duplicate', duplicate), ('invalid', invalid)]:
            if errors:
                print(name, errors)
                status = 1
    return status


if __name__ == '__main__':
    raise SystemExit(main())
