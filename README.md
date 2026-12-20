# claude-skills

Claude Code のスキルを配布するマーケットプレイスです。プロジェクトごとにコピーせず、1 箇所を直せば全プロジェクトに届きます。

いずれのスキルもプロジェクト固有の名称・設定を含みません。

## 導入

```sh
claude plugin marketplace add https://github.com/nanase/claude-skills.git
```

その後 `/plugin` から必要なものを選びます。プロジェクトで固定するなら `.claude/settings.json` に書きます。

```json
{
  "extraKnownMarketplaces": {
    "nanase": {
      "source": { "source": "git", "url": "https://github.com/nanase/claude-skills.git" },
      "autoUpdate": true
    }
  },
  "enabledPlugins": {
    "readable@nanase": true,
    "flow@nanase": true
  }
}
```

プロジェクトを信頼した時点で登録・有効化されます。

このリポジトリ自身も `.claude/settings.json` で `readable` と `code` を有効にしています。配布しているスキルを、この置き場の文書の推敲とスクリプトの実装にそのまま使うためです。

ただし登録が走るのは信頼を尋ねる場面、つまり対話セッションだけです。`claude -p` のような非対話セッションでは `extraKnownMarketplaces` を書いていても登録されず、スキルは読み込まれません。CI で使うなら明示的に足してください。

```sh
claude plugin marketplace add https://github.com/nanase/claude-skills.git
```

## 収録スキル

| プラグイン | スキル | 使うとき |
| --- | --- | --- |
| `readable` | japanese-routing, readable-japanese, readable-docs, readable-skill, text-review | 文章を書く。常に必要 |
| `code` | script-encoding, comment-audit | コードを書く。コメントが増えた |
| `flow` | dev-flow, requirements-define, design-proposal, convention-review, reproduce-diagnose, pr-review-loop, label-apply | GitHub で開発する |
| `ui` | design-options, visual-review, human-check-loop | 画面がある。人が見て判定するケースを回す |
| `agent-ops` | hq, handoff, orca-devcontainer | 開発を子セッションへ委ねる。Orca を devcontainer につなぐ |
| `second-opinion` | ask-codex | Orca から Codex にもレビュー・設計判断の意見を聞く。見た目の案を Codex にも作らせる |

呼び出しは `/flow:dev-flow` の形です。名前が衝突しなければ `/dev-flow` でも通ります。

`readable` の text-review だけ特性が違います。直す文言が多いとき、対象と修正案を並べたページを公開し、採用・修正・保留をまとめて判定してもらう仕組みです。判定は 1 件ずつ保存され、結果はページから直接読み戻せます。

`readable` にはコマンドが 1 つあります。`/readable:ng <語>` と打つと、その語を「使わない語」として `.claude/NG.md` に記録します。会話は止まらず、言い換えも聞かれません。readable-japanese が語彙を見るとき、このファイルを併せて参照します。

`readable` の japanese-routing は、書くもの（PR・UI の文言・解説・議事録・メールなど）ごとに使うスキルを選ぶ対応表です。全体の CLAUDE.md（`~/.claude/CLAUDE.md`）に次の 1 文を書くと、どのプロジェクトでも日本語を書く前に表が読まれます。

```md
日本語を書く直前に、Skill ツールで `readable:japanese-routing` を読み、表で選んだスキルを読む。
```

## 外部のプラグイン

対応表が使う外部の作者のプラグインも、このマーケットプレイスから入れられます。中身を確かめた版の SHA に固定して載せています。

| プラグイン | 作者・ライセンス | スキル | 使うとき |
| --- | --- | --- | --- |
| `yomiyasu` | [nanaism/yomiyasu](https://github.com/nanaism/yomiyasu)・MIT | yomiyasu | 解説・記事・PR 本文を推敲する |
| `natural-japanese` | [coji/natural-japanese](https://github.com/coji/natural-japanese)・MIT | natural-japanese, critical-thinking | 議事録・企画書・報告書を書く。論旨を検査する |

```sh
claude plugin install yomiyasu@nanase
claude plugin install natural-japanese@nanase
```

版を上げるときは、上流の差分を読んで hooks・MCP・外部への通信が増えていないかを確かめてから、`marketplace.json` の `sha` を書き換えます。

対応表のメールやチャットの行が使う [AnIT012/nihongo](https://github.com/AnIT012/nihongo) はプラグインの形をしていないので載せていません。使うなら作者の手順で入れます。

## 更新

`plugin.json` には `version` を書いていません。commit すると、その SHA がバージョンとして配布されます。

ただし公式以外の marketplace は**自動更新が既定で無効**です。更新されるようにするには、`extraKnownMarketplaces` の各エントリに `"autoUpdate": true` を書くか、`/plugin` の Marketplaces タブで有効にしてください。どちらもしない場合は、`claude plugin marketplace update nanase` を叩くまで古いままです。

## 派生先で育ったスキルを戻す

配布したスキルは、そのプロジェクトの事情を吸って育ちます。どのプロジェクトでも効く部分だけをここへ戻す手順は `.claude/skills/skill-export/` にあります。このスキルはここでしか使わないので配布しません。

## このリポジトリを変更するとき

作業ブランチで変更し、PR を作ります。スキル本文や参照先の指示、テストの合格条件、CI の変更もレビュー対象です。

このリポジトリでは、最新の差分を実装担当とは別の人か別モデルがレビューし、指摘への対応と CI の成功を確認したら、担当 AI がマージできます。独立レビューの結果を PR に記録します。レビューを実施できない場合は未実施と記録し、マージを保留します。重要な方針変更は実施前にユーザーに確認します。配布先のプロジェクトでは、そのプロジェクトのマージ方針に従います。

[改善前の棚卸し](docs/improvement/baseline.md) に検査候補をまとめました。

### 手元で検証する

Python 3.13、Bash、Git、jq を用意します。最初に仮想環境を作ります。

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r scripts/requirements.txt
./scripts/check.sh
```

次回からは仮想環境を有効にして `./scripts/check.sh` を実行します。マーケットプレイスとスキルの登録情報、Markdown の相対リンク、バッククォートで囲んだ自作プラグインの名前付き参照、Python と Shell の構文、各 `*_test.py` と `*_test.sh` を検査します。外部プラグインの中身や自然言語での呼び出し、固有語の混入は検査しません。派生先からの取り込みでは従来どおり skill-export の verify.sh も使います。

GitHub Actions の check ジョブは各 PR と main への push で同じコマンドを実行します。モデルの起動や実際の PR への書き込みは行いません。macOS で台帳のテストを実行するときは、子プロセスの開始時刻を ps で取得できる環境が必要です。

AI が選ぶ行動の比較は[判断の評価手順](evals/README.md)にまとめました。[ファイル編集と Git 操作の評価](evals/README.md#操作を実行して確かめる)も再生できます。通常の CI は AI を起動せず、評価器をテストします。

### Codex から Claude にレビューを依頼する

このリポジトリで Codex が実装を担当したら、コミット後に次の手順で Claude Code に差分を見せます。実装担当の結論や会話は渡しません。レビュー担当は別の AI を呼びません。

```sh
git fetch origin main
python3 scripts/review_with_claude.py
```

最初の実行では送信せず、依頼文と SHA-256 を表示します。対象は origin/main と HEAD の共通祖先から HEAD までです。別のブランチへの PR では先に `git fetch origin 対象ブランチ` を実行し、確認と送信の両方で `--base origin/対象ブランチ` を指定します。未追跡ファイルを含む作業中の変更があれば止まります。差分には削除した行も含まれるので、外部へ送ってよい内容だけか確認してから実行します。

```sh
python3 scripts/review_with_claude.py --send 確認したSHA256
```

Claude Code の認証と利用枠が必要です。空の一時ディレクトリで新しいセッションを使い、組み込みツールを無効にして差分だけを静的にレビューします。組織の管理設定は引き続き適用されます。

送信時の終了 0 は阻害する指摘なし、1 は要修正、2 は未完了です。利用制限やタイムアウト、回答形式の不備、作業中の差分変更は未完了として扱います。自動の再試行や別モデルへの切り替えは行いません。モデル名、対象コミット、指摘と対応を PR に記録し、マージ前に GitHub 上の最新の差分と CI を確認します。通常の CI は Claude を起動しません。

### Codex で開発スキルを使う

このリポジトリでは次のスキルを Claude と Codex で共有しています。新しいセッションで依頼内容に合うものを選びます。Orca の一覧では名前の前に `flow:`、`code:`、`readable:` が付くことがあります。

| スキル | 依頼例 |
|---|---|
| [requirements-define](plugins/flow/skills/requirements-define/SKILL.md) | 一覧に検索を追加したい。まず要件だけ詰めたい |
| [reproduce-diagnose](plugins/flow/skills/reproduce-diagnose/SKILL.md) | この不具合の再現手順と原因を調べて。修正はまだしないで |
| [convention-review](plugins/flow/skills/convention-review/SKILL.md) | この差分が既存の書き方に合っているか確認して |
| [dev-flow](plugins/flow/skills/dev-flow/SKILL.md) | この機能追加を要件確認からローカルコミットまで進めて |
| [label-apply](plugins/flow/skills/label-apply/SKILL.md) | PR の内容に合う既存ラベルを付けて |
| [pr-review-loop](plugins/flow/skills/pr-review-loop/SKILL.md) | PR の指摘に対応してマージ可能か確認して。マージはしないで |
| [comment-audit](plugins/code/skills/comment-audit/SKILL.md) | 実装と食い違うコメントを報告して。修正はまだしないで |
| [script-encoding](plugins/code/skills/script-encoding/SKILL.md) | 日本語をパイプで渡しても文字化けしないようにして |
| [japanese-routing](plugins/readable/skills/japanese-routing/SKILL.md) | PR 本文を書くときに使うスキルを選んで |
| [readable-japanese](plugins/readable/skills/readable-japanese/SKILL.md) | 引用を残して日本語の表現を整えて |
| [readable-docs](plugins/readable/skills/readable-docs/SKILL.md) | README の導入手順を読みやすくして |
| [readable-skill](plugins/readable/skills/readable-skill/SKILL.md) | SKILL.md の説明と手順の重複を減らして |

`.agents/skills/` から配布元のディレクトリを相対リンクで参照します。本文は配布元で編集します。リンクを展開できない場合や一覧に出ない場合は、上の表から本文を開けます。共通検証にはシンボリックリンクを展開できる環境が必要です。[Codex 固有の手順](docs/codex-flow.md) はこのリポジトリだけに適用します。

文言の修正案を公開して判定を集める `text-review` は Claude の Artifact ツールを使うため、共有対象から外しています。
