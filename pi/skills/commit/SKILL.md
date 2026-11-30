---
name: commit
description: 创建、拆分或检查 Git 提交时使用。提交前后必须调用附带的 Python 脚本，检查中文提交信息、type(scope) 格式、按主题分类的文件计划、暂存区及实际 commit；适用于“提交代码”“git commit”“检查提交规范”等请求。
compatibility: Python 3.10+、Git；支持 Windows、macOS 和 Linux，无第三方 Python 依赖。
---

# Git 提交合规检查

## 执行流程

脚本位于本技能同目录下的 `scripts/validate_commit.py`。下面的 `<SCRIPT>` 应替换为该脚本的**绝对路径**，`<REPO>` 为目标仓库路径。所有路径参数都需要加引号。

### 1. 审阅和分类

- 确认用户要求执行提交，再检查 `git status --short`、`git diff`、`git diff --cached` 和新文件内容。
- 识别已有暂存内容、用户未完成的改动和本次改动；保护用户的文件及暂存状态。不要用 `git add .` 或 `git add -A` 混入无关文件。
- 为当前所有待处理修改编写分类计划，格式见 `assets/commit-plan.example.json`。每组填写明确的 `topic`、完整 `message` 和仓库根目录相对路径 `files`。
- 分类依据是实际差异及修改目的。脚本按计划检查文件集，模型必须先确认主题划分合理，不能用一个泛化主题掩盖无关修改。
- 同一路径包含多个主题时，按差异块分轮暂存，每轮使用单独计划；每次仍需审阅 `git diff --cached`。文件集检查不区分同一文件内的差异块。
- 计划文件和消息文件保存在仓库外的临时目录，避免成为待提交文件。计划中必须覆盖本轮仓库的全部待处理路径，暂不提交的修改也单列主题；若需要限制提交范围，在本轮仅暂存授权主题。
- 路径使用 `/`。重命名在计划中列出旧、新两个路径，删除文件列原路径。各组文件不能重复归属。

### 2. 提交前校验

按一个主题显式暂存路径，例如 `git add -- "src/auth.py" "tests/test_auth.py"`；同文件拆分时按差异块暂存。暂存后重新审阅差异并执行：

```text
python "<SCRIPT>" staged --repo "<REPO>" --plan "<PLAN_JSON>"
```

脚本要求暂存文件集恰好匹配一个完整主题，检查所有当前待处理文件均已列入计划，并检查每组消息格式。成功输出的 `message` 即本次应提交的信息。

需要单独检查候选消息时，先将完整消息写入 UTF-8 文件：

```text
python "<SCRIPT>" message --file "<MESSAGE_FILE>"
```

任一检查非零退出都应先修正，不执行 commit。每轮完成暂存后重新检查，避免使用旧的通过结果。

### 3. 执行提交并检查真实结果

把匹配主题的 `message` 原样写入 UTF-8 消息文件，用 `git -C "<REPO>" commit -F "<MESSAGE_FILE>"` 提交。保留仓库已有 hooks；不要使用 `--no-verify` 绕过检查。

提交成功后立即执行：

```text
python "<SCRIPT>" commit --repo "<REPO>" --plan "<PLAN_JSON>" --rev HEAD
```

这个命令读取实际 commit 的消息、父提交和变更文件，要求消息及文件集与同一计划主题一致；支持首次提交，拒绝合并提交。检查通过后记录输出的完整 commit SHA。继续下一个主题时重新检查工作区及暂存区。

提交后失败时，报告 SHA 和具体错误，先确认差异及修复方式；不要擅自 reset、amend 或改写已有历史。所有主题完成后汇报每个 SHA、中文消息、校验结果以及仍待处理的主题。

## 脚本输出和退出码

脚本只读 Git、计划和消息文件，不暂存、不提交、不安装 hooks。

- `0`：通过，JSON 中 `ok: true`。
- `1`：消息、暂存区或真实提交不合规，JSON 的 `errors` 给出原因。
- `2`：参数、文件、计划结构或 Git 执行错误，需要修正输入或环境。

标准输出是一条 JSON，至少包含 `ok` 和 `errors`；成功的暂存区/提交检查还包含 `topic`、`message`、`files`，提交检查另含 `commit`。以退出码和实际 JSON 为准，不用模型自述代替脚本检查。

技能通过指令要求模型在每次提交前后运行检查；需要 Git 层强制执行时，应另行配置 hooks 或 CI。

## 技能自测

在本技能目录运行：

```text
python -m unittest discover -s tests -v
```

测试使用临时 Git 仓库和隔离的 Git 配置。
