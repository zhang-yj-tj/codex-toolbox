"""Adapt the frozen Surehand server and add the independently signed CEP peer.

Usage: python direct/pack_runtime.py <signed-companion.zxp>
Sign and verify the isolated extension source with Adobe ZXPSignCmd before invoking.
No upstream signed panel or source archive is changed.
"""
from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DIRECT = ROOT / 'direct'
RUNTIME = ROOT / 'vendor' / 'runtime.zip'
IMPORT = 'import {registerDirectTools as registerCodexAeDirectTools} from "./server-direct.mjs";\n'
CORE = 'var CORE_TOOLS=new Set(['
TOOLS = '"ae_cep_status","ae_cep_extensions","ae_cep_open_extension","ae_cep_call","ae_native_effects_status",'
REGISTER = 'const catalog=applyProfile(server,profile);registerCoreTools(server);'
DIRECT_REGISTER = 'registerCodexAeDirectTools(server,{z:external_exports,configPath,loadConfig,listInstances});'


def patch_server(data: bytes) -> bytes:
    source = data.decode('utf-8')
    # Reapplying is safe, but only the reviewed minified 1.4.1 anchors are accepted.
    shebang, separator, source = source.partition('\n')
    if shebang != '#!/usr/bin/env node' or not separator:
        raise ValueError('Surehand bundle shebang changed')
    if not source.startswith(IMPORT):
        if source.count(CORE) != 1 or source.count(REGISTER) != 1:
            raise ValueError('Surehand bundle changed: review the actual registration anchors')
        source = IMPORT + source.replace(CORE, CORE + TOOLS).replace(REGISTER, REGISTER + DIRECT_REGISTER)
    elif source.count(CORE + TOOLS) != 1 or source.count(REGISTER + DIRECT_REGISTER) != 1:
        raise ValueError('Existing direct adaptation does not match the reviewed patch')
    return (shebang + separator + source).encode('utf-8')


def pack(signed: Path) -> None:
    with zipfile.ZipFile(signed) as panel:
        contents = {entry.filename: panel.read(entry) for entry in panel.infolist() if not entry.is_dir()}
    expected = {file.relative_to(DIRECT/'cep-direct').as_posix(): file.read_bytes()
                for file in (DIRECT/'cep-direct').rglob('*') if file.is_file()}
    for name, data in expected.items():
        if contents.get(name) != data:
            raise ValueError(f'Signed package differs from reviewed companion source: {name}')
    if set(contents) != set(expected) | {'mimetype', 'META-INF/signatures.xml'}:
        raise ValueError('Signed companion package contains an unexpected file')
    target = RUNTIME.with_suffix('.new.zip')
    with zipfile.ZipFile(RUNTIME) as old, zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as new:
        for entry in old.infolist():
            if entry.filename.startswith('cep-direct/') or entry.filename == 'server-direct.mjs':
                continue
            data = old.read(entry)
            new.writestr(entry, patch_server(data) if entry.filename == 'server.mjs' else data)
        for name, data in {'server-direct.mjs': (DIRECT/'server-direct.mjs').read_bytes(),
                           **{f'cep-direct/{key}': value for key, value in contents.items()}}.items():
            entry = zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            new.writestr(entry, data)
    target.replace(RUNTIME)
    sha = hashlib.sha256(RUNTIME.read_bytes()).hexdigest()
    with zipfile.ZipFile(RUNTIME) as archive:
        count = len(archive.infolist())
        total = sum(entry.file_size for entry in archive.infolist())
    for filename, changes in (
        ('adapter.json', {'payload_sha256': sha, 'companion_panels': [{'panel':'cep-direct','panel_id':'org.codextoolbox.ae.direct','csxs':None}]}),
        ('UPSTREAM.json', {'runtime_sha256': sha, 'runtime_files': count, 'runtime_unpacked_bytes': total}),
    ):
        path = ROOT / filename
        value = json.loads(path.read_text(encoding='utf-8'))
        value.update(changes)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    pack(Path(sys.argv[1]))
