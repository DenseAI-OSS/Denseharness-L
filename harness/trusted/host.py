"""A fresh model host with no host project, shell, user configuration, other MCPs or direct internet."""
from common import *
from lab import base,ro,run
from carrier import relay
import socket,socketserver,subprocess,tempfile,urllib.parse,signal,contextlib
HOME=Path.home()
CLI=INPUT/'runtime/bin/codex'
CFG="""model = "gpt-6.3-astra"
model_reasoning_effort = "high"
model_provider = "openai"
approval_policy = "never"
web_search = "disabled"
cli_auth_credentials_store = "file"
default_permissions = "restricted"
[permissions.restricted.filesystem]
":minimal" = "read"
"/identity" = "deny"
"/agent" = "read"
[permissions.restricted.network]
enabled = false
[features]
image_generation = false
goals = false
apps = false
plugins = false
memories = false
view_image = false
shell_tool = false
shell_snapshot = false
unified_exec = false
hooks = false
multi_agent = false
code_mode = false
code_mode_host = true
[agents]
enabled = false
[projects."/agent"]
trust_level = "trusted"
[mcp_servers.clean]
command = "/usr/bin/python3.12"
args = ["-IBS", "/carrier.py", "mcp"]
required = true
default_tools_approval_mode = "approve"
tool_timeout_sec = 2100
startup_timeout_sec = 30
"""
def read_head(sock):
    data=b''
    while len(data)<8192:
        c=sock.recv(1)
        if not c:raise EOFError()
        data+=c
        if data.endswith(b'\r\n\r\n'):return data
    raise ValueError()
class Tunnel(socketserver.BaseRequestHandler):
    def handle(self):
        s=self.request;s.settimeout(20)
        try:
            first=read_head(s).split(b'\r\n')[0].decode('ascii')
            method,target,proto=first.split()
            approved=target in {'api.openai.com:443','chatgpt.com:443','auth.openai.com:443','auth0.openai.com:443'} and method=='CONNECT'
            self.server.journal.add('egress',target=target if approved else 'blocked',approved=approved)
            if not approved:
                s.sendall(b'HTTP/1.1 403 Forbidden\r\n\r\n');return
            if Path('/run/approved-tls').is_socket():
                b=socket.socket(socket.AF_UNIX)
                b.settimeout(20)
                b.connect('/run/approved-tls')
                b.sendall(f'CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n'.encode())
                if read_head(b).split()[1]!=b'200':raise OSError()
            else:
                proxy=os.environ.get('HTTPS_PROXY') or os.environ.get('https_proxy')
                if proxy:
                    u=urllib.parse.urlsplit(proxy)
                    if u.scheme!='http' or u.hostname not in ('localhost','127.0.0.1','::1') or u.username:raise ValueError()
                    b=socket.create_connection((u.hostname,u.port),15)
                    b.sendall(f'CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n'.encode())
                    if read_head(b).split()[1]!=b'200':raise OSError()
                else:b=socket.create_connection((target.split(':')[0],443),15)
            s.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
            s.settimeout(None);b.settimeout(None);relay(s,b)
        except Exception as e:self.server.journal.add('tunnel_error',kind=type(e).__name__)
def schema(name,description,props,required):
    return dict(name=name,description=description,inputSchema={'type':'object','properties':props,'required':required,'additionalProperties':False})
TOOLS=[schema('lab','Execute a Bash script in a fresh offline Linux jail. Only /work persists. Use here-docs or Python to write files. /docs and /h5 are read-only. Read only the public training replays at /feedback. For trainlab calls set training=true, which makes /work read-only and binds the call to an automatic revision. Use python -m pytest. Max output 48000 bytes.',dict(script={'type':'string'},seconds={'type':'integer'},training={'type':'boolean'}),['script'])]
TOOLS.append(schema('preview','Display a PNG or JPEG you have rendered under /work using the same isolated filesystem.',{'path':{'type':'string'}},['path']))
class Provider:
    def __init__(self,log):self.log=log
    def tools(self):return TOOLS
    def call(self,name,args):
        if name=='preview' and set(args)=={'path'}:
            from picture import preview
            return preview(self.log,args['path'])
        if name!='lab' or set(args)-{'script','training','seconds'}:raise ValueError()
        return json.dumps(run(self.log,**args),ensure_ascii=False)
class MCP(socketserver.StreamRequestHandler):
    def handle(self):
        srv=self.server
        while True:
            raw=self.rfile.readline(2_000_000)
            if not raw:return
            srv.journal.add('mcp_request',line=raw.decode('utf8','replace'))
            obj=json.loads(raw)
            if 'id' not in obj:continue
            method=obj['method'];p=obj.get('params',{})
            out={'jsonrpc':'2.0','id':obj['id']}
            if method=='initialize':
                out['result']={'protocolVersion':p['protocolVersion'],'serverInfo':{'name':'clean','version':'1.0'},'capabilities':{'tools':{}}}
            elif method=='tools/list':out['result']={'tools':srv.backend.tools()}
            elif method=='tools/call':
                try:
                    with srv.command_lock:
                        response=srv.backend.call(p['name'],p.get('arguments',{}))
                    out['result']={'content':response if type(response)==list else [{'type':'text','text':response}]}
                except Exception as e:
                    srv.journal.add('tool_error',kind=type(e).__name__)
                    out['result']={'isError':True,'content':[{'type':'text','text':'Request unavailable. Check arguments or ask operator to review the session.'}]}
            elif method=='ping':out['result']={}
            else:out['error']={'code':-32601,'message':'Unavailable'}
            srv.journal.add('mcp_response',response=out)
            self.wfile.write(dump(out)+b'\n');self.wfile.flush()
class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads=False
    block_on_close=True
@contextlib.contextmanager
def serve(addr,handler,log,backend):
    with Server(str(addr),handler) as server:
        server.journal=log;server.backend=backend;server.command_lock=threading.Lock()
        th=threading.Thread(target=server.serve_forever,args=(.15,),daemon=True)
        th.start()
        try:yield
        finally:server.shutdown();th.join()
def cli(log,prompt,provider,timeout=3600):
    if not Path('/run/controlled').is_dir() or not Path('/run/approved-tls').is_socket() or HOME!=Path('/home/lab'):
        raise PermissionError('Use the isolated operator entry')
    with tempfile.TemporaryDirectory(dir='/tmp',prefix='dhl-host-') as td:
        td=Path(td);home=td/'auth';home.mkdir(mode=0o700)
        shutil.copyfile(HOME/'.codex/auth.json',home/'auth.json')
        (home/'config.toml').write_text(CFG)
        args=[i for i in base() if i not in ("--disable-userns","--assert-userns-disabled")]+ro("/usr/bin/bwrap","/usr/bin/bwrap")+ro('/usr/bin/python3.12','/usr/bin/python3.12')+ro(CLI,'/usr/bin/codex')+ro(CLI.with_name("codex-code-mode-host"),"/usr/bin/codex-code-mode-host")+ro(ROOT/'trusted/carrier.py','/carrier.py')+ro('/etc/ssl/certs/ca-certificates.crt','/etc/ssl/certs/ca-certificates.crt')
        # No shell in this namespace. No developer files mounted. Never execute a project config.
        args+=['--dir','/agent','--chdir','/agent','--bind',str(home),'/identity']
        (home/'sessions').mkdir()
        (log.dir/'sessions').mkdir()
        args+=['--bind',str(log.dir/'sessions'),'/identity/sessions']
        args+=ro(td/'mcp','/run/mcp')+ro(td/'tls','/run/tls')
        for k,v in dict(CODEX_HOME='/identity',PATH='/usr/bin',HOME='/home/lab',LANG='C.UTF-8',SSL_CERT_FILE='/etc/ssl/certs/ca-certificates.crt',RUST_LOG='warn').items():args+=['--setenv',k,v]
        args+=['--','/usr/bin/python3.12','-IBS','/carrier.py','/usr/bin/codex','exec','--json','--strict-config','--skip-git-repo-check','--ignore-rules','-']
        log.add('cli',prompt=prompt,config=CFG,argv=args,cli_sha256=filehash(CLI))
        with serve(td/'tls',Tunnel,log,provider),serve(td/'mcp',MCP,log,provider):
            with (log.dir/'cli.jsonl').open('xb') as out,(log.dir/'cli.stderr').open('xb') as err:
                trace=['/usr/bin/strace','--kill-on-exit','-f','-ttt','-yy','-s','4096','-e','trace=%file,%process','-o',str(log.dir/'host-access.strace')]
                p=subprocess.Popen(trace+args,stdin=subprocess.PIPE,stdout=out,stderr=err,env={'PATH':'/usr/bin'},cwd='/',start_new_session=True)
                try:p.communicate(prompt.encode(),timeout=timeout)
                finally:
                    if p.poll() is None:
                        with contextlib.suppress(ProcessLookupError):os.killpg(p.pid,signal.SIGKILL)
                        p.wait()
                    log.add('exit',rc=p.returncode)
        return p.returncode
