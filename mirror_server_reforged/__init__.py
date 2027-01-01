import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from enum import Enum, auto

from mcdreforged.api.command import Literal
from mcdreforged.api.decorator import new_thread
from mcdreforged.api.rcon import RconConnection
from mcdreforged.api.rtext import RAction, RColor, RText, RTextList
from mcdreforged.mcdr_server import ServerInterface

from .utils import (
    ExpandLaunchPlaceholders,
    FindServerProperties,
    GetLogDirectories,
    GetNewestLogMtime,
    GetOnlinePlayerCount,
    HasMcdrCommand,
    IsMinecraftServerReady,
    IsTcpPortOpen,
    ReadServerProperties,
    ResetServerProtocolVersion,
    ResolveLaunchCommands,
    ResolveWindowsCommand,
    ToAbsolutePath,
)

platform = sys.platform
MCDR_Command = "{mcdreforged}"

PLUGIN_VERSION = "1.0.8+fork.2"

DEFAULT_RCON_OPTIONS = {
    "enable": False,
    "host": "localhost",
    "port": 25575,
    "password": "password",
}

DEFAULT_NOTIFY_OPTIONS = {
    "sound": "minecraft:entity.experience_orb.pickup",
    "actionbar": True,
    "transfer_command": "",
}

SOUND_ID_PATTERN = re.compile(r"^[a-z0-9_.-]+(?::[a-z0-9_./-]+)?$")

DEFAULT_CHECK_OPTIONS = {
    "start_timeout": 300,
    "start_interval": 2,
    "start_exit_grace": 90,
    "stop_timeout": 120,
    "stop_interval": 1,
    "save_timeout": 30,
    "log_active_window": 15,
}

DEFAULT_IDLE_OPTIONS = {
    "enable": False,
    "idle_timeout": 1800,
    "notice_advance": 300,
    "countdown": 10,
    "check_interval": 300,
    "near_check_interval": 10,
}


def BuildDefaultConfig():
    return {
        "world": ["world"],
        "command": MCDR_Command,
        "rcon": dict(DEFAULT_RCON_OPTIONS),
        "source": "./server",
        "target": "./Mirror/server",
        "check": dict(DEFAULT_CHECK_OPTIONS),
        "notify": dict(DEFAULT_NOTIFY_OPTIONS),
        "idle_shutdown": dict(DEFAULT_IDLE_OPTIONS),
    }


config = BuildDefaultConfig()


def BuildHelpMessage(version=PLUGIN_VERSION):
    return """{:=^50}
§b!!msr help §r- §6显示帮助信息
§b!!msr sync §r- §6同步服务器地图至镜像
§b!!msr reload §r- §6重载配置文件
§b!!msr start §r- §6启动镜像服务器
§b!!msr stop §r- §6关闭镜像服务器（需要开启Rcon）
§b!!msr status §r- §6查看镜像服务器状态
§b!!msr init §r- §6初始化镜像服务器（仅MCDR类服务器可用）
{:=^50}""".format(
        " §b[MirrorServerReforged] 帮助信息 §r",
        " §b[MirrorServerReforged] Version: {} §r".format(version),
    )


help_msg = BuildHelpMessage()

MCDR = False
MirrorProcess = None
path = os.getcwd()

state_lock = threading.Lock()
syncFlag = False
starting = False
stopping = False

sync_save_event = threading.Event()
sync_waiting_save = False

idle_stop_event = threading.Event()
idle_wake_event = threading.Event()

LAUNCH_FALLBACK_PROBE = 0.5
LAUNCH_FALLBACK_POLL = 0.05


class MirrorStartResult(Enum):
    READY = auto()
    EXITED = auto()
    TIMEOUT = auto()
    UNKNOWN = auto()


class MirrorStopResult(Enum):
    STOPPED = auto()
    RCON_FAILED = auto()
    SEND_FAILED = auto()
    TIMEOUT = auto()


def CheckOption(name):
    return config.get("check", {}).get(name, DEFAULT_CHECK_OPTIONS[name])


def NotifyOption(name):
    return config.get("notify", {}).get(name, DEFAULT_NOTIFY_OPTIONS[name])


def IdleOption(name):
    return config.get("idle_shutdown", {}).get(name, DEFAULT_IDLE_OPTIONS[name])


def _WaitInterruptible(seconds, stop_event=None):
    """Sleep for `seconds`, returning True early if `stop_event` is set."""
    if stop_event is not None:
        return stop_event.wait(seconds)
    time.sleep(seconds)
    return False


def FormatDuration(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return "{}秒".format(seconds)
    if seconds % 60 == 0:
        return "{}分钟".format(seconds // 60)
    return "{}分{}秒".format(seconds // 60, seconds % 60)


def GetMirrorDir():
    return os.path.join(path, "Mirror")


def GetConfigPath():
    return os.path.join(path, "config", "MirrorServerReforged.json")


def GetPluginServer():
    return ServerInterface.get_instance().as_plugin_server_interface()


def LogInfo(message, server=None):
    if server is not None:
        server.logger.info(message)
    else:
        print(message)


def RefreshMcdrMode():
    global MCDR
    MCDR = (
        os.path.exists(os.path.join(GetMirrorDir(), "MCDReforged.py"))
        or HasMcdrCommand(config.get("command"))
    )


def InitializeOnFirstRun(server=None):
    RefreshMcdrMode()
    if os.path.exists(GetMirrorDir()):
        return
    LogInfo("看起来你是第一次运行本插件？正在为您进行首次运行的初始化……", server)
    os.makedirs(GetMirrorDir(), exist_ok=True)
    if MCDR:
        LogInfo("检测到MCDR，将按照MCDR的目录结构创建镜像文件夹", server)
        os.makedirs(os.path.join(GetMirrorDir(), "server"), exist_ok=True)
        subprocess.run(
            [sys.executable, "-m", "mcdreforged", "init"],
            cwd=GetMirrorDir(),
            check=False,
        )
        os.makedirs(os.path.join(GetMirrorDir(), "server", "world"), exist_ok=True)
    else:
        LogInfo("未检测到MCDR，将按照普通服务器的目录结构创建镜像文件夹", server)
        for world in config["world"]:
            os.makedirs(os.path.join(GetMirrorDir(), world), exist_ok=True)
    LogInfo("初始化完成！", server)


def CreateConfig(server=None):
    LogInfo("正在写入配置文件……", server)
    os.makedirs(os.path.dirname(GetConfigPath()), exist_ok=True)
    with open(GetConfigPath(), "w", encoding="utf-8") as f:
        f.write(json.dumps(config, indent=2, ensure_ascii=False))


def _MergeSectionDefaults(target_cfg, key, defaults):
    changed = False
    if not isinstance(target_cfg.get(key), dict):
        target_cfg[key] = {}
        changed = True
    section = target_cfg[key]
    for name, value in defaults.items():
        if name not in section:
            section[name] = value
            changed = True
    return changed


def LoadConfig(server=None):
    LogInfo("正在加载配置文件……", server)
    global config
    with open(GetConfigPath(), "r", encoding="utf-8") as f:
        loaded = json.load(f)
    if not isinstance(loaded, dict):
        raise ValueError("配置文件根节点必须是 JSON 对象")
    changed = False
    if not isinstance(loaded.get("world"), list):
        loaded["world"] = ["world"]
        changed = True
    if "command" not in loaded:
        loaded["command"] = MCDR_Command
        changed = True
    if "source" not in loaded:
        loaded["source"] = "./server"
        changed = True
    if "target" not in loaded:
        loaded["target"] = "./Mirror/server"
        changed = True
    changed = _MergeSectionDefaults(loaded, "rcon", DEFAULT_RCON_OPTIONS) or changed
    changed = _MergeSectionDefaults(loaded, "check", DEFAULT_CHECK_OPTIONS) or changed
    changed = _MergeSectionDefaults(loaded, "notify", DEFAULT_NOTIFY_OPTIONS) or changed
    changed = _MergeSectionDefaults(loaded, "idle_shutdown", DEFAULT_IDLE_OPTIONS) or changed
    config = loaded
    if changed:
        CreateConfig(server)


def Broadcast(server, message, color=RColor.gold):
    """Broadcast to both in-game players and the MCDR console/log."""
    server.broadcast(
        RTextList(RText("[MirrorServerReforged] ", RColor.aqua), RText(message, color))
    )


def BuildMirrorReadyMessage():
    """Build the mirror-ready chat broadcast with an optional clickable transfer button."""
    message = RTextList(
        RText("[MirrorServerReforged] ", RColor.aqua),
        RText("镜像服已启动完成，现在可以转服了！", RColor.gold),
    )
    transfer = NotifyOption("transfer_command")
    transfer_cmd = transfer.strip() if isinstance(transfer, str) else ""
    if transfer_cmd:
        if not transfer_cmd.startswith("/"):
            transfer_cmd = "/" + transfer_cmd
        message.append(
            " ",
            RText("[点击转服]", RColor.green)
            .h("点击执行 {}".format(transfer_cmd))
            .c(RAction.run_command, transfer_cmd),
        )
    return message


def SendMirrorReadyNotice(server):
    """Notify players that the mirror server is ready via chat, optional actionbar, and sound."""
    server.broadcast(BuildMirrorReadyMessage())
    if not server.is_server_running():
        return
    if NotifyOption("actionbar"):
        actionbar = RTextList(
            RText("[MirrorServerReforged] ", RColor.aqua),
            RText("镜像服已启动完成，现在可以转服了！", RColor.gold),
        )
        server.execute(
            "execute if entity @a run title @a actionbar {}".format(
                actionbar.to_json_str()
            )
        )
    sound = NotifyOption("sound")
    sound_id = sound.strip() if isinstance(sound, str) else ""
    if sound_id:
        if SOUND_ID_PATTERN.match(sound_id):
            server.execute(
                "execute as @a at @s run playsound {} master @s ~ ~ ~ 1 1".format(
                    sound_id
                )
            )
        else:
            server.logger.warning(
                "忽略无效的提示音配置 notify.sound: {}".format(sound_id)
            )


def MirrorBroadcast(server, message, color=RColor.gold):
    """Broadcast the same notice to the mirror server through Rcon."""
    rcon_config = config["rcon"]
    if not rcon_config["enable"]:
        return
    tellraw = RTextList(
        RText("[MirrorServerReforged] ", RColor.aqua), RText(message, color)
    )
    conn = RconConnection(
        rcon_config["host"], rcon_config["port"], rcon_config["password"]
    )
    try:
        if not conn.connect():
            server.logger.warning("无法向镜像服广播消息！原因为：无法连接镜像服的Rcon")
            return
        conn.send_command(
            "tellraw @a {}".format(tellraw.to_json_str()), max_retry_time=3
        )
    except Exception as e:
        server.logger.warning("无法向镜像服广播消息！原因为：{}".format(e))
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass


def CopyWorld(source_root, target_root, world):
    """Copy a world into place without deleting the last good mirror first."""
    source = os.path.abspath(os.path.join(source_root, world))
    target = os.path.abspath(os.path.join(target_root, world))
    if not os.path.isdir(source):
        raise FileNotFoundError("源世界目录不存在: {}".format(source))
    try:
        common_path = os.path.commonpath((source, target))
    except ValueError:
        common_path = None
    if source == target or common_path in (source, target):
        raise ValueError("镜像目录与源世界目录不能互相包含")

    target_parent = os.path.dirname(target)
    os.makedirs(target_parent, exist_ok=True)
    temporary_root = tempfile.mkdtemp(
        prefix=".{}-msr-sync-".format(os.path.basename(target)), dir=target_parent
    )
    staged = os.path.join(temporary_root, "new")
    previous = os.path.join(temporary_root, "previous")
    moved_previous = False
    try:
        shutil.copytree(source, staged, ignore=shutil.ignore_patterns("session.lock"))
        if os.path.exists(target):
            os.replace(target, previous)
            moved_previous = True
        try:
            os.replace(staged, target)
        except Exception:
            if moved_previous and not os.path.exists(target):
                os.replace(previous, target)
            raise
    finally:
        shutil.rmtree(temporary_root, ignore_errors=True)


def FlushMainWorldSave(server):
    """Turn off autosave and wait for `save-all flush` to finish on a running server."""
    global sync_waiting_save
    if not server.is_server_running():
        return False
    sync_save_event.clear()
    sync_waiting_save = True
    try:
        server.execute("save-off")
        server.execute("save-all flush")
        timeout = CheckOption("save_timeout")
        if not sync_save_event.wait(timeout):
            server.logger.warning(
                "等待主服 save-all 落盘超时（{}秒），继续执行地图同步".format(timeout)
            )
    finally:
        sync_waiting_save = False
    return True


@new_thread("MSR-Sync")
def ServerSync(server):
    global syncFlag
    save_disabled = False
    try:
        with state_lock:
            mirror_busy = starting or stopping
        if mirror_busy or GetRunningMirrorProcess() is not None or IsMirrorReady(timeout=0.5):
            Broadcast(
                server,
                "镜像服正在运行中，请先执行 !!msr stop 关闭镜像服后再同步！",
                RColor.red,
            )
            return
        Broadcast(server, "正在同步服务器地图……")
        start_time = datetime.datetime.now()
        save_disabled = FlushMainWorldSave(server)
        source_root = ToAbsolutePath(path, config["source"])
        target_root = ToAbsolutePath(path, config["target"])
        for world in config["world"]:
            CopyWorld(source_root, target_root, world)
        end_time = datetime.datetime.now()
        Broadcast(server, "同步完成！用时{}".format(end_time - start_time))
    except Exception as e:
        server.logger.exception("同步失败")
        Broadcast(server, "同步失败！原因：{}".format(e), RColor.red)
    finally:
        if save_disabled and server.is_server_running():
            server.execute("save-on")
        with state_lock:
            syncFlag = False


def Sync(source):
    global syncFlag
    server = source.get_server()
    with state_lock:
        if syncFlag:
            source.reply("§b[MirrorServerReforged] §d服务器正在进行同步，请不要重复提交同步任务！")
            return
        syncFlag = True
    ServerSync(server)


def GetMirrorServerDirectories():
    directories = []
    target = config.get("target")
    if target:
        directories.append(ToAbsolutePath(path, target))
    mirror_dir = GetMirrorDir()
    if os.path.normpath(mirror_dir) not in (os.path.normpath(d) for d in directories):
        directories.append(mirror_dir)
    return directories


mirror_properties = None
mirror_properties_source = None


def GetMirrorServerProperties():
    global mirror_properties, mirror_properties_source
    properties_path = FindServerProperties(GetMirrorServerDirectories())
    try:
        stamp = os.path.getmtime(properties_path) if properties_path else None
    except OSError:
        stamp = None
    source = (properties_path, stamp)
    if mirror_properties is None or mirror_properties_source != source:
        mirror_properties = ReadServerProperties(properties_path)
        mirror_properties_source = source
    return mirror_properties


def DropMirrorServerProperties():
    """Forget the cached mirror server properties, so the next read goes to the file."""
    global mirror_properties, mirror_properties_source
    mirror_properties = None
    mirror_properties_source = None
    ResetServerProtocolVersion()


def GetMirrorOnlinePlayers(timeout=2):
    """Return the mirror server's online player count, or None when it cannot be read."""
    properties = GetMirrorServerProperties()
    if properties.port is None:
        return None
    return GetOnlinePlayerCount(properties.host, properties.port, timeout=timeout)


def IsMirrorLogActive(window=None):
    if window is None:
        window = CheckOption("log_active_window")
    log_directories = GetLogDirectories(GetMirrorServerDirectories(), path)
    newest = GetNewestLogMtime(log_directories)
    return newest is not None and (time.time() - newest) <= window


def IsMirrorAlive(timeout=1):
    if IsMirrorLogActive():
        return True
    properties = GetMirrorServerProperties()
    if properties.port is not None and IsTcpPortOpen(properties.host, properties.port, timeout=timeout):
        return True
    if config["rcon"]["enable"]:
        if IsTcpPortOpen(config["rcon"]["host"], config["rcon"]["port"], timeout=timeout):
            return True
    return False


def GetMirrorReadyProbes(timeout=2):
    probes = []
    properties = GetMirrorServerProperties()
    if properties.port is not None:
        probes.append(lambda: IsMinecraftServerReady(properties.host, properties.port, timeout=timeout))
    if config["rcon"]["enable"]:
        rcon_host = config["rcon"]["host"]
        rcon_port = config["rcon"]["port"]
        probes.append(lambda: IsTcpPortOpen(rcon_host, rcon_port, timeout=timeout))
    return probes


def IsMirrorReady(timeout=1):
    return any(probe() for probe in GetMirrorReadyProbes(timeout=timeout))


def DescribeMirrorReadyProbes():
    parts = []
    properties = GetMirrorServerProperties()
    if properties.port is not None:
        parts.append("状态查询 {}:{}".format(properties.host, properties.port))
    else:
        parts.append("状态查询不可用（未读到 server-port）")
    if config["rcon"]["enable"]:
        parts.append("Rcon {}:{}".format(config["rcon"]["host"], config["rcon"]["port"]))
    else:
        parts.append("Rcon 未开启")
    return "，".join(parts)


def WaitForMirrorStart(process, timeout=None, stop_event=None):
    if timeout is None:
        timeout = CheckOption("start_timeout")
    probes = GetMirrorReadyProbes()
    if len(probes) == 0:
        return MirrorStartResult.UNKNOWN
    deadline = time.monotonic() + timeout
    exited_at = None
    last_alive_at = None
    while time.monotonic() < deadline:
        if stop_event is not None and stop_event.is_set():
            return None
        for probe in probes:
            if probe():
                return MirrorStartResult.READY
        if process is not None and process.poll() is not None:
            now = time.monotonic()
            first_check = exited_at is None
            if first_check:
                exited_at = now
            alive = IsMirrorAlive()
            exit_code = getattr(process, "returncode", None)
            if first_check and exit_code not in (0, None) and not alive:
                return MirrorStartResult.EXITED
            if alive:
                last_alive_at = now
            else:
                reference = exited_at if last_alive_at is None else max(exited_at, last_alive_at)
                if now - reference >= CheckOption("start_exit_grace"):
                    return MirrorStartResult.EXITED
        if _WaitInterruptible(CheckOption("start_interval"), stop_event):
            return None
    return MirrorStartResult.TIMEOUT


def NotifyMirrorStart(server, process, stop_event=None):
    server.logger.info("启动检测方式：{}".format(DescribeMirrorReadyProbes()))
    result = WaitForMirrorStart(process, stop_event=stop_event)
    if result is None:
        return
    if result is MirrorStartResult.READY:
        WakeIdleWatcher()
        SendMirrorReadyNotice(server)
    elif result is MirrorStartResult.EXITED:
        Broadcast(
            server,
            "镜像服启动失败！启动进程已退出，且未检测到镜像服运行，请查看镜像服控制台的报错信息。",
            RColor.red,
        )
    elif result is MirrorStartResult.TIMEOUT:
        Broadcast(
            server,
            "已启动镜像服，但等待{}秒后仍未检测到启动完成，请手动检查！（检测方式：{}）".format(
                CheckOption("start_timeout"), DescribeMirrorReadyProbes()
            ),
            RColor.red,
        )
    else:
        Broadcast(
            server,
            "无法确认镜像服是否启动完成：未找到镜像服的server.properties，且Rcon未开启！",
            RColor.red,
        )


def SpawnMirrorProcess(command, mirror_dir):
    expanded = ExpandLaunchPlaceholders(command, sys.executable, platform)
    if platform == "win32":
        resolved = ResolveWindowsCommand(expanded, mirror_dir)
        return subprocess.Popen(
            resolved,
            cwd=mirror_dir,
            creationflags=subprocess.CREATE_NEW_CONSOLE,
        )
    return subprocess.Popen(expanded, cwd=mirror_dir, shell=True)


def DidLaunchFailImmediately(process, stop_event=None):
    """Briefly probe a spawned process when fallback commands exist."""
    deadline = time.monotonic() + LAUNCH_FALLBACK_PROBE
    while time.monotonic() < deadline:
        if stop_event is not None and stop_event.is_set():
            return False
        if process.poll() is not None:
            return process.returncode != 0 and not IsMirrorAlive()
        if _WaitInterruptible(LAUNCH_FALLBACK_POLL, stop_event):
            return False
    if process.poll() is not None:
        return process.returncode != 0 and not IsMirrorAlive()
    return False


def LaunchMirrorProcess(server, stop_event=None):
    global MirrorProcess
    MirrorProcess = None
    commands = ResolveLaunchCommands(config.get("command"), platform)
    if not commands:
        Broadcast(
            server,
            "启动失败！当前系统（{}）未配置可用的启动命令。".format(platform),
            RColor.red,
        )
        return None
    mirror_dir = GetMirrorDir()
    errors = []
    for index, command in enumerate(commands):
        if stop_event is not None and stop_event.is_set():
            return None
        has_fallback = index + 1 < len(commands)
        try:
            process = SpawnMirrorProcess(command, mirror_dir)
        except OSError as e:
            errors.append((command, str(e)))
            if has_fallback:
                server.logger.warning(
                    "启动命令执行失败（{}）：{}，尝试下一条备用命令".format(command, e)
                )
            continue
        if has_fallback and DidLaunchFailImmediately(process, stop_event=stop_event):
            reason = "进程立即退出（退出码 {}）".format(process.returncode)
            errors.append((command, reason))
            server.logger.warning(
                "启动命令执行失败（{}）：{}，尝试下一条备用命令".format(command, reason)
            )
            continue
        MirrorProcess = process
        if index > 0:
            server.logger.info("已回退至第 {} 条启动命令：{}".format(index + 1, command))
        return process
    if len(errors) == 1:
        Broadcast(server, "启动失败！原因为：{}".format(errors[0][1]), RColor.red)
    else:
        for command, reason in errors:
            server.logger.warning("候选启动命令失败（{}）：{}".format(command, reason))
        Broadcast(
            server,
            "启动失败！{}条候选启动命令均执行失败，最后一次原因为：{}".format(
                len(errors), errors[-1][1]
            ),
            RColor.red,
        )
    return None


@new_thread("MSR-Main")
def ServerStart(server):
    global starting
    stop_event = idle_stop_event
    try:
        if GetRunningMirrorProcess() is not None or IsMirrorReady(timeout=0.5):
            Broadcast(server, "镜像服已在运行中，无需重复启动！", RColor.yellow)
            return
        Broadcast(server, "正在启动镜像服，这可能需要一定的时间……")
        Broadcast(server, "启动完成后，请自行利用代理端转服或直连进行转服！")
        process = LaunchMirrorProcess(server, stop_event=stop_event)
        if process is None:
            return
        NotifyMirrorStart(server, process, stop_event=stop_event)
    finally:
        with state_lock:
            starting = False


def Start(source):
    global starting
    server = source.get_server()
    with state_lock:
        if syncFlag:
            Broadcast(
                server,
                "镜像服正在进行同步，请在同步完成后再启动镜像服！",
                RColor.light_purple,
            )
            return
        if starting:
            source.reply("§b[MirrorServerReforged] §6镜像服正在启动中，请不要重复启动！")
            return
        if stopping:
            source.reply("§b[MirrorServerReforged] §6镜像服正在关闭中，请稍后再启动！")
            return
        starting = True
    ServerStart(server)


def GetRunningMirrorProcess():
    """Return the mirror server process handle, or None if it is unknown or already exited."""
    if MirrorProcess is not None and MirrorProcess.poll() is None:
        return MirrorProcess
    return None


def WaitForMirrorStop(host, port, process, timeout=None, stop_event=None):
    """Wait until the mirror server is fully stopped."""
    if timeout is None:
        timeout = CheckOption("stop_timeout")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if stop_event is not None and stop_event.is_set():
            return None
        if process is not None:
            if process.poll() is not None:
                return True
        elif not IsTcpPortOpen(host, port):
            return True
        if _WaitInterruptible(CheckOption("stop_interval"), stop_event):
            return None
    return False


def SendMirrorStop(stop_event=None):
    """Ask the mirror server to stop through Rcon, and wait until it is really gone."""
    rcon_config = config["rcon"]
    host, port = rcon_config["host"], rcon_config["port"]
    process = GetRunningMirrorProcess()
    conn = RconConnection(host, port, rcon_config["password"])
    try:
        connected = conn.connect()
    except Exception as e:
        return MirrorStopResult.RCON_FAILED, "无法连接镜像服的Rcon！原因为：{}".format(e)
    if not connected:
        return (
            MirrorStopResult.RCON_FAILED,
            "无法连接镜像服的Rcon，请检查配置文件中的Rcon信息！",
        )
    try:
        conn.send_command("stop", max_retry_time=3)
    except Exception as e:
        return MirrorStopResult.SEND_FAILED, "无法停止镜像服！原因为：{}".format(e)
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass

    timeout = CheckOption("stop_timeout")
    stopped = WaitForMirrorStop(host, port, process, timeout, stop_event=stop_event)
    if stopped is None:
        return None, None
    if stopped:
        return MirrorStopResult.STOPPED, None
    return (
        MirrorStopResult.TIMEOUT,
        "已向镜像服发送关闭指令，但等待{}秒后仍未检测到镜像服关闭，请手动检查！".format(timeout),
    )


@new_thread("MSR-Stop")
def StopMirrorServer(source):
    global stopping
    try:
        result, detail = SendMirrorStop(stop_event=idle_stop_event)
        if result is None:
            return
        if result is MirrorStopResult.STOPPED:
            source.reply("§b[MirrorServerReforged] §6镜像服已彻底关闭！")
        else:
            source.reply("§b[MirrorServerReforged] §6{}".format(detail))
    finally:
        with state_lock:
            stopping = False


def Stop(source):
    global stopping
    if not config["rcon"]["enable"]:
        source.reply("§b[MirrorServerReforged] §6无法通过Rcon停止镜像服，因为Rcon未开启！")
        return
    with state_lock:
        if stopping:
            source.reply("§b[MirrorServerReforged] §6镜像服正在关闭中，请不要重复执行！")
            return
        stopping = True
    source.reply("§b[MirrorServerReforged] §6正在向镜像服发送关闭指令……")
    StopMirrorServer(source)


@new_thread("MSR-Status")
def QueryMirrorStatus(source):
    with state_lock:
        is_syncing = syncFlag
        is_starting = starting
        is_stopping = stopping
    if is_syncing:
        source.reply("§b[MirrorServerReforged] §6状态：正在同步地图……")
        return
    if is_starting:
        source.reply("§b[MirrorServerReforged] §6状态：镜像服正在启动中……")
        return
    if is_stopping:
        source.reply("§b[MirrorServerReforged] §6状态：镜像服正在关闭中……")
        return
    players = GetMirrorOnlinePlayers(timeout=1)
    if players is not None:
        source.reply("§b[MirrorServerReforged] §a状态：运行中（当前在线 {} 人）".format(players))
        return
    if GetRunningMirrorProcess() is not None or IsMirrorReady(timeout=0.5):
        source.reply("§b[MirrorServerReforged] §e状态：运行中（未能读取在线人数，可检查 server.properties）")
        return
    source.reply("§b[MirrorServerReforged] §7状态：未运行")


def Status(source):
    QueryMirrorStatus(source)


def WakeIdleWatcher():
    idle_wake_event.set()


def IdleShutdownProblem():
    """Return why the idle shutdown cannot work, or None when it can."""
    if not config["rcon"]["enable"]:
        return "Rcon 未开启，镜像服无法被自动关闭"
    if GetMirrorServerProperties().port is None:
        return "未找到镜像服的 server.properties，无法统计镜像服的在线人数"
    return None


def GetIdleMilestones():
    """Return normalized (timeout, advance, countdown, notice_at, countdown_at)."""
    timeout = max(1, int(IdleOption("idle_timeout")))
    countdown = max(0, int(IdleOption("countdown")))
    advance = max(0, int(IdleOption("notice_advance")))
    countdown_at = max(0, timeout - countdown)
    use_notice = 0 < advance < timeout and advance > countdown
    notice_at = timeout - advance if use_notice else None
    return timeout, advance, countdown, notice_at, countdown_at


def NextIdleCheckDelay(idle_seconds, problem, noticed=False):
    """How long to wait (in second) before the next online player check."""
    if problem is not None or not IdleOption("enable"):
        return max(1, IdleOption("near_check_interval"))
    _, _, _, notice_at, countdown_at = GetIdleMilestones()
    if notice_at is not None and not noticed and idle_seconds < notice_at:
        interval = IdleOption("check_interval")
        milestone = notice_at
    else:
        if notice_at is not None and (noticed or idle_seconds >= notice_at):
            interval = IdleOption("near_check_interval")
        else:
            interval = IdleOption("check_interval")
        milestone = countdown_at
    remaining = milestone - idle_seconds
    if remaining > 0:
        interval = min(interval, remaining)
    return max(1, interval)


def AutoStopMirrorServer(server, stop_event=None):
    """Stop the idle mirror server and tell the players how it went."""
    global stopping
    with state_lock:
        if stopping:
            return
        stopping = True
    try:
        result, detail = SendMirrorStop(stop_event=stop_event)
        if result is None:
            return
        if result is MirrorStopResult.STOPPED:
            Broadcast(server, "镜像服长时间无人使用，已自动关闭！")
        else:
            server.logger.warning("自动关闭镜像服失败：{}".format(detail))
            Broadcast(server, "自动关闭镜像服失败，请手动检查！", RColor.red)
    finally:
        with state_lock:
            stopping = False


def CancelIdleShutdown(server, message, color=RColor.gold):
    """Tell both the main server and the mirror server that the countdown was called off."""
    Broadcast(server, message, color)
    MirrorBroadcast(server, message, color)


def CheckMirrorStillEmpty(server):
    """Return True while the mirror server is still empty, calling the shutdown off if not."""
    players = GetMirrorOnlinePlayers()
    if players is None:
        Broadcast(server, "无法确认镜像服的在线人数，已取消自动关闭！", RColor.red)
        return False
    if players > 0:
        CancelIdleShutdown(server, "镜像服有玩家加入，倒计时中止！")
        return False
    return True


def RunMirrorIdleShutdown(server, stop_event):
    """Count the last seconds down, then stop the mirror server."""
    countdown = max(0, int(IdleOption("countdown")))
    for remaining in range(countdown, 0, -1):
        if not CheckMirrorStillEmpty(server):
            return
        Broadcast(server, "镜像服还有{}秒关闭！".format(remaining))
        if stop_event.wait(1):
            return
    if CheckMirrorStillEmpty(server):
        AutoStopMirrorServer(server, stop_event=stop_event)


@new_thread("MSR-Idle")
def WatchMirrorIdle(server):
    stop_event = idle_stop_event
    wake_event = idle_wake_event
    empty_since = None
    noticed = False
    problem = None
    while not stop_event.is_set():
        wake_event.clear()
        now = time.monotonic()
        idle_seconds = 0

        if not IdleOption("enable"):
            problem = None
            empty_since = None
            noticed = False
        else:
            current_problem = IdleShutdownProblem()
            if current_problem != problem:
                if current_problem is not None:
                    server.logger.warning("自动关闭镜像服已启用，但{}".format(current_problem))
                problem = current_problem
            if current_problem is not None:
                empty_since = None
                noticed = False
            else:
                players = GetMirrorOnlinePlayers()
                if players is None or players > 0:
                    empty_since = None
                    noticed = False
                else:
                    if empty_since is None:
                        empty_since = now
                    idle_seconds = now - empty_since
                    _, advance, _, notice_at, countdown_at = GetIdleMilestones()
                    if notice_at is not None and not noticed and idle_seconds >= notice_at:
                        noticed = True
                        Broadcast(
                            server, "镜像服还有{}关闭！".format(FormatDuration(advance))
                        )
                    if idle_seconds >= countdown_at:
                        RunMirrorIdleShutdown(server, stop_event)
                        empty_since = None
                        noticed = False
                        idle_seconds = 0

        if wake_event.wait(NextIdleCheckDelay(idle_seconds, problem, noticed)):
            if stop_event.is_set():
                break


def Reload(source):
    source.reply("§b[MirrorServerReforged] §6正在重载配置文件……")
    try:
        ReloadConfig(source.get_server())
    except (OSError, ValueError) as e:
        source.reply("§b[MirrorServerReforged] §c重载配置失败：{}，已保留原配置！".format(e))
        return
    source.reply("§b[MirrorServerReforged] §6重载完成！")


def DisplayHelp(source):
    for line in help_msg.splitlines():
        source.reply(line)


@new_thread("MSR-Init")
def MCDRInitialize(source):
    if MCDR:
        try:
            subprocess.run(
                [sys.executable, "-m", "mcdreforged", "init"],
                cwd=GetMirrorDir(),
                check=True,
            )
            source.reply("§b[MirrorServerReforged] §6初始化已完成！")
        except Exception as e:
            source.reply("§b[MirrorServerReforged] §6初始化失败！原因为：{}".format(e))
    else:
        source.reply("§b[MirrorServerReforged] §6非MCDR类服务器，无需初始化！")


def Initialize(source):
    source.reply("§b[MirrorServerReforged] §6已启动初始化进程！")
    MCDRInitialize(source)


def ReloadConfig(server=None):
    DropMirrorServerProperties()
    if os.path.exists(GetConfigPath()):
        LoadConfig(server)
    else:
        CreateConfig(server)
    RefreshMcdrMode()
    WakeIdleWatcher()


def on_info(server, info):
    if sync_waiting_save and info.is_from_server and "Saved the game" in info.content:
        sync_save_event.set()


def on_load(server, prev):
    global help_msg, idle_stop_event, idle_wake_event
    help_msg = BuildHelpMessage(str(server.get_self_metadata().version))
    ReloadConfig(server)
    InitializeOnFirstRun(server)
    server.register_help_message("!!msr", "MirrorServerReforged 帮助")
    server.register_command(
        Literal("!!msr")
        .runs(DisplayHelp)
        .then(Literal("help").runs(DisplayHelp))
        .then(Literal("sync").runs(Sync))
        .then(Literal("reload").runs(Reload))
        .then(Literal("start").runs(Start))
        .then(Literal("stop").runs(Stop))
        .then(Literal("status").runs(Status))
        .then(Literal("init").runs(Initialize))
    )
    idle_stop_event = threading.Event()
    idle_wake_event = threading.Event()
    WatchMirrorIdle(server)


def on_unload(server):
    idle_stop_event.set()
    idle_wake_event.set()
