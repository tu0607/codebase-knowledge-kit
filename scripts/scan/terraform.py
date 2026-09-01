#!/usr/bin/env python3
"""Terraform 用アダプタ。

機械的に抽出して raw/generated/ に出力する:
  - deps.json    … module の依存エッジ（source =）と terraform_remote_state の参照エッジ
  - states.json  … backend 設定（state の置き場と key）の一覧＝ root module の境界
  - routes.json  … aws_route53_record を「レコード種別 / FQDN / 向き先」で一覧化

注意（命名を信用しない原則）: ここで出すのは**静的な HCL テキストからの機械的推定**。
count/for_each・variable 経由の source・locals での名前組み立ては展開できない。確定は ingest で行う。
依存なし（標準ライブラリのみ）。使い方: python3 scripts/scan/terraform.py <product-root>
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(sys.argv[1]).resolve()
GEN = pathlib.Path("raw/generated")
SKIP_DIRS = {".git", ".terraform", "node_modules", "__pycache__"}

RE_HEAD = re.compile(r'^(\w+)((?:\s+"[^"]*")*)\s*\{')
RE_LABEL = re.compile(r'"([^"]*)"')
RE_STR = re.compile(r'"(?:[^"\\]|\\.)*"')
RE_COMMENT = re.compile(r'(?<!:)//.*|#.*')


def attr(body, key):
    """`key = 値` の値。クォート内はそのまま（`"logs#x"` を壊さない）、素の値は行末コメントと
    1 行ブロック（`{ key = v }`）の閉じ括弧を落とす。

    ponytail: 行頭に限らず最初の一致を拾うので、ネストしたブロックの同名キーは先に現れた方が勝つ
    （`alias { name = ... }` は record() 側で別に取っている）。取りこぼしが出たら本物の HCL パーサへ。
    """
    m = re.search(rf'\b{key}\s*=\s*(\S.*?)\s*$', body, re.M)
    if not m:
        return ""
    v = m.group(1)
    q = RE_STR.match(v)
    return q.group(0)[1:-1] if q else RE_COMMENT.sub("", v).rstrip("}").strip()


def blocks(text):
    """トップレベルのブロックを (kind, labels, body, 開始行) で列挙する。

    ponytail: 波括弧の深さ数えだけの素朴なパーサ（文字列とコメントは除去してから数える）。
    HCL の完全なパースが必要になったら hcl2 パッケージへ差し替える。
    """
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        m = RE_HEAD.match(lines[i])
        if not m:
            i += 1
            continue
        start, depth, body = i, 0, []
        while i < len(lines):
            bare = RE_COMMENT.sub("", RE_STR.sub('""', lines[i]))
            depth += bare.count("{") - bare.count("}")
            body.append(lines[i])
            i += 1
            if depth <= 0:
                break
        yield m.group(1), RE_LABEL.findall(m.group(2)), "\n".join(body), start + 1


def tf_files():
    for f in sorted(ROOT.rglob("*.tf")):
        if not any(p in SKIP_DIRS for p in f.relative_to(ROOT).parts):
            yield f


def scan():
    edges, ref_count, states, records = [], {}, [], []
    for f in tf_files():
        rel = f.relative_to(ROOT).as_posix()
        text = f.read_text(encoding="utf-8", errors="replace")
        defines, uses = [], []
        for kind, labels, body, ln in blocks(text):
            if kind == "module" and labels:
                defines.append(f"module.{labels[0]}")
                src = attr(body, "source")
                if src:
                    uses.append(src)
                    ref_count[src] = ref_count.get(src, 0) + 1
            elif kind == "terraform":
                # backend "s3" { ... } … state の置き場＝root module の境界
                bm = re.search(r'backend\s+"([^"]+)"\s*\{(.*?)\n\s*\}', body, re.S)
                if bm:
                    states.append({
                        "dir": str(pathlib.PurePosixPath(rel).parent),
                        "backend": bm.group(1),
                        "key": attr(bm.group(2), "key"),
                        "bucket": attr(bm.group(2), "bucket"),
                        "region": attr(bm.group(2), "region"),
                        "file": f"{rel}#L{ln}",
                    })
            elif kind == "data" and labels and labels[0] == "terraform_remote_state":
                nm = labels[1] if len(labels) > 1 else "?"
                sym = "state:" + (attr(body, "key") or nm)
                defines.append(f"data.terraform_remote_state.{nm}")
                uses.append(sym)
                ref_count[sym] = ref_count.get(sym, 0) + 1
            elif kind == "resource" and labels:
                defines.append(".".join(labels))
                if labels[0] == "aws_route53_record":
                    records.append(record(body, rel, ln))
        if defines or uses:
            edges.append({"file": rel, "defines": sorted(set(defines)), "uses": sorted(set(uses))})
    return edges, ref_count, states, records


def record(body, rel, ln):
    """aws_route53_record を routes.json の 1 行に落とす（method=種別 / uri=FQDN / action=向き先）。"""
    vals = re.search(r'records\s*=\s*\[([^\]]*)\]', body)
    alias = re.search(r'alias\s*\{(.*?)\n\s*\}', body, re.S)
    target = ", ".join(v.strip().strip('"') for v in vals.group(1).split(",") if v.strip()) if vals else ""
    if not target and alias:
        target = f"alias → {attr(alias.group(1), 'name')}"
    return {"method": attr(body, "type") or "?", "uri": attr(body, "name") or "?",
            "name": attr(body, "zone_id"), "action": target, "params": [],
            "file": f"{rel}#L{ln}"}


def main():
    GEN.mkdir(parents=True, exist_ok=True)
    edges, ref_count, states, records = scan()

    top = sorted(ref_count.items(), key=lambda x: -x[1])[:60]
    (GEN / "deps.json").write_text(json.dumps({
        "scanned_dirs": ["."], "file_count": len(edges),
        "most_referenced": [{"symbol": s, "refs": n} for s, n in top],
        "files": edges,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"   deps.json: {len(edges)} files の module / remote_state 依存エッジ（依存関係マップの種）")

    (GEN / "states.json").write_text(json.dumps({
        "count": len(states), "states": sorted(states, key=lambda s: s["dir"]),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"   states.json: {len(states)} 個の state（backend 設定＝root module の境界）")

    (GEN / "routes.json").write_text(json.dumps({
        "source": "terraform-route53", "count": len(records), "routes": records,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"   routes.json: {len(records)} 件の Route53 レコード（DNS 名 → 向き先・要 ingest 検証）")


if __name__ == "__main__":
    main()
