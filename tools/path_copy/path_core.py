"""コピーしたパスを、読みやすい形に整える処理（画面なし）。

パスは、フォルダなら最後に「\\」、どちらかわからなければ UNKNOWN を付けて持ち歩く。何もなければファイル。
"""
import ctypes
import functools
import ntpath
import re

LINE = re.compile(r'"((?:[A-Za-z]:\\|\\\\[^\\"]+\\)[^"]*)"')  # エクスプローラーの「パスのコピー」の 1 行
MARK = "・"
UNKNOWN = "?"  # パスには使えない文字
HOLD = 0.5  # 長押しとみなす秒数

_compare = ctypes.WinDLL("shlwapi").StrCmpLogicalW  # エクスプローラーの名前順と同じ比べ方。「2」は「10」より先
_compare.argtypes = [ctypes.c_wchar_p] * 2


def read_paths(text):
    """「パスのコピー」の文字から、パスの一覧を取り出す。1 行でも形が違えば、別のものとみなして None。"""
    found = [LINE.fullmatch(line) for line in text.removesuffix("\r\n").split("\r\n")]
    return [m[1] for m in found] if all(found) else None


def shared_folder(paths):
    """すべてのパスに共通するフォルダ。なければ None。"""
    try:
        folder = ntpath.commonpath([ntpath.dirname(p) for p in paths])
    except ValueError:  # ドライブが違う
        return None
    return folder if folder and all(len(p) > len(folder) for p in paths) else None


def plain(path):
    """最後の印を外したパス。ドライブそのものは「C:\\」のまま。"""
    path = path.rstrip(UNKNOWN)
    return path if ntpath.splitdrive(path)[1] == "\\" else path.rstrip("\\")


def shown(path):
    """見せるときのフルパス。フォルダは「\\」で締める。"""
    return path.rstrip(UNKNOWN)


def _same(path):
    """同じものかを比べるための形。大文字と小文字の違いは、同じものとみなす。"""
    return ntpath.normcase(plain(path))


def _drive(path):
    return ntpath.splitdrive(plain(path))[0]


def _by_drive(a, b):
    a, b = _drive(a), _drive(b)
    return a.startswith("\\") - b.startswith("\\") or _compare(a, b)


def _by_name(a, b):
    """同じドライブの中で、上の階層から順に比べる。どの階層でも、フォルダが先でファイルがあと。"""
    x, y = (ntpath.splitdrive(plain(p))[1].strip("\\").split("\\") for p in (a, b))
    for n, (i, j) in enumerate(zip(x, y)):
        files = [n == len(names) - 1 and not p.endswith("\\") for names, p in ((x, a), (y, b))]
        if found := files[0] - files[1] or _compare(i, j):
            return found
    return len(x) - len(y)


def by_name(paths):
    """ドライブごとに、エクスプローラーの名前順にする。わからないものが混ざったドライブは、フォルダを先にせず名前だけで並べる。"""
    found = []
    for group in sorted(groups(paths), key=functools.cmp_to_key(lambda a, b: _by_drive(a[0], b[0]))):
        if any(p.endswith(UNKNOWN) for p in group):
            as_file = functools.cmp_to_key(lambda a, b: next((n for n in map(_compare, a, b) if n), len(a) - len(b)))
            found += sorted(group, key=lambda p: as_file(plain(p).split("\\")))
        else:
            found += sorted(group, key=functools.cmp_to_key(_by_name))
    return found


def added(kept, new):
    """new を足す。名前順のところは名前順のまま入れ、手で並べ替えたところは最後に入れる。"""
    old = groups(kept)
    by_hand = [g for g in old if g != by_name(g)]
    found = [g if any(g[:len(h)] == h for h in by_hand) else by_name(g) for g in groups(kept + new)]
    tops = [g[0] for g in old]
    if tops == by_name(tops):
        found.sort(key=functools.cmp_to_key(lambda a, b: _by_drive(a[0], b[0])))
    return [p for g in found for p in g]


def groups(paths):
    """ドライブや共有フォルダごとに分ける。先に出てきたものから並べる。"""
    found = {}
    for p in paths:
        found.setdefault(ntpath.normcase(_drive(p)), []).append(p)
    return list(found.values())


def lines(paths):
    """貼り付ける行を、(文字, その行のパス) の一覧で返す。共通のフォルダの行と空の行は、パスが None。

    共通のフォルダでまとめたところは、前後を 1 行空ける。
    """
    found, before = [], None
    for group in groups(paths):
        names = [plain(p) for p in group]
        folder = shared_folder(names) if len(group) > 1 or not group[0].endswith(("\\", UNKNOWN)) else None
        if found and (before or folder):
            found.append(("", None))
        if folder:
            found.append((folder.rstrip("\\") + "\\", None))
        found += [(MARK + shown(p)[len(folder):].lstrip("\\") if folder else shown(p), p) for p in group]
        before = folder
    return found


def arrange(paths):
    """貼り付ける文字にする。"""
    return "\r\n".join(text for text, _ in lines(paths))


def moved(paths, path, to, whole):
    """path を、そのまとまりの中の to 番目の前に動かした一覧。whole なら、まとまりごと動かす。"""
    found = groups(paths)
    group = next(g for g in found if path in g)
    line, thing = (found, group) if whole else (group, path)
    at = line.index(thing)
    line.insert(to, thing)
    del line[at + (to <= at)]
    return [p for g in found for p in g]


def ordered(paths, order):
    """order の順に並べる。order にないもの（その間に足したもの）は最後に残し、paths にないものは増やさない。"""
    place = {p: n for n, p in enumerate(order)}
    return sorted(paths, key=lambda p: place.get(p, len(place)))


def without(paths, gone):
    """gone にあるものを除く。"""
    gone = {_same(p) for p in gone}
    return [p for p in paths if _same(p) not in gone]


def toggle(kept, paths):
    """まだないものがあれば、それだけを足す。全部すでにあれば、全部を外す。"""
    new = {_same(p): p for p in reversed(without(paths, kept))}
    return added(kept, list(reversed(new.values()))) if new else without(kept, paths)


class Collector:
    """短く押したら、選んだものだけにする。押し続けたら、まとめたもの（kept）に足すか、外す。

    まとめたものは、ほかのものをコピーしても残る。
    キーを押し続けると、エクスプローラーは同じものを何度もコピーし直すことがある。その間は 1 回とみなす。
    """

    mark = staticmethod(list)  # パスの一覧に、フォルダなどの印を付ける働き。裏で動くときに差し替える

    def __init__(self):
        self.kept, self.paths = [], []  # まとめたものと、今押して選んだもの。選んだものは名前順にする
        self.pressing = self.done = False
        self.since = 0

    def copied(self, text, held, now):
        """コピーされたときに呼び、置き直すパスの一覧を返す。text がパスでなければ None。"""
        paths = read_paths(text) if text else None
        if not paths:
            self.pressing = False
            return None
        if not self.pressing:
            self.paths, self.pressing, self.done, self.since = by_name(self.mark(paths)), held, False, now
        return self.kept if self.done and self.kept else self.paths

    def check(self, held, now):
        """押している間、ときどき呼ぶ。長押しになったら、まとめたものの新しい一覧を返す。空のこともある。"""
        self.pressing = self.pressing and held
        if self.pressing and not self.done and now - self.since >= HOLD:
            return toggle(self.kept, self.paths)
        return None

    def keep(self, kept):
        """新しい一覧を実際に置けたら呼ぶ。知らせる文字を返す。"""
        change = len(kept) - len(self.kept)
        self.kept, self.done = kept, True
        return f"{'＋' if change > 0 else '−'}{abs(change)} 個　合計 {len(kept)} 個"
