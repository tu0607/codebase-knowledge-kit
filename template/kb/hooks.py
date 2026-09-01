"""MkDocs フック: `[[slug]]` を相対マークダウンリンクに展開する。

rules/schema.md は「関連」節に `[[other-page]]` と書く規約だが、MkDocs 標準の
wikilinks 拡張は (1) ラベルに slug をそのまま出す（schema.md「slug は表示しない」に反する）
(2) pages/ と contexts/ をまたぐ相対解決ができない。ここで `[タイトル](../pages/slug.md)`
に書き換えて MkDocs 本体の .md リンク解決に載せる。存在しない slug は書き換えずに残し、
リンク切れの検出は kb_health.py に任せる（重複して警告しない）。

`[[...]]` の照合は kb_health.py（リンク切れ検査）と gen_llms_txt.py（所属解決）にもある。
記法を変えるときは 3 箇所とも直すこと。なお llms.txt 側は展開せず `[[slug]]` のまま出す
（読み手が AI で、slug がそのまま内部参照として使えるため）。
"""
import functools
import posixpath
import re

# コードは素通しし、コード外の [[slug]] だけを拾う。順番が優先順位:
# フェンス（```/~~~）→ インラインコード（`…`）→ wikilink。
# ponytail: 4 スペースインデントのコードブロックは見ていない。必要になったら本物の
# Markdown パーサ（on_page_content で HTML を触る）へ移す。
RE_TARGET = re.compile(
    r"(?ms)^ {0,3}(`{3,}|~{3,}).*?^ {0,3}\1[^\n]*$"   # フェンス（開始と同じ記号で閉じる）
    r"|``[^`]+``|`[^`\n]+`"                            # インラインコード
    r"|\[\[([\w-]+)\]\]")                              # wikilink
FENCES = ("```", "~~~")


@functools.lru_cache(maxsize=None)
def title_of(path):
    """ページの H1。コードフェンス内の `# …` はコメントであって見出しではないので飛ばす。"""
    fence = ""
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            stripped = line.lstrip()
            if fence:
                if stripped.startswith(fence):
                    fence = ""
                continue
            if stripped[:3] in FENCES:
                fence = stripped[:3]
                continue
            if line.startswith("# "):
                return line[2:].strip()
    return posixpath.basename(path).removesuffix(".md")


def on_page_markdown(markdown, page, config, files):
    here = posixpath.dirname(page.file.src_uri) or "."
    pages = {}
    for f in files.documentation_pages():
        # プラグインが動的に足したページは実ファイルを持たない（abs_src_path が None）。
        # title_of が開けないので対象外にする。
        if f.is_documentation_page() and f.abs_src_path:
            pages[posixpath.basename(f.src_uri).removesuffix(".md")] = f

    def link(m):
        slug = m.group(2)
        if slug is None:            # フェンス／インラインコードにマッチ＝そのまま残す
            return m.group(0)
        f = pages.get(slug)
        if f is None:               # 未作成の slug も残す（リンク切れ検出は kb_health.py）
            return m.group(0)
        return f"[{title_of(f.abs_src_path)}]({posixpath.relpath(f.src_uri, here)})"

    return RE_TARGET.sub(link, markdown)
