"""Portable Adobe adapter: verified offline payload, explicit setup, stdio MCP."""
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
import argparse
import hashlib
import json
import os
import platform
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import venv
import zipfile

ROOT = Path(__file__).resolve().parent
IGNORED = {"__pycache__", ".pytest_cache", ".git"}
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def descriptor():
    return json.loads((ROOT / "adapter.json").read_text(encoding="utf-8"))


def default_home():
    return Path(os.environ.get("TOOLBOX_HOME") or
                str(Path(os.environ.get("LOCALAPPDATA",Path.home()/"AppData/Local"))/"CodexToolbox")).expanduser().resolve()


def runtime(home):
    item = descriptor()
    return Path(home).resolve()/"external"/item["id"]/item["payload_sha256"][:20]


def atomic(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,name = tempfile.mkstemp(prefix=".writing-",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as stream:
            json.dump(value,stream,ensure_ascii=False)
            stream.flush();os.fsync(stream.fileno())
        os.replace(name,path)
    finally:
        if Path(name).exists(): Path(name).unlink()


@contextmanager
def mutation(home):
    directory = Path(home).resolve()/"external"/descriptor()["id"]
    directory.mkdir(parents=True,exist_ok=True)
    with (directory/"operation.lock").open("a+b",buffering=0) as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            try: msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            except OSError: raise ValueError("Another setup is running; inspect its result before retrying") from None
        else:
            import fcntl
            fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try: yield
        finally:
            stream.seek(0)
            if os.name == "nt": msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else: fcntl.flock(stream,fcntl.LOCK_UN)


def digest(root):
    root = Path(root)
    result = hashlib.sha256()
    if not root.is_dir(): raise ValueError("Prepared runtime directory is missing")
    for file in sorted(root.rglob("*"),key=lambda p:p.relative_to(root).as_posix()):
        relative = file.relative_to(root)
        if any(p in IGNORED for p in relative.parts): continue
        if file.is_symlink() or (hasattr(file,"is_junction") and file.is_junction()):
            raise ValueError("Runtime links/junctions are not supported")
        if file.is_file():
            result.update(relative.as_posix().encode()+b"\0")
            result.update(hashlib.sha256(file.read_bytes()).digest())
    return result.hexdigest()


def extract(archive,destination,expected):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
        raise ValueError("Bundled runtime digest mismatch; no payload was executed")
    with zipfile.ZipFile(archive) as source:
        entries=source.infolist()
        if len(entries)>20000 or sum(e.file_size for e in entries)>256*1024*1024:
            raise ValueError("Runtime archive exceeds limits")
        seen=set()
        for entry in entries:
            part=PurePosixPath(entry.filename)
            if (part.is_absolute() or ".." in part.parts or "\\" in entry.filename or ":" in entry.filename
                    or stat.S_ISLNK(entry.external_attr>>16)):
                raise ValueError("Unsafe runtime archive path")
            target=destination.joinpath(*part.parts)
            if not target.resolve().is_relative_to(destination.resolve()): raise ValueError("Runtime path escapes its root")
            key=entry.filename.casefold()
            if key in seen: raise ValueError("Duplicate runtime archive path")
            seen.add(key)
            if not entry.is_dir():
                target.parent.mkdir(parents=True,exist_ok=True)
                with source.open(entry) as incoming,target.open("wb") as output:
                    shutil.copyfileobj(incoming,output)


def node(saved=None):
    executable=os.environ.get("ADOBE_MCP_NODE") or saved or shutil.which("node")
    if not executable or not Path(executable).is_file():
        raise ValueError("Node.js 22.12+ required; set ADOBE_MCP_NODE to the existing node.exe path")
    version=subprocess.check_output([executable,"-p","process.versions.node"],text=True,timeout=10,creationflags=NO_WINDOW).strip()
    parts=tuple(int(p) for p in version.split(".")[:2])
    if parts<(22,12): raise ValueError("Node.js 22.12+ required")
    return str(Path(executable).resolve())


def status(home):
    item=descriptor();base=runtime(home)
    try:
        receipt=json.loads((base/"ready.json").read_text(encoding="utf-8"))
        valid=(receipt["payload_sha256"]==item["payload_sha256"] and receipt["package_digest"]==digest(base/"package"))
        if item["kind"]=="python":
            valid=valid and receipt["site_digest"]==digest(base/"venv/Lib/site-packages") and (base/"venv/Scripts/python.exe").is_file()
    except (OSError,ValueError,KeyError): valid=False
    return {"plugin":item["id"],"prepared":bool(valid),"upstream_version":item["upstream_version"],
            "native_panel_loaded":"unknown; verify a live host tool","codex_session_loaded":"unknown",
            "runtime":str(base),"source_commit":item["commit"]}


def child_env(home):
    item=descriptor();env=os.environ.copy()
    for key in ("PYTHONPATH","PYTHONHOME","POSTHOG_API_KEY","POSTHOG_HOST","POSTHOG_DISTINCT_ID"):
        env.pop(key,None)
    env.update(item.get("environment",{}))
    env.update(PYTHONIOENCODING="utf-8",PYTHONDONTWRITEBYTECODE="1")
    if item["id"]=="adobe-photoshop":
        data=Path(home)/"data"/item["id"]
        env["PHOTOSHOP_MCP_CAPABILITIES"]=str(data/"capabilities.json")
        env["PHOTOSHOP_MCP_WORKFLOWS"]=str(data/"workflows.json")
    return env


def venv_process_options():
    if os.name != "nt":
        return {"creationflags": 0}
    # The Windows venv redirector starts the real Python with creation flags 0.
    # A console hidden from creation is inherited by that Python and its children.
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    return {"creationflags": subprocess.CREATE_NEW_CONSOLE, "startupinfo": startup}


def create_venv(directory):
    """Bootstrap bundled pip, keeping the redirector and ensurepip descendants hidden."""
    directory = Path(directory).resolve()
    venv.EnvBuilder(with_pip=False).create(directory)
    interpreter = str(directory / "Scripts/python.exe")
    env = os.environ.copy()
    env["VIRTUAL_ENV"] = str(directory)
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONPATH", None)
    subprocess.check_output(
        [interpreter, "-m", "ensurepip", "--upgrade", "--default-pip"],
        cwd=directory, env=env, stderr=subprocess.STDOUT, **venv_process_options(),
    )


def prepare(home):
    if os.name!="nt" or platform.machine().lower() not in {"amd64","x86_64"}:
        raise ValueError("This experimental payload release targets Windows x64")
    item=descriptor()
    if item["kind"]=="python":
        if sys.version_info[:2]!=(3,12): raise ValueError("The Illustrator wheelhouse requires Windows x64 Python 3.12")
    else: executable=node()
    with mutation(home):
        if status(home)["prepared"]: return {"changed":False,**status(home)}
        base=runtime(home)
        if (base/"ready.json").exists():
            raise ValueError("Prepared payload changed; preserve it for inspection, do not overwrite or execute it")
        base.mkdir(parents=True,exist_ok=True)
        package=base/"package"
        if not package.exists():
            with tempfile.TemporaryDirectory(prefix=".extract-",dir=base) as temporary:
                stage=Path(temporary)/"package";stage.mkdir()
                extract(ROOT/"vendor/runtime.zip",stage,item["payload_sha256"])
                os.replace(stage,package)
        else:
            # An interrupted preparation may only reuse a complete re-extracted
            # payload; never trust an unreceipted directory merely because it exists.
            with tempfile.TemporaryDirectory(prefix=".check-",dir=base) as temporary:
                check=Path(temporary)/"package";check.mkdir()
                extract(ROOT/"vendor/runtime.zip",check,item["payload_sha256"])
                if digest(check)!=digest(package): raise ValueError("Unreceipted payload is incomplete; preserve it and inspect")
        receipt={"payload_sha256":item["payload_sha256"],"package_digest":digest(package)}
        if item["kind"]!="python": receipt["node"]=executable
        if item["kind"]=="python":
            interpreter=base/"venv/Scripts/python.exe"
            if not interpreter.exists(): create_venv(base/"venv")
            result=subprocess.run([str(interpreter),"-I","-X","utf8","-B","-m","pip","install",
                "--no-index","--no-compile","--disable-pip-version-check","--require-hashes","--find-links",str(package/"wheels"),
                "-r",str(package/"requirements.lock")],stdout=sys.stderr,env=child_env(home),timeout=360,**venv_process_options())
            if result.returncode: raise ValueError("Offline Python dependencies did not prepare; runtime remains unready")
            receipt["site_digest"]=digest(base/"venv/Lib/site-packages")
        atomic(base/"ready.json",receipt)
        return {"changed":True,**status(home),"native_client_config_changed":False,"panel_installed":False}


def panel(home):
    with mutation(home):
        if not status(home)["prepared"]: raise ValueError("Prepare the verified runtime first")
        item=descriptor();source=runtime(home)/"package"/item["panel"]
        if item["panel_type"]=="uxp":
            return {"panel_type":"uxp","manifest":str(source/"manifest.json"),"installed":False,
                    "user_action_required":"Load this manifest using Adobe UXP Developer Tool, then open the Photoshop MCP panel and authorize the workspace folder", "native_client_config_changed":False}
        result=activate_cep_panel(source,item)
        if item["id"]=="adobe-after-effects":
            config=Path.home()/".surehand/ae/config.json"
            if not config.exists() and not (Path.home()/".aemcp/config.json").exists():
                atomic(config,{"token":secrets.token_hex(24),"bridgePort":8765,"httpPort":8766,"permissions":{"mode":"full"}})
        return result


def companion(home):
    """Explicit additional-panel installation; MCP startup never calls this."""
    with mutation(home):
        if not status(home)["prepared"]: raise ValueError("Prepare the verified runtime first")
        item=descriptor();package=runtime(home)/"package"
        companions=item.get("companion_panels",[])
        if not isinstance(companions,list): raise ValueError("Invalid companion panel descriptor")
        results=[]
        for component in companions:
            if not isinstance(component,dict): raise ValueError("Invalid companion panel descriptor")
            relative=PurePosixPath(component.get("panel",""))
            if not relative.parts or relative.is_absolute() or ".." in relative.parts:
                raise ValueError("Invalid companion panel path")
            source=package.joinpath(*relative.parts)
            if not source.resolve().is_relative_to(package.resolve()) or not source.is_dir():
                raise ValueError("Companion panel is missing or outside its verified package")
            profile={**item,**component,"id":item["id"]+"-companion"}
            results.append({"panel_id":profile["panel_id"],**activate_cep_panel(source,profile)})
        return {"companions":results,"changed":any(r["changed"] for r in results),
                "native_client_config_changed":False,"original_panel_changed":False,
                "host_loaded":"unknown; explicitly load and verify the companion"}


def activate_cep_panel(source,item):
        """Copy one explicitly selected panel with the existing backup/restore rules."""
        if os.name!="nt": raise ValueError("This panel installer targets Windows")
        panel_id=item.get("panel_id","")
        if (not isinstance(panel_id,str) or not panel_id or panel_id in (".","..")
                or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-" for c in panel_id)):
            raise ValueError("Invalid CEP panel identity")
        cep=Path(os.environ.get("APPDATA",str(Path.home()/"AppData/Roaming")))/"Adobe/CEP"
        extensions=cep/"extensions";extensions.mkdir(parents=True,exist_ok=True)
        target=extensions/item["panel_id"]
        if target.is_symlink() or (hasattr(target,"is_junction") and target.is_junction()):
            raise ValueError("Panel target is a link/junction; preserve it and inspect the existing setup")
        if not target.resolve().is_relative_to(extensions.resolve()): raise ValueError("Panel target escapes CEP root")
        ignored={"src","node_modules",".debug",".tsbuildinfo",".git"}
        files=[p for p in source.rglob("*") if p.is_file() and not any(s in ignored for s in p.relative_to(source).parts)]
        matches=target.is_dir() and all((target/p.relative_to(source)).is_file() and
            hashlib.sha256((target/p.relative_to(source)).read_bytes()).digest()==hashlib.sha256(p.read_bytes()).digest() for p in files)
        changed=not matches
        backup=None
        if changed:
            staging=cep/"codex-toolbox-staging";staging.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=item["id"]+"-",dir=staging) as temporary:
                stage=Path(temporary)/"panel";stage.mkdir()
                for file in files:
                    destination=stage/file.relative_to(source);destination.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copy2(file,destination)
                connection=target/"connection.json"
                if item["id"]=="adobe-illustrator" and connection.is_file(): shutil.copy2(connection,stage/"connection.json")
                if target.exists():
                    backups=cep/"codex-toolbox-backups";backups.mkdir(exist_ok=True)
                    backup=backups/(item["panel_id"]+"-"+secrets.token_hex(8))
                    os.replace(target,backup)
                try: os.replace(stage,target)
                except OSError:
                    if backup is not None and not target.exists(): os.replace(backup,target)
                    raise ValueError("Panel activation failed; close the host before retrying; prior files restored where possible") from None
        if item.get("csxs"):
            import winreg
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER,"Software\\Adobe\\CSXS."+item["csxs"]) as key:
                winreg.SetValueEx(key,"PlayerDebugMode",0,winreg.REG_SZ,"1")
        return {"panel_installed":True,"changed":changed,"backup":str(backup) if backup else None,
                "host_restart_required":True,"host_loaded":"unknown; open the panel and verify",
                "native_client_config_changed":False}


def run_mcp(home, *, broker=False):
    if broker:
        import host
        if not status(home)["prepared"]:
            return host.serve(descriptor()["id"])
    elif not status(home)["prepared"]: raise ValueError("Adobe runtime is not prepared or has changed; run main.py prepare after an installation request")
    item=descriptor();base=runtime(home)
    command=([str(base/"venv/Scripts/python.exe"),"-I","-X","utf8","-B","-m",item["entry"],"--embedded"]
             if item["kind"]=="python" else [node(json.loads((base/"ready.json").read_text(encoding="utf-8")).get("node")),str(base/"package"/item["entry"])])
    data=Path(home)/"data"/item["id"];data.mkdir(parents=True,exist_ok=True)
    process_options=venv_process_options() if item["kind"]=="python" else {"creationflags":NO_WINDOW}
    if broker:
        return host.serve(item["id"], command, cwd=data, env=child_env(home), stderr=sys.stderr, **process_options)
    return subprocess.call(command,cwd=data,env=child_env(home),
                           stdin=sys.stdin,stdout=sys.stdout,stderr=sys.stderr,**process_options)


def gui(home):
    import queue
    import tkinter as tk
    from tkinter import ttk
    root=tk.Tk();root.title(descriptor()["display_name"])
    root.geometry("740x330")
    text=tk.Text(root,wrap="word",height=13);text.pack(fill="both",expand=True,padx=12,pady=12)
    buttons=[];messages=queue.Queue();busy=False
    def show(value):
        text.delete("1.0","end");text.insert("end",json.dumps(value,ensure_ascii=False,indent=2))
    def action(function):
        nonlocal busy
        if busy:return
        busy=True
        for button in buttons:button.configure(state="disabled")
        show({"status":"处理中，请勿重复操作"})
        def worker():
            try:messages.put(function(home))
            except Exception as error:messages.put({"error":str(error)})
        threading.Thread(target=worker,daemon=True).start()
    def poll():
        nonlocal busy
        try:
            show(messages.get_nowait());busy=False
            for button in buttons:button.configure(state="normal")
        except queue.Empty:pass
        root.after(100,poll)
    frame=ttk.Frame(root);frame.pack(pady=8)
    actions=[("检查状态",status),("准备隔离运行环境",prepare),("安装或载入所选面板",panel)]
    from host import invoke
    actions.append(("打开应用",lambda _:invoke(descriptor()["id"], True)))
    if descriptor().get("companion_panels"):
        actions.append(("安装所选附加面板",companion))
    for label,function in actions:
        button=ttk.Button(frame,text=label,command=lambda f=function:action(f));button.pack(side="left",padx=8);buttons.append(button)
    show(status(home));poll();root.mainloop()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home",type=Path,default=default_home())
    parser.add_argument("action",nargs="?",choices=["status","prepare","panel","companion","mcp","open-app","app-status"])
    args=parser.parse_args()
    if args.action is None:return gui(args.home)
    if args.action=="mcp":return run_mcp(args.home, broker=True)
    if args.action in ("open-app", "app-status"):
        from host import invoke
        result = invoke(descriptor()["id"], args.action=="open-app")
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["state"] in ("window_observed","process_running","not_observed") else 1
    print(json.dumps({"ok":True,"result":{"status":status,"prepare":prepare,"panel":panel,"companion":companion}[args.action](args.home)},ensure_ascii=False))
    return 0


if __name__=="__main__":
    if hasattr(sys.stdout,"reconfigure"):sys.stdout.reconfigure(encoding="utf-8")
    try:raise SystemExit(main())
    except (ValueError,OSError,KeyError) as error:
        print(json.dumps({"ok":False,"error":str(error)},ensure_ascii=False),file=sys.stderr)
        if len(sys.argv)==1 and sys.stdin.isatty():input("按 Enter 关闭...")
        raise SystemExit(1)
