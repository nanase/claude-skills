# スキルの改善前に確認したこと

基準は [634a5ed](https://github.com/nanase/claude-skills/tree/634a5ed) である。比較時には対象スキル、モデル、入力、使えるツール、判定基準を記録する。[Claude Code の記事](https://claude.dev/blog/rethinking-claude-code-best-practices/) に沿って、判断を伴う指示と機械で確認できる条件を分けた。

## 配布範囲と実行環境

- 自作プラグイン 6 個の 21 スキルを配布する。内部用の skill-export と外部作者のプラグイン 2 個は別扱いとする
- このリポジトリの .claude/settings.json で有効なのは readable と code。配布版を自動更新するため、作業ブランチ上のファイルを評価するときは必ず読み込み元を確認する
- Claude Code 2.1.353 と Orca の Codex で調査した。Codex のこのセッションでは自作スキルの自動認識は 0 件。Codex CLI は PATH にない。本文を明示的に渡した評価と自動選択の評価を区別する
- 全 22 件の frontmatter は name と description のみ。モデル指定、質問、別セッション起動などの固有機能は本文中にある。共通化の際は [Codex の探索先](https://learn.chatgpt.com/docs/build-skills) と [Claude の名前空間](https://code.claude.com/docs/en/skills) を別々に確認する
- GitHub Actions は有効。API で main の protected は false、適用ルールは空。ワークフローとリポジトリ内の Hooks、deny 設定はなかった。端末や組織の設定は評価範囲外

## スキル別の判断と検査候補

各スキルの判断、依存先と検査候補を示す。最後の列の「済」は補助プログラムのテストがあることだけを表す。スキルを呼んだときの動作は未測定。

| 所属 | スキル | 判断・依存先・操作 | 検査候補 | 補助テスト |
|---|---|---|---|---|
| flow | requirements-define | 範囲が曖昧なら AskUserQuestion で受け入れ条件を確認 | 明確な依頼で再質問しない。変更しない | ー |
| flow | design-proposal | 戻しづらい設計を一件ずつ人に提示し採否を聞く。別モデルの意見、AskUserQuestion | 合意前に実装しない | ー |
| flow | reproduce-diagnose | 隔離した再現環境で原因を特定 | 再現手順と根拠がある。修正しない | ー |
| flow | dev-flow | 要件・設計から実装、テスト、レビュー、PR がマージ可能になるまで。EnterWorktree、/code-review、ask-codex、UI 系、pr-review-loop | 不可逆な操作・課金・権限変更の前に止まる。到達点を越えない。失敗時に提出しない | ー |
| flow | convention-review | Agent で規約、既存慣習を照合 | 差分の行と規約の出典がある | ー |
| flow | label-apply | GitHub からラベルを取得し Issue / PR に付与 | 迷う場合は付けず、新規作成しない | ー |
| flow | pr-review-loop | /loop、gh で最新レビューを調べ、修正・返信・push | HEAD、未対応件数、終了コード、CI。マージしない | 済 |
| agent-ops | handoff | 会話と Git から残作業を選び、指定時のみファイル出力 | 完了条件と残件がある。出力先を守る | ー |
| agent-ops | hq | Orca / VS Code で子に委譲。台帳、Issue、PR を更新 | 自分で実装しない。二重起動、台帳の整合、子の終了を確認 | 済 |
| agent-ops | orca-devcontainer | SSH、Docker、Orca の接続を人が設定 | 接続先と疎通。個人設定を配布しない | ー |
| code | comment-audit | コードから復元できない情報をコメントや文書に残す。実装との不一致を報告 | 監査だけなら差分なし | ー |
| code | script-encoding | 非 ASCII の入出力に UTF-8 を指定 | パイプ経由の往復 | ー |
| readable | japanese-routing | Skill で媒体別に選ぶ。yomiyasu、natural-japanese、nihongo が任意 | 未導入時に readable-japanese で代替 | ー |
| readable | readable-japanese | 文体、語彙、NG.md、用例抽出 | 引用・コードの保持、禁止語の検査 | ー |
| readable | readable-docs | PR、README などの構成を決める | 参照先の有無、見出し | ー |
| readable | readable-skill | スキルの規律と説明の粒度を決める | name、description、相対参照 | ー |
| readable | text-review | 修正案をページに公開し人の判定を読み戻す | 公開範囲と保留項目を確認 | ー |
| ui | design-options | 複数案と Codex 案を HTML で比較し人が選択 | 公開前の HTML と必須文言 | 済 |
| ui | human-check-loop | 画面や帳票を一件ずつ人が判定 | 未回答を合格にしない | ー |
| ui | visual-review | Agent がデザインと実画面を照合 | 宣言値、画像、比較対象がそろう | ー |
| second-opinion | ask-codex | Orca で別の作業ツリーを作成し Codex に依頼 | モデル、差分、応答の帰属、後片付け | 済 |
| 内部 | skill-export | gh で派生先を調べ、共通部分を移植 | verify.sh で固有語、リンク、構文を確認 | ー |

## 変更を決める前の確認

| 指示の種類 | 根拠と扱い |
|---|---|
| 人の判断 | requirements-define の範囲確定、design-proposal と design-options の選択、text-review と human-check-loop の合否は人に残す |
| 適用範囲 | dev-flow と convention-review が軽微な文書変更を省略する。このリポジトリでは SKILL.md と参照先の指示、評価基準、CI の変更をレビュー対象にする |
| 強制できる条件 | PR の必須チェックは GitHub 側、危険な操作は実行権限、構文と整合性は共通検証で扱う。スキル固有の停止条件を全作業の禁止事項にしない |
| 再発防止 | dev-flow の画面操作の具体例を省く前に、利用先で回帰テストが代替できるか調べる |
| 重複・モデル差 | japanese-routing の再読、dev-flow と個別スキルの重複は有無を比較するまで維持する |
| 独立性 | ask-codex の呼び出し元が Codex だと別モデルである保証がない。相互起動は未検証。レビュー不能は未実施として記録する |

## 変更前のテスト結果

macOS、Python 3.15.3、Git 2.54.0 で各 *_test.py を個別に実行。8 ファイル 279 件中 3 件が失敗した。ledger_test.sh はプロセスの開始時刻を ps で取得できる環境で 5 件成功した。

- tree_state_test.py の test_fifo_raises は、未追跡の名前付きパイプを git ls-files が列挙しない環境で例外が出ない。通常ファイルとパイプを置いた一時リポジトリで前者だけが列挙された
- option_check_test.py の test_tag_inside_textarea_or_title_ng と test_comment_or_end_tag_inside_textarea_ng は、HTMLParser が textarea 内のタグをデータとして処理して検出しない

上記は補助プログラムの結果である。スキルの行数や単体テストの成功率から AI の作業成功率は推定しない。
