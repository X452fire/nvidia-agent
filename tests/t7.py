"""settings.py: the key in Credential Manager, the rest in settings.json. Uses its own folder and its own entry, never the real ones."""
import sys,os,json,tempfile,threading,uuid,glob
H=os.path.dirname(os.path.abspath(__file__)); sys.dont_write_bytecode=True; sys.path[:0]=[H,os.environ.get('ROOM',os.path.join(os.path.dirname(H),'files')),H+r'\lib']
import settings as X
def ck(n,ok,x=''): print('PASS' if ok else 'FAIL',n,'' if ok else x)
X.FOLDER=os.path.join(tempfile.mkdtemp(),'data'); X.CREDENTIAL='NvidiaAgentTest/'+uuid.uuid4().hex; f=os.path.join(X.FOLDER,'settings.json'); s=X.store; KEY='nvapi-'+'x'*60
def again(): X._data=None
def files():
    ck('empty at first',s('get','rpm') is None and not os.path.exists(f)); s('set','rpm',30); s('set','web',{'on':True,'max':5}); again(); ck('kept after a restart',s('get','rpm')==30 and s('get','web')=={'on':True,'max':5})
    w=s('get','web'); w['max']=9; ck('what comes back is a copy',s('get','web')['max']==5); l=[1]; s('set','l',l); l.append(2); ck('what goes in is a copy',s('get','l')==[1])
    s('remove','rpm'); s('remove','never'); again(); ck('removed',s('get','rpm') is None and s('get','l')==[1]); ck('no half files left',os.listdir(X.FOLDER)==['settings.json'],os.listdir(X.FOLDER))
    t=[threading.Thread(target=lambda i=i:s('set','k%d'%i,i)) for i in range(20)]; [x.start() for x in t]; [x.join() for x in t]; again(); ck('many at once',all(s('get','k%d'%i)==i for i in range(20)))
    s('set','t','héllo ✓'); again(); ck('any letters',s('get','t')=='héllo ✓')
    for bad in ('{"rpm": 3','[1]'):
        [os.remove(p) for p in glob.glob(f+'.damaged-*')]; open(f,'w').write(bad); again(); ck('damaged file set aside',s('get','rpm') is None and [open(p).read() for p in glob.glob(f+'.damaged-*')]==[bad]); s('set','a',1)
    X.FOLDER=os.path.join(f,'x'); again()
    try: s('set','a',2); ck('a disk error is told',False)
    except X.StoreError as e: ck('a disk error is told','could not be' in str(e) and X.FOLDER not in str(e))
def key():
    try:
        ck('no key at first',s('get','nvapi_key') is None); s('set','nvapi_key',KEY); ck('key kept',s('get','nvapi_key')==KEY); s('set','rpm',30); s('set','nvapi_key',KEY+'2'); ck('key replaced',s('get','nvapi_key')==KEY+'2')
        ck('key is in no file',not any(b'nvapi-' in open(os.path.join(X.FOLDER,n),'rb').read() for n in os.listdir(X.FOLDER)))
        s('remove','nvapi_key'); ck('key removed',s('get','nvapi_key') is None); s('remove','nvapi_key'); ck('removing twice is fine',True)
        try: s('set','nvapi_key','x'*6000); ck('too long is told',False)
        except X.StoreError as e: ck('too long is told','xx' not in str(e))
    finally: X._remove_key()
def page():
    import urllib.request,main as M
    ck('app uses this store',M.store is X.store); srv=M.Server(('127.0.0.1',0),M.Handler); threading.Thread(target=srv.serve_forever,daemon=True).start(); u='http://127.0.0.1:%d'%srv.server_port; M.data.open_db()
    def post(p,b): return json.load(urllib.request.urlopen(urllib.request.Request(u+p,json.dumps(b).encode(),{'Content-Type':'application/json'}),timeout=10))
    state=lambda:json.load(urllib.request.urlopen(u+'/api/state',timeout=10))
    try:
        ck('starts without a key',state()['has_key'] is False); post('/api/key',{'key':KEY}); st=state(); ck('key saved from the page',st['has_key'] and KEY not in json.dumps(st) and s('get','nvapi_key')==KEY)
        post('/api/web',{'on':False,'max':3}); post('/api/files',{'mode':'auto'}); again(); st=state(); ck('settings saved from the page',s('get','web')=={'on':False,'max':3} and st['files']['mode']=='auto',st['files'])
        import files as F; ck('own data is guarded',F.DATA in F.VITAL or os.path.realpath(F.DATA) in F.VITAL)
    finally: X._remove_key()
{'files':files,'key':key,'page':page}[sys.argv[1]]()
os._exit(0)
