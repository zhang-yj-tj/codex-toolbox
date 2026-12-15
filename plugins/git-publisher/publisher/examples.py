"""Derive SQLite structure only, then construct and verify synthetic rows."""
from pathlib import Path
import json,re,sqlite3
from .sanitize import safe,findings,check_sqlite
from .state import atomic,digest

DEMO_MAIN='''"""Double-click to create a synthetic demonstration database beside this script."""
from pathlib import Path
import sqlite3

def main():
    root=Path(__file__).resolve().parent
    target=root/'demo.sqlite3'
    if target.exists():
        print('Demo database already exists; it was not overwritten.')
        return
    connection=sqlite3.connect(target)
    try:
        connection.executescript('PRAGMA foreign_keys=ON;BEGIN;PRAGMA defer_foreign_keys=ON;\\n'+(root/'schema.sql').read_text(encoding='utf-8')+'\\n'+(root/'seed.sql').read_text(encoding='utf-8')+'\\nCOMMIT;')
    finally:
        connection.close()
    print('Synthetic example created: '+str(target))

if __name__=='__main__':
    try:main()
    except Exception as error:
        print('Could not create the demo: '+str(error))
        input('Press Enter to close...')
'''

def quote(value):return '"'+value.replace('"','""')+'"'

def create(root,database,output=None,known_secrets=()):
    root=Path(root).resolve();source=safe(root,database)
    if not source.is_file():raise ValueError('Select an existing SQLite database')
    relative=output or 'examples/demo-'+digest(database)[:8]
    directory=safe(root,relative)
    if directory.exists():raise ValueError('EXAMPLE_EXISTS: inspect/reuse the existing demo; no files were overwritten')
    if any(Path(str(source)+suffix).exists() and Path(str(source)+suffix).stat().st_size for suffix in ('-wal','-journal')):raise ValueError('DATABASE_SNAPSHOT_REQUIRED: select a quiescent SQLite snapshot; no checkpoint or live database write was attempted')
    db=sqlite3.connect(source.as_uri()+'?mode=ro&immutable=1',uri=True)
    try:
        # Only schema metadata; never SELECT application rows.
        tables=db.execute("SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
        if not tables or len(tables)>100:raise ValueError('Unsupported or excessive database schema')
        definitions=[];inserts=[]
        for name,sql in tables:
            if not sql or not sql.lstrip().upper().startswith('CREATE TABLE'):raise ValueError('Virtual/unsupported tables need a purpose-built synthetic fixture')
            columns=db.execute('PRAGMA table_xinfo('+quote(name)+')').fetchall();names=[];values=[]
            for column in columns:
                cid,col,kind,notnull,default,pk,*extra=column
                if default is not None:
                    sql,count=re.subn(r'\bDEFAULT\s+'+re.escape(str(default))+r'(?=\s|,|\)|$)','DEFAULT NULL',sql,flags=re.I)
                    if not count:raise ValueError('SCHEMA_DEFAULT_UNSUPPORTED: supply a sanitized schema; live defaults are never exported')
                if extra and extra[0]:continue
                names.append(quote(col));upper=(kind or '').upper();lower=col.lower()
                if 'INT' in upper or any(x in upper for x in ('REAL','FLOAT','DOUBLE','NUMERIC','DECIMAL','BOOL')) or lower.endswith('_id'):value=1
                elif 'BLOB' in upper:value=b'demo'
                elif 'email' in lower:value='demo@example.invalid'
                elif any(x in lower for x in ('password','passwd','token','secret','credential','cookie')):value='DEMO_DISABLED_NOT_FOR_LOGIN'
                elif any(x in lower for x in ('date','time','created','updated')):value='2000-01-01T00:00:00Z'
                else:value='demo-'+col
                if isinstance(value,bytes):literal="X'64656d6f'"
                elif isinstance(value,int):literal=str(value)
                else:literal="'"+value.replace("'","''")+"'"
                values.append(literal)
            definitions.append(sql.rstrip(';')+';')
            inserts.append('INSERT INTO '+quote(name)+' ('+', '.join(names)+') VALUES ('+', '.join(values)+');')
    finally:db.close()
    contents={'schema.sql':'\n'.join(definitions)+'\n','seed.sql':'-- Synthetic records only; no original application rows\n'+'\n'.join(inserts)+'\n','main.py':DEMO_MAIN,
      'README.md':'# Synthetic SQLite example\n\nDouble-click `main.py` (Python 3.11+) to create `demo.sqlite3` in this directory. Existing files are preserved. Use this path in your local application configuration.\n\nSchema comes from table definitions only. All rows are synthetic; credentials are deliberately disabled. No live rows or database file are distributed.\n'}
    if any(findings(text,key,known_secrets) for key,text in contents.items()):raise ValueError('SCHEMA_CONTAINS_SENSITIVE_LITERAL: prepare a sanitized schema instead; no original rows were read')
    check_sqlite(contents['schema.sql'],contents['seed.sql'])
    config=root/'.git-publisher.json';policy=json.loads(config.read_text(encoding='utf-8')) if config.exists() else {'database_examples':[]}
    if any(e.get('database')==database for e in policy.get('database_examples',[])):raise ValueError('Database already has an example declaration')
    entry={'database':database,'engine':'sqlite','schema':relative+'/schema.sql','seed':relative+'/seed.sql','entrypoint':relative+'/main.py','readme':relative+'/README.md'}
    policy.setdefault('database_examples',[]).append(entry)
    directory.mkdir(parents=True)
    for name,text in contents.items():(directory/name).write_bytes(text.encode())
    atomic(config,policy)
    return {'database':database,'example':relative,'synthetic_only':True,'validated_in_memory':True,'original_database_unchanged':True}
