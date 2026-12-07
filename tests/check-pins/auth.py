"""Authentication recipe versions, patchlevel releases, and fail-closed reports."""

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("pins_auth", ROOT / ".github/scripts/check-pins.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)
SHA = "1" * 40
RECIPES = {
    "sudo": "SUDO_VERSION_MAJOR = 1.9.17\nSUDO_VERSION_MINOR = p2\n",
    "libxcrypt": "LIBXCRYPT_VERSION = 4.5.2\n",
}


class AuthPins(unittest.TestCase):
    def test_recipe_validation(self):
        self.assertEqual(M.auth_recipe_version("sudo", RECIPES["sudo"]), "1.9.17p2")
        self.assertEqual(M.auth_recipe_version("sudo", RECIPES["sudo"].replace("p2", "")), "1.9.17")
        self.assertEqual(M.auth_recipe_version("libxcrypt", RECIPES["libxcrypt"]), "4.5.2")
        for package, text in (("sudo", ""), ("libxcrypt", ""),
                              ("sudo", RECIPES["sudo"] * 2),
                              ("sudo", RECIPES["sudo"].replace("p2", "p2-rc1")),
                              ("libxcrypt", "LIBXCRYPT_VERSION = $(VALUE)\n")):
            with self.subTest(package=package, text=text), self.assertRaises(ValueError):
                M.auth_recipe_version(package, text)

    def test_patchlevel_releases_without_prerelease_or_draft(self):
        releases = [{"tag_name": name, **flags} for name, flags in (
            ("v1.9.17", {}), ("v1.9.17p2", {}), ("v1.9.17p10", {}),
            ("v1.9.18", {"prerelease": True}), ("v9.0.0", {"draft": True}),
            ("v2.0.0rc1", {}))]
        with patch.object(M, "fetch", return_value=json.dumps(releases)):
            self.assertEqual(M.latest_github_version("fixture", patchlevel=True), "v1.9.17p10")
            self.assertEqual(M.latest_github_version("fixture"), "v1.9.17")
        for body in ("[]", "{}", '[{"tag_name":"v1.9.18rc1"}]'):
            with patch.object(M, "fetch", return_value=body), self.assertRaises(ValueError):
                M.latest_github_version("fixture", patchlevel=True)

    def test_recipe_pinning_updates_and_unavailable(self):
        calls = []

        def recipe(url):
            calls.append(url)
            self.assertIn(f"/{SHA}/package/", url)
            return RECIPES["sudo" if url.endswith("/sudo.mk") else "libxcrypt"]

        with patch.object(M, "buildroot_gitlink_sha", return_value=SHA), patch.object(
                M, "fetch", side_effect=recipe), patch.object(
                M, "latest_github_version", side_effect=["v1.9.17p2", "v4.5.3"]):
            rows = M.auth_component_rows(ROOT)
        self.assertEqual([row[3] for row in rows], ["最新", "更新あり"])
        self.assertEqual(len(calls), 2)
        with contextlib.redirect_stderr(io.StringIO()), patch.object(
                M, "buildroot_gitlink_sha", return_value=SHA), patch.object(
                M, "fetch", side_effect=OSError("offline")), patch.object(
                M, "latest_github_version", side_effect=ValueError("empty")):
            rows = M.auth_component_rows(ROOT)
        self.assertEqual([row[3] for row in rows], ["確認できず", "確認できず"])
        self.assertEqual([row[1] for row in rows], ["未設定", "未設定"])


if __name__ == "__main__":
    unittest.main()
