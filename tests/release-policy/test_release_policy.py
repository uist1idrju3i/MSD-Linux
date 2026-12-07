import json
import os
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


POLICY = runpy.run_path(str(Path(__file__).resolve().parents[2] /
                            ".github/scripts/check-release-policy.py"))


class ProductionPolicyTest(unittest.TestCase):
    def test_remote_option_rechecks_after_local_and_environment_policy(self):
        main = POLICY["main"]
        calls = []
        with patch.dict(main.__globals__, {
                "check_signing_check": lambda: calls.append("local"),
                "check_production": lambda **kwargs: calls.append(("production", kwargs)),
                "check_remote_signing_check": lambda: calls.append("remote")}), patch(
                "sys.argv", ["check-release-policy.py", "--signing-check", "--remote"]):
            self.assertEqual(main(), 0)
        self.assertEqual(calls, ["local", ("production", {"signing_check": True}), "remote"])

    def test_remote_check_rejects_incomplete_pagination(self):
        def fetch(endpoint):
            self.assertIn("/tags?", endpoint)
            return [{"commit": {"sha": "b" * 40}}] * 100
        with patch.dict(os.environ, {"GITHUB_REPOSITORY": "owner/repo", "GITHUB_SHA": "a" * 40}):
            with self.assertRaisesRegex(ValueError, "pagination limit"):
                POLICY["check_remote_signing_check"](fetch)

    def test_remote_check_accepts_unchanged_untagged_main(self):
        calls = []
        def fetch(endpoint):
            calls.append(endpoint)
            return [] if "/tags?" in endpoint else {"object": {"type": "commit", "sha": "a" * 40}}
        with patch.dict(os.environ, {"GITHUB_REPOSITORY": "owner/repo", "GITHUB_SHA": "a" * 40}):
            POLICY["check_remote_signing_check"](fetch)
        self.assertEqual(calls, ["repos/owner/repo/tags?per_page=100&page=1",
                                 "repos/owner/repo/git/ref/heads/main"])

    def test_remote_check_rejects_moved_main_and_tags_including_later_pages(self):
        for moved, tagged, pages in ((True, False, 1), (False, True, 1), (False, True, 2)):
            calls = []
            def fetch(endpoint):
                calls.append(endpoint)
                if "/tags?" not in endpoint:
                    return {"object": {"type": "commit", "sha": ("b" if moved else "a") * 40}}
                if pages == 2 and endpoint.endswith("page=1"):
                    return [{"name": f"other-{index}", "commit": {"sha": "c" * 40}}
                            for index in range(100)]
                return [{"name": "any-tag", "commit": {"sha": "a" * 40}}] if tagged else []
            with self.subTest(moved=moved, tagged=tagged, pages=pages), patch.dict(
                    os.environ, {"GITHUB_REPOSITORY": "owner/repo", "GITHUB_SHA": "a" * 40}):
                with self.assertRaisesRegex(ValueError, "remote main moved" if moved else "remote tag"):
                    POLICY["check_remote_signing_check"](fetch)
            if pages == 2:
                self.assertTrue(any(endpoint.endswith("page=2") for endpoint in calls))

    def test_remote_check_fails_closed_on_unavailable_or_malformed_results(self):
        for data in ({}, [{"commit": {"sha": ""}}], [{"commit": {}}], None):
            def fetch(endpoint):
                if data is None:
                    raise OSError("remote unavailable")
                return data
            with self.subTest(data=data), patch.dict(
                    os.environ, {"GITHUB_REPOSITORY": "owner/repo", "GITHUB_SHA": "a" * 40}):
                with self.assertRaises((ValueError, KeyError, OSError)):
                    POLICY["check_remote_signing_check"](fetch)

    def test_manual_check_requires_main_dispatch_and_an_untagged_checkout(self):
        check = POLICY["check_signing_check"]
        env = {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/main",
               "GITHUB_REF_NAME": "main", "GITHUB_SHA": "a" * 40}
        def git(*args):
            return "" if args[0] == "tag" else "a" * 40
        with patch.dict(check.__globals__, {"git": git}), patch.dict(os.environ, env):
            check()
            for invalid in ({"GITHUB_EVENT_NAME": "push"}, {"GITHUB_REF": "refs/heads/topic"},
                            {"GITHUB_REF_NAME": "topic"}, {"GITHUB_SHA": "b" * 40}):
                with self.subTest(invalid=invalid), patch.dict(os.environ, invalid):
                    with self.assertRaises(ValueError):
                        check()
            with patch.dict(check.__globals__, {"git": lambda *args: "a" * 40}):
                with self.assertRaisesRegex(ValueError, "untagged"):
                    check()

    def test_manual_check_requires_exact_temporary_main_allowlist(self):
        environment = {"can_admins_bypass": False,
                       "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True},
                       "protection_rules": [{"type": "required_reviewers", "reviewers": [{}]}]}
        entries = [{"type": "tag", "name": "v*"}, {"type": "branch", "name": "main"}]
        def check(policies, **kwargs):
            def fetch(endpoint):
                return environment if endpoint.endswith("/environments/production") else policies
            with patch.dict(os.environ, {"GITHUB_REPOSITORY": "owner/repo"}):
                POLICY["check_production"](fetch, **kwargs)
        good = {"total_count": 2, "branch_policies": entries}
        check(good, signing_check=True)
        with self.assertRaises(ValueError):
            check(good)
        for invalid in ([], entries[:1], entries + [{"type": "branch", "name": "*"}],
                        [{"type": "tag", "name": "v*"}, {"type": "branch", "name": "topic"}]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                check({"total_count": len(invalid), "branch_policies": invalid}, signing_check=True)

    def test_requires_exact_production_policy(self):
        good_environment = {
            "can_admins_bypass": False,
            "deployment_branch_policy": {
                "protected_branches": False, "custom_branch_policies": True,
            },
            "protection_rules": [{"type": "required_reviewers", "reviewers": [{}]}],
        }
        good_policy = {"total_count": 1, "branch_policies": [{"type": "tag", "name": "v*"}]}

        def check(environment, policies):
            def fetch(endpoint):
                if endpoint.endswith("/environments/production"):
                    return environment
                self.assertTrue(endpoint.endswith("/deployment-branch-policies?per_page=100"))
                return policies
            with patch.dict(os.environ, {"GITHUB_REPOSITORY": "owner/repo"}):
                POLICY["check_production"](fetch)

        check(good_environment, good_policy)
        for environment, policies in (
            (good_environment | {"can_admins_bypass": True}, good_policy),
            (good_environment | {"protection_rules": []}, good_policy),
            (good_environment, good_policy | {"total_count": 2}),
            (good_environment, good_policy | {"branch_policies": [{"type": "branch", "name": "v*"}]}),
        ):
            with self.subTest(environment=environment, policies=policies):
                with self.assertRaises(ValueError):
                    check(environment, policies)

    def test_tag_push_must_match_checkout_and_main(self):
        original = Path.cwd()
        with TemporaryDirectory() as tmp:
            os.chdir(tmp)
            def git(*args):
                return subprocess.check_output(
                    ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
                    text=True,
                ).strip()

            try:
                git("init", "-q")
                git("commit", "--allow-empty", "-qm", "main")
                head = git("rev-parse", "HEAD")
                git("update-ref", "refs/remotes/origin/main", head)
                git("-c", "tag.gpgSign=false", "tag", "v1.2.3")
                event = Path("event.json")
                event.write_text(json.dumps({"deleted": False}), encoding="utf-8")
                env = {
                    "GITHUB_EVENT_NAME": "push", "GITHUB_EVENT_PATH": str(event),
                    "GITHUB_REF": "refs/tags/v1.2.3", "GITHUB_REF_NAME": "v1.2.3",
                    "GITHUB_SHA": head,
                }
                with patch.dict(os.environ, env):
                    self.assertEqual(POLICY["check_tag"](), "v1.2.3")
                    git("commit", "--allow-empty", "-qm", "unmerged")
                    with self.assertRaises(ValueError):
                        POLICY["check_tag"]()
                    git("-c", "tag.gpgSign=false", "tag", "--force", "v1.2.3")
                    with patch.dict(os.environ, {"GITHUB_SHA": git("rev-parse", "HEAD")}):
                        with self.assertRaises(subprocess.CalledProcessError):
                            POLICY["check_tag"]()
            finally:
                os.chdir(original)

    def test_rc_tag_requires_unrecorded_version_with_increasing_commit_time(self):
        original = Path.cwd()
        with TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                subprocess.run(["git", "init", "-q"], check=True)
                def git(*args):
                    return subprocess.check_output(
                        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
                        text=True,
                        env=os.environ | {"GIT_COMMITTER_DATE": "2026-11-28T00:00:00Z"},
                    ).strip()
                Path("CHANGELOG.md").write_text(
                    "## [1.2.3] - 2026-11-28\n## [1.2.3-rc.1] - 2026-11-28\n", encoding="utf-8",
                )
                Path("docs/releases").mkdir(parents=True)
                ledger = Path("docs/releases/releases.csv")
                header = "tag,semver,prerelease,commit,update_number,signing_key,release_url,assets_sha256,note\n"
                ledger.write_text(header + "v1.2.2,1.2.2,false,old,100,,,,\n", encoding="utf-8")
                git("add", "CHANGELOG.md", str(ledger))
                git("commit", "-qm", "release")
                candidate = git("rev-parse", "HEAD")
                git("update-ref", "refs/remotes/origin/main", candidate)
                POLICY["check_version"]("v1.2.3-rc.1")
                POLICY["check_version"]("v1.2.3")
                for tag in ("v1.2.3-rc.01", "v1.2.3+test"):
                    with self.subTest(tag=tag), self.assertRaises(ValueError):
                        POLICY["check_version"](tag)
                ledger.write_text(header + "v1.2.2,1.2.2,false,old,1999999999,,,,\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "commit time"):
                    POLICY["check_version"]("v1.2.3-rc.1")
                git("commit", "-qam", "new ledger entry")
                git("update-ref", "refs/remotes/origin/main", git("rev-parse", "HEAD"))
                git("switch", "--detach", candidate)
                with self.assertRaisesRegex(ValueError, "origin/main release ledger"):
                    POLICY["check_version"]("v1.2.3-rc.1")
            finally:
                os.chdir(original)
