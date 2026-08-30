# adapters — スタック別高速アダプタ

アダプタの追加＝**ディレクトリを置き、`config.yml` の `scan.adapters` に名前を載せるだけ**
（`scan/structure.sh` の編集は不要）。置き場は 2 つ:

- `<kit>/scripts/adapters/<stack>/` … キット同梱（このディレクトリ）
- `<KB>/adapters/<stack>/` … プロダクト独自の drop-in（KB ディレクトリ配下。同名なら**こちらが優先**）

```
adapters/<stack>/
├── detect    … `bash detect <product-root>` が exit 0 なら該当スタック。
│               判定順は config.yml の scan.adapters の並び順（上が先）。最初に一致したものが採用される。
└── extract   … （任意）`bash extract <product-root>` で routes.json / deps.json 等を
                raw/generated/ へ追加抽出する。cwd は KB ディレクトリ。
                無ければ「判定のみ」＝ .stack にスタック名が記録され、ingest（AI）の参考になる。
```

## 命名

- ディレクトリ名＝アダプタ名（英数字と `.` `_` `-`）。**番号プレフィックスは付けない**
  （優先順は `scan.adapters` の並び順が持つ）。
- **バージョン違いは別アダプタ**として名前で区別する（例: `zend1` / `zend2`）。
  detect がバージョンを見分け、extract もバージョンに合わせて書く。

## 選択と優先順（`config.yml` の `scan.adapters`）

- どのアダプタを使うかは **`scan.adapters`（プロダクト所有）のホワイトリスト**で選ぶ。
  **並び順＝detect の優先順**。特殊なフレームワークほど上に書く
  （例: laravel を素の php より先にしないと、composer.json だけで php に食われる）。
- 列挙に無いアダプタは**使われない**（例: Ruby プロダクトなら `adapters: [rails, sinatra, ruby]`）。
- `scan.adapters` キー自体を書かなければ、両方の置き場の全アダプタを名前順に自動判定する。
- 独自アダプタを追加したら、自分の `config.yml` の `scan.adapters` にも名前を足すこと（ホワイトリスト運用中は載せないと使われない）。

## ルール

- `detect` が無いディレクトリは無視される。
- `config.yml` の `scan.stack: <stack>` で detect を飛ばして強制選択できる。
- アダプタはあくまで **best-effort の高速化**。無い言語・FW でも汎用スキャン
  （`scan/generic.py`）＋ ingest（AI がコードを読む）で仕様化できるため、網羅する必要はない。
- 実行は `bash detect ...` 形式なので実行権限（+x）は不要。extract 内から同梱スクリプトを呼ぶときは
  `$(dirname "$0")/../../scan/…` のように自身の位置基準で参照する（cwd は KB ディレクトリなので相対 `scripts/…` は解決できない）。
