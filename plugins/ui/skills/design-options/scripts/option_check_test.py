#!/usr/bin/env python3
"""option_check_test.py — option_check.py が、比較のページに載せられない案を見逃さないことを確かめる。

`python3 option_check_test.py` で走る（Windows では python）。標準ライブラリだけを使う。
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import option_check  # noqa: E402

GOOD = '<div class="card"><h2>通知</h2><p>メールで受け取る</p></div>\n<style>.card{padding:16px}</style>'


def md(*blocks: str) -> str:
    return "説明の文です。\n\n" + "\n\n".join(f"```html\n{b}\n```" for b in blocks) + "\n"


class CheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.texts = self.dir / "texts.txt"
        self.texts.write_text("通知\nメールで受け取る\n\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def check(self, content: str, *extra: str, raw: bool = False) -> tuple[int, str, Path]:
        src = self.dir / ("in.html" if raw else "in.md")
        src.write_text(content, encoding="utf-8")
        out = self.dir / "out.html"
        argv = [str(src), "--out", str(out), "--text-file", str(self.texts), *extra]
        if raw:
            argv.append("--raw")
        proc = subprocess.run([sys.executable, str(HERE / "option_check.py"), *argv], capture_output=True)
        return proc.returncode, proc.stdout.decode("utf-8"), out

    def test_single_block_ok(self) -> None:
        code, stdout, out = self.check(md(GOOD))
        self.assertEqual((code, stdout.strip()), (0, "OK"))
        self.assertEqual(out.read_text(encoding="utf-8").strip(), GOOD)

    def test_two_blocks_ng(self) -> None:
        code, stdout, _ = self.check(md(GOOD, GOOD))
        self.assertEqual(code, 1)
        self.assertIn("NG=", stdout)

    def test_no_block_ng(self) -> None:
        self.assertEqual(self.check("HTML はありません。")[0], 1)

    def test_script_tag_ng(self) -> None:
        self.assertEqual(self.check(md(GOOD + "<SCRIPT>alert(1)</SCRIPT>"))[0], 1)

    def test_event_handler_ng(self) -> None:
        self.assertEqual(self.check(md(GOOD + '<button onclick="x()">押す</button>'))[0], 1)

    def test_external_font_ng(self) -> None:
        self.assertEqual(self.check(md(GOOD + "<style>@import url(https://fonts.example/x.css);</style>"))[0], 1)

    def test_protocol_relative_src_ng(self) -> None:
        self.assertEqual(self.check(md(GOOD + '<img src="//cdn.example/a.png">'))[0], 1)

    def test_data_uri_ok(self) -> None:
        self.assertEqual(self.check(md(GOOD + '<img src="data:image/png;base64,AAAA">'))[0], 0)

    def test_missing_text_ng(self) -> None:
        code, stdout, _ = self.check(md('<div class="card"><h2>通知</h2></div>'))
        self.assertEqual(code, 1)
        self.assertIn("メールで受け取る", stdout)

    def test_raw_html_ok(self) -> None:
        self.assertEqual(self.check(GOOD, raw=True)[0], 0)

    def test_extract_ignores_other_languages(self) -> None:
        self.assertEqual(option_check.extract_blocks("```css\na{}\n```\n" + md(GOOD)), [GOOD])

    def test_japanese_text_in_cp932_env(self) -> None:
        src = self.dir / "in.md"
        src.write_text(md(GOOD + "<p>— 記号</p>"), encoding="utf-8")
        env = {**os.environ, "PYTHONIOENCODING": "cp932"}
        proc = subprocess.run(
            [sys.executable, str(HERE / "option_check.py"), str(src), "--out", str(self.dir / "o.html"),
             "--text-file", str(self.texts)],
            capture_output=True, env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))

    # 見えている文言だけを数える

    def ng(self, html: str) -> None:
        code, stdout, _ = self.check(md(html))
        self.assertEqual(code, 1, stdout)

    def test_text_only_in_comment_ng(self) -> None:
        self.ng('<h2>通知</h2><!-- メールで受け取る -->')

    def test_text_only_in_style_ng(self) -> None:
        self.ng('<h2>通知</h2><style>/* メールで受け取る */</style>')

    def test_text_only_in_hidden_ng(self) -> None:
        self.ng('<h2>通知</h2><p hidden>メールで受け取る</p>')

    def test_text_only_in_display_none_ng(self) -> None:
        self.ng('<h2>通知</h2><div style="color:red; display : none"><p>メールで受け取る</p></div>')

    def test_text_only_in_attribute_ng(self) -> None:
        self.ng('<h2>通知</h2><p title="メールで受け取る">x</p>')

    def test_text_must_match_whole_element(self) -> None:
        self.ng('<h2>通知設定</h2><p>メールで受け取る</p>')

    def test_text_across_inline_elements_ok(self) -> None:
        self.assertEqual(self.check(md('<h2> 通知 </h2><label><input type="checkbox"> メールで<b>受け取る</b></label>'))[0], 0)

    def test_text_after_hidden_sibling_ok(self) -> None:
        self.assertEqual(self.check(md('<p hidden>x</p><br><h2>通知</h2><p>メールで受け取る</p>'))[0], 0)

    # 載せられない要素と URL

    def test_iframe_ng(self) -> None:
        self.ng(GOOD + '<iframe srcdoc="x"></iframe>')

    def test_object_embed_ng(self) -> None:
        self.ng(GOOD + '<object></object>')
        self.ng(GOOD + '<embed type="image/svg+xml">')

    def test_link_and_base_ng(self) -> None:
        self.ng(GOOD + '<link rel="stylesheet" href="a.css">')
        self.ng(GOOD + '<base href="/">')

    def test_meta_refresh_ng(self) -> None:
        self.ng(GOOD + '<meta http-equiv="Refresh" content="0;url=x">')

    def test_meta_charset_ok(self) -> None:
        self.assertEqual(self.check(md('<meta charset="utf-8">' + GOOD))[0], 0)

    def test_form_action_ng(self) -> None:
        self.ng(GOOD + '<form action="/send"></form>')
        self.ng(GOOD + '<button formaction="/send">送る</button>')

    def test_javascript_url_ng(self) -> None:
        self.ng(GOOD + '<a href=" JavaScript:alert(1)">x</a>')

    def test_relative_src_ng(self) -> None:
        self.ng(GOOD + '<img src="images/a.png">')

    def test_srcset_and_poster_ng(self) -> None:
        self.ng(GOOD + '<img srcset="a.png 2x">')
        self.ng(GOOD + '<video poster="a.png"></video>')

    def test_svg_xlink_href_ng(self) -> None:
        self.ng(GOOD + '<svg><image xlink:href="a.png"/></svg>')

    def test_css_url_ng(self) -> None:
        self.ng(GOOD + '<style>.a{background:url(a.png)}</style>')
        self.ng(GOOD + '<div style="background-image:url( \'/a.png\' )">x</div>')

    def test_css_url_data_and_fragment_ok(self) -> None:
        html = GOOD + '<style>.a{background:url("data:image/png;base64,AA")} .b{fill:url(#g)}</style>'
        self.assertEqual(self.check(md(html))[0], 0)

    def test_any_import_ng(self) -> None:
        self.ng(GOOD + '<style>@import "local.css";</style>')

    def test_link_href_to_fragment_ok(self) -> None:
        self.assertEqual(self.check(md(GOOD + '<a href="#top">上へ</a>'))[0], 0)

    # ブラウザと検査の解釈のずれ

    def test_markup_inside_svg_style_ng(self) -> None:
        self.ng(GOOD + '<svg><style><img src="x.png"></style></svg>')

    def test_charref_inside_svg_style_ng(self) -> None:
        self.ng(GOOD + '<svg><style>.a{background:&#117;rl(a.png)}</style></svg>')

    def test_self_closing_style_ng(self) -> None:
        self.ng(GOOD + '<style/>.a{background:url(a.png)}</style>')

    def test_obsolete_raw_text_elements_ng(self) -> None:
        for tag in ("xmp", "noembed", "noframes", "noscript", "plaintext"):
            self.ng(GOOD + f'<{tag}>x</{tag}>')

    def test_tag_inside_textarea_or_title_ng(self) -> None:
        self.ng(GOOD + '<textarea><b>x</b></textarea>')
        self.ng('<title><b>x</b></title>' + GOOD)

    def test_escaped_tags_in_rcdata_ok(self) -> None:
        html = '<title>&lt;b&gt;</title>' + GOOD + '<textarea>&lt;b&gt;と 1 < 2</textarea>'
        self.assertEqual(self.check(md(html))[0], 0)

    def test_unfinished_tag_before_rcdata_end_ng(self) -> None:
        self.ng(GOOD + """<textarea><a title='</textarea><img src="https://example.com/x">""")

    def test_title_and_textarea_ok(self) -> None:
        html = '<!DOCTYPE html><html><head><title>設定</title></head><body>' + GOOD + '<textarea>メモ</textarea></body></html>'
        self.assertEqual(self.check(md(html))[0], 0)

    def test_abrupt_comment_ng(self) -> None:
        self.ng(GOOD + '<!--> <img src="//e.example/a.png"> -->')
        self.ng(GOOD + '<!---> <img src="//e.example/a.png"> -->')
        self.ng(GOOD + '<!-- a --!> <img src="//e.example/a.png"> -->')

    def test_plain_comment_ok(self) -> None:
        self.assertEqual(self.check(md('<!-- 見出し -->' + GOOD))[0], 0)

    def test_cdata_and_pi_ng(self) -> None:
        self.ng(GOOD + '<svg><![CDATA[ x ]]></svg>')
        self.ng(GOOD + '<?xml version="1.0"?>')

    def test_ping_ng(self) -> None:
        self.ng(GOOD + '<a href="#top" ping="https://e.example/p">x</a>')

    def test_svg_presentation_url_ng(self) -> None:
        self.ng(GOOD + '<svg><rect fill="url(https://e.example/a.svg#g)"/></svg>')

    def test_svg_presentation_escape_ng(self) -> None:
        self.ng(GOOD + '<svg><rect fill="u\\72l(https://e.example/a.svg#g)"/></svg>')
        self.ng(GOOD + '<svg><path marker-end="u\\rl(m.svg#a)"/></svg>')

    def test_svg_presentation_fragment_ok(self) -> None:
        self.assertEqual(self.check(md(GOOD + '<svg><rect fill="url(#g)"/></svg>'))[0], 0)

    def test_comment_or_end_tag_inside_textarea_ng(self) -> None:
        self.ng(GOOD + '<textarea><!--</textarea><img src="//e.example/a.png">--></textarea>')
        self.ng(GOOD + '<textarea></p></textarea>')

    def test_duplicate_attribute_ng(self) -> None:
        self.ng(GOOD + '<img src="x.png" src="data:image/png;base64,AA">')

    def test_javascript_inside_value_ng(self) -> None:
        self.ng(GOOD + '<img srcset="data:image/png;base64,AA 1x, javascript:alert(1) 2x">')

    def test_svg_animate_href_ng(self) -> None:
        self.ng(GOOD + '<svg><a><set attributeName="href" to="https://e.example"/></a></svg>')

    def test_href_with_tab_and_backslash_ng(self) -> None:
        self.ng(GOOD + '<a href="/\t/e.example">x</a>')
        self.ng(GOOD + '<a href="\\\\e.example">x</a>')

    def test_svg_use_href_ng(self) -> None:
        self.ng(GOOD + '<svg><use href="sprite.svg#a"/></svg>')
        self.ng(GOOD + '<svg><image href="a.png"/></svg>')

    def test_svg_use_fragment_ok(self) -> None:
        html = GOOD + '<svg><defs><g id="a"></g></defs><use href="#a"/></svg>'
        self.assertEqual(self.check(md(html))[0], 0)

    def test_css_escape_ng(self) -> None:
        self.ng(GOOD + '<style>.a{background:u\\72l(a.png)}</style>')

    def test_css_image_set_ng(self) -> None:
        self.ng(GOOD + '<style>.a{background-image:image-set("a.png" 1x)}</style>')

    # 読めない入力

    def test_missing_source_exits_2(self) -> None:
        proc = subprocess.run([sys.executable, str(HERE / "option_check.py"), str(self.dir / "none.md"),
                               "--out", str(self.dir / "o.html")], capture_output=True)
        self.assertEqual(proc.returncode, 2)

    def test_not_utf8_exits_2(self) -> None:
        src = self.dir / "in.md"
        src.write_bytes(b"\x82\xa0\xff")
        proc = subprocess.run([sys.executable, str(HERE / "option_check.py"), str(src),
                               "--out", str(self.dir / "o.html")], capture_output=True)
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
