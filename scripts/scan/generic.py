#!/usr/bin/env python3
"""汎用構造スキャン（どのスタックでも実行）。

プロダクトのコードを機械的に走査し、raw/generated/structure.json に出力する:
  - directories : 上位ディレクトリと配下ファイル数（規模の地図）
  - languages   : 拡張子別のファイル数・行数（言語比率）
  - markers     : TODO / FIXME / HACK / @deprecated の出現数（魔境度の目安）
  - largest     : 行数の多いファイル上位（読む優先度の手がかり）
  - dependency_status : 依存ディレクトリ（vendor / library 等）が**編集されているか**の git 判定。
      編集の可能性があるものはスキャン対象に含める（除外しない）。

方針: 第三者ライブラリでも**手を入れている可能性があれば必ずスキャンする**。
  - library/ … 既定でスキャン（追跡され、改変が記録されている前提）。除外しない。
  - vendor/  … git で編集有無を確認。確証が持てない（gitignore 等）場合も精査対象に含める。
  本当に未改変だと確信できる依存だけ config.yml の scan.exclude に明示して外す。

依存なし（標準ライブラリのみ）。使い方: python3 scripts/scan/generic.py <product-root>
"""
import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(sys.argv[1]).resolve()
OUT = pathlib.Path("raw/generated/structure.json")

# 常に除外する生成物・キャッシュ・ツール（依存ライブラリは含めない＝scan する）
DEFAULT_EXCLUDE = {
    "knowledgebase", ".git", "node_modules", "dist", "build", ".venv",
    "__pycache__", ".idea", ".vscode", ".claude", ".github", ".devcontainer",
    "caches", "caches_ux", "temp_files",  # 生成キャッシュ
}
# 「編集されているか確認 → 可能性があればスキャン」する依存ディレクトリ
DEP_DIRS = ["vendor", "library"]
# 行数集計から外すノイズ（自動生成・ロック・ミニファイ）
SKIP_FILES = {"composer.lock", "package-lock.json", "yarn.lock", "pnpm-lock.yaml"}
# コード行数を数える拡張子（言語非依存で広くカバー。バイナリ・メディアは除外）。
# 未知の言語が来ても取りこぼさないよう、主要言語を網羅的に列挙する。
CODE_EXT = {
    # PHP / Web フロント
    ".php", ".blade.php", ".twig", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx",
    ".vue", ".svelte", ".astro", ".coffee", ".css", ".scss", ".sass", ".less",
    ".styl", ".html", ".htm", ".erb", ".ejs", ".haml", ".slim",
    # スクリプト系
    ".py", ".rb", ".pl", ".pm", ".lua", ".r", ".jl", ".tcl", ".groovy",
    # JVM / .NET
    ".java", ".kt", ".kts", ".scala", ".clj", ".cljs", ".cljc", ".cs", ".vb", ".fs", ".fsx",
    # ネイティブ / システム
    ".go", ".rs", ".swift", ".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".hh",
    ".m", ".mm", ".dart", ".zig", ".nim", ".d", ".pas", ".f90", ".f95",
    # 関数型 / その他言語
    ".ex", ".exs", ".erl", ".hrl", ".hs", ".ml", ".elm", ".sol",
    # シェル / インフラ
    ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd",
    # データ / スキーマ / 設定（コードに準ずるもの）
    ".sql", ".graphql", ".gql", ".proto", ".tf", ".yml", ".yaml", ".toml",
    ".json", ".xml", ".gradle",
}
MARKERS = ("TODO", "FIXME", "HACK", "XXX", "@deprecated")


def git(*args):
    try:
        return subprocess.run(["git", "-C", str(ROOT), *args],
                              capture_output=True, text=True, timeout=60).stdout
    except Exception:
        return ""


def load_config():
    ex, dep = set(DEFAULT_EXCLUDE), list(DEP_DIRS)
    try:
        import yaml  # type: ignore
        data = yaml.safe_load(pathlib.Path("config.yml").read_text(encoding="utf-8")) or {}
        scan = data.get("scan") or {}
        for d in scan.get("exclude") or []:
            ex.add(str(d).strip().strip("/"))
        if scan.get("dependency_dirs"):
            dep = [str(d).strip().strip("/") for d in scan["dependency_dirs"]]
    except Exception:
        pass
    return ex, dep


def classify_deps(dep_dirs):
    """各依存ディレクトリの編集有無を git で判定する。
    返り値の include=True のものはスキャン対象に残す（除外しない）。"""
    report = []
    in_git = bool(git("rev-parse", "--is-inside-work-tree").strip())
    for d in dep_dirs:
        if not (ROOT / d).is_dir():
            continue
        tracked = [l for l in git("ls-files", d).splitlines() if l]
        ignored = bool(git("check-ignore", d).strip())
        porcelain = [l for l in git("status", "--porcelain", "--", d).splitlines() if l]
        if not in_git:
            status, include = "no-git（確認不能→精査対象に含める）", True
        elif porcelain:
            status, include = f"edited（未コミット変更 {len(porcelain)} 件）", True
        elif tracked and not ignored:
            status, include = f"tracked（{len(tracked)} ファイル commit 済み＝改変が履歴に含まれ得る）", True
        else:
            status, include = "unverifiable（gitignore 等で確認不能→精査対象に含める）", True
        report.append({
            "dir": d, "status": status, "tracked_files": len(tracked),
            "uncommitted": len(porcelain),
            "uncommitted_sample": [l[3:] for l in porcelain[:10]],
            "included_in_scan": include,
        })
    return report


def main():
    excludes, dep_dirs = load_config()
    dep_report = classify_deps(dep_dirs)
    # include=False の依存だけ除外（既定では全て含める）
    for r in dep_report:
        if not r["included_in_scan"]:
            excludes.add(r["dir"])

    dir_counts, lang = {}, {}
    marker_counts = {m: 0 for m in MARKERS}
    file_lines, total_files = [], 0

    for dirpath, dirnames, filenames in os.walk(ROOT):
        rel_dir = pathlib.Path(dirpath).relative_to(ROOT)
        parts = rel_dir.parts
        dirnames[:] = [d for d in dirnames if d not in excludes]
        if any(part in excludes for part in parts):
            continue
        top = parts[0] if parts else "."
        for fn in filenames:
            p = pathlib.Path(dirpath) / fn
            rel = p.relative_to(ROOT).as_posix()
            ext = "".join(p.suffixes[-2:]) if fn.endswith(".blade.php") else p.suffix.lower()
            total_files += 1
            dir_counts[top] = dir_counts.get(top, 0) + 1
            if fn in SKIP_FILES or fn.endswith((".min.js", ".min.css")):
                continue
            if ext in CODE_EXT:
                try:
                    text = p.read_text(encoding="utf-8", errors="ignore")
                except Exception:
                    continue
                lines = text.count("\n") + 1
                e = lang.setdefault(ext, {"files": 0, "lines": 0})
                e["files"] += 1
                e["lines"] += lines
                file_lines.append((rel, lines))
                for m in MARKERS:
                    if m in text:
                        marker_counts[m] += text.count(m)

    result = {
        "root": ROOT.name,
        "total_files": total_files,
        "total_code_lines": sum(v["lines"] for v in lang.values()),
        "directories": sorted(({"dir": k, "files": v} for k, v in dir_counts.items()), key=lambda x: -x["files"]),
        "languages": sorted(({"ext": k, **v} for k, v in lang.items()), key=lambda x: -x["lines"]),
        "markers": [{"marker": m, "count": c} for m, c in marker_counts.items() if c],
        "largest_files": [{"file": f, "lines": n} for f, n in sorted(file_lines, key=lambda x: -x[1])[:30]],
        "dependency_status": dep_report,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    deps = ", ".join(f"{r['dir']}={r['status'].split('（')[0]}" for r in dep_report) or "なし"
    print(f"   structure.json: {total_files} files, {result['total_code_lines']} code lines / deps[{deps}]")


if __name__ == "__main__":
    main()
