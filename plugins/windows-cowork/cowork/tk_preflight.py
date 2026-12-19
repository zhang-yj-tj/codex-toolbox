"""Bounded check of direct Python/Tk entry points, never import the target."""
import ast
import re
import warnings

from .backend import plain

_LIMIT = 512 * 1024
_UNSAFE = ("SHARED_TK_STARTUP_UNSAFE: a raw Tk root can activate before its "
           "first display. For a supported self-owned Tk 8.6 application, "
           "explicitly integrate cowork.tk_host.BackgroundTk; otherwise use "
           "a non-GUI or application-specific interface. Do not retry the same launch.")


def _entry(arguments, directory):
    args = iter(arguments)
    for arg in args:
        if arg.startswith("-c"):
            return arg[2:] or next(args, "")
        if arg.startswith("-m"):
            if (arg[2:] or next(args, "")) in ("tkinter", "tkinter.__main__"):
                raise ValueError(_UNSAFE)
            return None
        if arg in ("-X", "-W", "--check-hash-based-pycs"):
            next(args, None)
            continue
        if arg == "--":
            arg = next(args, "")
        elif arg.startswith("-"):
            continue
        path = directory / arg
        if path.suffix.lower() not in (".py", ".pyw"):
            return None
        # A non-local, linked or uninspectable target is inconclusive. Do not
        # change the launch policy of unrelated applications.
        if str(path).startswith("\\\\"):
            return None
        try:
            path = plain(path)
            if not path.is_file() or path.stat().st_size > _LIMIT:
                return None
            with path.open("rb") as stream:
                code = stream.read(_LIMIT + 1)
            return code if len(code) <= _LIMIT else None
        except (OSError, ValueError):
            return None
    return None


def check_shared_tk(executable, arguments, directory):
    if not re.fullmatch(r"(?:pythonw?|pyw?)(?:[0-9.]+)?\.exe", executable.name, re.I):
        return
    source = _entry(arguments, directory)
    if source is None:
        return
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return
    modules, roots = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(a.asname or a.name for a in node.names if a.name == "tkinter")
        elif isinstance(node, ast.ImportFrom) and node.module == "tkinter":
            roots.update(a.asname or "Tk" for a in node.names if a.name in ("Tk", "*"))

    def raw_root(node):
        return ((isinstance(node, ast.Name) and node.id in roots)
                or (isinstance(node, ast.Attribute) and node.attr == "Tk"
                    and isinstance(node.value, ast.Name) and node.value.id in modules))

    # The original failing wrapper used original = tk.Tk followed by
    # class TestRoot(original). Imports and annotations alone do not map Tk.
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and raw_root(node.value):
            roots.update(t.id for t in node.targets if isinstance(t, ast.Name))
    subclasses = {n.name for n in ast.walk(tree)
                  if isinstance(n, ast.ClassDef) and any(map(raw_root, n.bases))}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and (raw_root(node.func)
                or (isinstance(node.func, ast.Name) and node.func.id in subclasses)):
            raise ValueError(_UNSAFE)
        # A test wrapper can replace the module's Tk constructor before
        # transferring control to the actual GUI in a different module.
        if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Name)
                and node.value.id in subclasses
                and any(isinstance(t, ast.Attribute) and raw_root(t) for t in node.targets)):
            raise ValueError(_UNSAFE)
