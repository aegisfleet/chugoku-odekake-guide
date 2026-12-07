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
4. data/accounts/*.yaml の構造: ファイル名と username の一致、
   popular_posts が3件以内・likes 降順・captured_at 付きであること、
   post_url が Instagram の投稿URL形式であること。
   （著者本人かどうかの照合は認証が要るため CI ではできない。
   そちらは scripts/check_accounts.py を日次・月次ジョブ側で実行する）
5. データと生成ページの対応: data/accounts/*.yaml 全件に詳細ページ
   /accounts/<username>/ が生成され、アカウント一覧ページから
   全件へリンクされていること。同様に data/places/*.yaml 全件に
   詳細ページ /places/<slug>/ が生成されていること。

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
        cm = re.search(r'^maps_cid:\s*"?(\S+?)"?\s*$', y.read_text(encoding="utf-8"), re.M)
        if cm and not cm.group(1).isdigit():
            problems.append(f"maps_cid が数値でない: {y.name}")
        pm = re.search(r'^maps_place_id:\s*"?(\S+?)"?\s*$', y.read_text(encoding="utf-8"), re.M)
        if pm and not re.fullmatch(r"[A-Za-z0-9_-]{10,}", pm.group(1)):
            problems.append(f"maps_place_id の形式不正: {y.name}")

    # 4) 情報源アカウントYAMLの構造検査
    accounts = 0
    for y in sorted((root / "data" / "accounts").glob("*.yaml")):
        accounts += 1
        text = y.read_text(encoding="utf-8")
        m = re.search(r"^username:\s*(\S+)", text, re.M)
        if not m or m.group(1) != y.stem:
            problems.append(f"アカウントのファイル名と username が不一致: {y.name}")
            continue
        pm = re.search(r"^popular_posts:\n((?:[ ].*\n?)+)", text, re.M)
        if not pm:
            continue
        block = pm.group(1)
        if not re.search(r'captured_at:\s*"?\d{4}-\d{2}-\d{2}"?', block):
            problems.append(f"popular_posts に captured_at がない: {y.name}")
        urls = re.findall(r"post_url:\s*(\S+)", block)
        likes = [int(x) for x in re.findall(r"likes:\s*(\d+)", block)]
        if len(urls) > 3:
            problems.append(f"popular_posts が3件を超えている: {y.name} ({len(urls)}件)")
        for u in urls:
            if not re.match(r"https://www\.instagram\.com/(p|reel)/[\w-]+/$", u):
                problems.append(f"post_url の形式が不正: {y.name} {u}")
        if likes != sorted(likes, reverse=True):
            problems.append(f"popular_posts が likes 降順でない: {y.name}")

    # 5) データと生成ページの対応（全件そろっているか）
    usernames = sorted(p.stem for p in (root / "data" / "accounts").glob("*.yaml"))
    for name in usernames:
        if not (public / "accounts" / name / "index.html").exists():
            problems.append(f"アカウント詳細ページが生成されていない: /accounts/{name}/")
    idx = public / "accounts" / "index.html"
    if not idx.exists():
        problems.append("アカウント一覧ページが生成されていない")
    else:
        idx_text = idx.read_text(encoding="utf-8", errors="ignore")
        for name in usernames:
            if f"{BASE}accounts/{name}/" not in idx_text:
                problems.append(f"アカウント一覧からリンクされていない: {name}")
    place_slugs = sorted(p.stem for p in (root / "data" / "places").glob("*.yaml"))
    for slug in place_slugs:
        if not (public / "places" / slug / "index.html").exists():
            problems.append(f"スポット詳細ページが生成されていない: /places/{slug}/")

    # 6) 観光ルートYAMLの検査（stops の参照先とページ生成）
    route_slugs = []
    routes_dir = root / "data" / "routes"
    if routes_dir.exists():
        for y in sorted(routes_dir.glob("*.yaml")):
            route_slugs.append(y.stem)
            text = y.read_text(encoding="utf-8")
            for ref in re.findall(r"^\s+- place:\s*(\S+)", text, re.M):
                if ref not in place_slugs:
                    problems.append(f"ルートの参照先スポットが存在しない: {y.name} -> {ref}")
            if not (public / "routes" / y.stem / "index.html").exists():
                problems.append(f"ルート詳細ページが生成されていない: /routes/{y.stem}/")
        if route_slugs and not (public / "routes" / "index.html").exists():
            problems.append("ルート一覧ページが生成されていない")

    if problems:
        print(f"NG: {len(problems)} 件の問題")
        for p in problems:
            print(f" - {p}")
        return 1
    print(f"OK: HTML {len(html_files)} 件 / マップ埋め込み {checked} 件 / アカウント {accounts} 件 / スポット {len(place_slugs)} 件を検査")
    return 0


if __name__ == "__main__":
    sys.exit(main())
