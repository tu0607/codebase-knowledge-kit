#!/usr/bin/env bash
# Laravel 用アダプタ。URL/ルート一覧を抽出して raw/generated/routes.json に正規化出力する。
#   1. php artisan route:list --json（正確。アプリが起動できる場合）
#   2. 失敗時は routes/*.php を静的解析（DB/環境が無くても動くフォールバック）
#
#   bash scripts/scan/laravel.sh <product-root>
#
# 出力先は **cwd 相対**（アダプタ規約: cwd = KB ディレクトリ。scan.sh が cd してから呼ぶ）。
# スクリプト自身の位置から組み立てないこと —— それはキットの置き場であって KB ではない。
set -euo pipefail

ROOT="${1:?usage: scan/laravel.sh <product-root>}"
OUT="raw/generated/routes.json"
RAW_ART="$(mktemp)"
trap 'rm -f "$RAW_ART"' EXIT

mode="static"
if command -v php >/dev/null 2>&1; then
  if php "$ROOT/artisan" route:list --json >"$RAW_ART" 2>/dev/null && [ -s "$RAW_ART" ]; then
    mode="artisan"
  fi
fi
echo "   routes: mode=$mode"
if [ "$mode" = static ]; then echo "   注意: 静的フォールバックは Route::group/prefix・resource/apiResource・チェーン記法（->group / ->middleware）を展開できません。正確な一覧は artisan が動く環境で再スキャンするか ingest で補完してください" >&2; fi

ARTISAN_JSON="$RAW_ART" ROOT="$ROOT" MODE="$mode" OUT="$OUT" python3 <<'PY'
import json, os, re, pathlib

mode = os.environ["MODE"]
root = pathlib.Path(os.environ["ROOT"])
out = pathlib.Path(os.environ["OUT"])
routes = []

if mode == "artisan":
    data = json.loads(pathlib.Path(os.environ["ARTISAN_JSON"]).read_text(encoding="utf-8"))
    for r in data:
        routes.append({
            "method": (r.get("method") or "").replace("|HEAD", "").strip(),
            "uri": r.get("uri", ""),
            "name": r.get("name") or "",
            "action": r.get("action") or "",
            "middleware": r.get("middleware") or "",
            "file": "",  # artisan は定義ファイルを返さないため空（必要なら ingest 時に補完）
        })
else:
    # 静的フォールバック: routes/*.php から Route::verb('uri', ...) を素朴に抽出する。
    verb = re.compile(
        r"Route::(get|post|put|patch|delete|options|any|match)\s*\(\s*"
        r"\[?\s*['\"]([^'\"]+)['\"]",
        re.IGNORECASE,
    )
    rdir = root / "routes"
    for php in sorted(rdir.glob("*.php")) if rdir.is_dir() else []:
        rel = php.relative_to(root).as_posix()
        for i, line in enumerate(php.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            m = verb.search(line)
            if m:
                routes.append({
                    "method": m.group(1).upper(),
                    "uri": m.group(2),
                    "name": "",
                    "action": "",
                    "middleware": "",
                    "file": f"{rel}#L{i}",
                })

result = {"source": mode, "count": len(routes), "routes": routes}
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"   routes.json: {len(routes)} routes ({mode})")
PY
