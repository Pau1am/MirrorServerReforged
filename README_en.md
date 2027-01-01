# MirrorServerReforged

[简体中文](README.md) | **English**

![MCDR](https://img.shields.io/badge/MCDR-%3E%3D2.15.0-blue)
![Python](https://img.shields.io/badge/Python-%3E%3D3.10-blue)
![License](https://img.shields.io/badge/License-Apache--2.0-green)

| Field | Details |
| :--- | :--- |
| Plugin ID | `mirror_server_reforged` |
| Command | `!!msr` |
| Supported & Tested Versions | Minimum MCDR `2.15.0` (static floor); tested on MCDR `2.16.3` / Python `3.14.7` / Minecraft `26.4.1` |
| License | Apache-2.0 |

## Table of Contents

- [Why This Fork Exists](#why-this-fork-exists)
- [Features](#features)
- [Installation](#installation)
- [Commands](#commands)
- [Configuration](#configuration)
- [Upstream & License](#upstream--license)

## Why This Fork Exists

This repository is a maintained fork of [EMUnion/MirrorServerReforged](https://github.com/EMUnion/MirrorServerReforged) (upstream `v1.0.8`).

Upstream pull requests [PR #18](https://github.com/EMUnion/MirrorServerReforged/pull/18) (start/stop completion notifications) and [PR #19](https://github.com/EMUnion/MirrorServerReforged/pull/19) (idle auto-shutdown) have remained unmerged. Real cross-OS deployments (sharing one MCDR directory between Windows and macOS) also hit several upstream issues: lack of cross-platform or fallback launch commands, broken relative executables on Windows, `!!msr sync` copying before `save-all` finishes or while the mirror server is running, `!!msr start` launching duplicate mirror servers, and `os.chdir()` mutating the host MCDR process working directory.

This fork keeps configuration compatibility with upstream while maintaining these features, fixes, and ready-to-use `.mcdr` builds.

## Features

- **Safe World Sync**: On a running main server, `!!msr sync` runs `save-off` and `save-all flush`, waits for `Saved the game` before atomic copy-and-swap, and refuses to sync while the mirror server is running.
- **Start & Stop Notifications**: `!!msr start` probes Minecraft Server List Ping and RCON until ready, then broadcasts to both in-game chat and the MCDR console with optional clickable `[点击转服]` button (`notify.transfer_command`), actionbar text (`notify.actionbar`), and sound cue (`notify.sound`); `!!msr stop` waits until the mirror process or RCON closes before replying.
- **Cross-Platform, Auto-Venv & Fallback Launch Commands**: `command` accepts a string, an ordered fallback list, or a platform map (`win32`/`windows`, `darwin`/`macos`, `linux`, `default`). Supports runtime `{mcdreforged}` and `{python}` placeholders that resolve to the active host MCDR virtual environment without mutating config files on disk. Failed commands fall back automatically, and relative Windows executables resolve against `Mirror/` without calling `os.chdir()`.
- **Idle Auto-Shutdown**: Optional `idle_shutdown` monitors online player count with coarse-to-fine intervals, broadcasts an advance warning and per-second countdown, and cancels with a dual-server broadcast if a player joins during the countdown.
- **Live Status & Concurrency Guards**: Implements `!!msr status`, guards `start`/`stop`/`sync` against concurrent calls, and preserves the previous config if `!!msr reload` encounters invalid JSON.

## Installation

1. Install the Python dependency in your MCDR environment:
   ```bash
   pip install "javaproperties>=0.8.2"
   ```
2. Download `MirrorServerReforged-v*.mcdr` from [Releases](https://github.com/Pau1am/MirrorServerReforged/releases) and place it in `plugins/`.
3. Reload plugins in the MCDR console:
   ```
   !!MCDR reload plugin
   ```
   Or reload this plugin only:
   ```
   !!MCDR plugin reload mirror_server_reforged
   ```
4. Edit `config/MirrorServerReforged.json` and run `!!msr reload`.

## Commands

| Command | Description |
| :--- | :--- |
| `!!msr` / `!!msr help` | Show help message |
| `!!msr sync` | Sync main worlds to the mirror server (requires mirror stopped) |
| `!!msr start` | Start the mirror server and broadcast once ready |
| `!!msr stop` | Stop the mirror server via RCON and reply once fully exited |
| `!!msr status` | Query current mirror server state and online player count |
| `!!msr reload` | Reload `config/MirrorServerReforged.json` (keeps old config on error) |
| `!!msr init` | Initialize MCDR structure inside `Mirror/` (MCDR mode only) |

## Configuration

Default path: `config/MirrorServerReforged.json`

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
<summary>Configuration Reference</summary>

| Option | Default | Description |
| :--- | :--- | :--- |
| `world` | `["world"]` | World directories to sync |
| `command` | `"{mcdreforged}"` | String, fallback list, or platform map (`win32`/`windows`/`win`, `darwin`/`macos`/`mac`/`osx`, `linux`, `default`/`*`); supports `{mcdreforged}` and `{python}` runtime placeholders resolved to the active MCDR virtual environment |
| `rcon.enable` | `false` | Enable RCON (required for `!!msr stop` and `idle_shutdown`) |
| `rcon.host` | `"localhost"` | Mirror server RCON host |
| `rcon.port` | `25575` | Mirror server RCON port |
| `rcon.password` | `"password"` | Mirror server RCON password |
| `source` | `"./server"` | Main server directory |
| `target` | `"./Mirror/server"` | Mirror server directory |
| `check.start_timeout` | `300` | Maximum wait for startup readiness (seconds) |
| `check.start_interval` | `2` | Startup probe interval (seconds) |
| `check.start_exit_grace` | `90` | Grace window after a handoff launcher exits without signs of life (seconds) |
| `check.stop_timeout` | `120` | Maximum wait for shutdown completion (seconds) |
| `check.stop_interval` | `1` | Shutdown probe interval (seconds) |
| `check.save_timeout` | `30` | Maximum wait for `save-all flush` before copying worlds (seconds) |
| `check.log_active_window` | `15` | Recent log write window considered alive (seconds) |
| `notify.sound` | `"minecraft:entity.experience_orb.pickup"` | Sound ID played to online players when mirror is ready (empty `""` disables sound) |
| `notify.actionbar` | `true` | Show an actionbar alert above the hotbar when mirror is ready |
| `notify.transfer_command` | `""` | Command triggered by the clickable transfer button in chat (e.g. `"/server Mirror"`; empty hides button) |
| `idle_shutdown.enable` | `false` | Enable automatic shutdown when mirror stays empty |
| `idle_shutdown.idle_timeout` | `1800` | Empty duration before shutdown (seconds) |
| `idle_shutdown.notice_advance` | `300` | Advance warning before shutdown (seconds; `0` disables) |
| `idle_shutdown.countdown` | `10` | Per-second countdown duration (seconds) |
| `idle_shutdown.check_interval` | `300` | Coarse check interval while far from shutdown (seconds) |
| `idle_shutdown.near_check_interval` | `10` | Fine check interval after advance warning (seconds) |

</details>

## Upstream & License

- Upstream project & original author: [EMUnion/MirrorServerReforged](https://github.com/EMUnion/MirrorServerReforged) (GamerNoTitle)
- License: [Apache-2.0](LICENSE)
