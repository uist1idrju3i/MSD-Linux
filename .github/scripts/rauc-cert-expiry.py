#!/usr/bin/env python3
"""Check a public release certificate and create at most one issue per expiry."""

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import ssl
import subprocess


def gh(*args, body=None):
    return subprocess.run(["gh", *args], input=body, text=True, capture_output=True, check=True).stdout


def expiry(certificate):
    data = certificate.read_bytes()
    if b"PRIVATE KEY" in data or data.count(b"-----BEGIN CERTIFICATE-----") != 1:
        raise ValueError("expected one public release certificate")
    value = subprocess.run(["openssl", "x509", "-in", str(certificate), "-noout", "-enddate"],
                           text=True, capture_output=True, check=True).stdout.strip()
    if not value.startswith("notAfter="):
        raise ValueError("missing certificate expiry")
    return datetime.fromtimestamp(ssl.cert_time_to_seconds(value.removeprefix("notAfter=")), timezone.utc)


def existing(repository, title):
    page = 1
    while True:
        rows = json.loads(gh("api", "--method", "GET",
                             f"repos/{repository}/issues?state=all&per_page=100&page={page}"))
        if not isinstance(rows, list):
            raise ValueError("invalid issue listing")
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("title"), str):
                raise ValueError("invalid issue entry")
            if row["title"] == title and "pull_request" not in row:
                return True
        if len(rows) < 100:
            return False
        page += 1


def monitor(certificate, repository, now=None):
    if not certificate.exists():
        return "公開release証明書は未登録です。期限監視を省略しました。"
    ends = expiry(certificate)
    now = now or datetime.now(timezone.utc)
    if ends - now > timedelta(days=30):
        return f"公開release証明書の期限は{ends.isoformat()}です。残り30日超です。"
    if not repository or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("a GitHub owner/repository is required")
    title = f"RAUC release証明書の更新: {ends.isoformat()}"
    if existing(repository, title):
        return "同じ期限のIssueは作成済みです。重複作成しません。"
    body = (f"release証明書の期限は{ends.isoformat()}です。残り30日以内、または期限切れです。\n\n"
            "`docs/RAUC-PKI.md`に従い、offlineのCAで新しいrelease証明書を発行し、"
            "公開証明書とrelease用Secretを更新してください。root CAの秘密鍵はGitHubへ渡しません。")
    gh("issue", "create", "--repo", repository, "--title", title, "--body-file", "-", body=body)
    return "証明書の更新Issueを作成しました。"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--certificate", type=Path, default=Path("board/cardputerzero/keys/rauc-release.pem"))
    args = parser.parse_args()
    result = monitor(args.certificate, os.environ.get("GITHUB_REPOSITORY"))
    print(result)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as stream:
            stream.write(result + "\n")


if __name__ == "__main__":
    main()
