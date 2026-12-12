#!/usr/bin/env python3
"""Manage only PanelPlay's own local processes; never touch the original install."""
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler, getproxies

ROOT=Path(__file__).resolve().parents[1]
RUNTIME=ROOT/'.runtime'
STATE=RUNTIME/'processes.json'
SERVICES={
    'studio-backend':(5103,ROOT/'studio/backend/app.py',ROOT/'studio/backend/.venv/bin/python','/api/health'),
    'studio-frontend':(8100,ROOT/'studio/serve_frontend.py',ROOT/'studio/backend/.venv/bin/python','/'),
    'player':(8101,ROOT/'player/backend/app.py',ROOT/'player/.venv/bin/python','/api/health'),
}


def read():
    try:return json.loads(STATE.read_text())
    except (OSError,ValueError):return {}


def alive(name,pid):
    try:
        command=subprocess.check_output(['ps','-p',str(pid),'-o','command='],text=True,stderr=subprocess.DEVNULL)
        return str(SERVICES[name][1]) in command
    except (OSError,subprocess.CalledProcessError):return False


def healthy(port,path):
    try:
        with build_opener(ProxyHandler({})).open(f'http://127.0.0.1:{port}{path}',timeout=2) as response:return response.status==200
    except Exception:return False


def player_environment(env):
    """Pin the current system proxy into this background service's environment.

    GUI system proxy settings may change independently of the long-lived Python
    process. Explicit env values also avoid worker-thread proxy discovery issues.
    Preserve user-supplied proxy choices and always bypass proxies for local APIs.
    """
    result=env.copy()
    discovered=getproxies()
    for scheme in ('http','https'):
        key=scheme.upper()+'_PROXY'
        if not result.get(key) and not result.get(key.lower()) and discovered.get(scheme):
            result[key]=discovered[scheme]
    exclusions=result.get('NO_PROXY',result.get('no_proxy','')).split(',')
    result['NO_PROXY']=','.join(dict.fromkeys([item.strip() for item in exclusions if item.strip()]+['localhost','127.0.0.1','::1']))
    result['no_proxy']=result['NO_PROXY']
    return result


def stop():
    pids=read()
    for name,pid in pids.items():
        if name in SERVICES and alive(name,pid):
            os.killpg(pid,signal.SIGTERM)
    for _ in range(50):
        if not any(name in SERVICES and alive(name,pid) for name,pid in pids.items()):break
        time.sleep(.1)
    STATE.unlink(missing_ok=True)
    print('PanelPlay 已停止。分镜、照片与生成结果均保留。')


def start():
    RUNTIME.mkdir(exist_ok=True)
    pids=read()
    env=os.environ.copy()
    env['PATH']='/usr/local/bin:/opt/homebrew/bin:'+env.get('PATH','/usr/bin:/bin')
    env.update(PANELPLAY_DATA_DIR=str(ROOT/'data'),COMICBRAIN_ROOT=str(ROOT/'data/studio-workspace'),
               COMIC_IMAGE_DIR=str(ROOT/'data/studio-workspace/images'),HOST='127.0.0.1',PORT='5103',FRONTEND_PORT='8100',
               COMIC_API_BASE_URL='http://localhost:5103/api',PLAYER_PORT='8101',FLASK_DEBUG='0',PYTHONUNBUFFERED='1')
    for name,(port,script,python,path) in SERVICES.items():
        if name in pids and alive(name,pids[name]):continue
        with socket.socket() as probe:
            if probe.connect_ex(('127.0.0.1',port))==0:
                raise SystemExit(f'端口 {port} 被其他程序占用，未启动 {name}。')
    for project in ['studio/backend','player']:
        python=ROOT/project/'.venv/bin/python'
        if not python.exists():
            subprocess.run(['uv','sync','--frozen'],cwd=ROOT/project,env=env,check=True)
    for name,(port,script,python,path) in SERVICES.items():
        if name in pids and alive(name,pids[name]):continue
        with (RUNTIME/(name+'.log')).open('ab') as log:
            service_env=player_environment(env) if name=='player' else env
            process=subprocess.Popen([str(python),str(script)],cwd=script.parent,env=service_env,
                                     stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        pids[name]=process.pid
        STATE.write_text(json.dumps(pids))
    for _ in range(90):
        if all(healthy(port,path) for port,_,_,path in SERVICES.values()):
            print('分镜创作：http://localhost:8100')
            print('复仇漫画：http://localhost:8101')
            print('数据目录：'+str(ROOT/'data'))
            if '--no-open' not in sys.argv:
                subprocess.run(['open','http://localhost:8100','http://localhost:8101'],check=True)
            return
        if any(not alive(name,pids[name]) for name in SERVICES):break
        time.sleep(.5)
    raise SystemExit('部分服务未就绪，请查看 '+str(RUNTIME)+' 内的日志。')


if __name__=='__main__':
    if 'stop' in sys.argv:stop()
    elif 'status' in sys.argv:
        for name,(port,_,_,path) in SERVICES.items():print(name, 'running' if healthy(port,path) else 'stopped',port)
    else:start()
