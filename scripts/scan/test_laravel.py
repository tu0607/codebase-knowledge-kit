#!/usr/bin/env python3
"""laravel アダプタの最小セルフチェック: python3 scripts/scan/test_laravel.py

見るのは主に**出力先**。パーサが正しくても、書き出し先が KB の外だと利用者には
「件数は表示されるのにファイルが無い」ように見える（アダプタ規約: cwd = KB ディレクトリ）。
"""
import json
import pathlib
import subprocess
import sys
import tempfile

KIT = pathlib.Path(__file__).resolve().parents[2]
d = pathlib.Path(tempfile.mkdtemp())
prod, kb = d / "prod", d / "kb"
(prod / "routes").mkdir(parents=True)
(prod / "app").mkdir()
kb.mkdir()
(prod / "composer.json").write_text('{"require":{"laravel/framework":"^10.0"}}\n', encoding="utf-8")
(prod / "artisan").write_text("", encoding="utf-8")
(prod / "routes" / "api.php").write_text(
    "<?php\nRoute::post('/items', [ItemController::class, 'store']);\nRoute::get('/health', fn () => 'ok');\n",
    encoding="utf-8")
(prod / "routes" / "web.php").write_text(
    "<?php\nRoute::get('/', [HomeController::class, 'index']);\n", encoding="utf-8")
(prod / "app" / "ItemController.php").write_text(
    "<?php\nclass ItemController extends Controller {}\n", encoding="utf-8")

assert subprocess.run(["bash", KIT / "scripts/adapters/laravel/detect", prod]).returncode == 0
before = sorted(p.name for p in (KIT / "scripts").iterdir())
subprocess.run(["bash", KIT / "scripts/adapters/laravel/extract", prod],
               cwd=kb, check=True, stdout=subprocess.DEVNULL)

# 1. 出力は cwd（KB ディレクトリ）配下に落ちる
gen = kb / "raw" / "generated"
assert (gen / "routes.json").is_file(), sorted(p.name for p in kb.rglob("*"))
# 2. キット側を汚さない（スクリプト自身の位置から出力先を組み立てない）
assert sorted(p.name for p in (KIT / "scripts").iterdir()) == before, "キットに書き込んだ"
# 3. extract の規約どおり依存エッジも出す
assert (gen / "deps.json").is_file(), sorted(p.name for p in gen.iterdir())

r = json.loads((gen / "routes.json").read_text(encoding="utf-8"))
assert r["source"] == "static" and r["count"] == 3, r
assert {(x["method"], x["uri"]) for x in r["routes"]} == {
    ("POST", "/items"), ("GET", "/health"), ("GET", "/")}, r["routes"]
assert r["routes"][0]["file"].startswith("routes/"), r["routes"][0]
print("ok")
