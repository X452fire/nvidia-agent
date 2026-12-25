# The REAL mouse and keyboard on the real screen, through the whole screen agent, with prepared replies instead of a model: nothing goes to NVIDIA.
# Run by hand, only after telling the user: hands_real.py <part> <empty folder> <scratch_window.cs compiled as ScratchTest.exe>. Not part of runall.sh.
# Parts: looks (no input), window (every kind of input), user (interruptions, stop key), drags (interrupted six times), notepad, chrome (the user's own Chrome window comes to the front, nothing is pressed in it), mine (a new Chrome window with a profile of its own). Input can only reach the scratch window, or Notepad in the last part.
import ctypes,json,os,re,subprocess,sys,threading,time
sys.dont_write_bytecode=True; HERE=os.path.dirname(os.path.abspath(__file__)); FILES=os.path.join(os.path.dirname(HERE),'files') if os.path.basename(HERE)=='tests' else HERE; sys.path.insert(0,FILES)
from screenctl import dpi; dpi.make_aware()
import screenctl as SC
from screenctl import agent,audit,capture,clip,glow as G,inputs,kill,policy,real,takeover,win
PART,OUT,EXE=sys.argv[1:4]; REP=open(os.path.join(OUT,PART+'.txt'),'w',encoding='utf8'); say=lambda *a:print(*a,file=REP,flush=True)
def ck(n,ok,info=''): say('PASS' if ok else 'FAIL',n,'' if ok else info)
audit.PATH=os.path.join(OUT,PART+'-audit.jsonl'); agent.auto=lambda:True
MAY={'notepad.exe'} if PART=='notepad' else {'scratchtest.exe','chrome.exe'} if PART in ('chrome','mine','model2') else {'scratchtest.exe'}; PIDS=set(); rule=policy.blocked  # PIDS: when filled, only these programs
policy.blocked=lambda w,more=frozenset():rule(w,more) or ('' if w.process in MAY and (not PIDS or w.pid in PIDS) else 'it is not part of this test')  # asked before every single key and click
SC.SETTINGS.update(SC.DEFAULTS,mode='control',steps=60,seconds=300); S=SC.SCREEN[0]=real.Screen(); u=win.user32
SPENT={}  # where the time goes: {part: [calls, seconds]}
def timed(owner,name):
    f=getattr(owner,name)
    def g(*a,**k):
        t=time.perf_counter()
        try: return f(*a,**k)
        finally: c=SPENT.setdefault(name,[0,0]); c[0]+=1; c[1]+=time.perf_counter()-t
    setattr(owner,name,g)
for n in ('grab','snapshot','focused','same','point','activate','click','move','windows','front','at','type_text','key'): timed(S,n)
for n in ('settle','look','effect','changed','shield','preview'): timed(agent.Task,n)
def spent(): say('  seconds:',{k:(v[0],round(v[1],2)) for k,v in sorted(SPENT.items(),key=lambda x:-x[1][1])}); SPENT.clear()
def until(f,t=5):
    end=time.time()+t
    while time.time()<end:
        if f(): return True
        time.sleep(.01)
    return bool(f())
class Job:
    def __init__(s): s.id='real'; s.cancel=threading.Event(); s.asking=False; s.said=[]; s.cards=[]
    def step(s,sid,**f): s.cards.append(f)
    def stop(s): s.cancel.set()
    def ask(s,*a): raise RuntimeError('asked in Auto mode')
LOOKS=[]
def body(m): return m['content'] if isinstance(m['content'],str) else m['content'][0]['text']
def play(*steps):
    """steps: action lists, or functions that get the last look. Returns (text, ok, job, seconds)."""
    it=iter(steps); j=Job(); LOOKS.clear()
    def decide(ms):
        t=body(ms[-1]); LOOKS.append((time.time(),t)); x=next(it,None)
        if callable(x): x=x(t)
        if x is None: return {'text':'','calls':[{'name':'done','args':{'result':'end','ok':True}}]}
        return {'text':'','calls':[{'name':'computer_actions','args':{'plan':'step %d'%len(LOOKS),'actions':x if isinstance(x,list) else [x]}}]}
    t=time.time(); text,ok=agent.run(j,'c',PART,decide,SC.setup,S); return text,ok,j,round(time.time()-t,2)
def item(look,name,role=''):
    m=re.search(r'^(\d+) (%s) "(%s[^"]*)"'%(role or r'\w+',re.escape(name)),look,re.M)
    if not m: raise RuntimeError('no item %s in: %s'%(name,look[:1500]))
    return {'element':int(m[1]),'name':m[3]}
on=lambda name,act='element_click',role='',**k:lambda look:{'action':act,**item(look,name,role),**k}
key=lambda k,**x:{'action':'key','keys':k,**x}
def results(n): return re.search(r'Last results: (.*)',LOOKS[n][1])[1] if len(LOOKS)>n and 'Last results' in LOOKS[n][1] else ''
def pause(): return [json.loads(l) for l in open(audit.PATH,encoding='utf8')] if os.path.exists(audit.PATH) else []
say('screens',G.screens(),'python',sys.version.split()[0]); start=S.front()
if PART!='notepad':
    LOG=os.path.join(OUT,PART+'-window.log'); open(LOG,'w').close(); P=subprocess.Popen([EXE,LOG]); lines=lambda:[l.rstrip('\r\n').split('\t',1)[1] for l in open(LOG,encoding='utf8') if l.endswith('\n') and '\t' in l]  # not a line that is still being written
    WIN=lambda:next((w for w in win.windows() if w.pid==P.pid),None); until(WIN); until(lambda:lines()); S.activate(WIN()); time.sleep(.3)
    say('window',WIN(),lines()[0]); BX,BY=map(int,lines()[0].split()[1:3])
def at(x,y):
    """Picture coordinates of a place on the board."""
    t=agent.CURRENT[0]; return {'x':round((BX+x-t.frame.origin[0])*t.part),'y':round((BY+y-t.frame.origin[1])*t.part)}
def raw(*items): u.SendInput(len(items),(inputs.Input*len(items))(*items),ctypes.sizeof(inputs.Input))  # unmarked, so it counts as the user's
def push(n=12,dx=30):
    for _ in range(n): raw(inputs.Input(0,inputs.Either(mouse=inputs.Mouse(dx,0,0,1,0,0)))); time.sleep(.012)
def press(*vks):
    for v in vks: raw(inputs.Input(1,inputs.Either(key=inputs.Key(v,0,0,0,0))))
    time.sleep(.12)
    for v in reversed(vks): raw(inputs.Input(1,inputs.Either(key=inputs.Key(v,0,2,0,0))))
strips=lambda:[h for h in found() if win._text(u.GetClassNameW,h)==G.CLASS]
def found(): f=[]; u.EnumWindows(win.EACH(lambda h,_:f.append(h) or True),0); return [h for h in f if win._pid(h)==os.getpid()]
def looks():
    """No input at all: how long a look takes."""
    SC.SETTINGS['mode']='look'; r=play(*[{'action':'wait','ms':1}]*4); say(r); spent(); SC.SETTINGS['mode']='control'
def window():
    before=clip.save(); points=[(20,20),(840,20),(430,200),(20,380),(840,380),(333,77)]; want=[]
    def spot(p,act='click',**k):
        def f(look):
            a=at(*p); t=agent.CURRENT[0]; want.append((p,(BX+p[0],BY+p[1]),t.part)); return {'action':act,**a,**k}
        return f
    r=play(on('Count up'),*[spot(p) for p in points]); say(r[0],r[1],r[3],'s'); d=[tuple(map(int,l.split()[2:4])) for l in lines() if l.startswith('down')]; off=[max(abs(a-b[1][0]),abs(c-b[1][1])) for (a,c),b in zip(d,want)]
    ck('left click on a button','count 1' in lines(),lines()); ck('six places at 125%% scaling, picture at %.2f: at most 1 pixel off'%want[0][2],len(d)==6 and max(off)<=1,(d,want)); spent(); say('  pixels off:',off,' seconds a step:',[round(b[0]-a[0],2) for a,b in zip(LOOKS,LOOKS[1:])])
    u.MoveWindow(P.pid and WIN().hwnd,40,40,2440,1400,True); time.sleep(.4); global BX,BY; r_=win._rect(WIN().hwnd); shift=(BX,BY); n=len(lines()); want.clear()
    pt=win.W.POINT(0,0); child=[]; u.EnumChildWindows(WIN().hwnd,win.EACH(lambda h,_:child.append(h) or True),0); rects=[win.W.RECT() for _ in child]; [u.GetWindowRect(h,ctypes.byref(q)) for h,q in zip(child,rects)]; q=max((q for q in rects),key=lambda q:(q.right-q.left)*(q.bottom-q.top)); BX,BY=q.left+1,q.top+1
    r=play(*[spot(p) for p in points[:3]]); d=[tuple(map(int,l.split()[2:4])) for l in lines()[n:] if l.startswith('down')]; off=[max(abs(a-b[1][0]),abs(c-b[1][1])) for (a,c),b in zip(d,want)]
    ck('the same in a large window, picture made smaller to %.2f: at most 2 pixels off'%want[0][2],len(d)==3 and max(off)<=2 and want[0][2]<.6,(d,want)); say('  pixels off:',off)
    n=len(lines()); play(spot((300,200),'right_click'),spot((320,210),'middle_click'),spot((500,100),'double_click'),spot((700,60),'triple_click'),spot((200,300),keys='ctrl+shift')); d=[l for l in lines()[n:] if l.startswith('down')]; f=lambda i:' '.join(d[i].split()[1:2]+d[i].split()[4:]) if len(d)>i else ''
    ck('right and middle button',f(0).startswith('Right') and f(1).startswith('Middle'),d); ck('double and triple click',len(d)>=7 and 'clicks 2' in d[3] and [x.split()[1] for x in d[2:7]]==['Left']*5,d); ck('click with ctrl and shift held','Shift, Control' in d[-1],d[-1:])
    n=len(lines()); r=play(on('Name','element_type',text='Ada Lovelace 42'),on('Note','element_type',text='This longer text is pasted: größer, naïve, 5 € and\na second line.'),on('Name','element_type',text='by key: aZ @#é!',by_key=True)); got=[l for l in lines()[n:] if l[:4] in ('name','note')]
    ck('short text in one go','name Ada Lovelace 42' in got and 'name Ada L' not in got,got[:4]); ck('longer text in one go, with special characters',[l for l in got if l.startswith('note')]==['note This longer text is pasted: größer, naïve, 5 € and|a second line.'],[l for l in got if l.startswith('note')]); ck('by key on request, with characters that have no key',got[-1]=='name by key: aZ @#é!',got[-3:]); ck('the clipboard is as before',clip.save()==before); say('  ',results(1),'|',results(2))
    n=len(lines()); play(on('Password','element_type',text='abc')); ck('a password field is refused','PASSWORD TOUCHED' not in lines() and 'Refused' in results(1),results(1))
    n=len(lines()); play(key('ctrl+l')); ck('shortcut ctrl+l','key L, Control' in lines()[n:] and 'The screen changed' in results(1),(lines()[n:],results(1)))
    n=len(lines()); play(on('Row 1','element_click','ListItem'),key('down',repeat=5),{'action':'hold_key','keys':'shift','ms':500}); g=lines()[n:]; ck('a key five times',sum(l=='key Down' for l in g)==5,g); ck('a key held down',any('keyup ShiftKey' in l for l in g),g)
    stamp=[l.split('\t') for l in open(LOG,encoding='utf8').read().splitlines()]; sec=lambda s:sum(float(x)*m for x,m in zip(s.split(':'),(3600,60,1))); dn=[sec(a) for a,b in stamp if b.startswith('key ShiftKey')]; up=[sec(a) for a,b in stamp if b=='keyup ShiftKey']; ck('for half a second',up and dn and .45<=up[-1]-[x for x in dn if x<up[-1]][-1]<=.8,(dn[-3:],up[-2:]))
    n=len(lines()); play(on('Row 6','scroll','ListItem',dy=5),on('Row 2','scroll','ListItem',dy=-2)) if False else play(lambda l:{'action':'scroll','dy':5,**item(l,'Row 5','ListItem')}); g=[l for l in lines()[n:] if l.startswith('top')]; ck('scrolls the list down',g and int(g[-1].split()[1])>=10,g); say('  ',g[-1:])
    n=len(lines()); play(lambda l:{'action':'drag','path':[at(100,100),at(400,150),at(660,300)]}); g=[l for l in lines()[n:] if l.startswith('box')]; ck('drags the blue square into the red frame',g and abs(int(g[-1].split()[1])-620)<=3 and abs(int(g[-1].split()[2])-260)<=3,g); say('  ',g)
    n=len(lines()); r=play(on('Dead button'),on('Dead button'),on('Dead button'),on('Dead button'),key('f9'),key('f8')); g=[l for l in lines()[n:] if l=='dead']; ck('a button that does nothing: given up, and it says what was tried',len(g)<=3 and not r[1] and 'Dead button' in r[0],(g,r[0])); say('  ',r[0],'| presses:',len(g))
def drags(times=6):
    """The user's hand comes in while the app drags. A clear movement: well over the 80 ms under which it counts as a bump."""
    takeover.QUIET=0; good=0; far=[]
    for _ in range(times):
        n=len(lines()); k=len(pause()); threading.Thread(target=lambda n=n:(until(lambda:any(l.startswith('down') for l in lines()[n:])),push()),daemon=True).start()
        play(lambda l:{'action':'drag','path':[at(400,20),at(800,20),at(800,200),at(400,200),at(400,20)]}); g=lines()[n:]
        good+='broken off' in [e['event'] for e in pause()[k:]] and not u.GetAsyncKeyState(1)&0x8000
    ck('during a drag: broken off and the button let go, %d of %d'%(good,times),good==times)
def user():
    takeover.QUIET=0  # so that input without a device, which is all a program can make, counts as a hand
    long='The quick brown fox jumps over the lazy dog. '*5; typed=lambda n:next((l for l in reversed(lines()[n:]) if l.startswith('note')),'note ')[5:]
    n=len(lines()); T=[0]
    def later(wait,do): threading.Thread(target=lambda:(until(lambda:len(typed(n))>wait,10),T.__setitem__(0,time.time()),do()),daemon=True).start()
    later(20,push); r=play(on('Note','element_type',text=long,by_key=True),lambda l:key('ctrl+l')); a=typed(n); ev=[e for e in pause() if e['event'] in ('broken off','paused','resumed')]
    ck('the mouse moves while it types: typing ends at once',20<len(a)<40,len(a)); ck('it says so, waits, and looks again before the next action',[e['event'] for e in ev]==['broken off','paused','resumed'] and any('Paused because you moved the mouse' in (c.get('paused') or '') for c in r[2].cards) and 'Broken off in the middle' in LOOKS[1][1] and LOOKS[1][0]-T[0]>=agent.CALM and r[1],(ev,LOOKS[1][1][:300])); say('  letters typed: %d of %d. New look %.1f s after the movement began'%(len(a),len(long),LOOKS[1][0]-T[0]))
    n=len(lines()); later(15,lambda:press(16)); r=play(on('Note','element_type',text=long,by_key=True)); ck('a key of the user has the same effect',any('used the keyboard' in (c.get('paused') or '') for c in r[2].cards),r[2].cards[-3:])
    def bump():
        for _ in range(20): push(1,9); push(1,-9)
    n=len(lines()); later(10,bump); r=play(on('Name','element_type',text='a desk was bumped but this goes on',by_key=True)); time.sleep(.5); bump(); ck('a bumped desk does not stop it',not any(c.get('paused') for c in r[2].cards) and 'name a desk was bumped but this goes on' in lines()[n:],lines()[n:][-1:])
    drags(1)
    n=len(lines()); threading.Thread(target=lambda:(until(lambda:len(typed(n))>10,10),agent.tell('write it in capitals')),daemon=True).start(); r=play(lambda l:[{'action':'element_type',**item(l,'Note'),'text':'first text, by key please','by_key':True},{'action':'element_click',**item(l,'Count up')}]); ck('a message in the middle: the next action is dropped',not any(l.startswith('count') for l in lines()[n:]) and 'sent a new message' in LOOKS[1][1] and r[2].said==['write it in capitals'],(lines()[n:][-2:],LOOKS[1][1][:300]))
    n=len(lines()); later(15,lambda:press(17,18,19)); t=time.time()
    try: play(on('Note','element_type',text=long,by_key=True)); ck('the stop key',False)
    except agent.Halted: over=time.time(); a=typed(n); ck('Ctrl+Alt+Pause ends the task in the middle of typing',len(a)<40 and over-T[0]<.6,(len(a),over-T[0])); ck('and the glow is gone',until(lambda:not strips(),1),strips()); say('  stopped %.2f s after the key'%(over-T[0]))
    time.sleep(.4); ck('no key or button is left pressed',not any(u.GetAsyncKeyState(v)&0x8000 for v in (1,2,4,16,17,18,91)))
    g=lines()[n:]; ck('no letter is sent after the stop key',not [l for l in g[g.index('key Pause, Control, Alt'):] if l.startswith('key ')][1:],g[-6:])
def as_app():
    """The test window stands in for this app: it gets its title and lies in front, over everything that is behind it."""
    u.MoveWindow(WIN().hwnd,0,0,2400,1400,True); win.user32.SetWindowTextW(win.W.HWND(WIN().hwnd),policy.OWN_TITLE); S.activate(WIN()); time.sleep(.4)
def differs(a,b): x=[i.convert('L').resize((320,200)).tobytes() for i in (a,b)]; return sum(abs(p-q)>24 for p,q in zip(*x))/len(x[0])
def switching(which,wanted,goal):
    """Asks for the window and checks with Windows itself, not with the app, what is on the real screen."""
    from PIL import ImageGrab
    seen=[]
    def step(act):
        def f(look): t=agent.CURRENT[0]; seen.append((look,t.frame.img.copy(),ImageGrab.grab(all_screens=True).convert('RGB'),u.GetForegroundWindow())); return act
        return f
    before=len(pause()); r=play(step({'action':'switch_window',**which}),step(None)); a,b=seen[0],seen[1]; w=wanted(); on=[win.at(w.rect[0]+(w.rect[2]-w.rect[0])*i//6,w.rect[1]+(w.rect[3]-w.rect[1])*k//6) for i in range(1,6) for k in range(1,6)]; mine=sum(bool(q) and q.pid==w.pid for q in on)
    ck(goal+': the first look says that this app is in front','window of this app itself' in a[0] and 'Window in front' not in a[0],a[0][:200]); ck(goal+': the request is done',"is in front on the user's screen now" in results(1),results(1))
    ck(goal+': Windows says it is the window in front',b[3]==w.hwnd,(b[3],w.hwnd)); ck(goal+': it covers its place on the desktop (%d of 25 points)'%mine,mine>=23,[q and q.process for q in on])
    d=differs(b[1],b[2]); ck(goal+': the picture for the model is the real desktop (%.1f%% differs from a picture by another way)'%(100*d),d<.03); ck(goal+': and it is another one than before (%.0f%% changed)'%(100*differs(a[1],b[1])),differs(a[1],b[1])>.1); ck(goal+': the picture is the whole screen',b[1].size==(2560,1600),b[1].size)
    ck(goal+': nothing was pressed or typed',{e.get('action') for e in pause()[before:] if e['event']=='done'}=={'switch_window'}); say('  whole task without a model: %.1f s'%r[3])
def chrome():
    w0=next((w for w in win.windows() if w.process=='chrome.exe' and w.title and not policy.own(w)),None)
    if not w0: return ck("the user's Chrome is open",False)
    was=w0.small; as_app(); find=lambda:win.window(w0.hwnd)
    switching({'text':'chrome'},find,"the user's Chrome, by name"); as_app(); switching({'window':1},find,"the user's Chrome, by number")
    if was: u.ShowWindow(w0.hwnd,6)
def own_chrome():
    page=os.path.join(OUT,'page.html'); open(page,'w',encoding='utf8').write('<title>Scratch page</title><body style="background:#cde;font:40px sans-serif"><h1>Scratch page</h1><p>The code word is Marigold.</p><button>Nothing</button>')
    c=subprocess.Popen([r'C:\Program Files\Google\Chrome\Application\chrome.exe','--user-data-dir='+os.path.join(OUT,'profile'),'--no-first-run','--no-default-browser-check','--start-maximized','--new-window','file:///'+page.replace('\\','/')])
    find=lambda:next((w for w in win.windows() if w.process=='chrome.exe' and 'Scratch page' in w.title),None); until(find,15); time.sleep(1); PIDS.update((P.pid,find().pid)); return c,find
def mine():
    c,find=own_chrome()
    try:
        as_app(); switching({'text':'my Chrome window'},find,'a new Chrome window'); u.ShowWindow(find().hwnd,6); time.sleep(.5); as_app(); switching({'text':'chrome'},find,'the same one, minimised')
        SC.SETTINGS['mode']='look'; as_app(); time.sleep(agent.CALM); switching({'text':'chrome'},find,'in look mode')
    finally: u.PostMessageW(win.W.HWND(find().hwnd),0x10,0,0); until(lambda:not find(),5)
def notepad():
    path=os.path.join(OUT,'scratch note.txt'); text='This sentence was typed by the Nvidia Agent on the real screen.'; more='\n'.join('Line %d of the scratch note'%i for i in range(1,81)); mine=lambda l:any(t in l.split('\n')[0] for t in ('Untitled','scratch note','This sentence was typed'))
    was={w.hwnd for w in win.windows() if w.process=='notepad.exe'}; say('Notepad was open before:',bool(was))
    def safe(then):
        def f(look):
            if not mine(look): raise RuntimeError('not my own tab: '+look.split('\n')[0])
            return then(look) if callable(then) else then
        return f
    def blank(look):
        if 'Untitled' not in look.split('\n')[0] or re.search(r'Document .*contains',look): raise RuntimeError('the new tab is not empty: '+look[:300])
        return {'action':'type','text':text}
    def close(look): return key('ctrl+w') if 'This sentence was typed' in look.split('\n')[0] or 'scratch note' in look.split('\n')[0] else {'action':'wait','ms':1}
    def no(look): return {'action':'element_click',**item(look,"Don't save",'Button')} if "Don't save" in look else {'action':'wait','ms':1}
    def inside(x,y): t=agent.CURRENT[0]; return {'x':round((t.target.rect[0]+x-t.frame.origin[0])*t.part),'y':round((t.target.rect[1]+y-t.frame.origin[1])*t.part)}
    field=lambda l:{'action':'element_type',**item(l,'File name',r'(?:Edit|ComboBox)'),'text':path}
    try:
        play({'action':'open_app','text':'Notepad'},close,no)  # a tab that an earlier run left behind
        n=[l[1].split('\n')[0] for l in LOOKS]; say('  first looks:',[x[:90] for x in n])
        r=play({'action':'wait','ms':1},key('ctrl+n'),blank,safe(key('ctrl+s')),field,on('Save','element_click','Button')); say(r[0],r[1],r[3],'s'); [say('  look %d: %s | %s'%(i,l[1].split('\n')[0],results(i))) for i,l in enumerate(LOOKS)]
        until(lambda:os.path.exists(path),3); ck('Notepad: opened, typed, saved with the Save button',os.path.exists(path) and open(path,encoding='utf8').read()==text,os.path.exists(path) and open(path,encoding='utf8').read())
        r=play(safe([key('ctrl+end'),{'action':'type','text':'\n'+more},key('ctrl+s')]),safe(key('ctrl+home')),safe(lambda l:{'action':'scroll','dy':8,**inside(400,300)}),safe(lambda l:{'action':'drag','path':[inside(60,200),inside(300,330)]})); [say('  look %d: %s'%(i,results(i))) for i in range(len(LOOKS))]
        until(lambda:len(open(path,encoding='utf8').read())>1000,3); got=open(path,encoding='utf8').read().replace('\r\n','\n'); ck('eighty lines added in one go, saved with ctrl+s',got==text+'\n'+more,(len(got),got[:120])); ck('scrolled','The screen changed' in results(3),results(3)); ck('dragged over the text','The screen changed' in results(4),results(4))
        f=capture.grab(S.front()); f and f.img.save(os.path.join(OUT,'notepad.png'))
    finally:
        w=S.front()
        if w and w.process=='notepad.exe' and w.title.lower().startswith('save'): play(key('esc'))
        if w and w.process=='notepad.exe': play(close,no)
        time.sleep(.5); left=[w for w in win.windows() if w.process=='notepad.exe' and w.hwnd not in was]
        for w in left: u.PostMessageW(win.W.HWND(w.hwnd),0x10,0,0)  # the window that this test opened
        say('Notepad closed again:',until(lambda:not [w for w in win.windows() if w.process=='notepad.exe' and w.hwnd not in was],3))
try: globals()[PART]()
except BaseException as e:
    import traceback; say('FAIL ended early',repr(e)); say(traceback.format_exc()[-1500:])
finally:
    if PART!='notepad': P.terminate()
    G.GLOW.close(); say('steps in the log:',len(pause()))
    if start and u.GetForegroundWindow()!=start.hwnd: u.SetForegroundWindow(start.hwnd)
os._exit(0)
