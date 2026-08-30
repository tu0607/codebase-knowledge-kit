#!/usr/bin/env python3
"""config.yml の `product:`（原典＝プロダクトのコードの場所）を解決する。PyYAML 不要・cwd = KB ディレクトリ。

  python3 kb_product.py root  → プロダクトのコードのルート（絶対パス）
                                  環境変数 KB_PRODUCT_ROOT があればそれを優先（CI が clone 先を渡す用）。
                                  無ければ config.yml の product.path（KB ディレクトリからの相対。既定 ".."）。
  python3 kb_product.py repo  → product.repo（GitHub の owner/name。未設定なら空行）

パターン A（プロダクト repo に同居）は既定値のままで動く。パターン B（KB 専用 repo）では
path にローカルの checkout、repo に GitHub の owner/name を書く（CI の kb-health が clone に使う）。
"""
import os
import pathlib
import re
import sys


def _product():
    """トップレベル `product:` ブロック直下のスカラーだけを素朴に読む（その他の YAML 機能は非対応）。"""
    p = pathlib.Path("config.yml")
    text = p.read_text(encoding="utf-8") if p.exists() else ""
    m = re.search(r"^product:[ \t]*\n((?:[ \t]+\S.*\n?|[ \t]*\n)*)", text, re.M)
    vals = {}
    if m:
        for line in m.group(1).splitlines():
            mm = re.match(r"[ \t]+([A-Za-z_]+):[ \t]*(.*)$", line)
            if not mm:
                continue
            v = re.sub(r"\s+#.*$", "", mm.group(2)).strip().strip("\"'")
            vals[mm.group(1)] = v
    return vals


def root():
    env = os.environ.get("KB_PRODUCT_ROOT")
    if env:
        return pathlib.Path(env).resolve()
    return (pathlib.Path.cwd() / (_product().get("path") or "..")).resolve()


def repo():
    return _product().get("repo", "")


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "root"
    print(root() if what == "root" else repo())
