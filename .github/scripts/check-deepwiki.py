#!/usr/bin/env python3
import json
import re
import sys
from pathlib import Path


CONFIG = ".devin/wiki.json"
MAX_PAGES = 30
MAX_NOTES = 100
MAX_NOTE_CHARS = 10_000
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
PATH_TOKEN = re.compile(r"(?:\./)?[\w.-]+(?:/[\w.-]+)*/?")
FILE_NAME = re.compile(r"\.[A-Za-z][\w-]*$")
EXTENSIONLESS_NAMES = {"COPYING", "Dockerfile", "LICENSE", "Makefile", "README"}


def reject_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


def check(root, config):
    errors = []
    bare_paths = EXTENSIONLESS_NAMES | {entry.name for entry in root.iterdir()}

    def error(location, message):
        errors.append(f"{CONFIG}: {location}: {message}")

    def array(value, location):
        if not isinstance(value, list):
            error(location, "配列が必要です")
            return []
        return value

    def check_paths(text, location):
        for _, span in CODE_SPAN.findall(text):
            token = span.strip()
            path = token.split("#", 1)[0]
            if not PATH_TOKEN.fullmatch(path):
                continue
            if ("/" not in path and not path.startswith(".")
                    and not FILE_NAME.search(path) and path not in bare_paths):
                continue
            try:
                target = (root / path).resolve(strict=True)
            except (OSError, RuntimeError):
                error(location, f"パスが存在しません: {path}")
                continue
            if not target.is_relative_to(root):
                error(location, f"リポジトリ外のパスです: {path}")
            elif path.endswith("/") and not target.is_dir():
                error(location, f"ディレクトリではありません: {path}")

    def check_notes(notes, location):
        for index, note in enumerate(notes):
            item = f"{location}[{index}]"
            if not isinstance(note, dict):
                error(item, "オブジェクトが必要です")
                continue
            content = note.get("content")
            if not isinstance(content, str):
                error(f"{item}.content", "文字列が必要です")
            else:
                if len(content) > MAX_NOTE_CHARS:
                    error(f"{item}.content", f"{len(content)}文字（上限 {MAX_NOTE_CHARS}）")
                check_paths(content, f"{item}.content")
            if "author" in note and not isinstance(note["author"], str):
                error(f"{item}.author", "文字列が必要です")

    if not isinstance(config, dict):
        error("$", "オブジェクトが必要です")
        return errors, 0, 0

    repo_notes = array(config.get("repo_notes"), "repo_notes")
    pages = array(config.get("pages"), "pages")
    if not 1 <= len(pages) <= MAX_PAGES:
        error("pages", f"{len(pages)}ページ（1から{MAX_PAGES}まで）")
    check_notes(repo_notes, "repo_notes")
    note_count = len(repo_notes)
    titles = set()
    parents = []
    for index, page in enumerate(pages):
        item = f"pages[{index}]"
        if not isinstance(page, dict):
            error(item, "オブジェクトが必要です")
            continue
        title = page.get("title")
        if not isinstance(title, str) or not title.strip():
            error(f"{item}.title", "空でない文字列が必要です")
            title = None
        elif title in titles:
            error(f"{item}.title", f"ページ名が重複しています: {title}")
            title = None
        else:
            titles.add(title)
        purpose = page.get("purpose")
        if not isinstance(purpose, str):
            error(f"{item}.purpose", "文字列が必要です")
        else:
            check_paths(purpose, f"{item}.purpose")
        parent = page.get("parent")
        if parent is not None:
            if not isinstance(parent, str):
                error(f"{item}.parent", "文字列または null が必要です")
            else:
                parents.append((title, f"{item}.parent", parent))
        notes = array(page.get("page_notes", []), f"{item}.page_notes")
        note_count += len(notes)
        check_notes(notes, f"{item}.page_notes")

    hierarchy = {}
    for title, location, parent in parents:
        if parent not in titles:
            error(location, f"親ページが存在しません: {parent}")
        elif title is not None:
            hierarchy[title] = (location, parent)
    checked = set()
    for title in hierarchy:
        chain = []
        while title in hierarchy and title not in checked:
            if title in chain:
                cycle = " -> ".join(chain[chain.index(title):] + [title])
                error(hierarchy[title][0], f"親ページが循環しています: {cycle}")
                break
            chain.append(title)
            title = hierarchy[title][1]
        checked.update(chain)

    if note_count > MAX_NOTES:
        error("repo_notes + page_notes", f"{note_count}件（上限 {MAX_NOTES}）")
    return errors, len(pages), note_count


def main():
    root = Path(__file__).resolve().parents[2]
    try:
        config = json.loads(
            (root / CONFIG).read_text(encoding="utf-8"), parse_constant=reject_constant
        )
    except (OSError, ValueError) as exc:
        print(f"{CONFIG}: JSONを読み込めません: {exc}", file=sys.stderr)
        return 1

    errors, pages, notes = check(root, config)
    for error in errors:
        print(error, file=sys.stderr)
    print(f"DeepWiki: pages={pages} notes={notes} errors={len(errors)}")
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
