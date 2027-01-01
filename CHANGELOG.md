# Changelog

完整历史版本请查看 [GitHub Releases](https://github.com/Pau1am/MirrorServerReforged/releases)。

## v1.0.8+fork.2 - 2027-01-01

### 新增
- `command` 支持 `{mcdreforged}` 与 `{python}` 运行时虚拟环境占位符：启动镜像服时自动解析为当前宿主 MCDR 所在虚拟环境的可执行文件（缺省回退 `<python> -m mcdreforged`），不改写磁盘配置文件，方便跨设备与不同虚拟环境共用同一份配置。
- 新增 `notify` 开服就绪提醒配置节：镜像服启动完成后除聊天栏广播外，支持可选物品栏上方 ActionBar 浮字（`notify.actionbar`）、在线玩家提示音（`notify.sound`，默认 `minecraft:entity.experience_orb.pickup`）以及可点击 `[点击转服]` 按钮（`notify.transfer_command`，如 `"/server Mirror"`）。

### 变更
- 默认 `command` 调整为 `"{mcdreforged}"`，旧配置自动补齐缺失的 `notify` 默认项。

### 验证
- 单元测试 27/27 通过（覆盖虚拟环境占位符解析与 `notify` 按钮、ActionBar、音效及非法音效过滤）。
- 沙盒真实 MCDR 2.16.3 + Minecraft Fabric 26.4.1 主服/镜像服端到端 9/9 通过（含 `{mcdreforged}` 占位符与 `notify` 实机指令执行零报错）。
- 打包产物通过 `tools/build.py` 与 `tools/check_artifact.py` 白名单及注释剥离自检。
