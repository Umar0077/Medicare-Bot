import shutil
import tempfile
import unittest
from pathlib import Path
from scripts.lint_asterisk_examples import ROOT, validate, sections


class InactiveAsteriskExamplesTests(unittest.TestCase):
    def test_reviewed_templates(self):
        self.assertTrue(validate().startswith('PASS'))

    def test_unsafe_mutations_rejected(self):
        mutations = [
            ('sip', '192.0.2.12', '192.0.2.11'),
            ('sip', 'directmedia=no', 'directmedia=yes'),
            ('sip', 'allow=alaw', 'allow=g729'),
            ('sip', '<LAB_A_INBOUND_SECRET>', 'not-a-placeholder'),
            ('manager', 'write=', 'write=originate'),
            ('manager', 'enabled=no', 'enabled=yes'),
            ('extensions', 'Hangup(21)', 'Dial(SIP/fictional)'),
            ('extensions', ';@ same', 'same'),
        ]
        for name, old, new in mutations:
            with self.subTest(name=name, new=new), tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp)
                for source in (ROOT/'deploy/asterisk').glob('*.example'):
                    shutil.copyfile(source, target/source.name)
                file = target/f'{name}.lab.conf.example'
                file.write_text(file.read_text().replace(old,new))
                with self.assertRaises(ValueError):
                    validate(target)

    def test_duplicate_sections_and_active_includes_rejected(self):
        for text in (';@ [a]\n;@ [a]', '#include other.conf', ';@ host=x'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                sections(text)
