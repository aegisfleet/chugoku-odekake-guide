#!/usr/bin/env python3
"""ビルド成果物の検証スクリプト（CI用）。

使い方: python3 scripts/check_site.py [public_dir]

チェック内容:
1. 生成HTML内の内部リンク（"/" 始まり）がすべて baseURL のサブパス
   /chugoku-odekake-guide/ で始まっていること。
2. 各スポット詳細ページのアクセスマップ埋め込み（iframe）について、
   q パラメータを1回URLデコードした結果に "%" が残っていないこと
   （＝二重エンコードされていないこと）。maps_url の query が
   パーセントエンコード済みでも生の日本語でも正しく表示されるための検証。
3. data/places/*.yaml の maps_url がすべて query パラメータを持ち、
   デコードすると空でない文字列になること。

終了コード: 問題があれば 1、なければ 0。
"""
import re
import sys
import urllib.parse
from pathlib import Path

BASE = "/chugoku-odekake-guide/"
MAP_Q_RE = re.compile(r"maps\.google\.com/maps\?q=([^&\"'\s>]+)")
LINK_RE = re.compile(r'(?:href|src)="?(/[^"\s>]*)')


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    public = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "public"
    problems: list[str] = []

    # 1) 内部リンクのサブパス検査
    html_files = sorted(public.rglob("*.html"))
    if not html_files:
        problems.append(f"生成HTMLが見つかりません: {public}")
    for f in html_files:
        text = f.read_text(encoding="utf-8", errors="ignore")
        for m in LINK_RE.finditer(text):
            url = m.group(1)
            if url.startswith("//"):
                continue
            if not url.startswith(BASE):
                problems.append(f"内部リンクがサブパス外: {f.relative_to(public)} -> {url}")

    # 2) マップ埋め込みの二重エンコード検査
    place_pages = sorted((public / "places").glob("*/index.html"))
    checked = 0
    for f in place_pages:
        text = f.read_text(encoding="utf-8", errors="ignore")
        for m in MAP_Q_RE.finditer(text):
            checked += 1
            decoded = urllib.parse.unquote(m.group(1))
            if not decoded.strip():
                problems.append(f"マップのqが空: {f.parent.name}")
            elif "%" in decoded:
                problems.append(
                    f"マップのqが二重エンコードの疑い: {f.parent.name} -> {decoded[:40]}"
                )
    if place_pages and checked == 0:
        problems.append("マップ埋め込みが1件も見つかりません")

    # 3) YAML側 maps_url の形式検査
    for y in sorted((root / "data" / "places").glob("*.yaml")):
        m = re.search(r'^maps_url:\s*"([^"]+)"', y.read_text(encoding="utf-8"), re.M)
        if not m:
            problems.append(f"maps_url がない/形式不正: {y.name}")
            continue
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(m.group(1)).query)
        q = qs.get("query", [""])[0]
        if not q.strip():
            problems.append(f"maps_url の query が空: {y.name}")

    if problems:
        print(f"NG: {len(problems)} 件の問題")
        for p in problems:
            print(f" - {p}")
        return 1
    print(f"OK: HTML {len(html_files)} 件 / マップ埋め込み {checked} 件を検査")
    return 0


if __name__ == "__main__":
    sys.exit(main())
