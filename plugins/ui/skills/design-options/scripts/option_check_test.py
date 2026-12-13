#!/usr/bin/env python3
"""option_check_test.py — option_check.py が、比較のページに載せられない案を見逃さないことを確かめる。

`python3 option_check_test.py` で走る（Windows では python）。標準ライブラリだけを使い、CI には載せていない。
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


if __name__ == "__main__":
    unittest.main()
