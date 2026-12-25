"""Fake NVIDIA endpoint + settings kept in memory. Behaviour per model can be scripted via RULES[model] = [codes...]"""
import json,time,threading,sys
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
sys.dont_write_bytecode=True
NOTOOLS=set(); CODER={'f':None}; AGENT={'f':None,'delay':None,'live':0,'max':0}; SMALL={}; EMB={'f':None}; STORE={}; LOG=[]; RULES={}; BRAIN={'v':[]}; DELAY={'v':0.02}; L=threading.Lock()
MD='''## Result\n\nHere is **bold**, *italic*, `code <b>` and a [link](https://example.com).\n\n1. First\n   - nested one\n   - nested two\n2. Second\n\n| Model | Use |\n|---|---|\n| ultra | thinking |\n| kimi | code |\n\n```python\ndef hi(name):\n    return f"<b>{name}</b>"\n```\n\n> A quote\n\n<img src=x onerror="window.pwned=1"> [bad](javascript:alert(1))\n'''
SMALL_KINDS=('route','title','window','split','learn','label')
class F(BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def j(s,c,d,h={}):
        b=json.dumps(d).encode(); s.send_response(c); [s.send_header(k,v) for k,v in h.items()]; s.send_header('Content-Length',str(len(b))); s.end_headers(); s.wfile.write(b)
    def do_POST(s):
        b=json.loads(s.rfile.read(int(s.headers['Content-Length'])))
        m=b['model']; sysm=b['messages'][0]['content'] if 'messages' in b else ''
        kind='embed' if 'input' in b else 'agent' if 'You are a sub-agent' in sysm else 'brain' if 'You are the main brain' in sysm else 'coder' if 'You are the coding' in sysm else 'reasoner' if 'You are the reasoning' in sysm else next((k for k,p in dict(route='You sort the messages',title='You keep a short running',window='You keep the running summary',split='You sort an old chat',learn="You keep the user's Second",label='You name groups').items() if sysm.startswith(p)),'step')
        with L:
            LOG.append({'t':time.time(),'model':m,'kind':kind,'body':b,'auth':s.headers['Authorization']}); r=RULES.get(m); code=r.pop(0) if r else 200
        if code=='deg': return s.j(400,{'detail':'DEGRADED function cannot be invoked'})
        if code=='screen': return s.j(503,{'error':{'message':'content safety screening is temporarily unavailable'}})
        if code=='hang': time.sleep(6); return
        if code=='drop': 
            s.send_response(200); s.end_headers(); s.wfile.write(b'data: {"choices":[{"delta":{"content":"half"}}]}\n\n'); return
        if code!=200: return s.j(code,{'e':'x'},{'Retry-After':'1'} if code==429 else {})
        if m in NOTOOLS and 'tools' in b: return s.j(400,{'detail':'"auto" tool choice requires --enable-auto-tool-choice and --tool-call-parser to be set'})
        if kind=='embed':
            if EMB['f']: return s.j(200,{'data':[{'index':i,'embedding':EMB['f'](t)} for i,t in enumerate(b['input'])]})
            v=lambda t:[1.0 if w in t.lower() else 0.01 for w in ('cat','car','tax','sun')]
            return s.j(200,{'data':[{'index':i,'embedding':v(t)} for i,t in enumerate(b['input'])]})
        done=sum(1 for x in b['messages'] if x.get('tool_calls')); turn=(BRAIN['v'][done] if kind=='brain' and done<len(BRAIN['v']) and b.get('tool_choice')!='none' else None)
        if kind=='agent' and AGENT['f']: turn=AGENT['f'](b)
        if kind in ('coder','reasoner') and CODER['f']: turn=CODER['f'](b)
        if isinstance(turn,str): out=turn; turn=None
        elif turn: out='Let me hand this over. '
        elif kind in SMALL_KINDS: q=SMALL.get(kind); out=q(b) if callable(q) else (q.pop(0) if q else '{}')
        else: out=MD if kind=='brain' else 'output of '+b['messages'][-1]['content'][-30:]
        s.send_response(200); s.send_header('Content-Type','text/event-stream'); s.end_headers(); slow=AGENT['delay'] if kind=='agent' and AGENT['delay'] is not None else DELAY['v']
        if kind=='agent':
            with L: AGENT['live']+=1; AGENT['max']=max(AGENT['max'],AGENT['live'])
        w=lambda d:(s.wfile.write(b'data: '+json.dumps(d).encode()+b'\n\n'),s.wfile.flush())
        try:
            for _ in range(3): w({'choices':[{'delta':{'reasoning_content':'hm'}}]}); time.sleep(slow)
            for i in range(0,len(out),12): w({'choices':[{'delta':{'content':out[i:i+12]}}]}); time.sleep(slow)
            for i,(n,a) in enumerate(turn or []):
                a=json.dumps(a) if isinstance(a,dict) else a if a.startswith('!') else json.dumps(a and {('query' if n=='search_notes' else 'task'):a}); a=a.lstrip('!'); w({'choices':[{'delta':{'tool_calls':[{'index':i,'id':'x%d'%time.time_ns(),'function':{'name':n,'arguments':a[:5]}}]}}]}); w({'choices':[{'delta':{'tool_calls':[{'index':i,'function':{'arguments':a[5:]}}]}}]})
            w({'choices':[{'delta':{},'finish_reason':'tool_calls' if turn else 'stop'}]}); s.wfile.write(b'data: [DONE]\n\n')
        except OSError: LOG.append({'t':time.time(),'kind':'client_gone','model':m})
        finally:
            if kind=='agent':
                with L: AGENT['live']-=1
def store(op,k,value=None):
    if op=='set': STORE[k]=json.loads(json.dumps(value))
    if op=='remove': STORE.pop(k,None)
    return json.loads(json.dumps(STORE.get(k)))
def start(port=0):
    class S(ThreadingHTTPServer): daemon_threads=True
    s=S(('127.0.0.1',port),F); threading.Thread(target=s.serve_forever,daemon=True).start(); return s.server_port
