import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "validate_commit.py"


class ValidateCommitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        config = self.root / "empty-gitconfig"
        config.write_text("", encoding="utf-8")
        self.env = os.environ.copy()
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(config),
                        GIT_TERMINAL_PROMPT="0")
        for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_CONFIG_COUNT"):
            self.env.pop(key, None)
        self.git("init", "-q")
        self.plan_path = self.root / "plan.json"
        self.message_path = self.root / "message.txt"

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              check=True).stdout

    def write(self, name, content="data"):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def plan(self, groups):
        self.plan_path.write_text(json.dumps({"groups": groups}, ensure_ascii=False), encoding="utf-8")

    def group(self, files, message="fix(api): 修复接口", topic="修复接口"):
        return {"topic": topic, "message": message, "files": files}

    def invoke(self, expected, *args):
        self.assertTrue(SCRIPT.is_file(), f"目标脚本不存在: {SCRIPT}")
        result = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)],
                                env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(result.returncode, expected, (result.stdout, result.stderr))
        try:
            payload = json.loads(result.stdout.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            self.fail(f"stdout 不是 UTF-8 JSON: {exc}; stdout={result.stdout!r}")
        self.assertIsInstance(payload, dict)
        self.assertIs(payload.get("ok"), expected == 0)
        self.assertIsInstance(payload.get("errors"), list)

    def message(self, content, expected):
        self.message_path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        self.invoke(expected, "message", "--file", self.message_path)

    def staged(self, expected):
        self.invoke(expected, "staged", "--repo", self.repo, "--plan", self.plan_path)

    def commit_check(self, expected, *rev):
        self.invoke(expected, "commit", "--repo", self.repo, "--plan", self.plan_path, *rev)

    def commit(self, message):
        self.git("-c", "user.name=Test User", "-c", "user.email=test@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "--no-verify", "-q", "-m", message)

    def test_message_valid(self):
        self.message("feat(api): 新增接口", 0)

    def test_message_chinese_and_english(self):
        self.message("fix(api): 修复 English 接口", 0)

    def test_message_utf8_bom_crlf_and_body(self):
        self.message(b"\xef\xbb\xbffeat(api): " + "新增接口".encode() + b"\r\n\r\nbody\r\n", 0)

    def test_message_all_allowed_types(self):
        for kind in ("feat", "fix", "docs", "style", "refactor", "perf", "test", "build", "ci", "chore", "revert"):
            with self.subTest(kind=kind):
                self.message(f"{kind}(api): 修改接口", 0)

    def test_message_scope_valid_characters(self):
        for scope in ("a", "0", "api.v2_test/x-y", "aZ"):
            with self.subTest(scope=scope):
                self.message(f"fix({scope}): 修复接口", 0)

    def test_message_scope_invalid(self):
        for scope in ("Api", "_api", "-api", ".api", "/api", "a b", "a\\b"):
            with self.subTest(scope=scope):
                self.message(f"fix({scope}): 修复接口", 1)

    def test_message_english_description_rejected(self):
        self.message("fix(api): repair endpoint", 1)

    def test_message_missing_scope(self):
        self.message("fix: 修复接口", 1)

    def test_message_unknown_type(self):
        self.message("feature(api): 新增接口", 1)

    def test_message_empty_description(self):
        self.message("fix(api): ", 1)

    def test_message_header_surrounding_spaces(self):
        for value in (" fix(api): 修复接口", "fix(api): 修复接口 ",
                      "fix(api):  修复接口", "fix(api):修复接口"):
            with self.subTest(value=value):
                self.message(value, 1)

    def test_message_merge_and_fixup_rejected(self):
        for value in ("Merge branch 'feature'", "fixup! fix(api): 修复接口"):
            with self.subTest(value=value):
                self.message(value, 1)

    def test_message_body_requires_blank_line(self):
        self.message("fix(api): 修复接口\n正文", 1)

    def test_message_han_must_be_in_description(self):
        for value in ("fix(api): English\n\n正文", "fix(中文): English"):
            with self.subTest(value=value):
                self.message(value, 1)

    def test_message_han_extensions(self):
        for char in ("\u3400", "\u9fff", "\U00020000", "\U000323af"):
            with self.subTest(char=char):
                self.message(f"fix(api): {char}", 0)

    def test_message_breaking_marker_rejected(self):
        self.message("feat(api)!: 新增接口", 1)

    def test_message_missing_file_is_input_error(self):
        self.invoke(2, "message", "--file", self.root / "missing")

    def test_plan_malformed_json(self):
        self.plan_path.write_text("{", encoding="utf-8")
        self.staged(2)

    def test_plan_utf8_bom(self):
        self.write("a.txt")
        self.git("add", "a.txt")
        self.plan([self.group(["a.txt"])])
        self.plan_path.write_bytes(b"\xef\xbb\xbf" + self.plan_path.read_bytes())
        self.staged(0)

    def test_non_git_directory_is_input_error(self):
        self.plan([self.group(["a.txt"])])
        for command in ("staged", "commit"):
            with self.subTest(command=command):
                self.invoke(2, command, "--repo", self.root, "--plan", self.plan_path)

    def test_plan_invalid_groups_and_fields(self):
        for groups in ([], [{}], [self.group(["a"], topic="")],
                       [self.group(["a"], message="fix(api): English")],
                       [self.group([])]):
            with self.subTest(groups=groups):
                self.plan(groups)
                self.staged(2)

    def test_plan_invalid_paths(self):
        for name in ("/absolute", "../a", "dir/../a", "dir\\a", "C:\\a"):
            with self.subTest(name=name):
                self.plan([self.group([name])])
                self.staged(2)

    def test_plan_duplicate_paths(self):
        for groups in ([self.group(["a", "a"])], [self.group(["a"]), self.group(["a"]) ]):
            with self.subTest(groups=groups):
                self.plan(groups)
                self.staged(2)

    def test_staged_exact_group_with_other_planned_dirty_files(self):
        self.write("a.txt")
        self.write("b.txt")
        self.git("add", "a.txt")
        self.plan([self.group(["a.txt"]), self.group(["b.txt"], message="feat(ui): 新增页面")])
        self.staged(0)

    def test_staged_empty(self):
        self.write("a.txt")
        self.plan([self.group(["a.txt"])])
        self.staged(1)

    def test_staged_mixed_groups(self):
        self.write("a.txt")
        self.write("b.txt")
        self.git("add", "a.txt", "b.txt")
        self.plan([self.group(["a.txt"]), self.group(["b.txt"])])
        self.staged(1)

    def test_staged_missing_group_file(self):
        self.write("a.txt")
        self.write("b.txt")
        self.git("add", "a.txt")
        self.plan([self.group(["a.txt", "b.txt"])])
        self.staged(1)

    def test_staged_plan_omits_untracked(self):
        self.write("a.txt")
        self.write("untracked.txt")
        self.git("add", "a.txt")
        self.plan([self.group(["a.txt"])])
        self.staged(1)

    def test_staged_plan_omits_tracked_unstaged(self):
        self.write("tracked.txt", "original")
        self.git("add", "tracked.txt")
        self.commit("chore(repo): 初始化仓库")
        self.write("tracked.txt", "changed")
        self.write("a.txt")
        self.git("add", "a.txt")
        self.plan([self.group(["a.txt"])])
        self.staged(1)

    def test_staged_ignored_untracked_not_required(self):
        self.write(".gitignore", "ignored.txt\n")
        self.git("add", ".gitignore")
        self.commit("chore(repo): 初始化仓库")
        self.write("ignored.txt")
        self.write("a.txt")
        self.git("add", "a.txt")
        self.plan([self.group(["a.txt"])])
        self.staged(0)

    def test_commit_root_and_default_head(self):
        self.write("a.txt")
        self.git("add", "a.txt")
        self.commit("fix(api): 修复接口")
        self.plan([self.group(["a.txt"])])
        self.commit_check(0)

    def test_commit_message_and_files_must_match_same_group(self):
        self.write("a.txt")
        self.git("add", "a.txt")
        self.commit("fix(api): 修复接口")
        for groups in ([self.group(["a.txt"], message="feat(api): 新增接口")],
                       [self.group(["b.txt"])],
                       [self.group(["a.txt"], message="feat(api): 新增接口"), self.group(["b.txt"]) ]):
            with self.subTest(groups=groups):
                self.plan(groups)
                self.commit_check(1, "--rev", "HEAD")

    def test_commit_paths_with_spaces_chinese_and_rename(self):
        old, new = "目录/旧 文件.txt", "目录/新 文件.txt"
        self.write(old)
        self.git("add", "--", old)
        self.commit("chore(repo): 初始化仓库")
        self.git("mv", "--", old, new)
        self.commit("fix(api): 修复接口")
        self.plan([self.group([old, new])])
        self.commit_check(0, "--rev", "HEAD")

    def test_commit_rejects_merge(self):
        self.write("base.txt")
        self.git("add", "base.txt")
        self.commit("chore(repo): 初始化仓库")
        self.git("checkout", "-q", "-b", "side")
        self.write("side.txt")
        self.git("add", "side.txt")
        self.commit("feat(api): 新增接口")
        self.git("checkout", "-q", "-")
        self.write("main.txt")
        self.git("add", "main.txt")
        self.commit("fix(api): 修复接口")
        self.git("-c", "user.name=Test User", "-c", "user.email=test@example.invalid",
                 "-c", "commit.gpgsign=false", "merge", "--no-ff", "--no-verify", "-q",
                 "-m", "fix(api): 修复接口", "side")
        self.plan([self.group(["side.txt"])])
        self.commit_check(1)

    def test_commit_rev_option_injection_rejected(self):
        self.write("a.txt")
        self.git("add", "a.txt")
        self.commit("fix(api): 修复接口")
        self.plan([self.group(["a.txt"])])
        self.commit_check(2, "--rev=--all")


if __name__ == "__main__":
    unittest.main()
