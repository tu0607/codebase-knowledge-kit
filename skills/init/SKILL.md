---
name: init
description: KB（仕様 Wiki）ディレクトリを新規にセットアップする。プロダクト repo に同居させる（パターン A）か、KB 専用 repo に複数プロダクトを並べる（パターン B）かを選び、config.yml / wiki/ の雛形と GitHub Pages・健全性チェックの workflow を配置する。冪等（既存ファイルは触らない）。
---

# kb:init — KB のセットアップ

`/scripts/init.sh` を使って KB ディレクトリを scaffold する。**何度実行しても安全**（既存ファイルは上書きしない）。
`` はこのプラグインのルート（セッション開始時の `[kb] plugin root:` 行でも確認できる）。

## 手順

1. 前提を確認する: `git`（リポジトリのルートで作業する）、`python3`、`rsync`。無ければ案内して止まる。
2. パターンを決める（引数に明示があればそれ。無ければユーザーに聞く）:
   - **A. プロダクト repo に同居**（既定）: KB は `knowledgebase/`、原典はこの repo 自身。
     → `bash "${CLAUDE_PLUGIN_ROOT}/scripts/init.sh"`
   - **B. KB 専用 repo（複数プロダクト）**: KB は `products/<name>/`、原典は別 repo。
     ローカルの checkout の場所（`products/<name>/` からの相対パス）と GitHub の `owner/name` を聞く。
     → `bash "${CLAUDE_PLUGIN_ROOT}/scripts/init.sh" products/<name> --product-path <相対パス> --product-repo <owner/name>`
3. init.sh の出力（配置したもの・次の手順）をそのまま伝える。加えて:
   - GitHub の **Settings → Pages → Source を「GitHub Actions」** にする必要があること。
   - **パターン B で原典 repo が private の場合**、kb-health workflow が clone に使う secret がどちらか一方必要なこと
     （README「原典が private のとき」に手順あり。public なら不要。Pages 公開にはどちらも不要）:
     `KB_PRODUCT_TOKEN`（fine-grained PAT）または `KB_APP_ID` + `KB_APP_PRIVATE_KEY`（GitHub App）。
   - 続けて `/kb:sync <KB>` → `/kb:ingest <KB>` で Wiki を立ち上げること。
4. `config.yml` の `scan.adapters`（使うスタックの絞り込み）と `mkdocs.yml` の `site_name` は
   プロダクトに合わせて編集してよいと伝える（どちらもプロダクト所有）。

## 注意
- `.github/workflows/kb-*.yml` は本体（キット側の reusable workflow）をメジャータグ（`@v0` 等）で呼ぶだけの薄いファイル。既存があれば触らない。
- `raw/` は `.gitignore` 済み（ローカル限定）。コミット対象は `wiki/` と設定ファイル。
