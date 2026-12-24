"""あとから開く窓を、元の窓の真ん中に出す。どのツールからも使える。

小さな窓は open_over、ファイルやフォルダを選ぶ窓は ask…、知らせる窓は showerror・showinfo・askokcancel を使う。
"""
import tkinter as tk
from tkinter import filedialog, ttk

import neko_core as core
import neko_look as look
import neko_windows as windows


def open_over(window, parent, size=None):
    """withdraw で隠しておいた window を、parent の窓の真ん中に出す。size がなければ、中身に合わせる。"""
    window.update_idletasks()
    size = size or (window.winfo_reqwidth(), window.winfo_reqheight())
    frame = windows.frame_size()
    areas = windows.work_areas()
    over = _owner(parent)
    if areas and not parent.winfo_toplevel().winfo_viewable():  # 元の窓が見えていなければ、画面の真ん中に出す
        left, top, right, bottom = areas[0]
        over = left, top, right - left, bottom - top
    x, y, w, h = core.place_over(areas, over, size, frame)
    window.geometry(f"{w}x{h}+{x}+{y}")
    look.dark_title(window)
    window.deiconify()
    window.wait_visibility()


def _owner(parent):
    return windows.window_box(int(parent.winfo_toplevel().wm_frame(), 16))


def _ask(fn, options):
    parent = options["parent"]
    zoom = max(1.0, parent.winfo_fpixels("1i") / 96)

    def place(size):
        """小さすぎるときは広げる。ここでの大きさは、枠も含む。"""
        size = max(size[0], round(900 * zoom)), max(size[1], round(580 * zoom))
        return core.place_over(windows.work_areas(), _box, size, (0, 0, windows.frame_size()[2]))

    _box = _owner(parent)
    with windows.move_dialog(place):
        return fn(**options)


def askopenfilename(**options):
    return _ask(filedialog.askopenfilename, options)


def asksaveasfilename(**options):
    return _ask(filedialog.asksaveasfilename, options)


def askdirectory(**options):
    return _ask(filedialog.askdirectory, options)


def showerror(title, message, parent=None):
    _message(title, message, parent, look.BAD, ("閉じる",))


def showinfo(title, message, parent=None, more=None):
    _message(title, message, parent, look.INFO, ("閉じる",), more)


def askokcancel(title, message, parent=None, more=None):
    """「OK」なら True。more(入れ物) が返す部品を、文の下に置く。"""
    return _message(title, message, parent, look.WARN, ("OK", "キャンセル"), more)


def _message(title, message, parent, color, buttons, more=None):
    """文を見せて、閉じるまで待つ。最初のボタンを押したら True。"""
    root = (parent or tk._default_root).winfo_toplevel()
    look.apply(root)
    zoom = max(1.0, root.winfo_fpixels("1i") / 96)

    def px(n):
        return round(n * zoom)

    window, answer = tk.Toplevel(root), []
    window.withdraw()
    window.title(title)
    window.resizable(False, False)
    shown = bool(root.winfo_viewable())  # 隠れている窓に付けると、一緒に隠れてしまう
    if shown:
        window.transient(root)
    body = ttk.Frame(window, padding=px(20))
    body.pack(fill="both", expand=True)
    body.columnconfigure(1, weight=1)  # 下に幅の広い部品を置いても、印と文を離さない
    size = px(28)
    ring = look.rounded(size, size, size / 2, look.BACK, color, px(2))
    stick, dot = (.5 * size, .27 * size, .5 * size, .56 * size), (.5 * size, .73 * size, .5 * size + .1, .73 * size)
    if color == look.INFO:  # i の形にする
        stick, dot = (.5 * size, .46 * size, .5 * size, .74 * size), (.5 * size, .28 * size, .5 * size + .1, .28 * size)

    def pixel(x, y):
        back, alpha = ring(x, y)
        ink = px(1.6) + .1 - min(look.near(x, y, stick), look.near(x, y, dot))
        return (look.rgb(color) if ink > .5 else back), alpha

    window.mark = look.image(root, size, size, pixel)
    ttk.Label(body, image=window.mark).grid(row=0, column=0, sticky="n", padx=(0, px(14)))
    ttk.Label(body, text=message, wraplength=px(440), justify="left").grid(row=0, column=1, sticky="w")
    if more:
        more(body).grid(row=1, column=0, columnspan=2, sticky="w", pady=(px(14), 0))
    line = ttk.Frame(body)
    line.grid(row=2, column=0, columnspan=2, sticky="e", pady=(px(20), 0))

    def done(value):
        answer.append(value)
        if shown:
            root.attributes("-disabled", False)  # 先に戻さないと、別の窓が手前に出てしまう
        window.destroy()

    first = ttk.Button(line, text=buttons[0], style="Go.TButton", command=lambda: done(True))
    first.pack(side="left")
    for text in buttons[1:]:
        ttk.Button(line, text=text, command=lambda: done(False)).pack(side="left", padx=(px(8), 0))
    window.protocol("WM_DELETE_WINDOW", lambda: done(False))
    window.bind("<Escape>", lambda e: done(False))
    window.bind("<Return>", lambda e: e.widget.invoke() if isinstance(e.widget, ttk.Button) else done(True))
    before = root.grab_current()
    open_over(window, root)
    window.grab_set()
    if shown:
        root.attributes("-disabled", True)
    first.focus_set()
    if color != look.INFO:
        root.bell()
    try:
        window.wait_window()
    finally:
        if shown and root.winfo_exists():
            root.attributes("-disabled", False)
    if before and before.winfo_exists():
        before.grab_set()
    return bool(answer and answer[0])
