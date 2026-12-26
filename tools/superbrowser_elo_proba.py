"""Élő próba: elo.py <window.py mappája>. Helyi kiszolgáló, külön profil, nem lopja el a fókuszt, nem beszél."""
import os,sys,threading,uuid,time,traceback
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import wx, window as b
import faulthandler; faulthandler.dump_traceback_later(80,exit=True)
tmp=Path(__file__).parent/('elo-'+uuid.uuid4().hex[:6]); tmp.mkdir()
b.BROWSING_STATE=tmp/'s.json'; b.SOUND_SETTING=tmp/'h.json'; b.startmod.FILE=tmp/'f.json'; b.startmod.CACHE=tmp/'c.json'
os.environ['WEBVIEW2_USER_DATA_FOLDER']=str(tmp/'web')
(tmp/'le').mkdir()
said=[]; b.speak_overview=lambda t:said.append(t); b.reader_running=lambda:True
b.Browser.on_activate=lambda self,e:e.Skip()
b.ad_block_patterns=lambda:['*127.0.0.2*']
adhits=[]
class H(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def do_GET(self):
        p=self.path.partition('?')[0]; ok='belepve=igen' in (self.headers.get('Cookie') or '')
        kind='text/html; charset=utf-8'
        if p=='/hird.js': adhits.append(self.path); body=b'1'
        elif p=='/titkos.pdf': body,kind=(b'%PDF-1.4 tartalom','application/pdf') if ok else (b'<title>Belepes</title>Lepj be',kind)
        elif p=='/jegyzet.txt': body,kind='árvíztűrő'.encode(),'text/plain; charset=utf-8'
        else:
            n=self.path
            body=('<title>Lap %s</title><h1>Cim</h1><a id=pdf href="/titkos.pdf">pdf</a><a id=blob download="x.txt">blob</a><input>'
                  '<script src="http://127.0.0.2:%d/hird.js?%s"></script>'%(n,PORT,n.replace('/','').replace('?',''))).encode()
        self.send_response(200); self.send_header('Content-Type',kind)
        if p=='/be': self.send_header('Set-Cookie','belepve=igen; HttpOnly')
        self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)
s=ThreadingHTTPServer(('0.0.0.0',0),H); PORT=s.server_port; threading.Thread(target=s.serve_forever,daemon=True).start()
base=f'http://127.0.0.1:{PORT}'
app=wx.App(False); wx.Log.SetActiveTarget(wx.LogStderr()); app.SetAppName('SBElo')
app.SetExitOnFrameDelete(False)
print(sys.version[:6],wx.version())
f=b.Browser(start_url=base+'/elso?v=1'); f.ShowWithoutActivating()
f.file_download_folder=tmp/'le'
asked=[]; answer=['save']
b.Browser.ask_file=lambda self,url,name='':(asked.append(url),answer[0])[1]
confirms=[]; b.Browser.confirm_sentence=lambda self,t,c:(confirms.append(t),False)[1]
res=[]
def ok(c,n): res.append(bool(c)); print('OK  ' if c else 'HIBA',n,flush=True)
def files(): return sorted(p.name for p in (tmp/'le').iterdir())
priv=[]
def steps():
    yield 3500
    ok(any('Lap /elso' in t for t in said),'betöltés bemondva'); ok(any(r['url'].endswith('?v=1') for r in f.browsing['history']),'kérdőjeles cím az előzményekben')
    f.new_tab(base+'/masodik'); yield 3000
    f.tabs.ChangeSelection(1); f.reload_page(); yield 2500
    f.tabs.ChangeSelection(0); f.close_tab(); yield 500
    before=len(adhits); f.new_tab(base+'/harmadik'); yield 2500; f.reload_page(); yield 2500
    print('     hirdetéskérések:',adhits)
    ok(not adhits,'szűrő új lapokon, első lap bezárása után is')
    ok(getattr(f.page,'blocked_ads',0)>=1,'laponkénti számláló: %s'%getattr(f.page,'blocked_ads',0))
    f.page.RunScriptAsync("document.getElementById('pdf').click()"); yield 1800
    ok(asked and not files() and any('weboldalt küldött' in t for t in said) and confirms,'belépőoldal nem mentődik el fájlként')
    print('     agent',b.browser_agent(f.page)==f.page.RunScript('navigator.userAgent')[1])
    f.load(base+'/be'); yield 2000
    f.page.RunScriptAsync("document.getElementById('pdf').click()"); yield 2000
    ok(files()==['titkos.pdf'] and (tmp/'le/titkos.pdf').read_bytes().startswith(b'%PDF'),'belépve a valódi fájl jön le: %s'%files())
    answer[0]=None; n=len(asked); had=files()
    f.page.RunScriptAsync("(window.superBrowser||window.chrome.webview).postMessage(JSON.stringify({download:'%s/rossz.exe'}))"%base); yield 1200
    ok(len(asked)==n+1 and files()==had,'az oldal magától nem tölthet le')
    answer[0]='open'; f.load(base+'/jegyzet.txt'); yield 2500
    print('     szöveg:',f.current_url,f.page.GetCurrentURL(),asked[-1:],f.page.RunScript('document.body.innerText'))
    ok('árvíz' in str(f.page.RunScript('document.body.innerText')[1]) and f.current_url.endswith('jegyzet.txt'),'szövegfájl megnyílik a böngészőben')
    said.clear(); f.load('http://127.0.0.1:1/nincs'); yield 8000
    print('     elhangzott:',said)
    ok(sum('nem sikerült' in t for t in said)==1 and not any('címsor' in t for t in said),'hibás oldal egyszer bemondva')
    ok(not any(':1/' in r['url'] for r in f.browsing['history']),'hibás oldal nincs az előzményekben')
    f.load(base+'/betuk'); yield 2200
    said.clear(); key="document.body.dispatchEvent(new KeyboardEvent('keydown',{key:'h',bubbles:true,cancelable:true}))"
    f.page.RunScriptAsync(key); yield 400; ok(any('címsor' in t for t in said),'H betű ugrik')
    feed='<div data-e2e="anchoring-player-column"><article data-e2e="recommend-list-item-container"><section data-player-item-id="7723198143709351201"><video style="width:90px;height:90px"></video></section></article>%s</div>'
    f.page.RunScriptAsync('document.body.innerHTML='+b.json.dumps(feed%'<a href="/@valaki">x</a>')); yield 300
    r=b.resolve_tiktok(f.page); ok(r and r['url'].endswith('/video/7723198143709351201'),'hírfolyam-videó címe az azonosítóból')
    html='<button>Bejelentkezés</button><a href="#x"><img alt="Kosár"></a><button aria-label="Menü"></button><label>Név <input></label><div id="arny"></div><iframe srcdoc="<button>keretes gomb</button>"></iframe>'
    f.page.RunScriptAsync('document.body.innerHTML='+b.json.dumps(html)+';document.getElementById("arny").attachShadow({mode:"open"}).innerHTML="<button>árnyék gomb</button>"'); yield 700
    rows=b.script_json(f.page,b.MACRO_CONTROLS.replace('__TOKEN__','"t1"')) or []
    print('     vezérlők:',[b.control_label(r) for r in rows])
    ok({r['name'] for r in rows}=={'Bejelentkezés','Kosár','Menü','Név','keretes gomb','árnyék gomb'},'Segíts az oldalon: keretben és rejtett részben is talál')
    hivas=[]; b.core_downloader=lambda:'motor'; b.core_download=lambda *a:(hivas.append(a[:4]),('Elkészült: x',True))[1]
    f.browsing['download_defaults']={'folder':str(tmp/'le'),'audio':True}; f.download_media(); yield 1500
    ok(hivas==[('motor',f.current_url,str(tmp/'le'),True)] and not f.media_jobs and 'Elkészült' in f.download_history[-1],'F9 a futó SuperDL letöltőjével')
    f.browsing['letters_off'].append('127.0.0.1'); f.configure_letters(f.page); yield 300
    said.clear(); f.page.RunScriptAsync(key); yield 400; ok(not said,'kikapcsolva a betű a webhelyé')
    f.open_private_window(); g=b.OPEN_WINDOWS[-1]; priv.append(g.private_profile.folder); g.Show(False); yield 2500
    g.load(base+'/privat?x=1'); yield 2500
    ok(g.private and 'belepve' not in str(g.page.RunScript('document.cookie')) and (priv[0]/'EBWebView').exists(),'privát ablak külön profillal')
    g.load(base+'/titkos.pdf'); yield 1500
    ok(not any('privat' in r['url'] for r in f.browsing['history']),'privát lap nincs a rendes előzményekben')
    g.Close(); f.Close(); yield 9000
    ok(not priv[0].exists(),'privát mappa törölve')
    ok(os.environ['WEBVIEW2_USER_DATA_FOLDER']==str(tmp/'web'),'rendes profil helye változatlan')
def run(it):
    try: wx.CallLater(next(it),run,it)
    except StopIteration: app.ExitMainLoop()
    except Exception: traceback.print_exc(); res.append(False); app.ExitMainLoop()
wx.CallLater(10,run,steps())
wx.CallLater(90000,app.ExitMainLoop)
app.MainLoop()
print('EREDMENY',sum(res),'/',len(res)); sys.stdout.flush(); os._exit(0 if len(res)==19 and all(res) else 1)
