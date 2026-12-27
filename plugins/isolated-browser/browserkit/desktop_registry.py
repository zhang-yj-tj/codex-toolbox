"""Read the ordinary desktop view of a current-user native messaging host.

An MSIX process and its children can see their own registry writes while a
desktop browser sees a missing host. StdRegProv reads the same user's loaded
hive independently. No service, administrator privileges or policy edits.
"""
import ctypes
import json
from pathlib import Path, PureWindowsPath
import re
import subprocess


def package_home(path):
    # Child processes can be redirected even without a package identity.
    parts = tuple(part.lower() for part in PureWindowsPath(path).parts)
    return any(parts[i:i+3] == ('appdata', 'local', 'packages') and
               parts[i+4:i+6] == ('localcache', 'local') for i in range(len(parts)-5))


def system_shell():
    buf = ctypes.create_unicode_buffer(32768)
    if not 0 < ctypes.WinDLL('kernel32', use_last_error=True).GetSystemDirectoryW(buf, len(buf)) < len(buf):
        raise OSError('Windows system directory unavailable')
    return str(Path(buf.value) / 'WindowsPowerShell/v1.0/powershell.exe')


# Fixed program. The only data passed in is an allowlisted host key, its
# manifest and the preparation flag. No registry content is returned.
_CHECK = r"""
$ErrorActionPreference = 'Stop'
$request = [Console]::In.ReadToEnd() | ConvertFrom-Json
$sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$key = @{hDefKey=[uint32]2147483651;sSubKeyName=($sid + '\' + $request.key)}
function Invoke-HostRegistryMethod($method, $arguments) {
    Invoke-CimMethod -Namespace root/default -ClassName StdRegProv -MethodName $method -Arguments $arguments
}
function Get-HostRegistration {
    $info = Invoke-HostRegistryMethod EnumValues $key
    if ($info.ReturnValue -eq 2) {return 'missing'}
    if ($info.ReturnValue -ne 0) {return 'unreadable'}
    # EnumValues can omit the unnamed default even for a populated key.
    $value = Invoke-HostRegistryMethod GetStringValue ($key + @{sValueName=''})
    if ($value.ReturnValue -in @(1,2)) {return 'conflict'}
    if ($value.ReturnValue -ne 0) {return 'unreadable'}
    if (-not [String]::Equals($value.sValue, $request.manifest, [StringComparison]::OrdinalIgnoreCase)) {return 'conflict'}
    return 'registered'
}
$status = Get-HostRegistration
if ($request.prepare -and $status -eq 'missing') {
    $created = Invoke-HostRegistryMethod CreateKey $key
    if ($created.ReturnValue -ne 0) {return 'unreadable'}
    $empty = Invoke-HostRegistryMethod EnumValues $key
    $children = Invoke-HostRegistryMethod EnumKey $key
    if ($empty.ReturnValue -ne 0 -or $children.ReturnValue -ne 0) {return 'unreadable'}
    $prior = Invoke-HostRegistryMethod GetStringValue ($key + @{sValueName=''})
    # A newly created key has no unnamed value. StdRegProv returns 1 for
    # this case on Windows 11. An existing empty key is never taken over.
    if ($children.sNames.Count -ne 0 -or $empty.sNames.Count -ne 0 -or
        $prior.ReturnValue -notin @(1,2) -or $null -ne $prior.sValue) {return (Get-HostRegistration)}
    $saved = Invoke-HostRegistryMethod SetStringValue ($key + @{sValueName='';sValue=$request.manifest})
    if ($saved.ReturnValue -ne 0) {return 'unreadable'}
    $status = Get-HostRegistration
}
return $status
"""


def desktop_registration(key, manifest, *, prepare=False):
    from .native import HOST_NAMESPACE, owned_manifest, registry_keys, selectable_browsers
    browser = key.rpartition('.')[2]
    namespace = key.rpartition('\\')[2].rpartition('.')[0]
    if (namespace != HOST_NAMESPACE or browser not in selectable_browsers() or
            key not in registry_keys(browser, namespace) or type(prepare) is not bool or
            not manifest.is_absolute() or not re.fullmatch('[A-Za-z]:', manifest.drive) or
            manifest.parts[-4:] != ('native-messaging', namespace, browser, 'host-manifest.json')):
        raise ValueError('NATIVE_REGISTRATION_INVALID')
    if prepare and not owned_manifest(manifest, browser, namespace):
        raise ValueError('NATIVE_REGISTRATION_CONFLICT')
    data = json.dumps({'key': key, 'manifest': str(manifest), 'prepare': prepare}).encode('ascii')
    try:
        result = subprocess.run([system_shell(), '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', _CHECK],
                                input=data, capture_output=True, timeout=8,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return 'unreadable'
    state = result.stdout.strip()
    if result.returncode or state not in {b'registered', b'missing', b'conflict', b'unreadable'}:
        return 'unreadable'
    return state.decode('ascii')
