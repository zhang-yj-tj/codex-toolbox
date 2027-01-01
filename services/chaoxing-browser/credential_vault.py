"""Windows-only, single-owner credential vault. Never use session_store's plaintext fallback."""
import base64
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading


def check(generation):
    if not isinstance(generation,str) or not re.fullmatch('[0-9a-f]{32}',generation):
        raise ValueError('ACCOUNT_WINDOW_STALE')


def valid(account, password):
    return (isinstance(account,str) and isinstance(password,str) and 1<=len(account)<=30
            and 1<=len(password.encode('utf-16-le'))<=40 and not re.search(r'[\s\x00-\x1f\x7f]',account)
            and not re.search(r'[\x00-\x1f\x7f]',password))


def dpapi(data, generation, decrypt=False):
    check(generation)
    if os.name!='nt':
        raise ValueError('LOCAL_LOGIN_WINDOWS_ONLY')

    class Blob(ctypes.Structure):
        _fields_=[('size',wintypes.DWORD),('ptr',ctypes.POINTER(ctypes.c_ubyte))]

    def blob(raw):
        result=(ctypes.c_ubyte*len(raw)).from_buffer_copy(raw)
        return result,Blob(len(raw),result)

    memory,src=blob(data)
    other,entropy=blob(b'CodexToolbox/Chaoxing/official-login/v1/'+generation.encode('ascii'))
    out=Blob()
    crypt=ctypes.WinDLL('crypt32',use_last_error=True)
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    fn=crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.POINTER(Blob),ctypes.c_void_p,
                 ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    fn.restype=wintypes.BOOL
    kernel.LocalFree.argtypes=[ctypes.c_void_p]
    kernel.LocalFree.restype=ctypes.c_void_p
    try:
        # CRYPTPROTECT_UI_FORBIDDEN only. Never use LOCAL_MACHINE scope.
        if not fn(ctypes.byref(src),None,ctypes.byref(entropy),None,None,1,ctypes.byref(out)):
            raise ValueError('LOCAL_LOGIN_PROTECTION_FAILED')
        return ctypes.string_at(out.ptr,out.size)
    finally:
        ctypes.memset(memory,0,len(memory))
        if out.ptr:
            ctypes.memset(out.ptr,0,out.size)
            kernel.LocalFree(out.ptr)


def seal(generation, account, password):
    if not valid(account,password):
        raise ValueError('LOCAL_LOGIN_FIELDS_INVALID')
    raw=json.dumps([1,generation,'passport2.chaoxing.com',account,password],ensure_ascii=False).encode('utf-8')
    return dpapi(raw,generation)


def open_seal(generation, encrypted):
    if not encrypted or len(encrypted)>4096:
        raise ValueError('LOCAL_LOGIN_INVALID')
    doc=json.loads(dpapi(encrypted,generation,True).decode('utf-8'))
    if (type(doc) is not list or len(doc)!=5 or doc[:3]!=[1,generation,'passport2.chaoxing.com']
            or not valid(doc[3],doc[4])):
        raise ValueError('LOCAL_LOGIN_INVALID')
    return doc[3],doc[4]


class Vault:
    def __init__(self,data):
        self.path=Path(data)/'official-login.dpapi'
        self.hold=Path(data)/'official-login.hold'

    def replace(self, generation, sealed):
        # Only the authenticated companion owns these files. Never stage a
        # plaintext JSON file, including on an interrupted replacement.
        open_seal(generation,sealed)
        fd,tmp=tempfile.mkstemp(prefix='.official-login-',dir=self.path.parent)
        try:
            with os.fdopen(fd,'wb') as out:
                out.write(sealed)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp,self.path)
            self.hold.unlink(missing_ok=True)
        finally:
            Path(tmp).unlink(missing_ok=True)

    def forget(self):
        self.path.unlink(missing_ok=True)
        self.hold.unlink(missing_ok=True)

    def claim(self,generation):
        if os.name!='nt' or not self.path.is_file() or self.path.is_symlink():
            return None
        try:
            if self.path.stat().st_size>4096 or self.hold.exists():
                return None
            data=self.path.read_bytes()
            value=open_seal(generation,data)
            # Arm once. Credential rejection, a timeout or a lost reply must
            # never cause an unattended second attempt on the same session.
            self.hold.touch(exist_ok=False)
            return value
        except Exception:
            return None

    def confirmed(self,generation):
        if os.name!="nt":return
        if self.hold.is_file() and self.path.is_file():
            try:
                if self.path.stat().st_size<=4096:
                    open_seal(generation,self.path.read_bytes())
                    self.hold.unlink(missing_ok=True)
            except Exception:
                pass


def launch(engine,role):
    """Start only the fixed, local window; no account values are tool inputs."""
    if os.name!='nt' or role not in ('teacher','student'):
        raise ValueError('LOCAL_LOGIN_WINDOWS_ONLY')
    shared=engine.browser
    generation=shared.accounts.ready()
    check(generation)
    prior=getattr(shared,'_login_editor',None)
    if prior and prior.poll() is None:
        return {'window':'already_open','account_scope':'shared'}
    try:
        child=subprocess.Popen([sys.executable,'-I','-B',str(Path(__file__).with_name('login_window.py'))],
            env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','SYSTEMDRIVE','APPDATA','LOCALAPPDATA','TEMP','TMP','USERPROFILE'}},
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,close_fds=True,
            creationflags=subprocess.CREATE_NO_WINDOW)
        child.stdin.write((generation+'\n').encode('ascii'))
        child.stdin.flush()
    except Exception:
        raise ValueError('LOCAL_LOGIN_WINDOW_UNAVAILABLE') from None
    shared._login_editor=child
    ready=threading.Event()
    startup_done=threading.Event()
    accepted=False

    def owner():
        try:
            if child.stdout.readline(7)!=b'READY\n':return
            ready.set()
            startup_done.wait()
            if not accepted:return
            packet=child.stdout.readline(6145)
            if not packet.endswith(b'\n') or len(packet)>6144:return
            command,_,payload=packet.rstrip(b'\n').partition(b':')
            if command not in (b'LOGIN',b'SAVE',b'FORGET'):return
            with engine.lock:
                if shared.accounts.ready()!=generation:return
                vault=Vault(shared.data)
                if command==b'FORGET' and payload:return
                if command==b'FORGET':
                    vault.forget()
                    status=b'FORGOTTEN'
                else:
                    vault.replace(generation,base64.b64decode(payload,validate=True))
                    status=b'SAVED'
                    if command==b'LOGIN':
                        try:
                            result=shared.login(role)
                            if result.get('login_state')=='session_present' and result.get('authenticated_page_ready') is True:
                                status=b'REUSED'
                            else:
                                status={'OFFICIAL_ACTION':b'OFFICIAL','CHALLENGE':b'CHALLENGE',
                                        'CONSENT_REQUIRED':b'CONSENT','FOCUS_REQUIRED':b'FOCUS',
                                        'IDENTITY_UNCONFIRMED':b'IDENTITY','EXISTING_LOGIN_PAGE':b'EXISTING',
                                        'INELIGIBLE':b'MANUAL_FORM'}.get(result.get('local_assistance'),b'MANUAL')
                        except Exception:
                            status=b'MANUAL'
            child.stdin.write(status+b'\n')
            child.stdin.flush()
        except Exception:
            pass  # No callback exceptions or IPC data in application logs.
        finally:
            for stream in (child.stdin,child.stdout):
                try:stream.close()
                except OSError:pass
            child.wait()

    threading.Thread(target=owner,daemon=True).start()
    # Only the deadline owner can authorize editing. A late READY cannot
    # trigger an ACK or race with termination of a still-locked window.
    try:
        if not ready.wait(5):
            if child.poll() is None:child.terminate()
            raise ValueError('LOCAL_LOGIN_WINDOW_UNAVAILABLE')
        if child.stdin.write(b'ACK\n')!=4:raise BrokenPipeError()
        child.stdin.flush()
        accepted=True
    except (OSError,ValueError):
        raise ValueError('LOCAL_LOGIN_WINDOW_UNAVAILABLE') from None
    finally:
        startup_done.set()
    return {'window':'opened','account_scope':'shared','storage':'WINDOWS_CURRENT_USER_DPAPI'}
