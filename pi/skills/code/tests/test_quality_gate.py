"""Temporary-project tests for the quality gate, without machine configuration."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import quality_gate as gate


class ConfigurationTests(unittest.TestCase):
    def test_defaults_and_deep_merge(self):
        config = gate.validate_config({"version": 1, "duplicates": {"min_lines": 8}})
        self.assertEqual(config["duplicates"]["min_lines"], 8)
        self.assertEqual(config["duplicates"]["min_tokens"], 50)
        self.assertEqual(gate.validate_config({})["duplicates"]["min_lines"], 5)

    def test_bad_configuration_is_rejected(self):
        cases = [
            [],
            {"version": 2},
            {"typo": True},
            {"exclude": "vendor"},
            {"timeout_seconds": True},
            {"timeout_seconds": -1},
            {"max_files": 0},
            {"duplicates": {"min_lines": False}},
            {"duplicates": {"unknown": 3}},
            {"javascript_environment": "all"},
            {"tools": {"ruff": "ruff --fix"}},
            {"tools": {"ruff": []}},
            {"tools": {"not-a-tool": ["anything"]}},
            {"commands": {"python-lint": {"check": "echo ok"}}},
            {"commands": {"python-lint": {"fix": ["ruff"]}}},
            {"commands": {"python-lint": {"check": ["x", "prefix{files}"]}}},
            {"compile_commands": "../elsewhere"},
            {"cpp_flags": "-std=c++17"},
            {"compile_commands": "configs/debug.json"},
        ]
        for value in cases:
            with self.subTest(value=value), self.assertRaises(gate.ConfigError):
                gate.validate_config(value)

    def test_configuration_files_are_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".code-quality.json").write_text(
                '{"max_files": 9}', encoding="utf8"
            )
            self.assertEqual(gate.load_config(root)["max_files"], 9)
            (root / ".code-quality.json").write_text(
                '{"max_files": NaN}', encoding="utf8"
            )
            with self.assertRaises(gate.ConfigError):
                gate.load_config(root)


class FileSelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = gate.validate_config({})

    def write(self, name, content="x = 1\n"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf8")
        return path

    def test_all_five_languages_and_common_exclusions(self):
        names = ["a.py", "A.java", "b.cpp", "b.hpp", "c.js", "index.html"]
        for name in names + [
            "node_modules/a.js",
            "build/a.cpp",
            "vendor/a.py",
            "a.txt",
        ]:
            self.write(name)
        found = gate.discover_files(self.root, self.config)
        self.assertEqual({p.name for p in found}, set(names))

    def test_paths_are_literal_and_cannot_escape_root(self):
        path = self.write("子目录/space ; & [x].py")
        self.assertEqual(gate.safe_file(self.root, "子目录/space ; & [x].py"), path)
        for name in [
            "../outside.py",
            "子目录/../../x.py",
            "C:\\outside.py",
            "//server/share.py",
        ]:
            with self.subTest(name=name), self.assertRaises(gate.ConfigError):
                gate.safe_file(self.root, name)
        with self.assertRaises(gate.ConfigError):
            gate.safe_file(self.root, "子目录")

    def test_symlink_and_parent_symlink_rejected(self):
        target = self.write("real/a.py")
        try:
            (self.root / "link.py").symlink_to(target)
            (self.root / "linked").symlink_to(target.parent, target_is_directory=True)
        except OSError:
            self.skipTest("symlink privilege unavailable")
        for name in ["link.py", "linked/a.py"]:
            with self.subTest(name=name), self.assertRaises(gate.ConfigError):
                gate.safe_file(self.root, name)
        self.assertEqual(gate.discover_files(self.root, self.config), [target])

    def test_exclusions_and_limits_are_explicit(self):
        self.write("generated/a.py")
        self.write("src/a.py")
        config = gate.validate_config({"exclude": ["generated/**"]})
        self.assertEqual(
            [
                p.relative_to(self.root).as_posix()
                for p in gate.discover_files(self.root, config)
            ],
            ["src/a.py"],
        )
        with self.assertRaises(gate.ConfigError):
            gate.discover_files(self.root, gate.validate_config({"max_files": 1}))
        with self.assertRaises(gate.ConfigError):
            gate.discover_files(self.root, gate.validate_config({"max_file_bytes": 1}))

    def test_hardlinked_source_cannot_modify_another_path(self):
        target = self.write("original.py")
        link = self.root / "alias.py"
        try:
            os.link(target, link)
        except OSError:
            self.skipTest("hardlinks unavailable")
        with self.assertRaises(gate.ConfigError):
            gate.safe_file(self.root, "alias.py")

    def test_git_ignored_untracked_files_are_not_scanned(self):
        if not gate.shutil.which("git"):
            self.skipTest("git unavailable")
        subprocess.run(
            ["git", "init", "-q", str(self.root)], check=True, capture_output=True
        )
        self.write(".gitignore", "ignored/\n")
        self.write("ignored/a.py")
        keep = self.write("src/a.py")
        self.assertEqual(gate.discover_files(self.root, self.config), [keep])


class ProcessTests(unittest.TestCase):
    def test_exit_status_and_command_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            special = "space ; & [字符]"
            result = gate.run_tool(
                "test",
                [
                    sys.executable,
                    "-c",
                    "import sys; print(sys.argv[1]); sys.exit(1)",
                    special,
                ],
                root,
                10,
            )
            self.assertEqual(result["status"], "findings")
            self.assertIn(special, result["output"])
            self.assertEqual(result["command"][-1], special)
            bad = gate.run_tool(
                "test", [sys.executable, "-c", "raise SystemExit(2)"], root, 10
            )
            self.assertEqual(bad["status"], "error")

    def test_missing_timeout_and_batch_file_are_not_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = gate.run_tool("test", [str(root / "missing-tool")], root, 1)
            self.assertEqual(missing["status"], "missing")
            timed = gate.run_tool(
                "test", [sys.executable, "-c", "while True: pass"], root, 0.1
            )
            self.assertEqual(timed["status"], "error")
            self.assertIn("timeout", timed["output"].lower())
            batch = root / "tool.cmd"
            batch.write_text("@echo forbidden", encoding="utf8")
            self.assertEqual(
                gate.run_tool("test", [str(batch)], root, 1)["status"], "error"
            )

    def test_exit_code_never_hides_incomplete_coverage(self):
        self.assertEqual(gate.exit_code({"complete": True, "ok": True}), 0)
        self.assertEqual(gate.exit_code({"complete": True, "ok": False}), 1)
        self.assertEqual(gate.exit_code({"complete": False, "ok": False}), 2)


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "a.py"
        self.source.write_text("value=1\n", encoding="utf8")
        self.fake = self.root / "backend.fixture"
        self.fake.write_text(
            "import pathlib, sys\n"
            "mode = sys.argv[1]\n"
            "for name in sys.argv[2:]:\n"
            "    p = pathlib.Path(name)\n"
            "    if mode == 'fix': p.write_text(p.read_text().replace('value=1', 'value = 1'))\n"
            "    elif mode == 'check' and 'value=1' in p.read_text(): raise SystemExit(1)\n",
            encoding="utf8",
        )
        command = [sys.executable, str(self.fake)]
        self.cfg = {
            "commands": {
                "python-format": {
                    "check": command + ["check", "{files}"],
                    "fix": command + ["fix", "{files}"],
                },
                "python-lint": {"check": command + ["lint", "{files}"]},
            }
        }
        self.save_config()

    def save_config(self):
        (self.root / ".code-quality.json").write_text(
            json.dumps(self.cfg), encoding="utf8"
        )

    def test_custom_commands_need_explicit_trust(self):
        with self.assertRaises(gate.ConfigError):
            gate.audit(self.root)

    def test_check_does_not_write_and_fix_rechecks_only_selected_files(self):
        other = self.root / "other.py"
        other.write_text("value=1\n", encoding="utf8")
        report = gate.audit(self.root, files=["a.py"], trust=True)
        self.assertFalse(report["ok"])
        self.assertTrue(report["complete"])
        self.assertEqual(self.source.read_text(), "value=1\n")
        fixed = gate.audit(self.root, files=["a.py"], fix=True, trust=True)
        self.assertTrue(fixed["ok"], fixed)
        self.assertEqual(fixed["changed_files"], ["a.py"])
        self.assertEqual(self.source.read_text(), "value = 1\n")
        self.assertEqual(other.read_text(), "value=1\n")
        again = gate.audit(self.root, files=["a.py"], fix=True, trust=True)
        self.assertEqual(again["changed_files"], [])

    def test_fix_requires_explicit_nonempty_scope(self):
        for files in [None, []]:
            with self.subTest(files=files), self.assertRaises(gate.ConfigError):
                gate.audit(self.root, files=files, fix=True, trust=True)

    def test_missing_backend_makes_report_incomplete(self):
        self.cfg["commands"]["python-lint"]["check"] = [str(self.root / "missing")]
        self.save_config()
        report = gate.audit(self.root, trust=True)
        self.assertFalse(report["complete"])
        self.assertEqual(gate.exit_code(report), 2)

    def test_fix_failure_is_retained_even_after_successful_recheck(self):
        self.cfg["commands"]["python-format"]["fix"] = [
            sys.executable,
            "-c",
            "raise SystemExit(2)",
        ]
        self.source.write_text("value = 1\n", encoding="utf8")
        self.save_config()
        report = gate.audit(self.root, files=["a.py"], fix=True, trust=True)
        self.assertFalse(report["complete"])
        self.assertFalse(report["ok"])

    def test_python_duplicates_compare_selected_file_with_whole_project(self):
        body = "    result = value + 1\n    result *= 2\n    return result\n"
        self.source.write_text("def first(value):\n" + body, encoding="utf8")
        (self.root / "old.py").write_text(
            "def second(value):\n" + body, encoding="utf8"
        )
        report = gate.audit(self.root, files=["a.py"], trust=True)
        self.assertIn("duplicate-function", [d["code"] for d in report["diagnostics"]])
        self.assertFalse(report["ok"])

    def test_existing_ruff_config_overrides_fallback(self):
        (self.root / "ruff.toml").write_text("line-length = 120\n", encoding="utf8")
        config = gate.validate_config({})
        with tempfile.TemporaryDirectory() as work:
            jobs = gate.build_jobs(
                self.root, [self.source], [self.source], config, Path(work), False
            )
        command = next(j["command"] for j in jobs if j["name"] == "python-format")
        self.assertNotIn(str(gate.ASSETS / "ruff.toml"), command)
        self.assertIn("--check", command)
        lint = next(j["command"] for j in jobs if j["name"] == "python-lint")
        self.assertIn("--no-fix", lint)

    def test_cpp_without_compile_context_cannot_pass(self):
        cpp = self.root / "a.cpp"
        cpp.write_text("int main() { return unknown; }\n", encoding="utf8")
        with tempfile.TemporaryDirectory() as work:
            jobs = gate.build_jobs(
                self.root, [cpp], [cpp], gate.validate_config({}), Path(work), False
            )
        job = next(j for j in jobs if j["name"] == "cpp-lint")
        self.assertEqual(job["status"], "missing")
        self.assertIn("compile_commands", job["output"])

    def test_cli_bad_input_produces_json_and_exit_two(self):
        result = subprocess.run(
            [sys.executable, str(gate.SCRIPT), "fix", "--root", str(self.root)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 2)
        self.assertFalse(json.loads(result.stdout)["ok"])


class SkillPackageTests(unittest.TestCase):
    def test_metadata_references_and_dependency_lock_are_consistent(self):
        content = (gate.SKILL / "SKILL.md").read_text(encoding="utf8")
        self.assertTrue(content.startswith("---\n"))
        frontmatter = dict(
            line.split(": ", 1)
            for line in content.split("---", 2)[1].strip().splitlines()
        )
        self.assertEqual(frontmatter["name"], gate.SKILL.name)
        self.assertRegex(frontmatter["name"], r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
        self.assertLessEqual(len(frontmatter["name"]), 64)
        self.assertTrue(0 < len(frontmatter["description"]) <= 1024)
        self.assertLessEqual(len(frontmatter["compatibility"]), 500)
        self.assertLess(len(content.splitlines()), 500)
        for reference in ("styles.md", "configuration.md", "setup.md"):
            self.assertTrue((gate.SKILL / "references" / reference).is_file())
        package = gate.read_json(gate.SKILL / "package.json")
        lock = gate.read_json(gate.SKILL / "package-lock.json")
        self.assertEqual(package["dependencies"], lock["packages"][""]["dependencies"])


if __name__ == "__main__":
    unittest.main()
