import json
import tempfile
import unittest
from pathlib import Path

from check_skills import check


class SharedSkillTest(unittest.TestCase):
    def test_requirements_share_one_source(self):
        root = Path(__file__).resolve().parents[1]
        link = root / ".agents/skills/requirements-define"
        source = root / "plugins/flow/skills/requirements-define"
        self.assertTrue(link.is_symlink(), link)
        self.assertFalse(link.readlink().is_absolute())
        self.assertTrue((link / "SKILL.md").samefile(source / "SKILL.md"))


class CheckTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / ".claude/skills").mkdir(parents=True)
        (self.root / "README.md").write_text("# test")
        self.market = self.root / ".claude-plugin/marketplace.json"
        self.market.parent.mkdir()
        self.market.write_text(json.dumps({"name": "test", "plugins": [
            {"name": "flow", "source": "./plugins/flow"}
        ]}))
        base = self.root / "plugins/flow"
        (base / ".claude-plugin").mkdir(parents=True)
        (base / ".claude-plugin/plugin.json").write_text('{"name": "flow"}')
        self.skill = base / "skills/demo/SKILL.md"
        self.skill.parent.mkdir(parents=True)
        self.valid = "---\nname: demo\ndescription: test\n---\n# Demo\n"
        self.skill.write_text(self.valid)

    def test_valid(self):
        self.assertEqual(check(self.root), 1)

    def test_bad_skill(self):
        for text in ["# Demo", self.valid.replace("demo", "wrong"), self.valid.replace("test", " "),
                     self.valid.replace("test", "["), self.valid + "[missing](bad.md#x)",
                     self.valid + "[outside](../../../../.claude-plugin/marketplace.json)",
                     self.valid + "`flow:missing`"]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.skill.write_text(text)
                check(self.root)

    def test_markdown_examples_and_titled_links(self):
        readme = self.root / "README.md"
        example = "````md\n```\n[example](missing)\n```\n````\n`[example](missing)`\n"
        readme.write_text(example)
        self.assertEqual(check(self.root), 1)
        readme.write_text(example + '[doc](absent.md "title")')
        with self.assertRaisesRegex(ValueError, "absent.md"):
            check(self.root)

    def test_missing_skill(self):
        self.skill.unlink()
        with self.assertRaises(FileNotFoundError):
            check(self.root)

    def test_unregistered(self):
        (self.root / "plugins/other").mkdir()
        with self.assertRaisesRegex(ValueError, "未登録"):
            check(self.root)

    def test_invalid_manifest(self):
        self.market.write_text("{")
        with self.assertRaisesRegex(ValueError, "marketplace.json"):
            check(self.root)


if __name__ == "__main__":
    unittest.main()
