# _sessions.sh — セッションの登録の探索と、アカウントごとの sessions のリンク掛け直し。source して使う。
# _store.sh を先に source しておくこと。
#
# 環境変数で、本物の登録を汚さずに試せる。
#   HQ_SESSION_DIRS      登録のフォルダ（コロン区切り）。既定は共有先と、各アカウントの home/sessions
#   HQ_SHARED_SESSIONS   共有先。既定は ~/.claude/sessions
#   HQ_PROFILES_GLOB     アカウントの home の glob。既定は ~/.orca/claude-profiles/*/home

hq_sessions_script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

hq_shared_sessions() { printf '%s' "${HQ_SHARED_SESSIONS:-$HOME/.claude/sessions}"; }
hq_profile_homes() {
  local pattern=${HQ_PROFILES_GLOB:-$HOME/.orca/claude-profiles/*/home}
  # shellcheck disable=SC2086
  compgen -G "$pattern" || true
}

# 登録のフォルダを 1 行 1 つで出す。
hq_session_dirs() {
  if [ -n "${HQ_SESSION_DIRS:-}" ]; then
    tr ':' '\n' <<< "$HQ_SESSION_DIRS"
    return
  fi
  hq_shared_sessions; echo
  local home
  while IFS= read -r home; do
    [ -n "$home" ] && [ -d "$home/sessions" ] && echo "$home/sessions"
  done < <(hq_profile_homes)
}

# hq_sessions_scan [--session-id ID] [--cwd パス]: 生きているセッションを新しい順に出す（sessions_scan.py）。
hq_sessions_scan() {
  local dirs=()
  mapfile -t dirs < <(hq_session_dirs)
  python3 -I "$hq_sessions_script_dir/sessions_scan.py" "$@" "${dirs[@]}"
}

# 各アカウントの home/sessions が実ディレクトリなら、中身を共有先へ写してリンクに戻す。
# 出力: 直したときは「LINK=fixed <home>」、失敗したときは「LINK=failed <home> (理由)」。何も変えなければ何も出さない。
# 写すときは新しい方を残す（cp -u は更新時刻で比べる）。写しても更新時刻は元のままにし（--preserve=timestamps）、
# 複数のアカウントを順に写しても、同じ pid の登録は更新の新しい方が共有先に残る。
# 失敗があれば戻り値 1。Orca は、アカウントの切り替えと子の起動のたびに実体へ作り直すことがある。
hq_relink_sessions() {
  local shared home bak rc=0
  shared=$(hq_shared_sessions)
  while IFS= read -r home; do
    [ -n "$home" ] || continue
    if [ -d "$home/sessions" ] && [ "$(readlink -f "$home/sessions")" = "$(readlink -f "$shared")" ]; then
      continue
    fi
    if [ ! -d "$shared" ]; then
      echo "LINK=failed $home (共有先が無い: $shared)"; rc=1; continue
    fi
    if [ ! -e "$home/sessions" ]; then
      # 無いか壊れたリンク。リンクだけ作る
      if ln -sfT "$shared" "$home/sessions"; then echo "LINK=fixed $home"; else echo "LINK=failed $home (リンクを作れない)"; rc=1; fi
      continue
    fi
    if [ -L "$home/sessions" ]; then
      # 別の場所を指すリンク。中身は残したまま向き先だけ直す
      cp -ru --preserve=timestamps "$home/sessions/." "$shared/" || { echo "LINK=failed $home (写せない)"; rc=1; continue; }
      if ln -sfT "$shared" "$home/sessions"; then echo "LINK=fixed $home"; else echo "LINK=failed $home (リンクを作れない)"; rc=1; fi
      continue
    fi
    bak="$home/sessions.pre-share-$(date +%Y%m%d-%H%M%S)"
    cp -ru --preserve=timestamps "$home/sessions/." "$shared/" || { echo "LINK=failed $home (写せない)"; rc=1; continue; }
    mv "$home/sessions" "$bak" || { echo "LINK=failed $home (退避できない)"; rc=1; continue; }
    if ! ln -s "$shared" "$home/sessions"; then
      mv "$bak" "$home/sessions"
      echo "LINK=failed $home (リンクを作れず、元へ戻した)"; rc=1; continue
    fi
    # 写す間と退避する間に書かれた登録を、リンクにした後で拾う
    if cp -ru --preserve=timestamps "$bak/." "$shared/"; then
      echo "LINK=fixed $home (退避先: $bak)"
    else
      echo "LINK=failed $home (写し直しに失敗。$bak の中身を $shared へ手で写す)"; rc=1
    fi
  done < <(hq_profile_homes)
  return "$rc"
}
