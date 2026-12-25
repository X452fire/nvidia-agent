import sys,os,time,json,threading,http.client,io,zipfile,shutil,re
sys.dont_write_bytecode=True
H=os.path.dirname(os.path.abspath(__file__)); sys.path[:0]=[H,os.environ.get('ROOM',os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),'files')),H+r'\lib']
import fake,main as M,files as F,attach as A,threads; M.upkeep=lambda *a:None
p=fake.start(); M.store=fake.store; M.BASE='http://127.0.0.1:%d/v1'%p
S=fake.STORE; KEY='nvapi-'+'x'*30; S['nvapi_key']=KEY; fake.DELAY['v']=0; M.LIMIT.rpm=1000; B=fake.BRAIN; D=M.DEFAULT_MODELS
import logging; logging.disable(logging.CRITICAL)
name=sys.argv[1]; T=os.path.expanduser('~')+r'\NvidiaAgentTest\%s-%s'%(name,time.strftime('%H%M%S')); IN,OUT=T+r'\in',T+r'\out'; os.makedirs(IN); os.makedirs(OUT)
F.BACKUPS=T+r'\backups'
def ck(n,c,extra=''): print(('PASS ' if c else 'FAIL ')+n,extra if not c else '')
def w(path,text): open(path,'w',encoding='utf8',newline='').write(text); return path
def rd(path): return open(path,encoding='utf8',newline='').read()
def go(calls,answer=None,text='do it',attached=(),stop_on_ask=False):
    """answer: True/False/callable(ask) -> clicks through the real api_approve; None: nobody clicks"""
    B['v']=[[c] if isinstance(c,tuple) else c for c in calls]+['Finished.']; n=len(fake.LOG)
    if text=='do it': text='do it %d'%time.time_ns()  # else the result cache answers
    j=M.Job(text,KEY,M.get_models(),attached); M.CURRENT[0]=j; j.asked=[]
    def clicker():
        i=0
        while not j.ended:
            with j.cond:
                if i>=len(j.events): j.cond.wait(.2)
                new=j.events[i:]; i+=len(new)
            for e in map(json.loads,new):
                if e['t']=='ask':
                    j.asked.append(e['ask'])
                    if stop_on_ask: time.sleep(.3); j.stop()
                    elif answer is not None: M.api_approve({'id':j.id,'ask':e['ask']['id'],'allow':answer(e['ask']) if callable(answer) else answer})
    t=threading.Thread(target=clicker); t.start(); M.execute(j); t.join(); j.log=fake.LOG[n:]; j.ev=[json.loads(e) for e in j.events]; j.fin=[e for e in j.ev if e['t']=='final'][0]
    j.tools=[m['content'] for m in [l for l in j.log if l['kind']=='brain'][-1]['body']['messages'] if m['role']=='tool']
    return j
def auto(**k): S['files']={'mode':'auto','deny':[],**k}
last=lambda: S['filelog'][-1]
def att(name,data=None): return {**A.read(name,data or open(H+'/pdf/'+name,'rb').read()),'id':'x','name':name,'size':9}

def docs():
    x=A.read('text.pdf',open(H+'/pdf/text.pdf','rb').read()); ck('pdf text','Maple Street Bakery' in x['text'] and '382.50' in x['text'] and not x['images'],x['text'][:200])
    t=time.time(); x=A.read('scan.pdf',open(H+'/pdf/scan.pdf','rb').read()); ck('scanned pdf drawn, blank page left out',len(x['images'])==1 and not x['text'] and x['images'][0][1].startswith('data:image/jpeg') and x['thumb'],x['note']); print('   scan took %.1fs'%(time.time()-t),x['note'])
    import base64; open(H+'/scan_page.jpg','wb').write(base64.b64decode(x['images'][0][1].split(',')[1]))
    def bad(n,d,want):
        try: A.read(n,d); ck('refused '+n,False)
        except A.Unreadable as e: ck('refused %s: %s'%(n,e),want in str(e),str(e))
    bad('locked.pdf',open(H+'/pdf/locked.pdf','rb').read(),'protected'); bad('broken.pdf',b'%PDF-1.4 rubbish','damaged'); bad('a.exe',b'MZ\0\0\1\2','not supported'); bad('empty.txt',b'','empty'); bad('old.doc',b'\xd0\xcf','docx'); bad('fake.png',b'hello','damaged'); bad('big.txt',b'a'*(A.MAX_FILE+1),'too big')
    x=A.read('shapes.png',open(H+'/pdf/shapes.png','rb').read()); ck('png',x['kind']=='image' and len(x['thumb'])<12000)
    from PIL import Image
    for f in ('WEBP','GIF','JPEG'):
        b=io.BytesIO(); Image.new('RGB',(3000,1000),'red').save(b,f); x=A.read('a.'+f.lower(),b.getvalue()); ck(f+' read and made smaller',x['kind']=='image')
    b=io.BytesIO(); Image.new('RGBA',(50,50),(0,0,0,0)).save(b,'PNG'); im=A.open_image(b.getvalue()); ck('see-through becomes white',im.getpixel((5,5))==(255,255,255))
    b=io.BytesIO(); z=zipfile.ZipFile(b,'w'); W='xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'; z.writestr('word/document.xml','<w:document %s><w:body><w:p><w:r><w:t>Hello </w:t></w:r><w:r><w:t>Word</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>A1</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>B1</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>'%W); z.close(); ck('word',A.read('a.docx',b.getvalue())['text']=='Hello Word\nA1 | B1')
    from openpyxl import Workbook; wb=Workbook(); wb.active.append(['Item','Price']); wb.active.append(['Tea',2.5]); b=io.BytesIO(); wb.save(b); ck('excel','Tea | 2.5' in A.read('a.xlsx',b.getvalue())['text'])
    ck('utf-16 and cp1252',A.read('a.txt','héllo'.encode('utf-16'))['text']=='héllo' and A.read('a.txt','héllo'.encode('cp1252'))['text']=='héllo'); x=A.read('l.txt',b'x'*150000); ck('long text cut with a note','part of it' in x['note'] and len(x['text'])<101000)
def attached():
    j=go([],text='What is due?',attached=[att('text.pdf')]); m=j.log[0]['body']['messages'][-1]['content']; ck('pdf text reaches the brain',isinstance(m,str) and '382.50' in m and m.startswith('What is due?')); ck('usual model',j.log[0]['model']==D['brain'][0])
    ck('chat keeps the chip',threads.page()['messages'][-2]['files'][0]['name']=='text.pdf' and threads.page()['messages'][-2]['content']=='What is due?'); h=json.dumps(threads.context()); ck('history has the name, not the text','text.pdf' in h and '382.50' not in h)
    j=go([],text='and now?'); ck('not in the next turn','382.50' not in json.dumps(j.log[0]['body']) and 'no longer visible' in json.dumps(j.log[0]['body']))
    j=go([],text='',attached=[att('shapes.png')]); m=j.log[0]['body']['messages'][-1]['content']; ck('picture sent as image part',[x['type'] for x in m]==['text','text','image_url'] and 'only the attached' in m[0]['text'])
    ck('no image data stored','base64' not in json.dumps(threads.context()) and max(len(f['thumb']) for c in threads.page()['messages'] for f in c.get('files',[]))<12000)
    S['models']={**D,'brain':['x/blind','x/also-blind']}; j=go([],text='see?',attached=[att('shapes.png')]); s=j.steps['brain1']; ck('blind brain -> vision model, and it says so',j.log[0]['model']==D['vision'][0] and s['model']==D['vision'][0] and 'blind cannot see pictures' in s['task'],s)
    j=go([],text='hi'); ck('blind brain used again without picture',j.log[0]['model']=='x/blind')
    S['models']={**D,'coder':['x/blind']}; j=go([('ask_coder','rebuild it')],text='code this',attached=[att('shapes.png'),att('text.pdf')]); c=[l for l in j.log if l['kind']=='coder'][0]['body']['messages']; ck('blind coder gets text only',all(isinstance(m['content'],str) for m in c) and 'cannot be shown' in json.dumps(c) and '382.50' in json.dumps(c))
    j=go([],text='many',attached=[att('shapes.png')]*12); m=j.log[0]['body']['messages'][-1]['content']; ck('at most 10 pictures, and it says so',sum(x['type']=='image_url' for x in m)==10 and '2 more pictures' in m[0]['text'])
def outage():
    for m in D['vision']: fake.RULES[m]=['screen']
    j=go([],text='see?',attached=[att('shapes.png')]); ck('outage is explained, one try per model',j.fin['state']=='failed' and 'content check is down' in j.fin['text'] and len(j.log)==3,(j.fin,len(j.log)))
def manual():
    f=w(IN+r'\a.txt','one\ntwo\nthree\n'); S['files']={'mode':'manual','deny':[]}
    acts=[('list_folder',{'path':IN}),('read_file',{'path':f}),('search_files',{'folder':IN,'text':'two'}),('create_file',{'path':IN+r'\new.txt','content':'x'}),('create_folder',{'path':IN+r'\sub'}),('move_item',{'path':f,'new_path':IN+r'\b.txt'}),('delete_item',{'path':f})]
    before=sorted(os.listdir(IN))
    for a in acts:
        j=go([a],False); ck('denied '+a[0],len(j.asked)==1 and 'Denied by the user' in j.tools[0] and j.steps['call1_1']['status']=='denied' and last()['state']=='denied' and 'three' not in json.dumps(j.log),(j.tools,last()))
    ck('nothing changed',sorted(os.listdir(IN))==before and rd(f)=='one\ntwo\nthree\n')
    n=[]; j=None
    def slow(a): n.append(sorted(os.listdir(IN))==before); time.sleep(1); n.append(sorted(os.listdir(IN))==before); return True
    j=go([acts[3]],slow); ck('nothing happens before the click',n==[True,True] and rd(IN+r'\new.txt')=='x')
    j=go([acts[1],('edit_file',{'path':f,'old_text':'two','new_text':'TWO'})],True); ck('read then edit after two clicks',len(j.asked)==2 and rd(f)=='one\nTWO\nthree\n'); ck('edit card shows a diff','-two' in j.asked[1]['preview'] and '+TWO' in j.asked[1]['preview'] and j.asked[1]['kind']=='diff',j.asked[1])
    j=go([('delete_item',{'path':f})],stop_on_ask=True); ck('stop while asking = nothing done',j.fin['state']=='stopped' and os.path.exists(f)); j.ended=True
    for bad in ('true',1,None,'yes'):
        j=go([('delete_item',{'path':f})],lambda a:bad); ck('allow=%r is not a yes'%(bad,),os.path.exists(f))
    try: M.api_approve({'id':j.id,'ask':'nope','allow':True}); ck('unknown question',False)
    except ValueError: ck('unknown question refused',True)
    def tamper(a): time.sleep(.05); w(f,'someone else\n'); return True
    j=go([('delete_item',{'path':f})],tamper); ck('changed after the preview -> not done',os.path.exists(f) and 'changed on disk' in j.tools[0],j.tools)
def automatic():
    auto(); f=w(IN+r'\a.txt','one\r\ntwo\r\nthree\r\n'); o=w(OUT+r'\o.txt','outside')
    j=go([[('create_folder',{'path':IN+r'\sub'}),('create_file',{'path':IN+r'\sub\n.txt','content':'héllo\n'}),('list_folder',{'path':IN+r'\sub'})],('read_file',{'path':f}),('edit_file',{'path':f,'old_text':'one\ntwo','new_text':'1\n2'}),('move_item',{'path':IN+r'\sub\n.txt','new_path':IN+r'\m.txt'})])
    ck('runs without asking, in order',not j.asked and j.fin['state']=='done' and rd(IN+r'\m.txt')=='héllo\n' and 'n.txt' in j.tools[2],(j.asked,j.tools)); ck('CRLF kept',rd(f)=='1\r\n2\r\nthree\r\n',rd(f)); ck('log filled',[e['action'] for e in S['filelog']]==['Create a folder','Create a file','List a folder','Read a file','Edit a file','Move or rename'] and all(e['state']=='done' and e['t'] and e['path'] for e in S['filelog'])); ck('page gets log entries',sum(e['t']=='filelog' for e in j.ev)==6)
    ck('backup made before the edit',any(rd(os.path.join(F.BACKUPS,b))=='one\r\ntwo\r\nthree\r\n' for b in os.listdir(F.BACKUPS)))
    j=go([[('read_file',{'path':o}),('move_item',{'path':f,'new_path':OUT+r'\x.txt'}),('delete_item',{'path':o}),('delete_item',{'path':OUT+r'\x.txt'})]]); ck('anywhere, deletes too, without asking',not j.asked and not os.listdir(OUT) and all(e['state']=='done' for e in S['filelog'][-4:]),(j.asked,j.tools))
    j=go([[('read_file',{'path':r'C:\Windows\win.ini'}),('list_folder',{'path':r'~\AppData\Local'}),('list_folder',{'path':'C:'}),('list_folder',{'path':r'C:\Program Files'})]]); ck('system places and drives can be read',not j.asked and 'fonts' in j.tools[0].lower() and 'Temp\\' in j.tools[1] and 'Windows\\' in j.tools[2] and 'Common Files' in j.tools[3],j.tools)
    j=go([('create_file',{'path':r'C:\Windows\room-test.txt','content':'x'})]); ck('Windows itself still says no where the account may not write','Windows does not allow' in j.tools[0] and last()['state']=='failed',j.tools)
    j=go([('create_file',{'path':IN+r'\WindowsPowerShell\profile.ps1','content':'x'})],False); ck('PowerShell folder always asks',len(j.asked)==1)
    auto(deny=[OUT]); w(OUT+r'\hid.txt','needle'); w(IN+r'\see.txt','needle'); j=go([[('read_file',{'path':OUT+r'\hid.txt'}),('list_folder',{'path':T}),('search_files',{'folder':T,'text':'needle'}),('delete_item',{'path':T})]]); ck('deny list closes a folder',all(x in j.tools[0] for x in('Not done','deny list')) and 'out\\' not in j.tools[1] and 'hid.txt' not in j.tools[2] and 'see.txt' in j.tools[2] and 'deny list' in j.tools[3],j.tools); auto()
    j=go([('create_file',{'path':IN+r'\.git\hooks\pre-commit','content':'x'})],False); ck('.git always asks','how a program works' in j.asked[0]['why'])
    for p in ('main.py','json.py','index.html','x.pyd'): j=F.why_ask(type('P',(),dict(path=os.path.join(F.HERE,p),to='',change=True,name='create_file'))()); ck('own program file asks: '+p,bool(j))
    for p in (F.APP+r'\store.json',F.APP+r'\meta.json',F.RUNTIME+r'\python.exe',F.BACKUPS+r'\x'): ck('asks: '+p[-40:],bool(F.why_ask(type('P',(),dict(path=p,to='',change=True,name='edit_file'))())) and not F.why_ask(type('P',(),dict(path=p,to='',change=False,name='read_file'))()))
    ck('plain file in own folder is free',not F.why_ask(type('P',(),dict(path=os.path.join(F.HERE,'notes.txt'),to='',change=True,name='create_file'))()))
    j=go([('read_file',{'path':IN+r'\m.txt'}),('ask_coder','use it')]); c=[l for l in j.log if l['kind']=='coder'][0]; ck('coder sees the files read','héllo' in c['body']['messages'][-1]['content'])
    w(IN+r'\k.txt','key='+KEY+' end'); j=go([('read_file',{'path':IN+r'\k.txt'})]); ck('keys in files are hidden',KEY not in json.dumps([l['body'] for l in j.log]) and 'hidden' in j.tools[0] and KEY not in json.dumps({k:v for k,v in S.items() if k!='nvapi_key'}),j.tools)
    j=go([('read_file',{'path':IN+r'\k.txt'}),('create_file',{'path':IN+r'\k.txt','content':'key='+F.HIDDEN,'overwrite':True})]); ck('a hidden key is not overwritten',KEY in rd(IN+r'\k.txt'),j.tools)
    j=go([[('list_folder',{'path':IN})]]*20); ck('endless file calls are cut off',len([l for l in j.log if l['kind']=='brain'])==M.MAX_TURNS+1 and j.fin['state']=='done',len(j.log))
def edges():
    auto(); f=w(IN+r'\a.txt','x\nx\n'); k={f}
    def no(name,args,want,known=k):
        try: F.plan(name,args,set(known)); ck('refused %s %s'%(name,args),False)
        except F.Refused as e: ck('%s %s: %s'%(name,str(args)[:90],e),want in str(e),str(e))
    no('edit_file',{'path':f,'old_text':'x','new_text':'y'},'2 times'); no('edit_file',{'path':f,'old_text':'q','new_text':'y'},'not found'); no('edit_file',{'path':f,'old_text':'x','new_text':'y'},'Read this file first',()); no('create_file',{'path':f,'content':'y'},'exists'); no('create_file',{'path':f,'content':'y','overwrite':True},'Read this file',()); no('create_file',{'path':IN+r'\a.docx','content':'y'},'Only text')
    for p,want in {r'\\server\share\x':'drive letter',r'\\?\C:\Windows':'drive letter',r'\\.\PhysicalDrive0':'drive letter','notes.txt':'full path',r'..\x':'full path',IN+r'\a.txt:stream':'characters',IN+r'\*.txt':'characters',IN+r'\con.txt':'reserves','':'No path'}.items(): no('read_file',{'path':p},want)
    for n in ('.env','server.pem','Passwords.xlsx','keys.json'): w(IN+'\\'+n,'topsecret'); no('read_file',{'path':IN+'\\'+n},'passwords or keys')
    r=F.plan('search_files',{'folder':IN,'text':'topsecret'},set()).run(None); ck('search does not show secrets',r=='Nothing found.',r); ck('but they are listed','keys.json' in F.plan('list_folder',{'path':IN},set()).run(None)); no('move_item',{'path':IN+r'\.env','new_path':IN+r'\plain.txt'},'still show'); F.plan('move_item',{'path':IN+r'\.env','new_path':OUT+r'\.env'},set()).go(); ck('and can be moved',os.path.exists(OUT+r'\.env'))
    for p in ('~',F.USUAL[0],'C:\\',r'C:\Users',r'C:\Windows',r'~\AppData\Roaming',F.APP,F.HERE): no('delete_item',{'path':p},'needs this folder itself')
    no('move_item',{'path':F.USUAL[1],'new_path':OUT+r'\d'},'needs this folder itself'); no('move_item',{'path':IN,'new_path':IN+r'\deep\in'},'into itself')
    for i,n in enumerate(('old.pdf','new.pdf','mid.pdf','z.txt')): w(IN+'\\'+n,'x'); os.utime(IN+'\\'+n,(1.7e9+[0,200,100,300][i],)*2)
    r=F.plan('list_folder',{'path':IN,'newest_first':True,'filter':'*.PDF'},set()).run(None); ck('newest PDF first, with dates',[l.split()[0] for l in r.split('\n')]==['new.pdf','mid.pdf','old.pdf'] and '2023-11-14' in r,r)
    import subprocess; subprocess.run(['cmd','/c','mklink','/J',IN+r'\jump',r'C:\Windows'],capture_output=True); subprocess.run(['cmd','/c','mklink','/J',IN+r'\hop',OUT],capture_output=True); w(OUT+r'\far.txt','needle')
    pl=F.plan('read_file',{'path':IN+r'\hop\far.txt'},set()); ck('links are followed to the real path',pl.path==OUT+r'\far.txt',pl.path); S['files']['deny']=[OUT]; no('read_file',{'path':IN+r'\hop\far.txt'},'deny list'); S['files']['deny']=[]; w(IN+r'\near.txt','a Needle here'); os.makedirs(IN+r'\.ssh'); w(IN+r'\.ssh\n.txt','a needle'); r=F.plan('search_files',{'folder':IN,'text':'needle'},set()).run(None); ck('search: finds text, skips junctions and secrets','near.txt' in r and 'far.txt' not in r and '.ssh' not in r,r)
    ck('ordinary names are not secret',not F.secret(IN+r'\tokens.css') and not F.secret(IN+r'\Key findings.pdf') and F.secret(IN+r'\token.json'))
    u=w(IN+r'\u.txt','a'); open(u,'wb').write('é1'.encode('cp1252')); pl=F.plan('edit_file',{'path':u,'old_text':'1','new_text':'2'},{u}); pl.go(); ck('encoding kept',open(u,'rb').read()=='é2'.encode('cp1252')); no('edit_file',{'path':u,'old_text':'2','new_text':'漢'},'cannot hold',{u})
    B['v']=[]; j=go([('read_file',{'path':5}) ],True); ck('wrong argument type refused',j.fin['state']=='failed' and 'could not be read' in j.fin['text'],j.fin)
    F.change_settings({'deny':[r'C:\Windows']}); ck('any folder can be denied',F.settings()['deny']==[r'C:\Windows'])
    for bad in ('x',5,r'C:\not\here'):
        try: F.change_settings({'deny':[bad]}); ck('bad deny entry',False)
        except ValueError: ck('bad deny entry refused: %r'%(bad,),True)
    S['files']={'mode':'auto','auto_delete':False,'folders':[IN]}; s=F.settings(); ck('old allow list is ignored, mode is kept',s=={'mode':'auto','deny':[]},s); S.pop('files'); ck('defaults',F.settings()=={'mode':'manual','deny':[]}); F.change_settings({'mode':'auto'}); ck('mode is kept in the store',S['files']['mode']=='auto')
def pictures():
    auto(); import shutil; shutil.copy(H+'/pdf/scan.pdf',IN+r'\scan.pdf'); shutil.copy(H+'/pdf/shapes.png',IN+r'\p.png'); shutil.copy(H+'/pdf/text.pdf',IN+r'\t.pdf')
    j=go([('read_file',{'path':IN+r'\t.pdf'})]); ck('text PDF from disk','382.50' in j.tools[0])
    j=go([[('read_file',{'path':IN+r'\scan.pdf'}),('read_file',{'path':IN+r'\p.png'})]]); m=j.log[-1]['body']['messages']; ck('scan and picture from disk are shown to the brain',m[-1]['role']=='user' and sum(x['type']=='image_url' for x in m[-1]['content'])==2 and m[-2]['role']=='tool' and 'shown after' in m[-2]['content'],m[-1]['role'])
    S['models']={**D,'brain':['x/blind']}; j=go([('read_file',{'path':IN+r'\p.png'})]); ck('blind brain hands over to vision',j.log[0]['model']=='x/blind' and j.log[-1]['model']==D['vision'][0] and 'cannot see' in j.steps['brain2']['task'],j.steps['brain2']); S.pop('models')
    fake.RULES[D['vision'][0]]=[200,'screen']; fake.RULES[D['vision'][1]]=['screen']; fake.RULES[D['vision'][2]]=['screen']; j=go([('read_file',{'path':IN+r'\scan.pdf'})]); ck('vision down -> goes on with the text',j.fin['state']=='done' and 'could not be looked at' in json.dumps(j.log[-1]['body']) and 'image_url' not in json.dumps(j.log[-1]['body']),(j.fin,len(j.log)))
def bin():
    auto(); f=w(IN+r'\note.txt','keep me'); os.makedirs(IN+r'\dir\deep'); w(IN+r'\dir\deep\x.txt','inside'); q=F.bin_items('C:\\')
    j=go([[('delete_item',{'path':f}),('delete_item',{'path':IN+r'\dir'})]]); new={i for i in F.bin_items('C:\\')-q if F.bin_origin(i).startswith(IN)}; ck('both gone from the folder',not os.path.exists(f) and not os.path.exists(IN+r'\dir'),j.tools); ck('both in the real Recycle Bin',sorted(F.bin_origin(i) for i in new)==sorted([f,IN+r'\dir']),[F.bin_origin(i) for i in new])
    d=S['filelog'][-2]['undo']['data']; ck('content is intact in the bin',rd(d)=='keep me')
    M.CURRENT[0]=None
    for e in list(S['filelog']): M.api_undo({'id':e['id']})
    ck('undo brings both back',rd(f)=='keep me' and rd(IN+r'\dir\deep\x.txt')=='inside'); ck('bin entries gone',not (F.bin_items('C:\\')&new)); ck('undo is logged, once',S['filelog'][-1]['action']=='Undo: Delete' and not F.shown(S['filelog'][0])['undo'])
    j=go([('read_file',{'path':f}),('edit_file',{'path':f,'old_text':'keep','new_text':'lose'}),('move_item',{'path':f,'new_path':IN+r'\n2.txt'}),('create_file',{'path':IN+r'\made.txt','content':'m'})]); ck('edited and moved',rd(IN+r'\n2.txt')=='lose me'); M.CURRENT[0]=None; L=[e for e in S['filelog'] if e.get('undo')]
    ck('three can be undone',[e['action'] for e in L]==['Edit a file','Move or rename','Create a file'],L)
    for e in reversed(L): M.api_undo({'id':e['id']})
    ck('all taken back',rd(f)=='keep me' and not os.path.exists(IN+r'\n2.txt') and not os.path.exists(IN+r'\made.txt'))
    j=go([('read_file',{'path':f}),('edit_file',{'path':f,'old_text':'keep','new_text':'lose'})]); w(f,'newer'); M.CURRENT[0]=None
    try: M.api_undo({'id':last()['id']}); ck('undo over newer work refused',False)
    except ValueError as e: ck('undo over newer work refused',rd(f)=='newer' and 'changed again' in str(e))
    o=F.bin_limit; F.bin_limit=lambda r:0; j=go([('delete_item',{'path':f})]); ck('bin off or too small -> not deleted',os.path.exists(f) and 'nothing was deleted' in j.tools[0]); F.bin_limit=o; ck('bin size is known',o('C:\\')>10**9)
    h=open(f); j=go([('delete_item',{'path':f})]); h.close(); ck('open file -> clear message',os.path.exists(f) and j.steps['call1_1']['status']=='failed',(j.tools,os.path.exists(f)))
def http_():
    srv=M.Server(('127.0.0.1',0),M.Handler); port=srv.server_port; threading.Thread(target=srv.serve_forever,daemon=True).start()
    def q(m,path,body=None,h={}):
        c=http.client.HTTPConnection('127.0.0.1',port,timeout=60); 
        try: c.request(m,path,body,h); r=c.getresponse(); return r.status,json.loads(r.read())
        except ConnectionError:
            if 'Origin' in h: return 403,{}  # refused before the body was read
            raise
    J={'Content-Type':'application/json'}; O={'Content-Type':'application/octet-stream'}; pdf=open(H+'/pdf/text.pdf','rb').read()
    s,d=q('POST','/api/attach?name=my%20bill.pdf',pdf,O); ck('upload',s==200 and d['name']=='my bill.pdf' and d['kind']=='pdf' and 'text' not in d,d); s,e=q('POST','/api/attach?name=a.exe',b'MZ\0\0',O); ck('bad type -> clear error',s==400 and 'not supported' in e['error'])
    ck('upload from another site refused',q('POST','/api/attach?name=a.txt',b'x',{**O,'Origin':'http://evil.example'})[0]==403); ck('plain form upload refused',q('POST','/api/attach?name=a.txt',b'x',{'Content-Type':'text/plain'})[0]==403)
    for path in ('/api/approve','/api/files','/api/undo','/api/pick'): ck(path+' from another site refused',q('POST',path,'{}',{**J,'Origin':'http://evil.example'})[0]==403)
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=9); c.putrequest('POST','/api/attach?name=b'); c.putheader('Content-Type','application/octet-stream'); c.putheader('Content-Length',str(A.MAX_FILE+1)); c.endheaders(); r=c.getresponse(); ck('too big -> 413',r.status==413 and b'20 MB' in r.read())
    B['v']=['It is 382.50.']; s,r=q('POST','/api/run',json.dumps({'job':'total?','files':[d['id']]}),J); time.sleep(1.5); ck('job with a file',s==200 and '382.50' in json.dumps(fake.LOG[-1]['body'])); ck('a file is used once',q('POST','/api/run',json.dumps({'job':'again','files':[d['id']]}),J)[0]==400)
    s,x=q('GET','/api/state'); ck('state',x['files']['mode']=='manual' and x['filelog']==[] and x['chat']['messages'][0]['files'][0]['name']=='my bill.pdf' and KEY not in json.dumps(x)); ck('wrong mode refused',q('POST','/api/files','{"mode":"yolo"}',J)[0]==400); ck('mode saved',q('POST','/api/files','{"mode":"auto"}',J)[1]['files']['mode']=='auto'); ck('bad deny folder refused',q('POST','/api/files','{"deny":["nope"]}',J)[0]==400); ck('unknown undo refused',q('POST','/api/undo','{"id":"x"}',J)[0]==400)
    ck('a call without files works',q('POST','/api/run','{"job":"hi"}',J)[0]==200); time.sleep(1); ck('empty job refused',q('POST','/api/run','{"job":" "}',J)[0]==400)
{'docs':docs,'attached':attached,'outage':outage,'pictures':pictures,'manual':manual,'automatic':automatic,'edges':edges,'bin':bin,'http':http_}[name]()
