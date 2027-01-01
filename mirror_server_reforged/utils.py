"""Utility helpers for MirrorServerReforged.

The functions here do not depend on the plugin's state: they take the values they need
as arguments, and ``__init__.py`` passes in the config.
"""
import json
import os
import shlex
import socket
import struct
import sys

import javaproperties

from mcdreforged.api.utils import Serializable


def ToAbsolutePath(base_dir, target):
    return target if os.path.isabs(target) else os.path.join(base_dir, target)


def FindServerProperties(candidate_dirs):
    for directory in candidate_dirs:
        candidate = os.path.join(directory, "server.properties")
        if os.path.isfile(candidate):
            return candidate
    return None


def GetLogDirectories(server_dirs, base_dir):
    """Return the log directories of the mirror server, derived from its server dirs.

    A parent directory is the MCDR instance wrapping the server, so its log counts too,
    unless the parent is base_dir itself, which holds the main server's logs.
    """
    directories = []
    for server_dir in server_dirs:
        candidates = [os.path.join(server_dir, "logs")]
        parent = os.path.dirname(os.path.normpath(server_dir))
        if os.path.normpath(parent) != os.path.normpath(base_dir):
            candidates.append(os.path.join(parent, "logs"))
        for candidate in candidates:
            if candidate not in directories:
                directories.append(candidate)
    return directories


def GetNewestLogMtime(log_directories):
    newest = None
    for log_dir in log_directories:
        try:
            names = os.listdir(log_dir)
        except OSError:
            continue
        for name in names:
            if not name.endswith(".log"):
                continue
            try:
                mtime = os.path.getmtime(os.path.join(log_dir, name))
            except OSError:
                continue
            if newest is None or mtime > newest:
                newest = mtime
    return newest


class MirrorServerProperties(Serializable):
    server_ip: str = ""
    server_port: str = ""

    @property
    def host(self):
        """The address to probe: server-ip when usable, else the loopback address."""
        if self.server_ip in ("", "0.0.0.0", "::"):
            return "127.0.0.1"
        return self.server_ip

    @property
    def port(self):
        """server-port as a valid port int, or None when it is missing or invalid."""
        try:
            value = int(self.server_port)
        except (TypeError, ValueError):
            return None
        return value if 1 <= value <= 65535 else None


def ReadServerProperties(properties_path):
    if properties_path is None:
        return MirrorServerProperties.get_default()
    try:
        # utf-8-sig drops a BOM, which would otherwise end up glued to the first key
        with open(properties_path, "r", encoding="utf-8-sig", errors="replace") as file:
            parsed = javaproperties.load(file)
    except (OSError, UnicodeDecodeError, ValueError):
        return MirrorServerProperties.get_default()
    # server-port -> server_port, so the keys map onto the field names
    raw = {key.replace("-", "_"): value for key, value in parsed.items()}
    return MirrorServerProperties.deserialize(raw)


def IsTcpPortOpen(host, port, timeout=1):
    try:
        with socket.create_connection((host, port), timeout):
            return True
    except OSError:
        return False


def EncodeVarInt(value):
    data = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            data.append(byte | 0x80)
        else:
            data.append(byte)
            return bytes(data)


def DecodeVarInt(sock):
    value = 0
    shift = 0
    while True:
        chunk = sock.recv(1)
        if not chunk:
            raise OSError("连接已被对端关闭")
        byte = chunk[0]
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value
        shift += 7
        if shift > 35:
            raise OSError("VarInt 过长")


# A server answers a status request regardless of the protocol version it carries, so
# this only bootstraps the first request
BOOTSTRAP_PROTOCOL_VERSION = 0
MAX_STATUS_PAYLOAD_BYTES = 1024 * 1024

_protocol_version = None


def ResetServerProtocolVersion():
    global _protocol_version
    _protocol_version = None


def ReadStatusPayload(host, port, protocol_version, timeout=2):
    """Do a Server List Ping handshake and return the raw status payload, or None."""
    try:
        with socket.create_connection((host, port), timeout) as connection:
            connection.settimeout(timeout)
            host_bytes = host.encode("utf-8")
            handshake = (
                b"\x00"
                + EncodeVarInt(protocol_version)
                + EncodeVarInt(len(host_bytes))
                + host_bytes
                + struct.pack(">H", port)
                + b"\x01"
            )
            connection.sendall(
                EncodeVarInt(len(handshake)) + handshake + EncodeVarInt(1) + b"\x00"
            )
            DecodeVarInt(connection)  # packet length
            if DecodeVarInt(connection) != 0:  # packet id
                return None
            length = DecodeVarInt(connection)
            if length <= 0 or length > MAX_STATUS_PAYLOAD_BYTES:
                return None
            payload = bytearray()
            while len(payload) < length:
                chunk = connection.recv(length - len(payload))
                if not chunk:
                    return None
                payload.extend(chunk)
            return bytes(payload)
    except (OSError, struct.error):
        return None


def SendStatusRequest(host, port, protocol_version, timeout=2):
    payload = ReadStatusPayload(host, port, protocol_version, timeout)
    if payload is None:
        return None
    try:
        return json.loads(payload.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None


def GetServerStatus(host, port, timeout=2):
    """Return the status the server answers with, remembering the protocol version it reports.

    Returns None when the server does not answer.
    """
    global _protocol_version
    if _protocol_version is None:
        request_version = BOOTSTRAP_PROTOCOL_VERSION
    else:
        request_version = _protocol_version
    status = SendStatusRequest(host, port, request_version, timeout)
    if status is None:
        return None
    protocol = (status.get("version") or {}).get("protocol")
    if isinstance(protocol, int):
        _protocol_version = protocol
    return status


def GetOnlinePlayerCount(host, port, timeout=2):
    """Return the online player count the server reports, or None when it does not answer."""
    status = GetServerStatus(host, port, timeout)
    if status is None:
        return None
    online = (status.get("players") or {}).get("online")
    return online if isinstance(online, int) else None


def IsMinecraftServerReady(host, port, timeout=2):
    status = GetServerStatus(host, port, timeout)
    if status is None:
        return False
    return isinstance((status.get("version") or {}).get("protocol"), int)


def GetPlatformAliases(platform_name):
    name = platform_name.lower()
    if name == "win32":
        return ("win32", "windows", "win")
    if name == "darwin":
        return ("darwin", "macos", "mac", "osx")
    if name.startswith("linux"):
        return ("linux",) if name == "linux" else ("linux", name)
    return (name,)


def _NormalizeCommandEntries(value):
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else []
    if isinstance(value, list):
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]
    return []


def ResolveLaunchCommands(command_config, platform_name):
    """Resolve config['command'] into an ordered list of launch commands for platform_name."""
    if isinstance(command_config, dict):
        lowered = {key.strip().lower(): value for key, value in command_config.items()}
        for alias in GetPlatformAliases(platform_name):
            if alias in lowered:
                entries = _NormalizeCommandEntries(lowered[alias])
                if entries:
                    return entries
        for fallback_key in ("default", "*"):
            if fallback_key in lowered:
                entries = _NormalizeCommandEntries(lowered[fallback_key])
                if entries:
                    return entries
        return []
    return _NormalizeCommandEntries(command_config)


def HasMcdrCommand(command_config):
    """Return True if any configured launch command references mcdreforged."""
    if isinstance(command_config, str):
        return "mcdreforged" in command_config.lower()
    if isinstance(command_config, list):
        return any(HasMcdrCommand(item) for item in command_config)
    if isinstance(command_config, dict):
        return any(HasMcdrCommand(value) for value in command_config.values())
    return False


def ResolveWindowsCommand(command, mirror_dir):
    """Resolve a relative executable against mirror_dir for Windows CreateProcessW."""
    stripped = command.strip()
    if not stripped:
        return stripped
    if not stripped.startswith('"') and ("\\" in stripped or "/" in stripped):
        whole = os.path.abspath(os.path.join(mirror_dir, stripped))
        if os.path.isfile(whole):
            return '"{}"'.format(whole)
    if stripped.startswith('"'):
        end = stripped.find('"', 1)
        if end < 0:
            return stripped
        exe = stripped[1:end]
        rest = stripped[end + 1 :]
    else:
        parts = stripped.split(None, 1)
        exe = parts[0]
        rest = " " + parts[1] if len(parts) > 1 else ""
    if ("\\" in exe or "/" in exe) and not os.path.isabs(exe):
        resolved = os.path.abspath(os.path.join(mirror_dir, exe))
        if os.path.exists(resolved):
            return '"{}"{}'.format(resolved, rest)
    return stripped


def _QuoteExecutable(exe_path, platform_name):
    if platform_name == "win32":
        return '"{}"'.format(exe_path) if " " in exe_path else exe_path
    return shlex.quote(exe_path)


def ResolveMcdrExecutable(python_executable=None, platform_name=None):
    """Return a launch command for the active MCDR environment's launcher or python -m."""
    python_exe = python_executable or sys.executable
    plat = platform_name or sys.platform
    bin_dir = os.path.dirname(os.path.abspath(python_exe))
    if plat == "win32":
        candidate = os.path.join(bin_dir, "mcdreforged.exe")
        if os.path.isfile(candidate):
            return _QuoteExecutable(candidate, plat)
    else:
        candidate = os.path.join(bin_dir, "mcdreforged")
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return _QuoteExecutable(candidate, plat)
    return "{} -m mcdreforged".format(_QuoteExecutable(python_exe, plat))


def ExpandLaunchPlaceholders(command, python_executable=None, platform_name=None):
    """Expand `{python}` and `{mcdreforged}` placeholders using the active runtime environment."""
    if "{python}" not in command and "{mcdreforged}" not in command:
        return command
    python_exe = python_executable or sys.executable
    plat = platform_name or sys.platform
    quoted_python = _QuoteExecutable(python_exe, plat)
    resolved_mcdr = ResolveMcdrExecutable(python_exe, plat)

    result = command
    for quote in ('"', "'"):
        result = result.replace(quote + "{python}" + quote, quoted_python)
        result = result.replace(quote + "{mcdreforged}" + quote, resolved_mcdr)
    result = result.replace("{python}", quoted_python)
    result = result.replace("{mcdreforged}", resolved_mcdr)
    return result
