"""EAR 一括作成ツールの画面。

猫の手は Tool を自分の窓の中に置く。このファイルをダブルクリックすると、単独の窓で開く。
重い処理は ear_worker が別のプロセスで動かすので、画面は待たされない。
"""
import copy
import gc
import os
import queue
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:  # 単独で開いたときも、猫の手の共通の部品を使えるようにする
    sys.path.append(ROOT)

import ear_core as core
import ear_keep
import ear_make
import ear_view
import ear_worker
import neko_dialogs as dialogs
import neko_look as look
import neko_windows as windows


def enable_high_dpi():
    """画面の拡大率に合わせ、文字をくっきり表示する（Windows）。画面を作る前に呼ぶ。"""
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


class CheckTree(ttk.Treeview):
    """ファイルごとにまとめ、チェックを直接押せる一覧。

    行の番号は「r＋元の順番」、ファイルの番号は「f:＋パス」。直す必要がある行は、すぐ下に知らせの行（e＋元の順番）を出す。
    on_reorder を渡すと、ドラッグで並べ替えられる。on_open は、行かファイルをダブルクリックしたとき。
    左がこの一覧（名前）、右が side（中身）。同じ行を持ち、縦は一緒に、横は別々に動く。
    ファイルの開閉は、左の三角のボタンで行う。中の行を見ている間は、そのファイルの行（head）を一番上に出しておく。
    """

    def __init__(self, parent, zoom, titles, on_toggle, on_reorder=None, on_status=None, on_open=None):
        self.split = ear_view.Split(parent, zoom, titles, lambda across: max(min(180 * zoom, across * .6), across * .38),
                                    "真ん中の柱をドラッグすると幅が変わり、ダブルクリックで元に戻ります。")
        super().__init__(self.split.holes[0], show="tree")
        self.zoom, self.on_toggle, self.on_reorder = zoom, on_toggle, on_reorder
        self.on_status = on_status or (lambda text: None)
        self.on_open = on_open or (lambda: None)
        # 開閉の印とチェックを、間をあけて 1 枚の絵にする。どちらを押したかは位置で判断する
        self.arrow_w, self.check_x, self.mark_w = round(28 * zoom), round(44 * zoom), round(16 * zoom)
        self.tall = round(24 * zoom)  # 絵の高さ。マウスを乗せたときに出す、ボタンの枠の大きさでもある
        self.icons, self.kinds = {}, {}
        self.hot = None  # マウスの下の (行, arrow か check)
        style = ttk.Style(self)
        style.layout("Check.Treeview.Item", [("Treeitem.padding", {"sticky": "nswe", "children": [
            ("Treeitem.image", {"side": "left", "sticky": ""}), ("Treeitem.text", {"side": "left", "sticky": ""})]})])
        style.configure("Check.Treeview", rowheight=round(28 * zoom), indent=round(14 * zoom))
        self.configure(style="Check.Treeview")
        self.side = ttk.Treeview(self.split.holes[1], columns=("value",), show="", style="Check.Treeview", selectmode="none", takefocus=0)
        self.longest = {self: 0, self.side: 0}  # 一番長い中身の幅。入りきらないときは、横に動かして見る
        self.font = tkfont.Font(font=style.lookup("Check.Treeview", "font") or "TkDefaultFont")
        self.head = ttk.Treeview(self, show="tree", height=1, style="Check.Treeview", selectmode="none", takefocus=0)
        self.side_head = ttk.Treeview(self.side, columns=("value",), show="", height=1, style="Check.Treeview",
                                      selectmode="none", takefocus=0)
        self.heads = {self: self.head, self.side: self.side_head}
        for tree, head in self.heads.items():
            for t in (tree, head):
                t.tag_configure("file", background=look.RAISED)
                t.column("#0" if tree is self else "value", stretch=False)
            tree.tag_configure("disabled", foreground=look.OFF)
            tree.tag_configure("bad", foreground=look.BAD)
            tree.tag_configure("dragging", background=look.PICKED)
            tree.bind("<Configure>", lambda e, t=tree: self._widen(t))
        self.stuck = None  # head に出しているファイル
        self.bind("<<TreeviewSelect>>", lambda e: self._together())
        self.lines = [tk.Frame(t, bg=look.MAIN, height=max(3, round(3 * zoom))) for t in self.heads]
        self.press = self.drop = None
        self.dragging = False
        # 連続クリックもすべて自分で数える（標準のままだと、3 回目の 1 クリックもダブルクリック扱いになる）
        for name in ("<ButtonPress-1>", "<Double-1>", "<Triple-1>", "<Quadruple-1>"):
            for t in (*self.heads, *self.heads.values()):
                t.bind(name, self._press)
        self.last_click = None
        for t in self.heads:
            t.bind("<B1-Motion>", self._motion)
            t.bind("<ButtonRelease-1>", self._release)
        self.bind("<Escape>", self._cancel)
        self.bind("<space>", self._space)
        self.bind("<Up>", lambda e: self._walk(-1))
        self.bind("<Down>", lambda e: self._walk(1))
        self.bind("<Return>", lambda e: (self.on_open(), "break")[1])
        self.bind("<Motion>", lambda e: self._hover(e))
        self.bind("<Leave>", lambda e: self._hover(None))
        for name in ("<<TreeviewOpen>>", "<<TreeviewClose>>"):  # 左右の矢印キーで開閉したとき
            self.bind(name, lambda e: self.after_idle(self._again))
        self.head.bind("<Motion>", lambda e: self._hover(e))
        self.head.bind("<Leave>", lambda e: self._hover(None))
        for tree, head in self.heads.items():
            head.bind("<MouseWheel>", lambda e: (self.yview_scroll(-1 if e.delta > 0 else 1, "units"), "break")[1])
            for t in (tree, head):
                t.bind("<Shift-MouseWheel>", lambda e, t=tree: self._slide(t, "scroll", round(-e.delta / 120), "units"))
        look.tip(self, self._hint)
        look.tip(self.head, self._hint)

    def lay(self, area):
        """縦のスクロールバーを付けて、area いっぱいに置く。"""
        ys = ttk.Scrollbar(area, command=self.yview)

        def moved(first, last):
            ys.set(first, last)
            for t in self.heads:
                if t.yview()[0] != float(first):
                    t.yview_moveto(first)
            self._stick()

        for i, (tree, head) in enumerate(self.heads.items()):
            tree.configure(yscrollcommand=moved)
            self.split.put(i, tree, head.xview_moveto)
            self.split.bars[i].configure(command=lambda *a, t=tree: self._slide(t, *a))
        ys.pack(side="right", fill="y")
        self.split.pack(fill="both", expand=True)

    def _slide(self, tree, how, much, unit=None):
        """片方だけを横に動かす。標準の 1 目盛りは 1 ピクセルしかないので、広げる。"""
        if unit == "units":
            much = int(much) * round(60 * self.zoom)
        tree.xview(how, much, *([unit] if unit else ()))
        return "break"

    def _both(self, item, **options):
        for t in self.heads:
            t.item(item, **options)

    def _together(self):
        """行と、そのすぐ下の知らせは、いつも一緒に選ばれているようにする。"""
        now = self.selection()
        both = [x for i in self.picked() for x in (i, *(() if i.startswith("f:") else self.get_children(i)))]
        if set(both) != set(now):
            self.selection_set(both)
        self.side.selection_set(both)
        self._stick()

    def _stick(self):
        """一番上に見えているのが中の行なら、そのファイルの行を重ねて出す。"""
        first = f = self.identify_row(3)
        while self.parent(f):
            f = self.parent(f)
        self.stuck = f if f != first else None
        if not self.stuck:
            for head in self.heads.values():
                head.place_forget()
            return
        _, y, _, tall = self.bbox(first)
        for tree, head in self.heads.items():
            if not head.exists(f):
                head.delete(*head.get_children())
                head.insert("", "end", iid=f)
            head.item(f, **{k: tree.item(f, k) for k in ("text", "image", "values", "tags")})
            head.selection_set(*([f] if f in self.selection() else []))
            head.place(x=0, y=0, relwidth=1, height=y + tall)
            head.xview_moveto(tree.xview()[0])

    def reveal(self, item):
        """行が見えるように動かす。上に出しているファイルの行に隠れるときは、もう 1 行動かす。"""
        self.see(item)
        self.update_idletasks()
        if self.parent(item) and item == self.identify_row(3):
            self.yview_scroll(-1, "units")

    def _at(self, event):
        """マウスの下の行。"""
        return self.stuck or "" if event.widget in self.heads.values() else event.widget.identify_row(event.y)

    def _widen(self, tree):
        """列の幅を決める。一番長いものが最後まで入る幅にし、短いときは枠いっぱいにする。"""
        for t in (tree, self.heads[tree]):
            t.column("#0" if tree is self else "value", width=max(tree.winfo_width(), self.longest[tree]))

    def _icon(self, kind, arrow, sign, hot=""):
        """チェック（kind）、開閉の印（arrow）、種類のアイコン（sign）を並べた絵。背景は透明。hot は、マウスの下にあるほう。"""
        if (kind, arrow, sign, hot) in self.icons:
            return self.icons[kind, arrow, sign, hot]
        n, tall = self.mark_w, self.tall
        top = (tall - n) // 2
        frame = look.rounded(tall, tall, 5 * self.zoom, look.EDGE, look.LIT, self.zoom)
        corner = {"arrow": (self.arrow_w - tall) // 2, "check": self.check_x - top}.get(hot, -1000)
        check, size = look.check(n, kind), n * .3
        form, start = look.shape(self.nametowidget("."), sign), self.check_x + n + round(9 * self.zoom)

        def pixel(x, y):
            (color, alpha), (back, solid) = mark(x, y - top), frame(x - corner, y) if 0 < x - corner < tall else (look.EDGE, 0)
            if solid <= 0:
                return color, alpha
            alpha = max(0, min(1, alpha))  # 枠の上に印を重ねる
            color, back = (look.rgb(c) if isinstance(c, str) else c for c in (color, back))
            return tuple(b + (c - b) * alpha for b, c in zip(back, color)), max(alpha, solid)

        def mark(x, y):
            if x > start:
                return look.SUB, form[1][int(y) * form[0] + int(x - start)] / 255 if form and x < start + form[0] and 0 < y < form[0] else 0
            if x > self.check_x:
                return check(x - self.check_x, y) if x < self.check_x + n and 0 < y < n else (look.DEEP, 0)
            u, v = x - self.arrow_w / 2, y - n / 2
            along, across = (v, u) if arrow == "open" else (u, v)
            edge = min(along + size / 2, ((size - along) * .95 - abs(across)) * .7)
            return look.TEXT if hot == "arrow" else look.SUB, edge + .5 if arrow and x < self.arrow_w else 0

        self.icons[kind, arrow, sign, hot] = made = look.image(self, start + n + 2, tall, pixel)
        return made

    def _zone(self, event):
        """押した場所：arrow（開閉）、check（チェック）、それ以外は空。"""
        tree, item = event.widget, self._at(event)
        box = tree.bbox(item) if item else None
        if not box or tree not in (self, self.head) or tree.identify_column(event.x) != "#0":
            return ""
        left, y = event.x, box[1] + box[3] // 2  # 印の少し上や下でも、押したことにする
        if "image" not in tree.identify_element(left, y):
            return ""
        while left > 0 and "image" in tree.identify_element(left - 1, y):
            left -= 1
        x = event.x - left
        if x >= self.check_x - 4 * self.zoom:
            return "check" if x <= self.check_x + self.mark_w + 4 * self.zoom else ""
        return "arrow" if x <= self.arrow_w and item.startswith("f:") else ""

    def _open(self, f, value):
        self._both(f, open=value)
        kind, _ = self.kinds[f]
        self.kinds[f] = kind, "open" if value else "closed"
        self._show(f)

    def _show(self, item):
        """行の絵を、今の様子に合わせる。"""
        self.item(item, image=self._icon(*self.kinds[item], "file" if item.startswith("f:") else self.signs[int(item[1:])],
                                         self.hot[1] if self.hot and self.hot[0] == item else ""))
        if item == self.stuck:
            self.head.item(item, image=self.item(item, "image"))

    def _again(self):
        for f in self.get_children():
            self._open(f, bool(self.item(f, "open")))
            for r in self.get_children(f):  # 知らせは、いつも出しておく
                self._both(r, open=True)

    def picked(self):
        """選んでいる行とファイル。知らせの行は、その上の行のこととみなす。"""
        return list(dict.fromkeys(self._row(i) for i in self.selection()))

    def _row(self, item):
        return self.parent(item) if item.startswith("e") else item

    def _seen(self):
        """上から順の、ファイルと行。折りたたんだ中と、知らせの行は除く。"""
        return [x for f in self.get_children() for x in (f, *(self.get_children(f) if self.item(f, "open") else ()))]

    def _walk(self, step):
        """上下の矢印キー。"""
        rows = self._seen()
        if rows:
            now = self._row(self.focus() or "")
            to = rows[max(0, min(rows.index(now) + step, len(rows) - 1))] if now in rows else rows[0]
            self.selection_set(to)
            self.focus(to)
            self.reveal(to)
        return "break"

    def _hover(self, event):
        """三角やチェックに乗せたら、ボタンの枠を出す。"""
        zone = self._zone(event) if event and not self.dragging else ""
        new = (self._at(event), zone) if zone else None
        if new == self.hot:
            return
        old, self.hot = self.hot, new
        for item in {x[0] for x in (old, new) if x and self.exists(x[0])}:
            self._show(item)
        if not self.dragging:
            for tree in (self, self.head):
                tree.configure(cursor="hand2" if new else "")
        (event.widget if event else self).event_generate("<<Tip>>")

    def _hint(self):
        if not self.hot or self.hot[1] != "arrow":
            return None
        box = (self.head if self.hot[0] == self.stuck else self).bbox(self.hot[0])
        if not box:
            return None
        _, y, _, tall = box
        return "折りたたむ" if self.item(self.hot[0], "open") else "広げる", (self.arrow_w // 2, y, 0, tall)

    def fill(self, rules, checked, places):
        """rules を表示する。checked は行ごとのチェックの一覧。閉じたファイルは閉じたままにする。"""
        closed = {f for f in self.get_children() if not self.item(f, "open")}
        for t in self.heads:
            t.delete(*t.get_children())
        self.bad, self.signs, names, shown = {}, {}, [""], [""]

        def add(parent, iid, name, value, **options):
            self.insert(parent, "end", iid=iid, text=name, **options)
            self.side.insert(parent, "end", iid=iid, values=(value,), **options)

        for i, r in enumerate(rules):
            f = "f:" + r["file"]
            target, text, self.bad[i] = ear_view.describe(r, places)
            text = core.clip(text)
            names += [r["file"].rpartition("/")[2], target]
            shown += [r["file"].rpartition("/")[0], text, "⚠ " + self.bad[i]]
            self.signs[i] = {core.PICK: "list", core.XML: "edit", core.PROP: "edit"}.get(r["type"], "warn")
            if not self.exists(f):
                folder, _, name = r["file"].rpartition("/")
                add("", f, " " + name, folder, open=f not in closed, tags=("file",))
            add(f, f"r{i}", " " + target, text, open=True)
            if self.bad[i] and (checked[i] or not self.on_reorder):
                add(f"r{i}", f"e{i}", "", "⚠ " + self.bad[i], tags=("bad",))
        # 名前の左には、チェックやアイコンの絵と、字下げがある
        self.longest = {self: max(map(self.font.measure, names)) + self.check_x + self.mark_w + round(80 * self.zoom),
                        self.side: max(map(self.font.measure, shown)) + round(24 * self.zoom)}
        for t in self.heads:
            self._widen(t)
        self.marks(checked)

    def marks(self, checked):
        self.kinds = {}
        for f in self.get_children():
            on = []
            for r in self.get_children(f):
                c = checked[int(r[1:])]
                on.append(c)
                self.kinds[r] = "on" if c else "off", ""
                self._show(r)
                self._both(r, tags=(("bad",) if self.bad[int(r[1:])] else ()) if c else ("disabled",))
            self.kinds[f] = "on" if all(on) else "part" if any(on) else "off", ""
            self._open(f, bool(self.item(f, "open")))

    def rows_of(self, items):
        """選ばれた行の番号。ファイルが選ばれていれば、その中のすべて。"""
        out = []
        for i in items:
            out += self.get_children(i) if i.startswith("f:") else [self._row(i)]
        return list(dict.fromkeys(int(r[1:]) for r in out))

    def order(self):
        return [int(r[1:]) for f in self.get_children() for r in self.get_children(f)]

    def shift(self, step):
        """選んだ行（またはファイル）を、同じまとまりの中で 1 つ動かす。"""
        chosen = self.picked()
        for i in sorted(chosen, key=self.index, reverse=step > 0):
            parent = self.parent(i)
            mates, to = self.get_children(parent), self.index(i) + step
            if 0 <= to < len(mates) and mates[to] not in chosen:
                for t in self.heads:
                    t.move(i, parent, to)
        self.on_reorder()

    def _space(self, event):
        if self.selection():
            self.on_toggle(self.rows_of(self.selection()))
        return "break"

    def _press(self, event):
        self.focus_set()
        item, held = self._row(self._at(event)), event.widget in self.heads.values()
        self.press = None
        zone = self._zone(event) if item else ""
        last, self.last_click = self.last_click, None
        if zone == "arrow":
            self._open(item, not self.item(item, "open"))
            if held:  # 中を見ている途中で折りたたんだら、そのファイルの行まで戻る
                self.see(item)
                self._hover(None)
            event.widget.event_generate("<<Tip>>")  # 出ている名前（折りたたむ・広げる）を出し直す
            return "break"
        if zone == "check":
            self.on_toggle(self.rows_of([item]))
            return "break"
        if not item or event.widget.identify_region(event.x, event.y) not in ("cell", "tree"):
            return None
        if last and last[0] == item and 0 <= event.time - last[1] <= 500:
            self.on_open()
            return "break"
        self.last_click = item, event.time
        if self.on_reorder and not held:
            self.press = (item, event.y)
        if event.state & 0x4 and not held:  # Ctrl を押しながら：下の知らせも一緒に、選ぶか外すかを切り替える
            both = (item, *(() if item.startswith("f:") else self.get_children(item)))
            (self.selection_remove if item in self.selection() else self.selection_add)(*both)
            self.focus(item)
            return "break"
        rows, start = self._seen(), self._row(self.focus() or "")
        if event.state & 0x1 and not held and start in rows:  # Shift を押しながら：最後に押した行から、そこまで
            a, b = sorted((rows.index(start), rows.index(item)))
            self.selection_set(rows[a:b + 1])
            return "break"
        self.selection_set(item)
        self.focus(item)
        return "break"

    def _span(self, item):
        """行（ファイルなら中の行も含む）が見えている上端と下端。見えていなければ None。"""
        inside = [x for i in (self.get_children(item) if self.item(item, "open") else ()) for x in (i, *self.get_children(i))]
        boxes = [b for i in (item, *inside) if (b := self.bbox(i))]
        return (min(b[1] for b in boxes), max(b[1] + b[3] for b in boxes)) if boxes else None

    def _motion(self, event):
        if not self.press:
            return None
        item, y0 = self.press
        if not self.dragging:
            if abs(event.y - y0) < 5 * self.zoom:
                return "break"
            self.dragging = True
            self.last_click = None
            for t in self.heads:
                t.configure(cursor="fleur")
            self._both(item, tags=("dragging",))
        edge = 24 * self.zoom
        if event.y < edge * 2:
            self.yview_scroll(-1, "units")
        elif event.y > self.winfo_height() - edge:
            self.yview_scroll(1, "units")
        mates = self.get_children(self.parent(item))
        spans = [self._span(m) for m in mates]
        seen = [i for i, s in enumerate(spans) if s]
        if not seen:
            return "break"
        self.drop, at = seen[0], spans[seen[0]][0]
        for i in seen:
            top, bottom = spans[i]
            if event.y > (top + bottom) / 2:
                self.drop, at = i + 1, bottom
        for line in self.lines:
            line.place(x=0, y=at - line.winfo_reqheight() // 2, relwidth=1)
        self.on_status(f"「{self.item(item, 'text').strip()}」を移動中です。青い線の位置に入ります。Esc で取り消せます。")
        return "break"

    def _finish(self):
        for t, line in zip(self.heads, self.lines):
            line.place_forget()
            t.configure(cursor="")
        self.on_status("")
        self.press, self.dragging = None, False

    def _release(self, event):
        if not self.dragging:
            self.press = None
            return
        item, drop = self.press[0], self.drop
        self._finish()
        parent, to = self.parent(item), drop - (self.index(item) < drop)
        for t in self.heads:
            t.move(item, parent, to)
        self.selection_set(item)
        self.on_reorder()

    def _cancel(self, event):
        if self.dragging:
            self._finish()
            self.on_reorder()


class Dialog(tk.Toplevel):
    """「決定」で self.result に結果が入る小さな画面。"""

    def __init__(self, parent, title):
        super().__init__(parent)
        self.withdraw()  # 中身ができて、位置が決まってから見せる
        self.fixed = None  # 決まった大きさで開くときの (幅, 高さ)
        self.title(title)
        self.transient(parent.winfo_toplevel())
        self.result = None
        self.body = ttk.Frame(self, padding=14)
        self.body.pack(fill="both", expand=True)
        self.body.columnconfigure(1, weight=1)
        buttons = ttk.Frame(self, padding=(14, 0, 14, 14))
        buttons.pack(fill="x", side="bottom")
        ttk.Button(buttons, text="決定", command=self._ok, style="Go.TButton").pack(side="right")
        ttk.Button(buttons, text="キャンセル", command=self.destroy).pack(side="right", padx=10)
        self.bind("<Escape>", lambda e: self.destroy())

    def _ok(self):
        try:
            self.result = self.collect()
        except core.ToolError as e:
            dialogs.showerror("確認してください", str(e), parent=self)
            return
        self.destroy()

    def run(self):
        dialogs.open_over(self, self.master, self.fixed)
        self.grab_set()
        self.focus_set()
        self.wait_window()
        return self.result


class DetectDialog(Dialog):
    """自動検出の候補を見せ、追加するものを選んでもらう。"""

    def __init__(self, parent, settings):
        super().__init__(parent, "自動検出")
        self.settings, self.searching = settings, False
        self.found, self.on = [], []
        self.name, self.hint = tk.StringVar(), tk.StringVar()
        top = ttk.Frame(self.body)
        top.pack(fill="x")
        ttk.Label(top, text="元の EAR の拠点").pack(side="left")
        box = ttk.Combobox(top, textvariable=self.name, state="readonly", width=16,
                           values=[b["name"] for b in settings["places"]])
        box.pack(side="left", padx=8)
        box.bind("<<ComboboxSelected>>", lambda e: self.search(self.name.get()))
        ttk.Label(top, textvariable=self.hint).pack(side="left")
        look.button(top, "all", "全部選ぶ／解除", self._all).pack(side="right")
        self.info = tk.StringVar()
        ttk.Label(self.body, textvariable=self.info).pack(anchor="w", pady=6)
        area = ttk.Frame(self.body)
        area.pack(fill="both", expand=True)
        self.tree = CheckTree(area, parent.zoom, ("変える場所", "変更内容"), self._toggle, on_open=self._look)
        self.tree.lay(area)
        self.fixed = parent.px(880), parent.px(520)
        self.search()

    def search(self, name=None):
        """候補を探す。name がなければ、元の EAR の拠点も中身から判定する。"""
        if self.searching:
            self.master.stop()
        self.searching = True
        self._show([], "探しています…")
        self.master.job("候補を探しています", "detect", (self.settings, name),
                        lambda result: self._found(name, *result), failed=self._failed)

    def _found(self, asked, name, found):
        self.searching = False
        if asked is None:
            self.name.set(name)
            self.hint.set("中身から自動で判定しました。違うときは選び直してください。" if name else
                          "中身から判定できませんでした。選んでください。")
        self._show(found, f"{len(found)} 件見つかりました。追加するものにチェックを入れてください。ダブルクリックで、ファイルのその場所を開きます。"
                   if found else "新しい候補はありません。" if name else "")

    def _failed(self, message):
        self.searching = False
        self._show([], message)

    def _show(self, found, text):
        self.found, self.on = found, [False] * len(found)
        self.tree.fill(self.found, self.on, self.settings["places"])
        self.info.set(text)

    def destroy(self):
        if self.searching:
            self.searching = False
            self.master.stop()
        super().destroy()

    def _toggle(self, rows):
        value = not all(self.on[i] for i in rows)
        for i in rows:
            self.on[i] = value
        self.tree.marks(self.on)

    def _look(self):
        """選んだ候補の場所や、選んだファイルを、ファイルの画面で開く。"""
        chosen, tool = self.tree.picked(), self.master
        if not chosen:
            return
        rule = self.found[int(chosen[0][1:])] if chosen[0].startswith("r") else None
        file = rule["file"] if rule else chosen[0][2:]
        self.destroy()
        tool.after_idle(lambda: tool.show_file(file, rule))

    def _all(self):
        if self.on:
            self._toggle(range(len(self.on)))

    def collect(self):
        if self.searching:
            raise core.ToolError("E76", "候補を探しています。終わるまでお待ちください。")
        chosen = [r for r, on in zip(self.found, self.on) if on]
        if self.found and not chosen:
            raise core.ToolError("E04", "追加するものにチェックを入れてください。")
        return chosen


class PlaceDialog(Dialog):
    """拠点の一覧を直す。結果は (拠点の一覧, {前の名前: 新しい名前})。"""

    def __init__(self, parent, places):
        super().__init__(parent, "拠点の一覧")
        self.px = parent.px
        ttk.Label(self.body, text="名前は、作成した EAR を入れるフォルダの名前にもなります。\n"
                  f"番号は、値の中の {core.CODE_MARK} に入る数字です。使わなければ空欄にできます。").pack(anchor="w", pady=(0, 8))
        self.area = ear_view.Scroll(self.body, parent.px(300))
        self.area.pack(fill="both", expand=True)
        for c, t in enumerate(("名前", "番号")):
            ttk.Label(self.area.body, text=t).grid(row=0, column=c, sticky="w", padx=(0, 6))
        self.rows = []
        for p in places:
            self._add(p)
        look.button(self.body, "add", "拠点を追加", lambda: self._add(None), "拠点を追加").pack(anchor="w", pady=(8, 0))
        if not places:
            self._add(None)
        self.area.canvas.configure(width=self.area.body.winfo_reqwidth())

    def _add(self, place):
        now = place or {"name": "", "code": ""}
        texts, n = [tk.StringVar(value=now[k]) for k in ("name", "code")], len(self.rows) + 1
        parts = [ttk.Entry(self.area.body, textvariable=v, width=w) for v, w in zip(texts, (30, 16))]
        texts[1].trace_add("write", lambda *_: self._digits(texts[1], parts[1]))
        row = [now["name"], texts, parts, now.get("alias", "")]  # 以前の設定の呼び名は、画面に出さずに残す
        parts.append(look.button(self.area.body, "close", "この拠点を削除", lambda: self._remove(row)))
        for c, w in enumerate(parts):
            w.grid(row=n, column=c, sticky="w", padx=(0, self.px(6)), pady=self.px(3))
        self.rows.append(row)
        self.area.listen()
        self.update_idletasks()
        if place is None:
            parts[0].focus_set()
            self.update_idletasks()
            self.area.canvas.yview_moveto(1)

    def _digits(self, text, entry):
        """番号の欄を、入力した先から半角の数字だけに直す。"""
        now = text.get()
        if now != (new := core.digits(now)):
            at = len(core.digits(now[:entry.index("insert")]))
            text.set(new)
            self.after_idle(lambda: entry.winfo_exists() and entry.icursor(at))

    def _remove(self, row):
        for w in row[2]:
            w.destroy()
        row[1] = None

    def collect(self):
        rows = [(old, [v.get().strip() for v in texts], alias) for old, texts, _, alias in self.rows if texts]
        rows = [x for x in rows if x[0] or any(x[1])]  # 何も入れていない行は無視する
        places = [{"name": x[0], "code": x[1], "alias": alias} for _, x, alias in rows]
        core.check_places(places)
        return places, {old: x[0] for old, x, _ in rows if old}


class Tool(ttk.Frame):
    """猫の手の中に置く画面。data は設定を保存するフォルダ。

    猫の手との約束：working（処理中か）と close()（閉じてよければ片付けて True）を持つ。
    remember() で開いている画面を返し、次に開いたとき restore() で受け取って戻す。
    """

    def __init__(self, parent, data):
        super().__init__(parent)
        look.apply(self)
        self.zoom = max(1.0, self.winfo_fpixels("1i") / 96)
        self.settings_path = os.path.join(data, "settings.json")
        self.keep = os.path.join(os.path.abspath(data), "控え")  # 上書きする前の EAR を置くフォルダ
        self.settings = core.default_settings()
        if os.path.exists(self.settings_path):  # 読めないときは、上書きを防ぐため、画面を作らずに止める
            try:
                self.settings = core.load_settings(self.settings_path)
                core.keep_old(self.settings_path)
            except OSError as e:
                raise core.ToolError("E61", "設定ファイルを開けません。ほかのソフトで使用中でないかを確認してください。") from e
        self.files = self.stamp = None  # 元の EAR の中の設定ファイルと、その目印
        self.place = ""  # 元の EAR の拠点名
        self.engine = ear_worker.Engine()
        self.working, self.creating = False, ""  # creating は、EAR を書いている間の処理の名前（作成、入れ替え）
        self.task = self.drawing = None
        self.pending = self.poll_job = self.foot_job = self.draw_job = self.look_job = self.first_job = None
        self.looks_at, self.looked = None, queue.Queue()
        self.back = None  # 前に開いていて、まだ戻していないファイルの場所
        self.check_later = False  # 前に「確認」を開いていて、まだ戻していない

        self.foot = ttk.Frame(self, padding=(12, 0, 12, 10))  # 処理中だけ、どのタブでも下に出す
        self.progress = tk.StringVar()
        ttk.Button(self.foot, text="中止", command=self.cancel).pack(side="right")
        self.bar = ttk.Progressbar(self.foot, length=self.px(200))
        self.bar.pack(side="right", padx=10)
        ttk.Label(self.foot, textvariable=self.progress).pack(side="right")
        self._build_head()
        self.body = ttk.Frame(self, padding=(12, 0, 12, 12))
        self.body.pack(fill="both", expand=True)
        self.body.columnconfigure(0, weight=1)
        self.body.rowconfigure(0, weight=1)
        self._build_settings()
        self._build_make()
        self.show("set")
        self.refresh()
        if self._old_rules():
            self.first_job = self.after(100, self._first)

    def px(self, n):
        """拡大率 100% での長さを、今の画面での長さに直す。"""
        return round(n * self.zoom)

    def _fill_head(self):
        """「本番あり」を、要るときだけ「作成」のすぐ左に出す。"""
        if any(env == "本番" for env, _, _ in self.jobs()):
            self.real.pack(side="right", padx=(0, self.px(12)))
        else:
            self.real.pack_forget()
        self.head.again()

    # ---- 画面の組み立て
    def _path(self, parent, sign, name, var, command):
        """ファイルやフォルダの場所を出す欄。"""
        look.tip(ttk.Label(parent, image=look.icon(self, sign)), name).pack(side="left")
        entry = ttk.Entry(parent, textvariable=var, state="readonly", width=10)
        look.button(parent, "open", f"{name}を選ぶ", command).pack(side="right")
        look.tip(entry, name).pack(side="left", fill="x", expand=True, padx=self.px(6))
        var.trace_add("write", lambda *_: self.after_idle(entry.xview_moveto, 1))  # 長いときは、終わりのほうを見せる
        entry.bind("<Configure>", lambda e: entry.xview_moveto(1))

    def _build_head(self):
        """一番上の段。画面を切り替えるボタンと「作成」は、どの画面でも同じ場所に置く。"""
        self.head = line = ear_view.Flow(self)
        line.pack(fill="x", padx=12, pady=(12, self.px(8)))
        tk.Frame(self, bg=look.EDGE, height=1).pack(fill="x", padx=12, pady=(0, self.px(8)))
        self.page, self.page_shown = "set", tk.StringVar(value="set")  # 今出している画面
        self.origin = self.landing = None  # 「確認」から開いた行と、戻ったときに見せる場所

        def tab(parent, kind, sign, text, about):
            return look.tip(ttk.Radiobutton(parent, text=text, value=kind, variable=self.page_shown, style="Page.TRadiobutton",
                                            image=look.icon(self, sign), compound="left", command=self._page_pressed), about)

        self.tabs = ttk.Frame(line)
        for kind, sign, text, about in (("set", "edit", "変更内容", "元の EAR のどこをどう変えるかを決める"),
                                        ("pick", "all", "作るもの", "作る拠点、環境、用途を選ぶ"),
                                        ("diff", "eye", "確認", "作成する前に、変更前と変更後を確かめる"),
                                        ("out", "folder", "出力先", "作ったものを入れる場所を決める")):
            if kind != "set":  # 左から順に進むことがわかるように、間に「＞」を置く
                ttk.Label(self.tabs, image=look.icon(self, "next", 9, look.OFF)).pack(side="left", padx=self.px(4))
            tab(self.tabs, kind, sign, text, about).pack(side="left")
        line.put(self.tabs, self.px(16))
        # 右の端から順に置く。「記録」をいつも出すのは、「作成」の位置を動かさないため
        right = line.group(right="always")
        tab(right, "log", "list", "記録", "作成した結果を見る").pack(side="right")
        look.rule(right, "right", 10)
        self.go = ttk.Button(right, text="作成", command=self.create, style="Go.TButton", width=-11,
                             image=look.icon(self, "app", on=look.ON_MAIN), compound="left")
        self.go.pack(side="right")
        self.real = look.tip(ttk.Label(right, text=" 本番あり", foreground=look.WARN, image=look.icon(self, "warn", on=look.WARN), compound="left"),
                             lambda: ("これから作るもの：" + core.describe_jobs([p["name"] for p in self.settings["places"]], self.picks),
                                      (0, 0, self.real.winfo_width(), self.real.winfo_height())))

    def _build_make(self):
        f = self.body
        self.outputs = ear_make.Outputs(f, self.zoom, self.edit_output, self.pick_output, lambda: not self.working)
        self.pick_box = ttk.Frame(f)
        self.picks = set()  # 作るもの {(環境, 用途, 拠点の名前)}。最初は何も選ばず、次からは前回のものを戻す
        self.matrix = ear_make.Matrix(self.pick_box, self.zoom, self.picks, self._warn)
        self.register = look.button(self.pick_box, "place", "拠点の名前と番号を登録する", self.edit_places, "拠点を登録")
        box = ttk.Frame(f)
        self.log = tk.Text(box, wrap="none", state="disabled", font=("BIZ UDGothic", 10), height=12)
        ys = ttk.Scrollbar(box, command=self.log.yview)
        xs = ttk.Scrollbar(box, command=self.log.xview, orient="horizontal")
        self.log.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self.undo_line = line = ttk.Frame(box)  # 上書きした回があるときだけ、下に出す
        self.undo_text = tk.StringVar()
        self.undo_button = look.button(line, "undo", "最後に上書きした回の EAR を、まとめて入れ替える", self.undo, " ")
        self.undo_button.pack(side="right")
        ttk.Label(line, textvariable=self.undo_text, foreground=look.SUB).pack(side="left")
        line.pack(side="bottom", fill="x", pady=(self.px(8), 0))
        ys.pack(side="right", fill="y")
        xs.pack(side="bottom", fill="x")
        self.log.pack(fill="both", expand=True)
        self.log_box = box
        self._build_diff(f)
        self._build_picks()
        self.log.tag_configure("err", foreground=look.BAD)
        self.log.tag_configure("head", foreground=look.INFO)
        self.log.tag_configure("sub", foreground=look.SUB)
        self.write("作成すると、ここに結果が出ます。", "sub")
        self.blank = True  # まだ何も作成していない
        self._fill_undo()

    def _build_picks(self):
        """表の拠点を、拠点の一覧に合わせる。なくなった拠点は、選んだものからも外す。"""
        names = [p["name"] for p in self.settings["places"]]
        self.picks.intersection_update({(env, site, n) for env, site in ear_make.Matrix.COLUMNS for n in names})
        self.matrix.names = names
        self.matrix.pack_forget()
        self.register.pack_forget()
        if names:
            self.matrix.pack(fill="both", expand=True)
            self.matrix.draw()
        else:
            self.register.pack(anchor="w")

    def _build_diff(self, parent):
        """変更前（左）と変更後（右）を並べる欄。縦も横も一緒に動く。"""
        self.diff_box = box = ttk.Frame(parent)
        self.links = {}  # 欄の何行目が、どの登録か {行: (何個目の EAR, ファイル, 行番号, キー)}
        self.over = None
        ttk.Label(box, text="行を押すと、その設定を直せます", foreground=look.SUB).grid(row=1, column=0, sticky="w", pady=(6, 0))
        box.rowconfigure(0, weight=1)
        box.columnconfigure(0, weight=1)
        self.font = tkfont.Font(family="BIZ UDGothic", size=10)
        label = tkfont.Font(family="Yu Gothic UI", size=10)
        bold = tkfont.Font(family="Yu Gothic UI", size=10, weight="bold")
        # コードは等幅の文字と白い背景、それ以外は別の文字と色の帯で区別する
        # 拠点・ファイル名・注意・エラーは、左右それぞれの欄に同じ高さの帯で出し、色と字下げで区別する
        band = dict(spacing1=self.px(4), spacing3=self.px(4))
        # 欄そのものに余白を付けると、帯の左右にすき間ができるので、行の字下げで空ける
        indent = {k: dict(lmargin1=self.px(n), **band) for k, n in (("head", 8), ("path", 18), ("warn", 28), ("err", 28))}
        plain = dict(lmargin1=self.px(4))
        self.looks = {
            "head": dict(font=bold, foreground=look.MAIN, background=look.TINT, **indent["head"]),
            "path": dict(font=bold, foreground=look.TEXT, background=look.RAISED, **indent["path"]),
            "warn": dict(font=bold, foreground=look.WARN, background=look.WARN_BACK, **indent["warn"]),
            "err": dict(font=bold, foreground=look.BAD, background=look.BAD_BACK, **indent["err"]),
            "off": dict(font=self.font, foreground=look.OFF, **plain),
            "info": dict(font=label, foreground=look.SUB, **plain),
            "line": dict(font=self.font, **plain),
        }
        self.need = 0
        self.split = ear_view.Split(box, self.zoom, ("変更前", "変更後"), self._split_start,
                                    "灰色の行はコメントです。真ん中の柱をドラッグすると幅が変わり、ダブルクリックで元に戻ります。")
        self.split.grid(row=0, column=0, sticky="nsew")
        self.bands, self.stick_job = [], None
        self.wheel_left, self.wheel_job = 0, None
        self.panes = []
        ys = ttk.Scrollbar(box)
        ys.grid(row=0, column=1, sticky="ns")
        for col, hole in enumerate(self.split.holes):
            t = tk.Text(hole, wrap="none", state="disabled", font=self.font, width=20, height=8,
                        spacing1=self.px(2), spacing3=self.px(2), borderwidth=0, padx=0)
            for tag, kind in self.looks.items():
                t.tag_configure(tag, **kind)
            t.tag_configure("part", foreground=look.OLD if col == 0 else look.NEW,
                            background=look.OLD_BACK if col == 0 else look.NEW_BACK)
            t.tag_raise("part")
            t.sticky = {}
            for tag, n in (("path", 18), ("head", 8)):  # 後に作る head が上に重なる
                w = tk.Label(t, anchor="w", padx=self.px(n), pady=0, borderwidth=0, cursor="arrow",
                             font=self.looks[tag]["font"], fg=self.looks[tag]["foreground"],
                             bg=self.looks[tag]["background"])
                w.bind("<MouseWheel>", self._wheel)
                w.now = None  # 今の表示（文字、位置）。変わったときだけ描き直す
                t.sticky[tag] = w
            t.tag_configure("over", background=look.RAISED)
            t.tag_lower("over", "part")
            t.bind("<MouseWheel>", self._wheel)
            t.bind("<Motion>", lambda e: self._hover(self._link_at(e)))
            t.bind("<Leave>", lambda e: self._hover(None))
            t.bind("<ButtonRelease-1>", self._link_pressed)
            self.panes.append(t)

        self.sides = ear_view.SideBySide(self.panes, self.split.bars)
        for i, t in enumerate(self.panes):
            self.split.put(i, t)

        def moved(first, last):
            ys.set(first, last)
            self.sides.later()
            self._stick_later()
            for t in self.panes:
                if t.yview()[0] != float(first):
                    t.yview("moveto", first)

        for t in self.panes:
            t.configure(yscrollcommand=moved)
            t.bind("<Configure>", lambda e: self._stick_later(), add="+")
        ys.configure(command=self._scroll)

    # ---- 「確認」の行から、その設定を開く
    def _link_at(self, event):
        t = event.widget
        row = int(t.index(f"@{event.x},{event.y}").split(".")[0])
        line = t.dlineinfo(f"{row}.0")
        return row if row in self.links and line and event.y < line[1] + line[3] else None

    def _hover(self, row):
        """押せる行に乗せたら、左右とも明るくする。"""
        if row == self.over:
            return
        self.over = row
        for t in self.panes:
            t.tag_remove("over", "1.0", "end")
            if row:
                t.tag_add("over", f"{row}.0", f"{row + 1}.0")
            t.configure(cursor="hand2" if row else "arrow")

    def _link_pressed(self, event):
        row = self._link_at(event)
        if row and not event.widget.tag_ranges("sel"):  # 文字をなぞったときは開かない
            line = event.widget.dlineinfo(f"{row}.0")
            self.guard(lambda: self.show_file(self.links[row][1], origin=(self.links[row], row, line[1])))

    def _go_back(self):
        """ファイルの画面の「戻る」。「確認」から開いたときは、直した内容で調べ直し、見ていた場所を出す。"""
        if self.origin and not self.working:
            self.landing, self.origin = self.origin, None
            self.show_list()
            self.preview()
        elif not self.origin:
            self.show_list()

    def _land(self):
        """「確認」に戻ったとき、押した行を、押したときと同じ高さに出す。変わらなくなって消えたときは、近くを出す。"""
        (link, row, y), self.landing = self.landing, None
        row = next((r for r, other in self.links.items() if other == link), row)
        self._scroll("moveto", 0)
        for t in self.panes:
            t.yview(f"{row}.0")
        line = self.panes[0].dlineinfo(f"{row}.0")  # 終わりのほうの行は、一番上までは来ない
        self._scroll("scroll", (line[1] if line else 0) - y, "pixels")

    def _scroll(self, *how):
        """左右を同時に縦へ動かし、固定した見出しと一緒に描く。途中が画面に出ると、行や見出しが二重に見える。"""
        windows.next_frame()
        for t in self.panes:
            t.yview(*how)
        self._stick()
        self.update_idletasks()

    def _stick_later(self):
        if not self.stick_job:
            self.stick_job = self.after_idle(self._stick)

    def _stick(self):
        """今見ている拠点名とファイル名を、上に貼り付ける。次の見出しが来たら、押し上げられて入れ替わる。"""
        self.stick_job = None
        for t in self.panes:
            if not self.bands or not t.winfo_ismapped():
                self._stick_put(t, {})
                continue
            wanted = {}
            height = self.looks["head"]["font"].metrics("linespace") + self.px(4) * 2

            def current(tag, y, after=0):
                """高さ y の位置で有効な、その種類の見出し。"""
                row = int(t.index(f"@0,{y}").split(".")[0])
                found = [b for b in self.bands if b[1] == tag and after < b[0] <= row]
                return found[-1] if found else None

            def place(band, y, stops):
                following = next((b[0] for b in self.bands if b[0] > band[0] and b[1] in stops), None)
                line = t.dlineinfo(f"{following}.0") if following else None
                if line:
                    y = min(y, line[1] - height)
                wanted[band[1]] = band[2 + self.panes.index(t)], y, height

            head = current("head", 0)
            if head:
                place(head, 0, ("head",))
            path = current("path", height if head else 0, head[0] if head else 0)
            if path:
                place(path, height if head else 0, ("head", "path"))
            self._stick_put(t, wanted)

    def _stick_put(self, t, wanted):
        """見出しを出す。消して出し直すとちらつくので、変わったところだけを直す。"""
        for tag, w in t.sticky.items():
            new = wanted.get(tag)
            if new == w.now:
                continue
            if new is None:
                w.place_forget()
            else:
                if w.now is None or w.now[0] != new[0]:
                    w.configure(text=new[0])
                w.place(x=0, y=new[1], relwidth=1, height=new[2], bordermode="outside")
            w.now = new

    def _wheel(self, event):
        """ホイールで左右を同時に、少しずつ減速しながら動かす。"""
        move = -event.delta / 120 * self.px(72)
        if move * self.wheel_left < 0:  # 逆に回したら、残りの動きは捨てる
            self.wheel_left = 0
        self.wheel_left += move
        if not self.wheel_job:
            self._glide()
        return "break"

    def _glide(self):
        self.wheel_job = None
        step = round(self.wheel_left * .3) or (1 if self.wheel_left > 0 else -1)
        before = self.panes[0].yview()
        self._scroll("scroll", step, "pixels")
        self.wheel_left -= step
        if self.panes[0].yview() == before or abs(self.wheel_left) < 1:
            self.wheel_left = 0
        else:
            self.wheel_job = self.after(12, self._glide)

    def _split_start(self, across):
        """柱の最初の位置。変更前の一番長い行に幅を合わせ、変更後をすぐ隣に寄せる。"""
        need = self.need + self.px(44)  # 帯の字下げと余白の分
        return min(max(need, self.px(220)), across * .6) if self.need else across / 2

    def _build_settings(self):
        self.set_box = ttk.Frame(self.body)
        self.list_page = f = ttk.Frame(self.set_box)
        f.pack(fill="both", expand=True)
        self.view = ear_view.FileView(self.set_box, self, self._go_back)
        self.base, self.info = tk.StringVar(), tk.StringVar()
        # 全体にかかわるものは上の段、一覧の中を直すものは線の下に分ける
        line = ear_view.Flow(f)
        line.pack(fill="x")
        top = line.grow = line.group(gap=self.px(20))
        line.most = 9999
        ttk.Label(top, textvariable=self.info, foreground=look.SUB).pack(side="right", padx=(8, 0))
        self._path(top, "file", "元の EAR", self.base, self.choose_base)
        self.info.trace_add("write", lambda *_: line.again())
        top = line.divide(line.group(right="always"))
        for sign, text, about, cmd in (("place", "拠点の一覧", "拠点の名前と番号を登録する", self.edit_places),
                                       ("import", "読み込む", "書き出しておいた変更内容と拠点の一覧を読み込む", self.import_settings),
                                       ("export", "書き出す", "変更内容と拠点の一覧を、ファイルに書き出す", self.export_settings)):
            look.button(top, sign, about, cmd, text).pack(side="left", padx=(self.px(8) if sign != "place" else 0, 0))
        tk.Frame(f, bg=look.EDGE, height=1).pack(fill="x", pady=self.px(8))
        top = ttk.Frame(f)
        top.pack(fill="x", pady=(0, 8))
        look.button(top, "auto", "変える必要がありそうな場所を探して、登録する", self.detect, "自動検出").pack(side="left")
        look.button(top, "add", "元の EAR の中のファイルを開き、変える行を選ぶ", self.open_file, "変える場所を追加").pack(side="left", padx=self.px(8))
        look.button(top, "delete", "選んだものを削除", self.delete_rule).pack(side="right")
        look.rule(top, "right", 6)
        for sign, about, step in (("movedown", "選んだものを下へ", 1), ("moveup", "選んだものを上へ", -1)):
            look.button(top, sign, about, lambda s=step: self.move_rule(s)).pack(side="right", padx=self.px(4) if step < 0 else 0)
        self.status = tk.StringVar()
        self.status_label = ttk.Label(f, textvariable=self.status)
        ear_view.wrap(self.status_label).pack(side="bottom", fill="x", pady=6)
        area = ttk.Frame(f)
        area.pack(fill="both", expand=True)
        self.tree = CheckTree(area, self.zoom, ("変える場所", "変更内容"), self.toggle_rules, self.reordered, self._status, self.open_rule)
        self.tree.lay(area)
        self._status("")

    def _status(self, text):
        self.status.set(text or "ダブルクリックで開く")
        self.status_label.configure(foreground=look.MAIN if text else look.SUB)

    def show_list(self):
        """ファイルの画面から、登録済みの一覧に戻る。"""
        if not self.view.winfo_manager():
            return
        rule = self.view.rule()
        self.view.pack_forget()
        self.list_page.pack(fill="both", expand=True)
        self.refresh()
        row = next((f"r{i}" for i, r in enumerate(self.settings["rules"]) if r is rule), None)
        if row and self.tree.exists(row):
            self.tree.selection_set(row)
            self.tree.reveal(row)

    def show_file(self, path=None, rule=None, origin=None):
        """ファイルの画面を開く。origin は、「確認」の行から開くときの (どの登録か, 欄の何行目か, 画面での高さ)。"""
        def show(files):
            if not files:
                raise core.ToolError("E78", "元の EAR の中に、XML や Properties がありません。")
            now = rule
            if rule and not any(r is rule for r in self.settings["rules"]):  # 引き継ぎで作り直されたときは、同じ場所のものを探す
                now = next((r for r in self.settings["rules"] if (core.rule_id(r), r.get("row")) == (core.rule_id(rule), rule.get("row"))), rule)
            self._show_view(path or min(files, key=lambda p: (core.is_library(p), p)), now)
            self.origin = origin
            self.view.came_from(bool(origin))
            if origin:
                self.view.pick_line(*origin[0][2:])

        self.with_base(show)

    def _show_view(self, path, rule=None):
        self.list_page.pack_forget()
        self.view.pack(fill="both", expand=True)
        self.show("set")
        self.view.open(path, rule)

    def changed(self):
        """ファイルの画面で設定を変えたとき。手が止まってから 1 回だけ保存する。"""
        if self.pending:
            self.after_cancel(self.pending)
        self.pending = self.after(400, self.store_now)

    # ---- 共通
    def refresh(self):
        s = self.settings
        self.base.set(s["base_ear"] or "元の EAR を選ぶ")
        self._look()
        # 同じファイルの行は、まとめて並べる
        files = list(dict.fromkeys(r["file"] for r in s["rules"]))
        s["rules"].sort(key=lambda r: files.index(r["file"]))
        self.tree.fill(s["rules"], [r.get("enabled", True) for r in s["rules"]], s["places"])
        self._warn()

    def _look(self):
        """元の EAR の更新日時を調べる。つながらない場所だと長く待たされるので、これも裏で行う。"""
        path = self.settings["base_ear"]
        if not path:
            self.info.set("")
        elif self.looks_at is None:
            self.looks_at, box = path, self.looked  # 裏の処理には、画面の部品を持たせない

            def look():
                try:
                    box.put(time.localtime(os.path.getmtime(path)))
                except (OSError, ValueError):
                    box.put(None)

            threading.Thread(target=look, daemon=True).start()
            self.look_job = self.after(20, self._look_end)

    def _look_end(self):
        try:
            t = self.looked.get_nowait()
        except queue.Empty:
            self.look_job = self.after(50, self._look_end)
            return
        path, self.looks_at, self.look_job = self.looks_at, None, None
        if path != self.settings["base_ear"]:  # 調べている間に選び直された
            self._look()
        else:
            self.info.set(time.strftime("%Y/%m/%d %H:%M 更新", t) if t else "⚠ 元の EAR が見つかりません")

    def store(self, later=False):
        """設定を保存する。later なら、連続した操作が終わってから 1 回だけ保存する。"""
        self.refresh()
        if self.pending:
            self.after_cancel(self.pending)
            self.pending = None
        if later:
            self.pending = self.after(400, self.store_now)
        else:
            self.store_now()

    def store_now(self):
        self.pending = None
        try:
            core.save_settings(self.settings_path, self.settings)
        except OSError as e:
            dialogs.showerror("保存できません", "[E68] 設定を保存できません。変更は画面には残っています。\n"
                                 "ツールを置いた場所に書き込めるかを確認し、もう一度操作してください。\n"
                                 f"（{type(e).__name__} {getattr(e, 'winerror', '')}）", parent=self)

    def close(self):
        """片付ける。閉じるのをやめたときは False を返す。"""
        if self.creating and not dialogs.askokcancel(
                "終了の確認", f"EAR の{self.creating}中です。終了すると、残りは{self.creating}されません。", parent=self):
            return False
        self.outputs.commit()
        self.engine.stop(wait=3)  # 書きかけのファイルを消し終わるまで待つ
        if self.pending:
            self.after_cancel(self.pending)
            self.store_now()
        for name in ("poll_job", "foot_job", "draw_job", "look_job", "first_job", "stick_job", "wheel_job"):
            if getattr(self, name):
                self.after_cancel(getattr(self, name))
        self.destroy()
        return True

    # ---- 裏で動かす処理
    def job(self, text, name, args, then, failed=None, total=0, step=None, folders=()):
        """ear_worker の処理を裏で動かし、終わったら then(結果) を呼ぶ。

        failed(文) を渡すと、エラーを知らせる代わりにそれを呼ぶ。total は、数えながら進む処理の数。
        """
        self._start(text, total)
        self.task = then, failed, step
        self.engine.start(name, copy.deepcopy(args), folders)
        self.poll_job = self.after(15, self._poll)

    def _start(self, text, total=0):
        self.working = True
        self.go.state(["disabled"])
        self.undo_button.state(["disabled"])
        self.progress.set(text if total else text + "…")
        self.bar.stop()
        self.bar.configure(mode="determinate" if total else "indeterminate", maximum=total or 100, value=0)
        if not self.foot_job and not self.foot.winfo_manager():
            self.foot_job = self.after(0 if total else 300, self._show_foot)  # すぐ終わる処理では出さない

    def _show_foot(self):
        self.foot_job = None
        self.foot.pack(side="bottom", fill="x", before=self.body)
        if str(self.bar["mode"]) == "indeterminate":
            self.bar.start(15)

    def _idle(self):
        self.working, self.creating = False, ""
        self.task = self.drawing = None
        self.undo_button.state(["!disabled"])
        for name in ("poll_job", "draw_job", "foot_job"):
            if getattr(self, name):
                self.after_cancel(getattr(self, name))
                setattr(self, name, None)
        self.bar.stop()
        self.foot.pack_forget()
        self.go.state(["!disabled"])

    def _poll(self):
        self.poll_job = None
        then, failed, step = self.task
        while True:
            try:
                turn, kind, body = self.engine.events.get_nowait()
            except queue.Empty:
                self.poll_job = self.after(50, self._poll)
                return
            if turn != self.engine.turn:
                continue
            if kind == "step":
                step(body)
                continue
            break
        self._idle()
        if kind == "done":
            self.guard(lambda: then(body))
            return
        message = body[1] if kind == "error" else "[E77] 処理が途中で止まりました。もう一度操作してください。"
        if failed:
            failed(message)
        else:
            dialogs.showerror("エラー", message, parent=self)

    def stop(self):
        """裏の処理をすぐに止める。"""
        self.engine.stop()
        self._idle()

    def cancel(self):
        """「中止」を押したとき。"""
        creating, drawing, done = self.creating, self.drawing, int(float(self.bar["value"]))
        self.stop()
        if creating:
            self.write(f"中止しました。{done} 個目までは終わっています。残りは{creating}していません。", "err")
            self._fill_undo()
        elif drawing:
            self._band("中止したため、途中までの表示です", "warn")
            self._end_diff()

    def _warn(self):
        """作る数と、本番用が入っているか、それぞれの出力先を出し直す。"""
        jobs = self.jobs()
        self.go.configure(text=f"{len(jobs)} 個を作成" if jobs else "作成")
        self._fill_head()
        self.matrix.draw()
        self._fill_outputs()

    def _fill_outputs(self):
        jobs, s = self.jobs(), self.settings
        bad = core.output_errors(s, jobs)
        rows = []
        for i, (env, site, b) in enumerate(jobs):
            rows.append(((env, site, b["name"]), core.job_name(env, site, b), core.own_folder(s, b, env, site) or "",
                         i in bad and bad[i].code != "E72"))  # まだ決めていないだけなら、赤くはしない
        said = next((str(e) for e in bad.values() if e.code != "E72"), "")
        self.outputs.fill(rows, said, "「作るもの」で、作るものを選んでください" if s["places"] else "拠点を登録すると、ここに出力先が出ます")

    def _place_of(self, name):
        return next(b for b in self.settings["places"] if b["name"] == name)

    def edit_output(self, key, folder):
        env, site, name = key
        core.set_folder(self.settings, self._place_of(name), env, site, folder)
        self.store()

    def pick_output(self, key):
        p = dialogs.askdirectory(parent=self)
        if p and not self.working:
            self.edit_output(key, p)

    def write(self, text, tag=""):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n", tag)
        self.log.configure(state="disabled")
        self.log.see("end")

    def show(self, kind):
        """画面を切り替える。kind は set（変更内容）、pick（作るもの）、diff（確認）、out（出力先）、log（記録）。"""
        self.outputs.commit()
        self.page = kind
        self.page_shown.set(kind)
        self._fill_head()
        boxes = {"set": self.set_box, "pick": self.pick_box, "diff": self.diff_box, "out": self.outputs, "log": self.log_box}
        for name, box in boxes.items():
            if name != kind:
                box.grid_remove()
        boxes[kind].grid(row=0, column=0, sticky="nsew")

    def _page_pressed(self):
        """上のボタンを押したとき。「確認」は、中身を調べ終わるまで今の画面のままにする。"""
        want, now = self.page_shown.get(), self.page
        self.page_shown.set(now)
        if self.creating:  # 作成は止めずに、ほかの画面を見られるようにする
            if want != "diff":
                self.show(want)
            return
        if self.drawing:
            self._idle()
        elif self.working:  # 前に押した画面の準備中なら、やめて新しいほうを開く
            self.stop()
        self.origin = self.landing = None
        self.view.came_from(False)
        if want == "diff":
            self.preview()
        elif want == now == "set":  # 開いているファイルから、一覧に戻る
            self.show_list()
        else:
            self.show(want)

    def clear(self):
        self.blank = False
        self.show("log")
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def with_base(self, then, failed=None):
        """元の EAR を（変わっていれば）読み直してから、then(設定ファイル) を呼ぶ。"""
        def got(result):
            self.stamp, self.place = result["stamp"], result["place"]
            if result["rules"] is not None:
                self.settings["rules"] = result["rules"]
                self.store()
            if result["files"] is not None:
                self.files = result["files"]
                self.show_list()  # 開いていたファイルの中身が古くなった
            then(self.files)

        self.job("元の EAR を読み込んでいます", "load", (self.settings, self.stamp), got, failed)

    def _old_rules(self):
        return any(r["type"] in (core.OLD_CODE, core.OLD_NAME) for r in self.settings["rules"])

    def _first(self):
        """開いた直後に元の EAR を読み、以前の形の設定を直して、前に開いていたファイルに戻す。

        元の EAR が開けなければ、知らせずに一覧のままにする。設定は、次に開けたときに直す。
        """
        self.first_job = None

        def done(files=None):
            back, self.back = self.back, None
            if back and files and back["file"] in files:
                page = self.page
                self._show_view(back["file"])
                self.view.pick_at(back.get("line"), back.get("target"))
                self.show(page)
            if self.check_later and files and self.jobs():
                self._preview()
            self.check_later = False

        if self.working:  # もう別の操作を始めている
            self.back, self.check_later = None, False
        else:
            self.with_base(done, failed=lambda message: done())

    # ---- 前に開いていた画面
    def remember(self):
        file = self.back
        if self.view.winfo_manager():
            cur = self.view.cur or {}
            file = {"file": self.view.path, "line": cur.get("line"), "target": cur.get("target")}
        return {"page": "diff" if self.check_later else "pick" if self.page == "log" else self.page, "file": file,
                "picks": sorted(self.picks)}

    def restore(self, view):
        self.picks.update(map(tuple, view.get("picks", ())))
        self._build_picks()
        self._warn()
        page = view["page"] if "page" in view else "set" if view["tab"] else "pick"  # 「作成」と「変更内容」に分かれていたころの形
        self.check_later = page == "diff"  # 中身を調べ終わるまでは、作るものを出しておく
        self.show("pick" if self.check_later else page if page in ("set", "pick", "out") else "set")
        self.back = view["file"]
        if (self.back or self.check_later) and not self.first_job:
            self.first_job = self.after(100, self._first)

    def guard(self, fn):
        """操作中のエラーを画面に出す。"""
        if self.working:
            return None
        try:
            return fn()
        except core.ToolError as e:
            dialogs.showerror("エラー", str(e), parent=self)

    # ---- 作成タブ
    def choose_base(self):
        p = dialogs.askopenfilename(parent=self, filetypes=[("EAR", "*.ear"), ("すべて", "*.*")])
        if p and not self.working:
            self.settings["base_ear"] = os.path.normpath(p)
            self.show_list()
            self.store()

    def jobs(self):
        """選んだもの [(環境, 用途, 拠点)]。"""
        return [(env, site, b) for env, site in ear_make.Matrix.COLUMNS for b in self.settings["places"]
                if (env, site, b["name"]) in self.picks]

    def selection(self):
        self.outputs.commit()
        jobs = self.jobs()
        if not jobs:
            self.show("pick")
        elif not self.settings["base_ear"]:
            self.show("set")
        if not self.settings["places"]:
            raise core.ToolError("E79", "先に、「拠点の一覧」で拠点を登録してください。")
        if not jobs:
            raise core.ToolError("E71", "「作るもの」で、作るものを 1 つ以上選んでください。")
        return jobs

    def preview(self):
        self.guard(self._preview)

    def _preview(self):
        jobs = self.selection()
        self.with_base(lambda files: self.job("変更前後を調べています", "preview", (self.settings, jobs), self._show_preview))

    def _show_preview(self, results):
        self._draw(self._preview_rows(results, {r["file"] for r in self.settings["rules"]}))

    def _preview_rows(self, results, files_used):
        """変更前後を書く。1 行ごとに yield し、ほかの操作に順番を譲れるようにする。"""
        for turn, (env, site, b, diff, notes, error) in enumerate(results):
            self._band(core.job_name(env, site, b) + (f"（{b['code']}）" if b["code"] else ""), "head")
            yield
            if error:
                self._band(f"✕ エラー：{error}", "err")
                continue
            if not diff:
                self._pair("  変更なし（元の EAR と同じ内容です）", tag="info")
            for path in dict.fromkeys([d[0] for d in diff] + [n[0] for n in notes]):
                name = path.split("/")[-1]
                if sum(p.split("/")[-1] == name for p in files_used) > 1:
                    name = path  # 同じ名前のファイルが複数あるときだけ、場所も書く
                self._band(name, "path")
                waiting = [n for n in notes if n[0] == path]
                for _, old, new, key, line, parts in (d for d in diff if d[0] == path):
                    for n in [n for n in waiting if key and n[1] == key]:  # 注意は、関係するキーのすぐ上に出す
                        self._band("⚠ 注意：" + n[2], "warn", (turn, path, None, n[1]))
                        waiting.remove(n)
                    old, new, parts = core.clip_pair(old, new, parts)
                    self._pair("    " + old, "    " + new, parts=parts, link=(turn, path, line, key))
                    yield
                for n in waiting:
                    self._band("⚠ 注意：" + n[2], "warn", (turn, path, None, n[1]))

    def _draw(self, rows):
        """変更前後の欄を書く。量が多くても画面が固まらないよう、少しずつ進める。"""
        self._begin_diff()
        self._start("表示しています")
        self.drawing = rows
        self._draw_some()

    def _draw_some(self):
        self.draw_job = None
        limit = time.perf_counter() + .03
        for _ in self.drawing:
            if time.perf_counter() > limit:
                for t in self.panes:  # 行の高さの計算も少しずつ済ませる。最後にまとめると待たされる
                    self.tk.call(t, "sync")
                self.draw_job = self.after(5, self._draw_some)
                return
        self._idle()
        self._end_diff()

    def _band(self, text, tag, link=None):
        """見出しの帯を書く。ファイル名は左右に、ほかは左に書いて右は帯だけにする。link は、押すと開く登録。"""
        if tag in ("head", "path"):
            right = text if tag == "path" else ""
            self.bands.append((int(self.panes[0].index("end-1c").split(".")[0]), tag, text, right))
            self._pair(text, right, tag)
            return
        # 注意とエラーは、左の欄に入りきらないときだけ折り返す
        font = self.looks[tag]["font"]
        while text:
            n = len(text)
            while n > 1 and font.measure(text[:n]) > self.limit:
                n -= 1
            self._pair(text[:n], "", tag, link=link)
            text = text[n:]

    def _begin_diff(self):
        self.show("diff")
        self._hover(None)
        self.need, self.bands, self.links, self.wheel_left = 0, [], {}, 0
        self.update_idletasks()
        room = self.panes[0].winfo_width() if self.split.fixed else self.split.winfo_width() * .6
        self.limit = max(self.px(200), room - self.px(44))
        for t in self.panes:
            t.configure(state="normal")
            t.delete("1.0", "end")

    def _end_diff(self):
        self.sides.reset()
        for t in self.panes:
            t.configure(state="disabled")
            t.xview("moveto", 0)
            t.yview("moveto", 0)
        if not self.split.fixed:
            self.split.fit()
        for t in self.panes:  # 行の高さの計算を終わらせ、直後のスクロールで左右がずれないようにする
            self.tk.call(t, "sync")
        if self.landing:
            self._land()
        self._stick_later()

    def _pair(self, left, right="", tag="", parts=((), ()), link=None):
        if link:
            self.links[int(self.panes[0].index("end-1c").split(".")[0])] = link
        self.need = max(self.need, self.looks.get(tag, {"font": self.font})["font"].measure(left))
        for t, text, spans in zip(self.panes, (left, right), parts):
            row = int(t.index("end-1c").split(".")[0])
            commented = not tag and text.lstrip()[:1] in ("#", "!")
            t.insert("end", text + "\n", "off" if commented else tag or "line")
            for start, end in spans:
                t.tag_add("part", f"{row}.{start + 4}", f"{row}.{end + 4}")

    def create(self):
        self.guard(self._create)

    def _create(self):
        jobs = self.selection()
        for e in core.output_errors(self.settings, jobs).values():
            self.show("out")
            raise e
        self.with_base(lambda files: self.job("出力先を調べています", "existing", (self.settings, jobs),
                                              lambda exists: self._confirm(jobs, exists)))

    def _confirm(self, jobs, exists):
        active = [r for r in self.settings["rules"] if r.get("enabled", True)]
        notes = [f"{len(jobs)} 個の EAR を作成します。"]
        if any(env == "本番" for env, _, _ in jobs):
            notes.append("【本番用】が含まれています。")
        used = {w["site"] for r in active for x in r.get("rows", ()) for w in x["when"]}
        for site, key, sites in ((core.BACKUP, "backup", core.SITES[:2]), (core.DEPLOY, "deploy", core.SITES)):
            if any(s == site for _, s, _ in jobs) and not used & set(sites) and all(r.get(key) is None for r in active):
                notes.append(f"{site}用の変更が 1 つも登録されていないため、メイン用と同じ内容になります。")
        if exists:
            notes.append(f"作成済みの {len(exists)} 個は上書きされます（中身が変わるものは、前のものを控えに残します）。")
        cells = {(env, site, b["name"]): ("上書き", look.WARN, look.WARN_BACK) if core.job_name(env, site, b) in exists
                 else ("新規", look.INFO, look.RAISED) for env, site, b in jobs}
        if not dialogs.askokcancel("作成の確認", "\n\n".join(notes), parent=self, more=self._chart(cells) if exists else None):
            return
        self.clear()
        folders = {os.path.dirname(core.output_path(self.settings, b, env, site)) for env, site, b in jobs}
        self.job(f"作成中… 0／{len(jobs)} 個", "create", (self.settings, jobs, self.keep), lambda r: self._created(len(jobs), *r),
                 total=len(jobs), step=self._one_created, folders={*folders, self.keep})
        self.creating = "作成"

    def _one_created(self, body):
        ok, text = body
        done = int(float(self.bar["value"])) + 1
        self.bar.configure(value=done)
        self.progress.set(f"{self.creating}中… {done}／{int(float(self.bar['maximum']))} 個")
        self.write(text, "" if ok else "err")

    def _created(self, total, ok, changed, same):
        self.write(f"完了：{total} 個のうち {ok} 個を作成しました。", "head" if ok == total else "err")
        self._fill_undo((changed, same))

    def _chart(self, cells):
        """確認の小窓に置く、拠点と用途の表。文とボタンが画面に収まるように、高さを抑える。"""
        most = max(self.px(140), self.winfo_screenheight() - self.px(470))
        return lambda box: ear_make.Chart(box, self.zoom, cells, most)

    # ---- 上書き前に戻す
    def _fill_undo(self, made=None):
        """最後に上書きした回があれば、入れ替えるボタンを出す。

        made は、作成した直後の (控えを取って上書きした数, 前と同じ内容だった数)。ボタンが今回の分でないときは、そう知らせる。
        """
        changed, same = made or (0, 0)
        try:
            book, problem = ear_keep.read_book(self.keep), ""
        except core.ToolError as e:
            book, problem = None, str(e)
        items = book["items"] if book else []
        if items:
            old = book["now"] == ear_keep.OLD
            self.undo_button.configure(text="作成した EAR に戻す" if old else "上書き前の EAR に戻す")
            self.undo_text.set(f"{self._when(book)} に" + ("上書きした分を、上書き前に戻しました" if old else f" {len(items)} 個を上書きしました"))
            if made and changed and same:
                self.undo_text.set(self.undo_text.get() + f"（ほかの {same} 個は、前と同じ内容）")
            elif made and not changed:
                self.undo_text.set(("今回は、前と同じ内容でした。" if same else "今回は、上書きしていません。") + f"戻せるのは {self._when(book)} の回です")
            self.undo_button.pack(side="right")
        else:
            self.undo_text.set(problem or (f"上書きした {same} 個は、前と同じ内容だったので、戻すものはありません" if same else ""))
            self.undo_button.pack_forget()

    @staticmethod
    def _when(book):
        t = time.strptime(book["time"], "%Y-%m-%d %H:%M")
        return f"{t.tm_mon}月{t.tm_mday}日 {t.tm_hour}:{t.tm_min:02}"

    def undo(self):
        if not self.working:
            self.job("今の EAR を調べています", "undo_look", (self.keep, self.settings["base_ear"]), self._undo_confirm)

    def _undo_confirm(self, found):
        book, states = found
        to = "上書き前の EAR" if ear_keep.target(book) == ear_keep.OLD else "作成した EAR"
        now = "作成した EAR" if to == "上書き前の EAR" else "上書き前の EAR"
        ready = [i["name"] for i, s in zip(book["items"], states) if s == ear_keep.READY]
        rest = [s for s in states if s not in (ear_keep.READY, ear_keep.DONE)]
        looks = {ear_keep.READY: ("戻す", look.WARN, look.WARN_BACK), ear_keep.DONE: ("戻し済み", look.SUB, look.RAISED)}
        chart = self._chart({tuple(i["name"].split("・", 2)): looks.get(s, ("そのまま", look.SUB, look.RAISED))
                             for i, s in zip(book["items"], states)})
        left = f"「そのまま」の {len(rest)} 個は、あとから変わったか、なくなっているため、変えません。"
        if not ready and ear_keep.DONE not in states:
            dialogs.showinfo("戻せるものがありません", left, parent=self, more=chart)
            return
        notes = [f"{self._when(book)} に上書きした EAR のうち、{len(ready)} 個を{to} に戻します。"]
        if any(n.startswith("本番・") for n in ready):
            notes.append("【本番用】が含まれています。")
        if rest:
            notes.append(left)
        if book["added"] and ear_keep.target(book) == ear_keep.OLD:
            notes.append(f"新しく作った {book['added']} 個は、そのまま残ります。")
        notes.append(f"あとから、「{now} に戻す」で今の状態にもできます。")
        if ready and not dialogs.askokcancel(f"{to} に戻す確認", "\n\n".join(notes), parent=self, more=chart):
            return
        if self.blank:
            self.clear()
        total = len(states)
        self.write(f"{to} に戻します。", "head")
        self.job(f"入れ替え中… 0／{total} 個", "undo", (self.keep, self.settings["base_ear"]), lambda r: self._undone(to, *r),
                 total=total, step=self._one_created, folders={self.keep, *(os.path.dirname(i["path"]) for i in book["items"])})
        self.creating = "入れ替え"

    def _undone(self, to, good, bad):
        self.write(f"完了：{good} 個が{to} になりました。" + (f"{bad} 個は失敗しました。もう一度押すと、残りを戻します。" if bad else ""), "err" if bad else "head")
        self._fill_undo()

    # ---- 変更内容
    def selected(self):
        rows = self.tree.rows_of(self.tree.picked())
        if not rows:
            raise core.ToolError("E73", "一覧から行を選んでください。")
        return rows

    def detect(self):
        self.guard(self._detect)

    def _detect(self):
        if not self.settings["places"]:
            raise core.ToolError("E79", "先に、「拠点の一覧」で拠点を登録してください。")
        self.with_base(lambda files: self._choose_found())

    def _choose_found(self):
        chosen = DetectDialog(self, self.settings).run()
        if chosen:
            self.settings["rules"] += chosen
            self.store()

    def open_rule(self):
        """一覧で選んだ登録の場所を開く。ファイルを選んでいれば、そのファイルを開く。"""
        chosen = self.tree.picked()
        if chosen and chosen[0].startswith("f:"):
            self.open_file()
        elif chosen:
            rule = self.settings["rules"][int(chosen[0][1:])]
            self.guard(lambda: self.show_file(rule["file"], rule))

    def open_file(self):
        """一覧で選んでいるファイル（行なら、そのファイル）を開く。なければ最初のファイルを開く。"""
        chosen = self.tree.picked()
        file = chosen and (chosen[0] if chosen[0].startswith("f:") else self.tree.parent(chosen[0]))
        self.guard(lambda: self.show_file(file[2:] if file else None))

    def move_rule(self, step):
        def run():
            self.selected()
            self.tree.shift(step)
        self.guard(run)

    def reordered(self):
        """一覧の並びを設定に反映する。選んだ行は選んだままにする。"""
        order = self.tree.order()
        if self.working and self._old_rules():  # 引き継ぎの途中は変えない
            self.refresh()
            return self._status("読み込みが終わってから、並べ替えてください。")
        chosen = [i if i.startswith("f:") else f"r{order.index(int(i[1:]))}" for i in self.tree.picked()]
        changed = order != list(range(len(order)))
        self.settings["rules"] = [self.settings["rules"][i] for i in order]
        if changed:
            self.store(later=True)
        else:
            self.refresh()
        self.tree.selection_set(chosen)
        if chosen:
            self.tree.reveal(chosen[0])

    def toggle_rules(self, rows):
        if self.working:
            return
        rules = [self.settings["rules"][i] for i in rows]
        value = not all(r.get("enabled", True) for r in rules)
        for r in rules:
            r["enabled"] = value
        chosen = self.tree.picked()
        self.store(later=True)
        self.tree.selection_set([i for i in chosen if self.tree.exists(i)])

    def delete_rule(self):
        def run():
            idx = self.selected()
            if dialogs.askokcancel("削除の確認", f"{len(idx)} 件を変更内容から削除します。", parent=self):
                self.settings["rules"] = [r for i, r in enumerate(self.settings["rules"]) if i not in idx]
                self.store()
        self.guard(run)

    def edit_places(self):
        def run():
            result = PlaceDialog(self, self.settings["places"]).run()
            if not result:
                return
            places, renamed = result
            used = {w["place"] for r in self.settings["rules"] for x in r.get("rows", ()) for w in x["when"]}
            used |= {o["place"] for o in self.settings["outputs"]}
            gone = sorted(used - set(renamed) - {""})
            if gone and not dialogs.askokcancel(
                    "削除の確認", f"{'、'.join(gone)}を使う条件と、決めた出力先も、登録から外れます。", parent=self):
                return
            core.apply_places(self.settings, places, renamed)
            kept = {(env, site, renamed[n]) for env, site, n in self.picks if n in renamed}
            self.picks.clear()
            self.picks.update(kept)
            self._build_picks()
            self.store()
        self.guard(run)

    def export_settings(self):
        def run():
            p = dialogs.asksaveasfilename(parent=self, defaultextension=".json", initialfile="ear-settings.json",
                                             filetypes=[("設定", "*.json")])
            if p:
                try:
                    core.save_settings(p, self.settings)
                except OSError as e:
                    raise core.ToolError("E68", "設定を保存できません。") from e
        self.guard(run)

    def import_settings(self):
        def run():
            p = dialogs.askopenfilename(parent=self, filetypes=[("設定", "*.json")])
            if not p:
                return
            try:
                new = core.load_settings(p)
            except OSError as e:
                raise core.ToolError("E61", "設定ファイルを開けません。") from e
            if dialogs.askokcancel("読み込みの確認", "今の変更内容と拠点の一覧を、選んだファイルのものに置き換えます。", parent=self):
                new["base_ear"] = self.settings["base_ear"] or new["base_ear"]  # 場所は PC ごとに違うので、今のものを優先する
                names = {p["name"] for p in new["places"]}
                new["outputs"] = [o for o in self.settings["outputs"] if o["place"] in names] or new["outputs"]
                self.settings = new
                self._build_picks()
                self.store()
                if self._old_rules():
                    self.first_job = self.after(10, self._first)
        self.guard(run)


def main():
    """単独の窓で開く。設定は、NEKONOTE_DATA がなければ、このファイルと同じ場所に置く。"""
    enable_high_dpi()
    root = tk.Tk()
    tidy(root)
    root.title("EAR 一括作成ツール")
    root.option_add("*Font", ("Yu Gothic UI", 10))
    try:
        tool = Tool(root, os.environ.get("NEKONOTE_DATA") or os.path.dirname(os.path.abspath(__file__)))
    except core.ToolError as e:
        root.withdraw()
        dialogs.showerror("設定を読み込めません", f"{e}\n\n上書きを防ぐため終了します。設定ファイルを確認してください。")
        sys.exit(1)
    width = min(tool.px(1000), root.winfo_screenwidth() - 40)
    height = min(tool.px(700), root.winfo_screenheight() - 120)
    root.geometry(f"{width}x{height}")
    root.minsize(min(tool.px(820), width), min(tool.px(560), height))
    tool.pack(fill="both", expand=True)
    root.protocol("WM_DELETE_WINDOW", lambda: tool.close() and root.destroy())
    root.mainloop()


if __name__ == "__main__":
    main()
