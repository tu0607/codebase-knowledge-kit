#!/usr/bin/env python3
"""config.yml の repos を「ローカルに無ければ clone・あれば pull」し、
その内容を raw/src/<name>/ へ反映する。

raw/ は全てローカル限定（コミットしない）ため、取り込んだ外部 repo も常にローカル限定。
Wiki の出典は GitHub URL（`blob_base`）を使う。

副産物:
  raw/src/_manifest.tsv … 統一スキーマの manifest（kb_manifest.py 参照）。kind=code で、
  canonical_url は pull 時点の commit SHA で pin した blob ベース URL（出典リンク生成用・ローカル限定）。

clone 先はリポジトリ外（既定 ~/kb-sources）。raw/ は不変の原典なので上書きのみ。
環境変数（任意）:
  KB_CONFIG        設定ファイル（既定: config.yml）
  KB_REPOS_DIR     clone 先ディレクトリ（既定: ~/kb-sources）
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))  # 共通ライブラリ(kb_manifest)は scripts/ 直下
from kb_manifest import today, write_manifest

CONFIG = pathlib.Path(os.environ.get("KB_CONFIG", "config.yml"))
REPOS_DIR = pathlib.Path(os.environ.get("KB_REPOS_DIR", str(pathlib.Path.home() / "kb-sources")))
DEST = pathlib.Path("raw/src")


def run(*cmd, capture=False):
    if not capture:
        print("   $", " ".join(str(c) for c in cmd))
    return subprocess.run(cmd, check=True, text=True,
                          stdout=subprocess.PIPE if capture else None).stdout


def web_base(url, ref, subpath):
    """clone URL を GitHub の blob ベース URL に変換する。ref は同期時点の commit SHA
    （ブランチ名だとリンク先が動き、行番号付き出典が別の内容を指すため SHA で pin する）。
    例: git@github.com:org/repo.git -> https://github.com/org/repo/blob/<commit SHA>[/<subpath>]"""
    m = re.match(r"git@([^:]+):(.+?)(?:\.git)?$", url)
    if m:
        host, path = m.group(1), m.group(2)
    else:
        m = re.match(r"https?://([^/]+)/(.+?)(?:\.git)?$", url)
        host, path = (m.group(1), m.group(2)) if m else ("github.com", url)
    base = f"https://{host}/{path}/blob/{ref}"
    return f"{base}/{subpath}" if subpath else base


def sync_one(entry):
    name = entry["name"]
    url = entry["url"]
    subpath = entry.get("subpath", "")
    dest = REPOS_DIR / name

    if (dest / ".git").is_dir():
        print(f"==> {name}: pull ({dest})")
        run("git", "-C", str(dest), "pull", "--ff-only")
    else:
        print(f"==> {name}: clone {url} -> {dest}")
        run("git", "clone", url, str(dest))

    ref = run("git", "-C", str(dest), "rev-parse", "HEAD", capture=True).strip()

    src = dest / subpath if subpath else dest
    if not src.is_dir():
        print(f"   警告: {src} が無い。スキップ", file=sys.stderr)
        return None

    out = DEST / name
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    run("rsync", "-a", "--exclude=.git", f"{src}/", f"{out}/")
    print(f"   反映: {out}/  (commit={ref[:12]})")
    return {"source_id": name, "kind": "code", "title": name, "path": str(out),
            "fetched_at": today(), "canonical_url": web_base(url, ref, subpath)}


def main():
    if not CONFIG.exists():
        sys.exit(f"設定ファイルが無い: {CONFIG}")
    try:
        import yaml
    except ImportError:
        sys.exit("PyYAML が必要です。`pip install -r <kit>/scripts/requirements.txt`（<kit> = kb プラグインのルート） を実行してください。")
    repos = (yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}).get("repos") or []
    if not repos:
        print(f"同期対象なし（{CONFIG} の repos: にリポジトリを追加してください）")
        return
    DEST.mkdir(parents=True, exist_ok=True)  # 設定があるときだけ raw/src を作る
    REPOS_DIR.mkdir(parents=True, exist_ok=True)

    rows = []
    for entry in repos:
        try:  # 1 repo の clone/pull 失敗で残りを道連れにしない
            if info := sync_one(entry):
                rows.append(info)
        except Exception as e:  # noqa: BLE001
            print(f"   skip {entry.get('name', entry)}: {e}", file=sys.stderr)
    # 出典リンク生成用 manifest（ローカル限定）。外部 repo は常に GitHub URL で出典を書く。
    manifest = write_manifest(DEST, rows)
    print(f"manifest: {manifest} ({len(rows)} repos)")


if __name__ == "__main__":
    main()
