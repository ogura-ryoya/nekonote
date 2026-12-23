"""猫の手：効率化ツールをまとめた窓。ダブルクリックで起動する。

tools フォルダの中に、tool.json の入ったフォルダを置くと、左の一覧にアイコンが自動で並ぶ。名前は、マウスを乗せると出る。
選んだツールの画面は右に出る。切り替えても、入力した内容や動いている処理はそのまま残る。
"""
import gc
import os
import sys
import tkinter as tk
from tkinter import ttk

import neko_core as core
import neko_dialogs as dialogs
import neko_look as look
import neko_windows as windows

VERSION = "2.0"
SETTINGS = "*"  # 「猫の手の設定」の画面を表す印


def enable_high_dpi():
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (ImportError, AttributeError, OSError):
        pass


def tidy(root):
    """使い終わった画面の部品を、画面側だけで片付ける。

    Python 任せにすると、裏で動く部分が片付けを始めて、画面とお互いに待ち続けることがある。
    """
    gc.disable()
    gc.collect()
    root.after(10000, tidy, root)


class App(tk.Tk):
    SIDE, SUB, HOVER = look.DEEP, look.SUB, look.RAISED

    def __init__(self, tools=None, broken=()):
        enable_high_dpi()
        windows.name_process()
        super().__init__()
        tidy(self)
        self.zoom = max(1.0, self.winfo_fpixels("1i") / 96)
        self.title(windows.NAME)
        self.option_add("*Font", ("Yu Gothic UI", 10))
        look.apply(self)
        try:
            self.iconbitmap(default=windows.ICON)
        except tk.TclError:
            pass
        if tools is None:
            tools, broken = core.find_tools()
        self.tools, self.pages, self.buttons = {t["id"]: t for t in tools}, {}, {}
        self.now, self.telling = None, False
        self.protocol("WM_DELETE_WINDOW", self.close)

        self.side = side = tk.Frame(self, bg=self.SIDE, width=self.px(48), padx=self.px(8), pady=self.px(12))
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Frame(self, bg=look.LINE, width=1).pack(side="left", fill="y")
        self.main = ttk.Frame(self)
        self.main.pack(side="left", fill="both", expand=True)
        self.tip = tk.Label(self, bg=look.EDGE, fg=look.TEXT, padx=self.px(8), pady=self.px(4), justify="left",
                            font=("Yu Gothic UI", 9), wraplength=self.px(320))

        self.paw = self._paw(24)
        tk.Label(side, image=self.paw, bg=self.SIDE).pack(pady=(self.px(2), self.px(14)))
        for tool in tools:
            self._button(side, tool["id"], tool["name"], tool["icon"], tool["description"]).pack(fill="x", pady=(0, self.px(4)))
        self._button(side, SETTINGS, "猫の手の設定", "settings").pack(side="bottom", fill="x")
        if broken:
            bad = tk.Label(side, image=look.picture(self, "warn", look.BAD), bg=self.SIDE)
            bad.pack(side="bottom", pady=self.px(8))
            bad.bind("<Enter>", lambda e: self._tell(bad, f"読み込めないツール：{'、'.join(broken)}"))
            bad.bind("<Leave>", lambda e: self.tip.place_forget())
        self._place()
        self.update_idletasks()
        windows.name_window(int(self.wm_frame(), 16))
        look.dark_title(self)
        last = core.last_tool()
        self.show(last if last in self.tools or last == SETTINGS else next(iter(self.tools), SETTINGS))

    def _place(self):
        """前に閉じたときの大きさと位置で開く。初めてなら、タスクバーを除いた範囲の真ん中に開く。"""
        areas = windows.work_areas() or [(0, 0, self.winfo_screenwidth(), self.winfo_screenheight() - self.px(48))]
        size, least, frame = (self.px(1185), self.px(720)), (self.px(640), self.px(580)), windows.frame_size()
        box, big = core.last_window(self.zoom)
        if box:
            box = [*box[:2], max(box[2], least[0]), max(box[3], least[1])]
        x, y, w, h = core.place_window(areas, size, frame, box)
        self.minsize(min(least[0], w), min(least[1], h))
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.box = [x, y, w, h]  # 最大化していないときの位置
        if big:
            self.state("zoomed")
        self.bind("<Configure>", lambda e: e.widget is self and self.after_idle(self._moved))

    def _moved(self):
        if self.state() == "normal":
            size, x, y = self.geometry().split("+", 2)
            self.box = [int(x), int(y), *map(int, size.split("x"))]

    def px(self, n):
        return round(n * self.zoom)

    def _paw(self, size):
        """肉球の絵。"""
        n = self.px(size)
        pads = ((.5, .67, .25, .21), (.17, .43, .10, .13), (.38, .22, .10, .14), (.62, .22, .10, .14), (.83, .43, .10, .13))

        def pixel(x, y):  # 縁をなめらかにするため、1 点を 9 か所に分けて数える
            spots = [(x + i / 3, y + j / 3) for i in (-1, 0, 1) for j in (-1, 0, 1)]
            hit = sum(any((u / n - a) ** 2 / c ** 2 + (v / n - b) ** 2 / d ** 2 <= 1 for a, b, c, d in pads) for u, v in spots)
            return look.MAIN, hit / 9

        return look.image(self, n, n, pixel)

    def _button(self, parent, key, text, icon, description=""):
        b = tk.Button(parent, command=lambda: self.show(key), relief="flat", borderwidth=0, bg=self.SIDE,
                      activebackground=self.HOVER, height=self.px(32), cursor="hand2")
        b.icon = icon

        def enter(event):
            if key != self.now:
                b.configure(bg=self.HOVER)
            self._edge(b, True)
            self._tell(b, "\n".join([text] + [description] * bool(description)))

        def leave(event):
            if self._left(event):
                self.tip.place_forget()
                self._edge(b, False)
                self._paint(key)

        b.bind("<Enter>", enter)
        b.bind("<Leave>", leave)
        self.buttons[key] = b
        return b

    @staticmethod
    def _left(event):
        """マウスが本当にボタンの外へ出たか。重ねた縁の上に来ただけでも <Leave> は届く。"""
        return not (0 <= event.x < event.widget.winfo_width() and 0 <= event.y < event.widget.winfo_height())

    def _edge(self, button, on):
        """マウスを乗せたボタンに縁を付ける。Windows の tk.Button は縁の色を変えられないので、細い線を重ねる。"""
        if not hasattr(button, "lines"):
            button.lines = [tk.Frame(button, bg=look.LIT) for _ in range(4)]
        for n, line in enumerate(button.lines):
            if on:
                line.place(relx=n == 3, rely=n == 2, anchor=("nw", "nw", "sw", "ne")[n], **(
                    {"relwidth": 1, "height": 1} if n in (0, 2) else {"relheight": 1, "width": 1}))
            else:
                line.place_forget()

    def _paint(self, key):
        on = key == self.now
        b, color = self.buttons[key], look.MAIN if on else look.TEXT
        b.configure(bg=look.TINT if on else self.SIDE, image=look.picture(self, b.icon, color))

    def _tell(self, button, text):
        self.tip.configure(text=text)
        self.tip.place(x=self.side.winfo_width() + self.px(6), y=button.winfo_rooty() - self.winfo_rooty())
        self.tip.lift()

    # ---- 切り替え
    def show(self, key):
        """右側を切り替える。初めてのツールは、ここで読み込む。"""
        self.tip.place_forget()
        for page in self.pages.values():
            page.pack_forget()
        self.now = key
        for k in self.buttons:
            self._paint(k)
        if key not in self.pages:
            self.pages[key] = self._settings() if key == SETTINGS else self._open(self.tools[key])
        self.pages[key].pack(fill="both", expand=True)
        core.remember_tool(key)

    def _open(self, tool):
        """ツールの画面を作る。失敗したら、その場所にだけエラーを出し、ほかのツールは使えるままにする。"""
        before = set(self.main.winfo_children())
        try:
            page = core.load_tool(tool)(self.main, core.tool_data(tool))
            self._restore(tool["id"], page)
            return page
        except Exception as e:
            for w in set(self.main.winfo_children()) - before:  # 作りかけの画面を片付ける
                w.destroy()
            why = str(e) if hasattr(e, "code") else f"想定外のエラーです。（{type(e).__name__}）"
        page = ttk.Frame(self.main, padding=self.px(24))
        ttk.Label(page, text=f"「{tool['name']}」を開けません", font=("Yu Gothic UI", 12, "bold")).pack(anchor="w")
        ttk.Label(page, text="⚠ " + why, foreground=look.BAD, wraplength=self.px(700)).pack(anchor="w", pady=self.px(10))

        def again():
            self.pages.pop(tool["id"]).destroy()
            self.show(tool["id"])

        ttk.Button(page, text="もう一度開く", command=again).pack(anchor="w")
        return page

    @staticmethod
    def _restore(key, page):
        """前に開いていた画面に戻す。戻せなくても、最初の画面で使えるので、そのままにする。"""
        view = core.last_view(key)
        if view is not None and hasattr(page, "restore"):
            try:
                page.restore(view)
            except Exception:
                pass

    def working_tools(self):
        """処理中のツールの名前。"""
        return [self.tools[k]["name"] for k, p in self.pages.items() if getattr(p, "working", False)]

    def close_tools(self):
        """開いているツールをすべて片付ける。どれかが閉じるのをやめたら False。"""
        for key in [k for k in self.pages if k != SETTINGS]:
            page = self.pages[key]
            if getattr(page, "working", False):  # 確認が出るときは、どのツールのことかわかるように見せる
                self.show(key)
            view = page.remember() if hasattr(page, "remember") else None  # 閉じると調べられなくなるので、先に聞く
            close = getattr(page, "close", None)
            if close and close() is False:
                return False
            if view is not None:
                core.remember_view(key, view)
            if page.winfo_exists():
                page.destroy()
            del self.pages[key]
        return True

    def close(self):
        if self.close_tools():
            core.remember_window({"box": self.box, "max": self.state() == "zoomed", "zoom": self.zoom})
            self.destroy()
        elif self.now not in self.pages:
            self.show(self.now)

    def report_callback_exception(self, kind, value, trace):
        """想定外のエラーでも、静かに止まらず知らせる。続けて起きても、知らせるのは 1 つずつにする。"""
        if self.telling:
            return
        self.telling = True
        try:
            dialogs.showerror("想定外のエラー", f"操作を最後まで行えませんでした。\n（{kind.__name__}）", parent=self)
        finally:
            self.telling = False

    # ---- 猫の手の設定
    def _settings(self):
        page = ttk.Frame(self.main, padding=self.px(24))
        page.columnconfigure(0, weight=1)
        title = ("Yu Gothic UI", 11, "bold")
        self.where = tk.StringVar(value=core.data_dir())
        ttk.Label(page, text="各ツールの設定を保存する場所", font=title).grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Entry(page, textvariable=self.where, state="readonly").grid(row=1, column=0, sticky="ew", pady=self.px(8))
        look.button(page, "open", "エクスプローラーで開く", self.open_folder).grid(row=1, column=1, padx=(self.px(8), 0))
        look.button(page, "edit", "保存する場所を変える", self.change_folder).grid(row=1, column=2, padx=(self.px(6), 0))
        ttk.Label(page, text=f"バージョン {VERSION}", foreground=look.SUB).grid(row=2, column=0, sticky="w", pady=(self.px(16), 0))
        return page

    def open_folder(self):
        try:
            os.makedirs(self.where.get(), exist_ok=True)
            os.startfile(self.where.get())
        except OSError:
            dialogs.showerror("開けません", "フォルダを開けません。", parent=self)

    def change_folder(self):
        if names := self.working_tools():
            dialogs.showinfo("処理中です", f"「{'、'.join(names)}」の処理が終わってから、もう一度押してください。", parent=self)
            return
        new = dialogs.askdirectory(parent=self)
        if not new or not self.close_tools():  # 開いたままだと、前の場所に保存し続けてしまう
            return
        try:
            core.move_data(new, list(self.tools))
        except OSError:
            dialogs.showerror("変えられません", "そのフォルダには保存できません。", parent=self)
            return
        self.where.set(core.data_dir())
        dialogs.showinfo("保存場所を変えました", "今の設定は、新しい場所にコピーしました。元の場所にも残っています。", parent=self)


def main():
    lock = windows.only_one(core.HOME)
    if lock is None:  # 2 つ開くと、設定を上書きし合ってしまう
        windows.bring_front()
        return 0
    App().mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
