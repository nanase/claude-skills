# 子セッションの手順（Orca）

Orca で起動された子セッションが、[CHILD_BRIEFING.md](CHILD_BRIEFING.md) に加えて従う手順です。

## worktree に入る

このセッションは、HQ が最新の `origin/main` から作った専用の worktree（Orca のワークスペース）の中で起動されています。

- `EnterWorktree` は使わず、今いる worktree とブランチのまま作業してください
- 着手時に次を確かめてください。どれかが外れていたら、作業を始めずに HQ へ報告してください
  - `git status` がクリーンであること
  - `git fetch origin main` の後、`HEAD` が `origin/main` と一致すること
  - `.envrc` があるリポジトリでは、`direnv status` が `Found RC allowed 0` であること
    - `allowed 1` なら `.envrc` が未許可で、環境変数が欠けています
    - 自分で `direnv allow` を打たず、HQ へ頼んでください
- worktree で DB などの共有のサービスを使うときは、リポジトリの決まりに従ってください。メインの作業ツリーと同じデータベースを、テストで書き換えないためです
- ハンドオフファイルは、メインの作業ツリーの絶対パスで渡されます。読み直すときも同じパスを使ってください

## HQ との連絡

HQ の宛先は、プロンプトの 3 行目に `orca_session_id:<ID>` の形で書かれています。Orca のメールで送ってください。`ListAgents` と `SendMessage` は使いません。

```sh
"$ORCA_CLI_COMMAND" orchestration send --to <HQ の宛先> --type question --subject "<ハンドオフの title>" --body "<本文>" --json
```

- 返事が必要なもの（確認・申請）は `--type question`、知らせるだけのもの（着手・push・完了）は `--type status` にしてください
- 複数行の本文は、Write ツールでファイルに書いて `--body-file <パス>` で渡してください
  - ヒアドキュメント（`<<`）で渡さないでください。シェルが止まることがあります
- HQ からのメールは、このチャットにメッセージとして届きます
  - 末尾の `orca orchestration reply --id <ID>` の形で返してください
- HQ から宛先が変わったと届いたら、以後はその宛先へ送ってください

### 送れないとき

HQ を見失ったら、HQ を引き直してください。このファイルと同じフォルダにある `scripts/orca.sh` を、プロンプトの宛先を添えて打ちます。

```sh
bash <このフォルダ>/scripts/orca.sh find-hq '<プロンプトの HQ の宛先>'
```

- `HQ_TO=` が出たら、その宛先へ送り直してください
  - 渡した宛先が今も Orca にあればそれを、無ければ自分のワークスペースの親で名前が「HQ」で始まるチャットを出します
- `CANDIDATE=` だけが出たら、HQ の候補です
  - 本文を付けずに「{ハンドオフの title} からの確認です。HQ ですか」とだけ送り、HQ だと返ってきてから本文を送ってください
- 何も出ず終了 1 なら、HQ が見つかりません。CHILD_BRIEFING.md の「メッセージングが使えないとき」に従ってください
  - 報告を自分の画面に出してください。HQ が子の会話の記録を読んで拾うので、ユーザーに貼り付けを頼む必要はありません

## マージの後

- worktree とブランチは消さないでください。片付けは HQ が行い、このセッションもそのときに閉じます
- 完了報告の前に、次の 2 つを確かめてください
  - `git status` で未コミットの変更が無いこと
  - `git log --oneline HEAD --not --remotes=origin` で未 push のコミットが無いこと
- 残っている場合は、その内容を完了報告に書いてください。HQ は、残っている間は片付けません
