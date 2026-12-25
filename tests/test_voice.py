import sys,os,time,json,threading,http.client,struct,inspect
sys.dont_write_bytecode=True
sys.path[:0]=[os.path.dirname(os.path.abspath(__file__)),os.environ.get('ROOM',os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),'files'))]
import numpy as np
import fake,main as M,threads,data; M.upkeep=lambda *a:None
import fake_speech as Z
from voice import session as T,speech as P,spoken as W,gate as G,http2 as H
from voice.http2 import LinkError
p=fake.start(); M.store=M.files.store=fake.store; M.BASE='http://127.0.0.1:%d/v1'%p
S=fake.STORE; KEY='nvapi-'+'x'*30; S['nvapi_key']=KEY; S['files']={'mode':'manual','deny':[]}
import logging; logging.disable(logging.CRITICAL)
B=fake.BRAIN; data.open_db(':memory:'); M.LIMIT.rpm=5000; fake.DELAY['v']=0; P.HOST[:]=['127.0.0.1',Z.start(),False]
def ck(n,c,extra=''): print(('PASS ' if c else 'FAIL ')+n,repr(extra)[:900] if not c else '',flush=True)
def until(f,t=8):
    end=time.time()+t
    while time.time()<end:
        if f(): return True
        time.sleep(.02)
    return bool(f())
rng=np.random.default_rng(3)
def quiet(ms,noise=.0008): return (rng.normal(0,noise,16*ms)*32767).astype('<i2').tobytes()
def talk(ms,vol=.12):
    t=np.arange(16*ms)/16000; x=sum(np.sin(2*np.pi*f*t+i) for i,f in enumerate((300,620,1100,1900,2700)))/5*(.55+.45*np.sin(2*np.pi*4*t)); return (x*vol*32767).astype('<i2').tobytes()
class Page:
    """Does what the page does: sends microphone sound in real time, plays the pieces in order and says how far it is."""
    def __init__(self,**k):
        T.SETTINGS.update({**T.DEFAULTS,'on':True,'pause':'quick',**k}); self.s=T.start(M.VoiceApp,KEY); self.say=[]; self.line=[]; self.now=None; self.fin=0; self.got=[]; self.i=0; self.on=True; self.played=[]
        self.th=threading.Thread(target=self.run,daemon=True); self.th.start()
    def run(self):
        while self.on:
            t=time.time()
            for e in self.s.events[self.i:]:
                self.i+=1; e=json.loads(e); self.got.append(e)
                if e['t']=='cut': self.line=[]; self.now=None
                if e['t']=='clip': self.line.append(e)
            if not self.now and self.line:
                e=self.line.pop(0); self.now=(e['n'],time.time(),e['text']); self.played.append(e['text'])
            c=ms=0
            if self.now:
                clip=self.s.clip(self.now[0]); ms=int((time.time()-self.now[1])*1000)
                if clip is None or (clip.done and ms>=len(clip.sound)/2/22.05): self.fin=max(self.fin,self.now[0]); self.now=None; ms=0
                else: c=self.now[0]
            self.s.feed(self.say.pop(0) if self.say else quiet(60),c,ms,self.fin); time.sleep(max(0,.06-(time.time()-t)))
    def speak(self,text,ms=700,vol=.12):
        Z.HEARS.append(text); raw=talk(ms,vol); self.say+= [raw[i:i+1920] for i in range(0,len(raw)-1919,1920)]
    def kinds(self,k): return [e for e in self.got if e['t']==k]
    def job(self,n=1,t=8): return until(lambda:len(self.kinds('job'))>=n,t)
    def done(self): self.on=False; self.th.join(2); self.s.end(); time.sleep(.1)
def idle(): return until(lambda:M.VoiceApp.current() is None)
def last(): return data.rows('SELECT * FROM messages ORDER BY id DESC LIMIT 2')[::-1]
def brain(): return [l for l in fake.LOG if l['kind']=='brain']

def wire():
    ck('header examples of the standard',H.Headers().read(bytes.fromhex('828684418cf1e3c2e5f23a6ba0ab90f4ff'))=={':method':'GET',':scheme':'http',':path':'/',':authority':'www.example.com'})
    h=H.Headers(); a=h.read(bytes.fromhex('488264025885aec3771a4b6196d07abe941054d444a8200595040b8166e082a62d1bff6e919d29ad171863c78f0b97c8e9ae82ae43d3')); b=h.read(bytes.fromhex('4883640effc1c0bf')); ck('headers that refer to earlier ones',a[':status']=='302' and b[':status']=='307' and b['location']=='https://www.example.com',b)
    for n in(0,1,127,128,300,2**31): ck('number %d'%n,H.fields(H.field(5,n))==[(5,n)])
    ck('long text field',H.fields(H.field(3,'é'*500))==[(3,('é'*500).encode())])
    for raw in(b'\x0a',b'\x0a\x05ab',b'\x0b',b'\xff'*12):
        try: H.fields(raw); ck('broken data is refused',False,raw)
        except LinkError: ck('broken data is refused %r'%raw[:3],True)
    got=[]; n=P.speak(KEY,'one two three','Aria',got.append); raw=b''.join(got); ck('sound comes in several parts and complete',n==len(raw)==int(22050*.04*3)*2,(n,len(raw)))
    c=Z.LOG[-1]; ck('key and service go along',c['h']['authorization']=='Bearer '+KEY and c['h']['function-id']==P.SPEAK[1] and c['h']['te']=='trailers',c['h']); ck('voice, rate and text',c['ask'][5]==b'Magpie-Multilingual.EN-US.Aria' and c['ask'][4]==22050 and c['ask'][3]==1 and c['ask'][1]==b'one two three',c['ask'])
    Z.HEARS.append('hello world'); seen=[]; h=P.Hearing(KEY,seen.append); h.add(b'\1\0'*8000); ck('the first words come while speaking',until(lambda:seen==['hello']),seen); ck('all words at the end',h.finish()=='hello world'); f=H.fields(H.fields(Z.LOG[-1]['config'])[0][1]); ck('16 kHz English with punctuation',(2,16000) in f and (3,b'en-US') in f and (11,1) in f,f)
    ck('one connection for everything',len(Z.LINKS)==1,len(Z.LINKS))
    Z.HEARS.append('x'); h=P.Hearing(KEY); big=os.urandom(400000); h.add(big); h.finish(); ck('more than one window of sound arrives',Z.LOG[-1]['sound']==400000,Z.LOG[-1]['sound'])
    Z.SET['speak_fail']=14
    try: P.speak(KEY,'x','Aria',got.append); ck('a failure is raised',False)
    except LinkError as e: ck('a failure is raised with its status',e.status==14 and 'made to fail' in str(e),(e.status,e))
    Z.SET['speak_fail']=0; Z.LINKS[0].s.close(); time.sleep(.2); ck('a lost connection is replaced',P.speak(KEY,'again','Aria',got.append)>0 and len(Z.LINKS)==2,len(Z.LINKS))
    Z.SET['speak_delay']=1.2; P.FIRST_SOUND=.3; t=time.time()
    try: P.speak(KEY,'late','Aria',got.append); ck('no sound in time',False)
    except LinkError as e: ck('no sound in time is a failure',time.time()-t<1 and e.status==4)
    ck('and the call is cancelled',until(lambda:Z.LOG[-1]['cancelled'])); Z.SET['speak_delay']=0; P.FIRST_SOUND=10
    stop=[False]; n=len(Z.LOG); Z.SET['word']=2; k=[]
    def on(s): k.append(s); stop[0]=True
    P.speak(KEY,'a very long text indeed',  'Aria',on,lambda:stop[0]); ck('cancelled in the middle',len(k)==1 and until(lambda:Z.LOG[-1]['cancelled'])); Z.SET['word']=.04
    P.hang_up(); port=P.HOST[1]; P.HOST[1]=1
    try: P.speak(KEY,'x','Aria',got.append); ck('no connection',False)
    except LinkError as e: ck('no connection is a plain failure','no connection' in str(e))
    P.HOST[1]=port; ck('messages for people',[P.plain(LinkError('x',s)) for s in(16,8,14)]==['NVIDIA did not accept the saved key for speech.','NVIDIA is getting too many requests right now.',"NVIDIA's speech service is not answering right now."])
    ck('the key is in no message',KEY not in repr([str(e) for e in Z.HEARS]))
def gate():
    def run(raw,g=None,playing=lambda ms:False,step=1920):
        g=g or G.Gate('quick'); ev=[]; n=0
        for i in range(0,len(raw),step):
            for w,s in g.feed(raw[i:i+step],playing(i//32)): ev.append((w,i//32,len(s) if s else 0))
        return g,ev
    names=lambda ev:[w for w,_,_ in ev if w!='sound']
    g,ev=run(quiet(3000)); ck('silence sends nothing',ev==[],ev)
    g,ev=run(quiet(1000)+talk(900)+quiet(1500)); ck('one sentence, one turn',names(ev)==['start','end'],ev[:3]); ck('300 ms before it are kept',15*640<=ev[0][2]<=18*640,ev[0]); sent=sum(x[2] for x in ev)/32; ck('only speech and the pause are sent',1500<sent<2100,sent); end=[t for w,t,_ in ev if w=='end'][0]; ck('the turn ends after half a second',2300<end<2600,end)
    for pause,ms in G.PAUSES.items():
        _,ev=run(quiet(500)+talk(500)+quiet(2500),G.Gate(pause)); e=[t for w,t,_ in ev if w=='end'][0]; ck('pause '+pause,abs(e-1000-ms)<180,e)
    _,ev=run(quiet(500)+talk(500)+quiet(600)+talk(500)+quiet(1500),G.Gate('standard')); ck('a short pause does not split a sentence',names(ev)==['start','end'],names(ev))
    _,ev=run(quiet(1000)+quiet(9000,.03)+quiet(500)); ck('a hum that starts and stays is let go within 3 seconds',names(ev)==['start','end'] and ev[-1][1]<4500,(names(ev),ev[-1])); _,ev=run(quiet(1000)+talk(30)+quiet(1000)); ck('a click is not speech',names(ev)==[],ev)
    _,ev=run(quiet(1000)+talk(900,.004)+quiet(1000)); ck('very soft sound is not speech' ,names(ev)==[],names(ev))
    hum=quiet(4000,.02); g,ev=run(hum+talk(900,.3)+quiet(1500,.02)); ck('speech over a noisy room',names(ev)[-2:]==['start','end'],names(ev))
    _,ev=run(quiet(500)+talk(500)+quiet(1500),step=333*2); ck('any size of piece',names(ev)==['start','end'],names(ev))
    echo=.03; g,ev=run(talk(4000,echo),playing=lambda ms:True); ck('its own echo does not interrupt it',names(ev)==[],names(ev))
    g,ev=run(talk(1500,echo)+talk(1200,.35)+quiet(1000),playing=lambda ms:ms<2100); ck('a new sentence is no new warm-up',names(run(talk(600,echo)+quiet(100)+talk(700,.4)+quiet(900),playing=lambda ms:not 600<=ms<700 and ms<1100)[1])==['cut','end']); ck('talking over it does',names(ev)==['cut','end'],names(ev)); t=ev[0][1]-1500; ck('after a quarter of a second',220<t<420,t); ck('with what was said until then',ev[0][2]>=13*640,ev[0])
    late=lambda ms:ms<1500 or ms>=3500; _,ev=run(talk(1500,echo)+quiet(2000)+talk(700,.35)+quiet(1000),playing=late); ck('words right at the start of a later answer are heard',names(ev)==['cut','end'],names(ev)); _,ev=run(talk(1500,echo)+quiet(2000)+talk(3000,echo),playing=late); ck('its echo at the start of a later answer does not interrupt it',names(ev)==[],names(ev))
    _,ev=run(quiet(800)+talk(200,.35)+quiet(1500),playing=lambda ms:True); ck('a short knock does not',names(ev)==[],names(ev))
    g=G.Gate('quick'); e=g.echo; g.was_echo(); ck('less sensitive after an echo',g.echo>e)
    _,ev=run(quiet(500)+talk(600,.8)+quiet(700)+talk(700,.08)+quiet(900)); ck('soft speech soon after a loud bang is still heard',names(ev)==['start','end']*2,names(ev))
    g,ev=run(talk(61500)); ck('a turn ends after a minute',names(ev)[:2]==['start','end'],names(ev))
def words():
    R='Here are the newest files. **Report.pdf** is 2 MB, from 3.5 days ago.\n\n1. First one, e.g. this.\n2. Second\n\n```py\nprint(1. )\n```\nDone! See [the site](https://a.b/c_(d)).\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n**Sources**\n- [x](https://x.y)'; full=W.speakable(R)
    ck('read aloud without code, tables, links and sources',full=='Here are the newest files. Report.pdf is 2 MB, from 3.5 days ago. First one, e.g. this. Second. The code is on the screen. Done! See the site. The table is on the screen.',full)
    x='';ok=True
    for i in range(len(R)+1):
        r=W.ready(R[:i]); ok=ok and r.startswith(x) and full.startswith(r); x=r
    ck('while it is written, only more is added',ok); ck('nothing before the first sentence ends',W.ready('Here are the')=='' and W.ready('Here. A')=='Here.')
    for h in('**Sources looked at:**','**Sources**','Sources:','## Sources','Source:'): ck('%s is not read out'%h,W.speakable('It is 5. More.\n\n'+h+'\n- [A b](https://a.b)')=='It is 5. More.',W.speakable('It is 5. More.\n\n'+h+'\n- [A b](https://a.b)'))
    ck('the word sources in a sentence is',W.speakable('Sources of energy are many.')=='Sources of energy are many.')
    ck('bare addresses are not spelled out','http' not in W.speakable('See https://a.b/c?d=1 now.')); ck('emphasis and symbols',W.speakable('# Title\n*so* `x_y` \u2192 b \U0001F600')=='Title. so x_y to b.',W.speakable('# Title\n*so* `x_y` \u2192 b \U0001F600')); ck('a file name keeps its underscores',W.speakable('my_file_name.txt is there.')=='my_file_name.txt is there.')
    q=W.pieces(' '.join('Sentence number %d is here.'%i for i in range(40))); ck('pieces: a short first one, none too long',q[0]=='Sentence number 0 is here.' and all(len(x)<=W.PIECE for x in q),[len(x) for x in q]); long=W.pieces('word '*300); ck('a sentence without an end is cut at a space',all(len(x)<=W.PIECE for x in long) and ' '.join(long).split()==['word']*300,[len(x) for x in long]); ck('one endless word',''.join(W.pieces('x'*900))=='x'*900)
    for t,k in {'stop':'stop','Stop. Stop!':'stop','Okay, stop, please.':'stop','Never mind.':'stop','bye':'bye','Okay, goodbye.':'bye','Good night!':'bye','What did you say?':'again','Can you repeat that please?':'again','um':'','Hmm.':'','':'','...':'','What is the bye law?':'request','Stop the music player and delete the old logs':'request','thank you':'request','yes':'request','Wait, stop, what about yesterday?':'request','no':'request'}.items(): ck('meaning of %r'%t,W.meaning(t)==k,W.meaning(t))
    ck('echo of its own words',W.is_echo('the newest file is report','Sure. The newest file is Report.pdf.')); ck('an answer is no echo',not W.is_echo('no the other one from yesterday','The newest file is Report.pdf.') and not W.is_echo('the newest','The newest file'))
    ck('heard: all, half, none',W.heard([('one two three four.',1),('five six seven eight',.5),('nine',0)])=='one two three four. five six',W.heard([('one two three four.',1),('five six seven eight',.5),('nine',0)]))
    st=lambda role,status='running',**k:{'role':role,'status':status,**k}
    ck('progress: files',W.progress([st('brain','done'),st('files')])=="I'm still going through your files."); ck('progress: helpers',W.progress([st('coding',agent=True),st('research','done',agent=True)])=='1 of my 2 helpers is done so far.',W.progress([st('coding',agent=True),st('research','done',agent=True)])); ck('progress: nothing specific, nothing said',W.progress([st('brain')])=='' and W.progress([])=='')
def basic():
    B['v']=['It is sunny. You can go out without a coat today.']; g=Page(); g.speak('what is the weather'); ck('the request reaches the brain',g.job() and g.kinds('job')[0]['text']=='what is the weather'); ck('words show while speaking',until(lambda:any(e['text']=='what' for e in g.kinds('partial')))); ck('the answer is spoken in order',until(lambda:'You can go out without a coat today.' in g.played),g.played); ck('nothing else was said',g.played==['It is sunny.','You can go out without a coat today.'],g.played)
    m=brain()[-1]['body']['messages']; ck('the brain knows it is spoken','read aloud' in m[-1]['content'] and m[-1]['content'].startswith('what is the weather')); ck('saved like a typed message',[x['text'] for x in last()]==['what is the weather','It is sunny. You can go out without a coat today.'],last()); ck('states on the page',[e['state'] for e in g.kinds('state')][:2]==['listening','hearing'] and 'speaking' in [e['state'] for e in g.kinds('state')],g.kinds('state'))
    until(lambda:g.fin>=2); B['v']=['It will rain. Take a coat.']; g.speak('and tomorrow'); ck('a second request',g.job(2) and idle()); m=brain()[-1]['body']['messages']; ck('one conversation: the first answer goes along, complete',any(x['role']=='assistant' and x['content']=='It is sunny. You can go out without a coat today.' for x in m),m); until(lambda:'Take a coat.' in g.played)
    g.speak('say that again'); n=len(g.played); ck('it repeats without asking the brain',until(lambda:g.played[n:]==['It will rain.','Take a coat.']) and len(g.kinds('job'))==2,g.played); g.speak('um'); time.sleep(1.8); ck('um is not a request',len(g.kinds('job'))==2)
    hears=[c for c in Z.LOG if c['what']=='hear']; ck('silence was not sent',sum(c['sound'] for c in hears)/32000<8,sum(c['sound'] for c in hears)/32000); until(lambda:not g.now and not g.line); g.speak('goodbye'); ck('goodbye ends it',until(lambda:g.kinds('end'),7) and g.kinds('end')[0]['why']=='You said goodbye.' and W.BYE in g.played,g.kinds('end')); g.done()
    r=M.launch('typed',()) if B.update(v=['ok']) is None else 0; idle(); ck('a typed message has no such hint','read aloud' not in brain()[-1]['body']['messages'][-1]['content'])
def cutting():
    Z.SET['word']=.35; full='First sentence here. The second sentence is much longer and goes on and on for a while. The third one is never heard.'; B['v']=[full]; g=Page(); g.speak('tell me'); ck('speaking',until(lambda:g.now and g.now[2].startswith('The second')),g.played); time.sleep(1); n=len(g.got); B['v']=['Alright, something else.']; g.speak('no the other thing please',900,.5); t=time.time(); ck('talking over it silences it',until(lambda:g.kinds('cut') and not g.now,3)); ck('within a second',time.time()-t<1.1,time.time()-t)
    ck('the new request is answered',g.job(2) and idle()); rows=data.rows('SELECT * FROM messages ORDER BY id'); a=rows[1]; heard=a['text']; ck('only what was heard is kept',heard.startswith('First sentence here. The second') and 5<=len(heard.split())<=11 and full.startswith(heard),heard); ck('the full answer is still there for the screen',json.loads(a['extra'])['full']==full and threads.page()['messages'][1]['cut'] is True)
    m=brain()[-1]['body']['messages']; old=[x['content'] for x in m if x['role']=='assistant'][-1]; ck('the brain is told what was heard',old==heard+W.HEARD_ONLY and 'third one' not in json.dumps(m),old); ck('the page is told too',g.kinds('trim') and g.kinds('trim')[0]['heard']==heard); ck('the rest is not spoken','The third' not in ' '.join(g.played) or g.played[-1].startswith('Alright'),g.played)
    until(lambda:any(x.startswith('Alright') for x in g.played)); until(lambda:not g.now and not g.line); B['v']=['One two three. Four five six seven eight nine ten eleven twelve.']; g.speak('count'); g.job(3); until(lambda:g.now and g.now[2].startswith('Four')); k=len(g.played); g.speak('',600,.6); ck('a cough: silent, then it goes on from that sentence',until(lambda:len(g.played)>k,5) and g.played[k].startswith('Four'),g.played[k:]); idle(); ck('and nothing was trimmed',last()[1]['text'].endswith('twelve.') and 'cut' not in json.loads(last()[1]['extra']),last()[1])
    k=len(g.played); e=g.s.gate.echo; until(lambda:g.now); g.speak('four five six seven',600,.5); ck('its own echo: goes on, less sensitive',until(lambda:len(g.played)>k,5) and g.s.gate.echo>e and len(g.kinds('job'))==3,(g.played[k:],e,g.s.gate.echo)); until(lambda:not g.now and not g.line,9)
    g.done()
def early():
    Z.SET['word']=.3; fake.DELAY['v']=1.2; B['v']=['Both together.']; g=Page(); g.speak('find my report'); g.job(); g.speak('from last week'); ck('more words before the answer: one request',g.job(2) and g.kinds('job')[1]['text']=='find my report from last week',g.kinds('job')); idle(); ck('the first one leaves no trace for the brain','Too early' not in json.dumps(brain()[-1]['body']['messages'])); ck('only the new answer is spoken',until(lambda:'Both together.' in g.played) and 'Too early.' not in g.played,g.played); fake.DELAY['v']=0
    until(lambda:not g.now and not g.line); B['v']=['A short start. '+'Then many more words follow in this sentence. '*30]; g.speak('long one'); g.job(3); until(lambda:g.now and g.now[2].startswith('Then')); time.sleep(.4); k=len(Z.spoken()); g.speak('stop',500,.5); until(lambda:M.VoiceApp.current() is None and g.kinds('trim')); time.sleep(1.2); ck('stop: silent, no comment',not g.now and not g.line and W.STOPPED not in g.played,g.played[-3:]); ck('and no more speech is made',len(Z.spoken())-k<=2,Z.spoken()[k:]); ck('trimmed as well',last()[1]['text'].startswith('A short start. Then') and len(last()[1]['text'])<400,last()[1]['text'])
    B['v']=['x. '*3+'word '*20+'end. '+'A sentence of some length is here again. '*60]; k=len(g.played); g.speak('very long'); g.job(4); Z.SET['word']=.005; idle(); ck('a very long answer is not read to the end',until(lambda:g.played[-1].endswith(W.REST),12) and sum(map(len,g.played[k:]))<W.LONGEST+100,g.played[-1:]); g.done()
def tools():
    Z.SET['word']=.05; real=M.TOOLS['ask_coder']; hold=threading.Event(); orig=M.ask_model
    def slow(job,sid,role,msgs): 
        job.step(sid,status='running')
        while not hold.wait(.05):
            if job.cancel.is_set(): raise M.Stopped()
        job.step(sid,status='done'); return 'the code'
    M.ask_model=slow; T.ACK_AFTER,T.PROGRESS_AFTER,T.PROGRESS_AGAIN=.3,1.0,1.2
    B['v']=[[('ask_coder','write it')],'It is written.']; g=Page(); g.speak('write a program'); g.job(); ck('its first words, or a short line',until(lambda:any(x in W.ACKS for x in g.played)) and g.played[0] in ('Let me hand this over.',*W.ACKS),g.played); ck('then what it is doing',until(lambda:"I'm still writing the code." in g.played,6),g.played); time.sleep(3.2); ck('at most twice',g.played.count("I'm still writing the code.")==2,g.played)
    j=M.CURRENT[0]; g.speak('also check the mail'); ck('new speech waits while tools work',until(lambda:g.kinds('later') and any(x in g.played for x in W.LATER)) and M.CURRENT[0] is j and not j.cancel.is_set(),g.played); B['v']=['And the second thing.','It is written.']; hold.set(); ck('then it is done next',g.job(2) and g.kinds('job')[1]['text']=='also check the mail',g.kinds('job')); ck('both answers are spoken',until(lambda:'And the second thing.' in g.played) and 'It is written.' in g.played,g.played); idle(); ck('the first answer stayed whole',data.rows('SELECT text FROM messages ORDER BY id')[1]['text']=='It is written.')
    hold.clear(); B['v']=[[('ask_coder','x')],'never']; g.speak('another program'); g.job(3); until(lambda:'call1_1' in M.CURRENT[0].steps); g.speak('stop'); ck('stop ends running work',until(lambda:M.VoiceApp.current() is None) and last()[1]['state']=='stopped' and until(lambda:W.STOPPED in g.played),(last()[1],g.played[-2:])); hold.set()
    until(lambda:not g.now and not g.line); M.ask_model=orig; F=__import__('files'); path=os.path.join(os.environ.get('TEMP','.'),'voice_test_%d.txt'%os.getpid()); B['v']=[[('create_file',{'path':path,'content':'hi'})],'Fine.']; g.speak('make a file'); g.job(4); j=M.CURRENT[0]; ck('approval is asked on the screen',until(lambda:j.asks) and until(lambda:W.OK_ON_SCREEN in g.played),g.played[-2:]); g.speak('yes do it'); until(lambda:len(g.kinds('later'))>=2); ck('a spoken yes approves nothing',bool(j.asks) and not os.path.exists(path)); B['v']=['ok','Fine.']; M.api_approve({'id':j.id,'ask':next(iter(j.asks)),'allow':False}); idle(); ck('denied on the screen: no file',not os.path.exists(path))
    until(lambda:len(g.kinds('job'))>=5); idle(); g.done()
def pre():
    """a few words before a tool call are spoken, but are not the answer"""
    Z.SET['word']=.05; got=T.Session.say; hold=threading.Event(); orig=M.ask_model; M.ask_model=lambda *a:(hold.wait(8),'r')[1]
    s=T.Session(M.VoiceApp,KEY,{**T.DEFAULTS,'pause':'quick'}); j=M.Job('t',KEY); j.voice=True; th=threading.Thread(target=s._follow,args=(j,)); M.CURRENT[0]=j; th.start()
    j.step('brain1',role='brain',answer=True); j.emit('delta',id='brain1',text='Let me check that. '); until(lambda:s.clips); ck('said at once',[c.text for c in s.clips]==['Let me check that.'],s.clips); j.step('brain1',answer=False); j.step('call1_1',role='files',status='running'); until(lambda:s.clips[0].job is None); ck('but it is not the answer',s.clips[0].job is None); s.cut_at=(s.clips[0].n,1); ck('so nothing is trimmed when tools work',s._settle()=={} and j.heard is None)
    j.step('brain2',role='brain',answer=True); j.emit('delta',id='brain2',text='Found it. The'); until(lambda:any(c.text=='Found it.' for c in s.clips)); j.step('brain2',output=''); j.emit('delta',id='brain2',text='A better answer. '); until(lambda:any('better' in c.text for c in s.clips)); ck('a fallback model starts over',[c.text for c in s.clips if c.job]==['A better answer.'],[(c.text,bool(c.job)) for c in s.clips])
    j.answered=True; j.emit('final',text='A better answer. With more.\n\nSources\n- [a](https://a.b)',state='done'); th.join(3); ck('the end follows, sources do not',[c.text for c in s.clips if c.job][-1]=='With more.' and len([c for c in s.clips if c.job])==2,[c.text for c in s.clips]); s.end(); hold.set(); M.ask_model=orig
    s=T.Session(M.VoiceApp,KEY,T.DEFAULTS); s.queue.put(None); j=M.Job('t',KEY); j.voice=True; th=threading.Thread(target=s._follow,args=(j,)); th.start(); j.emit('final',text='Broken',state='failed'); th.join(3); ck('a failure is said plainly',[c.text for c in s.clips]==[W.FAILED],[c.text for c in s.clips]); s.end()
def trouble():
    Z.SET['word']=.03; B['v']=['Fine.']; g=Page(); g.speak(14); Z.HEARS.append('second model heard this'); ck('the second model takes over with all the sound',g.job() and g.kinds('job')[0]['text']=='second model heard this',g.got[-3:]); h=[c for c in Z.LOG if c['what']=='hear']; ck('it got everything from the start',h[-1]['sound']>=.7*32000 and h[-1]['h']['function-id']==P.HEAR[1][1],[c['sound'] for c in h]); idle(); until(lambda:'Fine.' in g.played)
    B['v']=['One. Two is here.']; Z.SET['speak_fail']=14; g.speak('hello'); g.job(2); ck('no voice: the user is told once',until(lambda:g.kinds('trouble')) and 'only on the screen' in g.kinds('trouble')[-1]['text'],g.kinds('trouble')); idle(); time.sleep(.6); ck('once',len([e for e in g.kinds('trouble') if 'answer is only' in e['text']])==1,g.kinds('trouble')); ck('the answer is saved',last()[1]['text']=='One. Two is here.'); Z.SET['speak_fail']=0; B['v']=['Back again.']; g.speak('hi'); ck('the voice comes back by itself',until(lambda:'Back again.' in g.played),g.played); until(lambda:not g.now)
    k=len(g.kinds('trouble')); g.speak(14); Z.HEARS.append(14); ck('not recognised: please repeat',until(lambda:len(g.kinds('trouble'))>k) and 'say it again' in g.kinds('trouble')[-1]['text']); time.sleep(.7); 
    for i in(2,3): g.speak(14); Z.HEARS.append(14); until(lambda:len(g.kinds('trouble'))>=k+i); time.sleep(.7)
    ck('three times: it ends itself',until(lambda:g.kinds('end')) and 'ended' in g.kinds('end')[0]['why'] and T.LIVE[0] is None,g.kinds('end')); g.done(); Z.HEARS.clear()
    g=Page(); g.speak(16); ck('a refused key says so',until(lambda:g.kinds('trouble')) and 'key' in g.kinds('trouble')[0]['text'] and not Z.HEARS,g.kinds('trouble')); g.done(); S.pop('nvapi_key'); T.SETTINGS['on']=True
    try: M.api_voice_start({}); ck('no key',False)
    except ValueError as e: ck('no key: a clear message','No NVIDIA key' in str(e))
    S['nvapi_key']=KEY; Z.SET['speak_fail']=8; M.LIMIT.until=0; T.LINES.clear(); g=Page(); ck('too many requests: the whole app slows down',until(lambda:M.LIMIT.until>time.monotonic()+5)); Z.SET['speak_fail']=0; M.LIMIT.until=0; g.done()
def ending():
    T.PAGE_GONE=1; g=Page(); g.on=False; ck('the page is gone: it ends',until(lambda:g.s.over.is_set(),4)); g.done(); T.PAGE_GONE=10
    g=Page(); g.s.settings['idle']=.03; ck('nobody speaks: it hangs up',until(lambda:g.kinds('end'),5) and 'Nobody spoke' in g.kinds('end')[0]['why'],g.got[-1:]); g.done()
    a=Page(); b=Page(); ck('a second voice chat ends the first',until(lambda:a.s.over.is_set()) and T.LIVE[0] is b.s); a.done(); ck('and stays itself',T.LIVE[0] is b.s); b.done(); ck('nothing is left',T.LIVE[0] is None)
    n=threading.active_count(); g=Page(); g.done(); ck('its threads end',until(lambda:threading.active_count()<=n,4),(n,threading.active_count()))
    B['v']=['Later.']; used=M.LIMIT.used(); g=Page(); g.speak('count me'); g.job(); idle(); until(lambda:'Later.' in g.played); ck('speech counts in requests per minute',M.LIMIT.used()-used>=3,M.LIMIT.used()-used); g.done()
    B['v']=['Slow.']; fake.DELAY['v']=1; g=Page(); g.speak('work on'); g.job(); g.done(); ck('ending the voice does not stop the work',idle() and last()[1]['text']=='Slow.' and last()[1]['state']=='done',last()[1]); fake.DELAY['v']=0
def http_():
    S.pop('voice',None); T.load(None); srv=M.Server(('127.0.0.1',0),M.Handler); threading.Thread(target=srv.serve_forever,daemon=True).start(); port=srv.server_port
    def call(method,path,body=None,ctype='application/json',**h):
        c=http.client.HTTPConnection('127.0.0.1',port,timeout=20); c.request(method,path,body if isinstance(body,bytes) else json.dumps(body) if body is not None else None,{'Content-Type':ctype,**h}); r=c.getresponse(); d=r.read(); c.close()
        try: return r.status,json.loads(d)
        except ValueError: return r.status,d
    st=call('GET','/api/state')[1]['voice']; ck('off by default',st['on'] is False and st['live'] is False and M.talk.DEFAULTS['on'] is False,st); r=call('POST','/api/voice/start',{}); ck('off: it does not start',r[0]==400 and 'Settings' in r[1]['error'] and T.LIVE[0] is None,r)
    r=call('POST','/api/voice',{'on':True,'voice':'Leo'}); ck('saved settings',r[1]['voice']['on'] and S['voice']=={'on':True,'voice':'Leo','pause':'standard','idle':2},S.get('voice')); T.load(None); T.load(S['voice']); ck('kept for the next start',T.SETTINGS['voice']=='Leo')
    for bad in({'on':1},{'voice':'Bob'},{'pause':'x'},{'idle':3},{'idle':True},{'voice':['Leo']}): r=call('POST','/api/voice',bad); ck('refused %r'%bad,r[0]==400 and S['voice']['voice']=='Leo',r)
    T.load({'on':True,'voice':'Bob'}); ck('damaged settings: off',T.SETTINGS['on'] is False); T.load(S['voice'])
    sid=call('POST','/api/voice/start',{})[1]['id']; live=T.LIVE[0]; B['v']=['Over the web.']; Z.HEARS.append('hello from the page'); raw=quiet(600)+talk(700)+quiet(1500); O='application/octet-stream'; ok=[call('POST','/api/voice/audio?s=%s&c=0&ms=0&f=0'%sid,raw[i:i+3840],O)[0] for i in range(0,len(raw),3840)]; ck('sound is taken',set(ok)=={200},ok)
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=20); c.request('GET','/api/voice/events?s='+sid); r=c.getresponse(); seen=[]
    while not any(e['t']=='clip' and e['text']=='Over the web.' for e in seen):
        l=r.readline()
        if l.startswith(b'data: '): seen.append(json.loads(l[6:]))
    ck('events reach the page',{'state','cut','job','clip'}<={e['t'] for e in seen},{e['t'] for e in seen}); n=seen[-1]['n']; r2=call('GET','/api/voice/clip?s=%s&n=%d'%(sid,n)); ck('and the sound',r2[0]==200 and len(r2[1])==len(live.clip(n).sound)>1000,(r2[0],len(r2[1]))); c.close()
    ck('mic script',b'registerProcessor' in call('GET','/voice/mic.js')[1]); ck('no other file of the folder',call('GET','/voice/session.py')[0]==404 and call('GET','/voice/../main.py')[0]==404)
    ck('wrong session',call('POST','/api/voice/audio?s=nope',b'\0\0',O)[0]==410 and call('GET','/api/voice/clip?s=nope&n=1')[0]==404 and call('GET','/api/voice/events?s=')[0]==404); ck('wrong clip',[call('GET','/api/voice/clip?s=%s&n=%s'%(sid,x))[0] for x in('999','-1','x','')]==[404]*4); ck('odd numbers do no harm',call('POST','/api/voice/audio?s=%s&c=-5&ms=1e9&f=%s'%(sid,'9'*50),b'\1',O)[0]==200)
    for h in({'Origin':'https://evil.example'},{'Host':'evil.example'}): ck('other sites cannot use it %r'%h,call('POST','/api/voice/audio?s='+sid,b'\0\0',O,**h)[0]==403 and call('POST','/api/voice/start',{},**h)[0]==403 and call('GET','/api/voice/events?s='+sid,**h)[0]==403)
    ck('voice flag cannot be set from outside',(B.update(v=['x']),idle(),call('POST','/api/run',{'job':'typed','voice':True}),idle())[3] and M.CURRENT[0].voice is False)
    big=http.client.HTTPConnection('127.0.0.1',port); big.putrequest('POST','/api/voice/audio?s='+sid); big.putheader('Content-Type',O); big.putheader('Content-Length','2000000'); big.endheaders(); ck('too much sound at once',big.getresponse().status==413); big.close()
    call('POST','/api/voice',{'on':False}); ck('switching off ends it',live.over.is_set() and T.LIVE[0] is None); page=call('GET','/')[1].decode(); ck('the page has the switch and the button','id="voOn"' in page and 'id="mic"' in page and 'Off by default' in page)
    ck('no key in what the page gets',KEY not in json.dumps(call('GET','/api/state')[1])); ck('voice code has no way to approve',not any(w in inspect.getsource(T)+inspect.getsource(M.VoiceApp) for w in('api_approve','.asks')))
name=sys.argv[1]; {'http':http_}.get(name,globals().get(name))()
os._exit(0)
