"""Resolve local Windows App Paths registrations without running shortcuts or a shell."""
import os
from pathlib import Path

from .backend import plain


def registrations():
    if os.name != "nt":
        return
    import winreg

    root = r"Software\Microsoft\Windows\CurrentVersion\App Paths"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, root, 0, winreg.KEY_READ | view) as key:
                    for index in range(winreg.QueryInfoKey(key)[0]):
                        try:
                            name = winreg.EnumKey(key, index)
                            with winreg.OpenKey(key, name) as registration:
                                value, kind = winreg.QueryValueEx(registration, None)
                            if kind == winreg.REG_EXPAND_SZ:
                                value = winreg.ExpandEnvironmentStrings(value)
                            if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                                yield name, value.strip().strip('"')
                        except OSError:
                            continue
            except OSError:
                continue


def find_apps(query):
    if not isinstance(query, str) or not query.strip() or len(query) > 160 or '\0' in query:
        raise ValueError("APP_NAME_REQUIRED")
    query = query.strip().casefold().removesuffix('.exe')
    if not query:
        raise ValueError("APP_NAME_REQUIRED")
    matches = {}
    for name, value in registrations():
        if query not in name.casefold() or not name.lower().endswith('.exe'):
            continue
        candidate = Path(value)
        if not candidate.is_absolute() or value.startswith(('\\', '/')) or candidate.suffix.lower() != '.exe':
            continue
        try:
            path = plain(candidate)
            if path.is_file():
                matches[name.casefold(), path] = {'app_name': name, 'executable': str(path)}
        except (OSError, ValueError):
            continue
    rows = sorted(matches.values(), key=lambda row: (row['app_name'].casefold(), row['executable']))
    return {'apps': rows[:50], 'truncated': len(rows) > 50, 'source': 'Windows App Paths'}


def resolve_app(name):
    result = find_apps(name)
    exact = [row for row in result['apps']
             if row['app_name'].casefold().removesuffix('.exe') == name.strip().casefold().removesuffix('.exe')]
    if not exact:
        raise ValueError('APP_NOT_REGISTERED: use a verified executable path')
    if len(exact) != 1 or result['truncated']:
        raise ValueError('APP_NAME_AMBIGUOUS: use a verified executable path')
    return exact[0]['executable']
