# dot-file

个人 dotfiles 仓库，集中管理**Neovim**、**WezTerm** 的配置，便于在多台机器之间同步、备份与回滚。

## 效果展示

![WezTerm 终端效果](wezterm/img/PixPin_2026-04-21_00-51-30.png)

## 使用方法

仓库本身不执行任何自动化安装。推荐通过**软链接**的方式让系统目录指向本仓库，这样修改即时生效，并能通过 git 追溯历史。

### 1. 克隆仓库

macOS / Linux：

```bash
git clone <your-remote-url> /path/to/dot-file
cd /path/to/dot-file
```

Windows（PowerShell）：

```powershell
git clone <your-remote-url> \path\to\dot-file
cd \path\to\dot-file
```

### 2. 链接 Neovim 配置

#### macOS / Linux

Neovim 默认在 `~/.config/nvim/` 查找配置：

```bash
mkdir -p ~/.config
[ -e ~/.config/nvim ] && mv ~/.config/nvim ~/.config/nvim.backup.$(date +%s)
ln -s /path/to/dot-file/nvim ~/.config/nvim
```

#### Windows

Neovim 在 Windows 下使用 `%LOCALAPPDATA%\nvim`：

PowerShell（管理员）：

```powershell
$src = "\path\to\dot-file\nvim"
$dst = "$env:LOCALAPPDATA\nvim"
if (Test-Path $dst) { Rename-Item $dst "$dst.backup.$(Get-Date -UFormat %s)" }
New-Item -ItemType SymbolicLink -Path $dst -Target $src
```

CMD（管理员）：

```cmd
mklink /D "%LOCALAPPDATA%\nvim" "\path\to\dot-file\nvim"
```

首次启动 `nvim` 时 lazy.nvim 会自动安装插件，等待安装完成即可。C#（.NET）相关扩展仅在检测到系统存在 `dotnet` 命令时才加载，未装 .NET SDK 的机器会静默跳过。`lazy-lock.json`、`lazyvim.json` 各机各异，已在 `nvim/.gitignore` 中忽略，不随仓库同步。

### 2. 链接 WezTerm 配置

#### macOS / Linux

WezTerm 默认在 `~/.config/wezterm/` 或 `~/.wezterm.lua` 查找配置：

```bash
mkdir -p ~/.config
[ -e ~/.config/wezterm ] && mv ~/.config/wezterm ~/.config/wezterm.backup.$(date +%s)
ln -s /path/to/dot-file/wezterm ~/.config/wezterm
```

#### Windows

WezTerm 在 Windows 下依次查找 `%USERPROFILE%\.wezterm.lua`、`%USERPROFILE%\.config\wezterm\wezterm.lua`、`%APPDATA%\wezterm\wezterm.lua`。推荐链接到 `~\.config\wezterm`：

PowerShell（管理员）：

```powershell
$src = "\path\to\dot-file\wezterm"
$dst = "$env:USERPROFILE\.config\wezterm"
New-Item -ItemType Directory -Force -Path (Split-Path $dst) | Out-Null
if (Test-Path $dst) { Rename-Item $dst "$dst.backup.$(Get-Date -UFormat %s)" }
New-Item -ItemType SymbolicLink -Path $dst -Target $src
```

CMD（管理员）：

```cmd
mkdir "%USERPROFILE%\.config"
mklink /D "%USERPROFILE%\.config\wezterm" "path\to\dot-file\wezterm"
```

重启 WezTerm 或按 `Ctrl+Shift+R` 重新加载配置。

### 3. WezTerm 本机覆盖（每台设备独有的设置）

字号、WSL distro 这种“每台机器最优值不一样”的字段，通过 `wezterm/local.lua` 覆盖（`wezterm/utils/local_config.lua` 会尝试加载它，缺失时静默跳过）。该文件已被 `.gitignore`，不会同步到其他设备。

```bash
# macOS / Linux
cp /path/to/dot-file/wezterm/local.lua.example /path/to/dot-file/wezterm/local.lua

# Windows (PowerShell)
Copy-Item \path\to\dot-file\wezterm\local.lua.example \path\to\dot-file\wezterm\local.lua
```

打开 `wezterm/local.lua` 按本机情况填写：

```lua
return {
    font_size  = 14.0,             -- 字号；nil 用默认
    wsl_distro = "Ubuntu-24.04",   -- WSL distro 名；nil 用默认
}
```

## 更新与回滚

```bash
# macOS / Linux
cd /path/to/dot-file
git pull                # 拉取最新配置
git log --oneline -20   # 查看近期改动
git revert <commit>     # 回滚某次变更
```

```powershell
# Windows（PowerShell）
cd \path\to\dot-file
git pull
git log --oneline -20
git revert <commit>
```

由于系统目录是软链接，`git` 操作结果立刻对 Neovim、WezTerm 生效，无需重新安装。
