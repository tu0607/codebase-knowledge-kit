#!/usr/bin/env python3
"""構造ページ生成の最小セルフチェック: python3 scripts/test_render_structure.py

行ゼロのソースからページを作らないこと、関連リンクが生成済みページだけを指すこと
（mkdocs --strict はリンク切れでビルドを落とす）を見る。
"""
import json
import os
import pathlib
import sys
import tempfile

kb = pathlib.Path(tempfile.mkdtemp())
gen = kb / "raw" / "generated"
gen.mkdir(parents=True)
(kb / "wiki").mkdir()
(gen / "_manifest.tsv").write_text(
    "# source_id\tkind\ttitle\tpath\tfetched_at\tcanonical_url\n"
    "product\tcode\tp\t/tmp/p\t2026-01-01\t\n", encoding="utf-8")  # 出典ベース URL なし
(gen / "structure.json").write_text(json.dumps({
    "root": "p", "total_files": 1, "total_code_lines": 4,
    "directories": [{"dir": ".", "files": 1}], "languages": [{"ext": ".tf", "files": 1, "lines": 4}],
    "markers": [], "largest_files": [{"file": "main.tf", "lines": 4}], "dependency_status": [],
}), encoding="utf-8")
(gen / "deps.json").write_text(json.dumps({
    "scanned_dirs": ["."], "file_count": 1, "most_referenced": [{"symbol": "./m", "refs": 1}],
    "files": [{"file": "main.tf", "defines": [], "uses": ["./m"]}],
}), encoding="utf-8")
# 行ゼロ: ページを作ってはいけない（作ると空の表になり、関連リンクも切れる）
(gen / "routes.json").write_text(json.dumps({"source": "x", "count": 0, "routes": []}), encoding="utf-8")
(gen / "states.json").write_text(json.dumps({"count": 0, "states": []}), encoding="utf-8")

os.chdir(kb)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import render_structure  # noqa: E402

render_structure.main()

pages = sorted(p.name for p in (kb / "wiki" / "pages").glob("*.md"))
assert pages == ["overview-dependencies.md", "overview-structure.md"], pages

body = "\n".join((kb / "wiki" / "pages" / p).read_text(encoding="utf-8") for p in pages)
body += (kb / "wiki" / "index.md").read_text(encoding="utf-8")
for dangling in ("overview-routes.md", "overview-states.md"):
    assert dangling not in body, dangling  # 生成していないページへのリンクを残さない
# 出典ベース URL が無いときはリンクにしない（相対リンクは mkdocs --strict を落とす）
assert "`main.tf`" in body and "](main.tf)" not in body, body
print("ok")
