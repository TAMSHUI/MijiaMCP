# 米家 MCP Server

中文文档 | [English](README_EN.md)

一个基于 `mijiaAPI 3.x` 的产品化米家 MCP 服务。它不再要求客户端先理解 `did`、`siid/piid/aiid` 这些协议细节，而是优先面向“家庭、房间、设备名、场景名”提供更自然的查询和控制能力。

**公网 HTTP MCP（独立部署）：** 见 [REMOTE.md](REMOTE.md) 与 [docs/deploy-remote.md](docs/deploy-remote.md)。客户端 URL：`https://mcp.matrixfly.org/MijiaMCP`（与 M365 共用 `mcp.matrixfly.org`，Tunnel 按路径转到 `127.0.0.1:3001/MijiaMCP`）。`remote/` 包含 broker 与 HTTP 两进程，无需 PersonalHub 网关聚合。

## 本机部署与后续开发

后续开发目录是 `/Users/SHUAI/Projects/personal-hub/mijia`，当前运行副本仍为 `/Users/SHUAI/Services/mcp/mijia/app`；两者是独立 Git 副本，开发改动不会自动发布。旧 `/Users/SHUAI/.local/share/miot-mcp` 仍保留作回退源，不再继续开发。Git 历史和已有未提交改动随开发副本保留；共享 Homebrew Python 不复制，`.venv` 在开发目录重新建立，不能直接搬旧虚拟环境。

```bash
cd /Users/SHUAI/Projects/personal-hub/mijia
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock.txt
.venv/bin/python -m pip install -r requirements.txt -c requirements.lock.txt
.venv/bin/python -m pip check
.venv/bin/python -m unittest discover -s tests -p test_deployment_paths.py
```

`requirements.lock.txt` 记录迁移时的全部已部署依赖版本（包括 `mcp 1.30.0` 和 `mijiaAPI 5.0.0`），不在迁移中升级依赖。依赖升级应作为独立变更验证。

运行布局：`app/` 为运行源码和 `.venv`；`data/` 为 `auth_data.json`、备份及 QR 登录文件；`cache/` 为设备规格 JSON；`logs/run.log` 为运行日志。没有额外文件配置需求时不虚设 `config/`，客户端连接配置仍归 Hermes/Copilot。开发和测试不复制或操作这些认证数据；运行中的 broker 不允许并行启动真实米家直连实例。发布前先审查差异、准备回退、排空操作并取得本次重连批准。

**当前本机客户端使用共享 bridge，不直接启动本应用。** 米家 broker 及公网网关的用户级 launchd 服务已经运行；broker 运行时，不得再启动下方的独立直连入口。

**broker 新连接修复：**此前初始化曾返回 503；隔离测试复现未关闭会话占满上限，但未直接观测当时的生产会话数量。经用户批准重启修复后的 broker，新连接 initialize、工具列表和 `ping` 成功，当前 Copilot 会话的本机米家 `ping` 也成功。用户随后新增公网 `personal-hub-remote`，当前会话经该公网连接发现两组工具并成功调用米家 `ping`；原本机 bridge 保留，没有控制设备。重启后的 Claude 公网调用尚未重验。详见网关 README。

| 客户端字段 | 当前值 |
|---|---|
| command | `/Users/SHUAI/Services/mcp/gateway/app/.venv/bin/python` |
| args | `["-m", "mcp_gateway.mijia_stdio_bridge", "/Users/SHUAI/Services/mcp/mijia/run/broker.sock"]` |
| cwd（支持时） | `/Users/SHUAI/Services/mcp/gateway/app` |
| env | 原有客户端字段保留；broker 自己的启动配置持有下列目录及 QR/日志开关 |

```bash
export MIJIA_DATA_DIR=/Users/SHUAI/Services/mcp/mijia/data
export MIJIA_CACHE_DIR=/Users/SHUAI/Services/mcp/mijia/cache
export MIJIA_LOG_DIR=/Users/SHUAI/Services/mcp/mijia/logs
```

2026-11-08 的本机迁移已在旧米家实例排空后同步最新认证、缓存和日志；目录权限为 `0700`，认证/QR/日志文件为 `0600`。未设置目录变量时仍使用 `~/.miot-mcp`，显式传给认证/日志组件的目录参数优先。不能把旧认证快照覆盖当前状态，也不能让两套活动实例分别写登录状态。

依赖中的设备构造函数原本固定把规格缓存写到认证文件旁；适配层统一转接它的规格查询到 `MIJIA_CACHE_DIR`，不修改已安装第三方包，也不改变设备操作。服务器、直接脚本与握手测试入口共用同一组目录变量。

**回退：** 先停止网关、客户端 bridge 和 broker，禁用 broker 的自动启动并确认其已退出，再通过对应客户端原有配置入口恢复此 MCP 的备份 command/args/cwd/env；不删除 writer 锁、不重启整个客户端。优先使用当前的米家 `data/` 和 `cache/`；若确需迁回旧状态目录，先排空实例并核对最新认证和缓存，不能让两份活动状态分叉。旧源码、`.venv` 和状态保留。具体顺序见网关 README，磁盘配置更新不代表运行中客户端已实际切换。

**2026-11-08 部署记录：Hermes、Copilot 均已实际切换到新部署。** 新虚拟环境的全部 45 个依赖版本与旧部署一致，`pip check`、4 个路径测试和 Python 编译通过；STDIO initialize、26 个原生工具、登录状态、ping 和不刷新 token 的云端只读检查通过。Hermes、Copilot 的旧米家实例全部排空后已最终同步认证、QR、规格缓存和历史日志。Hermes 已通过正规配置 CLI 和公开 MCP reload 启用新入口；实际子进程的 cwd 和三个目录变量均为新位置，原网关未重启。公开连接测试列出 26 个原生工具，活动注册表为 30 项（另外 4 项是 Hermes 的资源/提示辅助工具），状态为 connected，无需重新授权；原 QR/日志开关未改变。

当时 Copilot 的配置由用户通过官方 `Customize > Installed` UI 保存并启用；首次启动失败是路径字符混淆，纠正后启动成功。当时检查确认活动米家进程均使用新脚本和三个新目录变量；现已按下方记录切换到共享 bridge。真实 Copilot `get_service_status`、`ping` 调用通过，已有登录保留，认证、日志和 QR 路径均正确。Copilot 未提供 cwd 字段时，进程继承各会话工作目录。状态中的 `connected=false` 表示按需云适配器尚未连接，不是 MCP 握手失败；不能据此要求重新扫码，已有登录和非刷新云健康已验证。原开发会话已同步新权威路径。

正规 computer-use 工具曾拒绝访问 GitHub Copilot，因此未绕过应用策略或写未知 writer 锁，最终由用户完成官方 UI 操作。备份分别位于 `~/.hermes/backups/mcp-migration-20261108-before-switch.yaml` 和 `~/.copilot/backups/mcp-migration-20261108-before-switch.json`；回退只恢复此 MCP 字段。

迁移时发现已打开的 Hermes 连接器界面会把缓存旧字段写回：界面旧缓存仍需通过官方界面重新读取，未宣称已自动刷新。外部配置更新后，不要保存旧编辑器或点击旧开关，必须先确认界面已读到新字段。迁移验收已通过公开服务器状态、客户端连接测试、实际进程路径和 Copilot 只读工具调用共同确认，不能仅凭界面的旧 Off 状态判断服务停用。以后仅在上方 `Projects/personal-hub/mijia` 继续开发；旧目录保留回退，不再同步旧认证快照覆盖正在工作的新状态。

**2026-11-10 共享 broker 与远程网关记录：** Hermes 和 Copilot 已切到上面的 bridge，活动进程不再直连本应用；Hermes 运行时缓存报告已连接，但尚未在实际 Hermes 会话内调用米家工具。用户报告已在 Copilot 新会话及 Claude 更名后的 `personal-hub` 远程连接器成功调用只读 `ping`。本机已有登录和只读家庭、设备、场景检查成功。远程 Claude 与本机客户端共享同一个米家适配器；broker 运行期间不能再启动直连实例。启动字段、权限边界和回退步骤见网关 README。

## 这版解决什么问题

- 面向 AI 客户端：优先暴露稳定、清晰的产品级工具，而不是底层协议字段
- 面向真实家庭场景：先看家庭与房间，再定位设备，再执行控制
- 面向 MCP 标准：工具返回结构化结果，服务状态和登录状态可直接被客户端消费
- 面向扩展：标准能力 schema、profile 驱动控制、资源模型可以继续演进

## 当前能力

### 服务与登录
- `get_service_status`
- `prepare_login`
- `reconnect_service`
- `clear_saved_login`
- `refresh_devices`
- `get_tool_catalog`
- `ping`

### 家庭与设备
- `get_home_overview`
- `list_homes`
- `list_devices`
- `get_device`
- `get_device_status`
- `get_device_capabilities`

### 设备控制
- `control_by_intent`
- `control_device`
- `turn_on_device`
- `turn_off_device`
- `set_brightness`
- `set_color_temperature`
- `set_target_temperature`
- `set_hvac_mode`
- `set_fan_speed`
- `set_cover_position`

### 场景与耗材
- `list_scenes`
- `execute_scene`
- `get_consumable_items`

### MCP 资源
- `mijia://service`
- `mijia://homes`
- `mijia://devices`
- `mijia://scenes`
- `mijia://capabilities`
- `mijia://tooling`

## 安装

建议使用 Python `3.10+`。

```bash
poetry install
```

如果你不用 Poetry：

```bash
pip install -r requirements.txt
```

## 启动

以下是独立运行方式；在本机共享 broker 仍运行时不能执行，须先按网关 README 安全停用共享服务并排空 bridge。

```bash
poetry run python mcp_server/mcp_server.py
```

测试握手：

```bash
poetry run python mcp_server/mcp_test.py
```

## 登录方式

`mijiaAPI 3.x` 已移除账号密码登录，只支持二维码登录。

以下二维码流程适用于独立部署。本机共享 broker 常规连接只使用已有登录，不会自动清除登录或打开二维码；`force_reauth=true` 会清除已有登录并启动新登录，必须由用户明确决定。远程网关不暴露登录管理工具。首次需要登录时，独立服务会：

- 生成浏览器页：`<MIJIA_DATA_DIR>/qr.html`
- 同时生成二维码图片：`<MIJIA_DATA_DIR>/qr.png`
- 默认优先用系统浏览器打开 `qr.html`
- 只有浏览器打不开时，才回退到图片查看器或终端二维码

认证信息会保存到：

```text
/Users/SHUAI/Services/mcp/mijia/data/auth_data.json
```

上述为本机目标配置。未设置 `MIJIA_DATA_DIR` 时，认证和 QR 文件仍在旧兼容默认目录 `~/.miot-mcp`。

### 推荐登录主路径

1. 调用 `prepare_login`
2. 调用 `get_service_status`
3. 读取 `service.qr.page_path` 或 `service.qr.image_path`
4. 完成扫码后调用 `reconnect_service` 或直接 `refresh_devices`

### 登录相关状态

`get_service_status` 和 `mijia://service` 都会返回结构化登录状态，重点字段包括：

- `service.connected`
- `service.has_saved_login`
- `service.qr.open_mode`
- `service.qr.page_path`
- `service.qr.image_path`
- `service.qr.login_url`
- `assistant_summary`
- `next_steps.should_scan_qr`

## 环境变量

```bash
export MIJIA_ENABLE_QR="true"
export MIJIA_QR_OPEN_MODE="browser"
export MIJIA_LOG_LEVEL="INFO"
```

说明：

- `MIJIA_ENABLE_QR`：是否启用二维码登录，默认 `true`
- `MIJIA_QR_OPEN_MODE`：高级配置，支持 `browser` / `viewer` / `none`，默认 `browser`
- `MIJIA_LOG_LEVEL`：日志级别，支持 `DEBUG` / `INFO` / `WARNING` / `ERROR`

## MCP 客户端配置示例

以下示例仅适用于没有运行共享 broker 的独立部署；本机当前应使用上面的 bridge 配置。独立部署推荐直接使用虚拟环境里的 Python，而不是 `poetry run`。

```json
{
  "mcpServers": {
    "mijia": {
      "command": "/path/to/venv/bin/python",
      "args": [
        "/path/to/miot-mcp/mcp_server/mcp_server.py"
      ],
      "env": {
        "MIJIA_ENABLE_QR": "true",
        "MIJIA_QR_OPEN_MODE": "browser",
        "MIJIA_LOG_LEVEL": "INFO"
      }
    }
  }
}
```

## 推荐调用路径

对于大多数 AI 客户端，建议优先这样使用：

1. `prepare_login`
2. `get_service_status`
3. `refresh_devices`
4. `get_home_overview`
5. `get_device_status`
6. `control_by_intent`
7. `list_scenes`
8. `execute_scene`

如果客户端需要更稳定、更显式的路由，再补充：

1. `list_homes`
2. `list_devices`
3. `get_device`
4. `get_device_capabilities`
5. `control_device`

## 常用工具说明

### `prepare_login`

主动准备二维码登录。默认优先复用已有二维码页；如果需要重新走一轮扫码，可以传 `force_reauth=true`。

### `get_service_status`

返回服务连接状态、认证文件路径、日志路径、二维码页路径、下一步建议。

### `get_home_overview`

按家庭和房间输出设备总览，适合客户端先理解家庭结构。

### `get_device_status`

查看单个设备当前状态、可用操作和推荐下一步。

### `get_device_capabilities`

返回标准能力 schema 和 profile 驱动控制项，适合需要稳定路由的客户端。

### `control_by_intent`

自然语言式控制入口。适合大多数日常使用场景，例如“把卧室台灯亮度调到 30%”。

### `control_device`

统一结构化控制入口。适合客户端已经知道目标操作和参数时使用。

## 使用示例

### 查看服务状态

```json
{
  "name": "get_service_status",
  "arguments": {}
}
```

### 主动准备登录

```json
{
  "name": "prepare_login",
  "arguments": {
    "reopen_qr": true
  }
}
```

### 刷新设备与房间映射

```json
{
  "name": "refresh_devices",
  "arguments": {}
}
```

### 查看家庭总览

```json
{
  "name": "get_home_overview",
  "arguments": {}
}
```

### 查看单个设备状态

```json
{
  "name": "get_device_status",
  "arguments": {
    "device_name": "吸顶灯",
    "room": "客厅"
  }
}
```

### 查看能力 schema

```json
{
  "name": "get_device_capabilities",
  "arguments": {
    "device_name": "台灯",
    "room": "卧室"
  }
}
```

### 自然语言控制

```json
{
  "name": "control_by_intent",
  "arguments": {
    "query": "把卧室台灯亮度调到30%"
  }
}
```

### 结构化控制

```json
{
  "name": "control_device",
  "arguments": {
    "operation": "set_color_temperature",
    "device_name": "台灯",
    "room": "卧室",
    "value": 4000
  }
}
```

### 执行场景

```json
{
  "name": "execute_scene",
  "arguments": {
    "scene_name": "回家模式"
  }
}
```

## 当前边界

这版 MCP 重点覆盖的是最常见的家庭控制路径：

- 家庭与房间浏览
- 设备定位
- 通用能力控制
- 标准化能力 schema 暴露
- 场景执行
- 耗材查询

已重点覆盖的典型能力包括：

- 开关
- 亮度
- 色温
- 目标温度
- 模式
- 风速
- 开合位置

更底层、更强定制的能力仍然可以继续往 `control_device` 扩展，但不再作为默认使用方式对外暴露。

## 代码结构

当前服务内部主要有三层：

- `adapter/`
  负责与 `mijiaAPI` 交互、登录、设备发现和二维码登录体验
- `mcp_server/core/`
  负责结果封装、能力计算、意图路由、标准化
- `mcp_server/device_definitions/` 与 `mcp_server/device_resources/`
  负责标准能力定义、意图定义和产品化资源模型

当前能力和路由不依赖插件自动发现，而是显式导入定义表。这样更清晰，也更适合 AI 客户端稳定调用。
