#!/usr/bin/env python3
"""関連投稿のいいね数更新スクリプト（ローカル実行用）。

使い方:
  python3 scripts/refresh_likes.py <slug> [<slug> ...]
  python3 scripts/refresh_likes.py --oldest N   # checked_at が古い順に N 件
  python3 scripts/refresh_likes.py --dry-run <slug> ...

data/places/<slug>.yaml の related_posts.items を instagram-cli の
post --url で引き直し、likes を現在値に更新して反応の大きい順に
並び替え、related_posts.captured_at を当日にする（全件取得できた
場合のみ）。著者が items の author と食い違う項目は更新せず警告する。
likes が無い項目（取得不可で省略されていたもの）は取得できれば補う。
Threads 等 Instagram 以外のURLは対象外としてそのまま残す。

Instagram の認証情報が必要なため GitHub Actions では実行できない。
週次再確認ジョブ（月曜）から、対象ページ分をまとめて実行する想定。
レート制限（429）を受けたらその時点で打ち切り、未処理分を明示する。

終了コード: 0=全件成功 / 1=取得失敗・著者不一致あり / 2=レート制限で打ち切り
"""
import json
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

CLI = "/opt/hatch/bin/instagram-cli"
ACCOUNT_ID = os.environ.get("ODEKAKE_IG_ACCOUNT_ID", "17841400956193324")
PLACES = Path(__file__).resolve().parent.parent / "data" / "places"

ITEM_RE = re.compile(r"^(\s*- \{.*post_url:\s*\"?([^\" ,}]+)\"?.*\})\s*$")
AUTHOR_RE = re.compile(r"author:\s*\"?@?([^\" ,}]+)\"?")
LIKES_RE = re.compile(r"likes:\s*(\d+)")


def fetch_post(url: str) -> dict | None:
    """投稿URLから投稿情報を返す。取得できなければ None。"""
    proc = subprocess.run(
        [CLI, "post", "--account-id", ACCOUNT_ID, "--url", url],
        capture_output=True, text=True, timeout=60,
    )
    out = proc.stdout or ""
    try:
        posts = json.loads(out).get("posts") or []
    except (json.JSONDecodeError, AttributeError):
        posts = []
    if posts:
        return posts[0]
    # 投稿が取れなかった場合のみレート制限を判定する
    # （成功時のJSONにも画像URL等で "429" が含まれうるため）
    if "rate" in (out + proc.stderr).lower() and \
            "limit" in (out + proc.stderr).lower():
        raise RuntimeError("rate_limited")
    return None


def refresh_file(path: Path, dry_run: bool) -> tuple[int, int, int]:
    """1ファイル分を更新する。(更新件数, 失敗件数, 対象外件数) を返す。"""
    lines = path.read_text(encoding="utf-8").splitlines()
    # related_posts.items の行範囲を特定する
    start = end = None
    in_related = False
    for i, line in enumerate(lines):
        if line.startswith("related_posts:"):
            in_related = True
        elif in_related and re.match(r"^\S", line):
            in_related = False
        if in_related and re.match(r"^\s*items:", line):
            start = i + 1
        elif start is not None and end is None and not re.match(r"^\s*- ", line):
            end = i
    if start is None:
        print(f"{path.stem}: related_posts.items が無いためスキップ")
        return 0, 0, 0
    if end is None:
        end = len(lines)

    updated = failed = skipped = 0
    new_items: list[tuple[int, str]] = []  # (likes, 行) 並び替え用
    for line in lines[start:end]:
        m = ITEM_RE.match(line)
        if not m:
            new_items.append((-1, line))
            continue
        url = m.group(2)
        old = LIKES_RE.search(line)
        old_likes = int(old.group(1)) if old else -1
        if "instagram.com" not in url:
            skipped += 1
            new_items.append((old_likes, line))
            continue
        post = fetch_post(url)  # rate_limited は呼び出し側へ
        if post is None or post.get("likes") is None:
            failed += 1
            print(f"{path.stem}: 取得失敗 {url}")
            new_items.append((old_likes, line))
            continue
        author_m = AUTHOR_RE.search(line)
        if author_m and post.get("username") and \
                author_m.group(1).lower() != post["username"].lower():
            failed += 1
            print(f"{path.stem}: 著者不一致 {url} "
                  f"(記録 @{author_m.group(1)} / 実際 @{post['username']})")
            new_items.append((old_likes, line))
            continue
        likes = int(post["likes"])
        if old:
            new_line = LIKES_RE.sub(f"likes: {likes}", line, count=1)
        else:
            new_line = re.sub(r"(posted_at:\s*[\d-]+,\s*)",
                              rf"\g<1>likes: {likes}, ", line, count=1)
            if new_line == line:
                new_line = line.replace("note:", f"likes: {likes}, note:", 1)
        if new_line != line:
            updated += 1
        new_items.append((likes, new_line))

    # 反応の大きい順（likes 無しは末尾、元の相対順を維持）
    ordered = [ln for _, ln in sorted(new_items, key=lambda t: -t[0])]
    new_lines = lines[:start] + ordered + lines[end:]
    if failed == 0:
        today = date.today().isoformat()
        new_lines = [
            re.sub(r"(captured_at:\s*)[\d-]+", rf"\g<1>{today}", ln, count=1)
            if ln.strip().startswith("captured_at:") else ln
            for ln in new_lines
        ]
    if not dry_run and new_lines != lines:
        path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    print(f"{path.stem}: 更新 {updated} / 失敗 {failed} / 対象外 {skipped}"
          + (" (dry-run)" if dry_run else ""))
    return updated, failed, skipped


def oldest_slugs(n: int) -> list[str]:
    dated = []
    for p in PLACES.glob("*.yaml"):
        m = re.search(r"checked_at:\s*([\d-]+)", p.read_text(encoding="utf-8"))
        dated.append((m.group(1) if m else "9999-99-99", p.stem))
    return [slug for _, slug in sorted(dated)[:n]]


def main(argv: list[str]) -> int:
    dry_run = "--dry-run" in argv
    args = [a for a in argv if a != "--dry-run"]
    if args[:1] == ["--oldest"] and len(args) == 2:
        slugs = oldest_slugs(int(args[1]))
    elif args:
        slugs = args
    else:
        print(__doc__)
        return 1
    total_failed = 0
    for i, slug in enumerate(slugs):
        path = PLACES / f"{slug}.yaml"
        if not path.exists():
            print(f"{slug}: ファイルが無い")
            total_failed += 1
            continue
        try:
            _, failed, _ = refresh_file(path, dry_run)
        except RuntimeError:
            print(f"レート制限のため打ち切り。未処理: {slugs[i:]}")
            return 2
        total_failed += failed
    return 1 if total_failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
