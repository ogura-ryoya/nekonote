# 猫の手

決まった作業を手伝う、小さな効率化ツールの集まりです。`nekonote.pyw` をダブルクリックすると窓が開きます。左でツールを選ぶと、右でそのまま操作できます。

## 入っているツール

| ツール | できること | 説明 |
|---|---|---|
| EAR 一括作成 | 元の EAR から、拠点・環境・用途ごとの EAR をまとめて作る | [README](tools/ear_builder/README.md) |
| いい感じにパスをコピー | `Ctrl+Shift+C` でコピーしたパスを、チャットに貼りやすい形に整える | [README](tools/path_copy/README.md) |

## 必要なもの

Python 3.14（標準機能だけを使うので、追加のインストールは不要）

## 設定の保存場所

各ツールの設定は、ツール本体とは別の `C:\Users\（ユーザー名）\猫の手` に保存します。本体を新しくしても消えません。場所は、猫の手の「設定」で変えられます。業務の値が入るため、このリポジトリには入れないでください。

## ツールの足し方

`tools` の中にフォルダを作り（名前は英数字と `_`）、次の `tool.json` を置くと、左の一覧にアイコンが自動で並びます（名前は、マウスを乗せると出ます）。

```json
{
  "name": "ツールの名前",
  "description": "短い説明",
  "entry": "tool.pyw",
  "icon": "app",
  "order": 20
}
```

`icon` は、`neko_look.py` の `ICONS` にある名前です。なければ箱のアイコンになります。

`entry` のファイルには、画面になる `Tool` クラスを作ります。

```python
class Tool(ttk.Frame):
    def __init__(self, parent, data):  # data は、このツールの設定を保存するフォルダ
        super().__init__(parent)
        self.working = False           # 処理中は True にする

    def close(self):                   # 閉じる前に呼ばれる。閉じるのをやめるなら False を返す
        self.destroy()
        return True

    def remember(self):                # なくてもよい。開いている画面を、JSON にできる形で返す
        return {"tab": 1}

    def restore(self, view):           # なくてもよい。次に開いたとき、前の remember の結果が渡される
        ...
```

- 時間のかかる処理は、画面とは別のプロセスで動かします。画面側で動かすと、猫の手ごと止まります。見本は `tools/ear_builder/ear_worker.py` です。
- あとから開く窓は、`neko_dialogs.py` を使って猫の手の真ん中に出します。ファイルを選ぶ窓も、ここの `askopenfilename` などを使います。
- 色と部品の見た目は `neko_look.py` にまとめています。`ttk` の部品はそのままでダークになるので、色を直接書かず、足りない色はここの名前（`look.SUB` など）を使います。
- アイコンのボタンは `look.button`、選ぶボタンは `look.seg` の枠に `Chip.TCheckbutton` や `Chip.TRadiobutton` を並べます。アイコンだけのものには、`look.tip` で名前を付けます（`look.button` は自動で付きます）。
- エラーや確認は、`messagebox` の代わりに `neko_dialogs.py` の `showerror`、`showinfo`、`askokcancel` を使います。
- 処理などのファイル名は、ほかのツールと重ならないようにします。

## テスト

```
python -m unittest
python -m unittest discover -s tools/ear_builder
python -m unittest discover -s tools/path_copy
```
