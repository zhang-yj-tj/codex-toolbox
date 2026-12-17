"""Isolated, fixed-operation facade over a content-verified bridge package."""
from pathlib import Path
import json,sys


def main():
    request=json.loads(sys.stdin.buffer.read(1024*1024+1))
    package=Path(request['bridge']).resolve()
    sys.path.insert(0,str(package))
    from bridge.engine import Engine
    from bridge.cli import clean
    engine=Engine(request.get('bridge_home'))
    action=request['action']
    if action=='health':
        return {'cli_available':bool(engine.runner.command),'model_called':False}
    if action=='validate':
        result=engine.runner.run(['plugin','validate',request['target'],'--strict'],timeout=45,idle=35)
        return {'valid':result['exit_code']==0,'diagnostic':clean(result['stdout']+result['stderr'])[:3000]}
    if action not in {'list','install','uninstall','enable','disable'}:raise ValueError('Unsupported bridge action')
    return engine.plugin_operation(action,request.get('target'),request.get('request_id'))


if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf8')
    try:print(json.dumps({'ok':True,'result':main()},ensure_ascii=False))
    except (ValueError,OSError,KeyError,TypeError):
        # Provider errors may contain account details or credential arguments.
        print(json.dumps({'ok':False,'error':'AGY_OPERATION_UNAVAILABLE: check the official CLI and bridge; login/configuration were preserved'}))
        raise SystemExit(1)
