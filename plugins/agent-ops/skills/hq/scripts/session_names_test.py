#!/usr/bin/env python3
"""session_names_test.py — session_names.py がセッション名を取り違えないことを確かめる。

`python3 session_names_test.py` で走る。標準ライブラリだけを使い、CI には載せていない。
session_names.py を触るときに手元で走らせること。

登録簿と会話の記録は、判定に効く項目だけを残して一時ディレクトリに作る。
"""
import json
import os
import tempfile
import unittest
from pathlib import Path

import session_names


def entry(kind: str, **fields) -> str:
    return json.dumps({"type": kind, **fields}, ensure_ascii=False)


class TitleOfTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        (self.base / "projects" / "-repo").mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write(self, session_id: str, *lines: str) -> None:
        path = self.base / "projects" / "-repo" / f"{session_id}.jsonl"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_rename_wins_over_later_auto_title(self) -> None:
        # Arrange
        self.write(
            "s1",
            entry("ai-title", aiTitle="担当者が空の issue"),
            entry("custom-title", customTitle="HQ 残タスクの一括対応"),
            entry("ai-title", aiTitle="あとから付いた題"),
        )
        # Act
        got = session_names.title_of(self.base, "s1")
        # Assert
        self.assertEqual(got, ("HQ 残タスクの一括対応", "rename"))

    def test_latest_rename_is_used(self) -> None:
        # Arrange
        self.write(
            "s1",
            entry("custom-title", customTitle="古い名前"),
            entry("custom-title", customTitle="S44 HQ の改善"),
        )
        # Act
        got = session_names.title_of(self.base, "s1")
        # Assert
        self.assertEqual(got, ("S44 HQ の改善", "rename"))

    def test_auto_title_when_never_renamed(self) -> None:
        # Arrange
        self.write("s1", entry("ai-title", aiTitle="仮の題"), entry("ai-title", aiTitle="S44 HQ の改善"))
        # Act
        got = session_names.title_of(self.base, "s1")
        # Assert
        self.assertEqual(got, ("S44 HQ の改善", "auto"))

    def test_text_mentioning_custom_title_is_ignored(self) -> None:
        # Arrange: 会話の本文に記録の形式が引用されても、名前として拾わない
        quoted = '{"type":"custom-title","customTitle":"引用された名前"}'
        self.write("s1", entry("ai-title", aiTitle="S44 HQ の改善"), entry("user", message={"content": quoted}))
        # Act
        got = session_names.title_of(self.base, "s1")
        # Assert
        self.assertEqual(got, ("S44 HQ の改善", "auto"))

    def test_reads_across_chunk_boundaries(self) -> None:
        # Arrange: 名前の行が読み込みの区切りをまたぎ、区切りより長い行も挟まる
        short = entry("user", message={"content": "x" * 100})
        long = entry("user", message={"content": "y" * 1000})
        self.write("s1", entry("custom-title", customTitle="S44 HQ の改善"), *[short, long] * 20)
        original = session_names.CHUNK
        session_names.CHUNK = 256
        self.addCleanup(setattr, session_names, "CHUNK", original)
        # Act
        got = session_names.title_of(self.base, "s1")
        # Assert
        self.assertEqual(got, ("S44 HQ の改善", "rename"))

    def test_cleared_rename_falls_back_to_auto_title(self) -> None:
        # Arrange: 名前を付けた後に消した
        self.write(
            "s1",
            entry("custom-title", customTitle="古い名前"),
            entry("ai-title", aiTitle="S44 HQ の改善"),
            entry("custom-title", customTitle=""),
        )
        # Act
        got = session_names.title_of(self.base, "s1")
        # Assert
        self.assertEqual(got, ("S44 HQ の改善", "auto"))

    def test_stops_after_recent_auto_titles(self) -> None:
        # Arrange: 最近の題の行に custom-title が無ければ、ずっと前の名前は拾わない
        self.write(
            "s1",
            entry("custom-title", customTitle="ずっと前の名前"),
            entry("ai-title", aiTitle="仮の題"),
            entry("ai-title", aiTitle="S44 HQ の改善"),
            entry("ai-title", aiTitle="S44 HQ の改善"),
        )
        # Act
        got = session_names.title_of(self.base, "s1")
        # Assert
        self.assertEqual(got, ("S44 HQ の改善", "auto"))

    def test_missing_transcript(self) -> None:
        # Arrange & Act
        got = session_names.title_of(self.base, "none")
        # Assert
        self.assertEqual(got, ("", "none"))


class MatchesTest(unittest.TestCase):
    def test_s_number_matches_only_its_own_session(self) -> None:
        # Arrange
        titles = ["S4 古いタスク", "S42 見積明細の3階層化", "S43 注文画面のデザイン差分"]
        # Act
        got = [t for t in titles if session_names.matches("S4", "myapp-00", t)]
        # Assert
        self.assertEqual(got, ["S4 古いタスク"])

    def test_whole_session_name_or_internal_name(self) -> None:
        # Arrange & Act & Assert
        self.assertTrue(session_names.matches("HQ 残タスクの一括対応", "myapp-00", "HQ 残タスクの一括対応"))
        self.assertTrue(session_names.matches("myapp-00", "myapp-00", "HQ 残タスクの一括対応"))
        self.assertFalse(session_names.matches("myapp-0", "myapp-00", "HQ 残タスクの一括対応"))
        self.assertFalse(session_names.matches("着手可能", "myapp-00", "HQ 残タスクの一括対応"))


class NbspTest(unittest.TestCase):
    NBSP_TITLE = "S45\u00a0検索結果の並び順を直す"

    def test_s_number_matches_title_with_nbsp(self) -> None:
        # Arrange & Act & Assert
        self.assertTrue(session_names.matches("S45", "myapp-00", self.NBSP_TITLE))
        self.assertFalse(session_names.matches("S4", "myapp-00", self.NBSP_TITLE))

    def test_whole_title_with_ordinary_space_matches_nbsp_title(self) -> None:
        # Arrange & Act & Assert
        self.assertTrue(session_names.matches("S45 検索結果の並び順を直す", "myapp-00", self.NBSP_TITLE))

    def test_nbsp_query_matches_ordinary_space_title(self) -> None:
        # Arrange & Act & Assert
        self.assertTrue(session_names.matches("S45\u00a0検索結果", "myapp-00", "S45 検索結果"))


class StatusOfTest(unittest.TestCase):
    def test_status_values(self) -> None:
        # Arrange & Act & Assert
        self.assertEqual(session_names.status_of({"status": "waiting", "waitingFor": "permission prompt"}), "waiting:permission prompt")
        self.assertEqual(session_names.status_of({"status": "busy"}), "busy")
        self.assertEqual(session_names.status_of({}), "-")


class LiveSessionsTest(unittest.TestCase):
    def test_skips_dead_and_broken_entries(self) -> None:
        # Arrange
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "sessions").mkdir()
            (base / "sessions" / "alive.json").write_text(json.dumps({"pid": os.getpid(), "name": "repo-00"}))
            (base / "sessions" / "dead.json").write_text(json.dumps({"pid": 2**22 + 12345, "name": "repo-01"}))
            (base / "sessions" / "broken.json").write_text("{")
            # Act
            got = [e["name"] for e in session_names.live_sessions(base)]
        # Assert
        self.assertEqual(got, ["repo-00"])


if __name__ == "__main__":
    unittest.main()
