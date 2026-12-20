"""Explicit offline preparation for the existing Windows x64 Python 3.12."""
from pathlib import Path
import hashlib,json,os,platform,subprocess,sys,venv
from .state import atomic,lock
ROOT=Path(__file__).resolve().parents[1]
def location(home):return Path(home)/'runtime'/hashlib.sha256((ROOT/'requirements.lock').read_bytes()).hexdigest()[:20]
def interpreter(home):return location(home)/'venv/Scripts/python.exe'
def site_hash(folder):
 h=hashlib.sha256()
 for p in sorted(Path(folder).rglob('*')):
  if '__pycache__' in p.parts or p.suffix=='.pyc':continue
  if p.is_symlink() or hasattr(p,'is_junction') and p.is_junction():raise ValueError('Runtime links are not supported')
  if p.is_file():h.update(p.relative_to(folder).as_posix().encode()+b'\0');h.update(hashlib.sha256(p.read_bytes()).digest())
 return h.hexdigest()
def status(home):
 base=location(home)
 try:
  receipt=json.loads((base/'ready.json').read_text())
  ready=receipt['requirements_sha256']==hashlib.sha256((ROOT/'requirements.lock').read_bytes()).hexdigest() and receipt['site_hash']==site_hash(base/'venv/Lib/site-packages') and interpreter(home).is_file()
 except (OSError,ValueError,KeyError):ready=False
 return {'prepared':bool(ready),'native_registered':'check the toolbox manager separately','session_tools_loaded':'not inferred from prepared status'}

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
 if os.name!='nt' or sys.version_info[:2]!=(3,12) or platform.machine().lower() not in ('amd64','x86_64'):raise ValueError('This offline wheel release requires Windows x64 Python 3.12')
 with lock(home):
  if status(home)['prepared']:return {'changed':False,**status(home)}
  base=location(home);envdir=base/'venv'
  if envdir.exists():raise ValueError('Existing runtime is incomplete or changed; preserve it for inspection instead of overwriting/executing it')
  base.mkdir(parents=True,exist_ok=True);create_venv(envdir)
  env={k:v for k,v in os.environ.items() if k.upper() not in ('PYTHONPATH','PYTHONHOME')};env.update(PYTHONDONTWRITEBYTECODE='1',PIP_NO_INDEX='1',PIP_CONFIG_FILE=os.devnull)
  process=subprocess.run([str(interpreter(home)),'-I','-X','utf8','-B','-m','pip','install','--no-index','--no-compile','--disable-pip-version-check','--require-hashes','--find-links',str(ROOT/'vendor/wheels'),'-r',str(ROOT/'requirements.lock')],env=env,stdout=sys.stderr,timeout=300,**venv_process_options())
  if process.returncode:raise ValueError('Offline SSH dependencies did not prepare; no ready receipt was written')
  atomic(base/'ready.json',{'requirements_sha256':hashlib.sha256((ROOT/'requirements.lock').read_bytes()).hexdigest(),'site_hash':site_hash(envdir/'Lib/site-packages')})
  return {'changed':True,**status(home)}
