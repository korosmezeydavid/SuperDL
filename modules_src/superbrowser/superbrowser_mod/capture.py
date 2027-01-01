"""Capture the WebView2 viewport or full page. All native calls run on the wx UI thread."""
import base64
import json
import ctypes as c
import io
import queue
import subprocess
import threading
import time
from pathlib import Path
from uuid import UUID, uuid4
from urllib.parse import urlsplit, unquote

import wx

P, U, H = c.c_void_p, c.c_ulong, c.c_long
CALL = c.WINFUNCTYPE
_pending = {}
_IID = UUID('76eceacb-0462-4d94-ac83-423a6793775e').bytes_le


def method(ptr, index, *types):
    table = c.cast(ptr, c.POINTER(c.POINTER(P))).contents
    return CALL(H, P, *types)(table[index])


def release(ptr):
    method(ptr, 2)(ptr)


def read_stream(ptr):
    length = c.c_ulonglong()
    seek = method(ptr, 5, c.c_longlong, U, c.POINTER(c.c_ulonglong))
    if seek(ptr, 0, 2, c.byref(length)) or not 0 < length.value <= 96*1024*1024:
        raise ValueError('Üres vagy túl nagy kép.')
    if seek(ptr, 0, 0, None):
        raise ValueError('Nem olvasható a kép.')
    buf = c.create_string_buffer(length.value)
    count = U()
    if method(ptr, 3, P, U, c.POINTER(U))(ptr, buf, length.value, c.byref(count)) or count.value != length.value:
        raise ValueError('Hiányos kép.')
    return buf.raw


class Preview:
    """ICoreWebView2.CapturePreview with an in-memory IStream and COM callback."""
    iid = UUID('697e05e9-3d8f-45fa-96f4-8ffe1ededaf5').bytes_le
    signature = CALL(H, P, H)

    def __init__(self, page, png, callback):
        self.callback = callback
        self.refs = 1
        self.funcs = (CALL(H, P, P, c.POINTER(P))(self.query),
                      CALL(U, P)(self.add), CALL(U, P)(self.drop),
                      self.signature(self.invoke))
        self.table = (P*4)(*(c.cast(fn, P) for fn in self.funcs))
        self.obj = c.pointer(P(c.addressof(self.table)))
        raw = int(page.GetNativeBackend() or 0)
        core = P()
        if not raw or method(raw, 0, P, c.POINTER(P))(raw, _IID, c.byref(core)):
            raise ValueError('A WebView2 még nem áll készen.')
        self.stream = None
        _pending[id(self)] = self
        try:
            self.request(core, png)
        finally:
            release(core)
            self.drop(None)

    def request(self, core, png):
        create = c.windll.shlwapi.SHCreateMemStream
        create.restype = P
        self.stream = create(None, 0)
        if not self.stream or method(core, 30, U, P, P)(core, 0 if png else 1, self.stream, self.obj):
            raise ValueError('A képrögzítés nem indult el.')

    def query(self, this, iid, out):
        if c.string_at(iid, 16) not in (UUID('00000000-0000-0000-c000-000000000046').bytes_le,
                                       self.iid):
            out[0] = None
            return -2147467262
        out[0] = this
        self.add(this)
        return 0

    def add(self, this):
        self.refs += 1
        return self.refs

    def drop(self, this):
        self.refs -= 1
        if not self.refs:
            if self.stream:
                release(self.stream)
            wx.CallAfter(_pending.pop, id(self), None)
        return self.refs

    def invoke(self, this, hr):
        try:
            data = read_stream(self.stream) if not hr else None
        except Exception:
            data = None
        wx.CallAfter(self.callback, data)
        return 0

class PageCommand(Preview):
    """WebView2 CallDevToolsProtocolMethod, without a remote debugging port."""
    iid = UUID('5c4889f0-5ef6-4c5a-952c-d8f1b92d0574').bytes_le
    signature = CALL(H, P, H, c.c_wchar_p)

    def request(self, core, command):
        name, params = command
        call = method(core, 36, c.c_wchar_p, c.c_wchar_p, P)
        if call(core, name, json.dumps(params), self.obj):
            raise ValueError('A teljes weboldal rögzítése nem indult el.')

    def invoke(self, this, hr, result):
        wx.CallAfter(self.callback, result if not hr else None)
        return 0


def full_page(page, png, valid, save, say):
    def captured(result):
        if not valid():
            save(None)
            return
        try:
            data = base64.b64decode(json.loads(result)['data'], validate=True)
        except (ValueError, KeyError, TypeError):
            data = None
        save(data)

    def measured(result):
        if not valid():
            save(None)
            return
        try:
            size = json.loads(result)['contentSize']
            width, height = int(size['width']), int(size['height'])
            if min(width,height)<1 or max(width,height)>60000 or width*height>40000000:
                say('A lap túl nagy egyetlen képhez. Válaszd az aktuálisan látható részt.')
                return
            params = {'format':'png' if png else 'jpeg', 'captureBeyondViewport':True,
                      'fromSurface':True, 'clip':dict(x=0,y=0,width=width,height=height,scale=1)}
            PageCommand(page, ('Page.captureScreenshot',params), captured)
        except (ValueError, KeyError, TypeError, OverflowError):
            save(None)

    PageCommand(page, ('Page.getLayoutMetrics',{}), measured)


# Only navigation actions are recorded, never text typed by the user.
TRACK = r"""(() => {
 let t=window.__TOKEN__;
 if(!t){
   const ctrl=new AbortController(), opt={capture:true,signal:ctrl.signal};
   t=window.__TOKEN__={ctrl,action:'',when:0,point:null};
   const mark=(a,p=null)=>{t.action=a;t.point=p;t.when=performance.now()};
   addEventListener('keydown',e=>{
     if(['Tab','Enter','Escape','ArrowUp','ArrowDown','ArrowLeft','ArrowRight',
         'Home','End','PageDown','PageUp',' '].includes(e.key))
       mark((e.shiftKey?'Shift + ':'')+(e.key===' '?'Space':e.key))
   },opt);
   addEventListener('click',e=>{
     if(e.detail) mark('Kattintás',[e.clientX,e.clientY]);
     else if(performance.now()-t.when>350 || !t.action) mark('Aktiválás')
   },opt);
 }
 const el=document.activeElement, r=el && el!==document.body && el.getBoundingClientRect();
 const recent=performance.now()-t.when<950;
 return [innerWidth,innerHeight,r?[r.x,r.y,r.width,r.height]:null,
         recent?t.action:'',recent?t.point:null]
})()"""


def annotate(data, state, size):
    image = wx.Image(io.BytesIO(data))
    if not image.IsOk():
        raise ValueError()
    if size and image.GetSize() != size:
        image.Rescale(*size)
    w, h = image.GetSize()
    bitmap = wx.Bitmap(image)
    dc = wx.MemoryDC(bitmap)
    try:
        if state:
            vw, vh, rect, action, point = state
            sx, sy = w/max(1,vw), h/max(1,vh)
            dc.SetBrush(wx.TRANSPARENT_BRUSH)
            if rect:
                x,y,rw,rh = rect
                for color,width in (('#111111',6),('#ffdf00',3)):
                    dc.SetPen(wx.Pen(color,width))
                    dc.DrawRectangle(int(x*sx),int(y*sy),int(rw*sx),int(rh*sy))
            if point:
                for color,radius in (('white',20),('#d31331',16)):
                    dc.SetPen(wx.Pen(color,4))
                    dc.DrawCircle(int(point[0]*sx),int(point[1]*sy),radius)
            if action:
                dc.SetFont(wx.Font(15,wx.FONTFAMILY_SWISS,wx.FONTSTYLE_NORMAL,wx.FONTWEIGHT_BOLD))
                dc.SetTextForeground('white')
                tw,th = dc.GetTextExtent(str(action)[:24])
                top = 8 if rect and rect[1]*sy>h/2 else max(0,h-th-24)
                dc.SetBrush(wx.Brush('#102033'))
                dc.SetPen(wx.TRANSPARENT_PEN)
                dc.DrawRectangle(8,top,tw+24,th+16)
                dc.DrawText(str(action)[:24],20,top+8)
    finally:
        dc.SelectObject(wx.NullBitmap)
    return bytes(bitmap.ConvertToImage().GetData()), (w,h)


FPS = 10


class Movie:
    def __init__(self, owner, page, host, folder, ffmpeg, filename):
        self.filename = filename
        self.owner, self.page, self.host = owner, page, host
        self.token = '_sb' + uuid4().hex
        self.folder, self.ffmpeg = folder, ffmpeg
        self.frames = queue.Queue(3)
        self.stop_event = threading.Event()
        self.start = time.monotonic()
        self.size = None
        self.mark_until = 0
        self.reason = ''
        self.timer = wx.CallLater(1, self.next_frame)
        threading.Thread(target=self.encode, daemon=False).start()

    def next_frame(self):
        if self.stop_event.is_set():
            return
        if not self.owner.valid(self.page,self.host):
            self.stop('Lapváltás vagy oldalváltás miatt leállt.')
            return
        try:
            self.state = self.owner.script(self.page, TRACK.replace('__TOKEN__',self.token))
            if not self.stop_event.is_set():
                self.timer = wx.CallLater(5000, self.stop, 'A lap nem válaszolt.')
                Preview(self.page, False, self.receive)
        except Exception:
            self.stop('A kép lekérése megszakadt.')

    def receive(self, data):
        if self.stop_event.is_set():
            return
        self.timer.Stop()
        if not self.owner.valid(self.page,self.host):
            self.stop('A lap megváltozott.')
            return
        try:
            if not self.frames.full():
                state = self.state
                if time.monotonic() < self.mark_until:
                    state = list(state or [1,1,None,'',None])
                    state[3] = 'Itt akadtam el'
                rgb,self.size = annotate(data,state,self.size)
                self.frames.put_nowait((time.monotonic(),rgb))
            self.timer = wx.CallLater(1000//FPS,self.next_frame)
        except Exception:
            self.stop('A kép feldolgozása megszakadt.')

    def stop(self, reason=''):
        if self.stop_event.is_set():
            return
        self.timer.Stop()
        self.reason = reason
        self.end = time.monotonic()
        self.stop_event.set()
        if self.page:
            self.page.RunScriptAsync(f'window.{self.token}?.ctrl.abort();delete window.{self.token}')

    def encode(self):
        proc = None
        tmp = self.folder / (self.token+'.mp4')
        try:
            written, last = 0, None
            while True:
                try:
                    ts, frame = self.frames.get(timeout=.1)
                except queue.Empty:
                    if not self.stop_event.is_set():
                        continue
                    if last is None:
                        raise ValueError()
                    ts, frame = self.end, None
                if proc is None:
                    w,h = self.size
                    proc = subprocess.Popen([str(self.ffmpeg),'-nostdin','-v','error','-n',
                        '-f','rawvideo','-pix_fmt','rgb24','-s',f'{w}x{h}','-r',str(FPS),
                        '-i','pipe:0','-an','-vf','pad=ceil(iw/2)*2:ceil(ih/2)*2',
                        '-c:v','libx264','-preset','veryfast','-crf','18','-pix_fmt','yuv420p',
                        '-movflags','+faststart',str(tmp)],stdin=subprocess.PIPE,
                        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                        creationflags=subprocess.CREATE_NO_WINDOW)
                target = max(1,round((ts-self.start)*FPS))
                while written < target:
                    proc.stdin.write(last or frame)
                    written += 1
                if frame is None:
                    break
                last = frame
            proc.stdin.close()
            if proc.wait(timeout=45) or not tmp.stat().st_size:
                raise ValueError()
            dest = self.owner.unique(self.folder,self.filename+'.mp4')
            tmp.rename(dest)
            self.saved = dest
            msg = f'{self.reason} Videó mentve. {written/FPS:.1f} másodperc. {dest}'
        except Exception:
            if proc and proc.poll() is None:
                proc.kill()
                proc.wait()
            msg = 'A videó mentése nem sikerült. '+self.reason
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
        if not self.owner.frame.closing:
            wx.CallAfter(self.owner.done,self,msg.strip())

def identity(url):
    address = urlsplit(url)
    host = address.hostname or ''
    if address.scheme not in ('http','https') or not host:
        return ''
    try:
        host = host.encode('ascii').decode('idna')
    except UnicodeError:
        pass
    return host


class Capture:
    def __init__(self, frame, script, unique, safe, tool):
        self.frame, self.script, self.unique = frame, script, unique
        self.safe,self.tool = safe,tool
        self.root = Path(wx.StandardPaths.Get().GetDocumentsDir()) / 'Super Browser'
        self.movie = None
        self.last = None

    def valid(self, page, host):
        return (not self.frame.closing and page and page is self.frame.page
                and identity(page.GetCurrentURL()) == host)

    def target(self):
        page = self.frame.page
        host = identity(page.GetCurrentURL())
        if not host:
            raise ValueError('Előbb nyiss meg egy weboldalt.')
        name = self.safe(host)[:90].strip(' .')
        if not name or Path(name).is_reserved():
            name = 'Oldal-'+name
        return page, host, name

    def photo(self):
        try:
            page,host,name = self.target()
            with wx.SingleChoiceDialog(self.frame, 'Mit szeretnél lefotózni?',
                    'Képernyőkép területe', ['Aktuálisan látható rész','Teljes weboldal']) as area:
                area.SetSelection(0)
                if area.ShowModal()!=wx.ID_OK:
                    return
                full = area.GetSelection()==1
            with wx.SingleChoiceDialog(self.frame, 'Válassz képformátumot.',
                    'Weboldal mentése képként', ['PNG','JPG','JPEG']) as dlg:
                dlg.SetSelection(0)
                if dlg.ShowModal()!=wx.ID_OK:
                    return
                ext = ['png','jpg','jpeg'][dlg.GetSelection()]
            if not self.valid(page,host):
                raise ValueError('A lap megváltozott.')
            page.SetFocus()
            url = page.GetCurrentURL()
            title = page.GetCurrentTitle() or unquote(urlsplit(url).path.strip('/').split('/')[-1]) or name
            stem = self.safe(title)[:88].strip(' .') or 'Oldal'
            if Path(stem).is_reserved():
                stem = 'Oldal-'+stem
            folder = self.root/name
            folder.mkdir(parents=True,exist_ok=True)
            def save(data):
                if self.frame.closing:
                    return
                if not data or not self.valid(page,host) or page.GetCurrentURL()!=url:
                    self.frame.say('A képet nem mentettem. Ellenőrizd az aktuális oldalt.')
                    return
                try:
                    path = self.unique(folder,stem+'.'+ext)
                    with path.open('xb') as out:
                        out.write(data)
                    self.last = path
                    self.frame.say('Képernyőkép mentve. '+str(path))
                except OSError:
                    self.frame.say('A képet nem sikerült kiírni a mappába.')
            if full:
                self.frame.say('A teljes weboldal mentése folyamatban.')
                full_page(page,ext=='png',lambda:self.valid(page,host) and page.GetCurrentURL()==url,
                          save,self.frame.say)
            else:
                Preview(page,ext=='png',save)
        except (ValueError,OSError) as exc:
            self.frame.say(str(exc))

    def toggle(self):
        if self.movie:
            self.movie.stop()
            self.frame.say('A felvétel leállt. Videó mentése folyamatban.')
            return
        try:
            page,host,name = self.target()
            cli = Path.home()/'AppData/Local/Programs/SuperDL/SuperDL-cli.exe'
            ff = self.tool('ffmpeg.exe',cli)
            with wx.MessageDialog(self.frame,
                    'A lap látható tartalma, a személyes adatok is, rákerülhetnek a néma videóra. '
                    'A fókuszt és a kattintásokat jelöljük. Leállítás Ctrl+F12. Indítod a felvételt?',
                    'Weboldal rögzítése',wx.YES_NO|wx.NO_DEFAULT|wx.ICON_QUESTION) as dlg:
                if dlg.ShowModal()!=wx.ID_YES:
                    return
            if not self.valid(page,host):
                raise ValueError('A lap megváltozott.')
            self.root.mkdir(parents=True,exist_ok=True)
            page.SetFocus()
            self.movie = Movie(self,page,host,self.root,ff,name)
            self.frame.say('Felvétel elindult. Leállítás Ctrl+F12. Elakadás jelölése Ctrl+Shift+F11.')
        except (OSError,ValueError) as exc:
            self.frame.say(str(exc))

    def mark(self):
        if not self.movie or self.movie.stop_event.is_set():
            self.frame.say('Nincs felvétel. Indítás Ctrl+F12.')
            return
        self.movie.mark_until = time.monotonic()+3
        self.frame.say('Hely megjelölve. Itt akadtam el.')

    def status(self):
        if self.movie:
            if self.movie.stop_event.is_set():
                self.frame.say('A videó mentése folyamatban.')
            else:
                self.frame.say(f'Felvétel folyamatban. {int(time.monotonic()-self.movie.start)} másodperc. Leállítás Ctrl+F12.')
        else:
            self.frame.say('Nincs felvétel.'+(' Legutóbbi mentés. '+str(self.last) if self.last else ''))

    def done(self,movie,msg):
        if self.frame.closing:
            return
        if self.movie is movie:
            self.movie.stop()
            self.movie = None
            if hasattr(movie,'saved'):
                self.last = movie.saved
            self.frame.say(msg)

    def open_folder(self):
        import os
        try:
            self.root.mkdir(parents=True,exist_ok=True)
            os.startfile(str(self.root))
        except OSError:
            self.frame.say('Nem sikerült megnyitni a felvételek mappáját.')
