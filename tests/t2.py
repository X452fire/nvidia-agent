import sys,os,time,json,threading,http.client
sys.dont_write_bytecode=True
sys.path[:0]=[os.path.dirname(os.path.abspath(__file__)),os.environ.get('ROOM',os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),'files'))]
import fake,main as M,brain,threads,data; real_upkeep=M.upkeep; M.upkeep=lambda *a:None; NO=M.vectors.WORDS
p=fake.start(); M.store=fake.store; M.BASE='http://127.0.0.1:%d/v1'%p
S=fake.STORE; KEY='nvapi-'+'x'*30; S['nvapi_key']=KEY
import logging; logging.disable(logging.CRITICAL)
D=M.DEFAULT_MODELS
SEP={r:['x/%s-%d'%(r,i) for i in range(2)] for r in D}
M.LIMIT.rpm=1000; B=fake.BRAIN; C=('ask_coder','write the cache'); R=('ask_reasoner','prove it')
def go(text='do it',stop=None):
    j=M.Job(text,KEY,M.get_models()); t=time.time()
    if stop: threading.Timer(stop,j.stop).start()
    M.execute(j); j.took=time.time()-t; ev=[json.loads(e) for e in j.events]; j.fin=[e for e in ev if e['t']=='final'][0]; j.ev=ev; return j
def ck(n,c,extra=''): print(('PASS ' if c else 'FAIL ')+n,extra if not c else ''); 
def stat(j): return {k:(v['status'],v['retries']) for k,v in j.steps.items()}
def kinds(n=0): return [l['kind'] for l in fake.LOG[n:]]
def basic():
    B['v']=['Hello there!']; brain.save('My cat is Miso'); go('x'); fake.LOG.clear(); j=go('hi')
    ck('one brain call and one small embedding',kinds()==['embed','brain'],kinds()); fake.LOG.pop(0); ck('right model',fake.LOG[0]['model']==D['brain'][0]); ck('answer',j.fin['text']=='Hello there!',j.fin)
    s=j.steps['brain1']; ck('card',list(j.steps)==['notes','brain1'] and s['title']=='Main brain' and s['task']=='Answered directly',s); ck('brain thinking off',fake.LOG[0]['body'].get('reasoning_effort')=='none')
    ck('streamed',sum(e['t']=='delta' for e in j.ev)>=1); m=fake.LOG[0]['body']['messages']; ck('fixed prompt first, message last',m[0]['content'].startswith(M.BRAIN_PROMPT) and m[-1]['content'].startswith('hi')); ck('key not in store/events',KEY not in json.dumps({k:v for k,v in S.items() if k!='nvapi_key'})+''.join(j.events))
def coding():
    B['v']=[[C]]; j=go('make a cache'); ck('brain, coder, brain',kinds()==['brain','coder','brain'],kinds()); ck('coder model',fake.LOG[1]['model']=='nvidia/nemotron-3-ultra-550b-a55b')
    c=fake.LOG[1]['body']['messages']; ck('coder sees message and task',any(x['content']=='make a cache' for x in c) and 'write the cache' in c[-1]['content'])
    m=fake.LOG[2]['body']['messages']; ck('result goes back as tool reply',m[-1]['role']=='tool' and 'output of' in m[-1]['content'] and m[-2]['tool_calls'][0]['id']==m[-1]['tool_call_id'],m[-2:])
    ck('cards',[(s['title'],s['status']) for s in j.steps.values()]==[('Main brain','done'),('Coding model','done'),('Final answer','done')],stat(j)); ck('first text is not the answer','hand this over' not in j.fin['text']); ck('saved',len(threads.page()['messages'][1]['work'])==3 and len(threads.context()[1])==2)
def reasoning():
    B['v']=[[R]]; j=go('prove'); l=fake.LOG[1]; ck('reasoner called',l['kind']=='reasoner' and l['model']==D['reasoner'][0],kinds()); ck('reasoner thinking on',l['body'].get('reasoning_effort')=='low'); ck('no coder','coder' not in kinds())
def both():
    fake.DELAY['v']=.1; B['v']=[[C,R]]; j=go('both'); x=[l for l in fake.LOG if l['kind'] in('coder','reasoner')]; ck('run together',len(x)==2 and abs(x[1]['t']-x[0]['t'])<.15); ck('both results back',[m['role'] for m in fake.LOG[-1]['body']['messages'][-2:]]==['tool','tool'])
    n=len(fake.LOG); B['v']=[[R],[C]]; fake.DELAY['v']=0; j=go('chain'); ck('one after the other',kinds(n)==['brain','reasoner','brain','coder','brain'],kinds(n)); ck('middle card is brain',j.steps['brain2']['title']=='Main brain' and j.steps['brain3']['title']=='Final answer')
    n=len(fake.LOG); B['v']=[[C]]*9; j=go('endless'); ck('endless calling is cut off',kinds(n).count('brain')==4 and j.fin['state']=='done',kinds(n))
def errors():
    b,c=D['brain'],D['coder']; B['v']=['ok']
    fake.RULES[b[0]]=[500]; j=go('a'); ck('retry once',stat(j)['brain1']==('done',1) and j.steps['brain1']['model']==b[0],stat(j))
    fake.RULES[b[0]]=[410]; j=go('b'); ck('410 falls back at once',stat(j)['brain1']==('done',1) and j.steps['brain1']['model']==b[1],stat(j))
    fake.RULES[b[0]]=['drop']; j=go('c'); ck('dropped stream retried',stat(j)['brain1']==('done',1) and j.fin['text']=='ok')
    n=len(fake.LOG); fake.RULES[b[0]]=[400]; j=go('d'); x=fake.LOG[n:]; ck('400 retried without extras, tools kept','reasoning_effort' in x[0]['body'] and 'reasoning_effort' not in x[1]['body'] and 'tools' in x[1]['body'])
    B['v']=[[C]]; fake.RULES[c[0]]=[500,500]; j=go('e'); ck('coder falls back',j.steps['call1_1']['model']==c[1] and stat(j)['call1_1']==('done',2),stat(j))
    B['v']=[[('ask_coder','!{"task": oops')]]; j=go('f'); ck('broken tool call retried, then next model',j.steps['brain1']['retries']>=2 and j.fin['state']=='failed',(stat(j),j.fin))
    B['v']=[[('nope','x')]]; j=go('g'); ck('unknown tool refused',j.fin['state']=='failed')
def failing():
    S['models']=SEP; B['v']=[[C]]
    for m in SEP['coder']: fake.RULES[m]=[404]
    j=go('x'); ck('brain told and still answers',j.fin['state']=='done' and 'This call failed' in fake.LOG[-1]['body']['messages'][-1]['content'],j.fin)
    fake.RULES[SEP['brain'][0]]=[200,404]; fake.RULES[SEP['brain'][1]]=[404]; j=go('y'); ck('brain dies late -> raw result',j.fin['state']=='done' and 'output of' in j.fin['text'] and 'main brain failed' in j.fin['text'],j.fin)
    for m in SEP['brain']: fake.RULES[m]=[404]
    j=go('z'); ck('brain dead -> clear message',j.fin['state']=='failed' and 'No model' in j.fin['text'],j.fin)
    for m in SEP['brain']: fake.RULES[m]=[403]
    j=go('q'); ck('403 everywhere -> key message','Check the key' in j.fin['text'],j.fin)
    fake.RULES[SEP['brain'][0]]=[401]; j=go('r'); ck('401 -> key message','key' in j.fin['text'] and j.fin['state']=='failed')
    S['models']={'router':['old/x'],'coder':['a/b']}; m=M.get_models(); ck('old saved lists ignored',set(m)==set(D) and m['coder']==['a/b'] and m['brain']==D['brain'])
def limits():
    u=D['brain'][0]; B['v']=['ok']; fake.RULES[u]=[429,429]; j=go('a'); ck('429 backs off, same model',j.steps['brain1']['model']==u and stat(j)['brain1']==('done',2) and 2<=j.took<6,(stat(j),j.took))
    fake.RULES[u]=[429]*4; j=go('b'); ck('4x429 -> next model',j.steps['brain1']['model']==D['brain'][1],stat(j))
    M.CHAT_TIMEOUT=1.5; fake.RULES[u]=['hang']; j=go('c'); ck('hanging brain -> next model, no second try',j.steps['brain1']['model']==D['brain'][1] and stat(j)['brain1']==('done',1) and j.took<4,(stat(j),j.took))
    L=M.Limiter(); L.rpm=3; c=threading.Event(); w=[]; [L.acquire(c,w.append) for _ in range(3)]; L.calls=[x-58.5 for x in L.calls]; t=time.time(); L.acquire(c,w.append); ck('queue waits for window',1.2<time.time()-t<2.2 and w,time.time()-t)
def slow():
    c=D['coder']; B['v']=[[('ask_coder','x'*200)]]; M.SLOW_AFTER=.6; M.SLOW_RATE=400; fake.DELAY['v']=.15
    S['models']={**D,'brain':['x/b'],'coder':['x/slow','x/other']}; j=go('a'); s=j.steps['call1_1']; ck('crawling model replaced, no second try',s['model']=='x/other' and s['log']==['x/slow: too slow right now'] and s['status']=='done',s)
    S['models']={**D,'brain':['x/b'],'coder':['x/only']}; j=go('b'); ck('last model is never cut off',j.steps['call1_1']['status']=='done' and not j.steps['call1_1']['log'],j.steps['call1_1'])
def stopping():
    fake.DELAY['v']=.5; B['v']=[[C,R]]; j=go('a',stop=5.0); ck('stops during calls',j.took<5.6 and j.fin['state']=='stopped',(j.took,stat(j))); ck('cards',all(v[0] in('done','stopped') for v in stat(j).values()) and len(j.steps)==3,stat(j)); ck('shown, but not sent again',not threads.context()[1] and threads.page()['messages'][1]['state']=='stopped'); ck('sockets freed',not j.socks)
def notes():
    fake.DELAY['v']=0; B['v']=['ok']; go('no notes'); names=lambda l:[t['function']['name'] for t in l['body']['tools']]; ck('no notes tool without notes','search_notes' not in names(fake.LOG[0]))
    brain.save('My cat is called Miso'); brain.save('The car needs oil'); ns=brain.notes(); brain.set_vectors(ns,D['embed'][0],[[1,.01,.01,.01] if 'cat' in x['text'] else [.01,1,.01,.01] for x in ns]); data.put('limits:'+D['embed'][0],{**M.vectors.DEFAULTS,'recall':.5}); B['v']=['ok']; n=len(fake.LOG); j=go('what is my cat called'); ck('looked up with every message',kinds(n)==['embed','brain'],kinds(n)); x=fake.LOG[-1]['body']['messages'][-1]['content']; ck('only the fitting note is sent','Miso' in x and 'oil' not in x,x[-600:]); ck('card says so','1 of 2 notes used'==j.steps['notes']['note'],j.steps['notes'])
    B['v']=[[('search_notes','car')]]; j=go('again'); ck('tool finds more','oil' in fake.LOG[-1]['body']['messages'][-1]['content'])
    n=len(fake.LOG); fake.RULES[D['embed'][0]]=['deg']; fake.RULES[D['embed'][1]]=[500,500]; B['v']=['ok']; j=go('is miso called well?'); ck('degraded not retried',sum('right now' in x for x in j.steps['notes']['log'])==1,j.steps['notes']); ck('embed down -> words','shared words' in j.steps['notes']['note'] and 'Miso' in j.steps['notes']['output'],j.steps['notes'])
    n=len(fake.LOG); go('miso once more'); ck('a failed embedding model is left alone for a while',kinds(n)==['brain'],kinds(n))
def rolling():
    fake.DELAY['v']=0; B['v']=[[C]]; go('same'); threads.forget(); n=len(fake.LOG); j=go('same'); ck('whole job from cache, tool call too',len(fake.LOG)==n and all(s['cached'] for s in j.steps.values()) and len(j.steps)==3,stat(j))
    brain.save('mine'); brain.import_old([{'id':'a1','text':'Asked: x','auto':True}]); S['chat']=[1]; M.api_clear({}); ck('clear',not threads.page()['messages'] and not S.get('cache') and not S.get('chat') and [n['text'] for n in brain.notes()]==['mine'])
def server():
    srv=M.Server(('127.0.0.1',0),M.Handler); port=srv.server_port; threading.Thread(target=srv.serve_forever,daemon=True).start()
    def rq(m,path,body=None,h={}):
        c=http.client.HTTPConnection('127.0.0.1',port,timeout=20); hd={'Content-Type':'application/json',**h}; c.request(m,path,json.dumps(body) if body is not None else None,hd); r=c.getresponse(); return r.status,r.read().decode()
    ck('page',rq('GET','/')[0]==200); ck('foreign origin refused',rq('POST','/api/clear',{},{'Origin':'https://evil.example'})[0]==403); ck('foreign host refused',rq('GET','/api/state',h={'Host':'evil.example'})[0]==403)
    ck('form post refused',rq('POST','/api/clear',{},{'Content-Type':'text/plain'})[0]==403); ck('state hides key',KEY not in rq('GET','/api/state')[1]); ck('path traversal',rq('GET','/main.py')[0]==404)
    ck('bad key',rq('POST','/api/key',{'key':'abc'})[0]==400); ck('bad models',rq('POST','/api/settings',{'models':{},'rpm':40})[0]==400); ck('bad rpm',rq('POST','/api/settings',{'models':D,'rpm':0})[0]==400); ck('settings',rq('POST','/api/settings',{'models':D,'rpm':55})[0]==200 and M.LIMIT.rpm==55)
    ck('empty job',rq('POST','/api/run',{'job':' '})[0]==400); ck('list body',rq('POST','/api/run',[1])[0]==400)
    fake.BRAIN['v']=[]; s,b=rq('POST','/api/run',{'job':'hello'}); i=json.loads(b)['id']; ck('second job refused',rq('POST','/api/run',{'job':'x'})[0]==400)
    s,b=rq('GET','/api/events?job='+i); ck('event stream',s==200 and '"t": "final"' in b and '"t": "end"' in b); s2,b2=rq('GET','/api/events?job='+i,h={'Last-Event-ID':'5'}); ck('resume',b2.startswith('id: 6\n'))
    S.pop('nvapi_key'); ck('no key',"No NVIDIA key" in rq('POST','/api/run',{'job':'x'})[1])
    try: M.Server(('127.0.0.1',port),M.Handler); ck('port not shared',False)
    except OSError: ck('port not shared',True)
globals()[sys.argv[1]]()
