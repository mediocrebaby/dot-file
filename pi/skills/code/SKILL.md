---
name: code
description: 编写、修改或重构 Python、Java、C/C++、JavaScript、HTML 后使用。通过附带脚本检查项目编码风格、未定义变量、重复定义和重复实现候选；按明确文件范围自动格式化和修复安全冗余，再复查并运行项目测试。也用于“统一编码风格”“检查重复代码”“清理编码错误”“代码质量检查”。
compatibility: Python 3.11+；按目标语言使用 Ruff、Node.js 22.16+、LLVM 和 JDK。脚本支持 Windows、macOS、Linux；具体依赖与安装见 references/setup.md。
---

# 编码后质量检查

本技能目录下的 `scripts/quality_gate.py` 是统一入口。将 `<SCRIPT>` 替换为脚本绝对路径，`<ROOT>` 替换为项目根目录。所有路径加引号。检查输出为 JSON，使用实际退出码与报告判断结果。

## 1. 确定项目规则和改动范围

1. 阅读项目约定、原生工具配置及相关构建/测试命令。已有规则优先，不把存量工程整体改成另一个风格。
2. 确认本轮新增/修改文件，保留用户已有改动。`fix` 必须显式指定这些文件，不接收目录或 glob，不暂存、不提交。
3. 默认配置：Python 用 PEP 8 命名习惯和 Ruff/Black 兼容排版（88 列）；Java 用 Google Java Style；C++ 用 clang-format Google；JavaScript、HTML 用 Prettier 排版。规则对比与网页来源见 `references/styles.md`。
4. 脚本识别 Ruff、ESLint flat config、Prettier、HTML-validate、clang-format、clang-tidy 的原生配置。Java 的 Spotless/Checkstyle、Python 的 Black/YAPF、Standard JS 等其他既有工具，通过 `commands` 接入，配置说明见 `references/configuration.md`。
5. 对可单测逻辑先写测试并运行确认 RED，再最小实现，最后执行全部相关测试。重复实现重构先建立行为测试，尤其覆盖调用者、异常和副作用。

## 2. 确认工具与检查上下文

```text
python "<SCRIPT>" doctor --root "<ROOT>"
```

`doctor` 只列出依赖和语言，不是质量通过结果。缺少工具时按 `references/setup.md` 安装或使用项目已有工具。脚本不自动联网安装。

- JavaScript 无原生 ESLint 配置时默认 `neutral`；根据实际运行环境配置 `browser` 或 `node`，不要同时加入所有平台全局变量来掩盖错误。
- Java 默认用 `javac` 检查所有项目 Java 源文件，关闭注解处理，输出放临时目录。Maven/Gradle、框架、模块和生成源码工程应接入真实项目检查命令，让 classpath、source level、annotation processing 与工程一致。
- C++ 需要 `compile_commands.json` 或明确的 `cpp_flags`。头文件改动在编译数据库可用时检查项目中的翻译单元；头文件是否被实际包含仍需用项目构建验证。
- 配置文件、插件和自定义命令可以执行代码。先审阅，再在可信项目中运行；`tools`/`commands` 覆盖需要显式 `--trust-project-commands`。

## 3. 编码后执行检查与安全修复

先检查本轮文件；重复检测会将这些文件与项目其余源码比较，避免只比较新文件而漏掉旧实现：

```text
python "<SCRIPT>" check --root "<ROOT>" --files "src/example.py" "web/main.js"
```

需要全项目只读检查时，省略 `--files`：

```text
python "<SCRIPT>" check --root "<ROOT>"
```

对确认属于本轮的文件执行自动修复：

```text
python "<SCRIPT>" fix --root "<ROOT>" --files "src/example.py" "web/main.js"
```

自动操作包括：

- Ruff 格式化，以及 `F401` 未使用导入、`F541` 无占位符 f-string、`I001` 导入排序的安全级别修复。
- Prettier 格式化 JavaScript 和 HTML。
- google-java-format 格式化 Java，并使用其默认导入清理。
- clang-format 格式化 C/C++。

修复完成后脚本自动重新运行检查，报告 `changed_files` 与剩余问题。默认不执行 ESLint/HTML-validate/clang-tidy 的语义自动修复，不自动删除函数，不创建占位变量，不添加 ignore/noqa 规避错误。

## 4. 处理需要代码理解的问题

| 问题 | 工具证据 | 模型处理 |
| --- | --- | --- |
| 未定义变量/未声明符号 | Python Ruff `F821` 等；JS ESLint `no-undef`；Java javac；C++ clang-tidy 编译诊断 | 找到正确作用域、拼写、导入或参数；补回归测试后修复，不猜默认值 |
| 重复声明/定义 | Ruff `F811`、ESLint 重复声明规则、编译器 | 确认覆盖和调用关系，保留正确实现 |
| Python 重复函数候选 | AST 去掉函数自身名、注释和首个 docstring 后比较；默认至少 3 条有效语句 | 比较外部状态、默认值、装饰器、异常、递归与调用者，再决定提取共享实现 |
| 多语言复制粘贴候选 | jscpd token 比较；默认至少 5 行、50 tokens | 确认重复是否有意、抽象是否合理，再重构调用点 |
| HTML 结构错误 | HTML-validate，例如重复属性、重复 ID、无效嵌套 | 按实际 DOM、可访问性和模板语义修改 |

结构相同和 token 重复都是重构候选；不同写法实现同一功能需要模型结合行为测试识别。HTML 内联 JS 和框架模板中的变量须接入相应 ESLint processor/框架检查，HTML 校验本身只检查标记。

有意保留的生成代码、第三方代码等可以写入明确的排除配置；不要为了得到绿色结果放宽规则、缩小范围或删除测试。重复结果按警告展示，同时使质量检查退出 `1`，要求实际审阅处理。

## 5. 验收和交付

1. 审阅修复 diff，确认没有越过本轮文件边界；自定义项目命令要单独审阅其实际改动范围。
2. 手动修复后再次运行 `check`，再运行项目全量相关测试。格式和静态检查不能代替运行时行为测试。
3. 使用退出码：`0` 已执行的检查通过；`1` 存在风格、lint 或重复候选；`2` 配置、依赖、超时或执行失败，检查不完整。`complete: false` 不能汇报为通过。
4. 汇报修改文件、自动修复内容、剩余诊断和真实测试结果。工具缺失或构建上下文不足时，指出具体缺项及补齐方式。

本技能通过模型指令要求编码后执行检查；需要每次提交都强制执行时，将 `check` 接入现有 CI 或 hooks。不要未经请求安装 hooks 或修改全局开发配置。

## 技能自测

```text
python -m unittest discover -s "<SKILL_DIR>/tests" -v
```

真实后端测试、依赖与退出码说明见 `references/setup.md`。测试源码和构建产物使用临时目录。
