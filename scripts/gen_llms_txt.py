#!/usr/bin/env python3
"""wiki/ から llms.txt と llms-full*.txt を生成して出力ディレクトリ（_site）に置く。

- llms.txt               … AI 向けの軽量な目次（各ページへのリンク + 1 行要約 + 全文ファイル一覧）
- llms-full.txt          … wiki 全ページを連結した全文（小〜中規模向け。互換のため常に生成）
- llms-full-<ctx>.txt    … コンテキスト（L2 `contexts/<ctx>.md`）単位の全文。Wiki が大きくなっても
                            1 ファイルの読み量が一定に保たれる。L2 が存在するときだけ生成する。
- llms-full-shared.txt   … 全景（index）と、どのコンテキストにも属さない横断・構造ページの全文。

ページの所属は L2 サブ索引内の [[page]] / (pages/xxx) 参照から機械的に解決する。
index.md / log.md と手で二重管理しないよう、wiki/ の実体から毎ビルド生成する。
使い方: python3 scripts/gen_llms_txt.py [出力ディレクトリ(既定 _site)]
環境変数 SITE_URL を与えると絶対 URL で出力する（例: https://org.github.io/repo/）。
"""
import os
import pathlib
import re
import sys

WIKI = pathlib.Path("wiki")
PAGES = WIKI / "pages"
OUT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "_site")
BASE = os.environ.get("SITE_URL", "").rstrip("/")


def url(rel):
    """wiki 内の md パスを、公開サイト上の URL（MkDocs のディレクトリ形式）に変換。"""
    if rel == "index.md":
        path = ""
    else:
        path = rel[:-3] + "/"  # foo.md -> foo/  ,  pages/x.md -> pages/x/
    return f"{BASE}/{path}" if BASE else (path or "./")


def title_and_desc(md_path):
    title = md_path.stem
    desc = ""
    for line in md_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("# ") and title == md_path.stem:
            title = s[2:].strip()
            continue
        # 1 行要約は地の文だけ拾う（表・箇条書き・引用・コメントはノイズになるので除外）
        if not s.startswith(("#", ">", "|", "-", "<!--")) and not s[:1].isdigit() and not desc:
            desc = s
    return title, desc


def read_meta():
    """mkdocs.yml から site_name / site_description を素朴に取得。"""
    name, summary = "ナレッジベース", "AI が生成・保守する LLM Wiki"
    p = pathlib.Path("mkdocs.yml")
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.startswith("site_name:"):
                name = line.split(":", 1)[1].strip()
            elif line.startswith("site_description:"):
                summary = line.split(":", 1)[1].strip()
    return name, summary


def listing(lines, paths):
    for p in paths:
        t, d = title_and_desc(p)
        rel = str(p.as_posix())[len("wiki/"):]  # wiki/pages/foo.md -> pages/foo.md
        suffix = f": {d}" if d else ""
        lines.append(f"- [{t}]({url(rel)}){suffix}")


def collect_context_pages(contexts, pages):
    """L2 サブ索引の [[page]] / (pages/xxx) 参照から所属ページを解決する。
    返り値: ({コンテキスト名: [ページ], ...}, どこにも属さないページ)"""
    by_ctx, assigned = {}, set()
    for c in contexts:
        text = c.read_text(encoding="utf-8")
        slugs = set(re.findall(r"\[\[([\w-]+)\]\]", text))
        # contexts/*.md からは `(../pages/slug.md)` と相対で張るので接頭辞を許す
        # （同じ照合が kb_health.check_unlisted にもある。変えるときは両方）
        slugs |= set(re.findall(r"\([./]*pages/([\w-]+?)(?:\.md|/)?\)", text))
        members = [p for p in pages if p.stem in slugs]
        by_ctx[c.stem] = members
        assigned |= {p.stem for p in members}
    return by_ctx, [p for p in pages if p.stem not in assigned]


def write_full(out_path, title, summary, paths):
    full = [f"# {title} — 全文", "", f"> {summary}", ""]
    for p in paths:
        if not p.exists():
            continue
        full += ["", "---", "", f"<!-- source: {p.as_posix()} -->", ""]
        full.append(p.read_text(encoding="utf-8").rstrip())
    out_path.write_text("\n".join(full) + "\n", encoding="utf-8")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    name, summary = read_meta()

    contexts = sorted((WIKI / "contexts").glob("*.md")) if (WIKI / "contexts").exists() else []
    pages = sorted(PAGES.glob("*.md")) if PAGES.exists() else []

    # --- llms.txt（L1: 全景 → L2: コンテキスト索引 → L3: ページ の順で案内） ---
    lines = [f"# {name}", "", f"> {summary}", ""]
    lines += [f"まず [全景（索引）]({url('index.md')}) を読む。"
              "コンテキスト索引（L2）→ 個別ページ（L3）の順で辿れる。", ""]
    if contexts:
        lines += ["## コンテキスト索引（L2）", ""]
        listing(lines, contexts)
        lines += [""]
    lines += ["## ページ（L3）", ""]
    if pages:
        listing(lines, pages)
    else:
        lines.append("- （まだページがありません）")
    # --- llms-full*.txt（全体は互換のため常に生成。L2 があればコンテキスト単位にも分割） ---
    write_full(OUT / "llms-full.txt", name, summary, [WIKI / "index.md", *contexts, *pages])
    split = []
    if contexts:
        by_ctx, unassigned = collect_context_pages(contexts, pages)
        for c in contexts:
            fn = f"llms-full-{c.stem}.txt"
            write_full(OUT / fn, f"{name} / {c.stem}", summary, [c, *by_ctx[c.stem]])
            split.append((fn, f"{c.stem} コンテキストの全文（{len(by_ctx[c.stem])} ページ）"))
        write_full(OUT / "llms-full-shared.txt", f"{name} / shared", summary,
                   [WIKI / "index.md", *unassigned])
        split.append(("llms-full-shared.txt",
                      f"全景と横断・未所属ページの全文（{len(unassigned)} ページ）"))

    # --- llms.txt の残り（メタ・全文ファイル一覧） ---
    lines += ["", "## メタ", ""]
    lines.append(f"- [全景（索引）]({url('index.md')}): システムコンテキスト・コンテキストマップ・索引")
    lines.append(f"- [ログ]({url('log.md')}): 取り込み・更新の履歴")
    lines += ["", "## 全文ファイル", ""]

    def txt_url(fn):
        return f"{BASE}/{fn}" if BASE else fn

    lines.append(f"- [llms-full.txt]({txt_url('llms-full.txt')}): 全ページ連結（小〜中規模向け）")
    for fn, desc in split:
        lines.append(f"- [{fn}]({txt_url(fn)}): {desc}（大きな Wiki ではこちらを推奨）")
    (OUT / "llms.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"generated: {OUT/'llms.txt'} ({len(contexts)} contexts / {len(pages)} pages), "
          f"llms-full x{1 + len(split)}")


if __name__ == "__main__":
    main()
