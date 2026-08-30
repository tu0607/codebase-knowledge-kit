#!/usr/bin/env python3
"""config.yml の webpages を取得し、ドメインごとに raw/webpages/<domain>-full.md へ集約保存する。

- 単一ページ取得と、同一ドメイン内クロール（crawl: true）に対応。
- ページ数が膨大になっても**ファイルはドメインごとに 1 つ（-full.md）**にまとめる。
  各ページは `## URL` セクション + `<!-- source: URL -->` で区切り、出典を辿れるようにする。
- HTML は Markdown に変換（markdownify / html2text があれば使用、無ければ標準ライブラリで簡易変換）。
- 取り込み結果は raw/webpages/_manifest.tsv に記録（統一スキーマ・1 行 = 1 ページ。kb_manifest.py 参照）。
- raw/ は全てローカル限定（コミットしない）。このスクリプトは -full.md のみ生成する。
  高圧縮の <domain>-summary.md は kb-sync の LLM 手順が作る（AI はまず summary を読む）。

設定: config.yml の webpages（環境変数 KB_CONFIG で設定ファイルを変更可）。
robots.txt は尊重しない。取り込んでよい公開ページのみを設定すること。
使い方: python3 scripts/sync/webpages.py
"""
import html
import os
import pathlib
import re
import sys
import time
import urllib.parse
import urllib.request
from html.parser import HTMLParser

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))  # 共通ライブラリ(kb_manifest)は scripts/ 直下
from kb_manifest import today, write_manifest

CONFIG = pathlib.Path(os.environ.get("KB_CONFIG", "config.yml"))
DEST = pathlib.Path("raw/webpages")
UA = "codebase-knowledge-kit-crawler/1.0"
DEFAULT_MAX_PAGES = 25
# domain -> list[(url, title, markdown)]（取得順・重複URLは除外）
DOMAIN_PAGES = {}


# --- HTML → Markdown ---------------------------------------------------------
class _SimpleMD(HTMLParser):
    """標準ライブラリだけの簡易 HTML→Markdown。markdownify/html2text が無い時のフォールバック。"""
    SKIP = {"script", "style", "noscript", "svg", "head", "template"}
    BLOCK = {"p", "div", "section", "article", "header", "footer", "ul", "ol", "table", "tr", "br"}

    def __init__(self):
        super().__init__()
        self.parts, self.skip, self.href, self.title, self._in_title = [], 0, None, "", False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "title":
            self._in_title = True
        elif re.fullmatch(r"h[1-6]", tag):
            self.parts.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in self.BLOCK:
            self.parts.append("\n\n")
        elif tag == "a":
            self.href = dict(attrs).get("href")
            self.parts.append("[")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag == "title":
            self._in_title = False
        elif tag == "a":
            self.parts.append(f"]({self.href})" if self.href else "]")
            self.href = None

    def handle_data(self, data):
        if self._in_title:
            self.title += data.strip() + " "
        if self.skip:
            return
        text = re.sub(r"[ \t]+", " ", data)
        if text.strip() or text == " ":
            self.parts.append(text)

    def markdown(self):
        return re.sub(r"\n{3,}", "\n\n", "".join(self.parts)).strip()


def _extract_title(raw):
    m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.I | re.S)
    return html.unescape(m.group(1)).strip() if m else ""


def html_to_md(raw):
    try:
        from markdownify import markdownify  # type: ignore
        return _extract_title(raw), markdownify(raw, heading_style="ATX").strip()
    except Exception:
        pass
    try:
        import html2text  # type: ignore
        h = html2text.HTML2Text(); h.ignore_images = True
        return _extract_title(raw), h.handle(raw).strip()
    except Exception:
        pass
    p = _SimpleMD(); p.feed(raw)
    return p.title.strip(), p.markdown()


# --- 取得 --------------------------------------------------------------------
def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as resp:
        ctype = resp.headers.get_content_type()
        charset = resp.headers.get_content_charset() or "utf-8"
        return ctype, resp.read().decode(charset, errors="replace")


def extract_links(base_url, raw):
    return [urllib.parse.urljoin(base_url, m.group(1))
            for m in re.finditer(r'href\s*=\s*["\']([^"\'#]+)', raw, re.I)]


def collect(url, ctype, text):
    domain = urllib.parse.urlsplit(url).netloc
    title, md = html_to_md(text) if ctype == "text/html" else ("", text)
    pages = DOMAIN_PAGES.setdefault(domain, [])
    if url not in {u for u, _, _ in pages}:
        pages.append((url, title, md))


def norm(url):
    """循環・重複検出用に URL を正規化する（フラグメント除去・末尾スラッシュ統一）。"""
    u = urllib.parse.urlsplit(url)._replace(fragment="")
    path = u.path.rstrip("/") or "/"
    return urllib.parse.urlunsplit(u._replace(path=path))


def crawl(entry):
    url = entry["url"]
    do_crawl = bool(entry.get("crawl"))
    max_pages = int(entry.get("max_pages", DEFAULT_MAX_PAGES))
    start = urllib.parse.urlsplit(url)
    allow = entry.get("allow") or [start.path.rsplit("/", 1)[0] or "/"]

    # seen は「キュー投入時」に記録する（同じ URL を二度と辿らない＝循環しない）。
    seen, queue, count = {norm(url)}, [url], 0
    while queue and count < max_pages:
        cur = queue.pop(0)
        try:
            ctype, text = fetch(cur)
        except Exception as e:
            print(f"   skip {cur}: {e}", file=sys.stderr)
            continue
        if ctype not in ("text/html", "text/plain", "text/markdown"):
            continue
        collect(cur, ctype, text)
        count += 1
        print(f"   [{count}] {cur}")
        if do_crawl and ctype == "text/html":
            for link in extract_links(cur, text):
                lu = urllib.parse.urlsplit(link)
                if lu.netloc == start.netloc and any(lu.path.startswith(a) for a in allow) and norm(link) not in seen:
                    seen.add(norm(link))
                    queue.append(link)
        time.sleep(0.5)  # 相手サーバへの配慮
    return count


# --- 出力 --------------------------------------------------------------------
def domain_file(domain, suffix):
    safe = domain.replace(":", "_")
    return DEST / f"{safe}-{suffix}.md"


def write_domain_files():
    """ドメインごとに <domain>-full.md を書き出す（全ページを 1 ファイルに連結）。
    manifest は統一スキーマで 1 行 = 1 ページ（path は連結先の -full.md を指す）。"""
    rows = []
    for domain, pages in DOMAIN_PAGES.items():
        full = domain_file(domain, "full")
        summary = domain_file(domain, "summary")
        lines = [f"<!-- webpages full capture: {domain} -->",
                 f"# {domain} — 取り込み全文（{len(pages)} ページ）", "",
                 "> ドメイン内の取得ページを連結した全文。AI は通常 "
                 f"`{summary.name}` を読み、詳細が要るときだけこのファイルの該当セクションを参照する。", "",
                 "## 目次", ""]
        lines += [f"- [{t or u}]({u})" for u, t, _ in pages]
        for u, t, md in pages:
            lines += ["", "---", "", f"## {t or u}", f"<!-- source: {u} -->", "", md]
        full.write_text("\n".join(lines) + "\n", encoding="utf-8")
        rows += [{"source_id": u, "kind": "doc", "title": t or u, "path": str(full),
                  "fetched_at": today(), "canonical_url": u} for u, t, _ in pages]
        print(f"   {full}  ({len(pages)} ページ)  ※ {summary.name} は kb-sync の LLM 手順で生成")
    write_manifest(DEST, rows)
    return rows


def load_pages():
    """webpages.pages を返す。URL ごとに crawl/max_pages/allow を個別指定する。"""
    if not CONFIG.exists():
        return []
    try:
        import yaml
    except ImportError:
        sys.exit("PyYAML が必要です。`pip install -r <kit>/scripts/requirements.txt`（<kit> = kb プラグインのルート） を実行してください。")
    return ((yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}).get("webpages") or {}).get("pages") or []


def main():
    pages = load_pages()
    if not pages:
        print("取り込み対象なし（config.yml の webpages.pages にURLを追加してください）")
        return
    DEST.mkdir(parents=True, exist_ok=True)  # 設定があるときだけ raw/webpages を作る
    for entry in pages:
        if isinstance(entry, str):
            entry = {"url": entry}
        print(f"==> {entry['url']}" + ("（クロール）" if entry.get("crawl") else ""))
        crawl(entry)
    rows = write_domain_files()
    print(f"完了: {len(DOMAIN_PAGES)} ドメイン / {len(rows)} ページ取得 / manifest: {DEST/'_manifest.tsv'}")
    print("次: kb-sync の LLM 手順で各 <domain>-summary.md（高圧縮）を生成してください。")


if __name__ == "__main__":
    main()
