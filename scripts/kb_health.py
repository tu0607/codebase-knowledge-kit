#!/usr/bin/env python3
"""Wiki の健全性を機械チェックする（LLM 不使用・標準ライブラリのみ）。

CI（kb-health workflow）から定期実行され、検出があれば Issue に起票される。
ローカルでも `python3 <kit>/scripts/kb_health.py` でそのまま動く（cwd = KB ディレクトリ）。
原典（プロダクトのコード）の場所は kb_product.py（config.yml の product.path / 環境変数 KB_PRODUCT_ROOT）で解決する。
LLM の判断が要る項目（記述の矛盾・仕様文の書き直し）は扱わない —— それはローカルの /kb:lint の仕事。

チェック項目:
  1. 出典の鮮度   … wiki 中の blob リンク（scan 時点の commit SHA で固定）と HEAD を git diff し、
                     「根拠コードが変わった記述」をページ単位で列挙する
  2. 構造ドリフト … 直前に scan.sh を再実行していれば、機械生成ページ（overview-* / index の
                     auto 区間）の変化が git 差分として現れる（log.md の scan 追記は除外）
  3. リンク切れ   … `[[slug]]` の参照先ページが存在しない
  4. 未掲載ページ … index.md にも contexts/*.md にも載っていないページ（索引から辿れない）
  5. log の肥大   … 追記ログのエントリが 100 行超（コンパクション推奨）
  6. L2 未整備    … ページ 15 超で contexts/（L2 サブ索引）が無い

終了コード: 0 = 検出なし / 1 = 検出あり。レポート（Markdown）は標準出力または --output へ。
"""
import argparse
import pathlib
import re
import subprocess
import sys

import kb_product  # 同じ scripts/ 直下

WIKI = pathlib.Path("wiki")
PAGES = WIKI / "pages"
CONTEXTS = WIKI / "contexts"
BLOB = re.compile(r"/blob/([0-9a-f]{7,40})/([^)#\s]+)")
LOG_LIMIT = 100
L2_THRESHOLD = 15
# ingest の必須成果物。未生成でも「リンク切れ」ではなく「ingest 未完了」として別枠で報告する
MANDATORY = {"map-context", "map-dependencies", "spec-url-catalog"}


def visible_text(path):
    """HTML コメント（雛形の案内など）を除いた本文を返す。"""
    return re.sub(r"<!--.*?-->", "", path.read_text(encoding="utf-8"), flags=re.S)


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout


def kb_repo_root():
    """この KB ディレクトリを含む git リポジトリ（wiki/ の差分を見る側）。原典の repo とは別のことがある（パターン B）。"""
    out = git(".", "rev-parse", "--show-toplevel").strip()
    return pathlib.Path(out) if out else pathlib.Path.cwd()


def wiki_files():
    return sorted(WIKI.rglob("*.md")) if WIKI.exists() else []


def check_freshness(root):
    """SHA ごとに 1 回だけ git diff し、引用パスと突き合わせる。
    このリポジトリに存在しない SHA（外部 repo の出典・shallow clone）は対象外。"""
    cited = {}  # sha -> {path -> set(wiki相対ページ)}
    for f in wiki_files():
        for sha, path in BLOB.findall(f.read_text(encoding="utf-8")):
            cited.setdefault(sha, {}).setdefault(path, set()).add(
                f.relative_to(WIKI).as_posix())
    findings = []
    for sha, paths in sorted(cited.items()):
        exists = subprocess.run(
            ["git", "-C", str(root), "cat-file", "-e", f"{sha}^{{commit}}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
        if not exists:
            continue
        changed = set(git(root, "diff", "--name-only", f"{sha}..HEAD").splitlines())
        for path, pages in sorted(paths.items()):
            if path in changed:
                findings.append((path, sha[:12], sorted(pages)))
    return findings


def check_drift():
    """scan.sh 再実行後の未コミット差分＝構造ドリフト。
    対象は機械生成物（pages/overview-* と index.md の auto 区間）のみ。差分は KB 側の repo で見る。"""
    root = kb_repo_root()
    kb_rel = pathlib.Path.cwd().resolve().relative_to(root.resolve()).as_posix()
    out = git(root, "status", "--porcelain", "--", f"{kb_rel}/wiki" if kb_rel != "." else "wiki")
    files = [line[3:] for line in out.splitlines() if line[3:]]
    return [f for f in files
            if "/pages/overview-" in f or f.endswith("/wiki/index.md")]


def check_links():
    """リンク切れ（HTML コメント内は対象外・重複は除去）。
    未生成の必須成果物（MANDATORY）は「ingest 未完了」として分けて返す。"""
    slugs = {p.stem for p in PAGES.glob("*.md")} if PAGES.exists() else set()
    if CONTEXTS.exists():
        slugs |= {p.stem for p in CONTEXTS.glob("*.md")}
    broken, missing_mandatory = set(), set()
    for f in wiki_files():
        for slug in re.findall(r"\[\[([\w-]+)\]\]", visible_text(f)):
            if slug in slugs:
                continue
            if slug in MANDATORY:
                missing_mandatory.add(slug)
            else:
                broken.add((f.relative_to(WIKI).as_posix(), slug))
    return sorted(broken), sorted(missing_mandatory)


def check_unlisted():
    """索引（index / contexts）から [[slug]] または pages/slug の形で参照されていないページ。
    部分文字列でなく参照形式で照合する（slug `order` が `summary-order` に誤マッチしないように）。"""
    pages = sorted(PAGES.glob("*.md")) if PAGES.exists() else []
    indexes = [WIKI / "index.md"]
    if CONTEXTS.exists():
        indexes += sorted(CONTEXTS.glob("*.md"))
    joined = "\n".join(p.read_text(encoding="utf-8") for p in indexes if p.exists())
    listed = set(re.findall(r"\[\[([\w-]+)\]\]", joined))
    # contexts/*.md からは `(../pages/slug.md)` と相対で張るので接頭辞を許す
    # （同じ照合が gen_llms_txt.collect_context_pages にもある。変えるときは両方）
    listed |= set(re.findall(r"\([./]*pages/([\w-]+?)(?:\.md|/)?\)", joined))
    return [p.stem for p in pages if p.stem not in listed]


def check_log():
    log = WIKI / "log.md"
    if not log.exists():
        return None
    entries = [l for l in log.read_text(encoding="utf-8").splitlines()
               if re.match(r"\d{4}-\d{2}-\d{2} \[", l)]
    return len(entries) if len(entries) > LOG_LIMIT else None


def check_l2():
    n = len(list(PAGES.glob("*.md"))) if PAGES.exists() else 0
    has_l2 = CONTEXTS.exists() and any(CONTEXTS.glob("*.md"))
    return n if (n > L2_THRESHOLD and not has_l2) else None


def build_report(root):
    sections = []

    fresh = check_freshness(root)
    if fresh:
        L = ["## 1. 出典の鮮度（根拠コードが scan 時点から変わっている）", ""]
        for path, sha, pages in fresh:
            L.append(f"- `{path}`（引用 SHA `{sha}` から変更あり）← {', '.join(f'`{p}`' for p in pages)}")
        sections.append("\n".join(L))

    drift = check_drift()
    if drift:
        L = ["## 2. 構造ドリフト（再 scan で機械生成ページが変化）", ""]
        L += [f"- `{f}`" for f in drift]
        sections.append("\n".join(L))

    broken, missing_mandatory = check_links()
    if broken:
        L = ["## 3. リンク切れ（`[[slug]]` の参照先が無い）", ""]
        L += [f"- `{page}` → `[[{slug}]]`" for page, slug in broken]
        sections.append("\n".join(L))

    if missing_mandatory:
        L = ["## 3b. 必須成果物が未生成（ingest 未完了）", ""]
        L += [f"- `[[{s}]]`" for s in missing_mandatory]
        L.append("")
        L.append("ローカルで `/kb:ingest` を実行すると生成されます（rules/schema.md「必須成果物」参照）。")
        sections.append("\n".join(L))

    unlisted = check_unlisted()
    if unlisted:
        L = ["## 4. 索引から辿れないページ（index / contexts に未掲載）", ""]
        L += [f"- `pages/{s}.md`" for s in unlisted]
        sections.append("\n".join(L))

    log_n = check_log()
    if log_n:
        sections.append(f"## 5. log の肥大\n\n- 追記ログが {log_n} 行（目安 {LOG_LIMIT} 行超）。"
                        "コンパクション（現在地の更新と log-archive.md への退避）を推奨")

    l2_n = check_l2()
    if l2_n:
        sections.append(f"## 6. L2（コンテキスト索引）未整備\n\n- ページが {l2_n} 枚"
                        f"（目安 {L2_THRESHOLD} 枚超）ありますが `wiki/contexts/` がありません。"
                        "コンテキスト単位の索引への切り出しを推奨")

    if not sections:
        return "# KB Health Report\n\n検出なし。Wiki は健全です。\n", 0

    body = ["# KB Health Report", "",
            "機械チェック（LLM 不使用）による検出結果です。修正には LLM の判断が必要なため、"
            "CI では行いません。", ""]
    body += sections
    body += ["", "## 対応方法（ローカルで）", "",
             "リポジトリをローカルで開き、Claude Code で次を実行してください。",
             "",
             "- 出典の鮮度・構造ドリフト → `/kb:sync` のあと `/kb:ingest`（変わったコンテキストだけでよい）",
             "- リンク切れ・未掲載ページ・log 肥大・L2 未整備 → `/kb:lint`",
             "",
             "修正後は通常どおり commit & push してください（push で Pages とこのレポートが更新されます）。"]
    return "\n".join(body) + "\n", 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", help="レポートの出力先ファイル（省略時は標準出力）")
    args = ap.parse_args()
    report, code = build_report(kb_product.root())
    if args.output:
        pathlib.Path(args.output).write_text(report, encoding="utf-8")
        print(f"report: {args.output} (exit={code})")
    else:
        print(report)
    sys.exit(code)


if __name__ == "__main__":
    main()
