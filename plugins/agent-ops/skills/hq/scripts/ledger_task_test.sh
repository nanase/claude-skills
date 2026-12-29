#!/usr/bin/env bash
# ledger_task_test.sh — タスク（T）の登録・結び付け・段階と、子の片付けで完了にする所を確かめる。
#
# `bash ledger_task_test.sh` で走る。ledger.sh・tasks.py・orca.sh の cleanup を触るときに手元で走らせること。
# 保管先とリポジトリは一時ディレクトリに作り、orca と gh は偽物に差し替える。本物の台帳と Orca には触れない。
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ledger=$here/ledger.sh
tmp=$(cd "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$tmp"' EXIT
export HQ_STORE="$tmp/repo/.claude/handoff"
. "$here/_store.sh"

fail=0
same() { # same <説明> <期待> <実際>
  if [ "$2" = "$3" ]; then echo "ok   $1"; else printf 'FAIL %s\n--- 期待\n%s\n--- 実際\n%s\n' "$1" "$2" "$3"; fail=1; fi
}
# 断られて、保管先の中身が 1 バイトも変わらないこと
refuse() { # refuse <説明> <標準入力> <期待する文の一部> <引数>...
  local name=$1 input=$2 want=$3 out rc=0 before
  shift 3
  before=$(snapshot)
  out=$(printf '%s' "$input" | "$ledger" "$@" 2>&1) || rc=$?
  if [ "$rc" -eq 2 ] && [[ "$out" == *"$want"* ]] && [ "$before" = "$(snapshot)" ]; then echo "ok   $name"; else echo "FAIL $name (rc=$rc): $out"; fail=1; fi
}
snapshot() { (cd "$HQ_STORE" && find . -type f -exec cksum {} + | sort -k3); }
task() { hq_field "$HQ_STORE/tasks/main/$1.md" "$2"; }
handoff() { printf -- '---\ntitle: %s 作業\nsid: %s\nworktree: %s\n---\n本文\n' "$1" "$1" "${2:-}" > "$HQ_STORE/$1.md"; }

mkdir -p "$HQ_STORE"
handoff S7
handoff S8
same "タスクの無い保管先では、一覧も片付けも何も出さない" "" "$("$ledger" list task; "$ledger" end S7 merged; "$ledger" unlinked S7)"

steps='"steps":["デザイン案","本実装","画面の承認","PR"]'
first='[{"title":"新しいページ",'$steps',"tasks":[{"title":"ダイオード","done":true},{"title":"抵抗器","session":"S7","step":"本実装"},"コンデンサ",{"title":"図","tasks":["断面","グラフ"]}]},{"title":"測定","session":["S8"],"step":"1 回目"}]'
same "まとめて足すと、番号の付いた一覧が出る" "- T1 新しいページ 1/5
  - T2 ダイオード 完了
  - T3 抵抗器 S7 本実装
  - T4 コンデンサ
  - T5 図 0/2
    - T6 断面
    - T7 グラフ
- T8 測定 S8 1 回目" "$(printf '%s' "$first" | "$ledger" add tasks)"
same "開いているタスクだけを並べる" "- T1 新しいページ 1/5
  - T3 抵抗器 S7 本実装
  - T4 コンデンサ
  - T5 図 0/2
    - T6 断面
    - T7 グラフ
- T8 測定 S8 1 回目" "$("$ledger" list task)"
same "タスクは台帳のフォルダに置かず、依頼と報告の一覧にも見張りにも出さない" "0  WATCH=nothing" "$(find "$HQ_STORE/ledger" -name '*.md' | wc -l | tr -d ' ') $("$ledger" list ask)$("$ledger" list R) $("$here/watch.sh" --status)"

# 誤りがあれば、何も足さずに理由を出す
one() { printf '[{"title":"ほか","tasks":["正しい",%s]}]' "$1"; }
refuse "JSON の打ち間違いは行を示す" '[{"title":"a",}]' "JSON として読めません（1 行目）" add tasks
refuse "空の一覧" '[]' "1 つ以上" add tasks
refuse "知らない欄" "$(one '{"title":"x","steps":["a","b"],"sesion":"S7"}')" "「x」に知らない欄があります: sesion" add tasks
refuse "空の見出し" "$(one '{"title":" "}')" "見出し（title）が空" add tasks
refuse "改行の入った見出し" "$(one '"a\nstate: done"')" "改行や制御文字" add tasks
refuse "長すぎる見出し" "$(one "\"$(printf '%0201d' 0)\"")" "200 文字まで" add tasks
refuse "段階の打ち間違い" '[{"title":"p","steps":["a","b"],"tasks":[{"title":"x","step":"c"}]}]' "使えるのは a・b です" add tasks
refuse "ハンドオフの無い子" "$(one '{"title":"x","session":"S99"}')" "S99 のハンドオフが保管先にありません" add tasks
refuse "S番号の形" "$(one '{"title":"x","session":"7"}')" "S12 の形で" add tasks
refuse "同じ見出し" "$(one '"正しい"')" "同じ所に 2 つある" add tasks
refuse "2 回目の登録" "$first" "すでに登録されています" add tasks
refuse "下にタスクを持つものの担当" '[{"title":"p","session":"S7","tasks":["x"]}]' "session を書けません" add tasks
refuse "done と step の両方" "$(one '{"title":"x","done":true,"step":"a"}')" "step を書けません" add tasks
refuse "done の打ち間違い" "$(one '{"title":"x","done":"true"}')" "true か false" add tasks
refuse "深すぎる入れ子" '[{"title":"1","tasks":[{"title":"2","tasks":[{"title":"3","tasks":[{"title":"4","tasks":[{"title":"5","tasks":["6"]}]}]}]}]}]' "5 段まで" add tasks
refuse "同じ名前の段階" '[{"title":"p","steps":["a","a"]}]' "同じ名前の段階" add tasks
refuse "担当のあるタスクの下" '["x"]' "下に足せません" add tasks --under T3
refuse "番号の打ち間違い" "" "T99 は台帳にありません" set T99 done

# 後から足す
same "見出しでまとまりを指して足す" "- T1 新しいページ 1/6
  - T9 トランジスタ" "$("$ledger" add task 新しいページ トランジスタ)"
same "入れ子の中のまとまりも見出しで指せる" "- T1 新しいページ 1/7
  - T5 図 0/3
    - T10 表" "$("$ledger" add task 図 表)"
same "新しいまとまりを段階つきで作る" "- T11 直し 0/2
  - T12 メニュー
  - T13 色" "$("$ledger" add task 直し メニュー 色 --steps 調査,修正)"
refuse "すでにあるまとまりの段階は変えない" "" "--steps は新しく作るときだけ" add task T11 文字 --steps a,b
refuse "知らない引数" "" "引数が読めません: --step" add task x --step a

# 子と結び付ける
same "S番号と一緒に結び付ける" "S1 S1 S1" "$("$ledger" next S T4 T9) $(task T4 sessions) $(task T9 sessions)"
refuse "打ち間違えた番号では S番号を使わない" "" "T99 は台帳にありません" next S T4 T99
refuse "まとまりには結び付けない" "" "下にタスクを持つまとまり" next S T1
refuse "終わったタスクには結び付けない" "" "完了にしてあります" next S T2
refuse "R には添えられない" "" "next S だけ" next R T4
same "添えなければ番号だけを出す" "S2 S3" "$("$ledger" next S) $("$ledger" next S)"
"$ledger" unlink S1 T9
"$ledger" link S2 T9 T12
same "後から付け替える" "S2 S2" "$(task T9 sessions) $(task T12 sessions)"
refuse "結び付いていないものは外せない" "" "結び付いていません" unlink S1 T9

# 依頼と一緒に段階を進める
prio=(--priority urgent --reason 承認待ち)
"$ledger" add ask S7 "抵抗器の画面" "${prio[@]}" --step 画面の承認 < /dev/null > /dev/null
same "依頼の段階へ進み、どのタスクの依頼かも残る" "画面の承認 T3" "$(task T3 step) $(hq_field "$HQ_STORE/ledger/main/U1.md" task)"
"$ledger" set U1 done
same "依頼が片付いても、段階は勝手に進まない" 画面の承認 "$(task T3 step)"
refuse "依頼の段階の打ち間違いでは、番号を使わない" "" "使えるのは" add ask S7 見出し "${prio[@]}" --step 承認
refuse "タスクが 2 件ある子では、どれかを尋ねる" "" "T9 T12" add merge S2 5 --step PR
refuse "ほかの子のタスクは受けない" "" "T3 は S2 に結び付いていません" add merge S2 5 --task T3
refuse "結び付いていない子" "" "S3 に結び付いたタスクがありません" add merge S3 5 --step PR
"$ledger" add merge S2 5 --step PR --task T9 > /dev/null
same "どのタスクかを渡せば進む" "PR T9" "$(task T9 step) $(hq_field "$HQ_STORE/ledger/main/merge-5.md" task)"
"$ledger" add U S7 "打つ" --host -- x --step y > /dev/null
same "-- より後ろの --step はコマンドのまま残る" "x --step y" "$(hq_field "$HQ_STORE/ledger/main/U2.md" command)"
"$ledger" add ask S7 "段階を書かない依頼" "${prio[@]}" < /dev/null > /dev/null
same "子のタスクが 1 件なら、書かなくても依頼に残る。段階は変えない" "T3 画面の承認" "$(hq_field "$HQ_STORE/ledger/main/U3.md" task) $(task T3 step)"
hint=$("$ledger" add ask S2 "どちらか分からない依頼" "${prio[@]}" 2>&1 < /dev/null)
[[ "$hint" == *"2 件あるため"*U4* ]] && same "2 件以上なら、依頼は足して --task を促す" "" "$(hq_field "$HQ_STORE/ledger/main/U4.md" task)" || { echo "FAIL --task を促す: $hint"; fail=1; }
"$ledger" step T12 修正
"$ledger" step T8 "2 回目の測定"
same "依頼を挟まずに書ける。段階の無いタスクでは自由な文" "修正 2 回目の測定" "$(task T12 step) $(task T8 step)"
[ $(($(date +%s) - $(task T12 stepped))) -lt 60 ] && echo "ok   段階を書いた時刻が残る" || { echo "FAIL 段階を書いた時刻"; fail=1; }

"$ledger" set T13 drop
refuse "まとまりは完了にできない" "" "自動で完了" set T1 done
refuse "知らない状態" "" "open・done・drop" set T4 wait
"$ledger" -l gone add task 取りやめ 下 > /dev/null
gone=$("$ledger" -l gone list task | sed -n 's/^- \(T[0-9]*\) .*/\1/p')
under=T$((${gone#T} + 1))
"$ledger" -l gone set "$gone" drop
refuse "取り消したまとまりの下には結び付けない" "" "上の $gone は取り消し" -l gone next S "$under"
refuse "取り消したものの段階" "" "取り消しにしてあります" step T13 修正
same "取り消したものは数えない" "- T11 直し 0/1
  - T12 メニュー S2 修正" "$("$ledger" list task | sed -n '/T11/,$p')"
same "--all では取り消しも出す" "  - T13 色 取り消し" "$("$ledger" list task --all | grep T13)"
same "台帳を分けても、番号は重ならない" "- T16 別の台帳" "$("$ledger" -l other add task 別の台帳)"

# 書く途中で失敗したら、その回の分を残さない
before=$(snapshot)
rc=0
(cd "$here" && PYTHONDONTWRITEBYTECODE=1 python3 - "$first" <<'PY') || rc=$?
import sys
import tasks
real, count = tasks.write_atomic, 0
def broken(path, text):
    global count
    count += 1
    if count == 3:
        raise OSError("disk full")
    real(path, text)
tasks.write_atomic = broken
book = tasks.Book("main")
try:
    tasks.write_plan(book, tasks.plan(book, ["a", "b", "c", "d"], ""))
except OSError:
    sys.exit(7)
PY
same "途中で書けなくなったら、足した分をすべて消す" "7 $before" "$rc $(snapshot)"

# 30 件を並べて打っても、番号が重ならない
for i in 1 2 3 4 5 6; do
  jq -nc --arg i "$i" '[{title: ("束" + $i), tasks: [range(5) | "件" + tostring]}]' | "$ledger" -l many add tasks > /dev/null &
done
wait
same "同時に足しても 36 件がそろう" "36 36" "$(find "$HQ_STORE/tasks/many" -name 'T*.md' | wc -l | tr -d ' ') $(sed -n 's/^id: //p' "$HQ_STORE"/tasks/many/T*.md | sort -u | wc -l | tr -d ' ')"
same "ロックを残さない" "" "$(find "$HQ_STORE" -name '.lock.d' -o -name '.tmp.*')"

# 持ち主を調べている間に、ほかがロックを取り直した場合を作る
retaken=$(
  # shellcheck source=_store.sh
  . "$here/_store.sh"
  lock="$tmp/retaken.lock.d"
  mkdir "$lock"; echo "1 終わった持ち主" > "$lock/owner"
  hq_proc_start() { [ "$1" = 1 ] && echo "2 今の持ち主" > "$lock/owner" || echo "今の持ち主"; }
  hq_lock "$lock" && echo 取れた || cat "$lock/owner"
)
same "取り直されたロックは外さない" "2 今の持ち主" "$retaken"

# 入出力の符号化を環境に左右されない
same "cp932 の環境でも UTF-8 で出す" "- T4 コンデンサ S1" "$(PYTHONIOENCODING=cp932 "$ledger" list task | grep T4 | sed 's/^ *//')"

# 子の片付け。偽の orca は作業ツリーを消すだけ、偽の gh は PR の状態を返す
mkdir -p "$tmp/bin"
cat > "$tmp/bin/orca" <<'SH'
#!/usr/bin/env bash
while [ $# -gt 0 ]; do case "$1" in --worktree) path=${2#path:}; shift ;; esac; shift; done
git -C "$FAKE_REPO" worktree remove --force "$path"
SH
printf '#!/usr/bin/env bash\n[ -z "${FAKE_GH_FAIL:-}" ] || exit 1\nprintf "%%b" "${FAKE_PRS:-}"\n' > "$tmp/bin/gh"
chmod +x "$tmp/bin/orca" "$tmp/bin/gh"
git init -q --bare "$tmp/origin.git"
git init -q -b main "$tmp/repo"
export FAKE_REPO="$tmp/repo" ORCA_CLI_COMMAND="$tmp/bin/orca" PATH="$tmp/bin:$PATH"
git -C "$tmp/repo" -c user.name=t -c user.email=t@example.com commit -q --allow-empty -m init
git -C "$tmp/repo" remote add origin "$tmp/origin.git"
git -C "$tmp/repo" push -q origin main
finish() { # finish <S番号> [push] — 作業ツリーを作って片付け、タスクの行だけを出す
  git -C "$tmp/repo" worktree add -q -b "b-$1" "$tmp/$1" main
  [ -z "${2:-}" ] || git -C "$tmp/$1" push -q origin "b-$1"
  handoff "$1" "$tmp/$1"
  (cd "$tmp/repo" && "$here/orca.sh" cleanup "$1.md") | grep '^TASK' || true
}
head=$(git -C "$tmp/repo" rev-parse main)
same "PR がマージされていれば、片付けで完了にする" "TASK_DONE=T3 抵抗器 done" "$(FAKE_PRS="MERGED $head\n" finish S7) $(task T3 state)"
same "マージが無ければ開いたまま残し、次に打つ物を出す" "TASK_OPEN=T4 コンデンサ（PR のマージを確かめられませんでした。終わっていれば ledger.sh set T4 done、やめたなら drop） open S1" "$(FAKE_PRS="CLOSED $head\n" finish S1) $(task T4 state) $(task T4 ended)"
same "2 件残っていれば、どちらも完了にしない" 2 "$(FAKE_PRS="MERGED $head\n" finish S2 | grep -c 'どれが終わったか')"
"$ledger" link S20 T4 > /dev/null
"$ledger" link S21 T4
same "ほかの担当が残っていれば完了にしない" "TASK_OPEN=T4 コンデンサ（ほかの担当が残っています: S21" "$(FAKE_PRS="MERGED $head\n" finish S20 | sed 's/。.*//')"
same "最後の担当の PR で完了にする" "TASK_DONE=T4 コンデンサ" "$(FAKE_PRS="MERGED $head\n" finish S21)"
"$ledger" link S22 T6; "$ledger" link S23 T7; "$ledger" link S24 T10
same "開いている PR があれば完了にしない" "TASK_OPEN=T6" "$(FAKE_PRS="MERGED $head\nOPEN $head\n" finish S22 | cut -d' ' -f1)"
same "マージの後に push したものがあれば完了にしない" "TASK_OPEN=T7" "$(FAKE_PRS="MERGED 0000\n" finish S23 push | cut -d' ' -f1)"
old=$(git -C "$tmp/repo" -c user.name=t -c user.email=t@example.com commit-tree -m old "$(git -C "$tmp/repo" rev-parse 'main^{tree}')")
"$ledger" link S25 T7
same "同じ名前のブランチの前の PR では完了にしない" "TASK_OPEN=T7" "$(FAKE_PRS="MERGED $old\n" finish S25 | cut -d' ' -f1)"
# 前の PR のブランチがリモートに残っていて、手元の続きは別の名前で push してある
"$ledger" link S26 T7
git -C "$tmp/repo" push -q origin main:refs/heads/b-S26
git -C "$tmp/repo" worktree add -q -b b-S26 "$tmp/S26" main
git -C "$tmp/S26" -c user.name=t -c user.email=t@example.com commit -q --allow-empty -m next
git -C "$tmp/S26" push -q origin b-S26:other
handoff S26 "$tmp/S26"
same "リモートに残る前の PR のブランチでは完了にしない" "TASK_OPEN=T7" "$( (cd "$tmp/repo" && FAKE_PRS="MERGED $head\n" "$here/orca.sh" cleanup S26.md) | grep '^TASK' | cut -d' ' -f1)"
# ls-remote だけを失敗させる。ブランチが消えたのと取り違えると、手元の先端が合うので完了になってしまう
"$ledger" link S27 T7
printf '#!/usr/bin/env bash\ncase " $* " in *" ls-remote "*) exit 128 ;; esac\nexec %q "$@"\n' "$(command -v git)" > "$tmp/bin/git"
chmod +x "$tmp/bin/git"
hash -r
same "リモートを確かめられなければ完了にしない" "TASK_OPEN=T7" "$(FAKE_PRS="MERGED $head\n" finish S27 | cut -d' ' -f1)"
rm "$tmp/bin/git"
hash -r
same "gh が失敗したら完了にしない" "TASK_OPEN=T10" "$(FAKE_GH_FAIL=1 finish S24 | cut -d' ' -f1)"
same "どのタスクにも結び付いていない子を知らせる" "TASK_NONE=S30（どのタスクにも結び付いていません。ledger.sh link S30 <T番号> で結び付けられます）" "$("$ledger" unlinked S30)"
same "台帳を分けていれば、その台帳の名前も示す" "ledger.sh -l only link S30" "$(HQ_STORE="$tmp/only" "$ledger" -l only add task 件 > /dev/null; HQ_STORE="$tmp/only" "$ledger" unlinked S30 | grep -o 'ledger.sh -l only link S30')"
same "結び付いた子では知らせない" "" "$("$ledger" unlinked S24)"

exit "$fail"
