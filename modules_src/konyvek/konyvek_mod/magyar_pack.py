"""Import the original, freely distributable Multivox installer, unchanged."""
from pathlib import Path
import hashlib,os,shutil,struct,subprocess,tempfile,zlib
from . import magyar_catalog as catalog
SHA='b9a221b286f72311d2e26dead7d0fb36229bc380a4a7b0dcc84bcbedb3698df0'
NAMES=['Ora.exe','Olvaso.exe','Lapmondo.exe','MVszotar.exe','mvox4tts.dll','mv4.cfg','mv4.dta','MV4.OVL','infolist.txt','license.txt','MINTAszoveg.TXT','kezikonyv.pdf']
def import_multivox(folder):
    root=Path(folder)
    files=[root] if root.is_file() else list(root.rglob('data1.cab'))
    source=next((p for p in files if hashlib.sha256(p.read_bytes()).hexdigest()==SHA),None)
    if source is None:raise ValueError('Ebben a mappában nem található a fejlesztőtől kapott, ellenőrzött Multivox 4 telepítő.')
    cab=source.read_bytes();catalog.home().mkdir(parents=True,exist_ok=True)
    target=catalog.home()/'multivox'
    if target.exists():
        if all((target/n).is_file() for n in NAMES):return target
        raise ValueError('A korábbi Multivox csomag hiányos. A Magyar hangok mappájában ellenőrizd az eredeti fájlokat.')
    stage=Path(tempfile.mkdtemp(prefix='multivox-import-',dir=catalog.home()))
    try:
        for i,name in enumerate(NAMES):
            descriptor=0xebc+i*42
            expanded,compressed=struct.unpack_from('<II',cab,descriptor+10)
            offset=struct.unpack_from('<I',cab,descriptor+38)[0]
            data=cab[offset:offset+compressed];out=bytearray()
            while data:
                count=struct.unpack_from('<H',data)[0]
                out.extend(zlib.decompress(data[2:2+count],-15));data=data[2+count:]
            if len(out)!=expanded:raise ValueError('Sérült Multivox csomag.')
            (stage/name).write_bytes(out)
        # Preserve the installer as well as every original payload file.
        shutil.copy2(source,stage/'eredeti-data1.cab')
        (stage/'FORRAS.txt').write_text('A felhasználó által közvetlenül a fejlesztőtől kapott eredeti Multivox 4 csomag.\nEredet: '+str(source)+'\nCAB SHA256: '+SHA+'\nA motor és hangadatok nem módosultak. Eredeti feltételek: license.txt.\n',encoding='utf-8')
        os.replace(stage,target);stage=None
    finally:
        if stage is not None:shutil.rmtree(stage,ignore_errors=True)
    return target

def ensure_bridge():
    target=catalog.home()/'multivox';source=Path(__file__).with_name('multivox_bridge.cs')
    if not (target/'mvox4tts.dll').is_file():
        root=catalog.collection_root()
        if root and (root/'multivox_setup.py').is_file():
            # Native rendering may use an existing local installation too.
            target=root/'models/retro/multivox/runtime'
        else:raise FileNotFoundError('A Multivox motor hiányzik. A Könyvek menü Super TTS pontjában válaszd a Teljes hangcsomag telepítését, majd indítsd újra a SuperDL-t.')
    binary=target/'multivox_bridge.exe'
    # Our own host lives beside the original DLL; no original file is modified.
    if not binary.is_file() or binary.stat().st_mtime<source.stat().st_mtime:
        compiler=Path(os.environ.get('WINDIR','C:/Windows'))/'Microsoft.NET/Framework/v4.0.30319/csc.exe'
        if not compiler.exists():raise RuntimeError('A Multivox indításához szükséges Windows .NET 4 fordító hiányzik.')
        subprocess.run([str(compiler),'/nologo','/platform:x86','/r:System.Windows.Forms.dll',f'/out:{binary}',str(source)],check=True,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
    return target

def ensure_flexvoice():
    """Use the user's existing FlexVoice automatically; never download it."""
    import threading
    with _FLEX_LOCK:
        source=catalog.flexvoice_source()
        if source is None:raise FileNotFoundError('Nincs megfelelő saját FlexVoice-példány a gépen.')
        folder=catalog.home()/'flexvoice/synthDrivers'
        if source.resolve()!=folder.resolve():
            folder.parent.mkdir(parents=True,exist_ok=True)
            shutil.copytree(source,folder,dirs_exist_ok=True)
        code=Path(__file__).with_name('flexvoice_bridge.cs');binary=folder/'flexvoice_bridge.exe'
        if not binary.is_file() or binary.stat().st_mtime<code.stat().st_mtime:
            compiler=Path(os.environ.get('WINDIR','C:/Windows'))/'Microsoft.NET/Framework/v4.0.30319/csc.exe'
            subprocess.run([str(compiler),'/nologo','/platform:x86',f'/out:{binary}',str(code)],check=True,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
        return folder

import threading
_FLEX_LOCK=threading.Lock()
