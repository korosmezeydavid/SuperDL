"""Hungarian engines for both existing book flows; no Core rebuild required."""
from __future__ import annotations
import atexit,base64,io,json,os,queue,subprocess,tempfile,threading,time,uuid,wave
from pathlib import Path
from contextlib import contextmanager
from . import magyar_catalog as catalog
from .magyar_job import ProcessJob

class Cancelled(RuntimeError):pass

def check():
    if catalog.cancelled():raise Cancelled('A felolvasást leállítottad.')

def _wait_lock(lock):
    while not lock.acquire(timeout=.05):check()
    try:check()
    except BaseException:lock.release();raise

class CollectionHost:
    def __init__(self):self.lock=threading.Lock();self.process=None;self.job=None;self.root=None;self.rows=None;atexit.register(self.close)
    def close(self):
        if self.job:self.job.close();self.job=None
        if self.process:
            if self.process.poll() is None:self.process.kill()
            try:self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:pass
            for pipe in [self.process.stdin,self.process.stdout,self.process.stderr]:
                if pipe:
                    try:pipe.close()
                    except OSError:pass
        self.process=None
    def _row(self,timeout):
        until=time.monotonic()+timeout
        while time.monotonic()<until:
            check()
            try:row=self.rows.get(timeout=.05)
            except queue.Empty:continue
            if row is None:raise RuntimeError('A külön futó hangmotor leállt. Válassz másik hangot vagy ellenőrizd a hangcsomagot.')
            return row
        raise TimeoutError('A helyi hangmotor időtúllépéssel leállt. Próbálj rövidebb részletet vagy gyorsabb hangot.')
    def synth(self,entry,text,rate):
        _wait_lock(self.lock)
        try:
            standalone=(entry.id.startswith('moss:') or entry.id=='retro_mbrola:hu1') and catalog.native_runtime().is_file()
            root=catalog.home() if standalone else catalog.collection_root()
            if standalone:
                # Az MBROLA és a MOSS sem tud ékezetes mappából olvasni.
                from .ekezet_ut import ekezetmentes
                root=ekezetmentes(root)
            command=[str(root/catalog.native_runtime().relative_to(catalog.home())),str(root)] if standalone else ([str(root/'.venv/Scripts/python.exe'),'-u',str(Path(__file__).with_name('magyar_worker.py')),str(root)] if root else [])
            if root is None:raise RuntimeError('Előbb csatlakoztasd a saját hanggyűjteményt a Magyar hangok és források ablakban.')
            if self.process is None or self.process.poll() is not None or self.root!=root:
                self.close();self.root=root
                self.process=subprocess.Popen(command,
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding='utf-8',
                    cwd=root,creationflags=subprocess.CREATE_NO_WINDOW|subprocess.BELOW_NORMAL_PRIORITY_CLASS)
                self.job=ProcessJob();self.job.assign(self.process)
                rows=self.rows=queue.Queue();stream=self.process.stdout
                def read():
                    try:
                        for line in stream:
                            try:rows.put(json.loads(line))
                            except ValueError:rows.put({'error':'A helyi hangmotor hibás választ adott.'})
                    finally:rows.put(None)
                threading.Thread(target=read,daemon=True).start()
                if not self._row(15).get('ready'):raise RuntimeError('A hangmotor nem indult el.')
            self.process.stdin.write(json.dumps(dict(voice=entry.id,text=text,rate=rate))+'\n');self.process.stdin.flush()
            row=self._row(600 if entry.id.startswith('moss:') else 120)
            if row.get('error'):raise RuntimeError(row['error'])
            data=base64.b64decode(row['audio'],validate=True)
            if len(data)>32_000_000:raise ValueError('Túl nagy hangdarabot adott a helyi motor.')
            return data
        except BaseException:self.close();raise
        finally:self.lock.release()

HOST=CollectionHost()

@contextmanager
def private_registry():
    import winreg
    identifier=uuid.uuid4().hex;path='Software\\ClipboardTTS\\MultivoxHost-'+identifier
    try:yield identifier
    finally:
        def delete(key):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,key,0,winreg.KEY_ALL_ACCESS) as handle:
                    children=[winreg.EnumKey(handle,i) for i in range(winreg.QueryInfoKey(handle)[0])]
                for child in children:delete(key+'\\'+child)
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER,key)
            except FileNotFoundError:pass
        delete(path)

def _native_multivox(entry,text):
    from .magyar_pack import ensure_bridge
    folder=ensure_bridge();job=ProcessJob();process=None
    try:
        with private_registry() as identifier:
            process=subprocess.Popen([str(folder/'multivox_bridge.exe'),entry.id.split(':')[1],identifier],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,cwd=folder,
                creationflags=subprocess.CREATE_NO_WINDOW|subprocess.BELOW_NORMAL_PRIORITY_CLASS)
            job.assign(process);data=text.encode('utf-8');deadline=time.monotonic()+30
            try:
                while True:
                    check()
                    if time.monotonic()>deadline:raise TimeoutError('A Multivox nem válaszolt időben.')
                    try:
                        out,err=process.communicate(data,timeout=.05)
                        if process.returncode:raise RuntimeError('A Multivox hangmotor hibával leállt.')
                        check();return out
                    except subprocess.TimeoutExpired:data=None
            finally:
                if process.poll() is None:process.kill()
                process.communicate()
    finally:job.close()

def _native_flexvoice(entry,text):
    from .magyar_pack import ensure_flexvoice
    folder=ensure_flexvoice();job=ProcessJob();process=None
    try:
        process=subprocess.Popen([str(folder/'flexvoice_bridge.exe'),'Hungarian',entry.id.split(':')[1],'50'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,cwd=folder,creationflags=subprocess.CREATE_NO_WINDOW|subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        job.assign(process);data=text.encode('utf-8');deadline=time.monotonic()+30
        while True:
            check()
            if time.monotonic()>deadline:raise TimeoutError('A FlexVoice nem válaszolt időben.')
            try:
                output,error=process.communicate(data,timeout=.05)
                if process.returncode:raise RuntimeError('A FlexVoice motor hibával leállt.')
                check();return output
            except subprocess.TimeoutExpired:data=None
    finally:
        job.close()
        if process is not None:process.communicate()

def _filters(speed,pitch):
    factors=[]
    while speed<.5:factors.append(.5);speed/=.5
    while speed>2:factors.append(2);speed/=2
    factors.append(speed)
    return ','.join('atempo=%.8f'%x for x in factors)

def write_audio(data,out_base,pitch=0,rate=0):
    check()
    with wave.open(io.BytesIO(data),'rb') as wav:
        hz=wav.getframerate()
        if wav.getnchannels()!=1 or wav.getsampwidth() not in (1,2) or not wav.getnframes():raise ValueError('Érvénytelen WAV a helyi motortól.')
    target=Path(out_base+'.wav');target.parent.mkdir(parents=True,exist_ok=True)
    temporary=None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent,prefix='.'+target.name+'-',suffix='.wav',delete=False) as f:temporary=Path(f.name);f.write(data)
        if pitch or rate:
            from superdl.ffmpeg import find_ffmpeg
            ff=find_ffmpeg()
            if not ff:raise RuntimeError('A tempó/magasság állításához szükséges ffmpeg hiányzik.')
            ratio=2**(int(pitch)/12);speed=max(.5,min(2,1+int(rate)*.08))
            filters=('asetrate=%.6f,aresample=%d,'%(hz*ratio,hz) if pitch else '')+_filters(speed/ratio,pitch)
            with tempfile.NamedTemporaryFile(dir=target.parent,prefix='.tts-fx-',suffix='.wav',delete=False) as f:processed=Path(f.name)
            job=ProcessJob();process=None
            try:
                process=subprocess.Popen([str(ff),'-nostdin','-v','error','-y','-i',str(temporary),'-af',filters,str(processed)],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
                job.assign(process)
                while process.poll() is None:check();time.sleep(.025)
                if process.returncode:raise RuntimeError('A hang tempó/magasság módosítása nem sikerült.')
                temporary.unlink();temporary=processed;processed=None
            finally:
                job.close()
                if process is not None:process.communicate()
                if processed is not None:processed.unlink(missing_ok=True)
        check();os.replace(temporary,target);temporary=None;return str(target)
    finally:
        if temporary is not None:temporary.unlink(missing_ok=True)

class HungarianEngine:
    key=catalog.KEY
    name='Magyar hangok (offline, használatra kész)' 
    char_limit=160
    supports_pitch=True;supports_rate=True;needs_key=False
    def voices(self,api_key=''):
        from superdl import tts
        voices=[]
        for entry in catalog.available():
            # Older installed Cores have no source constructor argument.
            voice=tts.Voice(id=entry.id,name=entry.name,lang='hu')
            voice.source=entry.source;voice.playable=True;voices.append(voice)
        return voices
    def source_line(self,voice_id):
        entry=next((x for x in catalog.options() if x.id==voice_id),None)
        return (entry.name + '. Készítő és licenc: ' + entry.source.split('https://',1)[0].strip()) if entry else ''
    def synth(self,text,voice_id,out_base,pitch=0,rate=0,api_key=''):
        check();entry=next((x for x in catalog.available() if x.id==voice_id),None)
        if entry is None:raise RuntimeError('Ez a magyar hang nincs csatlakoztatva, vagy a saját engedélyköteles hangok megjelenítése ki van kapcsolva.')
        if not text.strip():raise ValueError('Üres a felolvasandó szöveg.')
        if entry.backend_id:
            from . import sherpa_voices
            return sherpa_voices.synthesize(entry.backend_id,text,out_base,pitch=pitch,rate=rate)
        from superdl.audiobook import chunk_text
        combined=io.BytesIO();output=None;format=None
        try:
            for part in chunk_text(text,self.char_limit):
                check()
                data=_native_multivox(entry,part) if entry.id.startswith('retro_multivox:') else _native_flexvoice(entry,part) if entry.id.startswith('retro_flexvoice:') else HOST.synth(entry,part,rate)
                with wave.open(io.BytesIO(data),'rb') as wav:
                    current=(wav.getnchannels(),wav.getsampwidth(),wav.getframerate())
                    if output is None:
                        format=current;output=wave.open(combined,'wb');output.setnchannels(current[0]);output.setsampwidth(current[1]);output.setframerate(current[2])
                    elif current!=format:raise ValueError('A hangmotor menet közben megváltoztatta a hangformátumot.')
                    output.writeframes(wav.readframes(wav.getnframes()))
            if output is None:raise ValueError('Nincs felolvasható szöveg.')
        finally:
            if output is not None:output.close()
        return write_audio(combined.getvalue(),out_base,pitch,rate if entry.id.startswith(('retro_multivox:','retro_flexvoice:')) else 0)
