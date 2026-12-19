"""Windows dependency inventory and an explicitly initiated installer workflow."""

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .backend import npcap_status


WIRESHARK_URL = "https://www.wireshark.org/download.html"
NPCAP_URL = "https://npcap.com/#download"
VC_URL = "https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist"
VC_MINIMUM = (14, 52, 37025, 0)
WIRESHARK_VERSION = "5.0.1"
NPCAP_VERSION = "1.90"
RECEIPT_NAME = "dependency-install.json"
UNINSTALL = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
RUNTIMES = r"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes"
SERVICES = r"SYSTEM\CurrentControlSet\Services"
INSTALL_LOCK = r"Global\CodexToolboxNetworkCaptureDependencyInstallation"
MAX_DOWNLOAD = 160 * 1024 * 1024


@dataclass(frozen=True)
class Installer:
    filename: str
    version: str
    url: str
    sha256: str
    publisher: str
    arguments: tuple[str, ...]
    pe_version: str | None = None


_VC_BASE = "https://download.visualstudio.microsoft.com/download/pr/c5d455ba-0384-409f-a5c4-c8faba4b0205/"
_VC_HASHES = {
    "x64": "7aca0477c32519e54d888102ecf02495c8c05f83d61858a73bf75958ddc29835",
    "arm64": "d7396db95be3a5f0bc93e02bd915c856081dd5fed9f231a7065f26c57f60adac",
}
_WS_HASHES = {
    "x64": "7663c5ee8e7d3b4155ff165916c7948866d7d5743cb76a962e9640171776f56b",
    "arm64": "63d19da4b815be184b52f0f163e5a95c31a86c5dfc8d3d4e172039a951598247",
}


def installer_for(component, architecture):
    if component == "vc_runtime" and architecture in _VC_HASHES:
        name = f"VC_redist.{architecture}.exe"
        digest = _VC_HASHES[architecture]
        return Installer(name, "14.52.37025.0", _VC_BASE + digest.upper() + "/" + name,
                         digest, "Microsoft Corporation", ("/install", "/norestart"))
    if component == "wireshark" and architecture in _WS_HASHES:
        name = f"Wireshark-{WIRESHARK_VERSION}-{architecture}.exe"
        return Installer(name, WIRESHARK_VERSION, "https://www.wireshark.org/download/win64/all-versions/" + name,
                         _WS_HASHES[architecture], "Wireshark Foundation", ("/S",))
    if component == "npcap":
        return Installer("npcap-1.90.exe", NPCAP_VERSION, "https://npcap.com/dist/npcap-1.90.exe",
                         "682b57e1c05ef375931975c9d6ded40888f4bfdf9f4b11571e654f962f1199b6",
                         "Nmap Software LLC", ("/winpcap_mode=disabled", "/no_kill=yes"), "5.1.90.1020")
    return None


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r"v?\d+(?:\.\d+){1,3}", value):
        return None
    fields = tuple(map(int, value.lstrip("v").split(".")))
    return fields + (0,) * (4 - len(fields))


def native_architecture():
    name = (os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE")
            or platform.machine()).lower()
    return {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64",
            "x86": "x86", "i386": "x86"}.get(name, "unknown")


def executable_architecture(path):
    try:
        with path.open("rb") as stream:
            if stream.read(2) != b"MZ":
                return None
            stream.seek(60)
            stream.seek(int.from_bytes(stream.read(4), "little"))
            if stream.read(4) != b"PE\0\0":
                return None
            return {0x8664: "x64", 0xaa64: "arm64", 0x14c: "x86"}.get(int.from_bytes(stream.read(2), "little"))
    except OSError:
        return None


def registry_values(path, names):
    """Return values from either registry view. None means the lookup was denied."""
    if os.name != "nt":
        return {}
    import winreg
    denied = False
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_READ | view) as key:
                result = {}
                for name in names:
                    try:
                        result[name] = winreg.QueryValueEx(key, name)[0]
                    except FileNotFoundError:
                        pass
                return result or {"present": True}
        except FileNotFoundError:
            continue
        except OSError:
            denied = True
    return None if denied else {}


def file_version(path):
    """Read the PE version resource without executing the file or loading its dependencies."""
    if os.name != "nt" or not path.is_file():
        return None
    dll = ctypes.WinDLL("version", use_last_error=True)
    dll.GetFileVersionInfoSizeW.argtypes = (wintypes.LPCWSTR, ctypes.c_void_p)
    dll.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    dll.GetFileVersionInfoW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p)
    dll.VerQueryValueW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
                                 ctypes.POINTER(wintypes.UINT))
    size = dll.GetFileVersionInfoSizeW(str(path), None)
    if not 0 < size < 4 * 1024 * 1024:
        return None
    data = ctypes.create_string_buffer(size)
    pointer = ctypes.c_void_p()
    count = wintypes.UINT()
    if not dll.GetFileVersionInfoW(str(path), 0, size, data) or not dll.VerQueryValueW(
            data, "\\", ctypes.byref(pointer), ctypes.byref(count)) or count.value < 52:
        return None
    fixed = ctypes.cast(pointer, ctypes.POINTER(wintypes.DWORD * 13)).contents
    if fixed[0] != 0xfeef04bd:
        return None
    parts = (fixed[2] >> 16, fixed[2] & 0xffff, fixed[3] >> 16, fixed[3] & 0xffff)
    return ".".join(map(str, parts[:3] if parts[3] == 0 else parts))


def installed_runtime(architecture, requires_pinned_runtime):
    values = registry_values(RUNTIMES + "\\" + architecture, ("Installed", "Version"))
    version = values.get("Version") if values else None
    number = version_tuple(version)
    if values is None or (values and values.get("Installed") == 1 and not number):
        state = "unknown"
    elif not values or values.get("Installed") != 1:
        state = "missing"
    elif requires_pinned_runtime and number < VC_MINIMUM:
        state = "outdated"
    else:
        state = "available"
    return {"state": state, "version": version, "source": "windows_registry", "architecture": architecture,
            "minimum_for_pinned_wireshark": "14.52.37025.0", "official_url": VC_URL}


def installed_wireshark(directory, origin):
    paths = {name: directory / (name + ".exe") if directory else None for name in ("dumpcap", "tshark")}
    present = {name: path is not None and path.is_file() for name, path in paths.items()}
    versions = {name: file_version(path) if present[name] else None for name, path in paths.items()}
    architectures = {name: executable_architecture(path) if present[name] else None for name, path in paths.items()}
    version = versions["dumpcap"]
    arch = architectures["dumpcap"]
    available = all(present.values()) and version is not None and version == versions["tshark"] and arch is not None and arch == architectures["tshark"]
    state = "available" if available else "incomplete" if directory else "missing"
    return {"state": state, "version": version if available else None, "architecture": arch if available else None,
            "source": origin, "directory": str(directory) if directory else None,
            "dumpcap_present": present["dumpcap"], "tshark_present": present["tshark"],
            "dumpcap_version": versions["dumpcap"], "tshark_version": versions["tshark"], "official_url": WIRESHARK_URL}


def installed_pcap():
    npc = registry_values(UNINSTALL + r"\NpcapInst", ("DisplayVersion", "DisplayName"))
    legacy = registry_values(UNINSTALL + r"\WinPcapInst", ("DisplayVersion", "DisplayName"))
    npf = registry_values(SERVICES + r"\npf", ("ImagePath",))
    options = registry_values(SERVICES + r"\npcap\Parameters", ("AdminOnly", "WinPcapCompatible"))
    driver_code = npcap_status()
    if driver_code is None:
        state = "available"
    elif driver_code == "NPCAP_ADMIN_REQUIRED":
        state = "admin_required"
    elif driver_code == "NPCAP_NOT_RUNNING":
        state = "driver_stopped"
    elif driver_code == "NPCAP_NOT_INSTALLED" and npc == {}:
        state = "missing"
    elif driver_code == "NPCAP_NOT_INSTALLED" and npc:
        state = "incomplete"
    else:
        state = "unknown"
    legacy_state = "present" if legacy or npf else "unknown" if legacy is None or npf is None else "absent"
    return ({"state": state, "version": npc.get("DisplayVersion") if npc else None,
             "source": "windows_registry_and_service_control_manager", "driver_code": driver_code,
             "driver_running": driver_code in (None, "NPCAP_ADMIN_REQUIRED") if driver_code != "NPCAP_STATUS_UNKNOWN" else None,
             "admin_only": bool(options.get("AdminOnly")) if options is not None and "AdminOnly" in options else None,
             "winpcap_compatible": bool(options.get("WinPcapCompatible")) if options is not None and "WinPcapCompatible" in options else None,
             "official_url": NPCAP_URL},
            {"state": legacy_state, "version": legacy.get("DisplayVersion") if legacy else None,
             "name": legacy.get("DisplayName") if legacy else None, "source": "windows_registry",
             "npf_service_present": bool(npf) if npf is not None else None})


def _boot_marker():
    if os.name != "nt":
        return "non-windows"
    values = registry_values(r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management\PrefetchParameters", ("BootId",))
    if values and type(values.get("BootId")) is int:
        return f"boot-id:{values['BootId']}"
    dll = ctypes.WinDLL("kernel32", use_last_error=True)
    dll.GetTickCount64.restype = ctypes.c_ulonglong
    return f"estimated:{int(time.time() - dll.GetTickCount64() / 1000)}"


def same_boot(previous, current):
    if previous == current and isinstance(previous, str):
        return True
    if all(isinstance(value, str) and re.fullmatch(r"estimated:\d+", value) for value in (previous, current)):
        return abs(int(previous.split(":")[1]) - int(current.split(":")[1])) < 5
    return False


def _read_receipt(home):
    try:
        raw = (home / RECEIPT_NAME).read_bytes()
        value = json.loads(raw) if len(raw) < 10000 else {}
        if isinstance(value, dict) and value.get("component") in {"vc_runtime", "wireshark", "npcap"}:
            return {key: value[key] for key in ("component", "state", "code", "exit_code", "boot", "version", "updated_at")
                    if key in value and isinstance(value[key], (str, int, type(None)))}
    except (OSError, ValueError):
        pass
    return None


def _reboot_pending(receipt):
    if not receipt or receipt.get("state") != "reboot_required":
        return False
    boot = _boot_marker()
    previous = receipt.get("boot")
    # If the boot-id source changes, the reboot requirement has not been verified.
    return not isinstance(previous, str) or previous.split(":")[0] != boot.split(":")[0] or same_boot(previous, boot)


def _write_receipt(home, component, state, code, version, exit_code=None):
    home.mkdir(parents=True, exist_ok=True)
    receipt = {"component": component, "state": state, "code": code, "version": version,
               "exit_code": exit_code, "boot": _boot_marker(), "updated_at": time.time_ns()}
    with tempfile.NamedTemporaryFile(dir=home, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(json.dumps(receipt, ensure_ascii=True).encode("utf-8"))
    try:
        os.replace(temporary, home / RECEIPT_NAME)
    finally:
        temporary.unlink(missing_ok=True)
    return receipt


def inspect(home, directory, origin):
    wireshark = installed_wireshark(directory, origin)
    architecture = wireshark["architecture"] or native_architecture()
    version = version_tuple(wireshark["version"])
    runtime = installed_runtime(architecture, not version or version >= (5, 0, 1, 0))
    npc, legacy = installed_pcap()
    receipt = _read_receipt(home)
    if os.name != "nt":
        action = "WINDOWS_REQUIRED"
    elif _reboot_pending(receipt):
        action = "REBOOT_REQUIRED"
    elif runtime["state"] in ("missing", "outdated"):
        action = "INSTALL_VC_RUNTIME" if architecture in _VC_HASHES else "INSTALLER_ARCH_UNSUPPORTED"
    elif runtime["state"] == "unknown":
        action = "VC_RUNTIME_STATUS_UNKNOWN"
    elif wireshark["state"] == "missing" or (wireshark["state"] == "incomplete"
            and wireshark["source"] in {"windows_registry", "program_files"}
            and all(version_tuple(wireshark[name]) is None or version_tuple(wireshark[name]) <= (5, 0, 1, 0)
                    for name in ("dumpcap_version", "tshark_version"))):
        action = "INSTALL_WIRESHARK" if architecture in _WS_HASHES else "INSTALLER_ARCH_UNSUPPORTED"
    elif wireshark["state"] != "available":
        action = "WIRESHARK_INCOMPLETE"
    elif npc["state"] == "missing" or (npc["state"] == "incomplete" and version_tuple(npc["version"])
            and version_tuple(npc["version"]) <= version_tuple(NPCAP_VERSION)):
        action = "INSTALL_NPCAP"
    elif npc["state"] != "available":
        action = npc["driver_code"] or "NPCAP_STATUS_UNKNOWN"
    else:
        action = "DETECT_INTERFACES"
    checking_install = action in _ACTIONS or (receipt and receipt.get("state") == "installing")
    busy = installer_processes() if checking_install else []
    if checking_install and busy is None and action != "REBOOT_REQUIRED":
        action = "INSTALLER_PROCESS_UNKNOWN"
    elif checking_install and busy and action != "REBOOT_REQUIRED":
        action = "INSTALLER_ALREADY_RUNNING"
    return {"dependencies": {"vc_runtime": runtime, "wireshark": wireshark, "npcap": npc, "winpcap": legacy},
            "architecture": architecture, "dependencies_ready": action == "DETECT_INTERFACES",
            "next_action": action, "last_install": receipt, "installer_processes": busy,
            "reboot_required": _reboot_pending(receipt), "boot": _boot_marker()}


class PreparationError(Exception):
    pass


class _OfficialRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _official_url(newurl):
            raise PreparationError("DOWNLOAD_UNTRUSTED_REDIRECT")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _official_url(url):
    parsed = urlsplit(url)
    return parsed.scheme == "https" and parsed.hostname in {
        "www.wireshark.org", "wireshark.org", "npcap.com", "download.visualstudio.microsoft.com",
    } and parsed.username is None and parsed.password is None


def _powershell(script, path, arguments=(), timeout=None):
    env = os.environ.copy()
    env["CODEX_CAPTURE_INSTALLER"] = str(path)
    env["CODEX_CAPTURE_INSTALLER_ARGS"] = subprocess.list2cmdline(list(arguments))
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    # Do not inherit a PowerShell 7 or user-supplied module path into the inbox Windows PowerShell 5.1.
    env["PSModulePath"] = str(powershell.parent / "Modules")
    return subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
                          cwd=str(path.parent), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                          check=False, timeout=timeout)


def verify_installer(path, installer):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != installer.sha256:
            raise PreparationError("INSTALLER_HASH_MISMATCH")
    try:
        checked = _powershell("$ErrorActionPreference='Stop'; $s=Get-AuthenticodeSignature -LiteralPath $env:CODEX_CAPTURE_INSTALLER; "
                              "[pscustomobject]@{status=[string]$s.Status;subject=$s.SignerCertificate.Subject} | ConvertTo-Json -Compress", path, timeout=60)
        signature = json.loads(checked.stdout)
        subject = signature.get("subject") or ""
        if checked.returncode or signature.get("status") != "Valid" or not re.search(
                r"(?:^|,\s*)CN=" + re.escape(installer.publisher) + r"(?:,|$)", subject):
            raise PreparationError("INSTALLER_SIGNATURE_INVALID")
    except (ValueError, AttributeError, TypeError, subprocess.TimeoutExpired):
        raise PreparationError("INSTALLER_SIGNATURE_INVALID") from None
    if version_tuple(file_version(path)) != version_tuple(installer.pe_version or installer.version):
        raise PreparationError("INSTALLER_VERSION_MISMATCH")


def download_installer(installer, directory):
    if not _official_url(installer.url):
        raise PreparationError("DOWNLOAD_UNTRUSTED_SOURCE")
    path = directory / installer.filename
    try:
        opener = build_opener(_OfficialRedirect())
        started = time.monotonic()
        with opener.open(Request(installer.url, headers={"User-Agent": "CodexToolbox-network-capture"}), timeout=30) as response, path.open("xb") as stream:
            if not _official_url(response.geturl()):
                raise PreparationError("DOWNLOAD_UNTRUSTED_REDIRECT")
            total = 0
            while block := response.read(256 * 1024):
                total += len(block)
                if total > MAX_DOWNLOAD or time.monotonic() - started > 300:
                    raise PreparationError("DOWNLOAD_LIMIT_EXCEEDED")
                stream.write(block)
        verify_installer(path, installer)
    except OSError:
        raise PreparationError("INSTALLER_DOWNLOAD_FAILED") from None
    return path


def launch_installer(path, installer):
    # PowerShell waits for the installer process tree, required by the Npcap GUI.
    # RunAs preserves UAC. Npcap keeps its real interactive license page.
    script = ("$ErrorActionPreference='Stop'; try {"
              "$p=Start-Process -FilePath $env:CODEX_CAPTURE_INSTALLER -ArgumentList $env:CODEX_CAPTURE_INSTALLER_ARGS "
              "-Verb RunAs -Wait -PassThru; Write-Output $p.ExitCode"
              "} catch { if ($_.Exception.NativeErrorCode -eq 1223) {Write-Output 1223} else {exit 13} }")
    result = _powershell(script, path, installer.arguments)
    try:
        return int(result.stdout.strip()) if result.returncode == 0 else None
    except ValueError:
        return None


def installer_processes():
    """Find pending installers by name, without querying their arguments or terminating them."""
    if os.name != "nt":
        return []
    dll = ctypes.WinDLL("kernel32", use_last_error=True)

    class ProcessEntry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]

    dll.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    dll.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    dll.Process32FirstW.argtypes = dll.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(ProcessEntry))
    dll.Process32FirstW.restype = dll.Process32NextW.restype = wintypes.BOOL
    dll.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = dll.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if not handle or handle == ctypes.c_void_p(-1).value:
        return None
    names = set()
    try:
        entry = ProcessEntry(dwSize=ctypes.sizeof(ProcessEntry))
        if not dll.Process32FirstW(handle, ctypes.byref(entry)):
            return None
        while True:
            name = entry.szExeFile
            if re.fullmatch(r"(?:vc_redist[.\w-]*|wireshark-\d[.\w-]*|npcap-\d[.\w-]*|winget|msiexec)\.exe", name, re.IGNORECASE):
                names.add(name.lower())
            if not dll.Process32NextW(handle, ctypes.byref(entry)):
                return sorted(names) if ctypes.get_last_error() == 18 else None  # ERROR_NO_MORE_FILES
    finally:
        dll.CloseHandle(handle)


def _installation_lock():
    from .windows import kernel32
    ctypes.set_last_error(0)
    handle = kernel32.CreateMutexW(None, False, INSTALL_LOCK)
    if not handle or ctypes.get_last_error() == 183:
        if handle:
            kernel32.CloseHandle(handle)
        return None
    return handle


_ACTIONS = {"INSTALL_VC_RUNTIME": "vc_runtime", "INSTALL_WIRESHARK": "wireshark", "INSTALL_NPCAP": "npcap"}


def prepare(home, progress=lambda _message: None, installer_cache=None):
    """Run only from an explicit preparation action, and re-read before each installer."""
    from . import components
    if os.name != "nt":
        return {"code": "WINDOWS_REQUIRED", **components.component_status(home)}
    from .windows import kernel32
    lock = _installation_lock()
    if not lock:
        return {"code": "INSTALLATION_BUSY", **components.component_status(home)}
    try:
        while True:
            status = components.component_status(home)
            action = status["next_action"]
            component = _ACTIONS.get(action)
            if not component:
                if status["dependencies_ready"] and not status["ready"]:
                    progress("正在检测网卡…")
                    detection = components.detect(home)
                    status = components.component_status(home)
                    if not status["ready"]:
                        return {"code": detection["code"], **status}
                return {"code": "READY" if status["ready"] else status["next_action"], **status}
            running = installer_processes()
            if running is None or running:
                return {**status, "code": "INSTALLER_PROCESS_UNKNOWN" if running is None else "INSTALLER_ALREADY_RUNNING",
                        "installer_processes": running}
            installer = installer_for(component, status["architecture"])
            if not installer:
                return {"code": "INSTALLER_ARCH_UNSUPPORTED", **status}
            previous_legacy = status["dependencies"]["winpcap"]
            _write_receipt(home, component, "downloading", "DOWNLOAD_STARTED", installer.version)
            progress(f"正在下载并验证官方 {installer.filename}…")
            try:
                with tempfile.TemporaryDirectory(prefix="codex-capture-installer-") as temporary:
                    cached = installer_cache / installer.filename if installer_cache else None
                    if cached and cached.is_file():
                        path = Path(temporary) / installer.filename
                        shutil.copyfile(cached, path)
                        verify_installer(path, installer)
                    else:
                        path = download_installer(installer, Path(temporary))
                    refreshed = components.component_status(home)
                    if refreshed["next_action"] != action:
                        _write_receipt(home, component, "reconciled", "DEPENDENCY_CHANGED", installer.version)
                        continue
                    running = installer_processes()
                    if running is None or running:
                        _write_receipt(home, component, "waiting", "INSTALLER_ALREADY_RUNNING", installer.version)
                        return {**components.component_status(home), "code": "INSTALLER_ALREADY_RUNNING", "installer_processes": running}
                    _write_receipt(home, component, "installing", "INSTALL_STARTED", installer.version)
                    progress(f"正在等待 {installer.filename} 安装结束；请完成 Windows UAC 和官方安装步骤。")
                    result = launch_installer(path, installer)
            except (PreparationError, OSError) as exc:
                code = str(exc) if isinstance(exc, PreparationError) else "INSTALLER_EXECUTION_FAILED"
                _write_receipt(home, component, "failed", code, installer.version)
                return {"code": code, **components.component_status(home)}
            live = components.component_status(home)
            if previous_legacy["state"] == "present" and (live["dependencies"]["winpcap"] != previous_legacy
                    or (component == "npcap" and live["dependencies"][component].get("winpcap_compatible") is True)):
                _write_receipt(home, component, "failed", "WINPCAP_STATE_CHANGED", installer.version, result)
                return {"code": "WINPCAP_STATE_CHANGED", **components.component_status(home)}
            if result in (350, 1641, 3010):
                _write_receipt(home, component, "reboot_required", "REBOOT_REQUIRED", installer.version, result)
                return {"code": "REBOOT_REQUIRED", **components.component_status(home)}
            current = live["dependencies"][component]["state"]
            if current in ("available", "admin_required", "driver_stopped"):
                _write_receipt(home, component, "verified", "INSTALL_READBACK_OK", installer.version, result)
                continue
            code = {1: "INSTALLER_CANCELLED", 1223: "UAC_CANCELLED", 1602: "INSTALLER_CANCELLED",
                    1618: "INSTALLER_ALREADY_RUNNING", 1633: "INSTALLER_ARCH_UNSUPPORTED"}.get(result,
                    "INSTALL_RESULT_UNKNOWN" if result is None else "INSTALL_READBACK_FAILED" if result == 0 else "INSTALLER_FAILED")
            _write_receipt(home, component, "failed", code, installer.version, result)
            return {"code": code, **components.component_status(home)}
    finally:
        kernel32.CloseHandle(lock)
