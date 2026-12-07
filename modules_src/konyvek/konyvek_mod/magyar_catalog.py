"""Hungarian voice metadata, local setup and thread-scoped cancellation.

No third-party voice data or engine binaries are distributed by this adapter.
"""
from __future__ import annotations
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import json,os,threading

KEY='magyar_helyi'
_CONTEXT=threading.local()

def home():return Path(os.environ['SUPERDL_MAGYAR_HOME']) if os.environ.get('SUPERDL_MAGYAR_HOME') else Path.home()/'.superdl'/'magyar-hangok'
def settings():
    try:return json.loads((home()/'settings.json').read_text(encoding='utf-8'))
    except (OSError,ValueError):return {}
def save_settings(data):
    home().mkdir(parents=True,exist_ok=True)
    target=home()/'settings.json';temp=target.with_suffix('.tmp')
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');os.replace(temp,target)

def collection_root():
    value=settings().get('collection','')
    return Path(value) if value else None

def connect_collection(folder):
    root=Path(folder).resolve()
    if not all((root/p).is_file() for p in ['core.py','extra_engines.py','.venv/Scripts/python.exe']):
        raise ValueError('A már használt vágólap-felolvasó főmappáját válaszd, amelyben a hangmotorok és a saját Python-környezete vannak.')
    data=settings();data['collection']=str(root);save_settings(data)

@dataclass(frozen=True)
class Entry:
    id:str;name:str;source:str;policy:str;relative:str='';backend_id:str=''

MV_NAMES=['Márton','Márton magas','Márton telefonos','Márton suttogó','Márton rekedt',
          'Mátyás','Mátyás magas','Mátyás telefonos','Mátyás suttogó','Mátyás rekedt',
          'Miska','Miska magas','Miska telefonos','Miska suttogó','Miska rekedt',
          'Melinda','Melinda suttogó','Melinda rekedt','Magda','Magda suttogó','Magda rekedt',
          'Manci','Manci suttogó','Manci rekedt']

def catalog():
    out=[]
    def add(key,name,source,policy,relative=''):out.append(Entry(key,name,source,policy,relative))
    for i,name in enumerate(MV_NAMES):
        add(f'retro_multivox:{i}:hu','Multivox 4 – '+name,
            'Multivox 4, BME TTT, 2002. A fejlesztőtől kapott eredeti csomag. Saját licence: kizárólag ingyenesen, eredeti formában, minden kapcsolódó fájllal terjeszthető. Eredeti kézikönyv: https://ocseny.hu/eukozpont/akadalymentes/segitseg/multivox/kezikonyv.pdf','freeware')
    for name in ['Zita','Peter','ZitaPhone','PeterPhone']:
        add(f'retro_flexvoice:{name}:hu','FlexVoice – '+name.replace('Peter','Péter').replace('Phone',' telefonos')+' – saját hang',
            'MindMaker FlexVoice 3.01; közösségi illesztő: https://github.com/tgeczy/Flexvoice-wrapper . Magyar adatok: Király József archívuma. Az eredeti motor és hangadatok nem nyílt licence igazoltak; csak saját, megfelelő engedéllyel beszerzett példány csatlakozik. Nem töltjük le és nem terjesztjük.','own','models/retro/flexvoice/synthDrivers/Hungarian/Zita.bin')
    for name in ['anna','berta']:
        add('hu_HU-'+name+'-medium','Piper – '+name.title(),
            'Piper '+name.title()+', magyar. OHF-Voice (korábban NabuCasa) voice-datasets, CC0 hangadat; Piper motor GPL-3.0. Modellkártya: https://huggingface.co/rhasspy/piper-voices/tree/main/hu/hu_HU/'+name+'/medium','open','models/piper/hu_HU-'+name+'-medium.onnx')
    for name in ['F1','F2','F3','F4','F5']:
        add('supertonic:'+name+':hu','Supertonic 3 – '+name+' – neurális, OpenRAIL-M',
            'Supertone Inc., Supertonic 3. A futtató mintakód MIT, a modell OpenRAIL-M: használati feltételekkel, nem korlátlan MIT modell. https://huggingface.co/Supertone/supertonic-3 . Csak meglévő helyi modell csatlakozik.','conditional','models/supertonic3/onnx/tts.json')
    for name in ['Ava','Bella']:
        add('moss:'+name+':hu','MOSS Nano – '+name+' – kísérleti, lassabb',
            'OpenMOSS-Team / MOSS-TTS-Nano-100M, Apache-2.0 modell. Magyarul is tud. https://huggingface.co/OpenMOSS-Team/MOSS-TTS-Nano-100M . A teljes hangcsomag az eredeti ONNX-modelleket és a publikált hangprofilokat saját offline futtatóval, licencekkel és forrásokkal tartalmazza.','open','experiments/moss-nano/onnx_tts_runtime.py')
    add('retro_mbrola:hu1','MBROLA HU1 – magyar női hang',
        'MBROLA HU1: Eleonora Klein. Hangadat: csak MBROLA-val. Nem adható el és fizetős termékbe nem építhető előzetes engedély nélkül; ingyenesen a licenc megtartásával terjeszthető. https://github.com/numediart/MBROLA-voices/tree/master/data/hu1 . Motor: numediart MBROLA, AGPL-3.0; MBROLA NG: https://github.com/Mbrola-NG/Mbrola-NG . A szöveg fonémázásához eSpeak NG használatos, eSpeak hang nem szól.','restricted','models/retro/mbrola/hu1')
    for key,label in [('HungarianClassic','SAM 1 – eredeti magyar közelítés'),('Hungarian2','SAM 2 – finomhangolt magyar közelítés')]:
        add('retro_sam:'+key,label+' – saját példány',
            'SAM 1982, eredetileg Don’t Ask Software / SoftVoice. Python-port: https://github.com/jacklinquan/samtts . Magyar illesztés: a saját vágólap-felolvasó kísérleti munkája. A történeti motor szabad továbbterjesztési joga nincs igazolva; csak saját példányhoz készült adapter.','own','sam_worker.py')
    for family,names in [('sapi',['Peter','Sidney','Eddie','Douglas','Biff','Amos','Melvin','Alex']),('dec',['Paul','Harry','Frank','Dennis','Kit'])]:
        for name in names:
            title='TruVoice' if family=='sapi' else 'DECtalk'
            url='https://github.com/phyce/OpenSAPI4' if family=='sapi' else 'https://github.com/dectalk/dectalk'
            add(f'retro_{family}:{name}:hu',f'{title} – {name} – kísérleti magyar, saját hang',
                f'{title}, '+('Lernout & Hauspie; OpenSAPI4 illesztés.' if family=='sapi' else 'Digital Equipment Corporation, DECtalk archívum.')+f' Eredeti angol hang magyar fonetikai közelítéssel. Forrás: {url} . Az illesztő vagy kód nyilvánossága nem ad automatikus jogot az eredeti motor/hangadat terjesztésére. Csak saját, megfelelően engedélyezett helyi csomag; a modul binárisokat nem tartalmaz.','own', 'models/retro/opensapi4/opensapi4-v0.2.0-windows-x64/opensapi4.exe' if family=='sapi' else 'models/retro/dectalk/dectalk_bridge.exe')
    return out

def native_runtime():
    return home()/'runtime/SuperDLHungarianTTS/SuperDLHungarianTTS.exe'

def flexvoice_source():
    candidates=[home()/'flexvoice/synthDrivers']
    root=collection_root()
    if root:candidates.append(root/'models/retro/flexvoice/synthDrivers')
    appdata=os.environ.get('APPDATA')
    if appdata:
        addons=Path(appdata)/'nvda/addons'
        if addons.is_dir():candidates.extend(addons.glob('*/synthDrivers'))
    for folder in candidates:
        if all((folder/p).is_file() for p in ['fvwrap.dll','FlexVoice_3_01_001.dll','Hungarian/Zita.bin','English/Tom.bin']):return folder
    return None

def packed_sherpa():
    if not (home()/'READY.json').is_file():return []
    from . import sherpa_voices as sv
    if not (sv.home_root()/'engine/sherpa-onnx-c-api.dll').is_file():return []
    result=[]
    for voice in sv.discover([sv.home_root()/'voices']):
        if voice.playable:
            folder=Path(voice.config_path).parent.name
            result.append(Entry('packed_sherpa:'+folder+':'+str(voice.speaker),voice.name,voice.source,'conditional' if voice.engine=='supertonic' else 'open',backend_id=voice.voice_id))
    return result

def options():
    packed=packed_sherpa()
    return packed+[e for e in catalog() if not (packed and e.id.startswith(('hu_HU-','supertonic:')))]

def available():
    root=collection_root();include_own=bool(settings().get('include_own',False));out=[]
    for entry in options():
        if entry.backend_id:out.append(entry);continue
        if entry.id.startswith('retro_multivox:'):
            if (home()/'multivox/mvox4tts.dll').is_file():out.append(entry)
            elif root and (root/'models/retro/multivox/runtime/mvox4tts.dll').is_file():out.append(entry)
        elif entry.id.startswith('retro_flexvoice:'):
            if flexvoice_source() is not None:out.append(entry)
        elif entry.id.startswith('moss:') and native_runtime().is_file() and (home()/'moss/models/MOSS-TTS-Nano-100M-ONNX/browser_poc_manifest.json').is_file():out.append(entry)
        elif entry.id=='retro_mbrola:hu1' and native_runtime().is_file() and (home()/'mbrola/hu1').is_file():out.append(entry)
        elif root and (include_own or entry.policy!='own') and (root/entry.relative).is_file():out.append(entry)
    return out

@contextmanager
def bind_cancel(predicate=None):
    previous=getattr(_CONTEXT,'cancel',None);_CONTEXT.cancel=predicate
    try:yield
    finally:_CONTEXT.cancel=previous

def cancelled():
    fn=getattr(_CONTEXT,'cancel',None)
    return bool(fn and fn())

def ensure():
    from superdl import tts
    if KEY not in tts.ENGINES:
        from .magyar_engine import HungarianEngine
        tts.ENGINES[KEY]=HungarianEngine()
