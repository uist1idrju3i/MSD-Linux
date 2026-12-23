import csv
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location('unbound_options', Path(__file__).with_name('check-unbound-options.py'))
inventory = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(inventory)


class UnboundInventoryTests(unittest.TestCase):
    def test_inventory_rejects_other_releases(self):
        for version in ('1.26.2', '1.26.30'):
            with self.subTest(version=version), patch.object(inventory.subprocess, 'run') as run:
                run.return_value.stdout = f"'configure' configures unbound {version} to adapt to many kinds of systems."
                with self.assertRaisesRegex(ValueError, r'expected Unbound 1\.26\.3'):
                    inventory.inventory(Path('.'), Path('.'))

    def test_help_aliases_and_templates(self):
        options = inventory.help_options('''  -h, --help              show help
      --help=short        short help
  --with-pythonmodule     build Python or --without-pythonmodule
                          disable the engine
  --enable-FEATURE[=ARG]  generic template
  --with-PACKAGE[=ARG]    generic template
  --disable-option-checking ignore --enable/--with typos
''')
        self.assertEqual(set(options), {'-h', '--help', '--help=short', '--with-pythonmodule',
                                       '--without-pythonmodule', '--disable-option-checking',
                                       '--enable-FEATURE', '--with-PACKAGE'})
        self.assertIn('disable the engine', options['--with-pythonmodule'])

    def test_empty_help(self):
        self.assertEqual(inventory.help_options(''), {})

    def test_wrapped_option_alias_keeps_description_and_default(self):
        options = inventory.help_options('''  --with-dynlibmodule     build dynamic library module, or
                          --without-dynlibmodule to disable it. (default=no)
  --with-next             next option
''')
        description = ('--with-dynlibmodule     build dynamic library module, or '
                       '--without-dynlibmodule to disable it. (default=no)')
        self.assertEqual(options['--with-dynlibmodule'], description)
        self.assertEqual(options['--without-dynlibmodule'], description)
        self.assertNotIn('next option', options['--with-dynlibmodule'])

    def test_accepted_options_include_hidden_inverse_and_literal_aliases(self):
        text = """ac_user_opts='
with_pic
with_aix_soname
enable_debug
'
  case $ac_dashdash$ac_option in
  -prefix | --prefix | --pref)
    ac_prev=prefix ;;
  -prefix=* | --prefix=* | --pref=*)
    prefix=$ac_optarg ;;
  -with-* | --with-*)
    generic=yes ;;
done
"""
        options = inventory.accepted_options(text)
        self.assertEqual(set(options), {'--with-pic', '--without-pic', '--with-aix-soname',
                                       '--without-aix-soname', '--enable-debug', '--disable-debug',
                                       '-prefix', '--prefix', '--pref'})
        self.assertEqual(options['--with-pic'], {'meaning_upstream': 'with_pic', 'source': 'configure:2'})
        self.assertNotIn('--with-', options)

    def test_missing_configure_registry_is_error(self):
        with self.assertRaisesRegex(ValueError, 'registry or dispatch'):
            inventory.accepted_options('')

    def runtime_fixture(self, root, man=''):
        (root / 'doc').mkdir()
        (root / 'util').mkdir()
        (root / 'doc/unbound.conf.rst').write_text('''@@UAHL@unbound.conf.forward@name@@: *<name>*
    Forward name.

@@UAHL@unbound.conf.stub@name@@: *<name>*
    Stub name.
''')
        (root / 'doc/example.conf.in').write_text('# example: not a directive\n# name: example.org\n')
        (root / 'doc/unbound.conf.5.in').write_text(man)
        (root / 'util/configlexer.lex').write_text('name{COLON} { token; }\n<INITIAL,val>include{COLON} { token; }\n')

    def test_runtime_preserves_scope_and_include(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.runtime_fixture(root, '.B name: <name>\n')
            self.assertEqual(set(inventory.runtime_options(root)),
                             {('forward-zone', 'name'), ('stub-zone', 'name'), ('lexer', 'include')})

    def test_uncovered_man_token_is_error(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.runtime_fixture(root, '.B future\\-option: <value>\n')
            with self.assertRaisesRegex(ValueError, 'future-option'):
                inventory.runtime_options(root)

    def test_compare_normal_empty_missing_duplicate_and_invalid(self):
        expected = {('server', 'name'): {'meaning_upstream': 'Name.', 'source': 'source:1'}}
        fields = ['surface', 'option', 'meaning_upstream', 'default', 'msd_value', 'reason',
                  'source', 'availability', 'version_delta']
        row = dict.fromkeys(fields, 'set')
        row.update(surface='server', option='name', **expected[('server', 'name')])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'options.csv'
            def write(rows):
                with path.open('w', newline='') as stream:
                    writer = csv.DictWriter(stream, fields)
                    writer.writeheader()
                    writer.writerows(rows)
            write([row])
            self.assertEqual(inventory.compare(expected, path), (1, [], [], [], []))
            write([])
            self.assertEqual(inventory.compare(expected, path)[1], [('server', 'name')])
            self.assertEqual(inventory.compare({}, path), (0, [], [], [], []))
            write([row, row])
            self.assertEqual(inventory.compare(expected, path)[3], [('server', 'name')])
            write([dict(row, reason='')])
            self.assertEqual(inventory.compare(expected, path)[4], [('server', 'name')])
            write([dict(row, source='stale:1')])
            self.assertEqual(inventory.compare(expected, path)[4], [('server', 'name')])
            write([dict(row, option='extra')])
            self.assertEqual(inventory.compare(expected, path)[2], [('server', 'extra')])


if __name__ == '__main__':
    unittest.main()
