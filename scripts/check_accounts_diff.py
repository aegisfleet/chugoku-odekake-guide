#!/usr/bin/env python3
"""popular_posts を変更したら著者照合（captured_at 更新）を必須にするCIゲート。

使い方: python3 scripts/check_accounts_diff.py <base_ref>

base_ref と HEAD の間で data/accounts/*.yaml の popular_posts の中身
（post_url / likes）が変わっているのに、popular_posts.captured_at が
更新されていないファイルを検出する。

背景: popular_posts の著者照合（scripts/check_accounts.py）は
Instagram の認証が必要で GitHub Actions では実行できない。そのため
CI では「人気投稿を触ったら、照合日（captured_at）も更新したか」を
工程の証跡として強制し、照合本体は日次・月次ジョブ側で担保する。

終了コード: 違反があれば 1、なければ 0。base_ref が使えない場合は
検査をスキップして 0（初回 push など）。
"""
import re
import subprocess
import sys
from pathlib import Path


def git(*args: str) -> str:
    proc = subprocess.run(["git", *args], capture_output=True, text=True)
    return proc.stdout if proc.returncode == 0 else ""


def popular_block(text: str) -> tuple[str, str]:
    """(popular_posts の中身の正規化文字列, captured_at) を返す。"""
    m = re.search(r"^popular_posts:\n((?:[ ].*\n?)+)", text, re.M)
    if not m:
        return "", ""
    block = m.group(1)
    cap = re.search(r'captured_at:\s*"?(\d{4}-\d{2}-\d{2})"?', block)
    items = re.findall(r"post_url:\s*(\S+)|likes:\s*(\d+)", block)
    flat = "|".join(a or b for a, b in items)
    return flat, (cap.group(1) if cap else "")


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: check_accounts_diff.py <base_ref>")
        return 0
    base = sys.argv[1]
    root = Path(__file__).resolve().parent.parent
    if not git("rev-parse", "--verify", base):
        print(f"base_ref {base} が使えないためスキップ")
        return 0
    changed = git("diff", "--name-only", base, "HEAD", "--", "data/accounts/").split()
    problems: list[str] = []
    for rel in changed:
        old = git("show", f"{base}:{rel}")
        new = (root / rel).read_text(encoding="utf-8") if (root / rel).exists() else ""
        old_items, old_cap = popular_block(old)
        new_items, new_cap = popular_block(new)
        if old_items != new_items and old_cap == new_cap:
            problems.append(
                f"{rel}: popular_posts が変更されたのに captured_at が更新されていない"
                "（著者照合を実施し、照合日を更新すること）"
            )
    if problems:
        print(f"NG: {len(problems)} 件")
        for p in problems:
            print(f" - {p}")
        return 1
    print(f"OK: 変更のあったアカウント {len(changed)} 件すべて工程どおり")
    return 0


if __name__ == "__main__":
    sys.exit(main())
