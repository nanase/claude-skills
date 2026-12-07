# issue の扱い

HQ が issue を読む・担当するときに従う。手順は [SKILL.md](SKILL.md) にある。

## issue のコメントの読み方

issue のコメントには、本文の後に決まった完了条件や決定が書かれていることがある。手順 1 と 4 では、本文に加えてコメントも読む。

- 読むコマンドは `gh issue view <番号> --json comments` を使う
  - コメントが 0 件のときも、空の配列が返る
- `gh issue view <番号> --comments` は使わない
  - 端末でないところで打つと、コメントが 0 件のとき何も出さず、終了 0 で終わる
  - 読めなかったのか 0 件なのかを見分けられない

## issue の Assignee

HQ として issue を扱うときは、その issue の Assignee に自身を追加する。残タスク issue も、進捗管理に使う既存 issue も対象とする。

- 自身とは `gh` の認証ユーザーを指す
  - `gh api user --jq '.login'` で確認する
- Assignee が空、または自身だけのときは、`gh issue edit <番号> --add-assignee @me` で追加して進める
- 自身以外の Assignee が既にいるときは、次の 3 択をユーザーへ出して従う
  - 自身を追加して作業を続ける
  - 追加せずに作業を続ける
  - 作業を止めて、既存の担当者への確認を待つ
