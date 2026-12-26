"""Private reader with bounded idle lifetime; only parent/child pipes, no network."""
import json,sys,os,subprocess,threading,queue,time,uuid
from pathlib import Path

_IDLE=90
_gate=threading.Lock()
_server=None
_timer=None


def service():
    from ipt_com import shutdown
    from ipt_engine import read_ipt
    import traceback
    catalog=Path(r'C:\Users\Public\Documents\Autodesk\Inventor 2017\Catalog')
    try:
        for line in sys.stdin:
            data=json.loads(line)
            code=1
            try:
                if isinstance(data.get('follow'),dict) and data['follow'].get('iam_job') in ('graph','split'):
                    from iam_read import job
                    job(Path(data['source']),Path(data['folder']),data['follow']['iam_job']=='split')
                else:
                    result=read_ipt(Path(data['source']),Path(data['folder']),catalog,
                                    data.get('follow'),batch={})
                    print('Okunan işlem sayısı',len(result['history']['features']))
                code=0
            except Exception:
                traceback.print_exc()
                shutdown()
            print(data['end']+str(code),flush=True)
    finally:
        shutdown()


class Server:
    def __init__(self,python):
        self.pipe=subprocess.Popen([python,'-u','-B','-E','-s','-X','utf8',str(Path(__file__).resolve())],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.events=queue.Queue()
        threading.Thread(target=self.pump,daemon=True).start()

    def pump(self):
        try:
            for raw in self.pipe.stdout:
                self.events.put(raw.decode('utf8','replace').rstrip('\r\n'))
        finally:
            self.events.put(None)

    def close(self):
        try:
            self.pipe.stdin.close()
        except OSError:
            pass

    def request(self,source,folder,driver,log,console):
        token=uuid.uuid4().hex
        data=dict(source=str(source),folder=str(folder),follow=driver,end=token)
        self.pipe.stdin.write((json.dumps(data)+'\n').encode('ascii'))
        self.pipe.stdin.flush()
        while True:
            if console:
                console.refresh()
            try:
                row=self.events.get(timeout=.08)
            except queue.Empty:
                continue
            if row is None:
                raise RuntimeError('Inventor okuyucusu durdu. '+str(log.name))
            if row.startswith(token):
                return int(row[len(token):])
            print(row,file=log,flush=True)
            if console:
                console.line(row)


def expire(server):
    global _server
    with _gate:
        if _server is server and _timer is threading.current_thread():
            server.close()
            _server=None


def read(python,source,folder,driver,log):
    from .progress067 import _current, report
    global _server,_timer
    console=_current.get()
    if not _gate.acquire(False):
        raise RuntimeError('Başka bir aktarım sürüyor.')
    try:
        if _timer:
            _timer.cancel()
        if _server is None or _server.pipe.poll() is not None:
            report('Inventor için ayrı oturum hazırlanıyor')
            _server=Server(python)
        else:
            report('Hazır Inventor oturumu kullanılıyor')
        if console:
            console.line('Günlük  '+str(log.name))
        code=_server.request(source,folder,driver,log,console)
        if code:
            _server.close()
            _server=None
        return code
    except Exception:
        if _server is not None:
            _server.close()
            _server=None
        raise
    finally:
        if _server is not None:
            _timer=threading.Timer(_IDLE,expire,(_server,))
            _timer.daemon=True
            _timer.start()
        _gate.release()


if __name__=='__main__':
    service()
