"""「作るもの」と「出力先」の部品。作るものを選ぶ表と、1 個ずつの出力先の一覧。

数が多くても軽いように、部品を並べずに 1 枚の絵として描く。
"""
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

import ear_core as core
import ear_view
import neko_look as look


def block(canvas, x1, y1, x2, y2, r, fill, outline=""):
    """角の丸い四角を描く。"""
    points = (x1 + r, y1, x1 + r, y1, x2 - r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y1 + r, x2, y2 - r, x2, y2 - r, x2, y2,
              x2 - r, y2, x2 - r, y2, x1 + r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y2 - r, x1, y1 + r, x1, y1 + r, x1, y1)
    return canvas.create_polygon(points, smooth=True, fill=fill, outline=outline)


def fit(text, font, width, tail=False):
    """幅に入るように「…」で縮める。tail なら終わりのほうを残す。"""
    if font.measure(text) <= width:
        return text
    low, high = 0, len(text)
    while low < high:
        n = (low + high + 1) // 2
        if font.measure("…" + (text[-n:] if tail else text[:n])) <= width:
            low = n
        else:
            high = n - 1
    return "…" + text[len(text) - low:] if tail else text[:low] + "…"


class Matrix(tk.Canvas):
    """作るものを選ぶ表。縦が拠点、横が環境と用途。

    names は拠点の名前、picks は選んだものの集合 {(環境, 用途, 拠点)}。変えたら on_change() を呼ぶ。
    """
    COLUMNS = [(env, site) for env in core.ENVS for site in core.SITES]

    def __init__(self, parent, zoom, picks, on_change):
        super().__init__(parent, bg=look.DEEP, highlightthickness=0, height=1, width=1, takefocus=1)
        self.px = lambda n: round(n * zoom)
        self.font = tkfont.Font(family=look.FONT, size=10)
        self.names, self.picks, self.on_change = [], picks, on_change
        self.most, self.first = 10, 0  # 一度に見せる拠点の数と、一番上に見せている拠点
        self.over = None  # マウスの下のます (拠点の番号, 列の番号)。見出しは None
        self.at = (0, 0)  # 矢印キーで動かすます
        self.keys = False  # キーで操作しているときだけ、今のますに枠を出す
        self.bind("<Configure>", lambda e: self._limit())
        self.bind("<Motion>", lambda e: self._hover(self._cell(e.x, e.y)))
        self.bind("<Leave>", lambda e: self._hover(False))
        self.bind("<Button-1>", self._press)
        self.bind("<MouseWheel>", self._wheel)
        for key, move in (("Up", (-1, 0)), ("Down", (1, 0)), ("Left", (0, -1)), ("Right", (0, 1))):
            self.bind(f"<{key}>", lambda e, m=move: self._step(*m))
        self.bind("<space>", lambda e: self._space())
        self.bind("<FocusIn>", lambda e: self._focus(True))
        self.bind("<FocusOut>", lambda e: self._focus(False))

    def _limit(self):
        """欄の高さから、一度に見せる拠点の数を決める。入りきらない分は、ホイールで動かす。"""
        _, _, top, tall, _, _ = self._sizes()
        self.most = max(1, (self.winfo_height() - top - 2 * self.px(4)) // tall)
        self.draw()

    def _sizes(self):
        """(名前の列の幅, ますの幅, 見出しの高さ, 行の高さ, 見える行の数, 見出しを 2 段にするか)"""
        inner = self.winfo_width() - 2 * self.px(4)
        named = max([self.font.measure(n) for n in self.names] + [self.px(50)]) + self.px(24)
        named = min(named, inner // 3)
        wide = (inner - named) / len(self.COLUMNS)
        two = max(self.font.measure(f"{e}  {s}") for e, s in self.COLUMNS) + self.px(12) > wide
        return named, wide, self.px(46 if two else 28), self.px(28), min(self.most, len(self.names)), two

    def draw(self):
        self.delete("all")
        if self.winfo_width() < 10 or not self.names:
            return
        named, wide, top, tall, rows, two = self._sizes()
        pad, gap = self.px(4), self.px(1)
        self.first = max(0, min(self.first, len(self.names) - rows))

        def box(x, y, w, h, spot, fill=None):
            lit = spot == self.over
            fill = look.RAISED if lit and fill != look.TINT else fill
            edge = look.MAIN if self.keys and spot == self.at else look.LIT if lit else ""
            if fill or edge:
                block(self, x + gap, y + gap, x + w - gap - 1, y + h - gap - 1, self.px(5), fill or look.DEEP, edge)
            return look.TEXT if lit else look.SUB

        self.create_text(pad + self.px(10), pad + top / 2, anchor="w", text="すべて", font=self.font, fill=box(pad, pad, named, top, (None, None)))
        for c, (env, site) in enumerate(self.COLUMNS):
            x = pad + named + c * wide
            color = box(x, pad, wide, top, (None, c))
            if two:
                self.create_text(x + wide / 2, pad + top * .28, text=env, font=self.font, fill=color)
                self.create_text(x + wide / 2, pad + top * .72, text=fit(site, self.font, wide), font=self.font, fill=color)
            else:
                self.create_text(x + wide / 2, pad + top / 2, text=f"{env}  {site}", font=self.font, fill=color)
        for n in range(rows):
            r, y = self.first + n, pad + top + n * tall
            name = self.names[r]
            color = box(pad, y, named, tall, (r, None))
            self.create_text(pad + self.px(10), y + tall / 2, anchor="w", font=self.font, fill=color,
                             text=fit(name, self.font, named - self.px(16)))
            for c, (env, site) in enumerate(self.COLUMNS):
                x, on = pad + named + c * wide, (env, site, name) in self.picks
                box(x, y, wide, tall, (r, c), look.TINT if on else look.BACK)
                if on:
                    self._icon(x + wide / 2, y + tall / 2, "ok", look.MAIN)
        if rows < len(self.names):  # 見えていない拠点があるとき、右端に今の場所を出す
            room, x = rows * tall, self.winfo_width() - self.px(3)
            y = pad + top + room * self.first / len(self.names)
            self.create_line(x, y, x, y + room * rows / len(self.names), fill=look.OFF, width=self.px(3))

    def _icon(self, x, y, name, color):
        art = look.picture(self, name, color)
        if art:
            self.create_image(round(x), round(y), image=art)
        else:  # アイコンが使えない PC
            self.create_text(x, y, text={"ok": "✓"}.get(name, "＊"), font=self.font, fill=color)

    def _cell(self, x, y):
        """その場所のます。(None, 列) は列の見出し、(行, None) は拠点の名前、(None, None) は左上。外なら False。"""
        if not self.names:
            return False
        named, wide, top, tall, rows, _ = self._sizes()
        x, y = x - self.px(4), y - self.px(4)
        if x < 0 or y < 0 or y >= top + rows * tall:
            return False
        c = None if x < named else int((x - named) // wide)
        if c is not None and c >= len(self.COLUMNS):
            return False
        return None if y < top else self.first + int((y - top) // tall), c

    def _hover(self, spot):
        if spot != self.over:
            self.over = spot
            self.configure(cursor="hand2" if spot else "")
            self.draw()

    def _press(self, event):
        spot = self._cell(event.x, event.y)
        if spot:
            self.focus_set()
            self.keys = False
            if None not in spot:
                self.at = spot
            self.flip(*spot)

    def flip(self, row, column):
        """選ぶ／外す。None は「すべて」。まとめて押したときは、全部選ばれていれば外し、そうでなければ全部選ぶ。"""
        names = self.names if row is None else [self.names[row]]
        columns = self.COLUMNS if column is None else [self.COLUMNS[column]]
        spots = {(env, site, n) for env, site in columns for n in names}
        if spots <= self.picks:
            self.picks -= spots
        else:
            self.picks |= spots
        self.on_change()

    def _wheel(self, event):
        self.first -= round(event.delta / 120)
        self.draw()
        self._hover(self._cell(event.x, event.y))
        return "break"

    def _focus(self, on):
        """Tab キーで来たときに、今のますの枠を出す。"""
        self.keys = on
        self.draw()

    def _step(self, down, right):
        self.keys = True
        if self.names:
            r = max(0, min(self.at[0] + down, len(self.names) - 1))
            self.at = r, max(0, min(self.at[1] + right, len(self.COLUMNS) - 1))
            self.first = max(min(self.first, r), r - min(self.most, len(self.names)) + 1)
            self.draw()
        return "break"

    def _space(self):
        self.keys = True
        if self.at[0] < len(self.names):
            self.flip(*self.at)
        return "break"


class Chart(ttk.Frame):
    """確認の小窓に置く表。縦が拠点、横が環境と用途。押すところはない。

    cells は {(環境, 用途, 拠点): (文字, 文字の色, 背景の色)}。省略はせず、長い拠点の名前は折り返す。
    most（高さ）に入りきらないときだけ、見出しを残して縦に動かせるようにする。
    """

    def __init__(self, parent, zoom, cells, most):
        super().__init__(parent)
        px, font = lambda n: round(n * zoom), tkfont.Font(family=look.FONT, size=10)
        names = list(dict.fromkeys(name for _, _, name in cells))
        named = min(max(map(font.measure, names)), px(180)) + px(20)
        wide = max(font.measure(x) for x in (*core.SITES, *(c[0] for c in cells.values()))) + px(16)
        across, tall = named + wide * len(Matrix.COLUMNS), px(28)
        head = tk.Canvas(self, width=across, height=tall * 2, bg=look.DEEP, highlightthickness=0)
        head.grid(row=0, column=0)
        self.canvas = c = tk.Canvas(self, width=across, bg=look.DEEP, highlightthickness=0, yscrollincrement=tall)
        c.grid(row=1, column=0)
        many = len(core.SITES)
        for i, env in enumerate(core.ENVS):
            head.create_text(named + wide * many * (i + .5), tall / 2, text=env, font=font, fill=look.TEXT)
        for i, (_, site) in enumerate(Matrix.COLUMNS):
            head.create_text(named + wide * (i + .5), tall * 1.5, text=site, font=font, fill=look.SUB)
        y = 0
        for name in names:
            label = c.create_text(px(10), y + px(5), anchor="nw", text=name, font=font, fill=look.TEXT, width=named - px(16))
            _, top, _, bottom = c.bbox(label)
            high = max(tall, bottom - top + px(8))
            c.coords(label, px(10), y + (high - bottom + top) / 2)
            for i, (env, site) in enumerate(Matrix.COLUMNS):
                x = named + wide * i
                text, color, back = cells.get((env, site, name), ("", look.SUB, look.BACK))
                block(c, x + 1, y + 1, x + wide - 2, y + high - 2, px(5), back)
                c.create_text(x + wide / 2, y + high / 2, text=text, font=font, fill=color)
            y += high
        for t, bottom in ((head, tall * 2), (c, y)):  # 本番と検証の間
            x = named + wide * many
            t.create_line(x - 1, 0, x - 1, bottom, fill=look.LIT)
        c.configure(height=min(y, most), scrollregion=(0, 0, across, y))
        if y > most:
            bar = ttk.Scrollbar(self, command=c.yview)
            bar.grid(row=1, column=1, sticky="ns")
            c.configure(yscrollcommand=bar.set)
            window = self.winfo_toplevel()
            window.bind("<MouseWheel>", lambda e: c.yview_scroll(round(-e.delta / 120), "units"))
            for key, step in (("Up", -1), ("Down", 1)):
                window.bind(f"<{key}>", lambda e, n=step: c.yview_scroll(n, "units"))


class Outputs(ttk.Frame):
    """1 個ずつの出力先。場所を押すと、その場で書き換えられる。

    fill の rows は [(目印, 名前, 場所, 問題があるか)]。場所が空なら、まだ決まっていない。
    on_edit(目印, 文字) は書き換えたとき、on_pick(目印) はフォルダを選ぶとき。
    """

    def __init__(self, parent, zoom, on_edit, on_pick, allowed):
        super().__init__(parent)
        self.px = lambda n: round(n * zoom)
        self.on_edit, self.on_pick, self.allowed = on_edit, on_pick, allowed
        self.font = tkfont.Font(family=look.FONT, size=10)
        self.rows, self.empty = [], ""
        self.entry = self.editing = None
        self.over, self.at, self.keys = None, 0, False
        self.note = ear_view.wrap(ttk.Label(self, foreground=look.BAD))
        self.paper = c = tk.Canvas(self, bg=look.DEEP, highlightthickness=0, height=1, width=1, takefocus=1, yscrollincrement=1)
        bar = ttk.Scrollbar(self, command=self._scroll)
        c.configure(yscrollcommand=bar.set)
        self.note.pack(side="bottom", fill="x", pady=(self.px(6), 0))
        bar.pack(side="right", fill="y")
        c.pack(side="left", fill="both", expand=True)
        look.tip(c, self._hint)
        c.bind("<Configure>", lambda e: self.draw())
        c.bind("<Motion>", lambda e: self._hover(self._spot(e.x, e.y)))
        c.bind("<Leave>", lambda e: self._hover(None))
        c.bind("<Button-1>", self._press)
        c.bind("<MouseWheel>", self._wheel)
        for key, move in (("Up", -1), ("Down", 1)):
            c.bind(f"<{key}>", lambda e, m=move: self._step(m))
        for key in ("Return", "F2"):
            c.bind(f"<{key}>", lambda e: self.edit(self.at))
        c.bind("<FocusIn>", lambda e: self._focus(True))
        c.bind("<FocusOut>", lambda e: self._focus(False))

    def fill(self, rows, note, empty):
        self.commit()
        self.rows, self.empty = rows, empty
        self.at = max(0, min(self.at, len(rows) - 1))
        self.note.configure(text="⚠ " + note if note else "")
        self.draw()

    def _sizes(self):
        """(行の高さ, 場所の欄の左, 右, フォルダを選ぶ印の真ん中)"""
        wide, icon = self.paper.winfo_width(), self.px(30)
        named = max([self.font.measure(r[1]) for r in self.rows] or [0]) + self.px(24)
        left = min(named, round(wide * .45))
        return self.px(34), left, wide - icon - self.px(8), wide - icon * .5 - self.px(4)

    def draw(self):
        c = self.paper
        c.delete("paint")
        if c.winfo_width() < 10:
            return
        tall, left, right, pick = self._sizes()
        pad = self.px(4)
        if not self.rows:
            c.create_text(self.px(12), self.px(20), anchor="w", text=self.empty, font=self.font, fill=look.SUB, tags="paint")
        for i, (_, name, folder, bad) in enumerate(self.rows):
            y = pad + i * tall
            c.create_text(self.px(12), y + tall / 2, anchor="w", font=self.font, fill=look.TEXT, tags="paint",
                          text=fit(name, self.font, left - self.px(18)))
            lit = self.over == (i, "path")
            edge = look.BAD if bad else look.MAIN if self.keys and i == self.at else look.LIT if lit else look.EDGE
            c.itemconfigure(block(c, left, y + self.px(3), right, y + tall - self.px(3), self.px(6), look.EDGE if lit else look.RAISED, edge),
                            tags="paint")
            c.create_text(left + self.px(8), y + tall / 2, anchor="w", font=self.font, tags="paint",
                          fill=look.TEXT if folder else look.SUB, text=fit(folder or "まだ決まっていません", self.font, right - left - self.px(16), tail=True))
            on = self.over == (i, "pick")
            if on:
                c.itemconfigure(block(c, pick - self.px(13), y + self.px(3), pick + self.px(13), y + tall - self.px(3), self.px(6), look.EDGE, look.LIT),
                                tags="paint")
            c.create_image(round(pick), round(y + tall / 2), image=look.picture(c, "open", look.TEXT if on else look.SUB), tags="paint")
        c.configure(scrollregion=(0, 0, c.winfo_width(), max(c.winfo_height(), 2 * pad + len(self.rows) * tall)))
        if self.entry:
            self._put_entry()

    def _spot(self, x, y):
        """その場所の (行, 部分)。部分は path（場所）か pick（フォルダを選ぶ）。"""
        tall, left, right, pick = self._sizes()
        i = int((self.paper.canvasy(y) - self.px(4)) // tall)
        if not 0 <= i < len(self.rows):
            return None
        if left <= x <= right:
            return i, "path"
        return (i, "pick") if abs(x - pick) <= self.px(15) else None

    def _hint(self):
        """マウスの下にある部分の名前と、その場所。"""
        if not self.over or self.over[0] >= len(self.rows):
            return None
        i, part = self.over
        tall, left, right, pick = self._sizes()
        y = self.px(4) + i * tall - self.paper.canvasy(0)
        x = {"path": (left + right) / 2, "pick": pick}[part]
        text = {"path": self.rows[i][2] or "押すと入力できます", "pick": "フォルダを選ぶ"}[part]
        return text, (round(x), round(y), 0, tall)

    def _hover(self, spot):
        if spot != self.over:
            self.over = spot
            self.paper.configure(cursor={"path": "xterm", None: ""}.get(spot and spot[1], "hand2"))
            self.draw()
            self.paper.event_generate("<<Tip>>")

    def _press(self, event):
        self.commit()
        spot = self._spot(event.x, event.y)  # 今の書き換えで、行の様子が変わっているかもしれない
        self.paper.focus_set()
        self.keys = False
        if spot and self.allowed():
            self.at = spot[0]
            key = self.rows[spot[0]][0]
            if spot[1] == "path":
                self.edit(spot[0])
            else:
                self.on_pick(key)
        return "break"

    # ---- その場での書き換え
    def edit(self, i):
        if not self.rows or not self.allowed():
            return "break"
        self.commit()
        self.at, self.editing = i, self.rows[i][0]
        self.start = self.rows[i][2]
        self.entry = e = ttk.Entry(self.paper)
        e.insert(0, self.start)
        e.bind("<Return>", lambda ev: self._end())
        e.bind("<Escape>", lambda ev: self._end(False))
        e.bind("<FocusOut>", lambda ev: self.commit())
        for key, move in (("<Tab>", 1), ("<Shift-Tab>", -1)):
            e.bind(key, lambda ev, m=move: self._next(m))
        e.bind("<MouseWheel>", self._wheel)
        self._put_entry()
        self._see(i)
        e.focus_set()
        e.selection_range(0, "end")
        e.icursor("end")
        e.xview_moveto(1)
        return "break"

    def _put_entry(self):
        tall, left, right, _ = self._sizes()
        self.paper.delete("entry")
        self.paper.create_window(left, self.px(4) + self.at * tall + self.px(2), anchor="nw", window=self.entry, tags="entry",
                                 width=right - left, height=tall - self.px(4))

    def commit(self, keep=True):
        """書き換えの途中なら終わらせる。keep が偽なら取りやめる。"""
        if not self.entry:
            return
        entry, key, self.entry, self.editing = self.entry, self.editing, None, None
        text = entry.get()
        self.paper.delete("entry")
        entry.destroy()
        if keep and text != self.start and self.allowed():
            self.on_edit(key, text)

    def _end(self, keep=True):
        self.commit(keep)
        self.paper.focus_set()
        return "break"

    def _next(self, move):
        i = self.at + move
        self.commit()
        if 0 <= i < len(self.rows):
            self.edit(i)
        else:
            self.paper.focus_set()
        return "break"

    # ---- 動かす
    def _scroll(self, *a):
        self.paper.yview(*a)

    def _wheel(self, event):
        self.paper.yview_scroll(round(-event.delta / 120 * self.px(60)), "units")
        if event.widget is self.paper:
            self._hover(self._spot(event.x, event.y))
        return "break"

    def _see(self, i):
        tall = self._sizes()[0]
        total = float(self.paper.cget("scrollregion").split()[3])
        y, top, room = self.px(4) + i * tall, self.paper.canvasy(0), self.paper.winfo_height()
        if y < top or y + tall > top + room:
            self.paper.yview_moveto(max(0, y if y < top else y + tall - room + self.px(4)) / total)

    def _step(self, move):
        self.keys = True
        if self.rows:
            self.at = max(0, min(self.at + move, len(self.rows) - 1))
            self._see(self.at)
            self.draw()
        return "break"

    def _focus(self, on):
        self.keys = on
        self.draw()
