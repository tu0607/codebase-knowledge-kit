#!/usr/bin/env python3
"""kb_health / gen_llms_txt の索引参照照合と mkdocs フックの最小セルフチェック。

  python3 scripts/test_kb_health.py
"""
import importlib.util
import os
import pathlib
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gen_llms_txt  # noqa: E402
import kb_health  # noqa: E402


def load_hooks():
    spec = importlib.util.spec_from_file_location("kbhooks", HERE.parent / "template" / "kb" / "hooks.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Stub:
    """mkdocs の File / Files / Page の代役（フックが触る属性だけ持つ）。"""

    def __init__(self, **kw):
        self.__dict__.update(kw)

    def documentation_pages(self):
        return self.pages

    def is_documentation_page(self):
        return True


def fixture(wiki):
    (wiki / "pages").mkdir(parents=True)
    (wiki / "contexts").mkdir()
    (wiki / "index.md").write_text(
        "# 索引\n- [受注](contexts/orders.md)\n- [カタログ](pages/spec-url-catalog.md)\n", encoding="utf-8")
    (wiki / "contexts" / "orders.md").write_text(
        "# 受注\n- [サマリ](../pages/summary-orders.md)\n- [[entity-order]]\n", encoding="utf-8")
    titles = {"spec-url-catalog": "URL カタログ", "summary-orders": "注文サマリ",
              "entity-order": "注文エンティティ", "orphan": "孤立ページ"}
    for slug, t in titles.items():
        (wiki / "pages" / f"{slug}.md").write_text(f"# {t}\n", encoding="utf-8")
    # H1 の前にコードフェンスがあり、その中に `# …` が入っているページ
    (wiki / "pages" / "entity-order.md").write_text(
        "```sh\n# これは見出しではない\n```\n\n# 注文エンティティ\n", encoding="utf-8")


def main():
    hooks = load_hooks()
    cwd = pathlib.Path.cwd()
    with tempfile.TemporaryDirectory() as d:
        wiki = pathlib.Path(d) / "wiki"
        fixture(wiki)

        # --- 不具合1: contexts/*.md からの `(../pages/…)` を掲載として数える
        os.chdir(d)
        assert kb_health.check_unlisted() == ["orphan"], kb_health.check_unlisted()
        os.chdir(cwd)

        # --- 不具合1（同じ regex の 2 箇所目）: contexts の所属ページ解決
        ctxs = [wiki / "contexts" / "orders.md"]
        pages = sorted((wiki / "pages").glob("*.md"))
        by_ctx, orphans = gen_llms_txt.collect_context_pages(ctxs, pages)
        assert [p.stem for p in by_ctx["orders"]] == ["entity-order", "summary-orders"], by_ctx
        assert [p.stem for p in orphans] == ["orphan", "spec-url-catalog"], orphans

        # --- 不具合2: `[[slug]]` → [タイトル](相対パス.md)
        files = Stub(pages=[Stub(src_uri=p.relative_to(wiki).as_posix(), abs_src_path=str(p))
                            for p in sorted(wiki.rglob("*.md"))])
        run = lambda src_uri, md: hooks.on_page_markdown(md, Stub(file=Stub(src_uri=src_uri)), None, files)

        assert run("contexts/orders.md", "[[entity-order]]") == "[注文エンティティ](../pages/entity-order.md)"
        assert run("pages/summary-orders.md", "[[entity-order]]") == "[注文エンティティ](entity-order.md)"
        assert run("index.md", "[[entity-order]]") == "[注文エンティティ](pages/entity-order.md)"
        # 存在しない slug はそのまま（kb_health のリンク切れ検査に任せる）
        assert run("index.md", "関連: [[nope]] と [[orphan]]") == "関連: [[nope]] と [孤立ページ](pages/orphan.md)"
        # コード内の [[slug]] は書き換えない（フェンス・インラインコードとも）
        fenced = "前\n```md\n[[orphan]]\n```\n`[[orphan]]` と ``[[orphan]]``\n後 [[orphan]]\n"
        out = run("index.md", fenced)
        assert out.count("[[orphan]]") == 3, out
        assert out.endswith("後 [孤立ページ](pages/orphan.md)\n"), out
        # ~~~ フェンスも同じ扱い
        assert run("index.md", "~~~\n[[orphan]]\n~~~\n") == "~~~\n[[orphan]]\n~~~\n"
    print("ok")


if __name__ == "__main__":
    main()
