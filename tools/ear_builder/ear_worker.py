"""重い処理を、画面とは別のプロセスで動かす。

画面は Engine.start で頼み、Engine.events から結果を受け取る。画面が待たされることはない。
処理が終わらないときは Engine.stop で、処理だけを止められる。
"""
import glob
import multiprocessing
import os
import queue
import threading

import ear_core as core
import ear_keep


# ---------------------------------------------------------------- 裏のプロセスで動くもの

class Jobs:
    """頼める処理。step を呼ぶと、途中の結果を画面に送れる。"""

    def __init__(self, step=lambda body: None):
        self.step = step
        self.cache = None  # (目印, EAR の中身, 設定ファイル)
        self.guess = None, None  # (判定に使ったもの, 元の EAR の拠点名)

    def _base(self, settings):
        path = settings["base_ear"]
        if not path:
            raise core.ToolError("E70", "「変更内容」で、元の EAR を選んでください。")
        try:
            stamp = (path, os.path.getmtime(path), os.path.getsize(path))
        except OSError:
            stamp = None
        if stamp is None or not self.cache or self.cache[0] != stamp:
            data = core.read_bytes(path)
            self.cache = (stamp, data, core.config_files(data))
        return self.cache

    def _place(self, settings):
        """元の EAR がどの拠点のものか。わからなければ空。同じ EAR なら、前の判定を使う。"""
        stamp, _, files = self._base(settings)
        used = stamp, repr(settings["places"])
        if stamp is None or self.guess[0] != used:
            place = core.guess_place(files, settings["places"])
            self.guess = used, place["name"] if place else ""
        return self.guess[1]

    def load(self, settings, known=None):
        """元の EAR を読む。画面が持っているもの（known）と同じなら、files は None にして送る手間を省く。"""
        stamp, _, files = self._base(settings)
        changed = core.upgrade_rules(settings, files)
        return {"stamp": stamp, "files": None if stamp and stamp == known else files,
                "rules": settings["rules"] if changed else None, "place": self._place(settings)}

    def preview(self, settings, jobs):
        """[(環境, 用途, 拠点, 違い, 注意, エラー)]。違いには、強調する部分も付ける。"""
        files = self._base(settings)[2]
        out = []
        for env, site, b in jobs:
            try:
                _, diff, notes = core.plan(files, settings, b, env, site)
                out.append((env, site, b, [(*d, core.changed_parts(d[1], d[2])) for d in diff], notes, ""))
            except core.ToolError as e:
                out.append((env, site, b, [], [], str(e)))
        return out

    def existing(self, settings, jobs):
        """作成済みのものの名前。出力先に問題があれば止める。別の書き方で同じ場所を指すものも、ここで見つける。"""
        for e in core.output_errors(settings, jobs, os.path.realpath).values():
            raise e
        return [core.job_name(env, site, b) for env, site, b in jobs if os.path.exists(core.output_path(settings, b, env, site))]

    def create(self, settings, jobs, keep):
        """まとめて作る。上書きする前の EAR は、keep のフォルダに控える。1 つ終わるごとに step で (成功したか, 文) を送る。

        (成功した数, 控えを取って上書きした数, 前と同じ内容だった数) を返す。
        """
        _, data, files = self._base(settings)
        ok, run = 0, ear_keep.Run(keep)
        for env, site, b in jobs:
            name = core.job_name(env, site, b)
            try:
                notes, kept = [], []
                path = core.create(data, files, settings, b, env, site, notes,
                                   lambda path, body: kept.append(run.save(name, path, body)))
                ok += 1
                self.step((True, f"作成 {name} → {path}" + "".join(f"\n  上書き前の控え：{x}" for x in kept if x)
                                  + ("\n  前と同じ内容でした（控えは取っていません）" if path in run.same else "") + "".join(f"\n  注意：{x}" for x in notes)))
            except core.ToolError as e:
                self.step((False, f"失敗 {name}：{e}"))
            except Exception as e:  # 想定外でも残りは続ける
                self.step((False, f"失敗 {name}：[E99] 想定外のエラー（{type(e).__name__}）"))
        return ok, len(run.book["items"]), len(run.same)

    def undo_look(self, keep, base):
        """最後に上書きした回の記録と、それぞれが今入れ替えられるか。"""
        return ear_keep.look(keep, base)

    def undo(self, keep, base):
        """最後に上書きした回の EAR を、控えとまとめて入れ替える。step で (成功したか, 文) を送る。"""
        why = {ear_keep.CHANGED: "あとから変わっているため、そのままにしました", ear_keep.GONE: "出力先にないため、何もしていません",
               ear_keep.BASE: "今の元の EAR なので、そのままにしました"}

        def step(ok, item, state):
            self.step((ok, f"戻しました {item['name']} → {item['path']}" if ok else f"未変更 {item['name']}：{why.get(state, state)}"))

        return ear_keep.swap(keep, base, step)

    def detect(self, settings, name=None):
        """(元の EAR の拠点名, 候補)。name がなければ中身から判定する。"""
        files = self._base(settings)[2]
        if name is None:
            name = self._place(settings)
        place = next((b for b in settings["places"] if b["name"] == name), None)
        return name, core.candidates(files, place, settings) if place else []


def _follow_parent():
    """猫の手が急に終わったら、一緒に終わる。"""
    multiprocessing.parent_process().join()
    os._exit(1)


def serve(conn, make=Jobs):
    threading.Thread(target=_follow_parent, daemon=True).start()
    jobs = make(lambda body: conn.send(("step", body)))
    while True:
        try:
            name, args = conn.recv()
        except EOFError:
            return
        try:
            answer = "done", getattr(jobs, name)(*args)
        except core.ToolError as e:
            answer = "error", (e.code, str(e))
        except Exception as e:
            answer = "error", ("E99", f"[E99] 想定外のエラーです。（{type(e).__name__}）")
        conn.send(answer)


# ---------------------------------------------------------------- 画面側で使うもの

def clean(folders, pid):
    """途中で止めたときに残る、書きかけのファイルを消す。そのプロセスが作ったものだけを対象にする。"""
    for folder in folders:
        for path in glob.glob(os.path.join(glob.escape(folder), core.tmp_prefix(pid) + "*.tmp")):
            try:
                os.remove(path)
            except OSError:
                pass


class Engine:
    """裏のプロセスの世話をする。同時に動かすのは 1 つだけ。

    events には (番号, 種類, 中身) が入る。種類は step / done / error / lost（処理が落ちた）。
    番号が self.turn と違うものは、止めた処理の残りなので無視する。
    """

    def __init__(self, make=Jobs):
        self.make = make
        self.events = queue.Queue()
        self.lock = threading.Lock()
        self.turn = 0
        self.process = self.conn = self.thread = None

    def start(self, name, args=(), folders=()):
        """folders は、途中で止めたときに書きかけのファイルを消す場所。"""
        self.turn += 1
        self.thread = threading.Thread(target=self._run, args=(self.turn, name, args, folders), daemon=True)
        self.thread.start()
        return self.turn

    def _run(self, turn, name, args, folders):
        process = None
        try:
            with self.lock:
                if turn != self.turn:  # 動き出す前に止められた
                    return
                if self.process is None or not self.process.is_alive():
                    context = multiprocessing.get_context("spawn")
                    self.conn, theirs = context.Pipe()
                    self.process = context.Process(target=serve, args=(theirs, self.make), daemon=True)
                    self.process.start()
                    theirs.close()
                process, conn = self.process, self.conn
            conn.send((name, args))
            while True:
                kind, body = conn.recv()
                self.events.put((turn, kind, body))
                if kind != "step":
                    return
        except Exception:  # 止めたか、処理が落ちた
            if process:
                process.join(5)
                clean(folders, process.pid)
            self.events.put((turn, "lost", None))

    def stop(self, wait=0):
        """今の処理をすぐに止める。次に start すると、新しく動き出す。"""
        self.turn += 1
        with self.lock:
            process, self.process, self.conn = self.process, None, None
            if process and process.is_alive():
                process.terminate()
        if wait and self.thread:
            self.thread.join(wait)
