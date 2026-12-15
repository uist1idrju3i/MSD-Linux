from pathlib import Path
import subprocess
import tempfile
import unittest

from persist_accept_qemu import STAGES, require_acceptance


HERE = Path(__file__).resolve().parent


class PersistAcceptance(unittest.TestCase):
    def test_profile_classifier_rejects_each_corrupted_byte(self):
        with tempfile.TemporaryDirectory() as temporary:
            binary = Path(temporary) / "profile"
            subprocess.run(["cc", "-O2", "-Wall", "-Wextra", "-Werror",
                            str(HERE / "persist-profile.c"), "-lcrypto", "-o", str(binary)], check=True)
            result = subprocess.run([str(binary), "self-test"], check=True, capture_output=True)
            self.assertEqual(result.stdout, b"PERSIST_CLASSIFIER_NEGATIVE=PASS\n")

    def test_only_complete_profile_is_accepted(self):
        for kind, valid in (("replace", ("OLD", "NEW")), ("initial", ("ABSENT", "NEW"))):
            for value in ("OLD", "NEW", "ABSENT", "PARTIAL", "", "NEW\nPERSIST_ADOPTED=OLD"):
                text = f"PERSIST_ADOPTED={value}\nPERSIST_ACCEPT=PASS\n".encode()
                if value in valid:
                    require_acceptance(text, "verify", kind)
                else:
                    with self.assertRaises(ValueError):
                        require_acceptance(text, "verify", kind)

    def test_cut_marker_must_match_boundary(self):
        for stage in STAGES:
            text = f"PERSIST_CUT_REACHED={stage}\nPERSIST_ACCEPT=PASS\n".encode()
            require_acceptance(text, "cut", stage)
            with self.assertRaises(ValueError):
                require_acceptance(text, "cut", "other")
        for text in (b"", b"PERSIST_ACCEPT=PASS\n", b"PERSIST_CUT_REACHED=temp\n"):
            with self.assertRaises(ValueError):
                require_acceptance(text, "cut", "temp")

    def test_runtime_requires_final_marker(self):
        require_acceptance(b"PERSIST_ACCEPT=PASS\n", "wired")
        for text in (b"", b"PERSIST_ACCEPT=FAIL\n", b"prefixPERSIST_ACCEPT=PASS\n"):
            with self.assertRaises(ValueError):
                require_acceptance(text, "wired")
