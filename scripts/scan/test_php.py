#!/usr/bin/env python3
"""php アダプタ（ZF1 の URL 生成）の最小セルフチェック: python3 scripts/scan/test_php.py"""
import json
import pathlib
import sys
import tempfile

d = pathlib.Path(tempfile.mkdtemp())
CTRL = d / "prod" / "application" / "controllers"
(CTRL / "Api" / "V1").mkdir(parents=True)
(CTRL / "Foo" / "Bar").mkdir(parents=True)
(d / "prod" / "application" / "modules" / "admin" / "controllers" / "Foo").mkdir(parents=True)
(CTRL / "Api" / "V1" / "ItemController.php").write_text(
    "<?php\nclass Api_V1_ItemController {\n  public function indexAction() {}\n"
    "  public function uploadAction() {}\n}\n", encoding="utf-8")
(CTRL / "PlainController.php").write_text(
    "<?php\nclass PlainController {\n  public function ndlAction() {}\n"
    "  private function secretAction() {}\n  protected function _helperAction() {}\n}\n", encoding="utf-8")
(CTRL / "Api" / "BaseController.php").write_text(   # 抽象クラス＝ディスパッチ対象外
    "<?php\nabstract class Api_BaseController {\n  public function indexAction() {}\n}\n", encoding="utf-8")
(CTRL / "Foo" / "Bar" / "MyListController.php").write_text(
    "<?php\nclass Foo_Bar_MyListController {\n  public function addItemAction() {}\n}\n", encoding="utf-8")
(d / "prod" / "application" / "modules" / "admin" / "controllers" / "Foo" / "BarController.php").write_text(
    "<?php\nclass Admin_Foo_BarController {\n  public function indexAction() {}\n}\n", encoding="utf-8")

kb = d / "kb"
(kb / "raw" / "generated").mkdir(parents=True)
sys.argv = ["php.py", str(d / "prod"), "zend"]
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import php  # noqa: E402

php.GEN = kb / "raw" / "generated"
php.routes_zend()
got = {r["uri"]: r["action"] for r in json.loads((php.GEN / "routes.json").read_text(encoding="utf-8"))["routes"]}

# ZF1 のサブディレクトリはアンダースコア区切り（スラッシュではディスパッチできない）
assert got["/api_v1_item/upload"] == "Api_V1_ItemController::uploadAction", got
assert got["/api_v1_item"] == "Api_V1_ItemController::indexAction", got   # index は省略形
assert "/api/v1/item/upload" not in got, got
# セグメント内の CamelCase はハイフン、階層はアンダースコア
assert got["/foo_bar_my-list/add-item"] == "Foo_Bar_MyListController::addItemAction", got
# サブディレクトリなしは従来どおり
assert got["/plain/ndl"] == "PlainController::ndlAction", got
# 抽象クラスは URL を持たない（実体は継承先）。private / protected も URL からは呼べない
assert "/api_base" not in got, got
assert not [u for u in got if "secret" in u or "helper" in u], got
# モジュール配下はモジュール名だけスラッシュ区切り（別分岐が担当）
assert got["/admin/foo_bar"] == "Admin_Foo_BarController::indexAction", got
print("ok")
