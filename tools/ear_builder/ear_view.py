"""ファイルの変更前と変更後を見ながら、行を押して設定する画面。元のファイルには書き込まない。"""
import bisect
import copy
import tkinter as tk
import tkinter.font as tkfont
import unicodedata
from tkinter import ttk

import ear_core as core
import neko_look as look
import neko_windows as windows
import neko_windows as windows

ANY = "すべて"  # 本番、検証、デプロイのどれでも使うとき
BAD, SUB = look.BAD, look.SUB


def when_text(when):
    return "・".join(x for x in (when["place"], when["env"], when["site"]) if x) or core.ALL_PLACES


def row_text(row):
    """使う拠点を短く表す。なければ空。"""
    return "、".join(map(when_text, row["when"]))


def old_whens(rules):
    """今は選べない、メインやバックアップを使った以前の条件。"""
    return list(dict.fromkeys(when_text(w) for r in rules if r["type"] == core.PICK for row in r["rows"] if not row["keep"]
                              for w in row["when"] if core.use_of(w) not in ("", *core.USES)))


def old_text(whens):
    return f"今は選べない、以前の条件が残っています：{'、'.join(whens)}。選び直してください"


def target_text(rule):
    n = rule["row"]["nth"] if "row" in rule and rule["row"]["of"] > 1 else rule.get("nth")
    return rule.get("target", "") + ("" if n is None else f"（{n + 1} 番目）")


def describe(rule, places):
    """一覧に出す (対象, 内容, 直す必要があるときの知らせ)。"""
    name = target_text(rule)
    if rule["type"] in (core.XML, core.PROP):
        text = rule.get("value", "")
        others = [f"{name}：{rule[k]}" for name, k in ((core.BACKUP, "backup"), (core.DEPLOY, "deploy")) if rule.get(k) is not None]
        if others:
            text = "　".join([f"{core.SITES[0]}：{text}", *others])
        return name, text, ""
    if rule["type"] != core.PICK:
        return name or "（ファイル全体）", "", "以前の設定を引き継げませんでした。開いて選び直してください。"
    text = "　".join(f"{row_text(r)}：{r['value']}" for r in rule["rows"] if r["when"] and not r["keep"])
    state = core.check_rows(rule["rows"], places)
    if state["empty"]:
        return name, text, "使う条件が、まだ 1 つも決まっていません。"
    if state["dup"]:
        return name, text, "2 行以上が当てはまります：" + "、".join(state["dup"])
    if old := old_whens([rule]):
        return name, text, old_text(old)
    return name, text, ""


def text_width(text):
    """全角を 2 と数えた長さ。"""
    return sum(2 if unicodedata.east_asian_width(c) in "WFA" else 1 for c in text)


def shorten(text, width):
    """全角を 2 と数えて、width に収まるように切る。"""
    size = 0
    for i, c in enumerate(text):
        size += 2 if unicodedata.east_asian_width(c) in "WFA" else 1
        if size > width:
            return text[:max(0, i - 1)] + "…"
    return text


def wrap(label):
    """文が欄の幅に入りきらないとき、折り返す。label は fill="x" などで横に広げておく。"""
    label.bind("<Configure>", lambda e: label.configure(wraplength=e.width), add="+")
    return label


class Flow(ttk.Frame):
    """中の部品を左から並べ、幅が足りなければ次の段に折り返す入れ物。横に広げて使う。

    same=True なら、すべて同じ幅にして縦もそろえる。pad は、まわりの余白。least は、段の高さの下限。
    """

    def __init__(self, parent, same=False, pad=0, least=0, **options):
        super().__init__(parent, height=1, **options)
        self.same, self.pad, self.least, self.items, self.job = same, pad, least, [], None
        self.between = round(6 * max(1.0, self.winfo_fpixels("1i") / 96))  # 折り返した段の間
        self.grow, self.most = None, 0  # 余った幅を使って、most まで広げる部品
        self.rules = {}  # 左に区切りの線を引く部品と、その線。段の先頭に来たときは引かない
        self.bind("<Configure>", lambda e: self._arrange())

    def put(self, widget, gap=6, right=False):
        """部品を足す。gap は次の部品との間。right なら、1 段に収まるときだけ右に寄せる。"always" なら、折り返しても寄せる。"""
        self.items.append((widget, gap, right))
        self.again()
        return widget

    def divide(self, widget):
        """widget の左に、区切りの線を引く。"""
        self.rules[widget] = tk.Frame(self, bg=look.EDGE)
        return widget

    def again(self):
        """並べ直す。中の文字が変わったときにも呼ぶ。"""
        if not self.job:
            self.job = self.after_idle(self._first)

    def group(self, gap=6, right=False):
        """離したくない部品をまとめて入れる枠。"""
        return self.put(ttk.Frame(self), gap, right)

    def _first(self):
        self.job = None
        self.update_idletasks()  # 中の部品の大きさが決まるのを待つ
        self._arrange()

    def _arrange(self):
        room = self.winfo_width() - 2 * self.pad
        if room <= 1 or not self.items:
            return
        widest = max(w.winfo_reqwidth() for w, _, _ in self.items)
        sizes = [(widest if self.same else w.winfo_reqwidth()) + gap for w, gap, _ in self.items]
        one = sum(sizes) - self.items[-1][1] <= room
        rows, x = [[]], 0
        for item, size in zip(self.items, sizes):
            if rows[-1] and x + size - item[1] > room:
                rows.append([])
                x = 0
            rows[-1].append((item, x))
            x += size
        y, drawn = 0, set()
        for row in rows:
            (last, gap, _), x = row[-1]
            shift = room - x - (widest if self.same else last.winfo_reqwidth())
            tall = max(self.least, *(w.winfo_reqheight() for (w, _, _), _ in row))
            for n, ((w, _, right), x) in enumerate(row):
                wide = widest if self.same else w.winfo_reqwidth()
                if w is self.grow:
                    wide = max(wide, min(wide + shift, self.most))
                w.place(x=self.pad + x + (shift if right and (one or right == "always") else 0),
                        y=self.pad + y + (tall - w.winfo_reqheight()) // 2, width=min(room, wide))
                if n and w in self.rules:
                    drawn.add(w)
                    left = self.pad + x + (shift if right and (one or right == "always") else 0) - row[n - 1][0][1] // 2
                    self.rules[w].place(x=left, y=self.pad + y + tall // 5, width=max(1, round(self.winfo_fpixels("1i") / 96)), height=tall - 2 * (tall // 5))
            y += tall + self.between
        for w, line in self.rules.items():
            if w not in drawn:
                line.place_forget()
        self.configure(height=y - self.between + 2 * self.pad)


class SideBySide:
    """左右に並べた文字の欄を、横にも一緒に動かす。

    行の長さが違うと動かせる範囲も違うので、割合ではなく位置（ピクセル）で合わせる。短いほうは、端で止まる。
    """

    def __init__(self, panes, bars):
        self.panes, self.at, self.job = panes, 0, None
        for t, bar in zip(panes, bars):
            t.configure(xscrollcommand=bar.set)
            bar.configure(command=lambda *a, t=t: (t.xview(*a), self.follow(t)))
            t.bind("<Shift-MouseWheel>", lambda e, t=t: self._wheel(t, e))
            for name in ("<B1-Motion>", "<KeyPress>"):  # 文字をなぞったり、矢印キーを押したりして動いたとき
                t.bind(name, lambda e, t=t: t.after_idle(self.follow, t), add="+")

    @staticmethod
    def _where(t):
        first, last = t.xview()
        return first * (t.winfo_width() - 2 * int(str(t.cget("padx")))) / (last - first) if last > first else 0

    def _wheel(self, t, event):
        t.xview_scroll(round(-event.delta / 120 * 60), "pixels")
        self.follow(t)
        return "break"

    def follow(self, t):
        """t が今見せている位置に、ほかの欄を合わせる。"""
        self.at = self._where(t)
        self._put([x for x in self.panes if x is not t])

    def later(self):
        """縦に動くと、見えている行の長さが変わって位置がずれることがあるので、合わせ直す。"""
        if not self.job:
            self.job = self.panes[0].after_idle(self._again)

    def _again(self):
        self.job = None
        self._put(self.panes)

    def reset(self):
        self.at = 0

    def _put(self, panes):
        for t in panes:
            move = round(self.at - self._where(t))
            if move:
                t.xview_scroll(move, "pixels")


class Split(tk.Frame):
    """左右に分け、間の柱で幅を変えられる枠。横のスクロールバーも、左右に 1 本ずつ付ける。

    柱を動かす間に中身の大きさを変えると、描き直しで遅れてちらつく。つかんだときに中身を広げておき、
    動かす間は、柱と右の欄をまとめた front の位置だけを変える。別々に動かすと、そのたびに描き直しが起きる。
    holes の中に中身を作り、put で置く。start は、枠の幅を受け取って最初の柱の位置を返す。自分で動かした柱は fixed になる。
    """

    def __init__(self, parent, zoom, titles, start, about):
        super().__init__(parent, bg=look.BACK, width=round(500 * zoom), height=round(200 * zoom))
        self.start, self.thick = start, round(8 * zoom)
        self.least, self.room = round(120 * zoom), round(200 * zoom)
        self.at, self.across, self.fixed = 0, 0, False
        self.held = None  # 動かしている間の、つかんだ場所
        self.sides, self.holes, self.bars, self.inside = [], [], [], [None, None]
        self.front = tk.Frame(self, bg=look.BACK)
        for title, under in zip(titles, (self, self.front)):
            side = ttk.Frame(under)
            look.tip(ttk.Label(side, text=title, foreground=look.SUB), about).pack(anchor="w", padx=4, pady=2)
            hole = tk.Frame(side, bg=look.DEEP)
            hole.pack(fill="both", expand=True)
            self.sides.append(side)
            self.holes.append(hole)
            self.bars.append(ttk.Scrollbar(under, orient="horizontal"))
        self.bar = tk.Frame(self.front, bg=look.EDGE, cursor="sb_h_double_arrow")
        self.bar.place(x=0, y=0, width=self.thick, relheight=1)
        self.front.lift()  # 広げた左の上に重ねる
        self.bind("<Configure>", self._resized)
        self.bar.bind("<Enter>", lambda e: self.bar.configure(bg=look.LIT))
        self.bar.bind("<Leave>", lambda e: self.bar.configure(bg=look.EDGE if self.held is None else look.LIT))
        self.bar.bind("<Button-1>", self._hold)
        self.bar.bind("<B1-Motion>", self._drag)
        self.bar.bind("<ButtonRelease-1>", self._drop)
        self.bar.bind("<Double-Button-1>", lambda e: self.after_idle(self.fit))

    def put(self, i, widget, then=None):
        """i 番目（左が 0）に中身を置く。横に動いたら then(始まり) を呼ぶ。"""
        def moved(first, last):
            if self.held is None:  # 広げている間の長さは、見えている長さと違う
                self.bars[i].set(first, last)
            if then:
                then(first)
        self.inside[i] = widget
        widget.configure(xscrollcommand=moved)
        widget.place(x=0, y=0, relwidth=1, relheight=1)

    def fit(self):
        """柱を最初の位置に戻す。"""
        self.fixed = False
        self._move(self.start(self.winfo_width()))

    def _resized(self, event):
        """自分で動かした柱は、入りきる間はそのままにする。"""
        if event.width != self.across:
            self.across = event.width
            if not self.fixed or self.at > event.width - self.room:
                self.fit()
        self._move(self.at)

    def _move(self, at):
        across, tall = self.winfo_width(), self.bars[0].winfo_reqheight()
        self.at = at = round(max(self.least, min(at, across - self.thick - self.least)))
        if self.held is not None:
            self.front.place_configure(x=at)
            return
        self.front.place(x=at, y=0, width=across - at, relheight=1)
        for side, bar, x, wide in zip(self.sides, self.bars, (0, self.thick), (at, across - at - self.thick)):
            side.place(x=x, y=0, width=wide, relheight=1, height=-tall)
            bar.place(x=x, rely=1, y=-tall, width=wide, height=tall)

    def _hold(self, event):
        self.held = event.x
        self.front.place_configure(width=self.across)
        for side, w in zip(self.sides, self.inside):
            side.place_configure(width=self.across)
            (first, last), wide = w.xview(), w.winfo_width()
            if first > 0:  # 横に動かしてあるときは、中身の終わりまで。それより広げると、横の位置がずれる
                wide = max(wide, round(wide * (1 - first) / (last - first)))
            else:
                wide = self.across
            w.place_configure(relwidth=0, width=wide)
        self.update_idletasks()

    def _drag(self, event):
        if self.held is None:
            return
        if event.x_root - self.winfo_rootx() - self.held != self.at:
            self.fixed = True
            windows.next_frame()
            self._move(self.winfo_pointerx() - self.winfo_rootx() - self.held)  # 待つ間に動いた分も合わせる
            self.update_idletasks()

    def _drop(self, event):
        if self.held is None:
            return
        self.held = None
        self._move(self.at)
        self.update_idletasks()  # 先に枠を縮める。中身と同時に変えると、一度広がって横の位置がずれる
        for w in self.inside:
            w.place_configure(relwidth=1, width=0)
        self.update_idletasks()
        over = self.winfo_containing(*self.winfo_pointerxy()) is self.bar
        self.bar.configure(bg=look.LIT if over else look.EDGE)
        for w, bar in zip(self.inside, self.bars):
            bar.set(*w.xview())


class Scroll(ttk.Frame):
    """中身（body）が入りきらないとき、縦に動かせる入れ物。"""

    def __init__(self, parent, height):
        super().__init__(parent)
        color = ttk.Style(self).lookup("TFrame", "background")
        self.canvas = tk.Canvas(self, height=height, highlightthickness=0, background=color)
        self.scrollbar = ttk.Scrollbar(self, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self._moved)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.old = None  # 作り直している間、画面に出したままにしておくもの
        self.window, self.body = self._make(0)
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.window, width=e.width))

    def _make(self, y):
        body = ttk.Frame(self.canvas)
        body.bind("<Configure>", lambda e: self._sized() if body is self.body and not self.old else None)
        return self.canvas.create_window(0, y, anchor="nw", window=body, width=max(1, self.canvas.winfo_width())), body

    def _sized(self):
        self.canvas.configure(scrollregion=(0, 0, self.body.winfo_width(), self.body.winfo_height()))

    def renew(self):
        """中身を作り直し始める。新しい body は見えないところに置き、swap までは今のものを出しておく。"""
        if self.old:  # 前の作り直しが途中で止まっている
            self.canvas.delete(self.window)
            self.body.destroy()
        else:
            self.old = self.window, self.body
        self.window, self.body = self._make(-20000)

    def swap(self):
        """作り終えた中身に、一度に入れ替える。並べている途中を見せない。"""
        self.update_idletasks()
        with windows.still(self.canvas.winfo_id(), self.canvas.winfo_id()) as draw:
            (window, body), self.old = self.old, None
            self.canvas.coords(self.window, 0, 0)
            self.canvas.delete(window)
            body.destroy()
            self._sized()
            self.canvas.yview_moveto(0)
            self.update_idletasks()
            draw()
            while self.tk.dooneevent(tk._tkinter.WINDOW_EVENTS | tk._tkinter.IDLE_EVENTS | tk._tkinter.DONT_WAIT):
                pass  # 部品を全部描き終えるまで待つ

    def _moved(self, first, last):
        self.scrollbar.set(first, last)

    def listen(self):
        """中の部品の上でもホイールが効くようにする。部品を作り直したら呼ぶ。"""
        def bind(w):
            w.bind("<MouseWheel>", self._wheel)
            for child in w.winfo_children():
                bind(child)
        bind(self.canvas)

    def _wheel(self, event):
        if self.canvas.yview() != (0.0, 1.0):
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"  # 選択欄の上で回しても、選んだものが変わらないようにする


class FileView(ttk.Frame):
    """tool は、settings・files・place（元の EAR の拠点名）・px・changed() を持つ画面。"""

    def __init__(self, parent, tool, on_back):
        super().__init__(parent)
        self.tool, self.px = tool, tool.px
        self.path, self.cur = "", None
        self.chosen, self.anchor = [], None  # 選んでいる場所すべて（cur も含む）と、Shift で範囲を選ぶときの始まり
        self.skip = False  # Ctrl や Shift を押しながら押したので、ボタンを離したときは何もしない
        self.lines, self.shown, self.spots = [], [], {}
        self.hits, self.hit = [], None  # 検索で見つかった場所と、今見ているのが何番目か
        self.removed = core.Removed()  # 登録を外したとき、並びのどこにあったか
        self.vars, self.kind, self.message = [], None, None  # 下の設定欄が使っているもの
        self.kept = {}  # 登録を外したルール。もう一度登録したときに、入れた内容を戻す
        self._build(on_back)

    # ---- 画面の組み立て
    def _build(self, on_back):
        line = Flow(self)
        line.pack(fill="x", pady=(0, 8))
        box = line.grow = line.group(gap=self.px(20))
        self.head = line
        self.to_list = look.button(box, "back", "一覧に戻る", on_back)
        self.to_check = look.button(box, "back", "確認に戻る", on_back, "確認に戻る")
        self.to_list.pack(side="left")
        look.rule(box, gap=6)
        self.name = tk.StringVar()
        self.names = ttk.Combobox(box, textvariable=self.name, state="readonly", width=30)
        self.names.bind("<<ComboboxSelected>>", lambda e: self.open(self.paths[self.names.current()]))
        # 検索と同じように、動かすもののすぐ右に上下を並べる。どちらも、一覧や選択欄に並んでいる順
        look.button(box, "down", "1 つ下の登録", lambda: self.step(1)).pack(side="right")
        look.button(box, "up", "1 つ上の登録", lambda: self.step(-1)).pack(side="right", padx=self.px(4))
        ttk.Label(box, text="登録", foreground=SUB).pack(side="right")
        look.rule(box, "right")
        look.button(box, "down", "1 つ下のファイル", lambda: self.step_file(1)).pack(side="right")
        look.button(box, "up", "1 つ上のファイル", lambda: self.step_file(-1)).pack(side="right", padx=self.px(4))
        self.names.pack(side="left", fill="x", expand=True)
        look.tip(self.names, lambda: (self.name.get(), (0, 0, self.names.winfo_width(), self.names.winfo_height())))

        box = shown_for = line.divide(line.group(gap=self.px(20), right="always"))
        look.tip(ttk.Label(box, image=look.icon(self, "eye")), "変更後に表示する拠点・環境・用途").pack(side="left")
        self.where = {}
        for key, values, width in (("place", (), 6), ("env", core.ENVS, 4), ("site", core.SITES, 9)):
            var = self.where[key] = tk.StringVar(value=core.FIRST_ENV if key == "env" else values[0] if values else "")
            pick = ttk.Combobox(box, textvariable=var, values=values, state="readonly", width=width)
            pick.pack(side="left", padx=(self.px(6), 0))
            pick.bind("<<ComboboxSelected>>", lambda e: self.update_after())
            if key == "place":
                self.place_box = pick

        box = line.divide(line.group(right="always"))
        ruler = ttk.Frame(box, height=0)  # 「変更後に表示する拠点…」と同じ幅にして、左のアイコンの位置をそろえる
        ruler.pack(side="bottom")
        shown_for.bind("<Configure>", lambda e: (ruler.configure(width=e.width), line.again()))
        look.tip(ttk.Label(box, image=look.icon(self, "search")), "ファイルの中を検索").pack(side="left")
        self.word, self.count = tk.StringVar(), tk.StringVar()
        entry = ttk.Entry(box, textvariable=self.word, width=12)
        entry.pack(side="left", padx=self.px(6), fill="x", expand=True)
        entry.bind("<Return>", lambda e: self.search())
        entry.bind("<Shift-Return>", lambda e: self.search(-1))
        shown = tk.Label(entry, textvariable=self.count, bg=look.RAISED, fg=SUB, font=(look.FONT, 9), cursor="xterm")  # 件数は、欄の右端に重ねる
        shown.bind("<Button-1>", lambda e: entry.focus_set())
        self.count.trace_add("write", lambda *_: shown.place(relx=1, x=-self.px(6), rely=.5, anchor="e") if self.count.get() else shown.place_forget())
        look.button(box, "up", "前へ（Shift+Enter）", lambda: self.search(-1)).pack(side="left")
        look.button(box, "down", "次へ（Enter）", self.search).pack(side="left", padx=(self.px(4), 0))
        self.word.trace_add("write", lambda *_: self.find_hits())

        self.note = tk.StringVar()
        self.note_label = ttk.Label(self, textvariable=self.note)
        wrap(self.note_label).pack(side="bottom", fill="x", pady=(6, 0))
        self.panel = Scroll(self, self.px(182))
        self.panel.pack(side="bottom", fill="x", pady=(8, 0))
        self._build_panes()

    def came_from(self, check):
        """戻る先を、「確認」か一覧に切り替える。"""
        now, other = (self.to_check, self.to_list) if check else (self.to_list, self.to_check)
        if not now.winfo_manager():
            now.pack(side="left", before=other)
            other.pack_forget()
            self.head.again()

    def _build_panes(self):
        area = ttk.Frame(self)
        area.pack(fill="both", expand=True)
        area.rowconfigure(1, weight=1)
        font = tkfont.Font(family="BIZ UDGothic", size=10)
        self.font = font
        self.bar = ttk.Scrollbar(area, command=lambda *a: [t.yview(*a) for t in self.panes])
        self.bar.grid(row=1, column=4, sticky="ns")
        self.panes, bars = [], []
        for col, (title, width) in enumerate((("", 5), ("変更前", 20), ("", 6), ("変更後", 20))):
            wide = col in (1, 3)
            area.columnconfigure(col, weight=1 if wide else 0, uniform="wide" if wide else "")
            ttk.Label(area, text=title, foreground=SUB).grid(row=0, column=col, sticky="w", padx=4)
            t = tk.Text(area, wrap="none", state="disabled", font=font, width=width, height=6, borderwidth=0, cursor="arrow",
                        spacing1=self.px(2), spacing3=self.px(2), padx=0, background=look.DEEP if wide else "#30333b", foreground=look.TEXT if col else look.OFF,
                        highlightthickness=0, takefocus=0)
            t.grid(row=1, column=col, sticky="nsew")
            if wide:
                bars.append(ttk.Scrollbar(area, orient="horizontal"))
                bars[-1].grid(row=2, column=col, sticky="ew")
            t.configure(yscrollcommand=self._moved)
            # 列の境目で色が途切れないよう、欄の余白ではなく行の余白を使う
            t.tag_configure("base", lmargin1=self.px(4) if wide else 0)
            t.tag_configure("set", background=look.SET_LINE, lmargincolor=look.SET_LINE)
            t.tag_configure("off", foreground=look.OFF)
            t.tag_configure("cur", background="#634753", lmargincolor="#634753")
            line = look.OLD_LINE if col == 1 else look.NEW_LINE
            t.tag_configure("changed", background=line, lmargincolor=line)
            t.tag_configure("part", background=look.OLD_PART if col == 1 else look.NEW_PART, foreground=look.TEXT)
            t.tag_configure("found", background="#5d543c")
            t.tag_configure("hit", background="#8f783a")
            t.tag_configure("mark", foreground=look.MAIN)
            t.tag_configure("maybe", foreground=look.WARN)
            t.tag_configure("bad", foreground=BAD)
            t.tag_raise("sel")
            t.bind("<MouseWheel>", self._wheel)
            t.bind("<ButtonRelease-1>", self._click)
            for key, kind in (("Control", "add"), ("Shift", "range")):
                t.bind(f"<{key}-Button-1>", lambda e, k=kind: self._more(e, k))
                t.bind(f"<{key}-B1-Motion>", lambda e: "break")
            self.panes.append(t)
        self.nums, self.left, self.marks, self.right = self.panes
        for tag in ("mark", "maybe", "bad", "off"):
            self.marks.tag_configure(tag, justify="center")
        self.sides = SideBySide((self.left, self.right), bars)

    def _moved(self, first, last):
        self.bar.set(first, last)
        self.sides.later()
        for t in self.panes:
            if t.yview()[0] != float(first):
                t.yview("moveto", first)

    def _wheel(self, event):
        for t in self.panes:
            t.yview_scroll(round(-event.delta / 120 * self.px(60)), "pixels")
        return "break"

    # ---- ファイルを開く
    def open(self, path, rule=None):
        """ファイルを表示する。rule を渡すと、その場所を選ぶ。"""
        files = self.tool.files
        self.paths = sorted(files, key=lambda p: (core.is_library(p), p))
        self.names["values"] = labels = [self._label(p) for p in self.paths]
        font = tkfont.Font(font=self.names.cget("font"))
        self.head.most = max(map(font.measure, labels), default=0) + self.px(345)  # 前後のボタンの分も含む
        self.head.again()
        places = [p["name"] for p in self.tool.settings["places"]]
        self.place_box["values"] = places
        if self.where["place"].get() not in places:
            self.where["place"].set(places[0] if places else "")
        self.cur, self.chosen = None, []
        if path not in files:
            self.path, self.text = path, ""
            self.name.set(self._label(path))
            problem = "[E64] EAR の中に、このファイルがありません。"
        else:
            self.path = path
            self.names.current(self.paths.index(path))
            try:
                self.text, problem = core.decode(files[path], path.lower().endswith(".xml"))[0], ""
            except core.ToolError as e:
                self.text, problem = "", str(e)
        self._find_spots()
        self._fill()
        self.find_hits()
        self._link()
        if rule:
            mine = self._spots_of(rule)
            self.pick(next((s for s in mine if s["on"]), mine[0] if mine else None))
            if not self.cur and not problem:
                problem = f"「{target_text(rule)}」が、このファイルに見つかりません。"
        else:
            self.pick(None)
        self.say(problem, bool(problem))

    @staticmethod
    def _label(path):
        folder, _, name = path.rpartition("/")
        return f"{name}　（{folder}）" if folder else name

    def _find_spots(self):
        """押して選べる場所を、行ごとに調べる。"""
        self.lines = [x.rstrip("\r\n") for x in core.split_lines(self.text)]
        self.spots, self.secs, self.maybe = {}, [], set()
        if self.path.lower().endswith(".xml"):
            starts = [0]
            for x in core.split_lines(self.text):
                starts.append(starts[-1] + len(x))
            for s in core.xml_spots(self.text):
                line = bisect.bisect_right(starts, s["start"]) - 1
                self.spots.setdefault(line, []).append(
                    {**s, "line": line, "from": s["start"] - starts[line], "to": s["end"] - starts[line], "on": True})
        else:
            lines = core.parse_props(self.text)
            self.secs = core.sections(lines)
            self.row_line = {id(ln): i for i, ln in enumerate(lines)}
            for key in core.by_key(self.secs):
                for n, (_, _, ln) in enumerate(core.key_rows(self.secs, key)):
                    i = self.row_line[id(ln)]
                    self.spots[i] = [{"target": key, "value": ln.value, "line": i, "error": "", "on": ln.kind == "kv", "row": n}]
            self.prop_lines = lines
        self.by_target = {}
        for i in sorted(self.spots):
            for spot in self.spots[i]:
                self.by_target.setdefault(spot["target"], []).append(spot)
        s = self.tool.settings
        place = next((p for p in s["places"] if p["name"] == self.tool.place), None)
        if place and self.text:
            found = core.detect({self.path: self.tool.files[self.path]}, place, s["places"])
            self.maybe = {self._id(s) for r in found for s in self._spots_of(r)}

    def _every(self):
        return [s for i in sorted(self.spots) for s in self.spots[i]]

    def _mates(self, spot):
        """同じキーやタグの場所。"""
        return self.by_target[spot["target"]]

    def _fill(self):
        self.shown = list(self.lines)
        self.sides.reset()
        self.marks.configure(width=6)
        for t, rows in ((self.nums, [f"{i:>4}" for i in range(1, len(self.lines) + 1)]), (self.left, self.lines),
                        (self.marks, [""] * len(self.lines)), (self.right, self.lines)):
            t.configure(state="normal")
            t.delete("1.0", "end")
            t.insert("end", "\n".join(map(core.clip, rows)))
            if t in (self.left, self.right):
                t.tag_add("base", "1.0", "end")
                for i, x in enumerate(rows):
                    self._gray(t, i, x)
            t.configure(state="disabled")
            t.xview("moveto", 0)
            t.yview("moveto", 0)
        self.shown_marks = [("", "", False)] * len(self.lines)  # (印, 印の色, 設定した行か)

    def _gray(self, t, i, text):
        if not self.path.lower().endswith(".xml") and text.lstrip()[:1] in ("#", "!"):
            t.tag_add("off", f"{i + 1}.0", f"{i + 1}.end")

    # ---- 選ぶ
    def _spots_of(self, rule):
        """ルールが変える場所。どの行のことか決められないルールは、そのキーのすべての行とみなす。"""
        mates = self.by_target.get(rule.get("target"), []) if rule["file"] == self.path else []
        if not mates or "row" not in mates[0]:
            return [s for s in mates if s["nth"] == rule.get("nth", 0)]
        if rule["type"] == core.PROP:
            try:
                line = self.row_line[id(core.prop_line(self.prop_lines, rule))]
                return [s for s in mates if s["line"] == line]
            except core.ToolError:
                return [s for s in mates if "row" not in rule or rule["row"]["nth"] == s["row"]]
        if rule["type"] == core.PICK and core.is_current(rule, self.secs):
            rows = self._row_map(rule)
            return [s for s in mates if not rows[s["line"]]["keep"]]
        return mates

    def _link(self):
        """登録と場所を結び付ける。登録を変えるたびに呼ぶ。"""
        self.owner = {}
        for r in self.tool.settings["rules"]:
            for s in self._spots_of(r):
                self.owner.setdefault(self._id(s), r)

    @staticmethod
    def _id(spot):
        return spot["target"], spot.get("nth", 0), spot["line"]

    def rule(self, spot=None):
        """その場所に登録されているルール。"""
        spot = spot or self.cur
        return self.owner.get(self._id(spot)) if spot else None

    def _click(self, event):
        if self.skip:
            self.skip = False
            return
        if event.widget.tag_ranges("sel"):  # 文字をなぞったときは、選び直さない
            return
        found = self._under(event)
        if found:
            self.pick(found)

    def _under(self, event):
        """マウスの下の、選べる場所。"""
        line, col = map(int, event.widget.index(f"@{event.x},{event.y}").split("."))
        found = self.spots.get(line - 1, [])
        if len(found) > 1 and event.widget is self.left:  # 1 行に複数のタグがあれば、押した位置で決める
            found = [s for s in found if s["from"] <= col < s["to"]] or found
        return found[0] if found else None

    def _more(self, event, kind):
        """Ctrl なら 1 か所ずつ選んだり外したりし、Shift なら始まりからそこまでをまとめて選ぶ。"""
        self.skip = True
        event.widget.tag_remove("sel", "1.0", "end")
        spot = self._under(event)
        if spot and not self.cur:
            self.pick(spot)
        elif spot and kind == "add":
            left = [s for s in self.chosen if s is not spot]
            if len(left) == len(self.chosen):
                left.append(spot)
            self.anchor = spot
            self._choose(left, left[-1] if left else None)
        elif spot:
            low, high = sorted((self.anchor["line"], spot["line"]))
            self._choose([s for s in self._every() if low <= s["line"] <= high and (not s["error"] or self.rule(s))] or [spot], None)
        return "break"

    def pick(self, spot):
        """1 か所だけを選ぶ。"""
        self.anchor = spot
        self._choose([spot] if spot else [], spot)
        if spot:
            self._see(spot["line"])

    def _choose(self, spots, cur):
        """spots を選ぶ。cur は、前や次へ移るときの基準になる場所。"""
        self.say("")  # 前に選んでいた行の知らせを消す
        self.chosen = sorted(spots, key=lambda s: (s["line"], s.get("from", 0)))
        self.cur = cur or (self.anchor if self.anchor in self.chosen else self.chosen[0] if self.chosen else None)
        for t in self.panes:
            t.tag_remove("cur", "1.0", "end")
            for s in self.chosen:
                self._paint(t, s["line"])
        self.message = None
        self.update_after()
        self.build_panel()

    def pick_at(self, line, target):
        """前に選んでいた行を選ぶ。その行になければ、同じキーやタグの最初の行を選ぶ。"""
        every = [s for s in self._every() if s["target"] == target]
        spot = next((s for s in every if s["line"] == line), every[0] if every else None)
        if spot:
            self.pick(spot)

    def pick_line(self, line, target=None):
        """その行を変えている登録の場所を選ぶ。line が None なら、target の最初の登録。

        値が何行にもわたるときは、変わった行より前にある登録の場所がそれにあたる。
        """
        mine = [s for s in self._every() if self.rule(s)]
        if line is None:
            found = [s for s in mine if s["target"] == target][:1]
        else:
            found = [s for s in mine if s["line"] == line] or sorted((s for s in mine if s["line"] < line), key=lambda s: s["line"])[-1:]
        if found:
            self.pick(found[0])

    def _paint(self, t, line):
        """設定した行と、選んでいる行に色を付ける。書き直した行にも付け直す。"""
        t.tag_add("base", f"{line + 1}.0", f"{line + 2}.0")
        if self.shown_marks[line][2]:
            t.tag_add("set", f"{line + 1}.0", f"{line + 2}.0")
        if any(s["line"] == line for s in self.chosen):
            t.tag_add("cur", f"{line + 1}.0", f"{line + 2}.0")

    def _see(self, line):
        """その行が見えていなければ、上下に少し余裕を持たせて見せる。"""
        self.update_idletasks()
        if not self.left.dlineinfo(f"{line + 1}.0"):
            for t in self.panes:
                t.yview(max(0, line - 4))

    def step(self, move):
        """前や次の登録に移る。別のファイルでもそのまま開く。"""
        rules = [r for r in self.tool.settings["rules"] if r["file"] in self.tool.files]
        if not rules:
            return self.say("まだ何も登録していません。")
        now = self.rule()
        at = next((i for i, r in enumerate(rules) if r is now), None)
        if at is None:  # 今の行が未登録なら、同じファイルの登録から始める
            near = [i for i, r in enumerate(rules) if r["file"] == self.path] or list(range(len(rules)))
            new = near[0] if move > 0 else near[-1]
        else:
            new = (at + move) % len(rules)
        self.open(rules[new]["file"], rules[new])

    def step_file(self, move):
        """前や次のファイルに移る。順番は、ファイル名の選択欄と同じ。端まで行ったら、反対の端に戻る。"""
        if not self.paths:
            return
        at = self.paths.index(self.path) if self.path in self.paths else -1 if move > 0 else 0
        self.open(self.paths[(at + move) % len(self.paths)])

    def same_next(self):
        """同じキーやタグの、次の行に移る。"""
        mates = self._mates(self.cur)
        self.pick(mates[(mates.index(self.cur) + 1) % len(mates)])

    def find_hits(self):
        """検索の言葉が見つかった場所を調べ、件数を出して、薄く色を付ける。まだ移動はしない。"""
        self.hit = None
        self._show_hits()

    def _show_hits(self):
        """変更前と変更後の両方で探す。同じ行の同じ順番のものは、左右で 1 件と数える。"""
        now = self.hits[self.hit][:2] if self.hit is not None else None
        pairs = {}
        for side, lines in enumerate((self.lines, self.shown)):
            count = {}
            for line, start, end in core.find_all(lines, self.word.get()):
                n = count[line] = count.get(line, -1) + 1
                pairs.setdefault((line, n), [None, None])[side] = start, end
        self.hits = [(*key, *pairs[key]) for key in sorted(pairs)]
        self.hit = next((i for i, h in enumerate(self.hits) if h[:2] == now), None)
        for side, t in enumerate((self.left, self.right)):
            t.tag_remove("found", "1.0", "end")
            t.tag_remove("hit", "1.0", "end")
            for i, h in enumerate(self.hits):
                if h[2 + side]:
                    t.tag_add("hit" if i == self.hit else "found", *(f"{h[0] + 1}.{x}" for x in h[2 + side]))
        total = len(self.hits)
        self.count.set("" if not self.word.get() else f"{total} 件" if self.hit is None else f"{self.hit + 1}/{total} 件")

    def search(self, move=1):
        """次（move=1）や前（move=-1）に見つかった場所へ移る。端まで行ったら、反対の端に戻る。"""
        if not self.hits:
            return
        self.hit = (0 if move > 0 else len(self.hits) - 1) if self.hit is None else (self.hit + move) % len(self.hits)
        line, _, before, after = self.hits[self.hit]
        spots = self.spots.get(line)
        if spots:
            spot = next((s for s in spots if before and "from" in s and s["from"] <= before[0] < s["to"]), spots[0])
            if self.chosen != [spot]:  # 同じ場所の中で移るだけなら、下の設定は作り直さない
                self.pick(spot)
        self._show_hits()
        self._see(line)
        t = self.left if before else self.right
        t.see(f"{line + 1}.{(before or after)[0]}")
        self.update_idletasks()
        self.sides.follow(t)

    def say(self, text, bad=False):
        self.note.set("⚠ " * bad + text if text else "")
        self.note_label.configure(foreground=BAD if bad else SUB)

    # ---- 変更後と印
    def _place(self):
        return next((p for p in self.tool.settings["places"] if p["name"] == self.where["place"].get()), None)

    def update_after(self):
        """変更後と、行の印と、下の知らせを新しくする。変わった行だけを描き直す。"""
        rules = [r for r in self.tool.settings["rules"] if r["file"] == self.path]
        self._link()
        place, new, self.errors, self.notes = self._place(), self.text, {}, {}
        if place and self.text:
            new, errors, notes = core.edit_text(self.text, rules, place, self.where["env"].get(), self.where["site"].get())
            self.errors = {id(rules[i]): str(e) for i, e in errors.items()}
            self.notes = {id(rules[i]): x for i, x in notes.items()}
        after = core.line_pairs(self.text, new)[1]
        self.right.configure(state="normal")
        for i, (a, b) in enumerate(zip(self.shown, after)):
            if a != b:
                at, end = f"{i + 1}.0", f"{i + 1}.end"
                self.right.replace(at, end, core.clip(b)) if a else self.right.insert(at, core.clip(b))
                self.right.tag_remove("off", at, end)
                self._gray(self.right, i, b)
                for t, spans in zip((self.left, self.right), core.changed_parts(core.clip(self.lines[i]), core.clip(b))):
                    t.tag_remove("changed", at, end)
                    t.tag_remove("part", at, end)
                    if b != self.lines[i]:
                        t.tag_add("changed", at, end)
                    for first, last in spans:
                        t.tag_add("part", f"{i + 1}.{first}", f"{i + 1}.{last}")
                self._paint(self.right, i)
        self.right.configure(state="disabled")
        self.shown = after
        if self.word.get():
            self._show_hits()
        self._update_marks()
        self._update_message()

    def _update_marks(self):
        rows = {id(r): self._row_map(r) for r in self.owner.values() if r["type"] == core.PICK}
        used = {r.get("target") for r in self.owner.values()}
        self.marks.configure(state="normal")
        wide = self.marks.cget("width")  # 書くことに合わせて広げる。操作のたびに動かないように、狭くはしない
        for i, spots in self.spots.items():
            text = tag = ""
            for s in spots:
                r = self.rule(s)
                if r is None:
                    if self._id(s) in self.maybe and not text and ("row" not in s or s["target"] not in used):
                        text, tag = "候補", "maybe"
                    continue
                tag = "bad" if id(r) in self.errors or r["type"] in (core.OLD_CODE, core.OLD_NAME) else "mark"
                text = "変更"
                if r["type"] == core.PICK:
                    text = row_text(rows[id(r)][i]) or "条件なし" * (tag == "bad") if i in rows[id(r)] else "行が変わった"
                if not r.get("enabled", True):
                    text, tag = "無効", "off"
                break
            new = shorten(text, 13), tag, tag in ("mark", "bad")
            wide = max(wide, text_width(new[0]) + 2)
            if new != self.shown_marks[i]:
                self.marks.replace(f"{i + 1}.0", f"{i + 1}.end", new[0]) if self.shown_marks[i][0] else self.marks.insert(f"{i + 1}.0", new[0])
                for t in ("mark", "maybe", "bad", "off"):
                    self.marks.tag_remove(t, f"{i + 1}.0", f"{i + 1}.end")
                if new[0]:
                    self.marks.tag_add(tag, f"{i + 1}.0", f"{i + 1}.end")
                self.shown_marks[i] = new
                for t in self.panes:
                    if not new[2]:
                        t.tag_remove("set", f"{i + 1}.0", f"{i + 2}.0")
                    self._paint(t, i)
        self.marks.configure(state="disabled", width=wide)

    def _row_map(self, rule):
        """{ファイルの行: ルールの中の行}。元の EAR が変わって合わない行は含まない。"""
        saved = {}
        for r in rule["rows"]:
            saved.setdefault((r["head"], r["desc"], r["value"]), []).append(r)
        out = {}
        for title, desc, ln in core.key_rows(self.secs, rule["target"]):
            rows = saved.get((title, desc, ln.value))
            if rows:
                out[self.row_line[id(ln)]] = rows.pop(0)
        return out

    # ---- 下の設定欄
    def build_panel(self):
        """下の設定欄を作り直す。見えないところで作り終えてから入れ替え、途中を見せない。"""
        before = self.vars, self.kind  # 入れ替えるまで持っておく。なくすと、今出ている欄の中身が消える
        self.panel.renew()
        self._fill_panel()
        self._update_message()
        self.panel.swap()
        del before

    def _fill_panel(self):
        body, cur = self.panel.body, self.cur
        self.message = None
        if not cur:
            wrap(ttk.Label(body, foreground=SUB, text="変えたい行を押してください。Ctrl や Shift を押しながら押すと、まとめて選べます。" if self.spots else "このファイルに、変えられる行はありません。"
                           )).pack(fill="x", pady=6)
            return
        if len(self.chosen) > 1:
            return self._many_panel()
        rule = self.rule()
        # 名前は長さがまちまちなので段を分け、選択肢がいつも同じ場所に来るようにする
        head = self._line()
        name = target_text({"target": cur["target"], **({"nth": cur["nth"]} if cur.get("of", 1) > 1 else {})})
        head.put(ttk.Label(head, text=shorten(name, 60), font=(look.FONT, 10, "bold")), 14)
        many = len(self._mates(cur)) > 1

        def same_button():
            if many:
                head.put(look.button(head, "movedown", "同じタグの次へ" if "nth" in cur else "同じキーの次の行へ", self.same_next), right=True)

        if cur["error"] and not rule:
            same_button()
            wrap(ttk.Label(body, text="⚠ " + cur["error"], foreground=BAD)).pack(fill="x")
            return
        kinds = [("そのまま", "", "keep"), ("値を変える", core.XML if "nth" in cur else core.PROP, "edit")]
        if "nth" not in cur and (many or rule and rule["type"] == core.PICK):  # 1 行しかなければ、選ぶものがない
            kinds.append(("使う条件を選ぶ", core.PICK, "list"))
        self.top = top = self._line()
        self._kinds(top, kinds, rule["type"] if rule else "")
        if rule and rule["type"] in (core.XML, core.PROP):
            self._value_panel(rule)
            if not cur["on"]:
                ttk.Label(body, foreground=SUB, text="この行はコメントなので、値を変えても使われません。").pack(anchor="w", pady=(4, 0))
        elif rule and rule["type"] == core.PICK:
            self._pick_panel(rule)
        same_button()
        self.message = ttk.Frame(body)
        self.message.pack(anchor="w", fill="x")
        self.panel.listen()

    def _kinds(self, top, kinds, now):
        """「そのまま」などの選択肢を並べる。"""
        self.kind = tk.StringVar(value=now)
        box = top.put(look.seg(top), self.px(20))
        for text, value, sign in kinds:
            ttk.Radiobutton(box, text=text, value=value, variable=self.kind, style="Chip.TRadiobutton", image=look.icon(self, sign),
                            compound="left", command=lambda: self.after_idle(self._set_kind)).pack(side="left", padx=self.px(2))

    def _many_panel(self):
        """2 か所以上を選んでいるときの設定。"""
        spots, xml = self.chosen, "nth" in self.cur
        rules = [self.rule(s) for s in spots]
        types = {r["type"] if r else "" for r in rules}
        head = self._line()
        head.put(ttk.Label(head, text=f"{len(spots)} か所を選択中" if xml else f"{len(spots)} 行を選択中", font=(look.FONT, 10, "bold")), 14)
        kinds = [("そのまま", "", "keep"), ("値を変える", core.XML if xml else core.PROP, "edit")]
        if not xml and all(len(self._mates(s)) > 1 for s in spots):
            kinds.append(("使う条件を選ぶ", core.PICK, "list"))
        self._kinds(self._line(), kinds, types.pop() if len(types) == 1 else "mixed")
        if self.kind.get() == core.PICK and all(core.is_current(r, self.secs) for r in rules):
            self._many_when([w for r, s in zip(rules, spots) for w in self._row_map(r)[s["line"]]["when"]])
        elif self.kind.get() in (core.XML, core.PROP):
            ttk.Label(self.panel.body, foreground=SUB, text="新しい値は、1 行ずつ選んで入れてください。").pack(anchor="w", pady=(4, 0))
        self.message = ttk.Frame(self.panel.body)
        self.message.pack(anchor="w", fill="x")
        self.panel.listen()

    def _many_when(self, whens):
        """選んでいる行を本番、検証、デプロイのどれで使うかを、まとめて変える欄。拠点は行ごとに違うので、変えない。"""
        self.vars = []
        if not whens:
            return
        line = self._line()
        part = line.group(gap=8)
        look.tip(ttk.Label(part, image=look.icon(self, "place")), "選んでいる行を、本番、検証、デプロイのどれで使うか").pack(side="left")

        def change(text):
            for w in whens:
                core.set_use(w, text)
            self._changed()

        now = {core.use_of(w) or ANY for w in whens}
        self._choice(part, now.pop() if len(now) == 1 else "行ごと", (ANY, *core.USES), change, 13)

    def _line(self):
        f = Flow(self.panel.body, least=self.px(32))  # 入るものが変わっても、下の段が動かないようにする
        f.pack(fill="x", pady=(2, 4))
        return f

    def _changed(self):
        self.tool.changed()
        self.update_after()

    def _rebuild(self):
        """登録を変えて、設定欄の形も変わるとき。"""
        self.message = None  # 今出ている知らせは、入れ替えるまでそのままにする
        self._changed()
        self.build_panel()

    def _set_kind(self):
        """選んでいる場所を、登録する、外す、種類を変える。"""
        kind, now, many, missed = self.kind.get(), self.cur, len(self.chosen) > 1, 0
        for self.cur in self.chosen:
            missed += self._set_one(kind, many) is False
        self.cur = now
        self._rebuild()
        if many:
            self.say(f"{missed} 行は、条件を読み取れないため変えていません。1 行ずつ選んでください。" if missed else "", True)

    def _set_one(self, kind, many):
        """1 か所を変える。外した内容は覚えておき、戻したときに使う。まとめて変えるとき、条件を読み取れない行は変えずに False を返す。"""
        cur, old = self.cur, self.rule()
        if old and not any(r is old for r in self.tool.settings["rules"]):  # 同じ登録を、前の行で外している
            old = None
        if (old["type"] if old else "") == kind:
            return None
        if many and kind == core.PICK and not self.kept.get(((self.path, *self._id(cur)), kind)) and not self._guess()[cur["row"]]["when"]:
            return False
        here = self.path, *self._id(cur)
        if old:
            row = self._row_map(old).get(cur["line"]) if old["type"] == core.PICK and core.is_current(old, self.secs) else None
            if row:  # この行だけを「そのまま」にする
                self.kept[here, core.PICK] = [dict(w) for w in row["when"]]
                row.pop("never", None)
                row.update(keep=True, when=[])
            else:
                self.kept[here, old["type"]] = old
            if not row or all(r["keep"] for r in old["rows"]):
                self._drop(old)
        kept = self.kept.pop((here, kind), None)
        if kind == core.PICK:
            when = kept or self._guess()[cur["row"]]["when"]
            rule = next((r for r in self.tool.settings["rules"]
                         if r["type"] == core.PICK and (r["file"], r["target"]) == (self.path, cur["target"])), None)
            if not rule:
                rule = core.new_pick(self.path, cur["target"], self.secs)
                self._add(rule)
            if core.is_current(rule, self.secs):
                row = self._row_map(rule)[cur["line"]]
                row.update(keep=False, when=when)
                if not row["when"]:
                    self._add_when(rule, row)
        elif kind:
            if not kept:
                kept = {"enabled": True, "file": self.path, "type": kind, "target": cur["target"]}
                code = next((p["code"] for p in self.tool.settings["places"] if p["name"] == self.tool.place), "")
                kept.update(value=core.put_mark(cur["value"], code), backup=None, **(core.spot_info(cur) if "nth" in cur else {}))
                if "row" in cur and (len(self._mates(cur)) > 1 or not cur["on"]):  # 同じキーがほかにもあるので、どの行かを覚える
                    kept["row"] = core.row_mark(self.secs, cur["target"], cur["row"])
            self._add(kept)
        return None

    def _drop(self, rule):
        """登録を外す。並びのどこにあったかを覚えておく。"""
        spots = self._mates(self.cur) if rule["type"] == core.PICK else [self.cur]
        self.removed.drop(self.tool.settings["rules"], rule, [(self.path, *self._id(s)) for s in spots])

    def _add(self, rule):
        """登録する。外したものなら元の場所へ、初めてならファイルの中の順番に合わせて入れる。"""
        def place(s):
            return s["line"], s.get("from", 0)

        rules, here = self.tool.settings["rules"], place(self.cur)
        mine = sorted(((place(spots[0]), i, r) for i, r in enumerate(rules) if (spots := self._spots_of(r))), key=lambda x: x[:2])
        self.removed.add(rules, rule, (self.path, *self._id(self.cur)),
                         [r for at, _, r in mine[::-1] if at < here], [r for at, _, r in mine if at >= here])

    def _guess(self):
        """今のキーの行ごとに、読み取れた拠点を付けたもの。"""
        return core.guess_rows(self.secs, self.cur["target"], self.tool.settings["places"])

    def _add_when(self, rule, row):
        """条件を 1 つ足す。まだどの行でも使っていない拠点があれば、それにする。

        本番か検証かだけで分けている途中なら、残りのほうにする。両方あれば、デプロイにする。
        """
        places = [p["name"] for p in self.tool.settings["places"]]
        whens = [w for r in rule["rows"] for w in r["when"]]
        usual = [w for w in whens if w["site"] != core.DEPLOY]
        used, envs = {w["place"] for w in usual}, {w["env"] for w in usual if not w["place"]}
        name = next((p for p in places if p not in used), places[0] if places else None)
        if name is None:
            return self.say("先に、一覧の「拠点の一覧」で拠点を登録してください。", True)
        rest = [e for e in core.ENVS if e not in envs]
        by_env = used == {""} and "" not in envs
        split, deploy = by_env and len(rest) == 1, by_env and not rest and len(usual) == len(whens)
        row["when"].append({"place": "" if split or deploy else name, "env": rest[0] if split else "", "site": core.DEPLOY if deploy else ""})
        row.pop("never", None)

    def _value_panel(self, rule):
        size = max(len(rule.get(k) or "") for k in ("value", "backup", "deploy"))
        if size > core.LONG:  # 長すぎる値を入力欄に入れると、画面が止まる
            line = self._line()
            line.put(ttk.Label(line, text=f"値が長い（{size} 文字）ため、ここには表示できません。", foreground=SUB))
            line.put(look.button(line, "edit", "今の値を消して、新しい値を入れる", lambda: self.after_idle(self._renew, rule), "入れ直す"))
            return
        value, backup = tk.StringVar(value=rule.get("value", "")), tk.StringVar(value=rule.get("backup") or "")
        same = [rule.get("deploy") is None]  # デプロイの値を入れるまでは、メインと同じにしておく
        deploy = tk.StringVar(value=value.get() if same[0] else rule["deploy"])
        split = tk.BooleanVar(value=rule.get("backup") is not None or not same[0])
        grid = ttk.Frame(self.panel.body)
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)
        rows, last = [], [0]  # last の最後は、カーソルを最後に置いた欄
        for i, var in enumerate((value, backup, deploy)):
            entry = ttk.Entry(grid, textvariable=var, validate="key", validatecommand=(self.register(self._fits), "%P"))
            entry.bind("<FocusIn>", lambda e, i=i: last.append(i))
            rows.append((ttk.Label(grid, text=core.SITES[i], width=10), entry))
            for col, (w, place) in enumerate(zip(rows[-1], (dict(sticky="w"), dict(sticky="ew", padx=(self.px(6), 0))))):
                w.grid(row=i, column=col, pady=self.px(3), **place)
            entry.icursor("end")

        def layout():
            rows[0][0].configure(text=core.SITES[0] if split.get() else "新しい値")
            for w in (*rows[1], *rows[2]):
                w.grid() if split.get() else w.grid_remove()

        def save(*_):
            rule["value"], rule["backup"] = value.get(), backup.get() if split.get() else None
            rule["deploy"] = deploy.get() if split.get() and not same[0] else None
            self._changed()

        def main_edited(*_):
            if same[0]:
                deploy.set(value.get())
                same[0] = True  # deploy_edited が外すので、戻す
            save()

        def deploy_edited(*_):
            same[0] = False
            save()

        def toggle():
            if split.get() and not backup.get():
                backup.set(value.get())
            layout()
            save()

        layout()
        for v, then in ((value, main_edited), (backup, save), (deploy, deploy_edited)):
            v.trace_add("write", then)
        self.vars = value, backup, deploy, split  # 画面が使っている間、消えないように持っておく
        def number():
            entry = rows[last[-1] if split.get() else 0][1]
            if entry.selection_present():
                entry.delete("sel.first", "sel.last")
            entry.insert("insert", core.CODE_MARK)
            entry.focus_set()

        # 値の欄が増えても動かないように、欄より上の、選択肢と同じ段に置く
        box = self.top.divide(self.top.group(gap=self.px(8)))
        look.tip(ttk.Checkbutton(box, text="用途で分ける", variable=split, command=toggle, style="Icon.TCheckbutton",
                                 image=look.icon(self, "two"), compound="left"), "メイン、バックアップ、デプロイで、別の値にする").pack(side="left")
        look.button(box, "add", f"{core.CODE_MARK} を、カーソルの位置に入れる", number, "番号を入れる").pack(side="left", padx=(self.px(8), 0))
        place = self._place() or {}
        example = f"（{place['name']}なら {place['code']}）" if place.get("code") else ""
        self.top.put(ttk.Label(self.top, text=f"{core.CODE_MARK} は、拠点ごとの番号に変わります{example}", foreground=SUB))

    def _renew(self, rule):
        """長すぎる値を消して、入力欄を出す。"""
        rule.update(value="", backup=None, deploy=None)
        self._rebuild()

    def _fits(self, text):
        """入力欄に入れてよい長さか。"""
        if len(text) > core.LONG:
            self.say(f"{core.LONG} 文字を超える値は入れられません。", True)
            return False
        return True

    def _pick_panel(self, rule):
        self.vars, again = [], self._rebuild
        if not core.is_current(rule, self.secs):
            line = self._line()
            line.put(ttk.Label(line, text="⚠ 元の EAR が変わり、登録したときの行と合いません。", foreground=BAD))

            def fit():
                rule["rows"] = core.fit_rows(copy.deepcopy(rule), self.secs)
                again()

            line.put(ttk.Button(line, text="今の行に合わせる", command=lambda: self.after_idle(fit)))
            return
        row = self._row_map(rule)[self.cur["line"]]
        places = [p["name"] for p in self.tool.settings["places"]]

        def add():
            self._add_when(rule, row)
            self.after_idle(again)

        # 条件が増えても動かないように、選択肢と同じ段に置く
        self.top.divide(self.top.put(look.button(self.top, "add", "この行を使う条件を足す", add, "条件を追加")))
        if not row["when"]:
            line = self._line()
            line.put(ttk.Label(line, text="使う条件がないので、いつもコメントになります。", foreground=SUB))
        for i, w in enumerate(row["when"]):
            line = self._line()
            part = line.group(gap=8)
            look.tip(ttk.Label(part, image=look.icon(self, "place")), "この行を使う拠点と、本番、検証、デプロイのどれで使うか").pack(side="left")

            def to_place(text, w=w):
                w["place"] = "" if text == core.ALL_PLACES else text
                self._changed()

            def to_use(text, w=w):
                core.set_use(w, text)
                self._changed()

            self._choice(part, w["place"] or core.ALL_PLACES, (core.ALL_PLACES, *places), to_place, 13)
            self._choice(part, core.use_of(w) or ANY, (ANY, *core.USES), to_use, 13)

            def remove(i=i):
                del row["when"][i]
                if not row["when"]:
                    row["never"] = True  # 自分で全部外した印。割り当て忘れと区別する
                self.after_idle(again)

            line.put(look.button(line, "close", "この条件を削除", remove))
        self._more_button(rule, again)

    def _more_button(self, rule, again):
        """同じキーのほかの行にも、読み取れた条件を入れるボタン。押すまでは、ほかの行を変えない。"""
        rows, guess = self._row_map(rule), self._guess()
        more = [(rows[s["line"]], guess[s["row"]]["when"]) for s in self._mates(self.cur)
                if rows[s["line"]]["keep"] and not self.rule(s) and guess[s["row"]]["when"]]

        def fill():
            for row, when in more:
                row.update(keep=False, when=when)
            self.after_idle(again)

        if more:
            line = self._line()
            line.put(look.button(line, "auto", "見出し、コメント、値から読み取れた条件を入れます", fill,
                                 f"同じキーのほかの {len(more)} 行にも、読み取れた条件を入れる"))

    def _choice(self, parent, now, values, then, width):
        var = tk.StringVar(value=now)
        self.vars.append(var)
        box = ttk.Combobox(parent, textvariable=var, values=list(values), state="readonly", width=width)
        box.pack(side="left", padx=(self.px(6), 0))
        box.bind("<<ComboboxSelected>>", lambda e: then(var.get()))
        return box

    def _update_message(self):
        """選んでいるキーの、足りないところや重なりを知らせる。いくつも選んでいるときは、直す必要があるものだけにする。"""
        if not self.message:
            return
        for w in self.message.winfo_children():
            w.destroy()
        many = len(self.chosen) > 1
        for rule in {id(r): r for s in self.chosen if (r := self.rule(s))}.values():
            for text, bad in self._problems(rule):
                if bad or not many:
                    text = f"{target_text(rule)}：{text}" if many else text
                    wrap(ttk.Label(self.message, text="⚠ " * bad + text, foreground=BAD if bad else SUB)).pack(fill="x")
        self.panel.listen()

    def _problems(self, rule):
        """登録の [(知らせ, 直す必要があるか)]。"""
        out = []
        error = self.errors.get(id(rule), "")
        if rule["type"] == core.PICK:
            state = core.check_rows(rule["rows"], self.tool.settings["places"])
            if state["empty"]:
                out.append(("まだどの行にも条件がありません。このままでは作成できません。", True))
            else:
                if state["dup"]:
                    out.append(("2 行以上が当てはまるため、作成できません：" + "、".join(state["dup"]), True))
                if state["none"]:
                    out.append(("使う行がないもの：" + "、".join(state["none"]), False))
                if state["both"]:
                    out.append(("違う見出しの行が、一緒に有効になるもの：" + "、".join(state["both"]), False))
                if old := old_whens([rule]):
                    out.append((old_text(old) + "。", True))
                out += [(f"{self.where['place'].get()}：{text}。", True) for kind, text in self.notes.get(id(rule), ()) if kind == "many"]
            if error and not state["empty"] and not state["dup"]:
                out.append((error, True))
        elif error:
            out.append((error, True))
        if rule["type"] in (core.OLD_CODE, core.OLD_NAME):
            out = [("以前の設定を引き継げませんでした。上で選び直してください。", True)]
        if not rule.get("enabled", True):
            out.append(("一覧でチェックが外れているため、作成には使われません。", False))
        return out
