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


def only_except(rest, mapping):
    """only:/except: を反映したアクション名リストを返す。"""
    acts = list(mapping)
    m = re.search(r"only:\s*(?:%i\[([^\]]*)\]|\[([^\]]*)\]|:(\w+))", rest)
    if m:
        syms = re.findall(r"\w+", m.group(1) or m.group(2) or m.group(3))
        return [a for a in acts if a in syms]
    m = re.search(r"except:\s*(?:%i\[([^\]]*)\]|\[([^\]]*)\]|:(\w+))", rest)
    if m:
        syms = re.findall(r"\w+", m.group(1) or m.group(2) or m.group(3))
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


RE_VERB = re.compile(r"^(get|post|put|patch|delete)\s+['\"]([^'\"]+)['\"](.*)$")
RE_TO = re.compile(r"(?:to:\s*|=>\s*)['\"]([\w/]+#\w+)['\"]")
RE_ROOT = re.compile(r"^root\s+(?:to:\s*)?['\"]([\w/]+#\w+)['\"]")
RE_MATCH = re.compile(r"^match\s+['\"]([^'\"]+)['\"](.*)$")
RE_MOUNT = re.compile(r"^mount\s+([\w:]+)")
RE_RESOURCES = re.compile(r"^(resources|resource)\s+:(\w+)(.*)$")
RE_NS = re.compile(r"^namespace\s+[:'\"](\w+)['\"]?\s+do\b")
RE_SCOPE = re.compile(r"^scope\s+['\"]([^'\"]+)['\"].*\bdo\b")


def routes_rails(cp):
    """config/routes.rb を静的パース。namespace/scope/ネストした resources の prefix を追跡する。"""
    routes = []
    rfile = ROOT / "config" / "routes.rb"
    if not rfile.is_file():
        emit_routes(routes, "rails-routes.rb", "Rails routes.rb 静的パース")
        return
    text = read(rfile)
    rel = rfile.relative_to(ROOT).as_posix()
    stack = []  # (path_prefix or "", ctrl_prefix or "") — do/end ブロックごとに積む

    def prefixes():
        return ("".join(p for p, _ in stack), "".join(c for _, c in stack))

    def add(method, uri, name, action, ln, extra_params=()):
        pparams, pfile = cp.lookup(action)
        params = sorted(set(re.findall(r":(\w+)", uri)) | set(pparams) | set(extra_params))
        routes.append(route(method, uri or "/", name, action, params,
                            pfile or f"{rel}#L{ln}"))

    for ln, raw in enumerate(text.splitlines(), 1):
        line = strip_comment(raw).strip()
        if not line:
            continue
        pp, cpfx = prefixes()
        if m := RE_NS.match(line):
            stack.append((f"/{m.group(1)}", f"{m.group(1)}/"))
            continue
        if m := RE_SCOPE.match(line):
            stack.append(("/" + m.group(1).strip("/"), ""))
            continue
        if m := RE_ROOT.match(line):
            add("GET", pp or "/", "root", cpfx + m.group(1), ln)
            continue
        if m := RE_VERB.match(line):
            verb, path, rest = m.group(1).upper(), m.group(2), m.group(3)
            tm = RE_TO.search(rest)
            action = cpfx + tm.group(1) if tm else cpfx + f"?#{path.strip('/').split('/')[-1]}"
            add(verb, f"{pp}/{path.lstrip('/')}", "", action, ln)
            if line.endswith(" do"):
                stack.append(("", ""))
            continue
        if m := RE_MATCH.match(line):
            vm = re.search(r"via:\s*(?:%i\[([^\]]*)\]|\[([^\]]*)\]|:(\w+))", m.group(2))
            via = "|".join(w.upper() for w in re.findall(r"\w+", (vm.group(1) or vm.group(2) or vm.group(3)))) if vm else "ANY"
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
            base = f"{pp}/{name}"
            for act in only_except(rest, mapping):
                verb, frag = mapping[act]
                add(verb, base + frag, f"{name}#{act}", f"{cpfx}{name}#{act}", ln)
            if line.endswith(" do"):  # ネストした resources → /name/:name_id を prefix に積む
                stack.append((f"/{name}/:{singularize(name)}_id" if kind == "resources" else f"/{name}", ""))
            continue
        # その他の do ブロック / end の対応を取る（constraints・concern 等は素通し）
        if line == "end":
            if stack:
                stack.pop()
        elif re.search(r"\bdo\s*(\|[^|]*\|)?$", line):
            stack.append(("", ""))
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
