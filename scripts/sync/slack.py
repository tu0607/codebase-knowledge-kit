#!/usr/bin/env python3
"""config.yml の slack を raw/slack/ へミラーする（mode=pull のとき）。

取得モード（コネクタ契約 8 条・両モードは併用しない）:
  slack.mode: "pull" … Slack Web API で履歴を取得し raw/slack/ にミラーする（このスクリプトの仕事）。
                       SoT としての全文ミラーと、LLM 蒸留の summary の 2 段構えを持てる。
  slack.mode: "mcp"  … ミラーしない。質問時に kb-query が MCP ツールで直接検索する
                       （出典はツール結果の permalink。常に最新だがローカル全文は持たない）。
  未設定 / ""        … 無効（何もせず正常終了）。

pull モード:
- 認証: 環境変数 SLACK_BOT_TOKEN（xoxb-。scope: channels:history, channels:read, users:read）。
- 増分同期: チャンネルごとに最終取得 ts を raw/slack/.state.json に記録し、新着だけ取得する。
  メッセージは raw/slack/<name>.jsonl（1 行 = 1 スレッド）に蓄積し、
  そこから <name>-full.md を毎回再生成する。取り直すには --full（または .state.json 削除）。
- スレッド: 取得ウィンドウ内に親メッセージがあるスレッドは全返信を取得する。
  **制限**: 古い親スレッドに後から付いた返信は増分では拾えない（必要なら --full）。
- 出力（会話ソースなので webpages と同じ full + summary の 2 段構え）:
    raw/slack/<name>.jsonl      … スレッド蓄積（機械可読）
    raw/slack/<name>-full.md    … 全文（スレッド単位・<!-- source: permalink --> 付き）
    raw/slack/<name>-summary.md … kb-sync の LLM 手順が生成する高圧縮の要約
- manifest: 1 行 = 1 チャンネル。個別の出典は full.md 内の <!-- source: permalink --> から引く。
- 依存: 標準ライブラリのみ（PyYAML を除く）。
"""
import json
import os
import pathlib
import re
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))  # 共通ライブラリ(kb_manifest)は scripts/ 直下
from kb_manifest import load_state, save_state, today, write_manifest

CONFIG = pathlib.Path(os.environ.get("KB_CONFIG", "config.yml"))
DEST = pathlib.Path("raw/slack")
API = "https://slack.com/api/"
DEFAULT_SINCE_DAYS = 365


def load_cfg():
    if not CONFIG.exists():
        return {}
    try:
        import yaml
    except ImportError:
        sys.exit("PyYAML が必要です。`pip install -r <kit>/scripts/requirements.txt`（<kit> = kb プラグインのルート） を実行してください。")
    return (yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}).get("slack") or {}


# --- Slack Web API（ネットワーク処理はここに隔離。テストではモックする） ------
def api(method, token, **params):
    req = urllib.request.Request(
        API + method + "?" + urllib.parse.urlencode(params),
        headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not data.get("ok"):
        raise RuntimeError(f"{method}: {data.get('error', 'unknown')}")
    return data


def paged(method, token, key, **params):
    cursor = None
    while True:
        p = dict(params, cursor=cursor) if cursor else dict(params)
        data = api(method, token, **p)
        yield from data.get(key, [])
        cursor = (data.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            break
        time.sleep(1.2)  # rate limit への配慮


def fetch_users(token, state):
    """ユーザー ID → 表示名。失敗時（scope 不足など）は既存キャッシュ / ID 表記で続行。"""
    try:
        users = {u["id"]: (u.get("profile", {}).get("display_name")
                           or u.get("real_name") or u["id"])
                 for u in paged("users.list", token, "members", limit=200)}
        state["users"] = users
    except Exception as e:  # noqa: BLE001
        print(f"   users.list 失敗（{e}）→ 既存キャッシュ / ID 表記で続行", file=sys.stderr)
        users = state.get("users", {})
    return users


def fetch_channel(token, channel_id, oldest):
    """oldest（exclusive）以降の親メッセージを取得し、スレッドは全返信ごと返す。
    返り値: [ [msg, ...](スレッド単位・古→新), ... ]"""
    msgs = list(paged("conversations.history", token, "messages",
                      channel=channel_id, oldest=oldest, limit=200))
    msgs.reverse()  # API は新→旧で返すので古→新へ
    threads = []
    for m in msgs:
        if m.get("thread_ts") and m["thread_ts"] != m["ts"]:
            continue  # broadcast された返信は親スレッド側で取得する
        if m.get("reply_count"):
            replies = list(paged("conversations.replies", token, "messages",
                                 channel=channel_id, ts=m["ts"], limit=200))
            threads.append(replies)
        else:
            threads.append([m])
    return threads


# --- 蓄積と描画 ---------------------------------------------------------------
def merge_jsonl(path, fetched, full):
    """取得スレッドを jsonl（1 行 = 1 スレッド）へマージし、全スレッドを古→新で返す。"""
    threads = {}
    if not full and path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            th = json.loads(line)
            threads[th["thread_ts"]] = th
    for msgs in fetched:
        key = msgs[0].get("thread_ts") or msgs[0]["ts"]
        threads[key] = {"thread_ts": key, "messages": msgs}
    ordered = sorted(threads.values(), key=lambda t: float(t["thread_ts"]))
    path.write_text("".join(json.dumps(t, ensure_ascii=False) + "\n" for t in ordered),
                    encoding="utf-8")
    return ordered


def render_full(name, channel_id, team_url, threads, users):
    def uname(uid):
        return users.get(uid, uid)

    def clean(text):
        text = re.sub(r"<@([A-Z0-9]+)>", lambda m: "@" + uname(m.group(1)), text or "")
        text = re.sub(r"<(https?://[^|>]+)\|([^>]+)>", r"[\2](\1)", text)
        text = re.sub(r"<(https?://[^>]+)>", r"\1", text)
        return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")

    def permalink(ts):
        return f"{team_url}archives/{channel_id}/p{ts.replace('.', '')}"

    def fmt_ts(ts):
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts)))

    L = [f"<!-- slack full capture: #{name} -->",
         f"# #{name} — Slack 取り込み全文（{len(threads)} スレッド）", "",
         f"> チャンネル内の取得スレッドを連結した全文。AI は通常 `{name}-summary.md` を読み、"
         "詳細が要るときだけこのファイルの該当セクションを参照する。", ""]
    for th in threads:
        head = th["messages"][0]
        L += ["", "---", "",
              f"## {fmt_ts(head['ts'])} @{uname(head.get('user', '?'))}",
              f"<!-- source: {permalink(head['ts'])} -->", "",
              clean(head.get("text", ""))]
        for m in th["messages"][1:]:
            body = clean(m.get("text", "")).replace("\n", "\n> ")
            L += ["", f"> **↳ {fmt_ts(m['ts'])} @{uname(m.get('user', '?'))}**", f"> {body}"]
    return "\n".join(L) + "\n"


def main():
    cfg = load_cfg()
    mode = (cfg.get("mode") or "").strip()
    if not mode:  # 未設定なら何もせず正常終了（コネクタ契約）
        print(f"同期対象なし（{CONFIG} の slack.mode に pull / mcp を設定してください）")
        return
    if mode == "mcp":
        print("slack: mode=mcp のため pull 同期はしません（kb-query が MCP ツールで直接参照します）")
        return
    if mode != "pull":
        sys.exit(f"slack.mode が不正です: {mode}（pull / mcp / 空 のいずれか）")

    channels = [{"id": c} if isinstance(c, str) else c for c in (cfg.get("channels") or [])]
    if not channels:
        print(f"同期対象なし（{CONFIG} の slack.channels にチャンネルを追加してください）")
        return
    token = os.environ.get("SLACK_BOT_TOKEN", "")
    if not token:
        sys.exit("環境変数 SLACK_BOT_TOKEN が必要です"
                 "（xoxb- トークン。scope: channels:history, channels:read, users:read）")

    full = "--full" in sys.argv[1:]
    DEST.mkdir(parents=True, exist_ok=True)
    state = {} if full else load_state(DEST)
    chan_state = state.setdefault("channels", {})
    team_url = api("auth.test", token)["url"]  # 例: https://acme.slack.com/
    users = fetch_users(token, state)

    rows = []
    for ch in channels:
        cid = ch.get("id")
        if not cid:
            print(f"   skip: channels のエントリに id がありません（{ch}）", file=sys.stderr)
            continue
        name = ch.get("name") or cid
        cstate = chan_state.setdefault(cid, {})
        oldest = cstate.get("last_ts", "")
        if not oldest:  # 初回（または --full）は since_days まで遡る
            days = int(ch.get("since_days", DEFAULT_SINCE_DAYS))
            oldest = f"{time.time() - days * 86400:.6f}"
        try:  # 1 チャンネルの失敗で残りを道連れにしない（状態は成功分だけ進む）
            fetched = fetch_channel(token, cid, oldest)
        except Exception as e:  # noqa: BLE001
            print(f"   skip #{name}: 取得失敗（{e}）", file=sys.stderr)
            continue
        threads = merge_jsonl(DEST / f"{name}.jsonl", fetched, full)
        (DEST / f"{name}-full.md").write_text(
            render_full(name, cid, team_url, threads, users), encoding="utf-8")
        if fetched:
            cstate["last_ts"] = max(m["ts"] for th in fetched for m in th)
        rows.append({"source_id": cid, "kind": "doc", "title": f"#{name}",
                     "path": str(DEST / f"{name}-full.md"), "fetched_at": today(),
                     "canonical_url": f"{team_url}archives/{cid}"})
        print(f"   #{name}: 新規/更新 {len(fetched)} スレッド（全 {len(threads)} スレッド）"
              f" → {name}-full.md  ※ {name}-summary.md は kb-sync の LLM 手順で生成")

    write_manifest(DEST, rows)
    save_state(DEST, state)
    print(f"完了: {len(channels)} チャンネル / manifest: {DEST / '_manifest.tsv'}")
    print("次: kb-sync の LLM 手順で各 <channel>-summary.md（高圧縮）を生成してください。")


if __name__ == "__main__":
    main()
