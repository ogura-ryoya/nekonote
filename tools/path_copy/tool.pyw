"""いい感じにパスをコピーの画面。整える働きのオン・オフを切り替え、まとめたものを見せる。

整えるのは、裏で動く path_watch.pyw。この画面や猫の手を閉じても動き続ける。
"""
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

import neko_dialogs as dialogs
import neko_look as look
import neko_windows
import path_core as core
import path_windows as windows

EMPTY = "Ctrl+Shift+C を長押しすると、ここにたまります"
EMPTY_NOW = "Ctrl+Shift+C でコピーすると、ここに出ます"


class NowBox(ttk.Frame):
    """今コピーしているもの。貼り付く形のまま見せる。高さは変えず、多いときは中でスクロールする。"""

    def __init__(self, parent, px):
        super().__init__(parent)
        self.columnconfigure(0, weight=1)
        self.text = tk.Text(self, height=5, width=1, wrap="char", font=(look.FONT, 10), padx=px(12), pady=px(6), spacing1=px(3),
                            cursor="arrow", state="disabled", takefocus=False)
        self.text.tag_configure("line", lmargin2=px(12))  # 折り返した続きは下げて、次の行と見分ける
        self.text.tag_configure("folder", foreground=look.SUB)
        self.text.grid(row=0, column=0, sticky="ew")
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        self.bar.grid(row=0, column=1, sticky="ns")
        self.text.configure(yscrollcommand=self.bar.set)

    def fill(self, lines):
        """lines は、(文字, 目立たせるか) の一覧。"""
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", *(x for n, (text, bright) in enumerate(lines)
                                  for x in (("\n" if n else "") + text, ("line",) if bright else ("line", "folder"))))
        self.text.configure(state="disabled")


class KeptList(ttk.Frame):
    """まとめたものの一覧。行をつかんで並べ替え、右端の「×」で 1 個ずつ外す。

    「×」は、横にスクロールしても動かないように、右に並べた別の一覧（side）に置く。
    """

    def __init__(self, parent, px, remove, reorder):
        super().__init__(parent)
        self.px, self.remove, self.reorder = px, remove, reorder
        self.paths, self.rows, self.over = [], {}, None  # rows は、行からパスを引く。共通のフォルダの行と空の行はない
        self.grab = self.dragging = self.job = None
        self.wide = 0  # いちばん長い行の幅
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        style = ttk.Style(self)
        self.font = tkfont.Font(self, style.lookup("Treeview", "font"))
        style.configure("Path.Treeview", rowheight=px(28), indent=0)
        style.layout("Path.Treeview.Item", [("Treeitem.padding", {"sticky": "nswe", "children": [("Treeitem.text", {"sticky": "nswe"})]})])
        style.configure("Path.Treeview.Item", padding=(px(12), 0))
        self.tree = tree = ttk.Treeview(self, show="tree", style="Path.Treeview", selectmode="none")
        tree.column("#0", stretch=False)
        tree.tag_configure("folder", foreground=look.SUB)
        tree.tag_configure("dragging", background=look.PICKED)
        tree.grid(row=0, column=0, sticky="nsew")
        self.side = side = ttk.Treeview(self, columns=("x",), show="", style="Path.Treeview", selectmode="none")
        side.column("x", width=px(44), minwidth=px(44), stretch=False, anchor="center")
        side.grid(row=0, column=1, sticky="ns")
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self._scroll)
        self.bar.grid(row=0, column=2, sticky="ns")
        self.under = ttk.Scrollbar(self, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=self._follow, xscrollcommand=self.under.set)
        self.empty = tk.Label(tree, text=EMPTY, bg=look.DEEP, fg=look.SUB)
        self.mark = tk.Frame(tree, bg=look.MAIN, height=max(3, px(3)))  # 入る位置の線
        # 「×」に乗せたときだけ、その上に重ねて、押せることを見せる
        self.cross = tk.Label(side, text="×", bg=look.EDGE, fg=look.TEXT, cursor="hand2", highlightthickness=1,
                              highlightbackground=look.LIT)
        self.cross.bind("<ButtonRelease-1>", self._press)
        self.cross.bind("<Leave>", lambda e: self._leave())
        tree.bind("<Motion>", self._move)
        tree.bind("<Leave>", lambda e: self._leave())
        tree.bind("<MouseWheel>", lambda e: self._leave(), add="+")
        tree.bind("<Shift-MouseWheel>", self._sideways)
        tree.bind("<Configure>", lambda e: self._fit())
        tree.bind("<ButtonPress-1>", self._grab)
        tree.bind("<B1-Motion>", self._drag)
        tree.bind("<ButtonRelease-1>", self._drop)
        side.bind("<Motion>", self._move_side)
        side.bind("<Leave>", self._out)
        for w in (side, self.cross):
            w.bind("<MouseWheel>", self._wheel)
        self.bind("<Destroy>", lambda e: self._stop())
        look.tip(tree, self._tip)
        self.fill([])

    def fill(self, paths):
        new = core.without(paths, self.paths)
        at = self.tree.yview()[0]
        self._leave()
        self._stop()
        self.paths, self.rows = paths, {}
        self.tree.delete(*self.tree.get_children())
        self.side.delete(*self.side.get_children())
        self.wide = 0
        for text, path in core.lines(paths):
            row = self.tree.insert("", "end", text=text, tags=() if path else ("folder",))
            self.side.insert("", "end", iid=row, values=("×",) if path else ())
            self.wide = max(self.wide, self.font.measure(text))
            if path:
                self.rows[row] = path
        if paths:
            self.empty.place_forget()
        else:
            self.empty.place(relx=.5, rely=.5, anchor="center")
        self._fit()
        self.tree.update_idletasks()
        self.tree.yview_moveto(at)
        if new:  # 足したものを見せる。途中のまとまりに入ることもある
            self.tree.see(next(row for row, path in self.rows.items() if path == new[-1]))

    # ---- スクロール
    def _fit(self):
        """横のスクロールは、はみ出すときだけ出す。"""
        need, room = self.wide + self.px(28), self.tree.winfo_width()
        self.tree.column("#0", width=max(need, room), minwidth=max(need, room))
        if need > room > 1:
            self.under.grid(row=1, column=0, sticky="ew")
        else:
            self.under.grid_remove()

    def _follow(self, first, last):
        self.bar.set(first, last)
        self.side.yview_moveto(first)

    def _scroll(self, *args):
        self._leave()
        self.tree.yview(*args)

    def _wheel(self, event):
        self._leave()
        self.tree.event_generate("<MouseWheel>", delta=event.delta)
        return "break"

    def _sideways(self, event):
        self._leave()
        self.tree.xview_moveto(self.tree.xview()[0] - event.delta / 120 * self.px(80) / self.tree.column("#0", "width"))
        return "break"

    # ---- マウスを乗せたとき
    def _move(self, event):
        row = self.tree.identify_row(event.y)
        if row != self.over:
            self.over = row
            self.tree.configure(cursor="hand2" if self._spots(row) else "")
            self.tree.event_generate("<<Tip>>")

    def _move_side(self, event):
        row = self.side.identify_row(event.y)
        box = row in self.rows and self.side.bbox(row, "x")
        if box:
            x, y, w, h = box
            size = min(w, h) - self.px(4)
            self.cross.row = row
            self.cross.place(x=x + (w - size) // 2, y=y + (h - size) // 2, width=size, height=size)
        else:
            self.cross.place_forget()

    def _out(self, event):
        if self.winfo_containing(event.x_root, event.y_root) is not self.cross:
            self._leave()

    def _leave(self):
        self.over = None
        self.cross.place_forget()

    def _press(self, event):
        if 0 <= event.x < self.cross.winfo_width() and 0 <= event.y < self.cross.winfo_height():
            self.remove(self.rows[self.cross.row])

    def _tip(self):
        """長くて途中で切れていても読めるように、フルパスを出す。"""
        if self.grab or not self.over or not self.tree.exists(self.over) or not (box := self.tree.bbox(self.over)):
            return None
        path = self.rows.get(self.over)
        text = core.shown(path) if path else self.tree.item(self.over, "text")
        return (text, (0, box[1], self.tree.winfo_width(), box[3])) if text else None

    # ---- 並べ替え
    def _spots(self, row):
        """row をつかんだときの (パス, まとまりごとか, 動く行の一覧, 入れる場所の行番号の一覧)。動かせなければ None。"""
        rows = self.tree.get_children()
        if not row or not self.tree.item(row, "text"):
            return None
        path = self.rows.get(row) or self.rows[rows[rows.index(row) + 1]]
        at = {self.rows[r]: n for n, r in enumerate(rows) if r in self.rows}
        groups = core.groups(self.paths)
        group = next(g for g in groups if path in g)
        whole = row not in self.rows or len(group) == 1
        if whole:
            heads = {n + 1 for n, r in enumerate(rows) if r not in self.rows and self.tree.item(r, "text")}
            tops = [at[g[0]] - (at[g[0]] in heads) for g in groups]  # 共通のフォルダの行があれば、そこから
            spots, moving = tops + [len(rows)], rows[tops[groups.index(group)]:at[group[-1]] + 1]
        else:
            spots, moving = [at[p] for p in group] + [at[group[-1]] + 1], (row,)
        return (path, whole, moving, spots) if len(spots) > 2 else None

    def _grab(self, event):
        self.grab = event.y, self._spots(self.tree.identify_row(event.y))
        for row in self.grab[1][2] if self.grab[1] else ():
            self.tree.item(row, tags=(*self.tree.item(row, "tags"), "dragging"))
        self.tree.event_generate("<<Tip>>")  # 説明が出ていたら消す

    def _drag(self, event):
        if not self.grab or not self.grab[1]:
            return
        if not self.dragging:
            if abs(event.y - self.grab[0]) < self.px(5):
                return
        self.dragging = [event.y, 0]
        self._point()
        if not self.job:
            self.job = self.after(60, self._edge)

    def _point(self):
        """入る位置をいちばん近いところに決めて、線を出す。"""
        high, spots = self.px(28), self.grab[1][3]
        top = round(self.tree.yview()[0] * len(self.tree.get_children()))
        to = min(range(len(spots)), key=lambda n: abs((spots[n] - top) * high - self.dragging[0]))
        self.dragging[1] = to
        thick = self.mark.winfo_reqheight()
        y = (spots[to] - top) * high - thick // 2
        self.mark.place(x=0, y=max(0, min(y, self.tree.winfo_height() - thick)), relwidth=1)

    def _edge(self):
        """上や下の端まで動かしたら、その先へスクロールする。"""
        y, edge = self.dragging[0], self.px(14)
        step = -1 if y < edge else 1 if y > self.tree.winfo_height() - edge else 0
        if step:
            self.tree.yview_scroll(step, "units")
            self._point()
        self.job = self.after(60, self._edge)

    def _drop(self, event):
        grab, dragging = self.grab, self.dragging
        self._stop()
        if dragging:
            path, whole = grab[1][:2]
            new = core.moved(self.paths, path, dragging[1], whole)
            if new != [p for g in core.groups(self.paths) for p in g]:
                self.reorder(new)

    def _stop(self):
        if self.job:
            self.after_cancel(self.job)
        grab, self.grab, self.dragging, self.job = self.grab, None, None, None
        if self.mark.winfo_exists():
            for row in grab[1][2] if grab and grab[1] else ():
                self.tree.item(row, tags=[t for t in self.tree.item(row, "tags") if t != "dragging"])
            self.mark.place_forget()


class Tool(ttk.Frame):
    def __init__(self, parent, data):
        self.zoom = max(1.0, parent.winfo_fpixels("1i") / 96)
        super().__init__(parent, padding=self.px(24))
        self.job = None
        self.tries = 0  # 動き出すのを待つ残りの回数
        self.on = tk.BooleanVar(self, windows.registered())

        self.top = line = ttk.Frame(self)
        line.pack(fill="x")
        frame = look.seg(line)
        frame.pack(side="left")
        self.switch = ttk.Checkbutton(frame, text="Ctrl+Shift+C を整える", style="Chip.TCheckbutton", variable=self.on,
                                      image=look.icon(self, "copy"), compound="left", command=self.change)
        self.switch.pack()
        self.state_label = ttk.Label(line)
        self.state_label.pack(side="left", padx=self.px(14))
        self.note = ttk.Label(self, foreground=look.WARN, wraplength=self.px(560), justify="left")
        tk.Frame(self, bg=look.LINE, height=1).pack(fill="x", pady=self.px(14))

        self.now_label = ttk.Label(self)
        self.now_label.pack(anchor="w", pady=(0, self.px(8)))
        self.now_box = NowBox(self, self.px)
        self.now_box.pack(fill="x")
        self.now = None

        line = ttk.Frame(self)
        line.pack(fill="x", pady=(self.px(14), self.px(8)))
        self.count = ttk.Label(line)
        self.count.pack(side="left")
        self.told = ttk.Label(line, foreground=look.INFO)
        self.told.pack(side="left", padx=self.px(14))
        self.tell_job = None
        self.clear_button = look.button(line, "delete", "まとめたものを、すべて外す", self.clear, text="空にする")
        self.clear_button.pack(side="right")
        self.copy_button = look.button(line, "copy", "まとめたものを、全部コピーする", self.copy, text="コピー")
        self.copy_button.pack(side="right", padx=self.px(8))
        self.sort_button = look.button(line, "undo", "手で並べ替えたものを、名前順に戻す", self.sort, text="名前順に戻す")
        self.sort_button.pack(side="right")
        self.list = KeptList(self, self.px, lambda path: self.ask(windows.REMOVE, path),
                             lambda paths: self.ask(windows.ORDER, "\n".join(paths)))
        self.list.pack(fill="both", expand=True)
        self.show_kept([])
        self.show_now([])

        if self.on.get():  # 止まっていたり、フォルダを移したりしていたら、ここで直す
            self.turn_on()
        self.look_again()

    def px(self, n):
        return round(n * self.zoom)

    def change(self):
        if self.on.get():
            self.turn_on()
        else:
            self.turn_off()
        self.show()

    def turn_on(self):
        try:
            windows.register(neko_windows.python_path())
        except OSError:
            self.on.set(False)
            self.after_idle(lambda: dialogs.showerror(
                "オンにできません", "[P10] 自動で始める登録ができませんでした。パソコンの設定で止められている可能性があります。", parent=self))
            return
        windows.stop_old()  # 新しくしたあとは、開くだけで入れ替わるようにする
        self.tries = 10

    def turn_off(self):
        self.tries = 0
        windows.stop()
        try:
            windows.unregister()
        except OSError:
            self.on.set(True)
            dialogs.showerror("オフにできません", "[P20] 自動で始める登録を消せませんでした。今は止めましたが、次のサインインでまた動きます。", parent=self)

    # ---- まとめたもの
    def ask(self, kind, text=""):
        done = windows.ask(kind, text)
        if not done:
            dialogs.showerror("できませんでした", "[P40] 裏のプログラムから返事がないか、ほかのソフトがコピーの途中です。少し待って、もう一度やってください。", parent=self)
        self.look_kept()
        self.tell("コピーしました" if done and self.list.paths else "")

    def tell(self, text):
        """個数の横に、少しの間だけ出す。"""
        if self.tell_job:
            self.after_cancel(self.tell_job)
        self.told.configure(text=text)
        self.tell_job = self.after(2000, lambda: self.told.configure(text="")) if text else None

    def copy(self):
        self.ask(windows.COPY)

    def clear(self):
        self.ask(windows.CLEAR)

    def sort(self):
        self.ask(windows.ORDER, "\n".join(core.by_name(self.list.paths)))

    def look_kept(self):
        if self.list.grab:  # つかんでいる間は、行を作り直さない
            return
        running = windows.running()
        kept, now = (windows.kept(), windows.placed()) if running else ([], [])
        if kept is not None and kept != self.list.paths:
            self.show_kept(kept)
        if now is not None:
            self.show_now(now)

    def show_now(self, now):
        same = bool(now) and now == self.list.paths  # 下の一覧と同じものを、2 回並べない
        if self.now == (now, same):
            return
        self.now = now, same
        count = ""
        if now == windows.OTHER:
            lines = [("ほかのものをコピーしています", False)]
        elif same:
            lines = [(f"まとめたもの　{len(now)} 個", True)]
        elif now:
            count, lines = f"　{len(now)} 個", [(text, bool(path)) for text, path in core.lines(now)]
        else:
            lines = [(EMPTY_NOW, False)]
        self.now_label.configure(text="今コピーしているもの" + count)
        self.now_box.fill(lines)

    def show_kept(self, kept):
        self.list.fill(kept)
        self.count.configure(text=f"まとめたもの　{len(kept)} 個")
        for button in (self.copy_button, self.clear_button):
            button.state(["!disabled" if kept else "disabled"])
        self.sort_button.state(["!disabled" if kept != core.by_name(kept) else "disabled"])

    def look_again(self):
        """動いているかを、ときどき見直す。"""
        if self.tries:
            self.tries -= 1
            if windows.running():
                self.tries = 0
            elif self.tries % 3 == 0:  # 前のものが終わりかけだと始まらないので、間を空けてやり直す
                try:
                    windows.start(neko_windows.python_path())
                except OSError:
                    self.tries = 0
        self.show()
        self.look_kept()
        self.job = self.after(300, self.look_again)

    def show(self):
        on, running, note = self.on.get(), windows.running(), ""
        if on and windows.blocked():
            note = "⚠ Windows の設定で、サインインしたときに自動で始まらないようになっています。"
        if on and running:
            text, color = "● 動いています", look.INFO
        elif on and self.tries:
            text, color = "始めています…", look.SUB
        elif on:
            text, color = "⚠ [P30] 動いていません", look.BAD
            note = "オフにしてから、もう一度オンにしてください。"
        else:
            text, color = "止まっています", look.SUB
        self.state_label.configure(text=text, foreground=color)
        self.note.configure(text=note)
        if note:  # 普段は場所を取らない
            self.note.pack(anchor="w", pady=(self.px(8), 0), after=self.top)
        else:
            self.note.pack_forget()

    def close(self):
        for job in (self.job, self.tell_job):
            if job:
                self.after_cancel(job)
        self.destroy()
        return True
