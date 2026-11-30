# 常见风格与本技能选择

依据官方指南和工具文档选取通用组合。这里的“常见”指具有成熟指南和工具生态，不作未经统计的流行度排名。

| 语言 | 常见方案 | 本技能无项目配置时的默认方案 |
| --- | --- | --- |
| Python | PEP 8；Black/Ruff 现代自动格式化；Google Python Style | 4 空格，Ruff/Black 兼容排版，88 列，双引号；Ruff 检查 E4/E7/E9/F/I/B/SIM/N |
| Java | Google Java Style；Oracle/Sun 约定；Android AOSP | Google：2 空格、100 列、类 UpperCamelCase、方法 lowerCamelCase；google-java-format；javac 语义检查 |
| C/C++ | Google、LLVM、Microsoft、GNU 等项目风格 | clang-format `--style=file --fallback-style=Google`；Google 常用 2 空格、80 列；clang-tidy 分析 |
| JavaScript | Airbnb、JavaScript Standard Style、Google；ESLint + Prettier | Prettier 原生默认（2 空格、80 printWidth、分号、双引号），ESLint 作用域/重复声明/不可达等规则 |
| HTML | Google HTML/CSS 指南；Prettier + HTML-validate/HTMLHint | Prettier 排版，HTML-validate recommended 结构规则，void-style/doctype-style 交由格式化器 |

## 为什么先读项目配置

- PEP 8 标准建议代码 79 列、注释/docstring 72 列，同时强调项目内一致性。Ruff/Black 默认 88 列是明确的工程选择，不等同于逐项执行 PEP 8。
- Java Google 通常 2 空格，AOSP 通常 4 空格。支持 `java_style: "aosp"`；使用 Eclipse/IntelliJ formatter 的工程应接入原有格式化命令。
- C++ 不同项目在缩进、括号和命名上差异较大；默认只在没有 `.clang-format` 时采用 Google。clang-format 不能检查完整 Google C++ 规范，例如所有权设计或头文件依赖。
- Airbnb 倾向单引号、有分号；Standard 倾向单引号、无分号。不要把两套风格叠加。技能使用 ESLint 检查代码问题、Prettier 检查排版，并没有宣称完整实现 Airbnb。
- HTML 格式化必须识别语法，不能直接全局替换空白；`pre`、字符串和内联内容中的空白可能有意义。

## 格式、静态检查、重复检测分别负责什么

1. **Formatter** 处理可规范化的排版。命名、依赖、变量作用域不是排版问题。
2. **Linter / compiler** 处理静态可判定的问题。Java/C++ 的准确语义诊断依赖真实构建参数；Python 的动态属性和 JS 的运行时值仍需测试或类型检查。
3. **Clone detector** 发现结构/token 重复。Python AST 指纹保留参数名、常量、默认值、装饰器、外部标识符等，仅忽略函数自身名称和文档字符串；重复组可能依赖不同模块环境。
4. 纯 Python 工程用内置 AST 函数检测；选择其他语言文件时额外用 jscpd 对项目源码作 token 比较。本技能锁定 jscpd 4 的 JSON/CLI 契约。jscpd 5 主线已改用 Rust 并增加其他检测方式，升级前要跑报告兼容性测试。

## 官方资料

### Python
- [PEP 8](https://peps.python.org/pep-0008/)
- [Google Python Style](https://google.github.io/styleguide/pyguide.html)
- [Ruff linter：修复安全级别、退出码](https://docs.astral.sh/ruff/linter/)
- [Ruff formatter](https://docs.astral.sh/ruff/formatter/)

### Java
- [Google Java Style Guide](https://google.github.io/styleguide/javaguide.html)
- [google-java-format：CLI、JDK 条件、AOSP](https://github.com/google/google-java-format)
- [Checkstyle](https://checkstyle.org/)
- [PMD：Java 静态检查与 CPD](https://pmd.github.io/)

### C/C++
- [Google C++ Style Guide](https://google.github.io/styleguide/cppguide.html)
- [clang-format CLI 与配置](https://clang.llvm.org/docs/ClangFormat.html)
- [clang-format 风格选项](https://clang.llvm.org/docs/ClangFormatStyleOptions.html)
- [clang-tidy 与编译数据库](https://clang.llvm.org/extra/clang-tidy/)

### JavaScript / HTML / 通用
- [Airbnb JavaScript Style Guide](https://github.com/airbnb/javascript)
- [JavaScript Standard Style 规则](https://standardjs.com/rules)
- [ESLint CLI：no-undef、fix-type、退出码](https://eslint.org/docs/latest/use/command-line-interface)
- [Prettier CLI：check、write、项目配置](https://prettier.io/docs/cli)
- [Google HTML/CSS Style Guide](https://google.github.io/styleguide/htmlcssguide.html)
- [HTML-validate CLI](https://html-validate.org/usage/cli.html)
- [jscpd](https://github.com/kucherenko/jscpd)

### 技能格式
- [Agent Skills specification](https://agentskills.io/specification)
- [Pi skills 文档](https://github.com/badlogic/pi-mono/blob/main/packages/coding-agent/docs/skills.md)
