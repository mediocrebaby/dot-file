"""Run scoped formatters, static checks and clone detection; emit one JSON report."""

from __future__ import annotations

import argparse
import copy
import fnmatch
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import tokenize
from pathlib import Path, PureWindowsPath

import tomllib
from python_duplicates import find_duplicates

SCRIPT = Path(__file__).resolve()
SKILL = SCRIPT.parent.parent
ASSETS = SKILL / "assets"
EXTENSIONS = {
    ".py": "python",
    ".pyi": "python",
    ".java": "java",
    ".c": "cpp",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".cxx": "cpp",
    ".h": "cpp",
    ".hh": "cpp",
    ".hpp": "cpp",
    ".hxx": "cpp",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".html": "html",
    ".htm": "html",
}
SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "vendor",
    ".venv",
    "venv",
    "__pycache__",
    ".tox",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    "build",
    "dist",
    "target",
    "out",
    "coverage",
    ".next",
    ".nuxt",
}
NODE_TOOLS = {
    "eslint": ("eslint", "bin/eslint.js"),
    "prettier": ("prettier", "bin/prettier.cjs"),
    "html-validate": ("html-validate", "bin/html-validate.js"),
    "jscpd": ("jscpd", "bin/jscpd"),
}
TOOLS = set(NODE_TOOLS) | {
    "ruff",
    "clang-format",
    "clang-tidy",
    "google-java-format",
    "javac",
}
JOB_NAMES = {
    f"{lang}-{kind}" for lang in set(EXTENSIONS.values()) for kind in ("format", "lint")
}
DEFAULTS = {
    "version": 1,
    "exclude": [],
    "max_files": 5000,
    "max_file_bytes": 2_000_000,
    "timeout_seconds": 120,
    "duplicates": {"min_lines": 5, "min_tokens": 50, "min_statements": 3},
    "javascript_environment": "neutral",
    "java_style": "google",
    "compile_commands": None,
    "cpp_flags": [],
    "tools": {},
    "commands": {},
}


class ConfigError(ValueError):
    """Invalid configuration or an unsafe/incomplete file selection."""


def string_list(value, label, *, nonempty=False):
    if not isinstance(value, list) or (nonempty and not value):
        raise ConfigError(f"{label} must be an array of strings")
    if any(
        not isinstance(item, str) or not item.strip() or "\0" in item for item in value
    ):
        raise ConfigError(f"{label} contains an empty or invalid string")


def relative_name(value):
    if not isinstance(value, str) or not value or "\0" in value:
        raise ConfigError("path must be a nonempty string")
    normalized = value.replace("\\", "/")
    if (
        PureWindowsPath(value).drive
        or normalized.startswith("/")
        or ".." in normalized.split("/")
    ):
        raise ConfigError(
            f"expected a project-relative path without traversal: {value}"
        )
    return normalized


def validate_config(value):
    if not isinstance(value, dict) or set(value) - set(DEFAULTS):
        raise ConfigError("configuration must be an object with documented keys")
    config = copy.deepcopy(DEFAULTS)
    config.update(copy.deepcopy(value))
    if type(config["version"]) is not int or config["version"] != 1:
        raise ConfigError("configuration version must be 1")
    for key in ("max_files", "max_file_bytes", "timeout_seconds"):
        if type(config[key]) is not int or config[key] <= 0:
            raise ConfigError(f"{key} must be a positive integer")
    for key in ("exclude", "cpp_flags"):
        string_list(config[key], key)
    duplicates = config["duplicates"]
    if not isinstance(duplicates, dict) or set(duplicates) - set(
        DEFAULTS["duplicates"]
    ):
        raise ConfigError("unknown duplicates setting")
    config["duplicates"] = DEFAULTS["duplicates"] | duplicates
    for key, number in config["duplicates"].items():
        if type(number) is not int or number <= 0:
            raise ConfigError(f"duplicates.{key} must be a positive integer")
    if config["javascript_environment"] not in ("neutral", "browser", "node"):
        raise ConfigError("javascript_environment must be neutral, browser, or node")
    if config["java_style"] not in ("google", "aosp"):
        raise ConfigError("java_style must be google or aosp")
    if config["compile_commands"] is not None:
        database_name = relative_name(config["compile_commands"])
        if Path(database_name).name != "compile_commands.json":
            raise ConfigError(
                "compilation database must be named compile_commands.json"
            )
    if not isinstance(config["tools"], dict) or set(config["tools"]) - TOOLS:
        raise ConfigError("unknown tool override")
    for key, command in config["tools"].items():
        string_list(command, f"tools.{key}", nonempty=True)
    if not isinstance(config["commands"], dict) or set(config["commands"]) - JOB_NAMES:
        raise ConfigError("unknown command override")
    for key, commands in config["commands"].items():
        if (
            not isinstance(commands, dict)
            or set(commands) - {"check", "fix"}
            or "check" not in commands
        ):
            raise ConfigError(f"commands.{key} requires check and optionally fix")
        for phase, command in commands.items():
            string_list(command, f"commands.{key}.{phase}", nonempty=True)
            if any("{files}" in part and part != "{files}" for part in command):
                raise ConfigError("{files} must occupy a whole argv item")
    return config


def read_json(path):
    def reject_constant(value):
        raise ValueError(f"invalid JSON constant: {value}")

    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    try:
        return json.loads(
            Path(path).read_text(encoding="utf-8-sig"),
            parse_constant=reject_constant,
            object_pairs_hook=unique_keys,
        )
    except (OSError, UnicodeError, ValueError) as error:
        raise ConfigError(f"cannot read JSON {path}: {error}") from error


def load_config(root, config_path=None):
    path = Path(config_path) if config_path else root / ".code-quality.json"
    if not path.is_absolute():
        path = root / path
    if not path.exists() and config_path is None:
        return validate_config({})
    return validate_config(read_json(path))


def is_link(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & 0x400
    )


def safe_file(root, name):
    relative = relative_name(name)
    path = root / relative
    current = root
    try:
        for part in Path(relative).parts:
            current = current / part
            if is_link(current):
                raise ConfigError(f"linked/reparse paths are not scanned: {name}")
        if not path.resolve().is_relative_to(root.resolve()) or not path.is_file():
            raise ConfigError(f"expected a regular file inside root: {name}")
        if path.stat().st_nlink > 1:
            raise ConfigError(f"hardlinked files are not scanned: {name}")
    except OSError as error:
        raise ConfigError(f"cannot read {name}: {error}") from error
    return path


def excluded(relative, config):
    parts = Path(relative).parts
    return any(part in SKIP_DIRS for part in parts[:-1]) or any(
        fnmatch.fnmatchcase(relative, pattern) for pattern in config["exclude"]
    )


def discover_files(root, config):
    candidates = None
    git = shutil.which("git")
    if git:
        probe = subprocess.run(
            [git, "-C", str(root), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            timeout=15,
        )
        if probe.returncode == 0 and probe.stdout.strip() == b"true":
            result = subprocess.run(
                [
                    git,
                    "-C",
                    str(root),
                    "ls-files",
                    "--cached",
                    "--others",
                    "--exclude-standard",
                    "-z",
                ],
                capture_output=True,
                timeout=30,
            )
            if result.returncode:
                raise ConfigError("git ls-files failed; file coverage is unknown")
            candidates = [
                os.fsdecode(name) for name in result.stdout.split(b"\0") if name
            ]
    if candidates is None:
        candidates = []

        def walk_error(error):
            raise ConfigError(f"cannot enumerate project: {error}")

        for directory, dirs, names in os.walk(
            root, followlinks=False, onerror=walk_error
        ):
            dirs[:] = sorted(
                d
                for d in dirs
                if d not in SKIP_DIRS and not is_link(Path(directory) / d)
            )
            candidates.extend(
                (Path(directory) / name).relative_to(root).as_posix() for name in names
            )
    found = []
    for name in sorted(set(candidates)):
        relative = name.replace("\\", "/")
        if Path(relative).suffix.lower() not in EXTENSIONS or excluded(
            relative, config
        ):
            continue
        candidate = root / relative
        if not candidate.exists() and not candidate.is_symlink():
            continue  # Deleted tracked files are not source inputs.
        if any(
            is_link(parent)
            for parent in [candidate, *candidate.parents]
            if parent != root and parent.is_relative_to(root)
        ):
            continue
        path = safe_file(root, relative)
        if path.stat().st_size > config["max_file_bytes"]:
            raise ConfigError(f"file exceeds max_file_bytes: {relative}")
        found.append(path)
        if len(found) > config["max_files"]:
            raise ConfigError(
                "project exceeds max_files; narrow root or configure exclusions"
            )
    return found


def native_config(root, source, names, *, ruff=False):
    directory = source.parent
    while directory.is_relative_to(root):
        for name in names:
            path = directory / name
            if path.is_file():
                if ruff and name == "pyproject.toml":
                    try:
                        data = tomllib.loads(path.read_text(encoding="utf8"))
                    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
                        raise ConfigError(f"invalid {path}: {error}") from error
                    if "ruff" not in data.get("tool", {}):
                        continue
                return path
        if directory == root:
            break
        directory = directory.parent
    return None


def resolve_tool(name, root, config):
    if name in config["tools"]:
        return config["tools"][name][:]
    if name in NODE_TOOLS:
        node = shutil.which("node")
        package, default_bin = NODE_TOOLS[name]
        for base in (root, SKILL):
            folder = base / "node_modules" / package
            manifest = folder / "package.json"
            if node and manifest.is_file():
                data = read_json(manifest)
                bins = data.get("bin", default_bin)
                entry = bins.get(name, default_bin) if isinstance(bins, dict) else bins
                if not isinstance(entry, str):
                    raise ConfigError(f"invalid bin in {manifest}")
                executable = folder / entry
                if executable.is_file():
                    return [node, str(executable)]
    if name == "google-java-format" and os.environ.get("GOOGLE_JAVA_FORMAT_JAR"):
        return [
            shutil.which("java") or "java",
            "-jar",
            os.environ["GOOGLE_JAVA_FORMAT_JAR"],
        ]
    return [shutil.which(name) or name]


def run_tool(name, command, root, timeout, *, env=None):
    result = {
        "name": name,
        "command": command,
        "cwd": str(root),
        "status": "passed",
        "returncode": None,
        "output": "",
    }
    if Path(command[0]).suffix.lower() in (".cmd", ".bat"):
        return result | {
            "status": "error",
            "output": "Batch wrappers are not executed; use a native executable or an explicit trusted interpreter.",
        }
    environment = os.environ.copy()
    environment.update({"NO_COLOR": "1", "PYTHONIOENCODING": "utf-8"})
    environment.update(env or {})
    try:
        completed = subprocess.run(
            command,
            cwd=root,
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            env=environment,
        )
        output = (
            (completed.stdout + b"\n" + completed.stderr)
            .decode("utf-8", errors="replace")
            .strip()
        )
        result.update(
            returncode=completed.returncode,
            output=output[:24000],
            output_truncated=len(output) > 24000,
        )
        if completed.returncode == 1:
            result["status"] = "findings"
        elif completed.returncode != 0:
            result["status"] = "error"
    except FileNotFoundError as error:
        result.update(status="missing", output=str(error))
    except subprocess.TimeoutExpired:
        result.update(status="error", output=f"timeout after {timeout} seconds")
    except OSError as error:
        result.update(status="error", output=str(error))
    return result


def missing_job(name, message):
    return {
        "name": name,
        "command": [],
        "status": "missing",
        "returncode": None,
        "output": message,
    }


def batches(files):
    batch, size = [], 0
    for path in files:
        if batch and (size + len(str(path)) > 16000 or len(batch) >= 80):
            yield batch
            batch, size = [], 0
        batch.append(path)
        size += len(str(path)) + 3
    if batch:
        yield batch


def build_jobs(root, files, corpus, config, scratch, fix):
    jobs = []
    by_language = {
        language: [p for p in files if EXTENSIONS[p.suffix.lower()] == language]
        for language in sorted(set(EXTENSIONS.values()))
    }

    def append(name, tool, arguments, paths):
        jobs.append(
            {
                "name": name,
                "command": resolve_tool(tool, root, config)
                + arguments
                + [str(path) for path in paths],
            }
        )

    def override(name, paths):
        if name not in config["commands"]:
            return False
        command = config["commands"][name].get("fix" if fix else "check")
        if command:
            expanded = []
            for item in command:
                if item == "{files}":
                    expanded.extend(str(path) for path in paths)
                else:
                    expanded.append(item.replace("{root}", str(root)))
            if sum(len(arg) + 3 for arg in expanded) > 28000 and os.name == "nt":
                raise ConfigError(
                    f"{name} command exceeds Windows argv limit; use a project script"
                )
            jobs.append({"name": name, "command": expanded})
        return True

    for language, selected in by_language.items():
        if not selected:
            continue
        format_override = override(f"{language}-format", selected)
        lint_override = override(f"{language}-lint", selected)
        if language == "python":
            groups = {}
            for path in selected:
                native = native_config(
                    root, path, (".ruff.toml", "ruff.toml", "pyproject.toml"), ruff=True
                )
                groups.setdefault(bool(native), []).append(path)
            for has_config, group in groups.items():
                options = [] if has_config else ["--config", str(ASSETS / "ruff.toml")]
                for chunk in batches(group):
                    if not lint_override:
                        action = (
                            ["--fix", "--fixable", "F401,F541,I001"]
                            if fix
                            else ["--no-fix"]
                        )
                        append(
                            "python-lint",
                            "ruff",
                            ["check", "--output-format", "json", "--no-unsafe-fixes"]
                            + action
                            + options,
                            chunk,
                        )
                    if not format_override:
                        append(
                            "python-format",
                            "ruff",
                            ["format"] + ([] if fix else ["--check"]) + options,
                            chunk,
                        )
        elif language in ("javascript", "html"):
            for chunk in batches(selected):
                if not format_override:
                    append(
                        f"{language}-format",
                        "prettier",
                        ["--write" if fix else "--check"],
                        chunk,
                    )
            if fix:
                continue  # ESLint/HTML rewrites can depend on application semantics.
            if lint_override:
                continue
            for path in selected:
                if language == "javascript":
                    native = native_config(
                        root,
                        path,
                        (
                            "eslint.config.js",
                            "eslint.config.mjs",
                            "eslint.config.cjs",
                            "eslint.config.ts",
                            "eslint.config.mts",
                            "eslint.config.cts",
                        ),
                    )
                    legacy = native_config(
                        root,
                        path,
                        (
                            ".eslintrc",
                            ".eslintrc.json",
                            ".eslintrc.js",
                            ".eslintrc.cjs",
                            ".eslintrc.yml",
                            ".eslintrc.yaml",
                        ),
                    )
                    if legacy and not native:
                        jobs.append(
                            missing_job(
                                "javascript-lint",
                                f"Legacy ESLint config {legacy}: configure commands.javascript-lint for the project's ESLint version.",
                            )
                        )
                    else:
                        append(
                            "javascript-lint",
                            "eslint",
                            [
                                "--config",
                                str(native or ASSETS / "eslint.config.cjs"),
                                "--format",
                                "json",
                                "--max-warnings",
                                "0",
                            ],
                            [path],
                        )
                        if native:
                            jobs[-1]["cwd"] = str(native.parent)
                else:
                    native = native_config(
                        root,
                        path,
                        (".htmlvalidate.json", ".htmlvalidate.cjs", ".htmlvalidate.js"),
                    )
                    append(
                        "html-lint",
                        "html-validate",
                        [
                            "--config",
                            str(native or ASSETS / "htmlvalidate.json"),
                            "--formatter",
                            "json",
                            "--max-warnings",
                            "0",
                        ],
                        [path],
                    )
        elif language == "java":
            if not format_override:
                for chunk in batches(selected):
                    options = ["--aosp"] if config["java_style"] == "aosp" else []
                    append(
                        "java-format",
                        "google-java-format",
                        options
                        + (
                            ["--replace"]
                            if fix
                            else ["--dry-run", "--set-exit-if-changed"]
                        ),
                        chunk,
                    )
            if not fix and not lint_override:
                destination = scratch / "classes"
                destination.mkdir(exist_ok=True)
                sources = scratch / "java-sources.txt"
                all_java = [p for p in corpus if p.suffix.lower() == ".java"]
                sources.write_text(
                    "\n".join(
                        '"' + p.as_posix().replace('"', '\\"') + '"' for p in all_java
                    ),
                    encoding="utf8",
                )
                append(
                    "java-lint",
                    "javac",
                    [
                        "-encoding",
                        "UTF-8",
                        "-proc:none",
                        "-implicit:none",
                        "-d",
                        str(destination),
                        "@" + str(sources),
                    ],
                    [],
                )
        elif language == "cpp":
            if not format_override:
                for chunk in batches(selected):
                    append(
                        "cpp-format",
                        "clang-format",
                        [
                            "--style=file",
                            "--fallback-style=Google",
                            "--fail-on-incomplete-format",
                        ]
                        + (["-i"] if fix else ["--dry-run", "--Werror"]),
                        chunk,
                    )
            if fix or lint_override:
                continue
            database = None
            for name in (
                [config["compile_commands"]]
                if config["compile_commands"]
                else ["compile_commands.json", "build/compile_commands.json"]
            ):
                if (root / name).is_file():
                    database = safe_file(root, name)
                    break
            if not database and not config["cpp_flags"]:
                jobs.append(
                    missing_job(
                        "cpp-lint",
                        "Provide compile_commands.json (root/build) or explicit cpp_flags in .code-quality.json.",
                    )
                )
                continue
            units = selected
            if database:
                entries = read_json(database)
                if not isinstance(entries, list) or any(
                    not isinstance(e, dict)
                    or not isinstance(e.get("directory"), str)
                    or not isinstance(e.get("file"), str)
                    for e in entries
                ):
                    raise ConfigError("invalid compilation database entries")
                available = set()
                for entry in entries:
                    directory = Path(entry["directory"])
                    if not directory.is_absolute():
                        directory = database.parent / directory
                    available.add((directory / entry["file"]).resolve())
                header_changed = any(
                    p.suffix.lower() in (".h", ".hh", ".hpp", ".hxx") for p in selected
                )
                units = [
                    p
                    for p in (corpus if header_changed else selected)
                    if p.resolve() in available
                ]
                uncovered = [
                    p
                    for p in selected
                    if p.suffix.lower() not in (".h", ".hh", ".hpp", ".hxx")
                    and p.resolve() not in available
                ]
                if uncovered or not units:
                    jobs.append(
                        missing_job(
                            "cpp-lint",
                            "Compilation database has no entry for selected translation units: "
                            + ", ".join(str(p) for p in uncovered or selected),
                        )
                    )
            for path in units:
                options = ["--warnings-as-errors=*"]
                if not native_config(root, path, (".clang-tidy",)):
                    options.append(
                        "--checks=-*,clang-analyzer-*,bugprone-*,performance-*"
                    )
                options += ["-p", str(database.parent)] if database else []
                append(
                    "cpp-lint",
                    "clang-tidy",
                    options
                    + [str(path)]
                    + ([] if database else ["--"] + config["cpp_flags"]),
                    [],
                )
    return jobs


def execute_jobs(jobs, root, config):
    results = []
    for job in jobs:
        result = (
            job
            if "status" in job
            else run_tool(
                job["name"],
                job["command"],
                Path(job.get("cwd", root)),
                config["timeout_seconds"],
                env={"CODE_QUALITY_JS_ENV": config["javascript_environment"]},
            )
        )
        results.append(result)
    return results


def clone_diagnostics(root, corpus, selected, config, scratch):
    diagnostics, checks = [], []
    sources = {}
    for path in corpus:
        if path.suffix.lower() in (".py", ".pyi"):
            try:
                with tokenize.open(path) as handle:
                    sources[path.relative_to(root).as_posix()] = handle.read()
            except (OSError, UnicodeError, SyntaxError) as error:
                raise ConfigError(
                    f"cannot decode Python source {path}: {error}"
                ) from error
    selected_names = {path.relative_to(root).as_posix() for path in selected}

    def relevant(diagnostic):
        return diagnostic["path"] in selected_names or any(
            item["path"] in selected_names for item in diagnostic.get("related", [])
        )

    if any(path.suffix.lower() in (".py", ".pyi") for path in selected):
        diagnostics.extend(
            d
            for d in find_duplicates(sources, config["duplicates"]["min_statements"])
            if relevant(d)
        )
        checks.append(
            {
                "name": "python-duplicates",
                "status": "findings" if diagnostics else "passed",
                "command": [],
                "returncode": None,
                "output": f"Compared {len(sources)} Python sources using AST fingerprints.",
            }
        )
    if not any(EXTENSIONS[path.suffix.lower()] != "python" for path in selected):
        return diagnostics, checks
    # Numeric snapshot names avoid glob expansion and Windows path normalization
    # inside jscpd. The snapshots contain only the already-approved source set.
    staging = scratch / "sources"
    staging.mkdir()
    snapshot_names = {}
    biggest = config["max_file_bytes"]
    suffixes = {
        "python": ".py",
        "java": ".java",
        "cpp": ".cpp",
        "javascript": ".js",
        "html": ".html",
    }
    for index, path in enumerate(corpus):
        language = EXTENSIONS[path.suffix.lower()]
        content = path.read_bytes()
        if language == "python":
            content = sources[path.relative_to(root).as_posix()].encode("utf8")
        if (
            content.count(b"\n") + 1 < config["duplicates"]["min_lines"]
            or not content.strip()
        ):
            continue
        snapshot = staging / (f"source-{index:06d}" + suffixes[language])
        snapshot.write_bytes(content)
        snapshot_names[snapshot.name] = path.relative_to(root).as_posix()
        biggest = max(biggest, len(content))
    if not snapshot_names:
        return diagnostics, checks + [
            {
                "name": "token-duplicates",
                "status": "passed",
                "command": [],
                "returncode": None,
                "output": "No nonempty source reaches the configured minimum clone line count.",
            }
        ]
    settings = {
        "minLines": config["duplicates"]["min_lines"],
        "minTokens": config["duplicates"]["min_tokens"],
        "maxLines": biggest + 1,
        "maxSize": str(biggest + 1) + "b",
        "absolute": True,
        "gitignore": False,
        "noSymlinks": True,
        "mode": "mild",
        "threshold": 100,
        "reporters": ["json"],
        "output": str(scratch),
        "silent": True,
    }
    config_path = scratch / "jscpd.json"
    config_path.write_text(json.dumps(settings), encoding="utf8")
    result = run_tool(
        "token-duplicates",
        resolve_tool("jscpd", root, config)
        + ["--config", str(config_path), "--no-gitignore", staging.as_posix()],
        scratch,
        config["timeout_seconds"],
    )
    if result["status"] in ("missing", "error"):
        return diagnostics, checks + [result]
    report_path = scratch / "jscpd-report.json"
    try:
        report = read_json(report_path)
        clones = report["duplicates"]
        if not isinstance(clones, list):
            raise ValueError("duplicates must be an array")
        scanned = {
            Path(source).name
            for info in report["statistics"]["formats"].values()
            for source in info["sources"]
        }
        omitted = set(snapshot_names) - scanned
        if omitted:
            raise ValueError(
                "jscpd omitted eligible files: "
                + ", ".join(snapshot_names[name] for name in sorted(omitted))
            )
        token_findings = []
        for clone in clones:
            locations = []
            for key in ("firstFile", "secondFile"):
                location = clone[key]
                relative = snapshot_names[Path(location["name"]).name]
                line = location["start"]
                if type(line) is not int or line < 1:
                    raise ValueError("invalid clone line")
                locations.append({"path": relative, "line": line})
            diagnostic = {
                "code": "duplicate-code",
                "severity": "warning",
                "path": locations[0]["path"],
                "line": locations[0]["line"],
                "related": locations,
                "message": "Repeated token sequence; review shared logic and callers before extracting or deleting code.",
            }
            if relevant(diagnostic):
                token_findings.append(diagnostic)
        diagnostics.extend(token_findings)
        result["status"] = "findings" if token_findings else "passed"
        result["output"] = (
            f"{len(token_findings)} clone pairs touch selected files; {len(snapshot_names)} eligible sources compared, {len(corpus) - len(snapshot_names)} empty/below min_lines."
        )
    except (ConfigError, KeyError, TypeError, ValueError) as error:
        result.update(
            status="error", output=f"Invalid/missing jscpd JSON report: {error}"
        )
    return diagnostics, checks + [result]


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit(root, files=None, fix=False, config_path=None, trust=False):
    root = Path(root).resolve()
    if not root.is_dir():
        raise ConfigError(f"root is not a directory: {root}")
    config = load_config(root, config_path)
    if (config["commands"] or config["tools"]) and not trust:
        raise ConfigError(
            "Review configured commands/tools, then pass --trust-project-commands."
        )
    if fix and not files:
        raise ConfigError(
            "fix requires --files with explicit project-relative source files"
        )
    corpus = discover_files(root, config)
    selected = (
        corpus
        if files is None
        else sorted(set(safe_file(root, name) for name in files))
    )
    if not selected:
        raise ConfigError("no supported source files selected")
    if set(selected) - set(corpus):
        raise ConfigError(
            "selected files are ignored, unsupported, or outside the discovered source set"
        )
    before = {path: file_hash(path) for path in selected}
    repairs = []
    with tempfile.TemporaryDirectory(prefix="code-quality-") as temporary:
        scratch = Path(temporary)
        if fix:
            repairs = execute_jobs(
                build_jobs(root, selected, corpus, config, scratch, True), root, config
            )
        checks = execute_jobs(
            build_jobs(root, selected, corpus, config, scratch, False), root, config
        )
        diagnostics, clones = clone_diagnostics(root, corpus, selected, config, scratch)
        checks.extend(clones)
    changed = [
        path.relative_to(root).as_posix()
        for path in selected
        if file_hash(path) != before[path]
    ]
    if changed and not fix:
        checks.append(
            {
                "name": "read-only-contract",
                "status": "error",
                "command": [],
                "output": "A configured check changed source files: "
                + ", ".join(changed),
            }
        )
    complete = all(
        result["status"] not in ("missing", "error") for result in checks + repairs
    )
    ok = (
        complete
        and not diagnostics
        and all(result["status"] == "passed" for result in checks)
    )
    return {
        "schema_version": 1,
        "ok": ok,
        "complete": complete,
        "mode": "fix-check" if fix else "check",
        "root": str(root),
        "files": [path.relative_to(root).as_posix() for path in selected],
        "corpus_count": len(corpus),
        "changed_files": changed,
        "checks": checks,
        "fixes": repairs,
        "diagnostics": diagnostics,
    }


def exit_code(report):
    return 2 if not report["complete"] else (0 if report["ok"] else 1)


def doctor(root, config_path=None):
    root = Path(root).resolve()
    if not root.is_dir():
        raise ConfigError(f"root is not a directory: {root}")
    config = load_config(root, config_path)
    files = discover_files(root, config)
    languages = sorted({EXTENSIONS[path.suffix.lower()] for path in files})
    tools = {}
    for name in sorted(TOOLS):
        command = resolve_tool(name, root, config)
        executable = command[0]
        available = bool(shutil.which(executable) or Path(executable).is_file())
        if name == "google-java-format" and "-jar" in command:
            available = available and Path(command[command.index("-jar") + 1]).is_file()
        tools[name] = {"command": command, "available": available}
    return {
        "schema_version": 1,
        "mode": "doctor",
        "root": str(root),
        "languages": languages,
        "source_count": len(files),
        "tools": tools,
        "configured_commands": config["commands"],
        "note": "Dependency inventory only; run check for a quality result.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "fix", "doctor"))
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument(
        "--files", nargs="+", help="Literal project-relative files; required by fix"
    )
    parser.add_argument("--config", type=Path)
    parser.add_argument("--trust-project-commands", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.action == "doctor":
            report = doctor(args.root, args.config)
            code = 0
        else:
            report = audit(
                args.root,
                files=args.files,
                fix=args.action == "fix",
                config_path=args.config,
                trust=args.trust_project_commands,
            )
            code = exit_code(report)
    except (ConfigError, OSError, subprocess.SubprocessError) as error:
        report, code = (
            {
                "schema_version": 1,
                "ok": False,
                "complete": False,
                "errors": [str(error)],
            },
            2,
        )
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
