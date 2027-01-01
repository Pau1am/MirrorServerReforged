# MirrorServerReforged

**简体中文** | [English](README_en.md)

![MCDR](https://img.shields.io/badge/MCDR-%3E%3D2.15.0-blue)
![Python](https://img.shields.io/badge/Python-%3E%3D3.10-blue)
![License](https://img.shields.io/badge/License-Apache--2.0-green)

| 项目 | 说明 |
| :--- | :--- |
| 插件 ID | `mirror_server_reforged` |
| 命令 | `!!msr` |
| 最低版本与实测版本 | 最低要求 MCDR `2.15.0`（静态底线）；实测环境 MCDR `2.16.3` / Python `3.14.7` / Minecraft `26.4.1` |
| License | Apache-2.0 |

## 目录

- [为何维护本 Fork](#为何维护本-fork)
- [核心功能](#核心功能)
- [安装](#安装)
- [命令](#命令)
- [配置](#配置)
- [上游与许可](#上游与许可)

## 为何维护本 Fork

本仓库 Fork 自 [EMUnion/MirrorServerReforged](https://github.com/EMUnion/MirrorServerReforged)（上游 `v1.0.8`）。

此前向官方仓库提交的 [PR #18](https://github.com/EMUnion/MirrorServerReforged/pull/18)（启停完成通知）与 [PR #19](https://github.com/EMUnion/MirrorServerReforged/pull/19)（闲置自动关服）长期未被合并，且实际跨系统部署（Windows / macOS 共用同一套服务端目录）中暴露出多处上游遗留缺陷：启动命令不支持跨平台或失败回退、Windows 相对路径启动失效、`!!msr sync` 未等待 `save-all` 落盘且未拦截运行中覆盖、`!!msr start` 允许重复拉起镜像进程、以及 `os.chdir` 污染整个 MCDR 进程工作目录。

因此本 Fork 在保留上游配置兼容的前提下，持续维护这些新增功能与稳定性修复，并直接提供打包好的发布产物。

## 核心功能

- **镜像同步与安全落盘**：`!!msr sync` 在主服运行时先执行 `save-off` 与 `save-all flush`，等待服务端返回 `Saved the game` 确认落盘后再进行原子切换复制；镜像服运行中自动拒绝同步，避免覆盖或 Windows 文件锁报错。
- **启动与关闭状态通知**：`!!msr start` 通过 Minecraft Server List Ping 与 RCON 端口确认就绪后向全服与控制台广播，支持可点击 `[点击转服]` 按钮（`notify.transfer_command`）、物品栏上方 ActionBar 浮字（`notify.actionbar`）与提示音（`notify.sound`）；`!!msr stop` 确认进程退出或 RCON 断开后再回复彻底关闭。
- **跨平台分派、虚拟环境自动探测与回退启动**：`command` 支持单条字符串、候选列表及按平台（`win32`/`windows`、`darwin`/`macos`、`linux`、`default`）分派；内置 `{mcdreforged}` / `{python}` 运行时占位符，自动指向当前宿主 MCDR 所在的虚拟环境而不改写磁盘配置；前一条命令失败时自动回退下一条，Windows 下自动相对 `Mirror/` 解析相对路径，不修改 MCDR 全局工作目录。
- **闲置超时自动关闭**：开启 `idle_shutdown` 后按「远粗近密」策略监测镜像服在线人数，依次提前提醒、逐秒倒数并在关闭前二次确认；倒数期间有玩家加入时中止倒计时并向主服与镜像服双端广播。
- **实时状态查询与并发保护**：恢复并实现 `!!msr status` 实时查询同步/启停/在线人数；防止 `!!msr start`、`!!msr stop`、`!!msr sync` 并发重入，配置文件语法错误时 `!!msr reload` 自动保留旧配置。

## 安装

1. 确保 MCDR 所在 Python 环境已安装依赖：
   ```bash
   pip install "javaproperties>=0.8.2"
   ```
2. 从 [Releases](https://github.com/Pau1am/MirrorServerReforged/releases) 下载 `MirrorServerReforged-v*.mcdr` 放入主服 `plugins/` 目录。
3. 在 MCDR 控制台执行重载：
   ```
   !!MCDR reload plugin
   ```
   单插件重载请使用：
   ```
   !!MCDR plugin reload mirror_server_reforged
   ```
4. 按需编辑 `config/MirrorServerReforged.json` 后执行 `!!msr reload`。

## 命令

| 命令 | 说明 |
| :--- | :--- |
| `!!msr` / `!!msr help` | 显示帮助信息 |
| `!!msr sync` | 将主服世界同步至镜像服（需先关闭镜像服） |
| `!!msr start` | 启动镜像服并在就绪后广播通知 |
| `!!msr stop` | 通过 RCON 关闭镜像服并在彻底退出后回复 |
| `!!msr status` | 查询镜像服当前状态与在线人数 |
| `!!msr reload` | 重载 `config/MirrorServerReforged.json`（失败时保留原配置） |
| `!!msr init` | 在 `Mirror/` 下初始化 MCDR 目录结构（仅 MCDR 模式可用） |

## 配置

默认配置文件路径为 `config/MirrorServerReforged.json`：

```json
{
  "world": [
    "world"
  ],
  "command": {
    "win32": "{mcdreforged}",
    "darwin": [
      "open -a Terminal ./start_mirror.command",
      "{mcdreforged}"
    ],
    "default": "{mcdreforged}"
  },
  "rcon": {
    "enable": false,
    "host": "localhost",
    "port": 25575,
    "password": "password"
  },
  "source": "./server",
  "target": "./Mirror/server",
  "check": {
    "start_timeout": 300,
    "start_interval": 2,
    "start_exit_grace": 90,
    "stop_timeout": 120,
    "stop_interval": 1,
    "save_timeout": 30,
    "log_active_window": 15
  },
  "notify": {
    "sound": "minecraft:entity.experience_orb.pickup",
    "actionbar": true,
    "transfer_command": ""
  },
  "idle_shutdown": {
    "enable": false,
    "idle_timeout": 1800,
    "notice_advance": 300,
    "countdown": 10,
    "check_interval": 300,
    "near_check_interval": 10
  }
}
```

<details>
<summary>配置项详细说明</summary>

| 选项 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `world` | `["world"]` | 需要同步的世界目录列表 |
| `command` | `"{mcdreforged}"` | 支持单条字符串、候选列表或按系统分派对象（键支持 `win32`/`windows`/`win`、`darwin`/`macos`/`mac`/`osx`、`linux`、`default`/`*`）；支持 `{mcdreforged}` 与 `{python}` 运行时占位符，自动解析为当前宿主 MCDR 虚拟环境的可执行文件（不修改配置文件） |
| `rcon.enable` | `false` | 是否启用 RCON（`!!msr stop` 与 `idle_shutdown` 必需） |
| `rcon.host` | `"localhost"` | 镜像服 RCON 地址 |
| `rcon.port` | `25575` | 镜像服 RCON 端口 |
| `rcon.password` | `"password"` | 镜像服 RCON 密码 |
| `source` | `"./server"` | 主服服务端目录（相对或绝对路径） |
| `target` | `"./Mirror/server"` | 镜像服服务端目录（相对或绝对路径） |
| `check.start_timeout` | `300` | 启动就绪最大等待秒数 |
| `check.start_interval` | `2` | 启动探测间隔秒数 |
| `check.start_exit_grace` | `90` | 交接型启动器退出后允许无活动信号的最长宽限秒数 |
| `check.stop_timeout` | `120` | 关闭完成最大等待秒数 |
| `check.stop_interval` | `1` | 关闭探测间隔秒数 |
| `check.save_timeout` | `30` | `!!msr sync` 等待主服 `save-all flush` 完成的最大秒数 |
| `check.log_active_window` | `15` | 判定镜像服日志处于活跃写入的时间窗口（秒） |
| `notify.sound` | `"minecraft:entity.experience_orb.pickup"` | 镜像服就绪时向在线玩家播放的音效 ID（留空 `""` 关闭提示音） |
| `notify.actionbar` | `true` | 镜像服就绪时是否在物品栏上方显示 ActionBar 提示 |
| `notify.transfer_command` | `""` | 镜像服就绪广播末尾 `[点击转服]` 按钮执行的指令（如 `"/server Mirror"`；留空隐藏按钮） |
| `idle_shutdown.enable` | `false` | 是否启用闲置自动关服（需开启 RCON） |
| `idle_shutdown.idle_timeout` | `1800` | 连续无人多久后自动关服（秒） |
| `idle_shutdown.notice_advance` | `300` | 关服前多久发出提前提醒（秒，设 `0` 可关闭提前提醒） |
| `idle_shutdown.countdown` | `10` | 关服前逐秒倒数秒数 |
| `idle_shutdown.check_interval` | `300` | 远离关服时的粗查间隔（秒） |
| `idle_shutdown.near_check_interval` | `10` | 提醒后临近关服时的密查间隔（秒） |

</details>

## 上游与许可

- 原项目与原作者：[EMUnion/MirrorServerReforged](https://github.com/EMUnion/MirrorServerReforged)（GamerNoTitle）
- 许可证：沿用上游 [Apache-2.0](LICENSE)
