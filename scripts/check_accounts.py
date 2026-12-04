#!/usr/bin/env python3
"""情報源アカウントの popular_posts 著者照合スクリプト（ローカル実行用）。

使い方: python3 scripts/check_accounts.py [username ...]

data/accounts/*.yaml の popular_posts に載っている各投稿を
instagram-cli の post --url で引き直し、実際の著者（username）が
アカウント本人のものと一致するか照合する。

背景: instagram-cli の posts 系コマンドは、同一運営者の別アカウントの
投稿を返すことがある（2026-12-01 に @shimane_trip_ の popular_posts へ
@sanin_cafe_trip の投稿が混入した事故が発端）。post --url の著者は
正しいため、これで照合できる。

Instagram の認証情報が必要なため GitHub Actions では実行できない。
月次運用など、Muse VM 上での実行を想定する。

引数に username を渡すとそのアカウントだけ、省略すると全件を照合する。
終了コード: 不一致があれば 1、なければ 0。レート制限を受けたら
その時点で打ち切り、未照合分を明示して 2 を返す。
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

CLI = "/opt/hatch/bin/instagram-cli"
ACCOUNT_ID = os.environ.get("ODEKAKE_IG_ACCOUNT_ID", "17841400956193324")


def parse_account(path: Path) -> tuple[str, list[str]]:
    text = path.read_text(encoding="utf-8")
    m = re.search(r"^username:\s*(\S+)", text, re.M)
    username = m.group(1) if m else path.stem
    urls: list[str] = []
    in_popular = False
    for line in text.splitlines():
        if line.startswith("popular_posts:"):
            in_popular = True
        elif in_popular and re.match(r"^\S", line):
            in_popular = False
        if in_popular:
            u = re.search(r"post_url:\s*(\S+)", line)
            if u:
                urls.append(u.group(1))
    return username, urls


def fetch_author(url: str) -> str | None:
    """投稿URLから実際の著者 username を返す。取得できなければ None。"""
    proc = subprocess.run(
        [CLI, "post", "--account-id", ACCOUNT_ID, "--url", url],
        capture_output=True, text=True, timeout=60,
    )
    out = proc.stdout or ""
    if "rate" in (out + proc.stderr).lower() and "limit" in (out + proc.stderr).lower():
        raise RuntimeError("rate_limited")
    try:
        data = json.loads(out)
        posts = data.get("posts") or []
        if posts:
            return posts[0].get("username")
    except (json.JSONDecodeError, AttributeError):
        pass
    return None


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    targets = sys.argv[1:]
    files = sorted((root / "data" / "accounts").glob("*.yaml"))
    if targets:
        files = [f for f in files if f.stem in targets]
    problems: list[str] = []
    checked_posts = 0
    for f in files:
        username, urls = parse_account(f)
        for url in urls:
            try:
                author = fetch_author(url)
            except RuntimeError:
                print(f"レート制限のため打ち切り（照合済み投稿 {checked_posts} 件）")
                for p in problems:
                    print(f" - {p}")
                return 2
            checked_posts += 1
            if author is None:
                problems.append(f"著者を取得できず: @{username} {url}")
            elif author != username:
                problems.append(
                    f"著者不一致: @{username} の popular_posts に @{author} の投稿 {url}"
                )
        print(f"checked @{username}: {len(urls)} posts")
    if problems:
        print(f"NG: {len(problems)} 件の問題")
        for p in problems:
            print(f" - {p}")
        return 1
    print(f"OK: {len(files)} アカウント / 投稿 {checked_posts} 件すべて著者一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
