---
description: Orca から devcontainer の中のリポジトリへ SSH でつなぎ、Claude Code を動かす導入手順である。Orca を devcontainer で使い始めるとき、権限や連絡がおかしいときに使う。
name: orca-devcontainer
---

# orca-devcontainer — Orca から devcontainer の中で Claude Code を動かす

Orca（エージェントを並べて動かす IDE）を、devcontainer の中のリポジトリへつなぐ。Orca はホストの PC で動かし、SSH の接続先としてコンテナを登録する。設定はどれも個人の手元で済み、リポジトリへのコミットは要らない。

手順のほとんどは人が行う。Claude は、手順を示すことと、つないだ後の確かめを受け持つ。

## 構成

```text
ホストの Orca → ssh（ProxyCommand） → docker exec … sshd -i → コンテナの中の Claude Code
```

- ProxyCommand で、接続のたびにコンテナを起動し、その中の sshd を標準入出力でつなぐ
  - ポートの転送も、コンテナの中で sshd を常駐させることも要らない
  - VS Code を開かずに使える
- プロジェクトは、コンテナの中のパスだけを Orca に登録する
  - ホスト側のパスに同じリポジトリを登録しない。`.git` を共有するため、worktree の記録が両方から書かれて壊れる

## 導入する

### 1. コンテナに sshd を入れる

- `openssh-server` を入れる。ホスト鍵が無ければ `ssh-keygen -A` で作る
- ホストで専用の鍵を作り、公開鍵をコンテナの利用者の `~/.ssh/authorized_keys` に置く
- コンテナを作り直すと、どちらも消える
  - 毎回使うなら、Dockerfile や作成後のスクリプトに入れる。個人の設定に留めるなら、作り直すたびに入れ直す

### 2. ホストの `~/.ssh/config` に接続先を足す

```text
Host myapp-devcontainer
  User <コンテナの利用者>
  IdentityFile ~/.ssh/orca_devcontainer
  IdentitiesOnly yes
  AddKeysToAgent yes
  UseKeychain yes
  ProxyCommand sh -c 'docker start <コンテナ ID> >/dev/null && exec docker exec -i -u root <コンテナ ID> /usr/sbin/sshd -i'
```

- ProxyCommand は `sh -c` で包む
  - OpenSSH は ProxyCommand の先頭に `exec` を足すため、`&&` でつないだコマンドがそのままでは動かない
- `IdentitiesOnly yes` を付ける
  - 無いと agent の別の鍵から試し、試行回数の上限で切られることがある
- ProxyCommand のある接続先では、Orca はホストの `ssh` を非対話で使い、鍵のパスフレーズを聞けない
  - 鍵を agent に入れておく。macOS なら `UseKeychain yes` と `ssh-add --apple-use-keychain ~/.ssh/orca_devcontainer` で、再起動後も残る
- コンテナ ID は、コンテナを作り直すと変わる。そのたびに ProxyCommand を直す
- 確かめ方: ホストの端末で `ssh myapp-devcontainer true` がパスフレーズを聞かずに終わる

### 3. Orca に登録する

- 接続先に、手順 2 の `Host` の名前を登録する
- リポジトリは git として登録する（folder ではない）
  - folder のままだと、Orca のワークスペースが git worktree にならず、同じディレクトリを指す入れ物になる
  - 登録の種類は、後から CLI で変えられない。画面で登録し直す
- リポジトリのセットアップのスクリプトで、共有のサービス（DB など）を起動しない
  - ワークスペースを作るたびに worktree の中で同じサービスが別に起動し、ポートを取る

### 4. Claude の起動のしかたを接続先ごとに合わせる

- Orca の Agent の設定は、接続先（ホストの PC・SSH の接続先）ごとに別に持つ
  - ホスト側で権限の設定を変えても、SSH の接続先は既定のまま残る。`--dangerously-skip-permissions` が既定になっていたことがある
  - SSH の接続先の Claude の起動引数を、使いたい mode（`--permission-mode auto` など）に合わせる
- 動いている Claude の起動引数は、コンテナの中で `ps -eo args | grep claude` を打って確かめる
  - 画面には mode が出ないことがある
- セッション同士でメッセージをやり取りするなら、全員の mode をそろえる
  - mode が違うと、受け取る側がメッセージを人の承認待ちにし、期限切れで捨てる

### 5. git の認証を gh に寄せる

- `gh auth setup-git` を打ち、git の認証を gh に任せる
  - VS Code の devcontainer が入れる credential helper は、VS Code がつながっている間しか動かない。Orca だけで使うと push が通らない

## 使うときの注意

- VS Code を閉じるとコンテナが止まることがある
  - 次の接続で ProxyCommand がコンテナを起動し直すが、コンテナの中で常駐させていたサービス（DB など）は自分で起動し直す
- Orca に Claude Code を操作させる（HQ から子を起動するなど）ときは、Orca の設定「Allow this host's orca CLI to control Orca」をオンにする
- Claude Code の worktree（`.claude/worktrees/`）は、SSH の接続先では Orca のサイドバーに出ない
  - 並べて見たいときは、Orca のワークスペース（Orca が作る git worktree）で子を起動する
- Claude のアカウントを切り替えると、別のアカウントのセッションどうしが `ListAgents` に出なくなることがある
  - セッションどうしの連絡は、`SendMessage` ではなく Orca のメール（`orca orchestration send`）で行う。Orca のセッション ID で届くため、アカウントに左右されない

## おかしいときに見る所

| 症状 | まず見る所 |
| --- | --- |
| Orca からつながらない | ホストで `ssh myapp-devcontainer true`。パスフレーズを聞かれるなら鍵が agent に無い |
| 権限の確認が出ない・出すぎる | 接続先ごとの Agent の設定と、`ps -eo args` の起動引数 |
| `SendMessage` が保留・期限切れになる | 送る側と受ける側の mode。Orca のメールに切り替えれば起きない |
| ワークスペースが worktree にならない | リポジトリの登録の種類（git か folder か） |
| ワークスペースを作るたびにポートが埋まる | リポジトリのセットアップのスクリプト |
| push で認証に失敗する | `gh auth setup-git` を打ったか |
