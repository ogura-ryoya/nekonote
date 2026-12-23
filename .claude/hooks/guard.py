"""Claude Code が操作を実行する直前に呼ばれ、してはいけない操作を止める。

止めるもの：
1. 設定フォルダ（ホームの「猫の手」）の場所を含む操作
2. GitHub のリポジトリを公開する操作

見るのは、書かれた文字だけ。プログラムの中で場所を組み立てるような方法は見抜けない。
終了コード 2 で止まり、標準エラーの文が Claude に伝わる。
"""
import json
import re
import sys

HOME = r"(?:~|\$\{?home\}?|\$\{?(?:env:)?userprofile\}?|%userprofile%|users/[^/\n]+)"
FOLDER = [
    re.compile(HOME + r"/+猫の手(?!\w)"),
    re.compile(r"(?<![\w/])(?:\./)?猫の手/+[\w.*]"),  # ホームに移ってからの、相対の場所
    re.compile(r"(?:expanduser|path\.home\(|join-path)[^\n]*猫の手(?!\w)"),
]
PUBLIC = [
    re.compile(r"\bgh\s+repo\s+edit\b[^\n;|&]*--visibility[\s=]+(?:public|internal)\b"),
    re.compile(r"\bgh\s+repo\s+create\b[^\n;|&]*--(?:public|internal)\b"),
    re.compile(r"\bgh\s+api\b[^\n;|&]*(?:\bprivate=false\b|\bvisibility=(?:public|internal)\b)"),
]


def reason(tool, data):
    """止める理由を返す。止めなくてよければ None。"""
    if "command" in data:
        text = str(data["command"])
    else:  # ファイルの中身は見ない。説明文に場所を書くことはあるため
        text = "\n".join(str(data[k]) for k in ("file_path", "notebook_path", "path", "pattern") if data.get(k))
    text = re.sub(r"/{2,}", "/", re.sub(r"[\"'`]", "", text).replace("\\", "/")).lower()
    if any(p.search(text) for p in FOLDER):
        return "猫の手の設定フォルダには業務の値があるため、読み書きできません。別の方法で試さず、必要なら本人に相談してください。"
    if "command" in data and any(p.search(text) for p in PUBLIC):
        return "リポジトリの公開は禁止されています。別の方法で試さず、必要なら本人に頼んでください。"
    return None


def main():
    call = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    why = reason(call.get("tool_name", ""), call.get("tool_input") or {})
    if why:
        sys.stderr.buffer.write(why.encode("utf-8"))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
