import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CHECKER = Path(__file__).resolve().parents[2] / ".github/scripts/check-deepwiki.py"


class DeepWikiCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.checker = self.root / ".github/scripts" / CHECKER.name
        self.checker.parent.mkdir(parents=True)
        shutil.copyfile(CHECKER, self.checker)
        self.config = self.root / ".devin/wiki.json"
        self.config.parent.mkdir()
        self.page = {"title": "Overview", "purpose": "Explain the repo", "parent": None}

    def check(self, config, status=0, message=""):
        self.config.write_text(config if isinstance(config, str) else json.dumps(config),
                               encoding="utf-8")
        result = subprocess.run([sys.executable, self.checker], cwd=self.root,
                                capture_output=True, text=True, check=False)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, status, output)
        self.assertIn(message, output)

    def test_json_and_shape(self):
        cases = [
            ("{", "JSONを読み込めません"),
            ('{"repo_notes": NaN}', "JSONを読み込めません"),
            ([], "$: オブジェクト"),
            ({"pages": [self.page]}, "repo_notes: 配列"),
            ({"repo_notes": []}, "pages: 配列"),
            ({"repo_notes": [], "pages": []}, "0ページ"),
            ({"repo_notes": [{"content": 1}], "pages": [self.page]},
             "repo_notes[0].content: 文字列"),
            ({"repo_notes": [], "pages": [{**self.page, "page_notes": {}}]},
             "pages[0].page_notes: 配列"),
        ]
        for config, message in cases:
            with self.subTest(message=message):
                self.check(config, 1, message)

    def test_page_titles_and_parents(self):
        child = {**self.page, "title": "Child", "parent": "Overview"}
        self.check({"repo_notes": [], "pages": [child, self.page]})
        self.check({"repo_notes": [], "pages": [child]}, 1, "親ページが存在しません")
        self.check({"repo_notes": [], "pages": [self.page, self.page]}, 1, "ページ名が重複")
        self.check({"repo_notes": [], "pages": [{**self.page, "title": " "}]}, 1,
                   "pages[0].title: 空でない文字列")

    def test_parent_cycles(self):
        child = {**self.page, "title": "Child", "parent": "Overview"}
        ancestor = {**self.page, "parent": "Child"}
        leaf = {**self.page, "title": "Leaf", "parent": "Child"}
        self.check({"repo_notes": [], "pages": [leaf, child, self.page]})
        self.check({"repo_notes": [], "pages": [leaf, child, ancestor]}, 1,
                   "親ページが循環しています: Child -> Overview -> Child")
        self.check({"repo_notes": [], "pages": [{**self.page, "parent": "Overview"}]}, 1,
                   "親ページが循環しています: Overview -> Overview")

    def test_limits(self):
        note = {"content": "あ" * 10_000}
        pages = [{**self.page, "title": str(i)} for i in range(30)]
        pages[0]["page_notes"] = [note] * 51
        config = {"repo_notes": [note] * 49, "pages": pages}
        self.check(config, message="pages=30 notes=100 errors=0")
        self.check({**config, "pages": pages + [self.page]}, 1, "31ページ")
        self.check({**config, "repo_notes": [note] * 50}, 1, "101件")
        pages[0]["page_notes"][0] = {"content": note["content"] + "あ"}
        self.check(config, 1, "10001文字")

    def test_bare_paths_and_identifiers(self):
        config = {
            "repo_notes": [{"content": "`LICENSE`、`QEMU`、`CONFIG_BT`、`v1.2.3`"}],
            "pages": [self.page],
        }
        (self.root / "LICENSE").touch()
        self.check(config)
        (self.root / "LICENSE").unlink()
        self.check(config, 1, "パスが存在しません: LICENSE")

    def test_trailing_slash_requires_directory(self):
        (self.root / "manual").mkdir()
        (self.root / "README.md").touch()
        config = {
            "repo_notes": [{"content": "`manual/` と `README.md`"}],
            "pages": [self.page],
        }
        self.check(config)
        config["repo_notes"][0]["content"] = "`README.md/`"
        self.check(config, 1, "ディレクトリではありません: README.md/")

    def test_paths_and_skill_symlinks(self):
        skill = self.root / "vendor/yomiyasu/skills/yomiyasu"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").touch()
        for path, target in [
            (".agents/skills/yomiyasu", "../../vendor/yomiyasu/skills/yomiyasu"),
            (".claude/skills/yomiyasu", "../../.agents/skills/yomiyasu"),
        ]:
            link = self.root / path
            link.parent.mkdir(parents=True)
            link.symlink_to(target, target_is_directory=True)
        (self.root / "README.md").touch()
        config = {
            "repo_notes": [{"content": "`README.md#intro`、`/data`、`v1.2.3`"}],
            "pages": [{
                **self.page,
                "purpose": "`.agents/skills/yomiyasu/SKILL.md`",
                "page_notes": [{"content": "`.claude/skills/yomiyasu/SKILL.md` と `vendor/`"}],
            }],
        }
        self.check(config)
        for key, item, location in [
            ("content", config["repo_notes"][0], "repo_notes[0].content"),
            ("purpose", config["pages"][0], "pages[0].purpose"),
            ("content", config["pages"][0]["page_notes"][0], "pages[0].page_notes[0].content"),
        ]:
            original = item[key]
            item[key] = "`missing/topic.md`"
            self.check(config, 1, f"{location}: パスが存在しません: missing/topic.md")
            item[key] = original
        (skill / "SKILL.md").unlink()
        self.check(config, 1, "パスが存在しません: .agents/skills/yomiyasu/SKILL.md")


if __name__ == "__main__":
    unittest.main(verbosity=2)
