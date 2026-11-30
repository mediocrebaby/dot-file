import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from python_duplicates import find_duplicates


def function(
    name, body="    a = x + 1\n    b = a * 2\n    return b\n", prefix="def", args="x"
):
    return f"{prefix} {name}({args}):\n{body}"


class DuplicateTests(unittest.TestCase):
    def test_cross_file_docstrings_and_input_unchanged(self):
        body = '    """{}"""\n    a = x + 1\n    b = a * 2\n    return b\n'
        sources = {
            "b.py": function("second", body.format("other")),
            "a.py": function("first", body.format("first")),
        }
        original = copy.deepcopy(sources)
        result = find_duplicates(sources)
        self.assertEqual(sources, original)
        self.assertEqual(len(result), 1)
        diagnostic = result[0]
        self.assertEqual(
            (
                diagnostic["code"],
                diagnostic["severity"],
                diagnostic["path"],
                diagnostic["line"],
            ),
            ("duplicate-function", "warning", "a.py", 1),
        )
        self.assertIn("结构", diagnostic["message"])
        self.assertEqual(
            diagnostic["related"],
            [
                {"path": "a.py", "line": 1, "name": "first"},
                {"path": "b.py", "line": 1, "name": "second"},
            ],
        )
        self.assertEqual(result, find_duplicates(dict(reversed(list(sources.items())))))

    def test_same_file_same_name_and_methods(self):
        code = function("same") + "\n" + function("same")
        result = find_duplicates({"a.py": code})
        self.assertEqual([x["line"] for x in result[0]["related"]], [1, 6])
        methods = "class A:\n" + "".join(
            "    " + line + "\n" for line in function("foo").splitlines()
        )
        methods += "class B:\n" + "".join(
            "    " + line + "\n" for line in function("bar").splitlines()
        )
        self.assertEqual(len(find_duplicates({"a.py": methods})), 1)

    def test_distinct_structure(self):
        sources = {
            "a.py": function("a", args="x=1"),
            "b.py": function("b", args="x=2"),
            "c.py": function(
                "c", body="    a = x - 1\n    b = a * 2\n    return b\n", args="x=1"
            ),
            "d.py": function(
                "d", body="    a = y + 1\n    b = a * 2\n    return b\n", args="x=1"
            ),
            "e.py": function("e", args="x=1", prefix="async def"),
        }
        self.assertEqual(find_duplicates(sources), [])

    def test_stubs_and_statement_threshold(self):
        for body in (
            "    pass\n",
            "    ...\n",
            "    raise NotImplementedError\n",
            "    raise NotImplementedError()\n",
        ):
            self.assertEqual(
                find_duplicates({"a.py": function("a", body) + function("b", body)}, 1),
                [],
            )
        self.assertEqual(
            find_duplicates({"a.py": function("a") + function("b")}, 4), []
        )
        nested = "    def inner():\n        a = 1\n        b = 2\n        return a + b\n    return inner()\n"
        result = find_duplicates(
            {"a.py": function("outer1", nested) + function("outer2", nested)}
        )
        self.assertEqual(len(result), 1)
        self.assertEqual([x["name"] for x in result[0]["related"]], ["inner", "inner"])

    def test_syntax_error_preserves_other_results(self):
        result = find_duplicates(
            {"bad.py": "def broken(:\n", "ok.py": function("one") + function("two")}
        )
        errors = [d for d in result if d["code"] == "python-syntax"]
        self.assertEqual(len(errors), 1)
        self.assertEqual(
            (errors[0]["severity"], errors[0]["path"], errors[0]["line"]),
            ("error", "bad.py", 1),
        )
        self.assertEqual(
            len([d for d in result if d["code"] == "duplicate-function"]), 1
        )

    def test_min_statements_validation(self):
        for value in (0, -1, True, False, 1.5, "3", None):
            with self.subTest(value=value), self.assertRaises((TypeError, ValueError)):
                find_duplicates({}, value)
        self.assertEqual(find_duplicates({}, 1), [])


if __name__ == "__main__":
    unittest.main()
