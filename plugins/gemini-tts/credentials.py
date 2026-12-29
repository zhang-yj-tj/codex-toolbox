"""Windows current-user DPAPI. Only local masked input can change the saved key."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import tempfile

from interaction_launcher import launch, status


def home():
    return Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData/Local") / "CodexToolbox/gemini-tts"


def credential_store(args=None):
    return home().parent / "credentials/gemini-tts.dpapi"


class CredentialSetupError(ValueError):
    code = "CREDENTIAL_SAVE_FAILED"


class CredentialSetupCancelled(CredentialSetupError):
    pass


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def protect(raw, *, decrypt=False):
    if os.name != "nt":
        raise OSError()
    buf = ctypes.create_string_buffer(raw)
    source = Blob(len(raw), ctypes.addressof(buf))
    target = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    function = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                         ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    function.restype = wintypes.BOOL
    try:
        if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
            raise OSError()
        return ctypes.string_at(target.data, target.size)
    finally:
        ctypes.memset(source.data, 0, source.size)
        if target.data:
            ctypes.memset(target.data, 0, target.size)
            ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(target.data))


def valid(key):
    return 12 <= len(key) <= 512 and key.isascii() and key.isprintable() and not any(c.isspace() for c in key)


def credential():
    for variable in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        key = os.environ.get(variable, "").strip()
        if key:
            return (key, variable) if valid(key) else (None, "invalid_environment")
    try:
        key = protect(credential_store().read_bytes(), decrypt=True).decode("ascii")
        return (key, "dpapi") if valid(key) else (None, "unreadable")
    except FileNotFoundError:
        return None, "missing"
    except (ValueError, OSError):
        return None, "unreadable"


def save(store, key):
    if not valid(key):
        raise CredentialSetupError()
    encrypted = protect(key.encode("ascii"))
    if protect(encrypted, decrypt=True) != key.encode("ascii"):
        raise CredentialSetupError()
    store.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=store.parent, delete=False) as tmp:
        tmp.write(encrypted)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        os.replace(tmp.name, store)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    if protect(store.read_bytes(), decrypt=True) != key.encode("ascii"):
        raise CredentialSetupError()


def setup(store, *, root_factory=None, on_state=None):
    import tkinter as tk
    from tkinter import ttk
    root = (root_factory or tk.Tk)()
    root.title("Gemini TTS · 本机密钥设置")
    frame = ttk.Frame(root, padding=22)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="请粘贴目标项目的 Google AI Studio API 密钥。").pack(anchor="w")
    ttk.Label(frame, text="密钥由当前 Windows 用户加密保存。合成可能产生费用。").pack(anchor="w")
    entry = ttk.Entry(frame, show="●", width=54)
    entry.pack(fill="x", pady=12)
    note = ttk.Label(frame, text="保存仅校验本地格式与加密读回，实际权限以服务响应为准。")
    note.pack(anchor="w")
    completed = False

    def commit():
        nonlocal completed
        try:
            save(store, entry.get().strip())
        except Exception:
            note.configure(text="请检查密钥格式或 Windows 安全存储后重试。")
            return
        completed = True
        entry.delete(0, "end")
        root.destroy()

    ttk.Button(frame, text="保存", command=commit).pack(side="right", pady=8)
    ttk.Button(frame, text="取消", command=root.destroy).pack(side="right", padx=8)
    if on_state:
        root.after(200, lambda: on_state({"state": "shown", "configured": False}) if root.winfo_ismapped() else None)
    root.mainloop()
    if not completed:
        raise CredentialSetupCancelled()


def onboarding(replace=False, interaction_id=None):
    if interaction_id:
        return status(interaction_id=interaction_id, credential_file=credential_store())
    key, source = credential()
    if source in {"invalid_environment", "GOOGLE_API_KEY", "GEMINI_API_KEY"} or (key and not replace):
        return {"state": "configured" if key else "invalid_environment", "key_source": source}
    if os.name != "nt":
        return {"state": "interaction_required", "key_source": "GEMINI_API_KEY"}
    return launch(credential_file=credential_store())
