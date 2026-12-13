# Codex をセカンドオピニオンに使う仕組み 実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Orca から Codex を呼んで返事を受け取る `second-opinion:ask-codex` を作り、`ui:design-options` に Claude 案と Codex 案を作者を伏せて並べる段を足す。

**Architecture:** Orca の CLI（`agent launch` → `agent send` → `agent wait` → `agent read`）を Python で包む。Orca の JSON の読み取り・残量の判定・作業ツリーの比較をそれぞれ小さなモジュールに分け、`ask_codex.py` が束ねる。design-options 側には、作者の伏せ字と案の検査の小さなスクリプトを置く。

**Tech Stack:** Python 3 の標準ライブラリ（unittest を含む）、git、Orca CLI 1.4.304

**Spec:** `docs/superpowers/specs/2026-12-13-codex-second-opinion-design.md`

## Global Constraints

- Python の標準ライブラリだけを使う。Windows では `python`、それ以外では `python3` で呼ぶ
- 入出力の前に `sys.stdin/stdout/stderr.reconfigure(encoding="utf-8", errors="replace")` を置き、ファイルは `encoding="utf-8"` で開く（`code:script-encoding`）
- 子プロセスは引数の配列で渡し、`shell=False` にする。Orca の出力は bytes で受けて UTF-8 で decode する
- git のパスと差分は bytes のまま扱う
- Orca の CLI は `ORCA_CLI_COMMAND` の値だけを使う。無ければ Orca の外とみなす（Linux で素の `orca` を叩くとスクリーンリーダーが起動するため、推測しない）
- 既定のモデルは `gpt-6.3-astra`、既定のエフォートは `high`
- 使用率の上限は環境変数 `SECOND_OPINION_CODEX_MAX_PERCENT`、既定 80。`used >= 上限` で枠不足
- `agent wait` の 1 回の `--timeout` は 590 秒。全体の既定の上限は 1800 秒
- 依頼文が 8000 文字を超えたら、ファイルへ逃がして短い文だけを送る
- 出力は 1 行 1 項目の `KEY=VALUE`。返事の本文はファイルへ書き、パスを `REPLY_FILE=` で出す
- テストは各スクリプトの隣に `*_test.py` として置き、`python <file>_test.py` で走らせる。CI には載せない
- 文書は `readable:readable-skill`・`readable:readable-japanese`・`readable:readable-docs` に従う。コミットの件名は既存の履歴に合わせて「〜する」で終える
- コミットは main へ直接積む（この置き場は PR を使わない）

## 終了コード

すべてのタスクで使う。`ask_codex.py` の定数として定義する。

| 定数 | 値 | `RESULT=` | 状況 |
| --- | --- | --- | --- |
| `EXIT_OK` | 0 | `ok` | 返事を受け取れた |
| `EXIT_USAGE` | 2 | `usage` | 引数の誤り |
| `EXIT_UNAVAILABLE` | 10 | `unavailable` | Orca の外・未導入・枠不足・判定できない・チャットで開けない |
| `EXIT_RUNNING` | 11 | `running` | 時間切れ。`collect` で回収する |
| `EXIT_FAILED` | 12 | `failed` | `refused`・`outcome` が `success` でない・`shared`・目印が無い |
| `EXIT_CHANGED` | 13 | `changed` | 作業ツリーが変わった、比べられなかった |
| `EXIT_UNEXPECTED` | 14 | `unexpected` | Orca の CLI が予期しない形を返した（`unproven`・`fenced` を含む） |

## Review Focus

- 返事の本文の途中に目印が出てくる（依頼文の引用など）: 最後の空でない行が目印のときだけ返事とみなす（Task 2 に `test_marker_only_counts_on_last_line`）
- 依頼文のファイルが BOM 付き・CRLF（Windows のエディタで保存）: `utf-8-sig` で読み、BOM を Codex へ送らない（Task 5 に `test_prompt_file_with_bom_and_crlf`）
- 日本語と空白を含むパスのリポジトリ: 比較が通る（Task 4 に `test_snapshot_in_japanese_path`）
- Orca が JSON でない出力や `ok: false` を返す: 落ちずに `RESULT=unexpected` で終わる（Task 2 に `test_run_json_non_json_is_unexpected`、Task 5 に `test_launch_error_is_unexpected`）
- 待っている途中で中断された（Bash のバックグラウンドが止まった、Ctrl-C）: 最初の `agent wait` より前に控えのファイルを書いてあり、`collect` で続きを回収できる（Task 5 に `test_state_saved_before_first_wait`）

---

## ファイルの構成

| ファイル | 役目 |
| --- | --- |
| `plugins/second-opinion/.claude-plugin/plugin.json` | プラグインの定義 |
| `plugins/second-opinion/skills/ask-codex/SKILL.md` | いつ・どう使うか、依頼文の書き方、人に知らせること、モデルの選び方 |
| `plugins/second-opinion/skills/ask-codex/scripts/orca_cli.py` | Orca CLI の呼び出しと JSON の読み取り |
| `plugins/second-opinion/skills/ask-codex/scripts/quota.py` | 残量の判定と `KEY=VALUE` の整形 |
| `plugins/second-opinion/skills/ask-codex/scripts/tree_state.py` | 作業ツリーの控えと比較 |
| `plugins/second-opinion/skills/ask-codex/scripts/ask_codex.py` | `quota`・`ask`・`collect` の入口 |
| `plugins/second-opinion/skills/ask-codex/scripts/*_test.py` | 上の各モジュールのテスト |
| `plugins/second-opinion/skills/ask-codex/scripts/testdata/*.json` | 実際の出力をもとにした Orca の応答 |
| `plugins/ui/skills/design-options/scripts/blind.py` | 案の並び順とラベルの割り当て、作者の明かし |
| `plugins/ui/skills/design-options/scripts/option_check.py` | 案の HTML の取り出しと検査 |
| `plugins/ui/skills/design-options/SKILL.md` | 全体の方向の段・Codex を呼ぶ回数・作者を伏せる手順 |
| `.claude-plugin/marketplace.json`・`README.md` | 配布 |

---

### Task 1: Codex が一時フォルダのファイルを読めるかを確かめる

設計書が「実装の最初に確かめる」としている点である。読めなければ Task 5 の「長い依頼文をファイルへ逃がす」の置き場が変わるので、先に確かめる。

**Files:** なし（確かめた結果を Task 6 の SKILL.md に書く）

- [ ] **Step 1: 一時フォルダに小さなファイルを作る**

`python -c "import tempfile,pathlib; p=pathlib.Path(tempfile.gettempdir())/'second-opinion'/'probe'; p.mkdir(parents=True,exist_ok=True); (p/'probe.md').write_text('合言葉は「みかん」です。', encoding='utf-8'); print(p/'probe.md')"`
Expected: 一時フォルダの中のパスが出る

- [ ] **Step 2: 人に知らせてから、軽いモデルの Codex に読ませる**

人へ「Codex の読み取りを確かめるため、gpt-6-luna・low で 1 回呼びます」と 1 行で知らせる。
`"$ORCA_CLI_COMMAND" agent launch --agent codex --surface chat --model gpt-6-luna --effort low --json` で起動し、`agent send` で「<パス> を読み、合言葉だけを答えてください。ファイルは書き換えないでください。」を送り、`agent wait --timeout 590 --json`、`agent read --limit 5 --json` で返事を見る。
Expected: 返事に「みかん」がある

- [ ] **Step 3: 結果を記録する**

読めたら、Task 5 は一時フォルダへ逃がす形で進める。読めなければ、ここで止まり、置き場（リポジトリの `.git/second-opinion/` など）を人と決め直す。結果は Task 6 の SKILL.md の「確かめた振る舞い」に書く。

---

### Task 2: Orca CLI の呼び出しと読み取り（`orca_cli.py`）

**Files:**
- Create: `plugins/second-opinion/skills/ask-codex/scripts/orca_cli.py`
- Create: `plugins/second-opinion/skills/ask-codex/scripts/orca_cli_test.py`
- Create: `plugins/second-opinion/skills/ask-codex/scripts/testdata/` の `launch_chat.json`・`launch_terminal.json`・`send.json`・`wait_success.json`・`wait_shared.json`・`wait_refused.json`・`wait_timed_out.json`・`wait_unproven.json`・`read_with_marker.json`・`read_previous_only.json`・`installed.json`・`agent_list.json`・`error.json`

**Interfaces:**
- Produces:
  - `class OrcaError(Exception)`（`ok: false`・終了コードが 0 以外・JSON でない出力）
  - `def resolve_cli(env: Mapping[str, str]) -> str | None`
  - `def run_json(cli: str, args: list[str]) -> dict`（`--json` を末尾に足して実行する）
  - `@dataclass Launch(kind: str, session_id: str | None, operation_id: str | None)` と `def parse_launch(doc: dict) -> Launch`
  - `def parse_send(doc: dict) -> str`（request ID）
  - `@dataclass Wait(status: str, turn: str | None, outcome: str | None)` と `def parse_wait(doc: dict) -> Wait`
  - `def find_reply(doc: dict, marker: str) -> str | None`（目印の行を除いた本文）
  - `def has_codex(doc: dict) -> bool`（`agent installed` の結果）
  - `def codex_chat_in(doc: dict, session_id: str) -> bool`（`agent list` の結果に、その session ID の Codex のチャットがあるか）

testdata は、このセッションで実際に取った出力の形をもとに作る。`launch_chat.json`・`send.json`・`wait_success.json` は設計書の「確かめた CLI の振る舞い」の形をそのまま使い、ID は架空の値に替える。`read_*.json` の本文は短い架空の文にする。`agent_list.json` と `launch_terminal.json` は、実際に `agent list --json` を取って形を確かめてから作る（メールアドレスやアカウント ID を残さない）。

- [ ] **Step 1: 失敗するテストを書く**

```python
class ParseTest(unittest.TestCase):
    def test_parse_launch_chat(self):
        got = orca_cli.parse_launch(load("launch_chat.json"))
        self.assertEqual(got.kind, "structured")
        self.assertTrue(got.session_id)
    def test_parse_launch_terminal(self):
        self.assertEqual(orca_cli.parse_launch(load("launch_terminal.json")).kind, "terminal")
    def test_parse_send(self):
        self.assertEqual(orca_cli.parse_send(load("send.json")), "<send.json の requestId>")
    def test_parse_wait_success(self):
        self.assertEqual(orca_cli.parse_wait(load("wait_success.json")), orca_cli.Wait("done", "own", "success"))
    def test_parse_wait_shared(self):
        self.assertEqual(orca_cli.parse_wait(load("wait_shared.json")).turn, "shared")
    def test_find_reply_takes_marked_message(self):
        self.assertEqual(orca_cli.find_reply(load("read_with_marker.json"), "SO-abc123"), "<目印の行を除いた本文>")
    def test_find_reply_ignores_previous_reply(self):
        self.assertIsNone(orca_cli.find_reply(load("read_previous_only.json"), "SO-abc123"))
    def test_marker_only_counts_on_last_line(self):
        doc = read_doc("本文に SO-abc123 と書いてあるだけ\n最後の行")
        self.assertIsNone(orca_cli.find_reply(doc, "SO-abc123"))
    def test_resolve_cli_needs_env(self):
        self.assertIsNone(orca_cli.resolve_cli({}))
        self.assertEqual(orca_cli.resolve_cli({"ORCA_CLI_COMMAND": "C:/x/orca.exe"}), "C:/x/orca.exe")
    def test_has_codex(self):
        self.assertTrue(orca_cli.has_codex(load("installed.json")))
    def test_codex_chat_in(self):
        self.assertTrue(orca_cli.codex_chat_in(load("agent_list.json"), "<agent_list.json の Codex の ID>"))
        self.assertFalse(orca_cli.codex_chat_in(load("agent_list.json"), "no-such-id"))

class RunJsonTest(unittest.TestCase):
    def test_run_json_non_json_is_unexpected(self):
        # sys.executable -c で JSON でない文字列を出す偽の CLI を作る
        with self.assertRaises(orca_cli.OrcaError):
            orca_cli.run_json(fake_cli("print('not json')"), ["agent", "list"])
    def test_run_json_ok_false(self):
        with self.assertRaises(orca_cli.OrcaError):
            orca_cli.run_json(fake_cli_printing(load_text("error.json")), ["agent", "list"])
```

`fake_cli` は、一時フォルダに Python のスクリプトを書き、それを `sys.executable` で起動する小さなラッパー（Windows では `.cmd` ではなく `run_json` に `[sys.executable, script]` を渡せるよう、`run_json` の `cli` を `str | list[str]` で受ける）。

- [ ] **Step 2: テストが落ちることを確かめる**

Run: `python plugins/second-opinion/skills/ask-codex/scripts/orca_cli_test.py`
Expected: `ModuleNotFoundError: No module named 'orca_cli'`

- [ ] **Step 3: `orca_cli.py` を書く**

`find_reply` は `result.entries` を後ろから見て、`kind == "message"` かつ `role == "assistant"` で、最後の空でない行が目印と一致する最初のメッセージを返す。目印の行とその後ろの空行を除いた本文を返す。

- [ ] **Step 4: テストが通ることを確かめる**

Run: `python plugins/second-opinion/skills/ask-codex/scripts/orca_cli_test.py`
Expected: `OK`

- [ ] **Step 5: コミットする**

件名: `ask-codex に Orca CLI の読み取りを追加する`

---

### Task 3: 残量の判定（`quota.py`）

**Files:**
- Create: `plugins/second-opinion/skills/ask-codex/scripts/quota.py`
- Create: `plugins/second-opinion/skills/ask-codex/scripts/quota_test.py`
- Create: `plugins/second-opinion/skills/ask-codex/scripts/testdata/account_list.json`（`result.rateLimits` だけを残し、アカウントの情報は消す）

**Interfaces:**
- Produces:
  - `USABLE = "usable"`、`EXHAUSTED = "exhausted"`、`UNKNOWN = "unknown"`
  - `def max_percent(env: Mapping[str, str]) -> int`（`SECOND_OPINION_CODEX_MAX_PERCENT`、既定 80。数でなければ 80）
  - `def judge(codex: dict | None, limit: int) -> tuple[str, str]`（状態と、人に見せる理由）
  - `def format_lines(rate_limits: dict, limit: int, tz: tzinfo | None = None) -> list[str]`

`format_lines` が出すキーは、`CODEX_STATE`・`CODEX_REASON`・`CODEX_SESSION_USED`・`CODEX_SESSION_RESETS`・`CODEX_WEEKLY_USED`・`CODEX_WEEKLY_RESETS`・`CLAUDE_SESSION_USED`・`CLAUDE_SESSION_RESETS`・`CLAUDE_WEEKLY_USED`・`CLAUDE_WEEKLY_RESETS` とする。時刻は `YYYY-MM-DD HH:MM` で、`tz` が `None` ならその環境のタイムゾーンにする。値が無い項目は `-` を出す。

- [ ] **Step 1: 失敗するテストを書く**

```python
def codex(session=0, weekly=0, status="ok", error=None):
    return {"session": {"usedPercent": session, "resetsAt": 1797173612000, "windowMinutes": 300},
            "weekly": {"usedPercent": weekly, "resetsAt": 1797760412000, "windowMinutes": 10080},
            "status": status, "error": error}

class JudgeTest(unittest.TestCase):
    def test_below_limit_is_usable(self):
        self.assertEqual(quota.judge(codex(79, 0), 80)[0], quota.USABLE)
    def test_at_limit_is_exhausted(self):
        self.assertEqual(quota.judge(codex(80, 0), 80)[0], quota.EXHAUSTED)
    def test_weekly_over_limit_is_exhausted(self):
        self.assertEqual(quota.judge(codex(0, 81), 80)[0], quota.EXHAUSTED)
    def test_missing_window_is_unknown(self):
        c = codex(); del c["weekly"]
        self.assertEqual(quota.judge(c, 80)[0], quota.UNKNOWN)
    def test_status_not_ok_is_unknown(self):
        self.assertEqual(quota.judge(codex(status="error"), 80)[0], quota.UNKNOWN)
    def test_error_is_unknown(self):
        self.assertEqual(quota.judge(codex(error="boom"), 80)[0], quota.UNKNOWN)
    def test_none_is_unknown(self):
        self.assertEqual(quota.judge(None, 80)[0], quota.UNKNOWN)
    def test_max_percent_env(self):
        self.assertEqual(quota.max_percent({}), 80)
        self.assertEqual(quota.max_percent({"SECOND_OPINION_CODEX_MAX_PERCENT": "60"}), 60)
        self.assertEqual(quota.max_percent({"SECOND_OPINION_CODEX_MAX_PERCENT": "abc"}), 80)

class FormatTest(unittest.TestCase):
    def test_format_lines_in_jst(self):
        rl = load("account_list.json")["result"]["rateLimits"]
        lines = quota.format_lines(rl, 80, tz=timezone(timedelta(hours=9)))
        self.assertIn("CODEX_STATE=usable", lines)
        self.assertIn("CODEX_SESSION_RESETS=2026-12-13 23:53", lines)
```

- [ ] **Step 2: テストが落ちることを確かめる**

Run: `python plugins/second-opinion/skills/ask-codex/scripts/quota_test.py`
Expected: `ModuleNotFoundError: No module named 'quota'`

- [ ] **Step 3: `quota.py` を書く**

- [ ] **Step 4: テストが通ることを確かめる**

Run: `python plugins/second-opinion/skills/ask-codex/scripts/quota_test.py`
Expected: `OK`

- [ ] **Step 5: コミットする**

件名: `ask-codex に Codex の残量の判定を追加する`

---

### Task 4: 作業ツリーの控えと比較（`tree_state.py`）

**Files:**
- Create: `plugins/second-opinion/skills/ask-codex/scripts/tree_state.py`
- Create: `plugins/second-opinion/skills/ask-codex/scripts/tree_state_test.py`

**Interfaces:**
- Produces:
  - `class TreeStateError(Exception)`（git の失敗、コミットの無いリポジトリ）
  - `def snapshot(repo: Path) -> dict[str, str]`（キーは `head`・`status`・`staged`・`unstaged`・`untracked`。値は HEAD の ID か、bytes の SHA-256 の 16 進）
  - `def changed_keys(before: dict[str, str], after: dict[str, str]) -> list[str]`

`untracked` は `git ls-files --others --exclude-standard -z` の各パスについて、パスの bytes と中身の bytes をつないでハッシュに足す。読めないファイルは `TreeStateError` にする。

- [ ] **Step 1: 失敗するテストを書く**

各テストは一時フォルダに `git init` し、1 回コミットしたリポジトリで行う（`git -c user.name=t -c user.email=t@example.invalid commit`）。

```python
def test_no_change(self):
    self.assertEqual(tree_state.changed_keys(tree_state.snapshot(self.repo), tree_state.snapshot(self.repo)), [])
def test_edit_on_already_modified_file(self):
    (self.repo / "a.txt").write_bytes(b"one\n"); before = tree_state.snapshot(self.repo)
    (self.repo / "a.txt").write_bytes(b"two\n")
    self.assertIn("unstaged", tree_state.changed_keys(before, tree_state.snapshot(self.repo)))
def test_staged_only_change(self): ...   # git add 後に中身を変えて add し直す → "staged"
def test_untracked_content_change(self): ...  # 追跡していないファイルの中身だけ変える → "untracked"
def test_commit_changes_head(self): ...   # 変更をコミット → "head"
def test_repo_without_commit_raises(self):
    with self.assertRaises(tree_state.TreeStateError):
        tree_state.snapshot(empty_repo)
def test_snapshot_in_japanese_path(self):
    repo = make_repo(Path(self.tmp.name) / "日本語 の フォルダ")
    self.assertEqual(tree_state.changed_keys(tree_state.snapshot(repo), tree_state.snapshot(repo)), [])
```

- [ ] **Step 2: テストが落ちることを確かめる**

Run: `python plugins/second-opinion/skills/ask-codex/scripts/tree_state_test.py`
Expected: `ModuleNotFoundError: No module named 'tree_state'`

- [ ] **Step 3: `tree_state.py` を書く**

- [ ] **Step 4: テストが通ることを確かめる**

Run: `python plugins/second-opinion/skills/ask-codex/scripts/tree_state_test.py`
Expected: `OK`

- [ ] **Step 5: コミットする**

件名: `ask-codex に作業ツリーの変化の検知を追加する`

---

### Task 5: 入口（`ask_codex.py` の `quota`・`ask`・`collect`）

**Files:**
- Create: `plugins/second-opinion/skills/ask-codex/scripts/ask_codex.py`
- Create: `plugins/second-opinion/skills/ask-codex/scripts/ask_codex_test.py`

**Interfaces:**
- Consumes: Task 2〜4 のすべて
- Produces:
  - 上の「終了コード」の定数
  - `def main(argv: list[str], env: Mapping[str, str], orca: Callable[[list[str]], dict] | None = None, now: Callable[[], float] = time.monotonic) -> int`（`orca` を差し替えてテストする。`None` なら `orca_cli.run_json` を使う）
  - 使い方:
    - `ask_codex.py quota`
    - `ask_codex.py ask --prompt-file <F> [--model M] [--effort E] [--timeout 秒] [--session ID] [--allow-unknown-quota] [--out <F>]`
    - `ask_codex.py collect --state-file <F> [--timeout 秒] [--out <F>]`
  - 出力のキー: `RESULT`・`REASON`・`SESSION`（`orca_session_id:` 付き）・`REQUEST`・`MARKER`・`STATE_FILE`・`REPLY_FILE`・`MODEL`・`EFFORT`
  - 控えのファイル（JSON）: `{"repo", "before", "session", "request", "marker", "model", "effort"}`。置き場は `<一時フォルダ>/second-opinion/<marker>/state.json`。返事の既定の置き場は同じフォルダの `reply.md`

`ask` の流れは設計書の「依頼して返事を受け取る」の 1〜10 に従う。`--session` があれば起動せず、`agent list --worktree current` で `codex_chat_in` を確かめてから送る。目印は `SO-` と `uuid4().hex[:12]`。依頼文の先頭に足す決まりは次の文言で固定する。

```text
[second-opinion の決まり]
- リポジトリのファイルを書き換えない、作らない、消さない。読むのはよい
- 結果は最後の返事にすべて書く
- 返事の最後の行には、次の目印だけを書く: {marker}
```

依頼文（決まりを足した後）が 8000 文字を超えたら、控えのフォルダの `prompt.md` に書き、`次のファイルを読み、その指示に従ってください: {path}` だけを送る。

`wait` の扱い:

| `parse_wait` の結果 | 動き |
| --- | --- |
| `done`・`own`・`success` | 返事を取り出して比較へ |
| `done`・`shared` | `EXIT_FAILED`、`REASON=shared` |
| `done`・`outcome` が `success` 以外 | `EXIT_FAILED`、`REASON=outcome:<値>` |
| `timed_out` | 全体の上限まで繰り返す。過ぎたら `EXIT_RUNNING` |
| `refused` | `EXIT_FAILED`、`REASON=refused` |
| それ以外 | `EXIT_UNEXPECTED` |

`OrcaError` は、どの段で起きても `EXIT_UNEXPECTED` にする。起動した後の終わり方（`RUNNING` 以外）では、必ず作業ツリーを比べる。

- [ ] **Step 1: 失敗するテストを書く**

偽の `orca` は、引数の頭（`["agent", "launch"]` など）ごとに testdata を順に返す。作業ツリーは Task 4 と同じ一時リポジトリを使い、`cwd` をそこへ移して走らせる。

```python
def test_quota_prints_state(self): ...                       # RESULT は出さず CODEX_STATE=usable、終了 0
def test_outside_orca_is_unavailable(self):                  # env に ORCA_CLI_COMMAND が無い → 10
def test_exhausted_is_unavailable(self): ...                 # 使用率 80 → 10、launch を呼ばない
def test_unknown_quota_needs_flag(self): ...                 # status=error → 10。--allow-unknown-quota で進む
def test_terminal_fallback_is_unavailable(self): ...         # launch_terminal.json → 10、send を呼ばない
def test_success_writes_reply(self): ...                     # 0、REPLY_FILE の中身に目印が無い
def test_shared_turn_fails(self): ...                        # 12、REASON=shared
def test_refused_fails(self): ...                            # 12、REASON=refused
def test_unproven_is_unexpected(self): ...                   # 14
def test_missing_marker_fails(self): ...                     # read_previous_only.json → 12
def test_timeout_saves_state_and_collect_resumes(self): ...  # now を進めて 11 → collect で 0
def test_state_saved_before_first_wait(self): ...            # wait の偽物が KeyboardInterrupt → state.json がある
def test_tree_change_is_detected(self): ...                  # wait の偽物がファイルを書く → 13
def test_long_prompt_goes_to_file(self): ...                 # 9000 文字 → send の本文にパスがあり、全文は無い
def test_prompt_file_with_bom_and_crlf(self): ...            # send の本文に BOM が無い
def test_launch_error_is_unexpected(self): ...               # orca が OrcaError → 14
def test_session_must_be_codex_chat(self): ...               # --session に無い ID → 10、send を呼ばない
def test_default_model_and_effort(self): ...                 # launch の引数に gpt-6.3-astra と high
```

- [ ] **Step 2: テストが落ちることを確かめる**

Run: `python plugins/second-opinion/skills/ask-codex/scripts/ask_codex_test.py`
Expected: `ModuleNotFoundError: No module named 'ask_codex'`

- [ ] **Step 3: `ask_codex.py` を書く**

- [ ] **Step 4: テストが通ることを確かめる**

Run: `python plugins/second-opinion/skills/ask-codex/scripts/ask_codex_test.py`
Expected: `OK`

- [ ] **Step 5: cp932 の環境で確かめる**

Run: `PYTHONIOENCODING=cp932 python plugins/second-opinion/skills/ask-codex/scripts/ask_codex.py quota`
Expected: 終了 0 で、`CODEX_STATE=` を含む行が出る（Orca の中で走らせる）

- [ ] **Step 6: コミットする**

件名: `ask-codex の入口に quota・ask・collect を追加する`

---

### Task 6: ask-codex の SKILL.md とプラグインの配布

**Files:**
- Create: `plugins/second-opinion/.claude-plugin/plugin.json`（`name: "second-opinion"`、`author.name: "Nanase"`、`version` は書かない）
- Create: `plugins/second-opinion/skills/ask-codex/SKILL.md`
- Modify: `.claude-plugin/marketplace.json`（`plugins` の `agent-ops` の後に `second-opinion` を足す）
- Modify: `README.md`（収録スキルの表に `second-opinion` の行を足す）

SKILL.md に書くことは、設計書の「SKILL.md に書くこと」のとおりである。決定的なコマンド列は書かず、スクリプトの使い方はスクリプトの冒頭の docstring に置き、SKILL.md からは呼ぶだけにする（`readable-skill` の規律 5）。

- `ask` は長く掛かるので、Bash のバックグラウンドで走らせる。その間に Claude は作業ツリーへ書かない
- `RESULT=` ごとに呼び出し側がすること（設計書の「終了の状態」の表）
- 依頼文の 3 つの区分、人に知らせること、モデルの選び方の表
- 確かめた振る舞い: Orca 1.4.304、Task 1 の結果、無視しているファイルは見えないこと

description は 1 文にする。例: 「Orca から Codex を呼び、デザイン案や判断のセカンドオピニオンをもらう土台である。Claude だけでは中立にならない判断や、見た目の案がほしいときに使う。」

- [ ] **Step 1: 4 つのファイルを書く**

- [ ] **Step 2: JSON が読めることを確かめる**

Run: `python -c "import json;[json.load(open(p,encoding='utf-8')) for p in ['.claude-plugin/marketplace.json','plugins/second-opinion/.claude-plugin/plugin.json']];print('ok')"`
Expected: `ok`

- [ ] **Step 3: 第三者の目で文書を読ませる**

`readable:readable-japanese` と `readable:readable-skill` に照らして直す。

- [ ] **Step 4: コミットする**

件名: `second-opinion プラグインと ask-codex スキルを追加する`

---

### Task 7: 作者の伏せ字（`blind.py`）と案の検査（`option_check.py`）

**Files:**
- Create: `plugins/ui/skills/design-options/scripts/blind.py`
- Create: `plugins/ui/skills/design-options/scripts/blind_test.py`
- Create: `plugins/ui/skills/design-options/scripts/option_check.py`
- Create: `plugins/ui/skills/design-options/scripts/option_check_test.py`

**Interfaces:**
- Produces:
  - `blind.py assign --state <F> --option <作者>=<HTML のパス> ...` は、並び順をランダムに決め、`A=<パス>`・`B=<パス>`… を出し、`{"A": {"author": ..., "path": ...}, ...}` を `<F>` に書く。`<F>` が既にあれば、新しく割り当てずに同じ対応を出す（再公開のため）
  - `blind.py reveal --state <F>` は `A=<作者>` の形で出す
  - `option_check.py <入力> --out <HTML> [--text-file <必ず含む文言の一覧>] [--raw]` は、入力が Markdown なら ```` ```html ```` のブロックを取り出し、`--raw` なら入力をそのまま HTML とみなす。満たさない条件ごとに `NG=<理由>` を出して終了 1、満たせば `OK` で終了 0
  - 検査する条件（設計書の「案の作り方」）
    - HTML のブロックがちょうど 1 つ
    - `<script` が無い
    - `src`・`href`・`url(`・`@import` に `http:`・`https:`・`//` で始まる値が無い
    - `--text-file` の各行（空行を除く）が HTML の中にある

- [ ] **Step 1: 失敗するテストを書く**

```python
# blind_test.py
def test_assign_is_stable_on_rerun(self): ...       # 2 回目の assign が 1 回目と同じ出力
def test_assign_uses_labels_in_order(self): ...     # 3 案なら A・B・C
def test_assign_shuffles(self): ...                 # random.Random(seed) を差し替え、seed によって順が変わる
def test_reveal(self): ...                          # A=codex の形
# option_check_test.py
def test_single_block_ok(self): ...
def test_two_blocks_ng(self): ...
def test_no_block_ng(self): ...
def test_script_tag_ng(self): ...
def test_external_font_ng(self): ...               # @import url(https://...)
def test_missing_text_ng(self): ...
def test_raw_html_ok(self): ...
def test_japanese_text_in_cp932_env(self): ...     # subprocess で PYTHONIOENCODING=cp932 を立てて終了 0
```

- [ ] **Step 2: テストが落ちることを確かめる**

Run: `python plugins/ui/skills/design-options/scripts/blind_test.py` と `python plugins/ui/skills/design-options/scripts/option_check_test.py`
Expected: どちらも `ModuleNotFoundError`

- [ ] **Step 3: 2 つのスクリプトを書く**

- [ ] **Step 4: テストが通ることを確かめる**

Run: 上と同じ
Expected: どちらも `OK`

- [ ] **Step 5: コミットする**

件名: `design-options に作者の伏せ字と案の検査のスクリプトを追加する`

---

### Task 8: 実機で通しで確かめ、CSS の閉じ込め方を決める

人の前で 1 回だけ行う。Codex の枠を使うので、始める前に人へ 1 行で知らせる。

**Files:** なし（決めたことを Task 9 で SKILL.md に書く）

- [ ] **Step 1: 小さな画面の依頼文を作る**

架空の「設定画面の通知の欄」を題材にし、文言・データ・幅（360px）を決めた依頼文をセッションの一時フォルダに書く。

- [ ] **Step 2: Codex に頼む**

Run: `python plugins/second-opinion/skills/ask-codex/scripts/ask_codex.py ask --prompt-file <依頼文>`（Bash のバックグラウンドで）
Expected: `RESULT=ok` と `REPLY_FILE=`

- [ ] **Step 3: 同じ依頼文から Claude 案を作り、両方を検査する**

Run: `option_check.py <REPLY_FILE> --out codex.html --text-file <文言>` と `option_check.py claude.html --raw --out claude.checked.html --text-file <文言>`
Expected: どちらも `OK`

- [ ] **Step 4: 閉じ込め方を 2 通り試す**

`mcp__claude-artifacts__guide` の pages と design の話題を読んでから、iframe の srcdoc と Shadow DOM の 2 通りでページを作って公開し、人に見てもらう。片方の案の CSS（`body` や `*` への指定を含む）が、もう片方とページの枠に漏れないほうを選ぶ。

- [ ] **Step 5: 選んだ方法を記録する**

Task 9 の SKILL.md に書く。

---

### Task 9: design-options の SKILL.md を拡張する

**Files:**
- Modify: `plugins/ui/skills/design-options/SKILL.md`

設計書の「design-options の拡張」の各節を入れる。今の節との関係は次のとおりにする。

- 「発動するか」の後に「段を分ける」を置く。今の「発動しない」条件が両方の段に当たること、全体の方向の段でも変えないものを書く
- 「案を絞る」の数の決まりは、全体の方向の段の数（Claude 1・Codex 1・現行）と矛盾しないことを確かめる
- 「比較の土台をそろえる」に、文言は依頼文の時点で決めて変えさせないことを足す
- 新しい節「Codex にも案を作らせる」: 呼ぶ回数、人に知らせること、案の作り方の 5 段、検査に落ちたとき、閉じ込め方（Task 8 の結果）。Codex を呼ぶ手順は、Codex に意見を聞くスキル（`second-opinion` プラグイン）を読み込んで従う、と役割で書く
- 新しい節「作者を伏せる」: `blind.py` で割り当てる、事実だけの説明、Codex のタブを開かないよう添える、選んだ後に明かす
- 「選ばせる」の尋ね方は変えない。ページを渡す文に、Codex のタブの一文と、Codex を使えなかったときの 1 行を足す
- 「決定を残す」の例を、作者入りの形に替える
- 新しい節「Codex を使えないとき」

- [ ] **Step 1: SKILL.md を書き換える**

- [ ] **Step 2: 第三者の目で文書を読ませる**

`readable:readable-japanese` と `readable:readable-skill` に照らして直す。

- [ ] **Step 3: README の ui の行を見直す**

`README.md` の `ui` の「使うとき」に、Codex 案と並べられることを足すかを決める。足すなら 1 句にとどめる。

- [ ] **Step 4: コミットする**

件名: `design-options に Codex 案と並べる全体の方向の段を足す`

---

### Task 10: 全体を見直す

- [ ] **Step 1: すべてのテストを走らせる**

Run: `for f in plugins/second-opinion/skills/ask-codex/scripts/*_test.py plugins/ui/skills/design-options/scripts/*_test.py; do python "$f" || echo "FAIL $f"; done`
Expected: `FAIL` が出ない

- [ ] **Step 2: Codex にレビューさせる**

`ask_codex.py ask` で、この計画で入れた差分（`git diff eb1a921..HEAD`）を、設計書と照らしてレビューさせる。依頼文の区分は「先に出た判断」を渡す側（欠点を探してほしい）でよい。指摘は削らずに人へ見せる。

- [ ] **Step 3: 指摘への対応を人と決め、直してコミットする**
