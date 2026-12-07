#!/usr/bin/env python3
"""直近に変更されたスポット／ルート／アカウントのURLをIndexNowへ通知する。

IndexNowはBing等が対応する即時インデックス通知プロトコル（Googleは未対応）。
キーファイル static/<key>.txt がサイト配下に置かれるため、通知できるのは
その配下のURLのみで、当サイトの全URLが該当する。
"""

import argparse
import json
import pathlib
import re
import subprocess
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = "https://aegisfleet.github.io/chugoku-odekake-guide/"
HOST = "aegisfleet.github.io"
ENDPOINT = "https://api.indexnow.org/indexnow"


def find_key() -> str:
    for p in sorted((ROOT / "static").glob("*.txt")):
        if re.fullmatch(r"[0-9a-f]{32}", p.stem):
            return p.stem
    raise SystemExit("IndexNowキーファイル static/<32桁hex>.txt が見つかりません")


def changed_urls(hours: int) -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(ROOT), "log", f"--since={hours} hours ago",
         "--name-only", "--pretty=format:"],
        capture_output=True, text=True, check=True,
    ).stdout
    urls: set[str] = set()
    for line in out.splitlines():
        line = line.strip()
        m = re.match(r"data/(places|routes|accounts)/([^/]+)\.yaml$", line)
        if m:
            urls.add(f"{BASE}{m.group(1)}/{m.group(2)}/")
            if m.group(1) == "routes":
                urls.add(f"{BASE}routes/")
                urls.add(BASE)
    return sorted(urls)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=25)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    key = find_key()
    urls = changed_urls(args.hours)
    print(f"対象URL: {len(urls)}件（直近{args.hours}時間の変更）")
    for u in urls:
        print(f" - {u}")
    if not urls:
        return 0
    if args.dry_run:
        print("dry-runのため送信しません")
        return 0

    body = json.dumps({
        "host": HOST,
        "key": key,
        "keyLocation": f"{BASE}{key}.txt",
        "urlList": urls,
    }).encode()
    req = urllib.request.Request(
        ENDPOINT, data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            print(f"IndexNow応答: HTTP {resp.status}")
            return 0 if resp.status in (200, 202) else 1
    except urllib.error.HTTPError as e:
        print(f"IndexNow応答: HTTP {e.code} {e.read().decode(errors='ignore')[:300]}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
