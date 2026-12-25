import sys,os,time,json,threading,http.client
sys.dont_write_bytecode=True
sys.path[:0]=[os.path.dirname(os.path.abspath(__file__)),os.environ.get('ROOM',os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),'files'))]
import fake,main as M,brain,threads,data,files as F; real_upkeep=M.upkeep; M.upkeep=lambda *a:None
p=fake.start(); M.store=fake.store; M.BASE='http://127.0.0.1:%d/v1'%p
S=fake.STORE; KEY='nvapi-'+'x'*30; S['nvapi_key']=KEY; S['files']={'mode':'auto','deny':[]}
import logging; logging.disable(logging.CRITICAL)
D=M.DEFAULT_MODELS; B=fake.BRAIN; A=fake.AGENT; data.open_db(':memory:'); M.LIMIT.rpm=5000; fake.DELAY['v']=0; FIRST=M.SLOTS.limit
def ck(n,c,extra=''): print(('PASS ' if c else 'FAIL ')+n,repr(extra)[:900] if not c else '')
def sp(role,task,**k): return ('spawn_agent',{'role':role,'task':task,**k})
def start(text='do it',stop=None):
    M.CACHE.clear(); j=M.Job(text,KEY,M.get_models()); j.t0=time.time(); M.CURRENT[0]=j; t=threading.Thread(target=M.execute,args=(j,)); t.start(); j.thread=t; return j
def go(text='do it',limit=30):
    j=start(text); j.thread.join(limit); j.ev=[json.loads(e) for e in j.events]; j.fin=next((e for e in j.ev if e['t']=='final'),{}); return j
def agents(j): return [s for s in j.steps.values() if s['agent']]
def kinds(n=0): return [l['kind'] for l in fake.LOG[n:]]
def states(j,sid):
    out=[]
    for e in j.ev:
        if e['t']=='step' and e['step']['id']==sid and (not out or out[-1]!=e['step']['status']): out.append(e['step']['status'])
    return out
def back(n=0): return [m['content'] for m in [l for l in fake.LOG[n:] if l['kind']=='brain'][-1]['body']['messages'] if m['role']=='tool']
ROLES6=['coding','reasoning','summary','research','coding','research']
def most(j):
    """the most sub-agent cards that were live at once, from the page's own event stream"""
    st,m={},0
    for e in j.ev:
        if e['t']=='step' and e['step']['agent']: st[e['step']['id']]=e['step']['status']; m=max(m,sum(x in('running','retrying') for x in st.values()))
    return m
def queue():
    ck('default is 4 at once, 30 a minute',FIRST==4 and M.DEFAULT_RPM==30 and M.AGENTS_MAX==6 and M.MAX_SPAWNS==8)
    A['delay']=.06; B['v']=[[sp(r,'task number %d'%i) for i,r in enumerate(ROLES6)]]; j=go('six things'); a=agents(j)
    ck('six cards, all done',[s['status'] for s in a]==['done']*6,[(s['title'],s['status'],s['note']) for s in a]); ck('NVIDIA saw 4 at once',A['max']==4,A['max']); ck('the page showed 4 at once',most(j)==4,most(j))
    q=[states(j,s['id']) for s in a]; late=[l['t'] for l in fake.LOG if l['kind']=='agent']; ck('two waited in line and then ran',sorted(x.count('queued') for x in q)==[1]*6 and all(x==['queued','running','done'] for x in q) and late[4]-late[0]>.25 and late[3]-late[0]<.25,(q,late))
    went=list(dict.fromkeys(x['step']['id'] for x in j.ev if x['t']=='step' and x['step']['agent'] and x['step']['status']=='running')); ck('numbers 1 to 4 go first',set(went[:4])=={s['id'] for s in a[:4]},went); ck('results come back in order',all('task number %d'%i in t for i,t in enumerate(back())) and len(back())==6,back()); ck('the brain answers',j.fin['state']=='done' and 'Result' in j.fin['text'])
    ck('cards say role and model',[s['title'] for s in a]==['Sub-agent %d: %s'%(i+1,n) for i,n in enumerate(['Coding','Reasoning','Summary','Research','Coding','Research'])] and all(s['model'] for s in a),a)
    A['max']=0; M.SLOTS.limit=2; go('two at once'); ck('limit 2',A['max']==2,A['max'])
    A['max']=0; A['delay']=.2; M.SLOTS.limit=6; B['v']=[[sp('research','piece %d'%i) for i in range(8)]]; j=go('eight'); ck('limit 6 with 8 sub-agents',A['max']==6 and most(j)==6 and len(agents(j))==8 and all(s['status']=='done' for s in agents(j)),(A['max'],most(j),[round(l['t']-j.t0,2) for l in fake.LOG if l['kind']=='agent' and l['t']>j.t0]))
    A['delay']=.03; M.SLOTS.limit=1; B['v']=[[('ask_coder','x1'),('ask_reasoner','x2'),sp('coding','x3')]]; fake.DELAY['v']=.03; j=go('mixed'); ck('coding and reasoning models share the places',[s['status'] for s in j.steps.values()]==['done']*5 and M.SLOTS.running==0 and not M.SLOTS.line)
def caps():
    B['v']=[[sp('summary','a%d'%i) for i in range(5)],[sp('summary','b%d'%i) for i in range(5)]]; j=go('ten in two rounds'); a=agents(j); ck('8 per message, the rest refused',[s['status'] for s in a]==['done']*8+['failed']*2 and kinds().count('agent')==8,[s['status'] for s in a]); ck('the brain is told','at most 8' in back()[-1])
    n=len(fake.LOG); B['v']=[[sp('summary','c%d'%i) for i in range(11)]]; j=go('eleven at once'); ck('11 at once: 8 run, brain knows about 3',kinds(n).count('agent')==8 and '3 more were left out' in back(n)[-1],back(n)[-1])
    n=len(fake.LOG); B['v']=[[sp('painter','x'),sp('General Research','ok')]]; j=go('roles'); a=agents(j); ck('unknown role refused, "general research" understood',a[0]['status']=='failed' and a[1]['status']=='done' and a[1]['title']=='Sub-agent 1: Research' and kinds(n).count('agent')==1,a)
    n=len(fake.LOG); B['v']=[[sp('summary','again')]]*9; j=go('for ever'); ck('endless spawning is cut off',kinds(n).count('brain')==4 and j.fin['state']=='done',kinds(n))
def nesting():
    turns=lambda b:sum(1 for x in b['messages'] if x.get('tool_calls'))
    A['f']=lambda b:[sp('coding','nested'),('ask_coder','nested too')] if turns(b)==0 else 'did it myself'
    B['v']=[[sp('coding','outer')]]; j=go('nest'); subs=[s for s in j.steps.values() if s['parent']]; ck('spawning from a sub-agent is refused',[s['status'] for s in subs]==['failed']*2 and all('Only the main brain can' in s['note'] for s in subs),subs)
    ck('no other model was started',kinds()==['brain','agent','agent','brain'],kinds()); t=[m['content'] for m in [l for l in fake.LOG if l['kind']=='agent'][1]['body']['messages'] if m['role']=='tool']; ck('the sub-agent is told and goes on','Refused' in t[0] and 'did it myself' in back()[0],t)
    names=[x['function']['name'] for x in fake.LOG[1]['body']['tools']]; ck('these tools are not even offered',not {'spawn_agent','ask_coder','ask_reasoner','delete_item'}&set(names) and 'read_file' in names,names); ck('the brain has them',{'spawn_agent','ask_coder','delete_item'}<={x['function']['name'] for x in fake.LOG[0]['body']['tools']})
    try: M.run_agent(M.SubJob(j,'x','n'),'y','n',{'role':'coding','task':'t'},[],None); ck('second lock',False)
    except M.CallError as e: ck('second lock: a sub-agent job cannot run one',True)
def context():
    B['v']=[[sp('research','only Saturn'),('ask_coder','the css')]]; j=M.Job('do (5) Saturn and (6) CSS SECRETWORD',KEY,M.get_models(),[{'id':'1','name':'plan.txt','kind':'text','size':3,'thumb':'','note':'','text':'ATTACHEDTEXT','images':[]}]); M.CURRENT[0]=j; M.execute(j)
    a=json.dumps(next(l for l in fake.LOG if l['kind']=='agent')['body']['messages']); c=json.dumps(next(l for l in fake.LOG if l['kind']=='coder')['body']['messages']); ck('a sub-agent sees its task and the attached files only','only Saturn' in a and 'ATTACHEDTEXT' in a and 'SECRETWORD' not in a and 'the css' not in a,a[-600:]); ck('the coding model still sees the conversation','SECRETWORD' in c and 'ATTACHEDTEXT' in c)
def claims():
    yes=['I’ve started six sub-agents, one for each river.','I’ve started the test. One coding sub-agent is running and will attempt it.','I have launched 3 sub-agents for you','The sub-agents are now working on it.','I am waiting for the sub-agents']; no=['A sub-agent is a helper that does one task.','You can use sub-agents for research.','Hello! How can I help you today?','I like rivers. They are running all year.']
    ck('spots a start that is only written about',all(M.CLAIMS.search(x) for x in yes) and not any(M.CLAIMS.search(x) for x in no),[x for x in yes if not M.CLAIMS.search(x)]+[x for x in no if M.CLAIMS.search(x)])
    B['v']=[yes[0],[sp('research','Nile')],'Here is the essay.']; real=fake.BRAIN
    class Seq(list):
        n=0
        def __len__(s): return 99
        def __getitem__(s,i): s.n+=1; return list.__getitem__(s,min(s.n-1,list.__len__(s)-1))
    B['v']=Seq([yes[0],[sp('research','Nile')],'Here is the essay.']); j=go('Start a sub-agent about the Nile'); ck('sent back once, then it really starts',kinds()==['brain','brain','agent','brain'] and j.fin['text']=='Here is the essay.' and 'only when you call spawn_agent' in fake.LOG[0]['body']['messages'][-1]['content'] and 'no sub-agent is running' in fake.LOG[1]['body']['messages'][-1]['content'],(kinds(),j.fin))
    n=len(fake.LOG); B['v']=Seq([yes[0]]); j=go('again please'); ck('only once',kinds(n)==['brain','brain'] and j.fin['state']=='done',kinds(n)); ck('no reminder for other messages','spawn_agent in this reply' not in fake.LOG[n]['body']['messages'][-1]['content'])
def orders():
    o=lambda x:bool(M.ORDERS.search(x) and not M.ABOUT.search(x)); yes=['Use 4 sub-agents to compare four laptops','Let sub-agents research tea','please start 6 research subagents at once','Do this with two sub-agents']; no=['Explain what a sub-agent is in one sentence','What can I use sub-agents for?','How do I start a sub-agent?','Do it without using any sub-agents','Write this, but do not use sub-agents','Use the kettle','Do sub-agents use my files?']
    ck('tells an order from a question',all(map(o,yes)) and not any(map(o,no)),[x for x in yes if not o(x)]+[x for x in no if o(x)])
    B['v']=['Laptop A weighs 1 kg.']; j=go('Use 4 sub-agents to compare laptops'); ck('ordered but none started: asked again, once',kinds()==['brain','brain'] and j.fin['state']=='done',kinds())
    n=len(fake.LOG); j=go('Explain what a sub-agent is'); ck('a question is answered at once',kinds(n)==['brain'],kinds(n))
def endings():
    yes=['They are now working in parallel.','When their results come back, I will check them.','The sub-agents are still running.','I will combine them as soon as they finish.']; no=['I started one coding sub-agent. It reported: fine.','All six were stopped before they finished.','The Nile is 6650 km long. Once the dam was built, the floods ended.','Two sub-agents finished.']
    ck('spots an answer that claims work is going on',all(M.PENDING.search(x) for x in yes) and not any(M.PENDING.search(x) for x in no),[x for x in yes if not M.PENDING.search(x)]+[x for x in no if M.PENDING.search(x)])
    class Seq(list):
        n=0
        def __len__(s): return 99
        def __getitem__(s,i): s.n+=1; return list.__getitem__(s,min(s.n-1,list.__len__(s)-1))
    B['v']=Seq([[sp('research','Nile'),sp('research','Rhine')],yes[0],'Both are finished.']); j=go('rivers'); ck('asked again, and the true answer is shown',j.fin['text']=='Both are finished.' and kinds().count('brain')==3,(j.fin,kinds())); ck('the brain is told how they ended','2 finished. Nothing is running' in back()[-1],back()[-1])
    A['delay']=.1; A['f']=lambda b:'part '*200; B['v']=Seq([[sp('research','a'),sp('research','b')],'Stopped, here is what there is.']); j=start('stop'); time.sleep(.8); M.api_stop({'id':j.id,'agents':True}); j.thread.join(8); ck('and that the user stopped them','2 stopped by the user' in back()[-1],back()[-1])
def deleting():
    T=os.path.join(F.HOME,'NvidiaRoomTest','agents-%d'%time.time()); os.makedirs(T); f=os.path.join(T,'old.txt'); open(f,'w').write('x')
    turns=lambda b:sum(1 for x in b['messages'] if x.get('tool_calls')); A['f']=lambda b:[('delete_item',{'path':f})] if turns(b)==0 else 'finished'
    B['v']=[[sp('coding','clean up')]]; j=go('a'); s=[s for s in j.steps.values() if s['parent']]; ck('no deleting without permission',os.path.exists(f) and s[0]['status']=='failed' and 'cannot delete' in s[0]['note'],s)
    B['v']=[[sp('coding','clean up',allow_delete='yes')]]; go('b'); ck('only a real true counts',os.path.exists(f))
    n=len(fake.LOG); B['v']=[[sp('coding','clean up now',allow_delete=True)]]; j=go('c'); names=[x['function']['name'] for x in next(l for l in fake.LOG[n:] if l['kind']=='agent')['body']['tools']]; ck('with permission it goes to the Recycle Bin',not os.path.exists(f) and 'delete_item' in names and F.entries()[-1]['action']=='Delete' and F.entries()[-1]['undo'] and 'may delete' in agents(j)[0]['task'],F.entries()[-1:])
    F.undo(F.entries()[-1]['id']); ck('and undo brings it back',os.path.exists(f)); S['files']={'mode':'manual','deny':[]}
    A['f']=lambda b:[('read_file',{'path':f})] if turns(b)==0 else 'read: '+b['messages'][-1]['content'][-40:]; B['v']=[[sp('summary','read one'),sp('research','read two')]]; j=start('manual'); t=time.time()
    while len(j.asks)<2 and time.time()-t<6: time.sleep(.05)
    q=[json.loads(e)['ask'] for e in list(j.events) if '"ask"' in e and json.loads(e)['t']=='ask']; ck('Manual asks for each sub-agent and says which',len(q)==2 and {x['why'].split(' wants')[0] for x in q}=={'Sub-agent 1: Summary','Sub-agent 2: Research'},q)
    for x in q: M.api_approve({'id':j.id,'ask':x['id'],'allow':'1:' in x['why']})
    j.thread.join(15); ck('Allow and Deny reach the right one','read: ' in back()[0] and sorted(s['status'] for s in j.steps.values() if s['parent'])==['denied','done'],back())
    A['f']=lambda b:[('edit_file',{'path':f,'old_text':'x','new_text':'y'})] if turns(b)==0 else 'ok'; S['files']={'mode':'auto','deny':[]}; B['v']=[[sp('coding','edit blind')]]; go('e'); ck('read before edit also holds here',open(f).read()=='x')
def roles():
    want=dict(coding='coder',reasoning='reasoner',summary='summary',research='brain')
    B['v']=[[sp(r,'as '+r) for r in want]]; j=go('roles'); l={x['body']['messages'][-1]['content'].split('as ')[-1]:x for x in fake.LOG if x['kind']=='agent'}; ck('each role uses its own list',all(l[r]['model']==D[m][0] for r,m in want.items()),{r:l[r]['model'] for r in l})
    ck('reasoning thinks, research does not',l['reasoning']['body']['reasoning_effort']=='low' and l['research']['body']['reasoning_effort']=='none'); ck('summary may be longer than a title',l['summary']['body']['max_tokens']==4096)
    for r,m in want.items(): fake.RULES[D[m][0]]=[]
    S['models']={r:['x/%s-%d'%(r,i) for i in range(2)] for r in D}; fake.RULES.update({'x/coder-0':[410],'x/reasoner-0':['deg'],'x/summary-0':[500,500],'x/brain-0':[]}); j=go('fall back'); a=agents(j)
    ck('fallbacks work for each role',[s['model'] for s in a]==['x/coder-1','x/reasoner-1','x/summary-1','x/brain-0'] and all(s['status']=='done' for s in a),[(s['model'],s['status'],s['log']) for s in a])
    fake.RULES.update({'x/coder-0':[410],'x/coder-1':[410]}); j=go('one fails'); a=agents(j); ck('one failing does not stop the others',[s['status'] for s in a]==['failed','done','done','done'] and j.fin['state']=='done' and 'failed' in back()[0],[(s['status'],s['note']) for s in a]); S.pop('models')
def rate():
    fake.RULES[D['coder'][0]]=[429,429]; t=time.time(); B['v']=[[sp('coding','r1'),sp('coding','r2'),sp('summary','r3')]]; j=go('limited'); a=agents(j); ck('429: backs off, tries again, same model',all(s['status']=='done' for s in a) and a[0]['model']==a[1]['model']==D['coder'][0] and time.time()-t>.9 and any('429' in x for s in a for x in s['log']+[json.dumps([e['step']['log'] for e in j.ev if e['t']=='step' and e['step']['id']==s['id']])]),[(s['status'],s['log']) for s in a])
    M.upkeep=real_upkeep; fake.EMB['f']=None; brain.save('The user has a cat','you'); fake.SMALL.update(title=['{"title":"T","summary":"S"}']*9,learn=['{"notes": []}']*9,route=['{"fits_current":"yes","confidence":1}']*9); fake.LOG.clear(); M.LIMIT.calls=[]; B['v']=[[sp('coding','count me'),sp('research','me too')]]; j=go('Tell me a long story about the cat and the garden behind the old house')
    n=len([l for l in fake.LOG if 'body' in l]); ck('every request counts, topic and note calls too',n==len(M.LIMIT.calls) and {'embed','brain','agent','learn'}<=set(kinds()) and ('title' in kinds() or 'route' in kinds()),(n,len(M.LIMIT.calls),kinds()))
    M.upkeep=lambda *a:None; M.LIMIT.calls=[]; M.LIMIT.rpm=4; fake.LOG.clear(); B['v']=[[sp('coding','w%d'%i) for i in range(6)]]; j=start('guard'); time.sleep(2.2); ck('no more than the limit goes out',len([l for l in fake.LOG if 'body' in l])==4,kinds()); w=[s['note'] for s in agents(j)]; ck('waiting shows on the card',any('rate limit' in x for x in w),w)
    M.LIMIT.calls=[]; time.sleep(1.5); M.LIMIT.calls=[]; j.thread.join(10); ck('then it goes on by itself',not j.thread.is_alive() and all(s['status']=='done' for s in agents(j)))
def timeouts():
    M.AGENT_TIMEOUT=1.2; M.SLOTS.limit=2; A['f']=lambda b:'word '*400 if 'slow' in b['messages'][-1]['content'] else 'quick answer'; A['delay']=.05
    B['v']=[[sp('coding','slow one'),sp('research','fast'),sp('research','fast too'),sp('coding','slow two')]]; t=time.time(); j=go('times'); a=agents(j); ck('slow ones end, fast ones finish',[s['status'] for s in a]==['expired','done','done','expired'],[(s['status'],s['note']) for s in a])
    ck('it returns what it had','ran out of time' in back()[0] and back()[0].count('word')>5 and a[0]['output'].count('word')>5,back()[0][:200]); ck('time in line does not count',a[3]['output'].count('word')>5 and time.time()-t<6,time.time()-t); ck('the job ends well',j.fin['state']=='done')
    T=os.path.join(F.HOME,'NvidiaRoomTest','agents-t%d'%time.time()); os.makedirs(T); f=os.path.join(T,'a.txt'); open(f,'w').write('hello'); S['files']={'mode':'manual','deny':[]}; turns=lambda b:sum(1 for x in b['messages'] if x.get('tool_calls')); A['f']=lambda b:[('read_file',{'path':f})] if turns(b)==0 else 'got '+b['messages'][-1]['content'][-60:]; A['delay']=0
    B['v']=[[sp('summary','ask me')]]; j=start('patience'); time.sleep(3); q=list(j.asks); ck('waiting for your OK does not use up its time',len(q)==1 and agents(j)[0]['status']=='running'); M.api_approve({'id':j.id,'ask':q[0],'allow':True}); j.thread.join(10); ck('and it finishes',agents(j)[0]['status']=='done' and 'hello' in back()[0],back())
    S['files']={'mode':'auto','deny':[]}; A['f']=lambda b:[('read_file',{'path':f})] if turns(b)==0 else 'x'*4000; A['delay']=.02; B['v']=[[sp('summary','tools then slow')]]; j=go('t'); ck('still thinking in a later round: text so far',agents(j)[0]['status']=='expired' and 'xxx' in back()[0],back()[0][:100])
def stopping():
    A['delay']=.1; A['f']=lambda b:'part '*300; B['v']=[[sp(r,'long %d'%i) for i,r in enumerate(ROLES6)],[sp('coding','one more')]]; j=start('stop them'); time.sleep(1.5); st=[s['status'] for s in agents(j)]; ck('before: 4 run, 2 wait',st==['running']*4+['queued']*2,st); t=time.time(); M.api_stop({'id':j.id,'agents':True}); j.thread.join(10); j.ev=[json.loads(e) for e in j.events]
    a=agents(j); ck('Stop cancels all, also those in line',[s['status'] for s in a]==['stopped']*7 and time.time()-t<3,[s['status'] for s in a]); ck('nobody new starts after it',kinds().count('agent')==4,kinds()); ck('the brain still answers with what there is','part' in str(back()[0]) and 'stopped' in back()[4] and [e for e in j.ev if e['t']=='final'][0]['state']=='done',back()[4]); time.sleep(.5); ck('connections to NVIDIA are closed',A['live']==0 and M.SLOTS.running==0 and not M.SLOTS.line,A['live'])
    B['v']=[[sp('coding','q%d'%i) for i in range(6)]]; j=start('stop all'); time.sleep(1); M.api_stop({'id':j.id}); j.thread.join(6); f=[json.loads(e) for e in j.events if '"final"' in e]; ck('the normal Stop ends everything',not j.thread.is_alive() and f[0]['state']=='stopped' and all(s['status']=='stopped' for s in agents(j)),[s['status'] for s in agents(j)]); A['delay']=0; B['v']=['fine']; ck('and the next message works',go('next').fin['text']=='fine')
def http_():
    srv=M.Server(('127.0.0.1',0),M.Handler); threading.Thread(target=srv.serve_forever,daemon=True).start(); H='127.0.0.1:%d'%srv.server_port
    def rq(m,u,b=None):
        c=http.client.HTTPConnection(H,timeout=10); c.request(m,u,json.dumps(b) if b is not None else None,{'Content-Type':'application/json','Host':H}); r=c.getresponse(); return r.status,json.loads(r.read())
    ck('state has the setting',rq('GET','/api/state')[1]['agents']==4); bad=[rq('POST','/api/settings',{'models':D,'rpm':30,'agents':x})[0] for x in(0,7,'4',True,None,2.5)]; ck('bad values refused',bad==[400]*6,bad)
    ck('6 is saved and used',rq('POST','/api/settings',{'models':D,'rpm':30,'agents':6})[0]==200 and M.SLOTS.limit==6 and S['agents']==6 and rq('GET','/api/state')[1]['agents']==6); ck('older pages without it still save',rq('POST','/api/settings',{'models':D,'rpm':30})[0]==200 and M.SLOTS.limit==6)
    M.LIMIT.rpm=5000; A['delay']=.1; A['f']=lambda b:'part '*200; B['v']=[[sp('coding','h%d'%i) for i in range(3)]]; i=rq('POST','/api/run',{'job':'over http'})[1]['id']; time.sleep(1.2); ck('stop from the page',rq('POST','/api/stop',{'id':i,'agents':True})[0]==200); j=M.CURRENT[0]; t=time.time()
    while not j.ended and time.time()-t<8: time.sleep(.05)
    ck('page stop worked',[s['status'] for s in agents(j)]==['stopped']*3 and j.answered); ck('key never in the events',KEY not in ''.join(j.events)); w=threads.page()['messages'][-1]['work']; ck('the saved chat keeps the cards',sum(s['agent'] for s in w)==3)
for g in sys.argv[1:]: http_() if g=='http' else globals()[g]()
os._exit(0)
