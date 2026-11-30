# 安装与验证

## 加载技能

目录结构：

```text
code-quality/
  SKILL.md
  scripts/quality_gate.py
  scripts/python_duplicates.py
  assets/
  references/
  tests/
  package.json
  package-lock.json
```

放在 `~/.agents/skills/code-quality/` 等 Agent Skills 可发现目录。当前 EnsoCode 已从 `~/.agents/skills/` 加载其他技能；新技能可在新会话使用，支持资源重载的会话也可执行 `/reload`，然后使用 `/skill:code-quality`。

## 依赖

脚本本体和 Python AST 重复检测只使用 Python 3.11+ 标准库。按照工程语言准备对应后端；缺少任何当前需要的后端会使检查退出 2。

| 工程类型 | 必需工具 |
| --- | --- |
| Python | Ruff |
| JavaScript | Prettier、ESLint、globals、jscpd |
| HTML | Prettier、HTML-validate、jscpd |
| Java | google-java-format、JDK javac 或项目语义检查命令、jscpd |
| C/C++ | clang-format、clang-tidy、编译数据库或明确 flags、jscpd |

### Python

优先使用项目锁定的 Ruff。没有时可安装：

```text
python -m pip install ruff
```

### Node 工具

使用 Node.js 22.16+ 或较新的受支持 LTS。在技能目录执行：

```text
npm ci --ignore-scripts --no-fund
```

`package-lock.json` 固定完整依赖图。安装只发生在用户明确执行上述命令时，质量脚本不调用 `npx` 或网络自动安装。项目自己的安装版本优先；升级工具后应运行真实工具测试确认 CLI 和报告契约。

### Java

从 [google-java-format 官方 releases](https://github.com/google/google-java-format/releases) 选择与 JDK/源码版本兼容的 `all-deps.jar` 或官方 native binary。当前主线 README 要求至少 JDK 21；旧 JDK 可运行对应历史版本，但只能格式化该版本支持的 Java 语法。

PowerShell 示例：

```powershell
$env:GOOGLE_JAVA_FORMAT_JAR = 'C:/tools/google-java-format-all-deps.jar'
```

POSIX shell 示例：

```sh
export GOOGLE_JAVA_FORMAT_JAR=/opt/tools/google-java-format-all-deps.jar
```

也可以配置 `tools.google-java-format`。Java 默认 `javac` 适用于简单、可直接编译的源码集。Maven/Gradle 工程使用 `commands.java-lint` 接入项目编译/静态检查，必要时另接入 Checkstyle/PMD/Spotless。

### C/C++

安装同一 LLVM 版本的 clang-format 与 clang-tidy。CMake 工程可生成编译数据库：

```text
cmake -S . -B build -DCMAKE_EXPORT_COMPILE_COMMANDS=ON
```

编译数据库生成能力取决于 CMake generator，通常使用 Ninja/Makefiles。已有工程按既有构建流程生成。

单个无依赖示例可以明确设置：

```json
{"cpp_flags": ["-std=c++17"]}
```

不要用猜测的 flags 代替真实工程的 include、宏、目标平台与语言版本。

## 单元测试

```text
python -m unittest discover -s "<SKILL_DIR>/tests" -v
```

单元测试使用临时配置、临时 Git 仓库与可控假后端，验证配置、文件范围、错误状态、重复身份、只读检查、安全修复与复查流程。真实工具测试默认跳过，设置环境变量后启用：

```powershell
$env:RUN_CODE_QUALITY_INTEGRATION = '1'
$env:GOOGLE_JAVA_FORMAT_JAR = 'C:/tools/google-java-format-all-deps.jar'
python -m unittest discover -s '<SKILL_DIR>/tests' -v
```

```sh
RUN_CODE_QUALITY_INTEGRATION=1 GOOGLE_JAVA_FORMAT_JAR=/opt/tools/google-java-format-all-deps.jar python -m unittest discover -s '<SKILL_DIR>/tests' -v
```

集成测试覆盖五种语言的格式修复和幂等性，Python/Java/JavaScript/C++ 未定义变量，HTML 重复属性，跨文件 JS 克隆，以及项目原生风格配置优先。测试源文件和 javac 输出都在临时目录。本机后端版本与详细复现方法见 `verification.md`。
