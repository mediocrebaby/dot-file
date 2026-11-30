"""Opt-in tests against real backends; all source inputs live in temp folders."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import quality_gate as gate


@unittest.skipUnless(
    os.environ.get("RUN_CODE_QUALITY_INTEGRATION") == "1",
    "set RUN_CODE_QUALITY_INTEGRATION=1 to run real tools",
)
class RealToolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="quality-real-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, source):
        path = self.root / name
        path.write_text(source, encoding="utf8")
        return path

    def configure(self, **values):
        self.write(".code-quality.json", json.dumps(values))

    def lint_finding(self, report, name, text):
        checks = [check for check in report["checks"] if check["name"] == name]
        self.assertTrue(checks, report)
        self.assertTrue(
            any(
                check["status"] == "findings" and text in check["output"]
                for check in checks
            ),
            checks,
        )
        self.assertFalse(report["ok"])

    def test_all_languages_fix_then_check_and_idempotency(self):
        self.configure(cpp_flags=["-std=c++17"])
        self.write("good.py", "import os\n\ndef calculate(value):\n return value+1\n")
        self.write("good.js", "export function calculate(value){return value+2}\n")
        self.write(
            "Good.java",
            "class Good{static int calculate(int value){return value+3;}}\n",
        )
        self.write("good.cpp", "int main(){return 0;}\n")
        self.write(
            "good.html",
            '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Check</title></head><body><p>Text</p></body></html>\n',
        )
        files = ["good.py", "good.js", "Good.java", "good.cpp", "good.html"]
        before = gate.audit(self.root)
        self.assertFalse(before["ok"])
        fixed = gate.audit(self.root, files=files, fix=True)
        self.assertTrue(fixed["ok"], json.dumps(fixed, indent=2))
        self.assertEqual(set(fixed["changed_files"]), set(files))
        self.assertNotIn("import os", (self.root / "good.py").read_text())
        self.assertTrue(gate.audit(self.root)["ok"])
        again = gate.audit(self.root, files=files, fix=True)
        self.assertTrue(again["ok"])
        self.assertEqual(again["changed_files"], [])
        self.assertEqual(list(self.root.rglob("*.class")), [])

    def test_python_undefined_variable_is_not_guessed(self):
        self.write("bad.py", "def calculate(value):\n    return value + missing\n")
        report = gate.audit(self.root, files=["bad.py"], fix=True)
        self.lint_finding(report, "python-lint", "F821")
        self.assertIn("missing", (self.root / "bad.py").read_text())

    def test_javascript_undefined_and_redeclared_names(self):
        self.write(
            "bad.js", "export function calculate(value) { return value + missing; }\n"
        )
        report = gate.audit(self.root)
        self.lint_finding(report, "javascript-lint", "no-undef")
        self.write("bad.js", "let same = 1; let same = 2; export { same };\n")
        report = gate.audit(self.root)
        self.lint_finding(report, "javascript-lint", "already been declared")

    def test_java_undefined_variable(self):
        self.write(
            "Bad.java",
            "class Bad { int calculate(int value) { return value + missing; } }\n",
        )
        report = gate.audit(self.root)
        self.lint_finding(report, "java-lint", "missing")

    def test_cpp_undefined_variable(self):
        self.configure(cpp_flags=["-std=c++17"])
        self.write("bad.cpp", "int main() { return missing; }\n")
        report = gate.audit(self.root)
        self.lint_finding(report, "cpp-lint", "undeclared identifier 'missing'")

    def test_cpp_compilation_database_provides_real_macro_flags(self):
        source = self.write("main.cpp", "int main() { return KNOWN_CONSTANT; }\n")
        build = self.root / "build"
        build.mkdir()
        (build / "compile_commands.json").write_text(
            json.dumps(
                [
                    {
                        "directory": str(self.root),
                        "file": str(source),
                        "arguments": [
                            "clang++",
                            "-std=c++17",
                            "-DKNOWN_CONSTANT=0",
                            "-c",
                            str(source),
                        ],
                    }
                ]
            ),
            encoding="utf8",
        )
        report = gate.audit(self.root)
        lint = [c for c in report["checks"] if c["name"] == "cpp-lint"]
        self.assertEqual(len(lint), 1)
        self.assertEqual(lint[0]["status"], "passed", lint)

    def test_html_duplicate_attribute(self):
        self.write("bad.html", '<div id="one" id="two">Text</div>\n')
        report = gate.audit(self.root)
        self.lint_finding(report, "html-lint", "no-dup-attr")

    def test_javascript_cross_file_duplicate_and_no_automatic_deletion(self):
        body = """(values) {
  let total = 0;
  for (const value of values) {
    if (value > 0) {
      total += value * 2;
    } else {
      total -= value;
    }
  }
  const result = total + values.length;
  return result / 2;
}
"""
        self.write("first.js", "export function first" + body)
        self.write("second.js", "export function second" + body)
        report = gate.audit(self.root, files=["first.js"], fix=True)
        self.assertTrue(report["complete"], report)
        self.assertIn("duplicate-code", [d["code"] for d in report["diagnostics"]])
        self.assertTrue((self.root / "second.js").exists())
        self.assertIn("function first", (self.root / "first.js").read_text())

    def test_project_prettier_and_ruff_config_are_used(self):
        self.write(
            ".prettierrc.json", '{"singleQuote": true, "semi": false, "tabWidth": 4}\n'
        )
        self.write("ruff.toml", 'line-length = 100\n[format]\nquote-style = "single"\n')
        self.write("a.js", 'export const value = "value";\n')
        self.write("a.py", 'value = "value"\n')
        report = gate.audit(self.root, files=["a.js", "a.py"], fix=True)
        self.assertTrue(report["ok"], report)
        self.assertEqual(
            (self.root / "a.js").read_text(), "export const value = 'value'\n"
        )
        self.assertEqual((self.root / "a.py").read_text(), "value = 'value'\n")

    def test_browser_globals_require_browser_environment(self):
        self.write("browser.js", 'document.title = "Ready";\n')
        self.lint_finding(gate.audit(self.root), "javascript-lint", "no-undef")
        self.configure(javascript_environment="browser")
        report = gate.audit(self.root)
        self.assertTrue(
            all(
                c["status"] == "passed"
                for c in report["checks"]
                if c["name"] == "javascript-lint"
            ),
            report,
        )

    def test_nested_eslint_config_uses_its_own_base_directory(self):
        package = self.root / "packages" / "app"
        (package / "src").mkdir(parents=True)
        (package / "eslint.config.cjs").write_text(
            'module.exports = [{files:["src/**/*.js"],rules:{"no-undef":"error"}}];\n',
            encoding="utf8",
        )
        (package / "src" / "a.js").write_text("unknown();\n", encoding="utf8")
        report = gate.audit(self.root, files=["packages/app/src/a.js"])
        self.lint_finding(report, "javascript-lint", "no-undef")

    def test_clone_detection_with_literal_glob_characters_and_large_file(self):
        body = "\n".join(f"  value += {i};" for i in range(35))
        source = (
            "export function calculate(value) {\n" + body + "\n  return value;\n}\n"
        )
        self.write("[one] & 空格.js", "// padding\n" * 1100 + source)
        self.write("two.js", source.replace("calculate", "another"))
        report = gate.audit(self.root, files=["[one] & 空格.js"])
        self.assertTrue(report["complete"], report)
        duplicates = [d for d in report["diagnostics"] if d["code"] == "duplicate-code"]
        self.assertTrue(duplicates, report)
        self.assertTrue(
            any(
                loc["path"] == "[one] & 空格.js"
                for d in duplicates
                for loc in d["related"]
            )
        )


if __name__ == "__main__":
    unittest.main()
