#!/usr/bin/env python3
"""config.yml の nodes（他ノードの公開 Wiki）を raw/nodes/ へミラーする。

入れ子構成（フラクタル構造のような多段ノード）の取り込み側。「ノード」＝このキットを
取り込んだ 1 リポジトリで、入力(raw)＝自分のコード・外部資料・**他ノードの公開 llms.txt**、
出力＝自分の公開 llms.txt。入出力が同じ形なので、ノードの上にノードを何段でも重ねられる。
このスクリプトは子ノードが Pages に公開する llms.txt / llms-full*.txt を 1 ホップだけミラーする。

この入れ子を壊さないための 3 ルール（設計合意。正本は CLAUDE.md）:
  1. 1 ホップ原則 … ミラーするのは直接の子の公開物だけ（孫の知識は子の summary/synthesis
     経由で圧縮されて上がる。query 時にリンクを辿って降りるのは自由）。
  2. DAG 制約     … 循環する親子関係を config に書かない（通常は木にする）。
  3. 出典連鎖     … 出典は常に 1 つ下のノードの公開 URL（manifest の canonical_url ＝子の
     公開サイト。個別の出典はミラー内の <!-- source: URL --> と子ノード自身の出典リンクから引く）。

出力（会話・文書系ソースと同じ full + summary の 2 段構え）:
    raw/nodes/<name>-llms.txt   … 子ノードの索引（軽量。当たりを付けるのに使う）
    raw/nodes/<name>-full.md    … 子ノードの全文ファイルを連結（<!-- source: URL --> 区切り）
    raw/nodes/<name>-summary.md … kb-sync の LLM 手順が生成する高圧縮の要約

- 全文はコンテキスト分割版（llms-full-<ctx>.txt）があればそれを優先し、無ければ llms-full.txt。
- 増分同期は持たない（静的テキストの一括取得で安価なため。コネクタ契約 7 条の但し書き）。
- 非公開 Pages: 環境変数 KB_NODES_AUTH に Authorization ヘッダ値を設定する（例: "Bearer xxx"）。
- 依存: 標準ライブラリのみ（PyYAML を除く）。
"""
import os
import pathlib
import re
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))  # 共通ライブラリ(kb_manifest)は scripts/ 直下
from kb_manifest import today, write_manifest

CONFIG = pathlib.Path(os.environ.get("KB_CONFIG", "config.yml"))
DEST = pathlib.Path("raw/nodes")
UA = "codebase-knowledge-kit-nodes/1.0"


def load_nodes():
    if not CONFIG.exists():
        return []
    try:
        import yaml
    except ImportError:
        sys.exit("PyYAML が必要です。`pip install -r <kit>/scripts/requirements.txt`（<kit> = kb プラグインのルート） を実行してください。")
    return (yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}).get("nodes") or []


def fetch(url):
    """テキスト取得（ネットワーク処理はここに隔離。テストではモックする）。"""
    headers = {"User-Agent": UA}
    auth = os.environ.get("KB_NODES_AUTH", "")
    if auth:
        headers["Authorization"] = auth
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, errors="replace")


def full_urls(base, llms_text):
    """llms.txt の「全文ファイル」リンクから取得対象 URL を決める。
    コンテキスト分割版（llms-full-<ctx>.txt / llms-full-shared.txt）があればそれを優先し、
    無ければ llms-full.txt にフォールバックする。"""
    links = re.findall(r"\((\S*llms-full[^)\s]*\.txt)\)", llms_text)
    urls = list(dict.fromkeys(urllib.parse.urljoin(base, l) for l in links))
    split = [u for u in urls if not u.endswith("/llms-full.txt")]
    if split:
        return split
    return urls or [urllib.parse.urljoin(base, "llms-full.txt")]


def sync_node(entry):
    name, url = entry.get("name"), entry.get("url")
    if not name or not url:
        print(f"   skip: nodes のエントリには name と url が必要です（{entry}）", file=sys.stderr)
        return None
    base = url.rstrip("/") + "/"
    try:
        llms = fetch(urllib.parse.urljoin(base, "llms.txt"))
    except Exception as e:  # noqa: BLE001
        print(f"   skip {name}: llms.txt を取得できない（{e}）", file=sys.stderr)
        return None
    (DEST / f"{name}-llms.txt").write_text(llms, encoding="utf-8")

    summary = f"{name}-summary.md"
    parts = [f"<!-- node full mirror: {name} ({base}) -->",
             f"# {name} — 子ノード取り込み全文", "",
             f"> 子ノード {base} の公開全文を連結したミラー。AI は通常 `{summary}` を読み、"
             "詳細が要るときだけこのファイルの該当セクションを参照する。", ""]
    count = 0
    for u in full_urls(base, llms):
        try:
            text = fetch(u)
        except Exception as e:  # noqa: BLE001
            print(f"   skip {u}: {e}", file=sys.stderr)
            continue
        parts += ["", "---", "", f"<!-- source: {u} -->", "", text.rstrip()]
        count += 1
    (DEST / f"{name}-full.md").write_text("\n".join(parts) + "\n", encoding="utf-8")
    print(f"   {name}: 全文 {count} ファイル → {name}-full.md  ※ {summary} は kb-sync の LLM 手順で生成")
    return {"source_id": base, "kind": "doc", "title": name,
            "path": str(DEST / f"{name}-full.md"), "fetched_at": today(),
            "canonical_url": base}


def main():
    nodes = load_nodes()
    if not nodes:  # 未設定なら何もせず正常終了（コネクタ契約）
        print(f"同期対象なし（{CONFIG} の nodes: に子ノードを追加してください）")
        return
    DEST.mkdir(parents=True, exist_ok=True)  # 設定があるときだけ raw/nodes を作る
    rows = [r for e in nodes if (r := sync_node(e))]
    manifest = write_manifest(DEST, rows)
    print(f"完了: {len(rows)}/{len(nodes)} ノード / manifest: {manifest}")
    print("次: kb-sync の LLM 手順で各 <name>-summary.md（高圧縮）を生成してください。")


if __name__ == "__main__":
    main()
