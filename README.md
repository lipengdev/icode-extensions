# iCode Extensions

> 我在日常使用 [iCode](https://github.com/openJiuwen-ai/iCode) 时编写的 Python 扩展集合。
> 目标是把真实工作流里反复用到的能力做成小而专注的扩展，逐步开源，供其他开发者参考、复用和改进。

![Python](https://img.shields.io/badge/Python-3.14%2B-3776AB?logo=python&logoColor=white)
![iCode](https://img.shields.io/badge/iCode-0.36%2B-5B4B8A)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![GitHub](https://img.shields.io/badge/GitHub-lipengdev-181717?logo=github)](https://github.com/lipengdev)

**状态：早期。** 扩展会随实际使用持续增加，已有扩展的接口尽量保持稳定，但不排除调整。

## 这是什么

[iCode](https://github.com/openJiuwen-ai/iCode)（包名 `chrys`）是一个可扩展的终端 AI agent 平台。它支持用 Python 编写 **extension**，把自定义工具直接接入聊天：模型可以像调用内置工具一样调用这些函数，结果显示在对话中。

本仓库是我个人使用的扩展集合。每个扩展都：

- 只依赖 iCode 公开的 `chrys.extensions` API，不修改 iCode 核心；
- 一个扩展一个目录，便于独立安装、测试和分享；
- 优先解决具体问题，保持代码和依赖尽可能小；
- 附带离线测试，不访问真实服务、不消耗真实额度。

这些扩展首先服务于我自己的工作流，因此不会追求覆盖所有场景。欢迎参考、复用、提 issue 或 PR。

## 扩展目录

| 扩展 | 功能 | 依赖 | 状态 |
|---|---|---|---|
| [`llm_balance`](#llm_balance) | 在聊天中查询 DeepSeek 账户余额 | 一个 DeepSeek 模型 profile | 可用 |

后续新增的扩展会继续加入这张表。

## 环境要求

**使用扩展：**

- iCode 0.36 或更高版本（开发时基于 0.36.0）；
- Windows、macOS 或 Linux；
- 按扩展各自的说明准备账号或模型 profile。

**开发扩展：**

- Python 3.14 或更高版本（iCode 本身要求 Python 3.14+）；
- 一个能导入 `chrys` 的 Python 环境；
- `pytest`、`PyYAML`、`httpx` 等测试依赖；
- 可选：`uv`，用于复用 iCode 源码仓库的虚拟环境。

## 安装

iCode 只从配置目录加载扩展，**不会从本仓库工作目录自动发现**：

- Windows：`%APPDATA%\chrys\extensions\`
- macOS / Linux：`~/.chrys/extensions/`

扩展可以是单个文件 `<id>.py`，也可以是目录 `<id>/__init__.py`。本仓库的扩展开箱即用，直接复制对应目录即可。

以下命令都在仓库根目录执行。

### Windows（PowerShell）

复制方式：

```powershell
$extensions = Join-Path $env:APPDATA "chrys\extensions"
New-Item -ItemType Directory -Force $extensions | Out-Null

# 清理同 id 的旧副本：<id>.py 和 <id>/ 同时存在时，两份都不会被加载
Remove-Item (Join-Path $extensions "llm_balance.py") -ErrorAction SilentlyContinue

$target = Join-Path $extensions "llm_balance"
if (Test-Path $target) {
    # 旧目录可能是 junction；先用 rmdir 移除链接，避免 -Recurse 误删链接目标
    cmd /c rmdir "$target" 2>$null
    if (Test-Path $target) { Remove-Item $target -Recurse -Force }
}

Copy-Item ".\llm_balance" $target -Recurse -Force
```

如果希望修改源码后无需反复复制，可以用目录 junction（只链接当前扩展，不影响配置目录里的其它扩展）：

```powershell
New-Item -ItemType Directory "$env:APPDATA\chrys\extensions" -Force | Out-Null

$target = "$env:APPDATA\chrys\extensions\llm_balance"
if (Test-Path $target) {
    cmd /c rmdir "$target" 2>$null
    if (Test-Path $target) { Remove-Item $target -Recurse -Force }
}

cmd /c mklink /J "$target" "$PWD\llm_balance"
```

### macOS / Linux

复制方式：

```bash
extensions="$HOME/.chrys/extensions"
mkdir -p "$extensions"

# 清理同 id 的旧副本
rm -rf "$extensions/llm_balance" "$extensions/llm_balance.py"

cp -R ./llm_balance "$extensions/llm_balance"
```

或者使用符号链接：

```bash
mkdir -p "$HOME/.chrys/extensions"
rm -rf "$HOME/.chrys/extensions/llm_balance"
ln -s "$PWD/llm_balance" "$HOME/.chrys/extensions/llm_balance"
```

### 启用

1. 重启 iCode（扩展代码在进程内只导入一次，修改后也需要重启）；
2. 输入 `/agents tools`，在 **扩展（Extensions）** 下勾选要使用的扩展，然后点击 **Save**；
3. 或者在 agent profile 顶层加入：

   ```yaml
   extensions:
     - llm_balance
   ```

### 卸载

删除配置目录中对应的 `<id>.py` 或 `<id>/`，然后重启 iCode。如果使用的是 junction 或符号链接，只删除链接本身即可。

### 加载规则

- 只从配置目录或已安装包的 `chrys.extensions` entry point 加载；
- 同一个 id 同时存在 `<id>.py` 和 `<id>/` 时，两份都不会加载；
- 以 `_` 或 `.` 开头的条目、没有 `__init__.py` 的目录会被跳过；
- 扩展 ID 必须匹配 `^[a-z][a-z0-9_]{0,63}$`，且不能与内置工具类别同名（如 `shell`、`todo`、`sleep`）。

更完整的平台说明见 [iCode Python 扩展文档](https://github.com/openJiuwen-ai/iCode/blob/main/docs/zh-Hans/guides/extensions/python-extensions.md)。

## llm_balance

查询当前 DeepSeek 账户的可用余额、充值余额和赠送余额，并把结果作为工具结果展示在聊天中。

### 使用

安装并启用后，在聊天中直接说：

- “查一下我的 DeepSeek 余额”
- “用 llm_balance 查询 `deepseek-main` 这个 profile 的余额”

`llm_balance` 的参数：

| 参数 | 必填 | 说明 |
|---|---|---|
| `profile` | 否 | 模型 profile 的 id 或 name；留空时使用当前激活的 profile |

示例输出：

```text
DeepSeek balance — profile: DeepSeek V3 (active)
Available: yes
CNY  total ¥110.00  (topped up ¥100.00, granted ¥10.00)
fetched at 2026-11-22 23:25
```

### 工作方式

1. 从 `CHRYS_MODEL_PROFILE` 或 `settings.yaml` 的 `model.profile.active` 读取当前 profile；
2. 读取 `<配置目录>/models/*.yaml` 中的 profile；
3. 校验 provider 为 `deepseek-openai`，或 `base_url` 的 host 为 `api.deepseek.com` / `*.api.deepseek.com`；
4. 请求 `GET {origin}/user/balance`，使用 profile 中的 API key；
5. 将结果格式化为文本返回。

扩展不缓存余额、不保存历史账单，也不会写入 profile 或 iCode 配置。

### 限制与错误

- 目前只支持 DeepSeek，其它 provider 会直接报错；
- 请求超时为 10 秒；
- 不查询历史账单，只返回当前余额。

常见错误码：

| 错误码 | 含义 | 处理方式 |
|---|---|---|
| `no_profile` | 没有激活的 profile | 在 `/models` 中选择一个，或显式传入 `profile` |
| `profile_not_found` | 找不到指定 profile | 检查 id 或 name |
| `ambiguous_profile` | 多个 profile 同名 | 改用 profile id |
| `profile_invalid` | profile 无法读取、YAML 损坏或 `base_url` 无效 | 修复对应的 YAML 文件 |
| `unsupported_provider` | 不是 DeepSeek profile | 换用 DeepSeek profile |
| `missing_api_key` | profile 中没有 API key | 在 Settings → Models 中补充 |
| `unauthorized` | DeepSeek 拒绝了 API key | 检查 key 是否正确、是否过期 |
| `unreachable` | 网络不通、超时或代理错误 | 检查网络和 profile 的代理设置 |
| `http_error` / `bad_response` | DeepSeek 返回异常状态或无法解析的响应 | 稍后重试并查看错误详情 |

## 仓库结构

```text
icode-extensions/
├── llm_balance/          # 扩展：DeepSeek 余额查询
│   └── __init__.py       # 入口：模块级 `extension = Extension()`
├── tests/                # 离线测试（不是扩展）
│   └── test_llm_balance.py
├── LICENSE               # MIT
├── README.md
└── .gitignore
```

## 开发

### 新建扩展

1. 创建目录 `<id>/`，其中 `<id>` 满足 `^[a-z][a-z0-9_]{0,63}$`；
2. 在 `<id>/__init__.py` 中定义模块级 `extension` 和工具函数；
3. 安装到 iCode 配置目录并重启 iCode；
4. 在 `/agents tools` 中启用；
5. 在 `tests/` 中补充离线测试。

最小示例：

```python
"""What this extension does."""

from typing import Annotated

from chrys.extensions import Extension

extension = Extension()


@extension.tool(requires_approval=False)
async def hello(name: Annotated[str, "Who to greet"]) -> str:
    """Greet someone by name."""
    return f"Hello, {name}!"
```

### 开发约定

- **一个扩展一个目录**，入口为 `<id>/__init__.py`，id 即目录名；
- 辅助模块放在扩展目录内，使用相对导入，例如 `from .client import ...`；
- 只依赖 `chrys.extensions` 等公开 API，不 import iCode 内部模块；
- 扩展 ID 不能与内置工具类别同名；
- `tests/` 不要放 `__init__.py`，否则可能被 iCode 当成扩展；
- 修改扩展后必须重启 iCode；
- `requires_approval=False` 只用于只读、无副作用、风险可控的工具；
- 不记录 API key、token 等敏感信息，不把用户数据发送到无关服务；
- 优先为网络请求、文件读取和错误分支编写测试，测试应可离线运行。

### 测试

测试需要 Python 3.14+、一个已安装 iCode 的环境（提供 `chrys`），以及 `pytest`、`PyYAML`、`httpx`。

在仓库根目录执行。确保 `python` 指向已安装 iCode 的那个环境，否则先激活对应的虚拟环境。

**PowerShell**

```powershell
$env:LLM_BALANCE_EXT = (Resolve-Path .\llm_balance\__init__.py).Path
python -m pytest -q tests
```

**macOS / Linux**

```bash
export LLM_BALANCE_EXT="$PWD/llm_balance/__init__.py"
python -m pytest -q tests
```

如果使用 iCode 源码仓库的虚拟环境，可以把 `--project` 指向该仓库：

```powershell
$env:LLM_BALANCE_EXT = (Resolve-Path .\llm_balance\__init__.py).Path
uv run --project C:\path\to\iCode --no-sync python -m pytest -q tests
```

`--no-sync` 会复用 iCode 环境中已安装的包；如果该环境没有 `pytest`，请先安装测试依赖。

测试通过本地 HTTP stub 模拟 DeepSeek 接口，不访问真实网络，也不会消耗账户余额。

## 安全

扩展以**当前用户权限**运行，能读取你的配置文件、模型 profile 和 API key，也能执行你能执行的任何操作。请像对待其它 Python 包一样，只安装你信任的扩展。

本仓库的扩展遵循以下原则：

- 不记录、不打印 API key 或其它凭据；
- 不把数据发送到扩展功能之外的服务；
- `llm_balance` 只把 API key 发送到 profile 中配置的 DeepSeek 端点，默认 `https://api.deepseek.com`；
- 所有网络访问都可以从源码中直接看到，建议安装前先阅读代码。

如果你发现安全问题，请先通过 issue 描述影响范围，不要在公开内容中粘贴真实 API key。

## 贡献

欢迎提交 issue 和 PR，尤其是：

- 使用中遇到的 bug 或兼容性问题；
- 对现有扩展的改进建议；
- 新的扩展想法（建议先开 issue 说明使用场景，再提交实现）。

提交 PR 时请：

- 一个 PR 聚焦一个扩展或一个明确的问题；
- 附上对应的测试，并确保现有测试通过；
- 不提交真实 API key、个人配置或其它敏感数据；
- 保持扩展自包含，避免依赖 iCode 内部实现。

## 作者

由 [@lipengdev](https://github.com/lipengdev) 维护。

## License

本项目采用 [MIT License](LICENSE)。你可以自由使用、修改、分发和再发布，只需保留版权声明和许可证文本。
