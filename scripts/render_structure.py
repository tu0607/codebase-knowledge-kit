#!/usr/bin/env python3
"""raw/generated/*.json から機械生成の構造 Wiki ページを作る。

出力（cwd = KB ディレクトリ）:
  - wiki/pages/overview-structure.md    … ディレクトリ構成・言語比率・規模・要注意マーカー・依存編集状況
  - wiki/pages/overview-routes.md       … URL/ルート一覧＋各エンドポイントのパラメータ（routes.json）
  - wiki/pages/overview-dependencies.md … 依存関係マップの種（deps.json の被参照ランキング）
  - wiki/pages/overview-states.md       … state の置き場と担当範囲（states.json。Terraform のみ）
  - wiki/index.md の「構造（自動生成）」セクションを更新（マーカー区間のみ）

これらは機械生成の**事実の種**。仕様文・依存関係マップ・コンテキストマップの完成は ingest（LLM）が担う。
表示は人間の読者向け（rules/schema.md「表示規約」）: AI 向けの指示は HTML コメントに入れ、
表のセルは esc() でエスケープして表を壊さない。
依存なし（標準ライブラリのみ）。
"""
import json
import pathlib

GEN = pathlib.Path("raw/generated")
PAGES = pathlib.Path("wiki/pages")
INDEX = pathlib.Path("wiki/index.md")
BEGIN, END = "<!-- BEGIN auto:structure -->", "<!-- END auto:structure -->"

# 索引・ナビに出す人間向けタイトル（slug は表示しない）
TITLES = {
    "overview-structure": "構造概要",
    "overview-routes": "URL・パラメータ一覧（自動抽出）",
    "overview-dependencies": "依存関係（自動集計）",
    "overview-states": "state 一覧（自動抽出）",
}


def esc(v):
    """Markdown 表のセル用エスケープ。`|` はセル区切りと解釈されて表が分断されるため必須。"""
    return str(v).replace("|", "\\|").replace("\n", " ").strip()


def blob_base():
    """_manifest.tsv（統一スキーマ: source_id/kind/title/path/fetched_at/canonical_url）の
    product 行から canonical_url（blob ベース URL）を得る。"""
    mf = GEN / "_manifest.tsv"
    if not mf.exists():
        return ""
    for line in mf.read_text(encoding="utf-8").splitlines():
        if line.startswith("product\t"):
            cols = line.split("\t")
            return cols[5].strip() if len(cols) > 5 else ""
    return ""


def link(path_with_anchor, base):
    if not path_with_anchor:
        return ""
    if not base:
        # 出典ベース URL が無い（原典に git remote が無い）場合はリンクにしない。
        # 相対リンクにすると Wiki 内に存在しないページ扱いになり mkdocs --strict が落ちる。
        return f"`{esc(path_with_anchor)}`"
    return f"[{esc(path_with_anchor)}]({base}/{path_with_anchor})"


def load(name):
    p = GEN / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


# ソース json の「行」が入っているキー。行ゼロならページを作らない
# （空の表を置かないため。related() のリンク切れ＝mkdocs --strict の失敗も防ぐ）
ROWS = {"routes.json": "routes", "deps.json": "files", "states.json": "states"}


def rows_of(name):
    """ページを生成するなら読み込んだ json、生成しないなら None。avail の判定と各 renderer で共用する。"""
    d = load(name)
    if not d:
        return None
    key = ROWS.get(name)
    return d if (key is None or d.get(key)) else None


def related(names, avail):
    """関連セクション。実際に生成されるページだけにリンクを張る（リンク切れを作らない）。"""
    items = [f"- [{TITLES.get(n, n)}]({n}.md)" for n in names if n in avail]
    return ["", "## 関連", "", *items] if items else []


def render_structure(base, avail):
    s = rows_of("structure.json")
    if not s:
        return None
    L = ["# 構造概要", "",
         "> このページは自動生成です。手で編集しないでください（再スキャンで更新されます）。", "",
         f"- 総ファイル数: **{s['total_files']}**",
         f"- 総コード行数: **{s['total_code_lines']:,}**", ""]
    L += ["## ディレクトリ規模", "", "| ディレクトリ | ファイル数 |", "|---|--:|"]
    L += [f"| `{esc(d['dir'])}` | {d['files']} |" for d in s["directories"][:25]]
    L += ["", "## 言語比率（拡張子別）", "", "| 拡張子 | ファイル | 行数 |", "|---|--:|--:|"]
    L += [f"| `{esc(x['ext'] or '(なし)')}` | {x['files']} | {x['lines']:,} |" for x in s["languages"][:20]]
    if s.get("markers"):
        L += ["", "## 要注意マーカー", "",
              "> 語境界で数えています（識別子や文字列リテラルの一部に含まれるものは数えません）。",
              "| マーカー | 出現数 | 自社コード | 依存ライブラリ | テスト |", "|---|--:|--:|--:|--:|"]
        L += ["| `{k}` | {c} | {o} | {d} | {t} |".format(
            k=esc(m["marker"]), c=m["count"], o=m.get("own", 0),
            d=m.get("dependency", 0), t=m.get("test", 0)) for m in s["markers"]]
    if s.get("dependency_status"):
        L += ["", "## 依存ライブラリの編集状況", "",
              "> 第三者ライブラリでも改変されている可能性があるものは対象に含めています。",
              "<!-- AI: edited/未コミット変更がある依存は、ingest 時に優先して中身を確認すること。 -->", "",
              "| 依存 | 状態 | 追跡ファイル | 未コミット変更 |", "|---|---|--:|--:|"]
        for d in s["dependency_status"]:
            L.append(f"| `{esc(d['dir'])}` | {esc(d['status'])} | {d['tracked_files']} | {d['uncommitted']} |")
            for f in d.get("uncommitted_sample", []):
                L.append(f"| | ↳ `{esc(f)}` | | |")
    L += ["", "## 規模の大きいファイル", "", "| ファイル | 行数 |", "|---|--:|"]
    L += [f"| {link(f['file'], base)} | {f['lines']:,} |" for f in s["largest_files"]]
    L += related(["overview-routes", "overview-dependencies", "overview-states"], avail)
    L += ["", "## 出典", "", "- スキャナ出力 `raw/generated/structure.json`（コードを機械走査）"]
    (PAGES / "overview-structure.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    return "コードの規模・ディレクトリ構成・言語比率・依存の編集状況"


def render_routes(base, avail):
    r = rows_of("routes.json")
    if not r:
        return None
    has_params = any(rt.get("params") for rt in r["routes"])
    L = ["# URL・パラメータ一覧（自動抽出）", "",
         f"> このページは自動生成です（{r['count']} 件）。静的解析による推定を含むため、",
         "> 実際の挙動と異なる場合があります。手で編集しないでください（再スキャンで更新されます）。",
         f"<!-- AI: source={r['source']}。命名を信用しない: これは規約/静的解析からの推定。"
         "動的ルート・誤命名はコードの挙動を読んで検証・補完し、完成版は spec-url-catalog に育てる。 -->", ""]
    head = "| メソッド | URI | パラメータ | アクション | 定義 |" if has_params else "| メソッド | URI | 名前 | アクション | 定義 |"
    sep = "|---|---|---|---|---|"
    L += [head, sep]
    for rt in r["routes"]:
        mid = ", ".join(f"`{esc(p)}`" for p in rt.get("params", [])) if has_params else esc(rt.get("name", "") or "")
        L.append("| {m} | `{u}` | {mid} | {a} | {f} |".format(
            m=esc(rt.get("method", "")), u=esc(rt.get("uri", "")), mid=mid,
            a=f"`{esc(rt['action'])}`" if rt.get("action") else "", f=link(rt.get("file", ""), base)))
    L += related(["overview-structure", "overview-dependencies"], avail)
    L += ["", "## 出典", "", "- スキャナ出力 `raw/generated/routes.json`"]
    (PAGES / "overview-routes.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    pcount = sum(len(rt.get("params", [])) for rt in r["routes"])
    return f"全 {r['count']} 件の URL/エンドポイント一覧（パラメータ {pcount} 個・定義箇所つき）"


def render_dependencies(base, avail):
    d = rows_of("deps.json")
    if not d:
        return None
    L = ["# 依存関係（自動集計）", "",
         "> クラス/モジュール間の参照を機械集計したものです。手で編集しないでください"
         "（再スキャンで更新されます）。",
         f"> 解析対象: {', '.join('`'+esc(x)+'`' for x in d.get('scanned_dirs', []))} / {d.get('file_count', 0)} ファイル。",
         "<!-- AI: これは依存関係マップの素材。ingest 時の使い方:",
         "     1. このランキングと deps.json の per-file エッジから map-dependencies（依存関係マップ）を作る。",
         "     2. 結合の塊から DDD の境界づけられたコンテキストを抽出する。",
         "     3. コンテキスト間の関係を map-context（全体マップ）にする。",
         "     4. その分類でスキャンを計画し、コンテキスト単位で複数回に分けて仕様化する。 -->", "",
         "## 参照の多いシンボル（結合の中心）", "",
         "| シンボル | 被参照数 |", "|---|--:|"]
    L += [f"| `{esc(m['symbol'])}` | {m['refs']} |" for m in d.get("most_referenced", [])]
    L += related(["overview-structure", "overview-routes", "overview-states"], avail)
    L += ["", "## 出典", "", "- スキャナ出力 `raw/generated/deps.json`（クラス依存エッジ）"]
    (PAGES / "overview-dependencies.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    return "クラス依存エッジと被参照ランキング"


def render_states(base, avail):
    """states.json（Terraform の backend 設定）→ state の置き場一覧。他スタックでは json が無く生成されない。"""
    d = rows_of("states.json")
    if not d:
        return None
    L = ["# state 一覧（自動抽出）", "",
         f"> このページは自動生成です（{d['count']} 個）。手で編集しないでください（再スキャンで更新されます）。",
         "<!-- AI: state は Terraform の変更単位＝実質的な境界づけられたコンテキスト候補。"
         "ingest では dir と key の対応を map-context の分割根拠として使う。 -->", "",
         "| ディレクトリ | backend | key | bucket | region | 定義 |", "|---|---|---|---|---|---|"]
    for st in d["states"]:
        L.append("| `{d}` | {b} | `{k}` | {bu} | {r} | {f} |".format(
            d=esc(st.get("dir", "")), b=esc(st.get("backend", "")), k=esc(st.get("key", "")),
            bu=esc(st.get("bucket", "")), r=esc(st.get("region", "")), f=link(st.get("file", ""), base)))
    L += related(["overview-structure", "overview-dependencies"], avail)
    L += ["", "## 出典", "", "- スキャナ出力 `raw/generated/states.json`（backend 設定）"]
    (PAGES / "overview-states.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    return f"{d['count']} 個の state の置き場と担当ディレクトリ"


def update_index(entries):
    PAGES.mkdir(parents=True, exist_ok=True)
    block = [BEGIN, "## 構造（自動生成）", ""]
    block += [f"- [{TITLES.get(name, name)}](pages/{name}.md) — {desc}" for name, desc in entries]
    block += ["", END]
    block_text = "\n".join(block)
    if not INDEX.exists():
        # L1（全景）の骨格。正本はテンプレートの wiki/index.md（消えていた場合の最小復元）
        INDEX.write_text(
            "# 全体像\n\n"
            "<!-- AI: この Wiki の構造規約は kb プラグインの rules/schema.md（このページ=L1、contexts/=L2、pages/=L3）。\n"
            "     方法論用語（C4/DDD/L1L2L3/ingest 等）は本文に書かない（表示規約）。 -->\n\n"
            "## 概要\n\n（未生成）\n\n"
            "## 全体マップ\n\n"
            "<!-- AI: ここはコンテキストマップの常時掲示。[[map-context]] と必ず同期する。 -->\n\n"
            "（未生成。詳細は [[map-context]]）\n\n"
            "## 領域別索引\n\n（未生成）\n\n"
            "## 横断資料\n\n- 更新履歴: [log.md](log.md)\n\n"
            + block_text + "\n", encoding="utf-8")
        return
    text = INDEX.read_text(encoding="utf-8")
    if BEGIN in text and END in text:
        INDEX.write_text(text[:text.index(BEGIN)] + block_text + text[text.index(END) + len(END):], encoding="utf-8")
    else:
        INDEX.write_text(text.rstrip() + "\n\n" + block_text + "\n", encoding="utf-8")


def main():
    PAGES.mkdir(parents=True, exist_ok=True)
    base = blob_base()
    renderers = (("overview-structure", "structure.json", render_structure),
                 ("overview-routes", "routes.json", render_routes),
                 ("overview-dependencies", "deps.json", render_dependencies),
                 ("overview-states", "states.json", render_states))
    avail = {name for name, src, _ in renderers if rows_of(src)}
    entries = []
    for name, _, fn in renderers:
        desc = fn(base, avail)
        if desc:
            entries.append((name, desc))
            print(f"   wrote wiki/pages/{name}.md")
    if entries:
        update_index(entries)
        print(f"   updated wiki/index.md ({len(entries)} 構造ページ)")


if __name__ == "__main__":
    main()
