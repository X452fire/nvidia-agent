# Shows the real glow for a few seconds and checks it against Windows itself. No mouse, no keyboard, and no picture is kept.
# Run by hand in the app's own Python: glow_real.py <folder for the report>. Not part of runall.sh, because it can be seen.
import ctypes,json,os,subprocess,sys,time
sys.dont_write_bytecode=True; HERE=os.path.dirname(os.path.abspath(__file__)); FILES=os.path.join(os.path.dirname(HERE),'files') if os.path.basename(HERE)=='tests' else HERE; sys.path.insert(0,FILES)
import numpy as np
from PIL import ImageGrab
from screenctl import dpi; dpi.make_aware()
from screenctl import capture,glow as G,real,win
from ctypes import wintypes as W
u=win.user32; OUT=open(os.path.join(sys.argv[1] if len(sys.argv)>1 else HERE,'glow_real.txt'),'w',encoding='utf8')
def ck(n,ok,info=''): print('PASS' if ok else 'FAIL',n,'' if ok else info,file=OUT,flush=True)
def strips(pid=None):
    found=[]; u.EnumWindows(win.EACH(lambda h,_:found.append(h) or True),0); return [h for h in found if win._text(u.GetClassNameW,h)==G.CLASS and (pid is None or win._pid(h)==pid)]
def until(f,t=3):
    end=time.time()+t
    while time.time()<end:
        if f(): return True
        time.sleep(.01)
    return bool(f())
def edge(box=None): return np.asarray(ImageGrab.grab(box or (0,0,W_,6),all_screens=True).convert('RGB')).astype(int)
scr=G.screens(); W_,H_=scr[0][0][2],scr[0][0][3]; me=os.getpid(); print('python',sys.version.split()[0],'screens',scr,file=OUT)
ck('nothing there before',not strips()); front=u.GetForegroundWindow(); others=[(w.hwnd,w.rect) for w in win.windows()]; before=edge()
full=lambda:G.GLOW.edges and all(e.level==1 for e in G.GLOW.edges.values()); inside=(50,50,W_-50,H_-50)
t=time.time(); G.GLOW.start(lambda:inside); ck('shown and faded in within a second',until(full,2) and time.time()-t<1,time.time()-t); s=strips(me); ck('four windows a screen',len(s)==4,len(s))
r=[win._rect(h) for h in s]; ck('exactly along the edges, in real pixels',min(x[0] for x in r)==0 and min(x[1] for x in r)==0 and max(x[2] for x in r)==W_ and max(x[3] for x in r)==H_,r)
ck('visible, on top, click-through, no keyboard, no taskbar',all(u.IsWindowVisible(h) and u.GetWindowLongW(h,-20)&G.STYLE==G.STYLE for h in s)); ck('Windows leaves it out of pictures',all(e.unseen for e in G.GLOW.edges.values()))
ck('the window in front is still in front',u.GetForegroundWindow()==front); hit=[real.user32.WindowFromPoint(W.POINT(x,y)) for x,y in ((W_//2,1),(1,H_//2),(W_-2,H_//2),(W_//2,H_-2),(3,3))]; ck('at the edge Windows finds the window below, so clicks go there',not set(hit)&set(s),hit)
ck('it is no window for the screen agent',{h for h,_ in others}=={w.hwnd for w in win.windows()} or not set(s)&{w.hwnd for w in win.windows()}); now=edge(); ck('a real picture of the edge does not show it',np.abs(now-before).mean()<12 and (now.min(axis=2)>=250).mean()<.9 or (before.min(axis=2)>=250).mean()>.9,(np.abs(now-before).mean(),(now.min(axis=2)>=250).mean()))
f=win.foreground(); fr=capture.grab(f) if f and not f.small else None; ck('the picture for the model is not blacked out',fr is None or not capture.empty(fr.img))
for h in s: u.SetWindowDisplayAffinity.argtypes=[W.HWND,W.DWORD]
# made visible for pictures, to prove that it is really drawn
real_aff=G.user32.SetWindowDisplayAffinity; G.GLOW.close(); ck('close: gone at once',not strips(me)); g=G.GLOW=capture.glow.GLOW=G.Glow(); keep=G.UNSEEN; G.UNSEEN=0
class Seen(G.Edge):
    def __init__(s,*a): super().__init__(*a); s.unseen=False
g.edge=Seen; g.start(lambda:inside); until(lambda:g.edges and all(e.level==1 for e in g.edges.values())); time.sleep(.2); now=edge((0,0,W_,2)); ck('really white at the edge of the screen',(now.min(axis=2)>=250).mean()>.97,(now.min(axis=2)>=250).mean()); side=edge((0,H_//3,2,H_//3*2)); ck('and at the side',(side.min(axis=2)>=250).mean()>.97)
with g.clear(): now=edge((0,0,W_,2)); ck('goes dark for a picture where Windows cannot leave it out',(now.min(axis=2)>=250).mean()<.9 or (before[:2].min(axis=2)>=250).mean()>.9,(now.min(axis=2)>=250).mean())
time.sleep(.3); ck('and comes back',(edge((0,0,W_,2)).min(axis=2)>=250).mean()>.97); G.UNSEEN=keep
s=strips(me); u.PostMessageW(W.HWND(s[0]),0x10,0,0); ck('closed from outside: made again',until(lambda:len(strips(me))==4 and s[0] not in strips(me),3),strips(me)); t=time.time(); g.stop(); ck('fades out and is gone',until(lambda:not strips(me),2),strips(me)); print('faded out in %.2f s'%(time.time()-t),file=OUT)
for i in range(12):
    g=G.Glow(); g.start(lambda:inside); ok=until(lambda:len(strips(me))==4 and g.edges and all(e.level>.3 for e in g.edges.values()),2); g.stop(); ok=ok and until(lambda:not strips(me),2)
    if not ok: break
ck('12 times in a row, every time',ok,i); ck('still the same window in front',u.GetForegroundWindow()==front); print('end',file=OUT,flush=True); OUT.close(); os._exit(0)
