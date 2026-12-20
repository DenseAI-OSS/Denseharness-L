"""Runs only fixed transport code inside the isolated Codex host."""
import sys,os,socket,threading,select
def connection(path):
    s=socket.socket(socket.AF_UNIX)
    s.connect(path)
    return s
def relay(a,b):
    try:
        while True:
            for src in select.select([a,b],[],[],750)[0]:
                chunk=src.recv(65536)
                if not chunk:return
                (a if src==b else b).sendall(chunk)
    except OSError:pass
    finally:a.close();b.close()
def stdio():
    with connection('/run/mcp') as s:
        def read():
            while True:
                data=s.recv(65536)
                if not data:return
                sys.stdout.buffer.write(data);sys.stdout.buffer.flush()
        t=threading.Thread(target=read,daemon=True);t.start()
        for line in sys.stdin.buffer:s.sendall(line)
        s.shutdown(socket.SHUT_WR);t.join(2)
def main():
    if sys.argv[1]=='mcp':return stdio()
    proxy=socket.socket()
    proxy.bind(('127.0.0.1',0));proxy.listen(16)
    def accept():
        while True:
            client,_=proxy.accept()
            threading.Thread(target=relay,args=(client,connection('/run/tls')),daemon=True).start()
    threading.Thread(target=accept,daemon=True).start()
    for k in ['https_proxy','HTTPS_PROXY','HTTP_PROXY','http_proxy']:os.environ[k]='http://127.0.0.1:'+str(proxy.getsockname()[1])
    import subprocess
    sys.exit(subprocess.call(sys.argv[1:]))
if __name__=='__main__':main()
