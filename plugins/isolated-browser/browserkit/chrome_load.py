"""Bounded, current-user Chrome/Edge extension registration diagnostics.

The persisted preferences describe an extension's registered directory, not the
running worker or its authentication state. Never inspect Chrome cookie, login,
history, extension storage, or other browser databases.
"""
from pathlib import Path, PureWindowsPath
import json
import os
import re
import stat


MAX_PREFERENCE_BYTES = 8 * 1024 * 1024
MAX_PROFILE_CANDIDATES = 16
VERSION = re.compile(r'[0-9]{1,9}(?:\.[0-9]{1,9}){1,3}')
PERSISTENT_RELEASE = re.compile(r'[0-9]{1,9}(?:\.[0-9]{1,9}){1,3}-[0-9a-f]{64}')
PROFILE = re.compile(r'Default|Profile [0-9]+')
MISSING = 'missing_cached_extension'
MISSING_HINT = 'CHROME_DEFAULT_EXTENSION_PATH_MISSING'


def local_windows_path(raw):
    """Lexical validation only, before touching any potentially untrusted path."""
    if not isinstance(raw, str) or not re.match(r'^[A-Za-z]:[\\/]', raw):
        raise ValueError('Not an absolute local Windows path')
    components = re.split(r'[\\/]', raw[3:])
    if any(not part or part in {'.', '..'} or part.endswith((' ', '.')) or
           re.search(r'[\x00-\x1f:<>"|?*]', part) for part in components):
        raise ValueError('Untrusted Windows path')
    return PureWindowsPath(raw)


def local_state(path, *, directory=False):
    """Inspect a trusted path from the drive root; only absence is definitive."""
    for candidate in (*reversed(path.parents), path):
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            return False
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('Linked directories are not inspected')
        expected_directory = directory or candidate != path
        if (expected_directory and not stat.S_ISDIR(info.st_mode)) or (not expected_directory and not stat.S_ISREG(info.st_mode)):
            raise ValueError('Unexpected file type')
    return True


def unique_object(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError('Ambiguous preference keys')
    return value


def preferences(path):
    if not local_state(path):
        return None
    with path.open('rb') as stream:
        raw = stream.read(MAX_PREFERENCE_BYTES + 1)
    if len(raw) > MAX_PREFERENCE_BYTES:
        raise ValueError('Preference file exceeds diagnostic limit')
    value = json.loads(raw, object_pairs_hook=unique_object)
    if not isinstance(value, dict):
        raise ValueError('Unexpected preference shape')
    return value


def fixed_entry(value, extension_id):
    if value is None:
        return {}
    extensions = value.get('extensions', {})
    if not isinstance(extensions, dict):
        raise ValueError('Invalid extensions metadata')
    settings = extensions.get('settings', {})
    if not isinstance(settings, dict):
        raise ValueError('Invalid extension settings')
    entry = settings.get(extension_id, {})
    if not isinstance(entry, dict):
        raise ValueError('Invalid fixed extension registration')
    fields = {}
    if 'location' in entry:
        if type(entry['location']) is not int:
            raise ValueError('Invalid location')
        fields['location'] = entry['location']
    if 'path' in entry:
        fields['path'] = local_windows_path(entry['path'])
    return fields


def registered_path(profile, extension_id):
    found = {}
    for filename in ('Secure Preferences', 'Preferences'):
        entry = fixed_entry(preferences(profile / filename), extension_id)
        if any(field in found and found[field] != value for field, value in entry.items()):
            raise ValueError('Conflicting extension entries')
        found.update(entry)
    if found.get('location') == 4:  # Chromium's unpacked ManifestLocation.
        return found.get('path')
    return None


def path_result(path, state, **fields):
    exists = local_state(path, directory=True)
    manifest_exists = exists and local_state(path / 'manifest.json')
    if manifest_exists and state == 'persistent_path_present' and PERSISTENT_RELEASE.fullmatch(path.parent.name):
        # The registered directory can outlive several package upgrades.
        # Report only a version that agrees with the retained manifest, never
        # a path, an extension's private state, or a claim about its worker.
        version = path.parent.name.partition('-')[0]
        manifest = preferences(path / 'manifest.json')
        if manifest and manifest.get('version') == version:
            fields['registered_extension_version'] = version
    return {'state': state if exists and manifest_exists else MISSING,
            'directory_exists': exists, 'manifest_exists': manifest_exists, **fields}


def inspect_chrome_registration(plugin_root, prepared_path, extension_id):
    return inspect_chromium_registration(plugin_root, prepared_path, extension_id, browser='chrome')


def inspect_chromium_registration(plugin_root, prepared_path, extension_id, *, browser):
    """Only an unambiguous fixed-ID record in the standard current-user profile.

    In particular, the directory referenced by Chrome may differ from the
    persistent directory prepared by the plugin. Do not follow custom paths.
    """
    if browser not in {'chrome', 'edge'}:
        raise ValueError('Unsupported Chromium registration diagnostic')
    result = {'state': 'unknown', 'profile_count': None, 'evidence': browser + '_preferences',
              'source_binding_verified': False}
    if os.name != 'nt' or not os.environ.get('LOCALAPPDATA'):
        return result
    try:
        # Derive this package's own cache root from the actual running entry;
        # source checkouts and non-Codex paths do not inspect personal Chrome.
        package = local_windows_path(str(plugin_root))
        if not VERSION.fullmatch(package.name) or tuple(part.lower() for part in package.parts[-5:-1]) != (
                'plugins', 'cache', 'codex-toolbox', 'isolated-browser'):
            return result
        cache = Path(plugin_root).parent
        prepared = local_windows_path(str(prepared_path))
        family = ('Google', 'Chrome') if browser == 'chrome' else ('Microsoft', 'Edge')
        base = Path(str(local_windows_path(os.environ['LOCALAPPDATA']))) / Path(*family) / 'User Data'
        state = preferences(base / 'Local State')
        if not state or not isinstance(state.get('profile'), dict):
            return result
        profiles = state['profile'].get('info_cache')
        if not isinstance(profiles, dict) or len(profiles) > MAX_PROFILE_CANDIDATES:
            return result
        result['profile_count'] = len(profiles)
        # The native binding identifies an extension installation, not the
        # Chrome profile name. Multiple profiles are therefore ambiguous.
        if len(profiles) != 1 or not all(isinstance(entry, dict) for entry in profiles.values()):
            return result
        name, = profiles
        if not PROFILE.fullmatch(name):
            return result
        active = state['profile'].get('last_active_profiles')
        if active is not None and (not isinstance(active, list) or any(item != name for item in active)):
            return result
        registered = registered_path(base / name, extension_id)
        if registered == prepared:
            detail = path_result(Path(prepared_path), 'persistent_path_present', path_kind='prepared_persistent')
            if detail['state'] == MISSING:
                return result | detail | {'state': 'unknown'}
            return result | detail
        if registered is None:
            return result
        # A normal extension update preserves old version-and-digest copies.
        # Their former registered path may still be in use and is a static
        # observation, not advice to reinstall a currently connected extension.
        if (registered.parent.parent == prepared.parent.parent and registered.name == 'chromium' and
                PERSISTENT_RELEASE.fullmatch(registered.parent.name) and PERSISTENT_RELEASE.fullmatch(prepared.parent.name)):
            retained = Path(prepared_path).parent.parent / registered.parent.name / 'chromium'
            detail = path_result(retained, 'persistent_path_present', path_kind='retained_persistent')
            return result | detail | ({'state': 'unknown'} if detail['state'] == MISSING else {})
        # The registered path is untrusted. Match the exact cache layout
        # lexically, then build the probe path from the trusted package root.
        if (registered.parent.parent != package.parent or registered.name.lower() != 'extension' or
                not VERSION.fullmatch(registered.parent.name)):
            return result
        version = registered.parent.name
        return result | path_result(cache / version / 'extension', 'cached_path_present',
                                    path_kind='versioned_plugin_cache', cache_version=version)
    except (OSError, ValueError, TypeError, RecursionError):
        return result
