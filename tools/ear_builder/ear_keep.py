"""上書きする前の EAR を控えておき、まとめて入れ替える処理（画面なし）。

控えは、作るものごとに直前の 1 個。ファイルの名前に中身の目印を入れ、前の控えを消すのは、上書きが終わったあとにする。
どこで止まっても、前の EAR が出力先か控えのどちらかに残る。最後に上書きした回の内容は、BOOK に書いておく。
"""
import glob
import hashlib
import json
import os
import re
import time

import ear_core as core

BOOK = "記録.json"
OLD, NEW = "old", "new"  # 上書き前の EAR と、作成した EAR
READY, DONE, CHANGED, GONE, BASE = "ready", "done", "changed", "gone", "base"  # 入れ替える前の様子


def mark(data):
    return hashlib.sha256(data).hexdigest()


def _where(path):
    return mark(os.path.normcase(os.path.realpath(path)).encode("utf-8", "surrogatepass"))


def read_book(folder):
    """最後に上書きした回の記録。なければ None。

    {"time": 日時, "now": 今あるはずのもの, "added": 新しく作った数, "items": [{"name", "path", "old", "new"}]}
    """
    try:
        with open(os.path.join(folder, BOOK), encoding="utf-8") as f:
            book = json.load(f)
        if book["now"] not in (OLD, NEW) or not all(isinstance(i[k], str) for i in book["items"] for k in ("name", "path", OLD, NEW)):
            raise ValueError
        time.strptime(book["time"], "%Y-%m-%d %H:%M")
        return {**book, "added": int(book["added"])}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise core.ToolError("E84", "控えの記録を読めません。控えのフォルダから、必要な EAR をコピーして戻してください。") from e


def _write_book(folder, book):
    core.write_file(os.path.join(folder, BOOK), json.dumps(book, ensure_ascii=False, indent=2).encode("utf-8"))


def kept_path(folder, item, which):
    """控えを置く場所。which は old か new。"""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", item["name"])[:80]
    return os.path.join(folder, f"{name}-{_where(item['path'])[:8]}-{item[which][:12]}.ear")


def _keep(folder, item, which, data):
    """控えを書き、読み直して確かめる。"""
    path = kept_path(folder, item, which)
    try:
        core.write_file(path, data)
        same = core.same_file(path, data)
    except OSError as e:
        raise core.ToolError("E83", "前の EAR の控えを残せないため、上書きしませんでした。空き容量を確認してください。") from e
    if not same:
        raise core.ToolError("E83", "前の EAR の控えを正しく残せないため、上書きしませんでした。")
    return path


def _drop_others(folder, item, which):
    """同じ出力先の、古い控えを消す。消せなくても困らないので、そのまま続ける。"""
    stay = os.path.basename(kept_path(folder, item, which))
    for path in glob.glob(os.path.join(glob.escape(folder), f"*-{_where(item['path'])[:8]}-*.ear")):
        if os.path.basename(path) != stay:
            _remove(path)


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


class Run:
    """1 回分の作成。save で、控えを取ってから書き込む。何も上書きしなければ、前の回の記録を残す。"""

    def __init__(self, folder):
        self.folder = folder
        self.book = {"time": time.strftime("%Y-%m-%d %H:%M"), "now": NEW, "added": 0, "items": []}
        self.same = []  # 前と同じ内容だったので、控えを取らなかったもの

    def save(self, name, path, data):
        """path に書く。控えを取ったら、その場所を返す。"""
        if not os.path.lexists(path):
            core.write_checked(path, data)
            self.book["added"] += 1
            if self.book["items"]:
                try:
                    _write_book(self.folder, self.book)
                except OSError:  # 数が合わなくなるだけなので、続ける
                    pass
            return ""
        old = core.read_bytes(path)
        if old == data:
            core.write_checked(path, data, old)
            self.same.append(path)
            return ""
        item = {"name": name, "path": path, OLD: mark(old), NEW: mark(data)}
        kept, book = kept_path(self.folder, item, OLD), os.path.join(self.folder, BOOK)
        there = os.path.exists(kept)  # 前の回の控えと同じ中身のとき
        before = None
        try:
            if os.path.exists(book):
                before = core.read_bytes(book)
            _keep(self.folder, item, OLD, old)
            self.book["items"].append(item)
            try:
                _write_book(self.folder, self.book)
            except OSError as e:
                raise core.ToolError("E83", "控えの記録を残せないため、上書きしませんでした。空き容量を確認してください。") from e
            core.write_checked(path, data, old)
        except core.ToolError as e:
            if not core.same_file(path, old):  # 前の EAR に戻せなかった
                raise core.ToolError(e.code, f"{e.message}前の EAR の控え：{kept}") from e
            if item in self.book["items"]:  # 上書きしていないので、記録も控えも元のままにする
                self.book["items"].remove(item)
                try:
                    core.write_file(book, before) if before is not None else os.remove(book)
                except OSError:
                    pass
            if not there:
                _remove(kept)
            raise
        _drop_others(self.folder, item, OLD)
        return kept


def look(folder, base):
    """(記録, [入れ替える前の様子])。様子は items と同じ順番。base は元の EAR で、書き換えない。"""
    book = read_book(folder)
    if not book:
        raise core.ToolError("E84", "控えの記録がありません。")
    return book, [_state(i, target(book), base) for i in book["items"]]


def target(book):
    """次に入れ替えると、どちらになるか。"""
    return OLD if book["now"] == NEW else NEW


def _state(item, to, base):
    if base and _where(item["path"]) == _where(base):
        return BASE
    if not os.path.lexists(item["path"]):
        return GONE
    now = mark(core.read_bytes(item["path"]))
    return DONE if now == item[to] else READY if now == item[OLD if to == NEW else NEW] else CHANGED


def swap(folder, base, step=lambda ok, item, state: None):
    """出力先の EAR と控えを入れ替え、(目的のほうになった数, 失敗した数) を返す。

    ほかの作業で変わったものは、そのままにする。失敗したものがあれば向きを変えないので、もう一度行うと残りが入れ替わる。
    """
    book = read_book(folder)
    if not book:
        raise core.ToolError("E84", "控えの記録がありません。")
    to, good, bad = target(book), 0, 0
    for item in book["items"]:
        try:
            state = _state(item, to, base)
            if state == READY:
                _swap_one(folder, item, to)
            good += state in (READY, DONE)
            step(state in (READY, DONE), item, state)
        except core.ToolError as e:
            bad += 1
            step(False, item, str(e))
    if good and not bad:
        try:
            _write_book(folder, {**book, "now": to})
        except OSError as e:
            raise core.ToolError("E83", "EAR は入れ替えましたが、記録を残せませんでした。空き容量を確認してください。") from e
    return good, bad


def _swap_one(folder, item, to):
    other = OLD if to == NEW else NEW
    now = core.read_bytes(item["path"])
    data = core.read_bytes(kept_path(folder, item, to))
    if mark(data) != item[to] or mark(now) != item[other]:
        raise core.ToolError("E84", "控えの中身が変わっているため、入れ替えませんでした。")
    kept = _keep(folder, item, other, now)
    try:
        core.write_checked(item["path"], data, now)
    except core.ToolError as e:
        if core.same_file(item["path"], now):
            _remove(kept)
            raise
        raise core.ToolError(e.code, f"{e.message}入れ替える前の EAR の控え：{kept}") from e
    _drop_others(folder, item, other)
