# Changelog

完整历史版本请查看 [GitHub Releases](https://github.com/Pau1am/MirrorServerReforged/releases)。

## v1.0.8+fork.1 - 2027-01-01

### 新增
- 支持 `command` 跨平台分派（`win32`/`windows`、`darwin`/`macos`、`linux`、`default`）与候选列表自动回退，单份配置可在 Windows 与 macOS 间直接共用。
- 实现 `!!msr status` 实时状态查询（同步中 / 启动中 / 关闭中 / 运行中与在线人数 / 未运行）。
- 包含启停完成通知（`!!msr start` 就绪广播、`!!msr stop` 彻底关闭回复）与闲置超时自动关服（远粗近密监测、提前提醒、逐秒倒数、玩家加入双端中止广播）。

### 变更
- `Broadcast` 改为调用 `server.broadcast()`，同步向游戏内与 MCDR 控制台/日志输出通知，不再在控制台静默。
- 配置文件仅在补齐缺失默认项时才回写，不再每次加载无条件覆写文件；`!!msr reload` 遇到损坏 JSON 时保留旧配置并提示错误。

### 修复
- 修复启动失败后仍继续轮询 300 秒并补发超时报错的竞态问题；移除 `os.chdir()`，改用 `cwd=Mirror/` 并自动解析 Windows 相对可执行路径，避免污染整个 MCDR 进程的工作目录。
- 修复 `!!msr start` 在镜像服已运行时重复拉起实例并误报就绪的问题；修复 `!!msr sync` 在镜像服运行时强行覆盖导致文件锁报错或存档损坏的问题；为 `start` / `stop` / `sync` 补充并发防重入锁。
- 修复 `!!msr sync` 发送 `save-all` 后未等待落盘即开始复制的竞态，改为发送 `save-all flush` 并监听 `Saved the game` 确认（支持超时兜底与关服态直接同步）。
- 修复闲置监测首次观测为空时误累加整个 `check_interval` 幽灵时长、`notice_advance <= countdown` 越界跳过倒计时、以及重载配置后需干等 300 秒才生效的问题。
- 修复插件卸载/重载时启停等待线程不退出、SLP 报文长度无上限及 `javaproperties` 遇非法 `\u` 转义抛出 `ValueError` 未捕获导致监控线程退出的问题。

### 打包与工程
- 新增白名单打包脚本 `tools/build.py` 与产物自检脚本 `tools/check_artifact.py`：发布产物仅包含元数据、依赖声明与源码，剥离打包产物内的注释与 docstring（保持行号对齐），不包含 README / CHANGELOG / docs。
- 补齐 `.gitattributes`、完整 `mcdreforged.plugin.json` 字段与中英双语 README。

### 验证
- 单元测试 22/22 通过（Python 3.14.7 + MCDR 2.16.3 + `javaproperties` 0.8.2）。
- 沙盒真实 MCDR 2.16.3 + Minecraft Fabric 26.4.1 主服/镜像服端到端 9/9 通过（基于剥离注释后的发布产物）。
- 打包产物通过 `tools/check_artifact.py` 自检与 `zipimport` 验证。
