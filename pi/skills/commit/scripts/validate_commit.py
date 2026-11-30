#!/usr/bin/env python3
"""只读检查提交消息、分类计划、暂存区及实际 Git 提交。"""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys


TYPES = "feat fix docs style refactor perf test build ci chore revert".split()
HEADER = re.compile(
    r"(?P<type>" + "|".join(TYPES)
    + r")\((?P<scope>[a-z0-9][A-Za-z0-9._/-]*)\): (?P<description>\S(?:.*\S)?)"
)
HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af]")


class InputError(ValueError):
    """参数、文件、计划或 Git 环境错误。"""


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise InputError(message)


def normalize_message(message):
    return message.replace("\r\n", "\n").rstrip("\n")


def validate_message(message):
    message = normalize_message(message)
    lines = message.split("\n")
    header = lines[0]
    errors = []
    match = HEADER.fullmatch(header)
    if not match or any(ord(c) < 32 or ord(c) == 127 for c in header):
        errors.append(
            "首行须为 type(scope): 中文说明；scope 必填，冒号后一个空格，首尾无空白，"
            "type 可用：" + ", ".join(TYPES)
        )
    elif not HAN.search(match["description"]):
        errors.append("首行 description 必须包含汉字")
    if len(lines) > 1 and lines[1] != "":
        errors.append("正文与首行之间必须空一行")
    if "\x00" in message:
        errors.append("提交消息不能包含 NUL 字符")
    return errors


def read_text(path):
    return Path(path).read_text(encoding="utf-8-sig")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InputError(f"JSON 含重复字段：{key}")
        result[key] = value
    return result


def load_plan(path):
    plan = json.loads(read_text(path), object_pairs_hook=unique_object)
    if not isinstance(plan, dict) or not isinstance(plan.get("groups"), list):
        raise InputError("计划必须是含 groups 数组的 JSON 对象")
    if not plan["groups"]:
        raise InputError("groups 不能为空")
    seen = set()
    for number, group in enumerate(plan["groups"], 1):
        prefix = f"计划第 {number} 组"
        if not isinstance(group, dict):
            raise InputError(f"{prefix}必须是对象")
        topic, message, files = (group.get(k) for k in ("topic", "message", "files"))
        if not isinstance(topic, str) or not topic.strip():
            raise InputError(f"{prefix}的 topic 必须是非空字符串")
        if not isinstance(message, str):
            raise InputError(f"{prefix}的 message 必须是字符串")
        errors = validate_message(message)
        if errors:
            raise InputError(f"{prefix}消息不合规：{'；'.join(errors)}")
        group["message"] = normalize_message(message)
        if not isinstance(files, list) or not files:
            raise InputError(f"{prefix}的 files 必须是非空数组")
        for file in files:
            if (
                not isinstance(file, str) or not file or "\x00" in file
                or "\\" in file or re.match(r"^[A-Za-z]:", file)
                or any(part in ("", ".", "..") for part in file.split("/"))
            ):
                raise InputError(f"{prefix}含非法相对路径：{file!r}")
            if file in seen:
                raise InputError(f"路径重复归属：{file}")
            seen.add(file)
    return plan["groups"]


class Git:
    def __init__(self, repo):
        self.repo = str(Path(repo).resolve())
        self.env = os.environ.copy()
        # 显式 --repo 优先，避免外部 Git 进程遗留的环境变量指向其他索引或仓库。
        for key in (
            "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
            "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE",
        ):
            self.env.pop(key, None)
        self.env["GIT_OPTIONAL_LOCKS"] = "0"
        root = self.run("rev-parse", "--show-toplevel").decode("utf-8").rstrip("\r\n")
        self.repo = root

    def run(self, *args):
        result = subprocess.run(
            ["git", "--no-pager", "-C", self.repo, *args],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env,
        )
        if result.returncode:
            error = result.stderr.decode("utf-8", errors="replace").strip()
            raise InputError(f"Git 执行失败：{error}")
        return result.stdout

    def paths(self, *args):
        data = self.run(*args)
        if data and not data.endswith(b"\0"):
            raise InputError("Git 文件列表缺少 NUL 分隔符")
        return {p.decode("utf-8") for p in data.split(b"\0") if p}


def failure(errors):
    return 1, {"ok": False, "errors": errors}


def match_group(groups, files):
    return next((g for g in groups if set(g["files"]) == files), None)


def success(group, files, **extra):
    return 0, {
        "ok": True, "errors": [], "topic": group["topic"],
        "message": group["message"], "files": sorted(files), **extra,
    }


def check_staged(git, groups):
    if git.run("ls-files", "--unmerged", "-z"):
        return failure(["仓库存在未解决的合并冲突"])
    files = git.paths("diff", "--cached", "--no-renames", "--name-only", "-z", "--")
    if not files:
        return failure(["暂存区没有待提交的文件"])
    dirty = files | git.paths("diff", "--no-renames", "--name-only", "-z", "--")
    dirty |= git.paths("ls-files", "--others", "--exclude-standard", "-z", "--")
    planned = {p for g in groups for p in g["files"]}
    missing = sorted(dirty - planned)
    if missing:
        return failure(["分类计划遗漏待处理文件：" + json.dumps(missing, ensure_ascii=False)])
    group = match_group(groups, files)
    if group is None:
        return failure(["暂存文件集必须恰好匹配一个完整主题；请检查跨主题暂存或组内漏暂存"])
    return success(group, files)


def check_commit(git, groups, rev):
    # 先将输入解析为不可变的 SHA，后续命令只接受该 SHA。
    sha = git.run("rev-parse", "--verify", "--end-of-options", rev + "^{commit}")
    sha = sha.decode("ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha):
        raise InputError("Git 返回了无效的 commit SHA")
    raw = git.run("cat-file", "commit", sha)
    headers, separator, body = raw.partition(b"\n\n")
    if not separator:
        raise InputError("commit 对象缺少消息分隔符")
    if sum(line.startswith(b"parent ") for line in headers.split(b"\n")) > 1:
        return failure(["合并提交不符合单主题普通提交规则，请先整理提交历史"])
    message = normalize_message(body.decode("utf-8"))
    errors = validate_message(message)
    if errors:
        return failure(errors)
    files = git.paths(
        "diff-tree", "--root", "--no-commit-id", "-r", "--no-renames",
        "--name-only", "-z", sha, "--",
    )
    group = match_group(groups, files)
    if group is None:
        return failure(["实际提交的文件集未匹配一个完整计划主题"])
    if message != group["message"]:
        return failure(["实际提交消息与文件所属主题的计划消息不一致"])
    return success(group, files, commit=sha)


def build_parser():
    parser = JsonArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    message = commands.add_parser("message", help="检查 UTF-8 消息文件")
    message.add_argument("--file", required=True)
    for name in ("staged", "commit"):
        command = commands.add_parser(name, help="检查" + ("暂存区" if name == "staged" else "真实提交"))
        command.add_argument("--repo", default=".")
        command.add_argument("--plan", required=True)
        if name == "commit":
            command.add_argument("--rev", default="HEAD")
    return parser


def main(argv=None):
    try:
        args = build_parser().parse_args(argv)
        if args.command == "message":
            errors = validate_message(read_text(args.file))
            code, result = (1 if errors else 0), {"ok": not errors, "errors": errors}
        else:
            groups = load_plan(args.plan)
            git = Git(args.repo)
            code, result = (
                check_staged(git, groups) if args.command == "staged"
                else check_commit(git, groups, args.rev)
            )
    except (OSError, ValueError, UnicodeError) as error:
        code, result = 2, {"ok": False, "errors": [str(error)]}
    print(json.dumps(result, ensure_ascii=False))
    return code


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.exit(main())
