"""Run the real Hermes primitives inside one account's isolated container."""
import json
from pathlib import Path
import socket
import threading
import shutil
import base64
import io
import tarfile
import os

LOCAL_TOOLS={'terminal','process_manage','read_file','write_file','patch','search_files','execute_code','skills_list','skill_view','skill_manage','manage_catalog','manage_connections'}
REMOTE_TOOLS={'web_search','web_extract','memory','todo_list','session_search','delegate_task','cronjob_manage','vision_analyze','image_generate','video_generate','video_analyze','text_to_speech','browser_navigate','browser_snapshot','browser_click','browser_type','browser_scroll','browser_back','browser_press','browser_get_images','browser_vision','browser_console','browser_cdp','browser_dialog','clarify'}
ready=False
lock=threading.Lock()
original={}
PROXY_ENV=('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy','NO_PROXY','no_proxy')
BUILD_ENV={'CARGO_HOME':'/workspace/.cargo','CARGO_TARGET_DIR':'/workspace/.build/cargo','TMPDIR':'/workspace/.tmp','PLAYWRIGHT_BROWSERS_PATH':'/opt/playwright'}

def configure_network(home):
    os.environ.update(BUILD_ENV)
    Path(BUILD_ENV['TMPDIR']).mkdir(parents=True,exist_ok=True,mode=0o700)
    # These values are transport settings, not credentials. Hermes' native
    # execute_code scrubber admits them only through explicit passthrough.
    for key in PROXY_ENV:os.environ[key]='127.0.0.1,localhost,::1' if key.lower()=='no_proxy' else 'http://127.0.0.1:8080'
    import yaml
    config=home/'config.yaml';cfg=yaml.safe_load(config.read_text()) or {}
    terminal=cfg.setdefault('terminal',{})
    previous=terminal.get('env_passthrough',[])
    allowed=set(previous if isinstance(previous,list) else [])|set(PROXY_ENV)|set(BUILD_ENV)
    if set(previous if isinstance(previous,list) else [])!=allowed:
        terminal['env_passthrough']=sorted(allowed);config.write_text(yaml.safe_dump(cfg,sort_keys=False));config.chmod(0o600)
    from tools.env_passthrough import register_env_passthrough
    register_env_passthrough((*PROXY_ENV,*BUILD_ENV))

def remote(name,args):
    if name in REMOTE_TOOLS:
        import yaml
        cfg=yaml.safe_load(Path('/tmp/home/.hermes/config.yaml').read_text()) or {}
        section={'web_search':'web','web_extract':'web','image_generate':'image_gen','video_generate':'video_gen','text_to_speech':'tts','vision_analyze':'auxiliary'}.get(name)
        settings=cfg.get(section,{}) if section else {}
        configured=isinstance(settings,dict) and any(settings.get(key) for key in ('provider','backend','search_backend','extract_backend'))
        if name.startswith('browser_'):configured=bool(cfg.get('browser',{}).get('cloud_provider'))
        if configured and name in original:return json.dumps(dispatch_original(name,args),ensure_ascii=False)
        name='_shared_'+name
    data=json.dumps({'name':name,'args':args},ensure_ascii=False).encode()+b'\n'
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(330);client.connect('/proxy/tools.sock');client.sendall(data);stream=client.makefile('rb');response=stream.readline(2_000_000)
    result=json.loads(response)
    return json.dumps(result,ensure_ascii=False)

def initialize():
    global ready
    with lock:
        if ready:return
        home=Path('/tmp/home/.hermes');home.mkdir(parents=True,exist_ok=True)
        from dotenv import load_dotenv
        load_dotenv(home/'.env',override=True)
        if not (home/'config.yaml').exists():
            (home/'config.yaml').write_text('model:\n  default: qwen3.6-35b-a3b\n  provider: custom\n  base_url: http://127.0.0.1:8081/v1\n  api_key: private-runtime\nterminal:\n  backend: local\n  cwd: /workspace\n  timeout: 180\nnous:\n  guest: false\ntools:\n  tool_search:\n    enabled: off\nmemory:\n  memory_enabled: true\n')
        configure_network(home)
        seeded=home/'skills-seeded.json'
        for source in (() if seeded.exists() else ('bundled','optional')):
            public=Path('/opt/hermes-skills')/source
            if public.exists():
                for file in public.rglob('*'):
                    if not file.is_file() or not file.resolve().is_relative_to(public.resolve()) or '__pycache__' in file.parts:continue
                    target=home/'skills'/source/file.relative_to(public)
                    if not target.exists():target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(file,target)
        if not seeded.exists():seeded.write_text(json.dumps({'sources':['bundled','optional']}))
        from tools import file_tools,terminal_tool,process_registry,code_execution_tool
        import model_tools
        from tools.registry import registry
        schemas=json.loads(Path('/opt/native-schemas.json').read_text(encoding='utf-8-sig'))
        for name in REMOTE_TOOLS:
            if name not in schemas:continue
            entry=registry.get_entry(name)
            if entry:original[name]=entry
            def handler(args,_name=name,**kwargs):return remote(_name,args)
            registry.register(name=name,toolset='kchat_runtime',schema=schemas[name]['schema'],handler=handler,override=True)
        import rea_mode
        registry.register(name='kchat_rea',toolset='kchat_runtime',
            schema={'name':'kchat_rea','description':rea_mode.TOOL_DESCRIPTION,'parameters':{'type':'object','properties':rea_mode.TOOL_PROPERTIES,'required':['action'],'additionalProperties':False}},
            handler=lambda args,**kwargs:remote('kchat_rea',args),override=True)
        ready=True
        if Path('/proxy/tools.sock').exists():
            snapshot=json.loads(remote('_memory_snapshot',{}))
            notes=snapshot.get('memories',snapshot.get('notes',[]))
            (home/'MEMORY.md').write_text('\n\n'.join(str(note.get('text','')) for note in notes))

def start():
    initialize()
    return {'ready':True,'source':'native_hermes'}

def dispatch_original(name,args):
    initialize()
    entry=original.get(name)
    if not entry:raise ValueError('Outil natif original absent.')
    import inspect,asyncio
    result=entry.handler(args,task_id='kchat-private',session_id='kchat-private')
    if inspect.isawaitable(result):result=asyncio.run(result)
    if isinstance(result,str):
        try:return json.loads(result)
        except json.JSONDecodeError:return {'text':result}
    return result

def cron_tick():
    initialize()
    from cron.scheduler import tick,get_running_job_ids
    tick(verbose=False,sync=False)
    return {'running':list(get_running_job_ids())}

def scheduler_status():
    home=Path('/tmp/home/.hermes')
    jobs=home/'cron/jobs.json'
    if not jobs.exists():return {'enabled':False}
    data=json.loads(jobs.read_text())
    jobs=data.get('jobs',[]) if isinstance(data,dict) else data
    return {'enabled':bool(jobs),'jobs':jobs}

def activity():
    initialize()
    from tools import process_registry
    from cron.scheduler import get_running_job_ids
    live=[]
    for process in process_registry.process_registry.list_sessions('kchat-private'):
        if process.get('status') == 'running':live.append(process)
    return {'running':bool(live or get_running_job_ids())}

def dispatch(name,args):
    initialize()
    if name in REMOTE_TOOLS:
        return json.loads(remote(name,args))
    if name in ('manage_connections','manage_catalog'):
        from types import SimpleNamespace
        from agent.inline_tool_executors import INLINE_TOOL_EXECUTORS,InlineToolContext
        agent=SimpleNamespace(session_id='kchat-private',enabled_toolsets=None,platform='api_server',connection_callback=None)
        context=InlineToolContext(effective_task_id='kchat-private',tool_call_id='private-integration',messages=[])
        result=INLINE_TOOL_EXECUTORS[name](agent,args,context)
        return json.loads(result) if isinstance(result,str) else result
    refresh_mcp()
    from model_tools import handle_function_call
    result=handle_function_call(name,args,task_id='kchat-private',session_id='kchat-private')
    if isinstance(result,str):
        try:return json.loads(result)
        except json.JSONDecodeError:return {'output':result}
    return result

def refresh_mcp():
    from tools.mcp_tool_config import _load_mcp_config
    servers=_load_mcp_config()
    if servers:
        from tools.mcp_tool import register_mcp_servers
        register_mcp_servers(servers)

def catalog(query=''):
    initialize()
    refresh_mcp()
    import model_tools
    from tools.registry import registry
    names=registry.get_all_tool_names();results=[]
    for name in names:
        schema=registry.get_schema(name);toolset=registry.get_toolset_for_tool(name)
        if query and query.casefold() not in (name+' '+schema.get('description','')).casefold():continue
        results.append({'name':name,'toolset':toolset,'available':registry.is_toolset_available(toolset),'schema':schema})
    return {'tools':results,'scope':'private_account_runtime'}

def state_export():
    home=Path('/tmp/home/.hermes');output=io.BytesIO();size=0
    home.mkdir(parents=True,exist_ok=True)
    with tarfile.open(fileobj=output,mode='w:gz') as archive:
        for label,root in [('home',home),('workspace',Path('/workspace'))]:
            for file in root.rglob('*'):
                relative=file.relative_to(root)
                if not file.is_file() or file.is_symlink() or not file.resolve().is_relative_to(root.resolve()):continue
                if '__pycache__' in relative.parts:continue
                if label=='workspace' and any(part in ('.build','.tmp','target','node_modules') for part in relative.parts):continue
                if label=='workspace' and relative.parts[0]=='.cargo' and any(part in ('registry','git') for part in relative.parts[1:]):continue
                if label=='home' and relative.parts[0] in ('cache','logs','generated-images','generated-videos'):continue
                if file.name.endswith(('-wal','-shm')):continue
                size+=file.stat().st_size
                if size>192*1024*1024:raise ValueError('Profil et travail privés supérieurs à 192 Mo ; retirer les ressources lourdes du runtime.')
                if file.suffix in ('.db','.sqlite3'):
                    import sqlite3
                    import tempfile
                    with tempfile.NamedTemporaryFile() as snapshot:
                        with sqlite3.connect(file) as source,sqlite3.connect(snapshot.name) as destination:source.backup(destination)
                        archive.add(snapshot.name,arcname=label+'/'+str(relative),recursive=False)
                else:archive.add(file,arcname=label+'/'+str(relative),recursive=False)
    return {'data':base64.b64encode(output.getvalue()).decode(),'bytes':size}

def state_import(data):
    global ready
    if ready:raise ValueError('Le profil privé est déjà chargé.')
    home=Path('/tmp/home/.hermes');home.mkdir(parents=True,exist_ok=True);raw=base64.b64decode(data,validate=True)
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as archive:
        members=archive.getmembers()
        if sum(member.size for member in members)>192*1024*1024 or len(members)>30000:raise ValueError('État privé trop volumineux.')
        for member in members:
            parts=Path(member.name).parts
            if not parts or parts[0] not in ('home','workspace') or not member.isfile() or Path(member.name).is_absolute():raise ValueError('Chemin interdit dans l’état privé.')
            root=home if parts[0]=='home' else Path('/workspace');target=root/Path(*parts[1:])
            if not target.resolve().is_relative_to(root.resolve()):raise ValueError('Chemin interdit dans l’état privé.')
        for member in members:
            parts=Path(member.name).parts;root=home if parts[0]=='home' else Path('/workspace');target=root/Path(*parts[1:])
            target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(archive.extractfile(member).read());target.chmod(0o700 if member.mode & 0o111 else 0o600)
    return {'restored':True}

def file_bytes(path):
    path=Path(path).resolve()
    if not any(path.is_relative_to(root) for root in (Path('/workspace'),Path('/tmp'))) or not path.is_file() or path.stat().st_size>200_000_000:raise ValueError('Fichier absent ou hors de l’espace privé.')
    return {'data':base64.b64encode(path.read_bytes()).decode(),'name':path.name}
