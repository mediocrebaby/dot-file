# 本机验证记录

## 验证环境

- Windows，Python 3.12.6，Node.js 24.18.0。
- Ruff 0.16.3，clang-format/clang-tidy 21.1.8。
- JDK 11.0.0.2；Java 样例使用与其兼容的 google-java-format 1.15.0。
- ESLint 10.15.0、Prettier 3.10.1、HTML-validate 11.21.1、globals 17.14.0、jscpd 4.3.0；完整依赖图在 `package-lock.json`。

Java 格式化器测试 JAR 来自 Maven Central 的 Google 官方坐标 `com.google.googlejavaformat:google-java-format:1.15.0:all-deps`，SHA-256 为：

```text
a356bb0236b29c57a3ab678f17a7b027aad603b0960c183a18f1fe322e4f38ea
```

实际项目按自身 JDK/Java 语法版本选择对应格式化器。本机测试用下载文件位于 `C:/Users/10094/Code/workspace/.quality-tools/google-java-format-1.15.0-all-deps.jar`，测试进程通过 `GOOGLE_JAVA_FORMAT_JAR` 指定它；没有修改全局 Java 环境。

## 已验证的行为

完整测试结果：40 项全部通过，其中 12 项使用真实语言后端，无跳过。技能实现脚本和 ESLint 配置的只读自检返回 `ok: true`、`complete: true`，没有文件变更。

- 五种语言均可发现未格式化文件，限定文件自动修复，修复后检查通过，再次修复不产生变化。
- Python 自动移除未使用导入，保留需要人工修正的未定义变量。
- Python/Java/JavaScript/C++ 能检出不存在的变量/符号；JS 重复声明和 HTML 重复属性有对应诊断。
- Python 函数结构重复与 JS 跨文件 token 重复可定位；自动修复保留重复函数供人工重构。
- Ruff/Prettier 项目配置优先；嵌套 ESLint 的相对 `files` 匹配正确；浏览器全局变量只在相应运行环境启用。
- C++ 编译数据库里的宏定义参与真实 clang-tidy 检查。
- 超过 1000 行的源码和含中文、空格、方括号、`&` 的文件名不被重复检测漏掉。
- 越界路径、符号链接、硬链接、junction/reparse 路径拒绝扫描；Git 忽略、默认目录排除和大小上限生效。
- 缺失工具、执行超时、修复阶段失败不能被最后一次检查的成功掩盖。
- 修复脚本已经用于自身 Python 源码和 ESLint 配置，随后只读检查。

## 复现命令

在准备好上表工具后执行（PowerShell）：

```powershell
$skill = 'C:/Users/10094/.agents/skills/code-quality'
$env:RUN_CODE_QUALITY_INTEGRATION = '1'
$env:GOOGLE_JAVA_FORMAT_JAR = 'C:/Users/10094/Code/workspace/.quality-tools/google-java-format-1.15.0-all-deps.jar'
python -m unittest discover -s "$skill/tests" -v
python "$skill/scripts/quality_gate.py" check --root "$skill" --files scripts/quality_gate.py scripts/python_duplicates.py assets/eslint.config.cjs
npm audit --prefix "$skill" --omit=dev
```

依赖审计在本次验证中返回 0 个已知漏洞。真实工具测试默认关闭，复现时保留 `RUN_CODE_QUALITY_INTEGRATION=1`，避免将跳过的集成测试当成已执行。
