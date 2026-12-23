"""猫の手の処理：ツールを探す、読み込む、設定の保存場所を決める。"""
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(HERE, "tools")
# 設定の保存場所。ツール本体とは別にして、入れ替えても消えないようにする
HOME = os.environ.get("NEKONOTE_HOME") or os.path.join(os.path.expanduser("~"), "猫の手")
POINTER = "保存場所.json"
STATE = "画面.json"


def find_tools(folder=TOOLS):
    """(ツールの一覧, 読み込めなかったフォルダ名の一覧) を返す。"""
    found, broken = [], []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
        path = os.path.join(folder, name)
        if not os.path.isfile(os.path.join(path, "tool.json")):
            continue
        try:
            with open(os.path.join(path, "tool.json"), encoding="utf-8-sig") as f:
                info = json.load(f)
            tool = {"id": name, "folder": path, "name": str(info["name"]), "description": str(info["description"]),
                    "order": int(info.get("order", 100)), "icon": str(info.get("icon", "app")), "entry": os.path.join(path, info.get("entry", "tool.pyw"))}
            if not re.fullmatch(r"\w+", name) or not os.path.isfile(tool["entry"]):
                raise ValueError
            found.append(tool)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            broken.append(name)
    return sorted(found, key=lambda t: (t["order"], t["name"])), broken


def load_tool(tool):
    """ツールの画面（entry の中の Tool）を読み込んで返す。"""
    if tool["folder"] not in sys.path:
        sys.path.append(tool["folder"])
    name = "nekonote_tool_" + tool["id"]
    if name not in sys.modules:
        loader = importlib.machinery.SourceFileLoader(name, tool["entry"])
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
        sys.modules[name] = module
        try:
            loader.exec_module(module)
        except BaseException:
            del sys.modules[name]
            raise
    return sys.modules[name].Tool


def _read(path, key):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)[key]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write(home, name, data):
    os.makedirs(home, exist_ok=True)
    with open(os.path.join(home, name), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


def data_dir(home=None):
    """設定を保存するフォルダ。変えていなければ home そのもの。"""
    home = home or HOME
    return _read(os.path.join(home, POINTER), "folder") or home


def tool_data(tool, home=None):
    """そのツールの設定を保存するフォルダ。なければ作る。"""
    path = os.path.join(data_dir(home), tool["id"])
    os.makedirs(path, exist_ok=True)
    return path


def move_data(new, ids, home=None):
    """保存場所を変える。今の設定は新しい場所にコピーし、元の場所にも残す。"""
    home = home or HOME
    old, new = data_dir(home), os.path.normpath(new)
    for name in ids:
        src, dst = os.path.join(old, name), os.path.join(new, name)
        if os.path.isdir(src) and not os.path.exists(dst):
            shutil.copytree(src, dst)
    _write(home, POINTER, {"folder": new})


def last_tool(home=None):
    """最後に使っていたツール。わからなければ None。"""
    return _read(os.path.join(home or HOME, STATE), "last")


def _remember(key, value, home):
    """画面の様子を覚える。ほかに覚えていることは残す。"""
    home = home or HOME
    try:
        try:
            with open(os.path.join(home, STATE), encoding="utf-8") as f:
                state = json.load(f)
        except (FileNotFoundError, ValueError):
            state = {}
        _write(home, STATE, {**(state if isinstance(state, dict) else {}), key: value})
    except OSError:  # 覚えられなくても、使う分には困らない
        pass


def remember_tool(name, home=None):
    _remember("last", name, home)


def remember_view(name, view, home=None):
    """そのツールで開いていた画面を覚える。view の中身は、ツールが決める。"""
    views = _read(os.path.join(home or HOME, STATE), "views")
    _remember("views", {**(views if isinstance(views, dict) else {}), name: view}, home)


def last_view(name, home=None):
    """そのツールで前に開いていた画面。わからなければ None。"""
    views = _read(os.path.join(home or HOME, STATE), "views")
    return views.get(name) if isinstance(views, dict) else None


def remember_window(window, home=None):
    """window は {"box": [左, 上, 幅, 高さ], "max": 最大化しているか, "zoom": 拡大率}。"""
    _remember("window", window, home)


def last_window(zoom, home=None):
    """前に閉じたときの (box, 最大化していたか)。なければ (None, False)。画面の拡大率が変わったら、大きさは使わない。"""
    w = _read(os.path.join(home or HOME, STATE), "window")
    try:
        box = [int(n) for n in w["box"]]
        return (box if len(box) == 4 and w["zoom"] == zoom else None), bool(w["max"])
    except (KeyError, TypeError, ValueError):
        return None, False


def place_window(areas, size, frame, box=None):
    """窓を開く (左, 上, 幅, 高さ) を決める。幅と高さに、窓の枠は含まない。

    areas は、タスクバーを除いた画面の範囲 (左, 上, 右, 下) の一覧で、最初がメインの画面。
    frame は、枠の分の (幅, 高さ, 見えない縁の太さ)。box は前に閉じたときの位置で、画面の外なら使わない。
    """
    def shared(a):
        x, y, w, h = box
        return max(0, min(a[2], x + w) - max(a[0], x)) * max(0, min(a[3], y + h) - max(a[1], y))

    more_w, more_h, edge = frame
    area = max(areas, key=shared) if box else areas[0]
    if box and not shared(area):
        area, box = areas[0], None
    left, top, right, bottom = area[0] - edge, area[1], area[2] + edge, area[3] + edge
    w, h = box[2:] if box else size
    w, h = min(w, right - left - more_w), min(h, bottom - top - more_h)
    x, y = box[:2] if box else ((left + right - w - more_w) // 2, (top + bottom - h - more_h) // 2)
    return max(left, min(x, right - w - more_w)), max(top, min(y, bottom - h - more_h)), w, h


def place_over(areas, owner, size, frame):
    """owner（左, 上, 幅, 高さ）の真ん中に重ねる (左, 上, 幅, 高さ) を決める。画面からはみ出す分は寄せる。"""
    x = owner[0] + (owner[2] - size[0] - frame[0]) // 2
    y = owner[1] + (owner[3] - size[1] - frame[1]) // 2
    return place_window(areas, size, frame, (x, y, *size)) if areas else (max(0, x), max(0, y), *size)
