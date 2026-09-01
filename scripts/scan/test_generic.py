#!/usr/bin/env python3
"""汎用スキャンの除外・行数集計の最小セルフチェック: python3 scripts/scan/test_generic.py"""
import json
import os
import pathlib
import sys
import tempfile

d = pathlib.Path(tempfile.mkdtemp())
prod, kb = d / "product", d / "product" / "kb-core"
(prod / ".github" / "workflows").mkdir(parents=True)
(prod / "envs").mkdir()
(kb / "wiki").mkdir(parents=True)
for i in range(2):
    (prod / ".github" / "workflows" / f"w{i}.yml").write_text("name: w\n" + "  - run: x\n" * 20)
(prod / "envs" / "batch.jsonnet").write_text("{\n" + '  x: "y",\n' * 199 + "}\n")
(prod / "envs" / "config.yml").write_text("a: 1\n" * 11)
(prod / "README.md").write_text("# r\n")
(prod / ".git").write_text("gitdir: ../.git/modules/prod\n")  # submodule はここが「ファイル」
(prod / ".terraform" / "modules").mkdir(parents=True)          # terraform init の落とし物
(prod / ".terraform" / "modules" / "m.tf").write_text('module "x" {}\n')
(prod / "build").write_text("#!/bin/sh\n")                     # 除外名と同名の「ファイル」は数える
(kb / "wiki" / "leak.md").write_text("# KB 自身は数えない\n")
(prod / "src" / "kb-core").mkdir(parents=True)          # KB と同名の製品ディレクトリ
(prod / "src" / "kb-core" / "app.yml").write_text("a: 1\n")
(prod / ".claude").mkdir()
(prod / ".claude" / "settings.json").write_text("{}\n")
(prod / "vendor" / "lib").mkdir(parents=True)
(prod / "application" / "vendor").mkdir(parents=True)   # 入れ子の依存ディレクトリ
(prod / "tests").mkdir()
(prod / "envs" / "app.yml").write_text(
    '# TODO: fix\nname: "col_XXX"\n# XXX: 本物のマーカー\n# @TODO docblock 表記も数える\n')
(prod / "vendor" / "lib" / "v.yml").write_text("# @deprecated old\n# TODO vendor\n")
(prod / "application" / "vendor" / "nested.yml").write_text("# HACK nested vendor\n")
(kb / "config.yml").write_text('scan:\n  dependency_dirs: ["vendor", "application/vendor"]\n', encoding="utf-8")
(prod / "tests" / "t.yml").write_text("# FIXME in test\n")

sys.argv = ["generic.py", str(prod)]
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
os.chdir(kb)
import generic  # noqa: E402

generic.main()
s = json.loads((kb / "raw/generated/structure.json").read_text(encoding="utf-8"))
dirs = {x["dir"]: x["files"] for x in s["directories"]}
langs = {x["ext"]: x for x in s["languages"]}

# 1. .github は除外しない（workflow がデプロイ手順そのもの）
assert dirs.get(".github") == 2, dirs
assert langs[".yml"]["files"] == 8, langs[".yml"]
# 2. .jsonnet を行数・言語比率・largest に載せる
assert langs[".jsonnet"] == {"ext": ".jsonnet", "files": 1, "lines": 202}, langs.get(".jsonnet")
assert s["largest_files"][0]["file"] == "envs/batch.jsonnet", s["largest_files"][:2]
# 3. submodule ルートの .git ファイルは数えない（"." は README.md だけ）
# "." は README.md と build（除外リストと同名だがファイル）。submodule の .git だけ数えない
assert dirs.get(".") == 2, dirs
assert ".terraform" not in dirs, dirs   # terraform init の落とし物は原典ではない
# 5. KB ディレクトリ自身は名前を問わず除外（knowledgebase 固定にしない）。
#    ただし除外は「パス」で判定する —— 名前で消すと製品側の同名ディレクトリまで巻き添えになる
assert "kb-core" not in dirs, dirs
assert dirs.get("src") == 1, dirs   # 製品側の src/kb-core/ は残る
assert s["total_files"] == 11, s["total_files"]
# 既定の除外（.claude）は effective
assert ".claude" not in dirs, dirs

# 提案1/2: マーカーは語境界で数え、own / dependency / test の内訳を出す
mk = {m["marker"]: m for m in s["markers"]}
assert mk["XXX"]["count"] == 1, mk["XXX"]          # 識別子中の XXX は数えない（`# XXX:` の 1 件だけ）
assert mk["TODO"] == {"marker": "TODO", "count": 3, "own": 2, "dependency": 1, "test": 0}, mk["TODO"]
assert mk["@deprecated"]["count"] == 1, mk["@deprecated"]   # @TODO を @deprecated と二重計上しない
assert mk["@deprecated"]["dependency"] == 1 and mk["@deprecated"]["own"] == 0, mk["@deprecated"]
assert mk["FIXME"]["test"] == 1, mk["FIXME"]
# dependency_dirs は入れ子パスでも dependency に分類する（config.yml で application/vendor と書ける）
assert mk["HACK"]["dependency"] == 1 and mk["HACK"]["own"] == 0, mk["HACK"]

# 2. scan.include で DEFAULT_EXCLUDE を打ち消せる
(kb / "config.yml").write_text(
    'scan:\n  include: [".claude"]\n  dependency_dirs: ["vendor", "application/vendor"]\n', encoding="utf-8")
generic.main()
s2 = json.loads((kb / "raw/generated/structure.json").read_text(encoding="utf-8"))
assert {x["dir"]: x["files"] for x in s2["directories"]}.get(".claude") == 1, s2["directories"]
print("ok")
