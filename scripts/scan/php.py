#!/usr/bin/env python3
"""PHP 系フレームワーク用アダプタ（zend / zend2 / symfony / cakephp / codeigniter / fuelphp / php）。

機械的に抽出して raw/generated/ に出力する:
  - routes.json  … URL/エンドポイント一覧＋各エンドポイントのパラメータ（FW ごとの規約・設定から推定）
  - deps.json    … クラス依存エッジ（extends/implements/use/new）。依存関係マップの種。全モード共通

モード（第2引数）:
  zend        … Zend Framework 1。`FooBarController::bazQuxAction()` → `/foo-bar/baz-qux`
  zend2       … Zend Framework 2/3（Laminas 含む）。module/*/config/module.config.php の 'route' 定義
  symfony     … #[Route]/@Route 属性・アノテーション + config/routes.yaml
  cakephp     … config/routes.php の connect/verb + src/Controller/ 規約
  codeigniter … CI4: app/Config/Routes.php、CI3: application/config/routes.php + controllers 規約
  fuelphp     … fuel/app/config/routes.php + classes/controller/ 規約（action_/get_/post_）
  php         … 素の PHP。deps.json のみ

注意（命名を信用しない原則）: ここで出すのは**規約・設定からの機械的推定**。動的ディスパッチ・
カスタムルート・誤った命名は取りこぼす。確定は ingest（LLM がコードの挙動を読む）で行う。
依存なし（標準ライブラリのみ）。使い方: python3 scripts/scan/php.py <product-root> <stack>
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(sys.argv[1]).resolve()
STACK = sys.argv[2] if len(sys.argv) > 2 else "php"
GEN = pathlib.Path("raw/generated")

# スキャン対象から外す依存・生成物（library は編集され得るので含める）
SKIP_DIRS = {".git", "node_modules", "vendor", "dist", "build", ".venv",
             "__pycache__", "caches", "caches_ux", "temp_files", "xdebug_coverage_hook"}

# リクエストパラメータ取得の代表パターン（FW 横断。取れる範囲で）
PARAM_PATTERNS = [
    re.compile(r"->getParam\s*\(\s*['\"]([^'\"]+)['\"]"),          # ZF1/2, Cake
    re.compile(r"->_getParam\s*\(\s*['\"]([^'\"]+)['\"]"),
    re.compile(r"\$_(?:GET|POST|REQUEST)\s*\[\s*['\"]([^'\"]+)['\"]"),
    re.compile(r"->getQuery\s*\(\s*['\"]([^'\"]+)['\"]"),           # ZF1, Cake
    re.compile(r"->getPost\s*\(\s*['\"]([^'\"]+)['\"]"),
    re.compile(r"->getData\s*\(\s*['\"]([^'\"]+)['\"]"),            # Cake
    re.compile(r"->query->get\s*\(\s*['\"]([^'\"]+)['\"]"),         # Symfony
    re.compile(r"->request->get\s*\(\s*['\"]([^'\"]+)['\"]"),       # Symfony
    re.compile(r"->getGet\s*\(\s*['\"]([^'\"]+)['\"]"),             # CI4
    re.compile(r"->getVar\s*\(\s*['\"]([^'\"]+)['\"]"),             # CI4
    re.compile(r"->input->(?:get|post)\s*\(\s*['\"]([^'\"]+)['\"]"),  # CI3
    re.compile(r"Input::(?:get|post|param)\s*\(\s*['\"]([^'\"]+)['\"]"),  # FuelPHP
]


def dashize(name):
    """インフレクタ相当: CamelCase → dash-lower。FooBar→foo-bar, addItem→add-item。"""
    s = re.sub(r"(?<!^)(?=[A-Z])", "-", name)
    return s.lower()


def read(f):
    try:
        return f.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def line_of(text, idx):
    return text.count("\n", 0, idx) + 1


def body_params(body):
    return sorted({p for pat in PARAM_PATTERNS for p in pat.findall(body)})


# 直前が「修飾子だけ」で private/protected に届く場合のみ非 public とみなす。
# 単に `// protected …` とコメントに書いてあるだけの public メソッドを巻き込まないため。
RE_NONPUBLIC = re.compile(r"\b(?:private|protected)\s+(?:(?:static|final|abstract)\s+)*$")


def extract_methods(text, name_re):
    """name_re にマッチする **public な** function の (name, body, start_idx) を返す。

    body は次の function までの素朴な範囲（可視性で除外しても範囲は詰めない）。
    private / protected はどのフレームワークでも URL からは呼べないので、
    ルート候補から落とす。
    """
    hits = list(re.finditer(rf"function\s+({name_re})\s*\(", text))
    res = []
    for i, m in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(text)
        if RE_NONPUBLIC.search(text[max(0, m.start() - 40):m.start()]):
            continue
        res.append((m.group(1), text[m.end():end], m.start()))
    return res


def route(method, uri, name, action, params, file):
    return {"method": method, "uri": uri, "name": name, "action": action,
            "params": params, "file": file}


def emit_routes(routes, source, note):
    result = {"source": source, "count": len(routes), "routes": routes}
    (GEN / "routes.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"   routes.json: {len(routes)} endpoints（{note}・要 ingest 検証）")


# ---------------------------------------------------------------- ZF1 (zend)
def zf1_controllers():
    """(module, controllers_root, file) を列挙。default モジュールは module=''。"""
    out = []
    default_dir = ROOT / "application" / "controllers"
    if default_dir.is_dir():
        for f in sorted(default_dir.rglob("*Controller.php")):
            out.append(("", default_dir, f))
    mod_root = ROOT / "application" / "modules"
    if mod_root.is_dir():
        for cdir in sorted(mod_root.glob("*/controllers")):
            for f in sorted(cdir.rglob("*Controller.php")):
                out.append((cdir.parent.name, cdir, f))
    return out


def routes_zend():
    """ZF1 規約: FooBarController::bazQuxAction → /foo-bar/baz-qux（index は省略可）。"""
    routes = []
    for module, croot, f in zf1_controllers():
        rel = f.relative_to(ROOT).as_posix()
        text = read(f)
        cls = re.search(r"\b(abstract\s+)?class\s+([A-Za-z0-9_]+)Controller\b", text)
        if cls and cls.group(1):
            # 抽象クラスはディスパッチ対象にならない（URL を持つのは継承した実体クラス）。
            # ponytail: 継承は解決しない。基底クラスでしか定義していないアクションは
            # 実体クラス側の URL としても出ない（誤った URL を出すよりは出さない方を採る）。
            continue
        ctrl_name = cls.group(2) if cls else f.stem.replace("Controller", "")
        parts = list(f.relative_to(croot).parts)
        parts[-1] = parts[-1][:-len("Controller.php")]
        # ZF1 のディスパッチャはサブディレクトリを **アンダースコア** で表す（既定のパス区切りが `_`）。
        # Foo/BarController.php → class Foo_BarController → /foo_bar。
        # スラッシュ区切りで到達できるのはモジュール登録されたディレクトリだけ（下の prefix が担当）。
        ctrl_path = "_".join(dashize(p) for p in parts if p)
        prefix = f"/{module}" if module else ""
        for action, body, start in extract_methods(text, r"[A-Za-z0-9_]+Action"):
            act = action[:-len("Action")]
            base = f"{prefix}/{ctrl_path}"
            uri = base if act == "index" else f"{base}/{dashize(act)}"
            routes.append(route("ANY", uri,
                                f"{ctrl_name}::{action}" + (f" [{module}]" if module else ""),
                                f"{ctrl_name}Controller::{action}",
                                body_params(body), f"{rel}#L{line_of(text, start)}"))
    emit_routes(routes, "zend1-convention", "ZF1 規約推定")


# ---------------------------------------------------------- ZF2/3 (zend2)
def routes_zend2():
    """module/*/config/module.config.php の 'route' 定義を抽出（[:param] プレースホルダ→params）。"""
    routes = []
    for f in sorted((ROOT / "module").glob("*/config/module.config.php")) if (ROOT / "module").is_dir() else []:
        rel = f.relative_to(ROOT).as_posix()
        text = read(f)
        for m in re.finditer(r"['\"]route['\"]\s*=>\s*['\"]([^'\"]+)['\"]", text):
            uri = m.group(1)
            ctx = text[m.end():m.end() + 600]  # 同じルート定義の近傍から controller/action を best-effort で拾う
            cm = re.search(r"['\"]controller['\"]\s*=>\s*([A-Za-z0-9_\\]+(?:::class)?|['\"][^'\"]+['\"])", ctx)
            am = re.search(r"['\"]action['\"]\s*=>\s*['\"](\w+)['\"]", ctx)
            ctrl = (cm.group(1).strip("'\"").replace("::class", "") if cm else "")
            action = (f"{ctrl}::{am.group(1)}Action" if cm and am else ctrl)
            params = sorted(set(re.findall(r":(\w+)", uri)))
            routes.append(route("ANY", uri, f.parent.parent.name, action, params,
                                f"{rel}#L{line_of(text, m.start())}"))
    emit_routes(routes, "zend2-module-config", "ZF2/3 設定抽出")


# ------------------------------------------------------------------ Symfony
def routes_symfony():
    """#[Route]/@Route（クラス prefix + メソッド）と config/routes.yaml を抽出。"""
    routes = []
    src = ROOT / "src"
    attr = re.compile(r"#\[\s*Route\s*\(\s*(?:path\s*:\s*)?['\"]([^'\"]+)['\"](.*?)\)\s*\]", re.S)
    anno = re.compile(r"@Route\s*\(\s*['\"]([^'\"]+)['\"]([^)]*)\)", re.S)
    decl = re.compile(r"\b(class|function)\s+([A-Za-z0-9_]+)")
    if src.is_dir():
        for f in sorted(src.rglob("*.php")):
            rel = f.relative_to(ROOT).as_posix()
            text = read(f)
            hits = [(m.start(), m.group(1), m.group(2)) for pat in (attr, anno) for m in pat.finditer(text)]
            if not hits:
                continue
            prefix, cls_name = "", f.stem
            entries = []
            for pos, path, tail in sorted(hits):
                d = decl.search(text, pos)  # Route の直後の宣言（class なら prefix、function ならエンドポイント）
                if not d:
                    continue
                if d.group(1) == "class":
                    prefix, cls_name = path.rstrip("/"), d.group(2)
                else:
                    entries.append((pos, path, tail, d.group(2)))
            for pos, path, tail, fn in entries:
                mm = re.search(r"methods\s*[:=]\s*[\[{]([^\]}]*)[\]}]", tail)
                methods = "|".join(sorted(set(re.findall(r"['\"](\w+)['\"]", mm.group(1))))) if mm else "ANY"
                uri = (prefix + path) if path.startswith("/") or not prefix else f"{prefix}/{path}"
                uri = uri if uri == "/" else uri.rstrip("/")
                fb = re.search(rf"function\s+{re.escape(fn)}\s*\(", text)
                body = text[fb.end():fb.end() + 4000] if fb else ""
                params = sorted(set(re.findall(r"\{(\w+)\}", uri)) | set(body_params(body)))
                routes.append(route(methods, uri, fn, f"{cls_name}::{fn}", params,
                                    f"{rel}#L{line_of(text, pos)}"))
    yaml = ROOT / "config" / "routes.yaml"
    if yaml.is_file():
        text = read(yaml)
        rel = yaml.relative_to(ROOT).as_posix()
        for m in re.finditer(r"^(\w[\w.]*):\s*\n\s+path:\s*(\S+)(?:\s*\n\s+controller:\s*(\S+))?", text, re.M):
            uri = m.group(2).strip("'\"")
            routes.append(route("ANY", uri, m.group(1), (m.group(3) or "").strip("'\""),
                                sorted(set(re.findall(r"\{(\w+)\}", uri))),
                                f"{rel}#L{line_of(text, m.start())}"))
    emit_routes(routes, "symfony-attributes+yaml", "Symfony 属性/設定抽出")


# ------------------------------------------------------------------ CakePHP
CAKE_LIFECYCLE = {"initialize", "beforeFilter", "afterFilter", "beforeRender", "beforeRedirect", "__construct"}


def routes_cakephp():
    """config/routes.php の connect/verb + src/Controller/ 規約（DashedRoute 相当）を抽出。"""
    routes = []
    cfg = ROOT / "config" / "routes.php"
    if cfg.is_file():
        text = read(cfg)
        rel = cfg.relative_to(ROOT).as_posix()
        for m in re.finditer(
                r"->(connect|get|post|put|patch|delete)\(\s*['\"]([^'\"]+)['\"]\s*(?:,\s*(\[[^\]]*\]|['\"][^'\"]+['\"]))?",
                text):
            verb = "ANY" if m.group(1) == "connect" else m.group(1).upper()
            target = m.group(3) or ""
            cm = re.search(r"['\"]controller['\"]\s*=>\s*['\"](\w+)['\"]", target)
            am = re.search(r"['\"]action['\"]\s*=>\s*['\"](\w+)['\"]", target)
            action = (f"{cm.group(1)}Controller::{am.group(1)}" if cm and am
                      else target.strip("'\"") if target.startswith(("'", '"')) else "")
            uri = m.group(2)
            params = sorted(set(re.findall(r"[:{](\w+)", uri)))
            routes.append(route(verb, uri, "", action, params, f"{rel}#L{line_of(text, m.start())}"))
    croot = ROOT / "src" / "Controller"
    if croot.is_dir():
        for f in sorted(croot.rglob("*Controller.php")):
            if f.stem == "AppController":
                continue
            rel = f.relative_to(ROOT).as_posix()
            text = read(f)
            cls = re.search(r"class\s+([A-Za-z0-9_]+)Controller\b", text)
            ctrl = cls.group(1) if cls else f.stem[:-len("Controller")]
            parts = [dashize(p) for p in f.relative_to(croot).parts[:-1]] + [dashize(ctrl)]
            for name, body, start in extract_methods(text, r"[a-zA-Z]\w*"):
                if name in CAKE_LIFECYCLE or name.startswith("_"):
                    continue
                if not re.search(rf"public\s+function\s+{re.escape(name)}\s*\(", text):
                    continue
                uri = "/" + "/".join(parts) + ("" if name == "index" else f"/{dashize(name)}")
                routes.append(route("ANY", uri, f"{ctrl}::{name}", f"{ctrl}Controller::{name}",
                                    body_params(body), f"{rel}#L{line_of(text, start)}"))
    emit_routes(routes, "cakephp-config+convention", "CakePHP 設定+規約推定")


# -------------------------------------------------------------- CodeIgniter
def routes_codeigniter():
    """CI4: app/Config/Routes.php、CI3: application/config/routes.php + controllers 規約。"""
    routes = []
    ci4 = ROOT / "app" / "Config" / "Routes.php"
    if ci4.is_file():
        text = read(ci4)
        rel = ci4.relative_to(ROOT).as_posix()
        for m in re.finditer(
                r"\$routes->(get|post|put|patch|delete|options|head|add|cli)\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]", text):
            verb = "ANY" if m.group(1) in ("add", "cli") else m.group(1).upper()
            uri = "/" + m.group(2).lstrip("/")
            params = sorted(set(re.findall(r"\(:(\w+)\)", uri)))  # (:num) (:segment) 等のプレースホルダ
            routes.append(route(verb, uri, "", m.group(3), params, f"{rel}#L{line_of(text, m.start())}"))
    ci3 = ROOT / "application" / "config" / "routes.php"
    if ci3.is_file():
        text = read(ci3)
        rel = ci3.relative_to(ROOT).as_posix()
        for m in re.finditer(r"\$route\[['\"]([^'\"]+)['\"]\]\s*=\s*['\"]([^'\"]+)['\"]", text):
            key = m.group(1)
            if key in ("404_override", "translate_uri_dashes"):   # ルートではない予約キー
                continue
            uri = "/" if key == "default_controller" else "/" + key.lstrip("/")
            routes.append(route("ANY", uri, "", m.group(2), [], f"{rel}#L{line_of(text, m.start())}"))
    # 規約ルーティング（CI3 は既定で有効。CI4 は auto-route 有効時のみ＝推定として出す）
    for croot in (ROOT / "application" / "controllers", ROOT / "app" / "Controllers"):
        if not croot.is_dir():
            continue
        for f in sorted(croot.rglob("*.php")):
            rel = f.relative_to(ROOT).as_posix()
            text = read(f)
            cls = re.search(r"class\s+([A-Za-z0-9_]+)\s+extends\s+\w*Controller\b", text)
            if not cls:
                continue
            ctrl = cls.group(1)
            sub = "/".join(p.lower() for p in f.relative_to(croot).parts[:-1])
            base = "/" + (f"{sub}/" if sub else "") + ctrl.lower()
            for name, body, start in extract_methods(text, r"[a-zA-Z]\w*"):
                if name.startswith("_") or name in ("initController",):
                    continue
                uri = base if name == "index" else f"{base}/{name.lower()}"
                routes.append(route("ANY", uri, f"{ctrl}::{name}", f"{ctrl}::{name}",
                                    body_params(body), f"{rel}#L{line_of(text, start)}"))
    emit_routes(routes, "codeigniter-config+convention", "CodeIgniter 設定+規約推定")


# ------------------------------------------------------------------ FuelPHP
def routes_fuelphp():
    """fuel/app/config/routes.php + classes/controller/ 規約（action_/get_/post_ 等）を抽出。"""
    routes = []
    cfg = ROOT / "fuel" / "app" / "config" / "routes.php"
    if cfg.is_file():
        text = read(cfg)
        rel = cfg.relative_to(ROOT).as_posix()
        # 行頭のキーだけを見る（array('welcome/hello', 'name' => 'hello') のようなネスト配列内の
        # 'name' => '...' オプションをルートと誤認しないため）。値は文字列 or array/[ の第1要素。
        for m in re.finditer(
                r"^\s*['\"]([^'\"]+)['\"]\s*=>\s*(?:array\s*\(\s*|\[\s*)?['\"]([^'\"]+)['\"]", text, re.M):
            uri = "/" + m.group(1).lstrip("/") if m.group(1) != "_root_" else "/"
            params = sorted(set(re.findall(r":(\w+)", uri)))
            routes.append(route("ANY", uri, "", m.group(2), params, f"{rel}#L{line_of(text, m.start())}"))
    croot = ROOT / "fuel" / "app" / "classes" / "controller"
    if croot.is_dir():
        for f in sorted(croot.rglob("*.php")):
            rel = f.relative_to(ROOT).as_posix()
            text = read(f)
            cls = re.search(r"class\s+Controller_([A-Za-z0-9_]+)", text)
            if not cls:
                continue
            base = "/" + cls.group(1).lower().replace("_", "/")
            for name, body, start in extract_methods(text, r"(?:action|get|post|put|patch|delete)_\w+"):
                verb, act = name.split("_", 1)
                verb = "ANY" if verb == "action" else verb.upper()
                uri = base if act == "index" else f"{base}/{act}"
                routes.append(route(verb, uri, f"Controller_{cls.group(1)}::{name}",
                                    f"Controller_{cls.group(1)}::{name}",
                                    body_params(body), f"{rel}#L{line_of(text, start)}"))
    emit_routes(routes, "fuelphp-config+convention", "FuelPHP 設定+規約推定")


# ------------------------------------------------------- deps（全モード共通）
RE_CLASS = re.compile(r"\b(?:class|interface|trait)\s+([A-Za-z0-9_]+)")
RE_EXTENDS = re.compile(r"\bextends\s+([A-Za-z0-9_\\]+)")
RE_IMPLEMENTS = re.compile(r"\bimplements\s+([A-Za-z0-9_\\, ]+)")
RE_USE = re.compile(r"^\s*use\s+([A-Za-z0-9_\\]+)", re.MULTILINE)
RE_NEW = re.compile(r"\bnew\s+([A-Za-z0-9_\\]+)\s*\(")


def code_dirs():
    """依存エッジを採る自社コードのルート（vendor は対象外＝依存先として参照のみ）。"""
    cands = ["application", "batch", "library", "htdocs", "tools", "app", "lib",
             "src", "module", "fuel", "system", "config"]
    return [d for d in cands if (ROOT / d).is_dir()]


def scan_deps():
    edges = []
    ref_count = {}
    roots = code_dirs()
    for d in roots:
        for f in (ROOT / d).rglob("*.php"):
            if any(part in SKIP_DIRS for part in f.relative_to(ROOT).parts):
                continue
            rel = f.relative_to(ROOT).as_posix()
            text = read(f)
            if not text:
                continue
            defines = RE_CLASS.findall(text)
            extends = RE_EXTENDS.findall(text)
            implements = [x.strip() for grp in RE_IMPLEMENTS.findall(text) for x in grp.split(",") if x.strip()]
            uses = RE_USE.findall(text)
            news = RE_NEW.findall(text)
            refs = sorted(set(extends + implements + uses + news))
            for r in refs:
                ref_count[r] = ref_count.get(r, 0) + 1
            if defines or refs:
                edges.append({
                    "file": rel,
                    "defines": sorted(set(defines)),
                    "extends": sorted(set(extends)),
                    "implements": sorted(set(implements)),
                    "uses": sorted(set(uses)),
                    "instantiates": sorted(set(news)),
                })
    top = sorted(ref_count.items(), key=lambda x: -x[1])[:60]
    result = {
        "scanned_dirs": roots,
        "file_count": len(edges),
        "most_referenced": [{"symbol": s, "refs": n} for s, n in top],
        "files": edges,
    }
    (GEN / "deps.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"   deps.json: {len(edges)} files のクラス依存エッジ（依存関係マップの種）")


ROUTE_SCANNERS = {
    "zend": routes_zend,
    "zend2": routes_zend2,
    "symfony": routes_symfony,
    "cakephp": routes_cakephp,
    "codeigniter": routes_codeigniter,
    "fuelphp": routes_fuelphp,
}


def main():
    GEN.mkdir(parents=True, exist_ok=True)
    scanner = ROUTE_SCANNERS.get(STACK)
    if scanner:
        scanner()
    scan_deps()


if __name__ == "__main__":
    main()
