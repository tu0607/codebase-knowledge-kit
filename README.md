# codebase-knowledge-kit

**プロダクトのソースコードから「仕様 Wiki」を自動生成し、GitHub Pages で公開する Claude Code プラグイン（`kb`）。**

karpathy の [llm-wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f) アーキテクチャに基づく。**コード自身を原典（raw）**として LLM が仕様 Wiki を生成・保守し、人間にも AI にも使える形で公開する。

## 概要

キットは 2 つの部品でできている。

| 部品 | 中身 | 更新のされ方 |
|---|---|---|
| **Claude Code プラグイン `kb`**（このリポジトリ） | スキル（`/kb:init` `/kb:sync` `/kb:ingest` `/kb:query` `/kb:lint`）・規約（`rules/schema.md`）・スキャン/同期スクリプト・CI 本体（reusable workflow） | `/plugin` で更新。利用側リポジトリにはコピーされない |
| **KB ディレクトリ**（利用側リポジトリに置く） | `config.yml` / `CLAUDE.local.md` / `mkdocs.yml` / `hooks.py` / `wiki/`（生成物）/ `raw/`（ローカル限定） | プロダクト所有。プラグイン更新で上書きされない |

KB ディレクトリの置き方は 2 パターンから選ぶ。

```
パターン A: プロダクト repo に同居          パターン B: KB 専用 repo（複数プロダクト）
product-a/                                  company-kb/
├── app/ …          ← 原典（その場で読む）    ├── products/
├── knowledgebase/  ← KB ディレクトリ         │   ├── product-a/   ← KB（原典は別 repo の checkout）
└── .github/workflows/kb-*.yml              │   └── product-b/   ← KB
                                            └── .github/workflows/kb-*.yml
```

| | パターン A | パターン B |
|---|---|---|
| 原典の場所 | 同じ repo（`product.path: ".."`） | 別 repo。ローカルは兄弟 checkout（`product.path`）、CI は `product.repo` を clone |
| Pages の URL | `https://<org>.github.io/<repo>/` | `https://<org>.github.io/<repo>/<product>/`（ルートに一覧） |
| 健全性チェック Issue | 「KB Health Report」 | 「KB Health Report: <product>」（製品ごと） |
| **追加で必要なもの** | なし | 原典が private なら **PAT か GitHub App**（下記）。public なら なし |

情報は次の 3 層で管理する。

| 層 | 実体 | 所有者 |
|---|---|---|
| Raw（原典） | **プロダクトのコード自身**（その場で読む）＋ `raw/` 配下の外部資料ミラー（任意） | 人間 / スキャナ・同期スクリプト（読むだけ） |
| Wiki（生成物） | `<KB>/wiki/` | LLM |
| Schema（規約） | プラグインの `rules/schema.md` ＋ `<KB>/CLAUDE.local.md` | 人間 + LLM |

> `raw/` は全てローカル限定＝コミットしない（`.gitignore` 済み）。原典の正本は各取得元（コード / Drive / Web / Slack / 外部 repo / 他ノード）にあり、いつでも再取得できる。コミットされる成果物は `wiki/` に集約され、GitHub Pages で公開される。

Wiki の全記述には、根拠となったコードへのリンクが出典として必ず付く。リンクは scan 時点の commit SHA で固定されるため、コードが先に進んでも「その記述を書いたときに AI が実際に読んだコード」を指し続け、いつでも真偽を確認できる。

公開後の入口は 2 つある。

- **人間** → GitHub Pages のレンダリング済みサイト
- **AI・外部システム** → `https://<site>/llms.txt`（目次）と `llms-full*.txt`（全文）

## インストール

**前提**: [Claude Code](https://claude.com/claude-code)、Python 3、git、rsync。対象が GitHub 上の git リポジトリであること。

### 1. プラグインを入れる（1 人 1 回）

Claude Code で:

```
/plugin marketplace add tu0607/codebase-knowledge-kit
/plugin install kb@codebase-knowledge-kit
```

更新も `/plugin` から行う（`/plugin update kb` など）。スクリプトや規約はプラグイン側にあるので、利用側リポジトリで再インストール作業をする必要はない。

### 2. KB をセットアップする（リポジトリごとに 1 回）

利用側リポジトリのルートで Claude Code を開き、`/kb:init` を実行する。パターンを聞かれるので選ぶ。

| パターン | 何が置かれるか |
|---|---|
| **A. プロダクト repo に同居** | `knowledgebase/`（KB 一式）＋ `.github/workflows/kb-pages.yml` / `kb-health.yml` |
| **B. KB 専用 repo** | `products/<name>/`（KB 一式。`config.yml` に原典の場所 `product.path` / `product.repo` が書かれる）＋ 同じ workflow 2 本 |

冪等なので何度実行しても安全（既存ファイルは触らない）。パターン B で 2 つ目以降のプロダクトを足すときも `/kb:init` を再実行するだけ（workflow は KB ディレクトリを自動検出する）。

セットアップ後に GitHub 側で:

1. **Settings → Pages → Source を「GitHub Actions」** に設定する（A / B 共通・1 回だけ）
2. **パターン B で原典が private の場合のみ: clone 用の secret を設定する**（下記「原典が private のとき」）

### パターン B: 原典が private のとき（トークンの用意）

パターン B では、健全性チェック（kb-health workflow）が「出典コードが scan 時点から変わっていないか」を見るために**原典のリポジトリを CI 上で clone する**。KB 専用 repo の `GITHUB_TOKEN` では他リポジトリを読めないため、原典が **private** の場合はどちらかの方式でトークンを用意する（**public なら何も要らない**。トークンなしで clone される）。

どちらの方式でも、無い/失効しているとき kb-health は該当 KB を**スキップして失敗扱い**にするだけで、Pages 公開や `/kb:sync` 等のローカル操作には影響しない。

| | 方式 1: Fine-grained PAT | 方式 2: GitHub App |
|---|---|---|
| 手間 | 発行 1 分。最も簡単 | 初回 10 分（App 作成） |
| 期限 | **あり（最長 1 年）**。切れたら差し替え | **なし**（実行のたびに 1 時間トークンを自動発行） |
| 紐づき | 個人アカウント（作った人が repo アクセスを失うと死ぬ） | アカウント/組織所有。後から組織へ移管も可 |
| 原典の追加 | PAT の対象 repo を編集 | App のインストール対象に repo を足すだけ |

#### 方式 1: Fine-grained PAT

1. GitHub → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token
2. Repository access: 原典リポジトリ（複数可）だけを選び、Permissions は **Contents: Read-only** のみ
3. KB 専用 repo の Settings → Secrets and variables → Actions に **`KB_PRODUCT_TOKEN`** として登録

期限が切れると kb-health が失敗し始める。新しい PAT を発行して secret を差し替えるだけでよい。

#### 方式 2: GitHub App（期限切れ運用をなくしたいとき）

1. **App を作る**: GitHub → Settings → Developer settings → GitHub Apps → New GitHub App
   - GitHub App name: 例 `kb-health-reader`（全 GitHub で一意である必要あり）
   - Homepage URL: 必須項目なので何か（このキットの URL 等）を入れる
   - **Webhook: Active のチェックを外す**（外さないと Webhook URL が必須になる）
   - Repository permissions: **Contents: Read-only** のみ
   - Where can this GitHub App be installed?: Only on this account でよい
   - 作成後に表示される **App ID**（数字）をメモ
2. **秘密鍵を発行する**: App 設定ページ下部 Private keys → Generate a private key → `.pem` がダウンロードされる（再ダウンロード不可。失くしたら再発行）
3. **原典リポジトリにインストールする**: App 設定ページ左の Install App → 自分のアカウントに Install → **Only select repositories** で原典 repo を選ぶ。プロダクトが増えたら Settings → Applications → Installed GitHub Apps → Configure で repo を足す
4. **KB 専用 repo に secret を登録する**: Settings → Secrets and variables → Actions に
   - **`KB_APP_ID`** … 手順 1 の数字
   - **`KB_APP_PRIVATE_KEY`** … `.pem` の中身をそのまま貼る（`-----BEGIN` 行から末尾まで複数行のまま）

   登録後、ローカルの `.pem` は削除するか安全な場所へ。

kb-health workflow は `KB_APP_ID` があれば App 方式（実行時に 1 時間有効のトークンを発行）、無ければ `KB_PRODUCT_TOKEN`（PAT）、どちらも無ければトークンなし（public 原典）の順で clone する。App は原典が KB repo と同じオーナーにある前提（別オーナーに置く場合は App をそちらにインストールした上で調整が必要）。

## 通常の使い方

初回は次の 3 ステップで Wiki を立ち上げる。

| 手順 | コマンド | 何をするか | 自動/手動 |
|---|---|---|---|
| 1. 構造スキャン | `/kb:sync` | スタック判定 → ルート一覧等を機械抽出 → 構造ページを機械生成 | **自動** |
| 2. 仕様生成 | `/kb:ingest` | コードと構造を読み、仕様文と索引（全景・コンテキストマップ）を生成 | 手動（LLM） |
| 3. 公開 | `git commit && push` | `wiki/` の push で Pages 公開 | 自動（CI） |

以降の日常操作はスキルで行う。KB が複数ある repo（パターン B）では `/kb:sync products/product-a` のように KB ディレクトリを引数で指定する（1 つなら省略可）。

| コマンド | 動作 |
|---|---|
| `/kb:query` | Wiki に質問する。全景 → コンテキスト → 詳細ページと辿り、不足はコードや MCP を参照して出典つきで回答 |
| `/kb:sync` | 構造の再スキャン＋設定済みの外部ソースを一括同期（下記） |
| `/kb:ingest` | 仕様 Wiki の生成・更新。大規模コードはコンテキスト単位で複数回に分けて進む |
| `/kb:lint` | 矛盾・リンク切れ・未カバー領域の検出と修正、ログのコンパクション |

プロダクト固有の規約・用語集は `<KB>/CLAUDE.local.md` に書く（共通規約 `rules/schema.md` と矛盾する場合はこちらが優先）。`config.yml` の `scan.adapters`（使うスタックの絞り込み）や `mkdocs.yml` の `site_name` も編集してよい。どの版のキットで scan したかは `wiki/log.md` の scan 行（`kit=vX.Y.Z`）に残る。

### 外部の情報源を足す（コネクタ）

コード以外の原典（設計資料・外部ドキュメント・Slack での議論・関連リポジトリ）は、`config.yml` に設定を書くだけで `/kb:sync` が取り込む。

| ソース | 設定キー | 備考 |
|---|---|---|
| Google Drive | `gdrive.drives` | サービスアカウントで共有ドライブをミラー。増分同期 |
| Web ページ | `webpages.pages` | 公開ドキュメントをクロールして Markdown 化 |
| Slack | `slack.mode` + `slack.channels` | **pull**（履歴をミラー）か **mcp**（質問時に MCP で直接検索）を排他で選択 |
| 追加参照 repo | `repos` | 共有ライブラリ等を clone して参照 |
| 他ノード | `nodes` | 後述の「親子関係」で使用 |

Slack や Web のようなノイズの多いソースは、全文ミラー（SoT）と高圧縮の要約（summary）の 2 段構えで保持され、AI は普段 summary だけを読む。取り込みの認証はそれぞれ環境変数（`GOOGLE_APPLICATION_CREDENTIALS` / `SLACK_BOT_TOKEN` など）で渡す。Python 依存は `pip install -r <plugin>/scripts/requirements.txt`（スキャンだけなら不要）。

### 鮮度は CI が見張る（修正はローカルで）

週 1 回、CI（kb-health workflow）が LLM を使わない機械チェックを実行し、検出があれば Issue「KB Health Report」を起票する。

- 検出できるもの: 出典コードの変更（SHA 固定リンクと HEAD の diff）・構造ドリフト・リンク切れ・索引未掲載・ログ肥大など
- Issue が立ったら、ローカルで `/kb:sync` → `/kb:ingest`（または `/kb:lint`）を実行して直し、普通に commit & push する

CI は検出と起票までで、LLM による修正は常にローカルで行う。

### CI の仕組み（reusable workflow）

利用側の `.github/workflows/kb-pages.yml` / `kb-health.yml` は、このリポジトリの同名 workflow を `uses: tu0607/codebase-knowledge-kit/.github/workflows/kb-pages.yml@v0` で呼ぶだけの数行。本体（MkDocs ビルド・llms.txt 生成・健全性チェック・Issue 起票）はキット側にあり、リリースのたびにメジャータグ（`v0`。v1.0.0 以降は `v1`）が最新へ動くので、利用側は何もしなくても追従する。特定の版に固定したい場合は `@v0.1.0` のようにフルバージョンを書く。

- **kb-pages**: repo 内の KB ディレクトリ（`config.yml` + `mkdocs.yml` + `wiki/` を持つ dir）を自動検出し、A ならサイトルートへ、B なら `/<product>/` へ並べてルートに一覧を置く
- **kb-health**: KB ごとに再スキャン → チェック → Issue 起票/更新/クローズ。B では `product.repo` を clone する（private なら PAT か GitHub App。上記）

## 親子関係を構築して横断的に検索できるようにする方法

キット導入済みリポジトリが増えてくると、「その仕様はどのリポジトリの Wiki にあるか」から探すことになる。そこで、複数のリポジトリを束ねる**上位ノード**を作る。

キットで生成された Wiki を「ノード」と呼ぶ。ノードは入力（自分のコード・外部資料・**他ノードの公開 llms.txt**）と出力（自分の公開 llms.txt）が同じ形なので、必要に応じてネストできる。パターン B の各プロダクトもそれぞれ独立した llms.txt（`https://<site>/<product>/llms.txt`）を持つので、同じように束ねられる。

```
全社ノード
├─ EC ドメインノード          ← product-a, b を束ねる
│   ├─ product-a（raw = コード）
│   └─ product-b（raw = コード）
└─ 物流ドメインノード
    └─ product-c（raw = コード）
```

### 上位ノードの作り方

1. **束ね用の KB** を作る（新しい repo で `/kb:init`。パターン B の repo に `products/_all/` として置いてもよい）。原典コードは無くてよい
2. `config.yml` の `nodes:` に子ノードの公開 URL を列挙する（**子側の設定・変更は不要**）
   ```yaml
   nodes:
     - name: product-a
       url: https://org.github.io/product-a/
     - name: product-b
       url: https://org.github.io/company-kb/product-b/
   ```
3. `/kb:sync` を実行する。各子ノードの目次と全文が `raw/nodes/` にミラーされ、要約（summary）が生成される
4. `/kb:ingest` を実行する。全景ページに「プロダクト間のコンテキストマップ」、コンテキスト索引に「子ノード＝1 コンテキスト」、詳細ページに子を跨ぐ横断ナレッジ（サービス間の依存マップ、「API X を呼ぶサービス一覧」など）が書かれる
5. commit & push する。上位ノード自身も llms.txt を公開するので、さらに上のノードから束ねられる

## リポジトリ構成（このプラグイン）

```
.claude-plugin/          plugin.json / marketplace.json
skills/{init,sync,ingest,query,lint}/SKILL.md
rules/schema.md          規約の正本（各スキルが着手前に読む）
scripts/                 scan.sh / init.sh / kb_health.py / gen_llms_txt.py / scan/ / sync/ / adapters/ / ci/
template/kb/             KB ディレクトリの雛形（/kb:init が配置。プロダクト所有）
template/workflows/      利用側に置く呼び出し用 workflow（数行）
.github/workflows/       kb-pages.yml / kb-health.yml（reusable workflow 本体）・release-version.yml
```

リリースは `v*` タグを push するだけ。`VERSION` と `plugin.json` の版が同期され、メジャータグ（`v1`）が最新へ動く。
