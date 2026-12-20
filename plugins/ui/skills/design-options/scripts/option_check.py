#!/usr/bin/env python3
r"""option_check.py — 見た目の案の HTML を取り出し、比較のページに載せられるかを検査する。

使い方（Windows では python3 の代わりに python で打つ）:
  python3 option_check.py <入力> --out <HTML の書き出し先> [--text-file <必ず含む文言の一覧>] [--raw]
      入力が Markdown（Codex の返事など）なら ```html のブロックを取り出す。--raw なら入力をそのまま HTML とみなす。
      満たさない条件ごとに NG=<理由> を出して終了 1、すべて満たせば OK を出して終了 0。
      ファイルを読めない・UTF-8 でない・書き出せないときは終了 2。
      取り出した HTML は、検査の結果によらず --out に書く（ブロックが 1 つのときだけ）。

検査する条件:
  - HTML のブロックがちょうど 1 つ
  - script・iframe・object・embed・link・base・meta の refresh・action のある form が無い。
    xmp・noembed・noframes・noscript・plaintext が無く、title・textarea の中にタグ・コメントが無い。
    中に < か > があるコメント・CDATA・処理命令・DOCTYPE 以外の宣言が無い
  - イベントハンドラ（onclick= など）と javascript: を含む値が無い。同じ属性を 2 回書かない
  - src・srcset・poster・data・action・formaction・background・ping などが data: だけを読む。xlink:href と、
    SVG の image・use・feImage の href は data: か # だけを指す。animate・set で href を書き換えない
  - href が http:・https:・// で始まる外部を指さない（タブ・改行を除き、\ を / とみなして判定する）
  - CSS（style、fill・stroke・filter・mask・clip-path・marker-*・cursor の値を含む）の url() が data: か # だけを指す。@import・image-set()・エスケープ（\）が無い。<style> の中に < と & が無い。
    <style/> のように、中身を持つ要素を / で閉じない
  - --text-file の各行（空行を除く）が、見えている要素の文言と空白を詰めて一致する。
    コメント・style・script・template・title、hidden や display:none の要素の中、属性の値は数えない。
    例外として、placeholder と、ボタンの input の value は見えている文言に数える

Claude 案と Codex 案の両方に、同じ条件で使う。満たさない案は黙って直さない。
標準ライブラリだけを使い、Linux・macOS・Windows で動く。
"""
from __future__ import annotations

import argparse
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

EXIT_NG = 1
EXIT_USAGE = 2

BLOCK = re.compile(r"^```html[ \t]*\r?\n(.*?)\r?\n```[ \t]*$", re.DOTALL | re.MULTILINE | re.IGNORECASE)
CSS_URL = re.compile(r"""url\(\s*(['"]?)(.*?)\1\s*\)""", re.IGNORECASE | re.DOTALL)
CSS_IMPORT = re.compile(r"@import\b", re.IGNORECASE)
CSS_IMAGE_SET = re.compile(r"image-set\(", re.IGNORECASE)
DISPLAY_NONE = re.compile(r"display\s*:\s*none", re.IGNORECASE)
EXTERNAL = re.compile(r"^(?:https?:|//)", re.IGNORECASE)

# 中身を生のテキストとして読む古い要素も、ブラウザとこの検査で読み方がずれるので断る
FORBIDDEN = {
    "script", "iframe", "object", "embed", "link", "base", "frame", "frameset",
    "xmp", "noembed", "noframes", "noscript", "plaintext",
}
# 中身を文字として読む要素。この検査は中のタグを要素として読むので、中のタグを断る
RCDATA = {"title", "textarea"}
DATA_ONLY = {
    "src", "srcset", "poster", "data", "action", "formaction", "background",
    "ping", "manifest", "lowsrc", "dynsrc", "codebase", "archive", "imagesrcset",
}
# 文書の中の要素（#id）を指すのはよい
SVG_REF = {"image", "use", "feimage", "tref"}
SVG_ANIMATE = {"animate", "set", "animatetransform", "animatemotion"}
# ブラウザが CSS として読み、エスケープも解く SVG の属性。url() を書けるので、値を必ず CSS として検査する
CSS_ATTRS = {"fill", "stroke", "filter", "mask", "clip-path", "marker-start", "marker-mid", "marker-end", "cursor"}
URL_SPACE = "".join(chr(c) for c in range(0x21))
INVISIBLE = {"style", "script", "template", "title"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
BUTTON_INPUTS = {"button", "submit", "reset"}
# ブラウザは <style/> と書いても閉じず、後ろを生のテキストとして読む。この検査は閉じたとみなすのでずれる
RAW_TEXT = {"style", "title", "textarea", "xmp", "noembed", "noframes", "noscript", "plaintext"}


def normalize(text: str) -> str:
    return " ".join(text.split())


def extract_blocks(text: str) -> list[str]:
    return [m.group(1) for m in BLOCK.finditer(text)]


class _Scan(HTMLParser):
    """載せられない要素・URL を拾い、見えている要素の文言を集める。"""

    def __init__(self, html: str) -> None:
        super().__init__(convert_charrefs=True)
        self.html = html
        self.line_starts = [0] + [m.end() for m in re.finditer("\n", html)]
        self.found: list[str] = []
        self.visible: set[str] = set()
        self.chunks: list[str] = []
        # 開いている要素ごとに (タグ, 見えないか, chunks の始まり) を持つ
        self.stack: list[tuple[str, bool, int]] = []

    def _hidden(self) -> bool:
        return bool(self.stack) and self.stack[-1][1]

    def _add(self, problem: str) -> None:
        if problem not in self.found:
            self.found.append(problem)

    def _css(self, css: str) -> None:
        # エスケープを解くと url( や @import を隠せるので、エスケープそのものを断る
        if "\\" in css:
            self._add("CSS にエスケープ（\\）がある")
        if CSS_IMPORT.search(css):
            self._add("CSS の @import がある")
        if CSS_IMAGE_SET.search(css):
            self._add("CSS の image-set() がある")
        for m in CSS_URL.finditer(css):
            value = m.group(2).strip()
            if not value.lower().startswith(("data:", "#")):
                self._add(f"CSS の url() が外のファイルを読む: {value}")

    def _check(self, tag: str, attrs: list[tuple[str, str | None]]) -> bool:
        """要素と属性を検査し、この要素が見えないかを返す。"""
        if tag in FORBIDDEN:
            self._add(f"<{tag}> がある")
        values = {name: (value or "") for name, value in attrs}
        if len(values) != len(attrs):
            # ブラウザは最初の値を、この検査は最後の値を使うので、ずれを避けて断る
            self._add(f"<{tag}> に同じ属性が 2 回ある")
        if tag in SVG_ANIMATE and values.get("attributename", "").strip().lower() in {"href", "xlink:href"}:
            self._add(f"<{tag}> が href を書き換える")
        if tag == "meta" and values.get("http-equiv", "").strip().lower() == "refresh":
            self._add("<meta http-equiv=refresh> がある")
        if tag == "form" and "action" in values:
            self._add("<form action> がある")
        for name, value in values.items():
            stripped = "".join(value.split()).lower()
            if name.startswith("on"):
                self._add(f"イベントハンドラ（{name}=）がある")
            if "javascript:" in stripped:
                self._add(f"javascript: の値がある（{name}=）")
            if name in DATA_ONLY and value.strip() and not stripped.startswith("data:"):
                self._add(f"{name}= が外のファイルを読む: {value.strip()}")
            refers = name == "xlink:href" or (name == "href" and tag in SVG_REF)
            if refers and value.strip() and not stripped.startswith(("data:", "#")):
                self._add(f"{name}= が外のファイルを読む: {value.strip()}")
            # URL の読み方に合わせ、タブ・改行を除き、\ を / とみなす
            url = re.sub(r"[\t\n\r]", "", value).replace("\\", "/").strip(URL_SPACE)
            if name == "href" and EXTERNAL.match(url):
                self._add(f"href= が外を指す: {value.strip()}")
            # SVG の fill="url(...)" のように、属性の値にも CSS の url() を書ける
            if name == "style" or name in CSS_ATTRS or "url(" in stripped:
                self._css(value)
        if not self._hidden():
            if values.get("placeholder"):
                self.visible.add(normalize(values["placeholder"]))
            if tag == "input" and values.get("type", "").lower() in BUTTON_INPUTS and values.get("value"):
                self.visible.add(normalize(values["value"]))
        return (
            self._hidden()
            or tag in INVISIBLE
            or "hidden" in values
            or bool(DISPLAY_NONE.search(values.get("style", "")))
        )

    def _rcdata(self) -> str | None:
        return next((t for t, _, _ in self.stack if t in RCDATA), None)

    def _inside_rcdata(self, what: str) -> None:
        # ブラウザは対応する閉じタグまでを文字として読むので、中のタグ・コメント・宣言で読み方がずれる
        open_tag = self._rcdata()
        if open_tag:
            self._add(f"<{open_tag}> の中に {what} がある")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._inside_rcdata(f"<{tag}>")
        if tag in RCDATA:
            # HTMLParser の版によっては中のタグも文字として渡る。
            # 文字参照の復号前に、閉じタグまでの最初のマークアップを調べる。
            line, column = self.getpos()
            start = self.line_starts[line - 1] + column + len(self.get_starttag_text())
            markup = re.compile(r"<[a-zA-Z!?/]").search(self.html, start)
            if markup and not re.match(rf"</{tag}(?=[\s/>])", self.html[markup.start():], re.I):
                self._add(f"<{tag}> の中にタグまたは宣言がある")
        hidden = self._check(tag, attrs)
        if tag not in VOID:
            self.stack.append((tag, hidden, len(self.chunks)))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._inside_rcdata(f"<{tag}/>")
        if tag in RAW_TEXT:
            self._add(f"<{tag}/> と閉じている")
        self._check(tag, attrs)

    def handle_comment(self, data: str) -> None:
        self._inside_rcdata("コメント")
        # <!--> や --!> の終わり方は、ブラウザとこの検査で読み方がずれる
        if "<" in data or ">" in data:
            self._add("コメントの中に < か > がある")

    def handle_decl(self, decl: str) -> None:
        self._inside_rcdata("宣言")
        if not decl.lower().startswith("doctype"):
            self._add(f"<!{decl}> がある")

    def unknown_decl(self, data: str) -> None:
        self._add("CDATA などの宣言がある")

    def handle_pi(self, data: str) -> None:
        self._add("処理命令（<?…>）がある")

    def handle_endtag(self, tag: str) -> None:
        rcdata = self._rcdata()
        if rcdata and tag != rcdata:
            self._inside_rcdata(f"</{tag}>")
        if not any(t == tag for t, _, _ in self.stack):
            return
        # 閉じ忘れの子もここで閉じる
        while self.stack:
            open_tag, hidden, start = self.stack.pop()
            if not hidden:
                self.visible.add(normalize("".join(self.chunks[start:])))
            if open_tag == tag:
                break

    def handle_data(self, data: str) -> None:
        if self.stack and self.stack[-1][0] == "style":
            # SVG の中の <style> では、ブラウザは中のタグを要素として読む
            # 文字参照も解くので、&#117;rl( のように url( を隠せる
            if "<" in data:
                self._add("<style> の中に < がある")
            if "&" in data:
                self._add("<style> の中に & がある")
            self._css(data)
        if self._hidden():
            return
        self.chunks.append(data)
        self.visible.add(normalize(data))

    def close(self) -> None:
        super().close()
        while self.stack:
            self.handle_endtag(self.stack[-1][0])


def problems(html: str, texts: list[str]) -> list[str]:
    scan = _Scan(html)
    scan.feed(html)
    scan.close()
    found = list(scan.found)
    found.extend(f"文言が無い: {t}" for t in texts if normalize(t) not in scan.visible)
    return found


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="option_check.py")
    parser.add_argument("source")
    parser.add_argument("--out", required=True)
    parser.add_argument("--text-file")
    parser.add_argument("--raw", action="store_true")
    args = parser.parse_args(argv)

    try:
        text = Path(args.source).read_text(encoding="utf-8-sig")
        texts = []
        if args.text_file:
            lines = Path(args.text_file).read_text(encoding="utf-8-sig").splitlines()
            texts = [line.strip() for line in lines if line.strip()]
    except (OSError, UnicodeDecodeError) as e:
        print(f"option_check.py: UTF-8 のファイルとして読めません: {e}", file=sys.stderr)
        return EXIT_USAGE

    blocks = [text] if args.raw else extract_blocks(text)
    if len(blocks) != 1:
        print(f"NG=HTML のブロックが {len(blocks)} 個ある（1 個であること）")
        return EXIT_NG
    html = blocks[0]
    try:
        with open(args.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(html)
    except OSError as e:
        print(f"option_check.py: 書き出せません: {e}", file=sys.stderr)
        return EXIT_USAGE
    found = problems(html, texts)
    for p in found:
        print(f"NG={p}")
    if found:
        return EXIT_NG
    print("OK")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
