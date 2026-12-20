import json
import os
import tempfile
import unittest
from pathlib import Path

from check_skills import check


class SharedSkillTest(unittest.TestCase):
    root = Path(__file__).resolve().parents[1]
    shared = root / ".agents/skills"

    def test_skills_share_the_entire_directory(self):
        skills = {
            "flow": ("requirements-define", "reproduce-diagnose", "convention-review",
                     "dev-flow", "label-apply", "pr-review-loop"),
            "code": ("comment-audit", "script-encoding"),
            "readable": ("japanese-routing", "readable-japanese", "readable-docs", "readable-skill"),
        }
        for plugin, names in skills.items():
            for name in names:
                with self.subTest(plugin=plugin, skill=name):
                    link = self.shared / name
                    source = self.root / "plugins" / plugin / "skills" / name
                    self.assertTrue(link.is_symlink(), link)
                    self.assertFalse(link.readlink().is_absolute())
                    self.assertTrue(link.samefile(source))
                    self.assertTrue((link / "SKILL.md").is_file())
        expected = {name for names in skills.values() for name in names}
        self.assertEqual({path.parent.name for path in self.shared.glob("*/SKILL.md")}, expected)

    def test_references_and_commands_are_available(self):
        self.assertTrue((self.shared / "dev-flow/ESCALATION.md").is_file())
        self.assertTrue((self.shared / "readable-japanese/VOCABULARY.md").is_file())
        self.assertTrue((self.root / "plugins/readable/scripts/ng-add.sh").is_file())
        for command in ("label-apply/scripts/list-labels.sh", "label-apply/scripts/apply-labels.sh",
                        "pr-review-loop/scripts/read-reviews.sh", "pr-review-loop/scripts/pr-findings.sh",
                        "readable-japanese/scripts/harvest.sh"):
            with self.subTest(command=command):
                path = self.shared / command
                self.assertTrue(path.is_file() and os.access(path, os.X_OK), path)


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

    def test_broken_agent_instructions_link(self):
        (self.root / "AGENTS.md").write_text("[guide](docs/missing.md)")
        with self.assertRaisesRegex(ValueError, "AGENTS.md.*missing.md"):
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
