#!/usr/bin/env python3
"""Ruby 系フレームワーク用アダプタ（rails / sinatra / ruby）。

機械的に抽出して raw/generated/ に出力する:
  - routes.json  … URL/エンドポイント一覧＋各エンドポイントのパラメータ（rails / sinatra のみ）
  - deps.json    … クラス/モジュール依存エッジ（継承・mixin・require・生成）。全モード共通

モード（第2引数）:
  rails   … config/routes.rb を静的パース（get/post/…・root・resources 展開・namespace/scope 追跡）。
             各ルートの params は対応するコントローラの params[:x] からも補完する。
  sinatra … *.rb の get/post/… 'path' do ブロックを抽出。
  ruby    … 汎用 Ruby（gem・スクリプト群）。deps.json のみ。

注意（命名を信用しない原則）: ここで出すのは**規約からの機械的推定**。routes.rb の DSL は
Ruby コードなので、動的生成・constraints・concern は取りこぼす。確定は ingest で行う。
依存なし（標準ライブラリのみ）。使い方: python3 scripts/scan/ruby.py <product-root> <stack>
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(sys.argv[1]).resolve()
STACK = sys.argv[2] if len(sys.argv) > 2 else "ruby"
GEN = pathlib.Path("raw/generated")

SKIP_DIRS = {".git", "node_modules", "vendor", "tmp", "log", "coverage",
             "spec", "test", "db", "public", ".bundle", "__pycache__"}

RE_PARAMS = re.compile(r"params\[:(\w+)\]")


def read(f):
    try:
        return f.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def line_of(text, idx):
    return text.count("\n", 0, idx) + 1


def route(method, uri, name, action, params, file):
    return {"method": method, "uri": uri, "name": name, "action": action,
            "params": params, "file": file}


def emit_routes(routes, source, note):
    result = {"source": source, "count": len(routes), "routes": routes}
    (GEN / "routes.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"   routes.json: {len(routes)} endpoints（{note}・要 ingest 検証）")


# -------------------------------------------------------------------- Rails
def singularize(name):
    """resources のネスト用の素朴な単数形化（users→user, entries→entry）。厳密さは不要（推定表記）。"""
    if name.endswith("ies"):
        return name[:-3] + "y"
    if name.endswith("s") and not name.endswith("ss"):
        return name[:-1]
    return name


# resources :x の RESTful 展開（アクション名 → (HTTP メソッド, パス断片)）
RESOURCES_MAP = {
    "index": ("GET", ""), "new": ("GET", "/new"), "create": ("POST", ""),
    "show": ("GET", "/:id"), "edit": ("GET", "/:id/edit"),
    "update": ("PATCH|PUT", "/:id"), "destroy": ("DELETE", "/:id"),
}
RESOURCE_MAP = {  # 単数形 resource（:id なし・index なし）
    "new": ("GET", "/new"), "create": ("POST", ""), "show": ("GET", ""),
    "edit": ("GET", "/edit"), "update": ("PATCH|PUT", ""), "destroy": ("DELETE", ""),
}


def strip_comment(raw):
    """行コメントを除去する。'users#index' のような文字列リテラル内の # は残す。"""
    quote = None
    for i, ch in enumerate(raw):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch == "#":
            return raw[:i]
    return raw


def sym_list(rest, key):
    """`key: %i[a b]` / `%w[a b]` / `[:a, :b]` / `:a` のシンボル名リスト。key 自体が無ければ None。

    空配列（`only: []`）は「マッチしたが要素ゼロ」なので [] を返す（None と区別する）。
    """
    m = re.search(rf"\b{key}:\s*(?:%[iIwW][\[(]([^\])]*)[\])]|\[([^\]]*)\]|:(\w+))", rest)
    return re.findall(r"\w+", "".join(g or "" for g in m.groups())) if m else None


def logical_lines(text):
    """コメントを落とし、折り返された DSL 行を 1 行に畳んで (開始行番号, 行) を返す。

    `resources :x,` のように行末が `,` で続く書き方は珍しくない。行単位で読むと
    only:/except: を取りこぼすうえ、末尾の `do` も見えずブロックの入れ子が崩れる。

    ponytail: 継続の判定は行末の `,` だけ。`only: [` で改行して配列を複数行に開く書き方は
    畳まない（括弧の対応まで数えると、文字列中の括弧で行を飲み込み続ける危険がある）。
    """
    buf, start = "", 0
    for ln, raw in enumerate(text.splitlines(), 1):
        line = strip_comment(raw).strip()
        if not line:
            continue
        buf, start = (buf + " " + line, start) if buf else (line, ln)
        if buf.endswith(","):
            continue
        yield start, buf
        buf = ""
    if buf:
        yield start, buf


def only_except(rest, mapping):
    """only:/except: を反映したアクション名リストを返す。"""
    acts = list(mapping)
    if (syms := sym_list(rest, "only")) is not None:
        return [a for a in acts if a in syms]
    if (syms := sym_list(rest, "except")) is not None:
        return [a for a in acts if a not in syms]
    return acts


class ControllerParams:
    """ctrl#action → コントローラファイルの params[:x] を引く（ファイル・アクション単位でキャッシュ）。"""

    def __init__(self):
        self.cache = {}

    def lookup(self, ctrl_action):
        if "#" not in ctrl_action:
            return [], ""
        ctrl, action = ctrl_action.split("#", 1)
        f = ROOT / "app" / "controllers" / (ctrl + "_controller.rb")
        if not f.is_file():
            return [], ""
        if f not in self.cache:
            text = read(f)
            defs = list(re.finditer(r"^\s*def\s+(\w+)", text, re.M))
            bodies = {}
            for i, m in enumerate(defs):
                end = defs[i + 1].start() if i + 1 < len(defs) else len(text)
                bodies[m.group(1)] = (text[m.end():end], line_of(text, m.start()))
            self.cache[f] = bodies
        body, ln = self.cache[f].get(action, ("", 0))
        rel = f.relative_to(ROOT).as_posix()
        return sorted(set(RE_PARAMS.findall(body))), (f"{rel}#L{ln}" if ln else "")


RE_VERB = re.compile(r"^(get|post|put|patch|delete)\s+(?:['\"]([^'\"]+)['\"]|:(\w+))(.*)$")
RE_TO = re.compile(r"(?:to:\s*|=>\s*)['\"]([\w/]+#\w+)['\"]")
RE_TO_SYM = re.compile(r"\b(?:to|action):\s*:(\w+)")        # to: :show（同一コントローラのアクション）
RE_ROOT = re.compile(r"^root\s+(?:to:\s*)?['\"]([\w/]+#\w+)['\"]")
RE_MATCH = re.compile(r"^match\s+['\"]([^'\"]+)['\"](.*)$")
RE_MOUNT = re.compile(r"^mount\s+([\w:]+)")
RE_MODULE = re.compile(r"\bmodule:\s*[:'\"]?([\w/]+)")      # module: オプション → コントローラの名前空間
RE_CTRL_OPT = re.compile(r"\bcontroller:\s*[:'\"]?(\w+)")
RE_CONTROLLER = re.compile(r"^controller\s+[:'\"](\w+)['\"]?.*\bdo\s*(?:\|[^|]*\|)?$")
RE_NESTED = re.compile(r"^(collection|member)\s+do\b")
# prefixes() で直前 resources の /:xxx_id を打ち消す / :id に直す印（Rails の collection / member）
COLLECTION, MEMBER = "\0collection", "\0member"
RE_RESOURCES = re.compile(r"^(resources|resource)\s+:(\w+)(.*)$")
RE_NS = re.compile(r"^namespace\s+[:'\"](\w+)['\"]?(.*)\bdo\s*(?:\|[^|]*\|)?$")
# do はブロック開始なので行末に固定する（`scope :a, path: 'do-it'` のような値に食いつかせない）
RE_SCOPE = re.compile(r"^scope\b(.*)\bdo\s*(?:\|[^|]*\|)?$")
# scope の path 指定: 先頭の 'path' / :path、または path: 'x'（module:/controller: は拾わない）
RE_SCOPE_PATH = re.compile(r"^\s*(?:['\"]([^'\"]+)['\"]|:(\w+))|\bpath:\s*['\"]([^'\"]+)['\"]")


def routes_rails(cp):
    """config/routes.rb を静的パース。namespace/scope/ネストした resources の prefix を追跡する。"""
    routes = []
    rfile = ROOT / "config" / "routes.rb"
    if not rfile.is_file():
        emit_routes(routes, "rails-routes.rb", "Rails routes.rb 静的パース")
        return
    text = read(rfile)
    rel = rfile.relative_to(ROOT).as_posix()
    stack = []  # (path_prefix, ctrl_prefix, controller) — do/end ブロックごとに積む

    def prefixes():
        """path 接頭辞 / コントローラ名前空間 / 内側のコントローラ名（`to: :sym` の解決用）。"""
        path = ""
        for p, _, _ in stack:
            if p == COLLECTION:    # collection: /親/:親_id/act → /親/act
                path = re.sub(r"/:\w+_id$", "", path)
            elif p == MEMBER:      # member:     /親/:親_id/act → /親/:id/act
                path = re.sub(r"/:\w+_id$", "/:id", path)
            else:
                path += p
        return (path, "".join(c for _, c, _ in stack),
                next((n for _, _, n in reversed(stack) if n), ""))

    def add(method, uri, name, action, ln, extra_params=()):
        pparams, pfile = cp.lookup(action)
        params = sorted(set(re.findall(r":(\w+)", uri)) | set(pparams) | set(extra_params))
        routes.append(route(method, uri or "/", name, action, params,
                            pfile or f"{rel}#L{ln}"))

    for ln, line in logical_lines(text):
        pp, cpfx, cname = prefixes()
        if m := RE_NS.match(line):
            mod = RE_MODULE.search(m.group(2))  # namespace は module: があればそちらを名前空間にする
            stack.append((f"/{m.group(1)}", f"{mod.group(1) if mod else m.group(1)}/", ""))
            continue
        if m := RE_SCOPE.match(line):
            opts = m.group(1)
            sp = RE_SCOPE_PATH.search(opts)
            mod, ctrl = RE_MODULE.search(opts), RE_CTRL_OPT.search(opts)
            path = next((g for g in sp.groups() if g), "") if sp else ""
            stack.append(("/" + path.strip("/") if path else "",
                          f"{mod.group(1)}/" if mod else "", ctrl.group(1) if ctrl else ""))
            continue
        if m := RE_CONTROLLER.match(line):  # controller :users do → 配下の to: :sym の解決先
            stack.append(("", "", m.group(1)))
            continue
        if m := RE_NESTED.match(line):
            stack.append((COLLECTION if m.group(1) == "collection" else MEMBER, "", ""))
            continue
        if m := RE_ROOT.match(line):
            add("GET", pp or "/", "root", cpfx + m.group(1), ln)
            continue
        if m := RE_VERB.match(line):
            verb, rest = m.group(1).upper(), m.group(4)
            path = m.group(2) if m.group(2) is not None else m.group(3)  # get 'x' / get :x
            tm, sm = RE_TO.search(rest), RE_TO_SYM.search(rest)
            cm = RE_CTRL_OPT.search(rest)  # 行に controller: があれば、そのブロックの既定より優先する
            ctl = cm.group(1) if cm else cname
            # アクション名: to: :show > get :show（シンボル）> パス末尾（resources/controller ブロック内の慣習）
            act = sm.group(1) if sm else (m.group(3) or path.strip("/").split("/")[-1])
            if tm:
                action = cpfx + tm.group(1)
            elif ctl:
                action = f"{cpfx}{ctl}#{act}"
            else:
                action = f"{cpfx}?#{act}"
            add(verb, f"{pp}/{path.lstrip('/')}", "", action, ln)
            if line.endswith(" do"):
                stack.append(("", "", ""))
            continue
        if m := RE_MATCH.match(line):
            via = "|".join(w.upper() for w in sym_list(m.group(2), "via") or ["ANY"])
            tm = RE_TO.search(m.group(2))
            add(via, f"{pp}/{m.group(1).lstrip('/')}", "", cpfx + (tm.group(1) if tm else ""), ln)
            continue
        if m := RE_MOUNT.match(line):
            am = re.search(r"(?:at:\s*|=>\s*)['\"]([^'\"]+)['\"]", line)
            add("ANY", f"{pp}{am.group(1) if am else ''}", "mount", m.group(1), ln)
            continue
        if m := RE_RESOURCES.match(line):
            kind, name, rest = m.groups()
            mapping = RESOURCES_MAP if kind == "resources" else RESOURCE_MAP
            # module: / controller: があってもパスは資源名のまま。実体だけ名前空間・別名に振り替える
            mod, ctl = RE_MODULE.search(rest), RE_CTRL_OPT.search(rest)
            ctrl = f"{cpfx}{mod.group(1)}/" if mod else cpfx
            cname_here = ctl.group(1) if ctl else name
            base = f"{pp}/{name}"
            for act in only_except(rest, mapping):
                verb, frag = mapping[act]
                add(verb, base + frag, f"{name}#{act}", f"{ctrl}{cname_here}#{act}", ln)
            if line.endswith(" do"):  # ネストした resources → /name/:name_id を prefix に積む
                stack.append((f"/{name}/:{singularize(name)}_id" if kind == "resources" else f"/{name}",
                              f"{mod.group(1)}/" if mod else "", cname_here))
            continue
        # その他の do ブロック / end の対応を取る（constraints・concern 等は素通し）
        if line == "end":
            if stack:
                stack.pop()
        elif re.search(r"\bdo\s*(\|[^|]*\|)?$", line):
            stack.append(("", "", ""))
    emit_routes(routes, "rails-routes.rb", "Rails routes.rb 静的パース")


# ------------------------------------------------------------------ Sinatra
RE_SINATRA = re.compile(r"^\s*(get|post|put|patch|delete|options|head)\s+['\"]([^'\"]+)['\"]", re.M)


def routes_sinatra():
    routes = []
    for f in sorted(ROOT.rglob("*.rb")):
        if any(part in SKIP_DIRS for part in f.relative_to(ROOT).parts):
            continue
        text = read(f)
        rel = f.relative_to(ROOT).as_posix()
        hits = list(RE_SINATRA.finditer(text))
        for i, m in enumerate(hits):
            end = hits[i + 1].start() if i + 1 < len(hits) else len(text)
            body = text[m.end():end]
            uri = m.group(2)
            params = sorted(set(re.findall(r":(\w+)", uri)) | set(RE_PARAMS.findall(body)))
            routes.append(route(m.group(1).upper(), uri, "", "", params,
                                f"{rel}#L{line_of(text, m.start())}"))
    emit_routes(routes, "sinatra-dsl", "Sinatra DSL 抽出")


# ------------------------------------------------------- deps（全モード共通）
RE_DEF = re.compile(r"^\s*(?:class|module)\s+([A-Z][\w:]*)", re.M)
RE_INHERIT = re.compile(r"^\s*class\s+[A-Z][\w:]*\s*<\s*([A-Z][\w:()]*)", re.M)
RE_MIXIN = re.compile(r"^\s*(?:include|extend|prepend)\s+([A-Z][\w:]*)", re.M)
RE_REQUIRE = re.compile(r"^\s*require(?:_relative)?\s+['\"]([^'\"]+)['\"]", re.M)
RE_NEW_RB = re.compile(r"\b([A-Z][\w:]*)\.new\b")


def scan_deps():
    edges = []
    ref_count = {}
    for f in sorted(ROOT.rglob("*.rb")):
        if any(part in SKIP_DIRS for part in f.relative_to(ROOT).parts):
            continue
        rel = f.relative_to(ROOT).as_posix()
        text = read(f)
        if not text:
            continue
        defines = RE_DEF.findall(text)
        inherits = [x.split("(")[0] for x in RE_INHERIT.findall(text)]  # Struct.new(...) 継承は基底名だけ
        mixins = RE_MIXIN.findall(text)
        requires = RE_REQUIRE.findall(text)
        news = RE_NEW_RB.findall(text)
        refs = sorted(set(inherits + mixins + news))
        for r in refs:
            ref_count[r] = ref_count.get(r, 0) + 1
        if defines or refs or requires:
            edges.append({
                "file": rel,
                "defines": sorted(set(defines)),
                "extends": sorted(set(inherits)),      # 継承（class Foo < Bar）
                "implements": sorted(set(mixins)),      # mixin（include/extend/prepend）
                "uses": sorted(set(requires)),          # require / require_relative
                "instantiates": sorted(set(news)),
            })
    top = sorted(ref_count.items(), key=lambda x: -x[1])[:60]
    result = {
        "scanned_dirs": ["."],
        "file_count": len(edges),
        "most_referenced": [{"symbol": s, "refs": n} for s, n in top],
        "files": edges,
    }
    (GEN / "deps.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"   deps.json: {len(edges)} files のクラス/モジュール依存エッジ（依存関係マップの種）")


def main():
    GEN.mkdir(parents=True, exist_ok=True)
    if STACK == "rails":
        routes_rails(ControllerParams())
    elif STACK == "sinatra":
        routes_sinatra()
    scan_deps()


if __name__ == "__main__":
    main()
