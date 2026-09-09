#!/usr/bin/env python3
"""ruby アダプタの最小セルフチェック: python3 scripts/scan/test_ruby.py"""
import json
import pathlib
import sys
import tempfile

sys.argv = ["ruby.py", "."]
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import ruby  # noqa: E402

M = {"index": ("GET", ""), "show": ("GET", "/:id"), "create": ("POST", "")}

assert ruby.only_except("", M) == ["index", "show", "create"]
assert ruby.only_except(", only: %i[index show]", M) == ["index", "show"]
assert ruby.only_except(", only: [:show]", M) == ["show"]
assert ruby.only_except(", only: :show", M) == ["show"]
assert ruby.only_except(", except: %i[create]", M) == ["index", "show"]
# 空配列で落ちない（元バグ: group が "" → findall(None) で TypeError）
assert ruby.only_except(", only: []", M) == []
assert ruby.only_except(", only: %i[]", M) == []
assert ruby.only_except(", except: []", M) == ["index", "show", "create"]
# via: も同じヘルパ。空配列/未指定は ANY
assert ruby.sym_list("via: %i[get post]", "via") == ["get", "post"]
assert ruby.sym_list("as: :foo", "via") is None
assert ruby.sym_list("via: []", "via") == []


# ---- routes.rb の静的パース（collection/member・to: :sym・module: 名前空間）----
ROUTES = """Rails.application.routes.draw do
  resources :apps do
    collection do
      get 'make'
    end
    member do
      get 'publish'
    end
    resources :pages, only: [:index]
  end
  scope module: :system do
    resources :plans, only: [:index]
  end
  scope path: 'v1', module: :api do
    get 'ping', to: :ping, controller: :health
  end
  namespace :admin, module: :system do
    resources :flags, only: [:index]
  end
  controller :sessions do
    get 'login', to: :new
  end
  scope '/legacy' do
    get 'old', to: 'legacy#old'
  end
  scope path: 'do-it' do
    get 'run', to: 'jobs#run'
  end
end
"""


def parse(text):
    """routes_rails を一時ディレクトリの routes.rb に対して走らせ、(uri, action) を返す。"""
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "config").mkdir()
    (d / "config" / "routes.rb").write_text(text, encoding="utf-8")
    (d / "raw" / "generated").mkdir(parents=True)
    ruby.ROOT, ruby.GEN = d, d / "raw" / "generated"
    ruby.routes_rails(ruby.ControllerParams())
    got = json.loads((ruby.GEN / "routes.json").read_text(encoding="utf-8"))["routes"]
    return {(r["method"], r["uri"]): r["action"] for r in got}


got = parse(ROUTES)
# collection は親の :xxx_id を挿入しない / member は :id にする
assert got[("GET", "/apps/make")] == "apps#make", got
assert ("GET", "/apps/:app_id/make") not in got, got
assert got[("GET", "/apps/:id/publish")] == "apps#publish", got
# ネストした resources は親 ID を持つ（従来どおり）
assert got[("GET", "/apps/:app_id/pages")] == "pages#index", got
# scope module: / namespace ..., module: のコントローラ名前空間
assert got[("GET", "/plans")] == "system/plans#index", got
assert got[("GET", "/admin/flags")] == "system/flags#index", got
# to: :sym と controller: :sym
assert got[("GET", "/v1/ping")] == "api/health#ping", got
assert got[("GET", "/login")] == "sessions#new", got
# 従来の scope 'path' と to: 'ctrl#action'
assert got[("GET", "/legacy/old")] == "legacy#old", got
# do はブロック開始としてだけ解釈する（値に含まれる "do" に食いつかない）
assert got[("GET", "/do-it/run")] == "jobs#run", got

# ---- 折り返された resources 宣言 / %w 形式の only:・except: ----
WRAPPED = """Rails.application.routes.draw do
  resources :a, only: %w[index show]
  resources :b, except: %w[destroy]
  resources :c,
            only: [:index] do
    collection do
      get 'search'
    end
  end
end
"""

got = parse(WRAPPED)


def under(prefix):
    return {(m, u) for m, u in got if u == prefix or u.startswith(prefix + "/")}


assert under("/a") == {("GET", "/a"), ("GET", "/a/:id")}, under("/a")          # only: %w[index show]
assert ("DELETE", "/b/:id") not in got and len(under("/b")) == 6, under("/b")  # except: %w[destroy]
# 折り返した resources でも only: が効き、ブロックの入れ子（collection）も保たれる
assert under("/c") == {("GET", "/c"), ("GET", "/c/search")}, under("/c")
assert got[("GET", "/c/search")] == "c#search", got
assert ("GET", "/search") not in got, got   # 親のパスを落とさない


# ---- collection 内にネストした resources / resources 行の module:・controller: ----
NESTED = """Rails.application.routes.draw do
  resources :apps, only: [:index] do
    collection do
      resources :make, module: :apps, except: [:show, :update]
    end
  end
  resources :top, module: :system, controller: :home, only: [:index] do
    collection do
      resources :reviews, only: [:index]
    end
  end
  resources :settings, only: [] do
    member do
      put '/mfa', to: :update_mfa
    end
    collection do
      put '/user', to: :update_user
    end
  end
end
"""

got = parse(NESTED)
assert got[("GET", "/apps/make")] == "apps/make#index", got            # collection 内の resources に親 ID を挿さない
assert got[("GET", "/apps/make/:id/edit")] == "apps/make#edit", got
assert got[("GET", "/top")] == "system/home#index", got          # resources 行の module: / controller:
assert got[("GET", "/top/reviews")] == "system/reviews#index", got
assert got[("PUT", "/settings/:id/mfa")] == "settings#update_mfa", got
assert got[("PUT", "/settings/user")] == "settings#update_user", got
assert not [u for _, u in got if ":app_id" in u or ":top_id" in u], got
print("ok")
