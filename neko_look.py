"""画面の色と部品の見た目（ダーク）。どのツールからも使える。

apply(窓) を最初に 1 回呼ぶと、ttk の部品と文字の欄がすべてこの見た目になる。
選んで色を付けるボタンは style="Chip.TCheckbutton"（1 つだけ選ぶなら "Chip.TRadiobutton"）、
いちばん押してほしいボタンは style="Go.TButton" にする。選ぶボタンは seg() の枠に並べる。
アイコンは icon()、アイコンのボタンは button()、マウスを乗せたときの名前は tip() で付ける。
"""
import base64
import struct
import tkinter as tk
import zlib
from tkinter import ttk

FONT = "Yu Gothic UI"
DEEP, BACK, RAISED, EDGE, LINE = "#2b2e35", "#343840", "#40454f", "#4f5561", "#4a4f5a"  # 後ろから手前へ
TEXT, SUB, OFF = "#eceef2", "#bcc1cb", "#a0a6b2"
MAIN, ON_MAIN, TINT = "#f0a3b5", "#3a1a23", "#523f49"  # 目立たせる色、その上の文字、選んでいるものの背景
BAD, BAD_BACK = "#ffb09b", "#5c3d37"  # エラー。目立たせる色と紛れないよう、文には「⚠」も付ける
WARN, WARN_BACK = "#f3d49c", "#544a36"
INFO = "#a3dac3"
OLD, OLD_BACK, NEW, NEW_BACK = "#ffd0d3", "#74434a", "#c2f0d0", "#3a6148"  # 変更前と変更後
OLD_LINE, NEW_LINE = "#4e383e", "#31463b"  # 変わる行の背景
OLD_PART, NEW_PART = "#a04a56", "#3a7752"  # その中で、実際に変わる文字の背景
SET_LINE = "#434a59"  # 設定した行の背景
LIT = "#8b91a0"  # マウスを乗せたボタンの縁。押せるものは、すべてこの縁と手の形のカーソルで知らせる
PICKED = "#704c5b"  # なぞって選んだ文字の背景

# アイコンの名前と、Windows のアイコン用の文字の番号
ICONS = {
    "add": 0xE710, "app": 0xE7B8, "auto": 0xE794, "back": 0xE72B, "close": 0xE711, "copy": 0xE8C8, "delete": 0xE74D,
    "down": 0xE70D, "edit": 0xE70F, "export": 0xE898, "eye": 0xE7B3, "file": 0xE8A5, "folder": 0xE8B7,
    "import": 0xE896, "keep": 0xE738, "list": 0xE9D5, "movedown": 0xE74B, "moveup": 0xE74A, "next": 0xE76C, "ok": 0xE73E,
    "open": 0xE838, "place": 0xE819, "play": 0xE768, "prev": 0xE76B, "right": 0xE72A, "search": 0xE721, "all": 0xE8B3,
    "settings": 0xE713, "tune": 0xE9E9, "two": 0xE89A, "undo": 0xE7A7, "up": 0xE70E, "warn": 0xE7BA,
}


def rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def image(root, width, height, pixel, wide=0, tall=0):
    """pixel(x, y) が返す (色, 濃さ 0〜1) で絵を作る。wide、tall を渡すと、真ん中の列と行を繰り返してその大きさに広げる。"""
    lines = []
    for y in range(height):
        line = []
        for x in range(width):
            color, alpha = pixel(x + .5, y + .5)
            line.append(bytes((*(rgb(color) if isinstance(color, str) else map(round, color)), round(255 * max(0, min(1, alpha))))))
        line[width // 2:width // 2] = [line[width // 2]] * (wide - width)
        lines.append(b"\0" + b"".join(line))
    lines[height // 2:height // 2] = [lines[height // 2]] * (tall - height)
    return _photo(root, max(width, wide), max(height, tall), b"".join(lines))


def _photo(root, width, height, rows):
    """1 行ごとに先頭へ 0 を付けた、赤・緑・青・濃さの並びから絵を作る。"""
    def part(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    data = (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + part(b"IDAT", zlib.compress(rows)) + part(b"IEND", b""))
    return tk.PhotoImage(master=root, data=base64.b64encode(data))


def mix(a, b, r):
    r = max(0, min(1, r))
    return tuple(x + (y - x) * r for x, y in zip(rgb(a), rgb(b)))


def rounded(width, height, radius, fill, edge=None, thick=1):
    """角の丸い四角の pixel。"""
    def pixel(x, y):
        dx = max(abs(x - width / 2) - width / 2 + radius, 0)
        dy = max(abs(y - height / 2) - height / 2 + radius, 0)
        inside = radius - (dx * dx + dy * dy) ** .5  # 縁までの距離
        if not dx and not dy or radius == 0:
            inside = min(width / 2 - abs(x - width / 2), height / 2 - abs(y - height / 2))
        elif not dx or not dy:
            inside = radius - max(dx, dy)
        return (mix(edge, fill, inside - thick + .5) if edge else fill), inside + .5
    return pixel


def near(x, y, line):
    """点から線 (x1, y1, x2, y2) までの距離。"""
    x1, y1, x2, y2 = line
    r = max(0, min(1, ((x - x1) * (x2 - x1) + (y - y1) * (y2 - y1)) / ((x2 - x1) ** 2 + (y2 - y1) ** 2)))
    return ((x - x1 - r * (x2 - x1)) ** 2 + (y - y1 - r * (y2 - y1)) ** 2) ** .5


def check(n, kind):
    """n×n のチェックの pixel。kind は on、off、part（一部だけ）。"""
    lines = {"on": ((.24, .52, .43, .71), (.43, .71, .78, .31)), "part": ((.27, .5, .73, .5),), "off": ()}[kind]
    lines = [tuple(v * n for v in s) for s in lines]
    base = rounded(n, n, n * .22, MAIN if lines else DEEP, None if lines else OFF)

    def pixel(x, y):
        color, alpha = base(x, y)
        if lines:
            color = mix(ON_MAIN, MAIN, min(near(x, y, s) for s in lines) - n * .065 + .5)
        return color, alpha
    return pixel


def shape(root, name, size=16):
    """アイコンの形を (大きさ, 濃さの並び) で返す。使えなければ None。"""
    import neko_windows
    zoom = max(1.0, root.winfo_fpixels("1i") / 96)
    found = neko_windows.glyph(ICONS.get(name, ICONS["app"]), round(size * zoom))
    return found and (found[0], found[2])


def picture(widget, name, color, size=16):
    """1 色のアイコンの絵。同じものは使い回す。使えなければ空の文字。"""
    root = widget.nametowidget(".")
    apply(root)
    key = name, color, size
    if key not in root.neko_icons:
        form, line = shape(root, name, size), bytes(rgb(color))
        root.neko_icons[key] = _photo(root, form[0], form[0], b"".join(
            b"\0" + b"".join(line + form[1][i:i + 1] for i in range(y * form[0], (y + 1) * form[0]))
            for y in range(form[0]))) if form else ""
    return root.neko_icons[key]


def icon(widget, name, size=16, on=None):
    """ttk の部品の image に渡すアイコン。押せないとき、選んでいるとき、マウスが乗ったときで色が変わる。"""
    base = picture(widget, name, on or SUB, size)
    if not base or on:
        return base
    return (base, "disabled", picture(widget, name, EDGE, size), "selected", picture(widget, name, MAIN, size),
            "active", picture(widget, name, TEXT, size))


def button(parent, name, about, command, text="", **options):
    """アイコンのボタン。about はマウスを乗せると出る名前。text を渡すと、アイコンの右に文字も出す。"""
    art = icon(parent, name)
    look = {"text": text or ("" if art else about), "image": art, "compound": "left" if text or not art else "image"}
    b = ttk.Button(parent, command=command, style="Icon.TButton", **look, **options)
    return tip(b, about)


def rule(parent, side="left", gap=8):
    """横に並べた操作の間に入れる、薄い縦の線。"""
    zoom = max(1.0, parent.winfo_fpixels("1i") / 96)
    line = tk.Frame(parent, bg=EDGE, width=max(1, round(zoom)), height=round(18 * zoom))
    line.pack(side=side, padx=round(gap * zoom))
    return line


def seg(parent, **options):
    """選ぶボタンを並べる枠。"""
    zoom = max(1.0, parent.winfo_fpixels("1i") / 96)
    return ttk.Frame(parent, style="Seg.TFrame", padding=round(2 * zoom), **options)


def tip(widget, text):
    """マウスを乗せて少し待つと、text を近くに出す。

    1 つの部品の中で場所ごとに変えるときは、text に (文字, (x, y, 幅, 高さ)) か None を返す関数を渡し、
    場所が変わるたびに widget に <<Tip>> を送る。
    """
    job = []

    def show():
        job.clear()
        found = text() if callable(text) else (text, (0, 0, widget.winfo_width(), widget.winfo_height()))
        if not found:
            return
        words, (left, up, across, down) = found
        top = widget.winfo_toplevel()
        label = getattr(top, "neko_tip", None)
        if label is None:
            label = top.neko_tip = tk.Label(top, bg=EDGE, fg=TEXT, font=(FONT, 9), justify="left", padx=8, pady=4)
        label.configure(text=words, wraplength=min(420, top.winfo_width() - 40))
        wide, tall = label.winfo_reqwidth(), label.winfo_reqheight()
        x = widget.winfo_rootx() - top.winfo_rootx() + left + (across - wide) // 2
        y = widget.winfo_rooty() - top.winfo_rooty() + up + down + 6
        if y + tall > top.winfo_height():
            y -= down + tall + 12
        label.place(x=max(4, min(x, top.winfo_width() - wide - 4)), y=y)
        label.lift()

    def hide(event=None):
        if job:
            widget.after_cancel(job.pop())
        try:
            label = getattr(widget.winfo_toplevel(), "neko_tip", None)
            if label:
                label.place_forget()
        except tk.TclError:  # 窓ごと閉じている
            pass

    def wait(event):
        hide()
        job.append(widget.after(450, show))

    for name in ("<Enter>", "<<Tip>>"):
        widget.bind(name, wait, add="+")
    for name in ("<Leave>", "<ButtonPress>", "<Destroy>"):
        widget.bind(name, hide, add="+")
    return widget


def dark_title(window):
    """窓の上の帯も暗くする。"""
    import neko_windows
    window.update_idletasks()
    neko_windows.dark_title(int(window.wm_frame(), 16), DEEP, TEXT)


def apply(widget):
    """widget のある画面全体に、この見た目を付ける。何度呼んでもよい。"""
    root = widget.nametowidget(".")
    if hasattr(root, "neko_images"):
        return
    root.neko_images, root.neko_icons = [], {}  # 絵は、持っておかないと消えてしまう
    zoom = max(1.0, root.winfo_fpixels("1i") / 96)

    def px(n):
        return max(1, round(n * zoom))

    def art(width, height, pixel, wide=0, tall=0, under=BACK):
        """部品の絵。透明なところがあると描くのが遅いので、後ろの色で埋める。"""
        def solid(x, y):
            color, alpha = pixel(x, y)
            alpha = max(0, min(1, alpha))
            return tuple(b + (c - b) * alpha for b, c in zip(rgb(under), rgb(color) if isinstance(color, str) else color)), 1

        img = image(root, width, height, solid, wide, tall)
        root.neko_images.append(img)
        return img

    def box(radius, fill, edge=None, height=0, under=BACK):
        r = px(radius)
        size = 2 * r + 2
        return art(size, size, rounded(size, size, r, fill, edge), px(160), px(height or 44), under)  # 小さい絵は、広げて描くのが遅い

    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=BACK, foreground=TEXT, font=(FONT, 10), fieldbackground=RAISED, bordercolor=LINE,
                    lightcolor=BACK, darkcolor=BACK, troughcolor=BACK, focuscolor=MAIN, insertcolor=TEXT,
                    selectbackground=PICKED, selectforeground=TEXT, borderwidth=0, relief="flat")
    style.map(".", foreground=[("disabled", OFF)], background=[])

    def part(name, normal, *states, radius=6, **options):
        style.element_create(name, "image", normal, *states, border=px(radius), width=2 * px(radius) + 2, height=2 * px(radius) + 2, padding=0, sticky="nswe", **options)

    # ボタン
    part("Neko.button", box(6, RAISED, EDGE), ("disabled", box(6, BACK, LINE)), ("pressed", box(6, DEEP, LIT)),
         ("active", box(6, EDGE, LIT)), ("focus", box(6, RAISED, MAIN)))
    part("Neko.go", box(6, MAIN), ("disabled", box(6, BACK, LINE)), ("pressed", box(6, "#d98da0")),
         ("active", box(6, "#f7b6c5", TEXT)), ("focus", box(6, MAIN, TEXT)))
    for name, element in (("TButton", "Neko.button"), ("Go.TButton", "Neko.go")):
        style.layout(name, [(element, {"sticky": "nswe", "children": [
            ("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})]})])
        style.configure(name, padding=(px(12), px(5)), anchor="center", width=0)
    style.configure("Go.TButton", foreground=ON_MAIN, font=(FONT, 10, "bold"), padding=(px(18), px(5)), space=px(6))
    style.map("Go.TButton", foreground=[("disabled", OFF)])

    # アイコンのボタン：ふだんは枠を出さず、マウスを乗せると浮かぶ
    part("Neko.icon", box(6, BACK), ("disabled", box(6, BACK)), ("pressed", box(6, DEEP, LIT)), ("selected active", box(6, TINT, LIT)),
         ("active", box(6, EDGE, LIT)), ("selected", box(6, TINT)), ("focus", box(6, BACK, MAIN)))
    for name, kind in (("Icon.TButton", "Button"), ("Icon.TCheckbutton", "Checkbutton")):
        style.layout(name, [("Neko.icon", {"sticky": "nswe", "children": [
            (kind + ".padding", {"sticky": "nswe", "children": [(kind + ".label", {"sticky": "nswe"})]})]})])
        style.configure(name, padding=px(6), foreground=SUB, anchor="center", width=0, space=px(6))
        style.map(name, foreground=[("disabled", EDGE), ("selected", MAIN), ("active", TEXT)])

    # 選ぶと色が付くボタンと、それを並べる枠
    part("Neko.seg", box(8, DEEP), radius=8)
    style.layout("Seg.TFrame", [("Neko.seg", {"sticky": "nswe"})])
    part("Neko.chip", box(6, DEEP, None, 28, DEEP), ("disabled", box(6, DEEP, None, 28, DEEP)),
         ("selected active", box(6, TINT, LIT, 28, DEEP)), ("active", box(6, RAISED, LIT, 28, DEEP)), ("selected focus", box(6, TINT, MAIN, 28, DEEP)), ("selected", box(6, TINT, None, 28, DEEP)),
         ("focus", box(6, DEEP, MAIN, 28, DEEP)))
    for kind in ("Checkbutton", "Radiobutton"):
        name = "Chip.T" + kind
        style.layout(name, [("Neko.chip", {"sticky": "nswe", "children": [
            (kind + ".padding", {"sticky": "nswe", "children": [(kind + ".label", {"sticky": "nswe"})]})]})])
        style.configure(name, padding=(px(10), px(3)), foreground=SUB, anchor="center", space=px(5))
        style.map(name, foreground=[("disabled", OFF), ("selected", MAIN), ("active", TEXT)])

    # 画面を切り替えるボタン。枠に入れず、間を空けて並べる
    part("Neko.page", box(6, BACK), ("selected active", box(6, TINT, LIT)), ("active", box(6, RAISED, LIT)),
         ("selected focus", box(6, TINT, MAIN)), ("selected", box(6, TINT)), ("focus", box(6, BACK, MAIN)))
    style.layout("Page.TRadiobutton", [("Neko.page", {"sticky": "nswe", "children": [
        ("Radiobutton.padding", {"sticky": "nswe", "children": [("Radiobutton.label", {"sticky": "nswe"})]})]})])
    style.configure("Page.TRadiobutton", padding=(px(12), px(6)), foreground=SUB, anchor="center", space=px(6))
    style.map("Page.TRadiobutton", foreground=[("disabled", OFF), ("selected", MAIN), ("active", TEXT)])

    # ふつうのチェック
    n = px(16)

    def mark(kind):
        inner = check(n, kind)
        return art(n + px(7), n, lambda x, y: inner(x, y) if x < n else (BACK, 0))

    style.element_create("Neko.check", "image", mark("off"), ("selected", mark("on")), sticky="")
    style.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
        ("Neko.check", {"side": "left", "sticky": ""}), ("Checkbutton.label", {"side": "left", "sticky": "nswe"})]})])
    style.configure("TCheckbutton", padding=(px(2), px(3)))
    style.map("TCheckbutton", foreground=[("disabled", OFF), ("focus", MAIN)], background=[])

    # 入力欄と選択欄
    part("Neko.field", box(6, RAISED, EDGE), ("readonly focus", box(6, RAISED, MAIN)), ("readonly", box(6, RAISED, EDGE)),
         ("focus", box(6, DEEP, MAIN)))
    part("Neko.choice", box(6, RAISED, EDGE), ("disabled", box(6, BACK, LINE)), ("active", box(6, EDGE, LIT)), ("focus", box(6, RAISED, MAIN)))
    w, h = px(20), px(6)
    arrow = [(px(3), 1, px(3) + h - 2, h - 1), (px(3) + h - 2, h - 1, px(3) + 2 * (h - 2), 1)]
    down = image(root, w, h, lambda x, y: (SUB, zoom * .8 + .5 - min(near(x, y, s) for s in arrow)))  # 欄の上に重ねるので透明にする
    root.neko_images.append(down)
    style.element_create("Neko.down", "image", down, sticky="")
    style.layout("TEntry", [("Neko.field", {"sticky": "nswe", "children": [
        ("Entry.padding", {"sticky": "nswe", "children": [("Entry.textarea", {"sticky": "nswe"})]})]})])
    style.layout("TCombobox", [("Neko.choice", {"sticky": "nswe", "children": [
        ("Neko.down", {"side": "right", "sticky": ""}),
        ("Combobox.padding", {"sticky": "nswe", "children": [("Combobox.textarea", {"sticky": "nswe"})]})]})])
    style.configure("TEntry", padding=(px(8), px(5)))
    style.configure("TCombobox", padding=(px(8), px(5)))
    style.map("TEntry", foreground=[("readonly", TEXT)], fieldbackground=[])
    style.map("TCombobox", selectbackground=[("active", EDGE), ("readonly", RAISED)], selectforeground=[("readonly", TEXT)], fieldbackground=[],
              foreground=[("disabled", OFF)])

    # タブ：選んでいるものは下に線を引く
    def tab(color):
        w, h, line = px(120), px(28), px(2)
        return art(w, h, lambda x, y: (color or BACK, 1 if color and y > h - line else 0))

    style.element_create("Neko.tab", "image", tab(None), ("selected", tab(MAIN)), ("active", tab(EDGE)),
                         border=(px(2), px(2), px(2), px(4)), width=px(8), height=px(12), padding=0, sticky="nswe")
    style.layout("TNotebook.Tab", [("Neko.tab", {"sticky": "nswe", "children": [
        ("Notebook.padding", {"sticky": "nswe", "children": [("Notebook.label", {"sticky": ""})]})]})])
    style.layout("TNotebook", [("Notebook.client", {"sticky": "nswe"})])
    style.configure("TNotebook", tabmargins=(px(4), 0, 0, 0), bordercolor=BACK, padding=0)
    style.configure("TNotebook.Tab", padding=(px(9), px(6)), foreground=SUB, space=px(6))
    style.map("TNotebook.Tab", foreground=[("selected", TEXT), ("active", TEXT)], padding=[], expand=[], background=[],
              lightcolor=[], bordercolor=[])

    # スクロールの棒：動かせないときは見えない
    t, gap, long = px(10), px(2), px(600)

    def thumb(color):
        inner = rounded(t - 2 * gap, t - 2 * gap, (t - 2 * gap) / 2, color)
        return lambda x, y: inner(x - gap, y - gap) if gap < x < t - gap and gap < y < t - gap else (color, 0)

    for way, size, least in (("Vertical", {"tall": long}, {"height": px(40)}), ("Horizontal", {"wide": long}, {"width": px(40)})):
        name = f"Neko.{way}.Scrollbar.thumb"
        rest, off, down, over = (art(t, t, thumb(c), **size) for c in ("#666c79", BACK, SUB, "#838997"))
        style.element_create(name, "image", rest, ("disabled", off), ("pressed", down), ("active", over),
                             border=t // 2 - 1, padding=0, sticky="nswe", **least)
        style.configure(way + ".TScrollbar", troughcolor=BACK, bordercolor=BACK, background=BACK)
        style.layout(way + ".TScrollbar", [(way + ".Scrollbar.trough", {"sticky": "nswe", "children": [
            (name, {"expand": "1", "sticky": "nswe"})]})])

    # 一覧と進み具合
    style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    style.configure("Treeview", background=DEEP, fieldbackground=DEEP, foreground=TEXT, borderwidth=0)
    style.map("Treeview", background=[("selected", TINT)], foreground=[("selected", TEXT)])
    style.configure("Heading", background=RAISED, foreground=SUB, padding=(px(6), px(4)), relief="flat", borderwidth=0)
    style.map("Heading", background=[("active", EDGE)], relief=[])
    for way in ("Horizontal", "Vertical"):
        style.configure(way + ".TProgressbar", background=MAIN, troughcolor=RAISED, bordercolor=RAISED, lightcolor=MAIN,
                        darkcolor=MAIN, thickness=px(6))

    # 押せるものに乗せたら、カーソルを手の形にする
    def over(event, on):
        w = event.widget
        if isinstance(w, ttk.Widget):
            on = on and not w.instate(["disabled"])
            w.configure(cursor="hand2" if on else "")
            if isinstance(w, ttk.Combobox):
                w.state(["active" if on else "!active"])

    for name in ("TButton", "TCheckbutton", "TRadiobutton", "TCombobox"):
        root.bind_class(name, "<Enter>", lambda e: over(e, True), add="+")
        root.bind_class(name, "<Leave>", lambda e: over(e, False), add="+")
    root.bind_class("TNotebook", "<Motion>", lambda e: e.widget.configure(cursor="hand2" if e.widget.identify(e.x, e.y) else ""), add="+")

    # ttk ではない部品
    root.configure(bg=BACK)
    for key, value in {
        "*Toplevel.background": BACK, "*Text.background": DEEP, "*Text.foreground": TEXT, "*Text.insertBackground": TEXT,
        "*Text.selectBackground": PICKED, "*Text.selectForeground": TEXT, "*Text.inactiveSelectBackground": PICKED,
        "*Text.highlightThickness": 0, "*Text.borderWidth": 0, "*TCombobox*Listbox.background": RAISED,
        "*TCombobox*Listbox.foreground": TEXT, "*TCombobox*Listbox.selectBackground": TINT, "*TCombobox*Listbox.selectForeground": MAIN,
        "*TCombobox*Listbox.borderWidth": 0, "*TCombobox*Listbox.highlightThickness": 0, "*TCombobox*Listbox.font": (FONT, 10),
    }.items():
        root.option_add(key, value)
