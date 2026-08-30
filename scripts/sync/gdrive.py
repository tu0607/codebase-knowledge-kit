#!/usr/bin/env python3
"""config.yml の gdrive.drives を raw/gdrive/<name>/ へミラーする。

- サービスアカウントで各共有ドライブ/フォルダ配下を再帰取得し、ローカルへ書き出す。
- Google Docs/Sheets/Slides はテキスト/Markdown 系にエクスポートする。
- raw/ は「不変の原典」なので、このスクリプトのみが書き込み、LLM は触らない。
- 出力先 raw/gdrive/ はローカル限定（.gitignore 済み・コミットされない）。
- **増分同期**: 取得済みファイルの modifiedTime を raw/gdrive/.state.json に記録し、
  変わっていないファイルはダウンロードしない。Drive 側で消えた/移動したファイルは
  ミラーからも消す。状態が無い・壊れているときは全再取得にフォールバックする。
  明示的に取り直すには `--full` を付ける（または .state.json を消す）。

設定: config.yml の gdrive.drives（環境変数 KB_CONFIG で設定ファイルを変更可）
環境変数:
  GOOGLE_APPLICATION_CREDENTIALS  サービスアカウント鍵 JSON のパス（秘密情報）
"""
import io
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))  # 共通ライブラリ(kb_manifest)は scripts/ 直下
from kb_manifest import load_state, save_state, today, write_manifest

# Google Drive 連携に必要な依存（requirements.txt に内包。`pip install -r <kit>/scripts/requirements.txt`（<kit> = kb プラグインのルート））。
# 未導入でも他機能に影響しないよう遅延判定する（未設定なら依存が無くても正常終了できるよう、
# 依存チェックは設定チェックの後に行う）。
try:
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaIoBaseDownload
    _DEPS_OK = True
except ImportError:
    _DEPS_OK = False

SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
CONFIG = pathlib.Path(os.environ.get("KB_CONFIG", "config.yml"))
DEST = pathlib.Path("raw/gdrive")

# Google ネイティブ形式 -> (エクスポート MIME, 拡張子)
EXPORT = {
    "application/vnd.google-apps.document": ("text/markdown", ".md"),
    "application/vnd.google-apps.spreadsheet": ("text/csv", ".csv"),
    "application/vnd.google-apps.presentation": ("text/plain", ".txt"),
}


def get_service():
    creds = service_account.Credentials.from_service_account_file(
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"], scopes=SCOPES
    )
    return build("drive", "v3", credentials=creds)


def list_children(svc, folder_id):
    q = f"'{folder_id}' in parents and trashed = false"
    fields = "nextPageToken, files(id, name, mimeType, webViewLink, modifiedTime)"
    token = None
    while True:
        resp = (
            svc.files()
            .list(
                q=q,
                fields=fields,
                pageToken=token,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
                corpora="allDrives",
            )
            .execute()
        )
        yield from resp.get("files", [])
        token = resp.get("nextPageToken")
        if not token:
            break


def dest_path(file, dest_dir):
    """ファイルのミラー先パス。Google ネイティブ形式はエクスポート拡張子を補う。"""
    name = file["name"]
    if file["mimeType"] in EXPORT:
        _, ext = EXPORT[file["mimeType"]]
        if not name.endswith(ext):
            name += ext
    return dest_dir / name


def download(svc, file, path):
    """1 ファイルをダウンロード（ネットワーク処理はここに隔離）。"""
    if file["mimeType"] in EXPORT:
        export_mime, _ = EXPORT[file["mimeType"]]
        req = svc.files().export_media(fileId=file["id"], mimeType=export_mime)
    else:
        req = svc.files().get_media(fileId=file["id"], supportsAllDrives=True)
    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, req)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(buf.getvalue())


def sync_file(svc, file, dest_dir, known, seen, stats):
    """増分判定して 1 ファイルを同期する。known は .state.json の files 部（破壊的に更新）。"""
    fid = file["id"]
    seen.add(fid)
    path = dest_path(file, dest_dir)
    prev = known.get(fid)
    if (prev and prev.get("modifiedTime") == file.get("modifiedTime")
            and prev.get("path") == str(path) and path.exists()):
        stats["skipped"] += 1
        return
    if prev and prev.get("path") != str(path):  # 移動・改名 → 旧ミラーを消す
        old = pathlib.Path(prev["path"])
        if old.exists():
            old.unlink()
    download(svc, file, path)
    known[fid] = {"modifiedTime": file.get("modifiedTime", ""), "kind": "doc",
                  "title": file["name"], "path": str(path), "fetched_at": today(),
                  "canonical_url": file.get("webViewLink", "")}
    stats["downloaded"] += 1
    print(f"  saved: {path}")


def prune_deleted(known, seen):
    """Drive 側で消えたファイル（今回の walk で現れなかったもの）をミラーと状態から除く。"""
    removed = 0
    for fid in [f for f in known if f not in seen]:
        p = pathlib.Path(known[fid]["path"])
        if p.exists():
            p.unlink()
        del known[fid]
        removed += 1
    return removed


def walk(svc, folder_id, dest_dir, known, seen, stats):
    for f in list_children(svc, folder_id):
        if f["mimeType"] == "application/vnd.google-apps.folder":
            walk(svc, f["id"], dest_dir / f["name"], known, seen, stats)
        else:
            try:
                sync_file(svc, f, dest_dir, known, seen, stats)
            except Exception as e:  # noqa: BLE001
                print(f"  skip {f['name']}: {e}", file=sys.stderr)


def load_drives():
    if not CONFIG.exists():
        return []
    try:
        import yaml
    except ImportError:
        sys.exit("PyYAML が必要です。`pip install -r <kit>/scripts/requirements.txt`（<kit> = kb プラグインのルート） を実行してください。")
    data = yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}
    return ((data.get("gdrive") or {}).get("drives")) or []


def main():
    drives = load_drives()
    if not drives:  # 未設定なら何もせず正常終了（コネクタ契約）
        print(f"同期対象なし（{CONFIG} の gdrive.drives にドライブを追加してください）")
        return
    if not _DEPS_OK:
        sys.exit("Google Drive 連携には依存が必要です。"
                 "`pip install -r <kit>/scripts/requirements.txt`（<kit> = kb プラグインのルート） を実行してください。")
    DEST.mkdir(parents=True, exist_ok=True)  # 設定があるときだけ raw/gdrive を作る

    # 増分同期の状態を読む。--full / 状態なし / 破損時は全再取得にフォールバック。
    state = {} if "--full" in sys.argv[1:] else load_state(DEST)
    known = state.get("files") or {}
    if not known:
        print("全再取得（初回 / --full / 状態なし）: ミラーをクリアします")
        for p in sorted(DEST.rglob("*"), reverse=True):
            p.rmdir() if p.is_dir() else p.unlink()

    svc = get_service()
    seen, stats = set(), {"downloaded": 0, "skipped": 0}
    for d in drives:
        dest = DEST / d["name"]
        print(f"Mirroring Drive {d['name']} ({d['folder_id']}) -> {dest}")
        walk(svc, d["folder_id"], dest, known, seen, stats)

    deleted = prune_deleted(known, seen)
    for p in sorted(DEST.rglob("*"), reverse=True):  # 空になったディレクトリを掃除
        if p.is_dir() and not any(p.iterdir()):
            p.rmdir()

    # manifest（統一スキーマ）と増分状態を出力（いずれもローカル限定・コミット対象外）。
    rows = sorted(
        ({"source_id": fid, **{k: v for k, v in info.items() if k != "modifiedTime"}}
         for fid, info in known.items()),
        key=lambda r: r["path"])
    manifest = write_manifest(DEST, rows)
    save_state(DEST, {"files": known})
    print(f"manifest: {manifest} ({len(rows)} files / "
          f"取得 {stats['downloaded']} / スキップ {stats['skipped']} / 削除 {deleted})")
    print("done.")


if __name__ == "__main__":
    main()
