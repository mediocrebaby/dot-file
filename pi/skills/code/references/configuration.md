# 项目配置和报告契约

入口默认读取 `<ROOT>/.code-quality.json`。可以用 `--config "<PATH>"` 指定另一份文件。配置为严格 JSON：拒绝未知字段、重复 key、NaN、错误类型及非法范围。

## 最小配置

```json
{
  "version": 1,
  "exclude": ["generated/**", "fixtures/vendor/**"],
  "javascript_environment": "browser",
  "duplicates": {
    "min_lines": 5,
    "min_tokens": 50,
    "min_statements": 3
  }
}
```

`exclude` 使用大小写敏感的项目相对路径 fnmatch 匹配，不是 Gitignore 的完整语法。默认排除 `.git`、`node_modules`、`vendor`、`.venv`、`venv`、`build`、`dist`、`target`、`out`、覆盖率与常见缓存目录；Git 工程还遵循 Git 对未跟踪文件的忽略规则，已跟踪源码仍参与检查。被删除文件不扫描。

`--files` 是明确的相对文件名，不接受目录、绝对路径、`..`、符号链接、硬链接和 Windows junction/reparse 路径。带空格、中文、方括号或 `&` 的名称按单独 argv 传入。明确选择已忽略或不支持的文件会报错，而不是悄悄通过。

## 全部字段

| 字段 | 默认值 | 含义 |
| --- | --- | --- |
| `version` | 1 | 配置版本 |
| `exclude` | `[]` | 在默认排除之外增加路径模式 |
| `max_files` | 5000 | 项目源码数量上限；超出返回 2，不截断后宣称通过 |
| `max_file_bytes` | 2000000 | 每个源码文件字节上限 |
| `timeout_seconds` | 120 | 单次工具调用超时 |
| `duplicates.min_lines` | 5 | jscpd token 重复最少行数 |
| `duplicates.min_tokens` | 50 | jscpd 最少 token 数 |
| `duplicates.min_statements` | 3 | Python AST 函数有效语句下限 |
| `javascript_environment` | `neutral` | fallback ESLint 全局环境：neutral/browser/node；原生配置存在时由项目决定 |
| `java_style` | `google` | google 或 aosp |
| `compile_commands` | 自动查根目录及 `build/` | 根目录相对的编译数据库**文件**路径，文件名必须为 `compile_commands.json` |
| `cpp_flags` | `[]` | 无编译数据库时显式给 clang-tidy 的编译参数 |
| `tools` | `{}` | 替换已知工具的命令前缀 |
| `commands` | `{}` | 替换某语言的 format/lint 检查及修复命令 |

支持扩展名：`.py/.pyi`、`.java`、`.c/.cc/.cpp/.cxx/.h/.hh/.hpp/.hxx`、`.js/.mjs/.cjs/.jsx`、`.html/.htm`。JSX 默认只提供语法解析和核心规则，React 等框架应使用项目自己的插件；TypeScript、Vue 等需先扩展适配并增加测试。

## 原生配置优先

- Ruff：源码父目录到项目根的 `.ruff.toml`、`ruff.toml`、含 `[tool.ruff]` 的 `pyproject.toml`；没有时使用技能自带配置，避免误用开发机用户配置。
- ESLint：选择最近的 `eslint.config.*`，原生配置的执行目录为该配置所在目录，保持 `files`/`ignores` 相对模式含义；旧 `.eslintrc*` 工程提示配置兼容命令，不用 fallback 取代旧规则。
- Prettier：由 Prettier 自己解析 `.prettierrc*`、`prettier.config.*`、`package.json`、EditorConfig 及忽略设置，不额外传入排版覆盖项。
- HTML-validate：选择最近的 `.htmlvalidate.json/.cjs/.js`。
- clang-format/clang-tidy：由工具读取 `.clang-format` / `.clang-tidy`；无 clang-tidy 配置时启用 analyzer、bugprone、performance。
- Java 格式化算法由 google-java-format 实现；工程中其他风格须配置 `commands.java-format`。复杂 Java 语义检查须配置 `commands.java-lint`。

项目的禁用规则和忽略设置仍然生效；模型应审阅它们是否满足当前问题的检查要求。

## 工具路径与自定义命令

工具优先级：显式 `tools` → 项目根 `node_modules` → 技能 `node_modules` → PATH。google-java-format 也识别 `GOOGLE_JAVA_FORMAT_JAR`。Python/LLVM/JDK 使用 PATH 中的工具，支持虚拟环境。

示例：

```json
{
  "tools": {
    "google-java-format": ["java", "-jar", "/opt/tools/google-java-format-all-deps.jar"]
  },
  "commands": {
    "python-format": {
      "check": ["python", "-m", "black", "--check", "{files}"],
      "fix": ["python", "-m", "black", "{files}"]
    },
    "java-lint": {
      "check": ["python", "scripts/project_java_check.py"]
    }
  }
}
```

所有命令均为 argv 数组，禁止写整段 shell 字符串。工作目录固定为项目根；`{files}` 必须独占一个数组项，展开为本轮选中文件的绝对路径；`{root}` 可用于参数字符串。只展开这两个占位符。替换命令需要提供只读 `check`，可选 `fix`；未提供 `fix` 时该步骤不进行自动改写，最后仍运行 `check`。

可替换名称为 `python/java/cpp/javascript/html` × `format/lint`，例如 `javascript-format`、`cpp-lint`。重复检测始终运行。工具覆盖限于脚本识别的 9 种工具。

jscpd 在独立临时目录中处理已批准源码的快照，避免文件名被 glob 展开、Windows 分隔符造成漏扫，以及项目 package.json 修改本次检测范围。报告将快照位置映射回原文件，并核对实际扫描清单；空白文件和不足 `min_lines` 的文件单独计数。若覆盖 jscpd 工具入口，脚本/JAR 参数应使用绝对路径。

审阅配置后执行：

```text
python "<SCRIPT>" check --root "<ROOT>" --trust-project-commands
```

默认不执行 `.bat/.cmd` 包装器，避免隐含 Windows shell 解析。Node 工具直接通过 `node` 加 JS 入口执行；Windows 自定义项目流程可使用明确的 `pwsh -NoProfile -File scripts/check.ps1` 或 Python helper。自定义命令应遵守检查只读、修复限定 `{files}` 的契约；它们可以调用构建系统，也拥有该系统的执行权限。

## JSON 结果

- `ok`：所有检查完成且没有待处理诊断。
- `complete`：工具、配置和执行是否完整；缺依赖、超时和配置错误均为 false。
- `files`：本轮检查或修复文件；`corpus_count`：重复检测参考源码总数。
- `changed_files`：本轮选中文件的实际内容变化。
- `checks`：修复后的检查（或 check 模式的检查）。每项有工具名、argv、status、returncode、output；外部工具还记录 `cwd`。
- `fixes`：自动修复阶段记录。它不能替代最终 `checks`。
- `diagnostics`：AST 或 token 重复位置，含 code、severity、path、line、related。
- `checks[].output_truncated`：工具输出超过 24000 字符；重新执行检查或在等价上下文单独调用对应工具可查看完整输出。Java/jscpd 的临时参数文件在本次运行结束后清理。

退出 `0` 表示通过，`1` 表示存在问题，`2` 表示检查不完整。工具缺失不会转成通过。默认不写报告到项目、不上传源码、不安装依赖、不启动 hooks；需要保存结果时由调用者重定向标准输出到仓库外文件。
