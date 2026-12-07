"""Collect notices and corresponding source alongside the offline voice pack."""
from pathlib import Path
import hashlib,json,requests,shutil,importlib.metadata as md
ROOT=Path(__file__).resolve().parents[1]
PACK=ROOT/'_tts_ready_pack/stage/magyar-hangok'
LIC=PACK/'licencek';SRC=PACK/'forrasok';LIC.mkdir(parents=True,exist_ok=True);SRC.mkdir(exist_ok=True)
records=[]
def fetch(name,url,folder=LIC):
 p=folder/name
 if not p.exists():
  r=requests.get(url,timeout=90);r.raise_for_status();p.write_bytes(r.content)
 records.append(dict(name=name,url=url,sha256=hashlib.sha256(p.read_bytes()).hexdigest()))
 print(name,p.stat().st_size,flush=True)
 return p
for name,url in {
'Supertonic-3-OpenRAIL-M.txt':'https://huggingface.co/Supertone/supertonic-3/raw/main/LICENSE',
'MOSS-TTS-Apache-2.0.txt':'https://raw.githubusercontent.com/OpenMOSS/MOSS-TTS-Nano/main/LICENSE',
'Sherpa-onnx-Apache-2.0.txt':'https://raw.githubusercontent.com/k2-fsa/sherpa-onnx/v1.13.4/LICENSE',

'MBROLA-HU1-licenc.txt':'https://raw.githubusercontent.com/numediart/MBROLA-voices/master/data/hu1/license.txt',
'eSpeak-NG-GPL-3.txt':'https://raw.githubusercontent.com/espeak-ng/espeak-ng/1.52.0/COPYING',
'Python-PSF.txt':'https://raw.githubusercontent.com/python/cpython/v3.12.10/LICENSE',
}.items():fetch(name,url)
d=md.distribution('onnxruntime')
for file in d.files or []:
 if 'licen' in str(file).lower() and d.locate_file(file).is_file():shutil.copy2(d.locate_file(file),LIC/('ONNX-Runtime-'+Path(file).name))
archives={
'Mbrola-NG-v0.2.1.zip':'https://codeload.github.com/Mbrola-NG/Mbrola-NG/zip/refs/tags/v0.2.1',
'eSpeak-NG-1.52.0.zip':'https://codeload.github.com/espeak-ng/espeak-ng/zip/refs/tags/1.52.0',
'espeakng-loader.zip':'https://codeload.github.com/thewh1teagle/espeakng-loader/zip/refs/heads/main',
'sherpa-onnx-v1.13.4.zip':'https://codeload.github.com/k2-fsa/sherpa-onnx/zip/refs/tags/v1.13.4',
}
for name,url in archives.items():fetch(name,url,SRC)
# Preserve complete Python sources and notices used by the GPL worker.
for name in ['phonemizer','espeakng-loader','audiotsm','sentencepiece','numpy','onnxruntime','PyInstaller']:
 dist=md.distribution(name);dest=SRC/('python-'+name+'-'+dist.version);dest.mkdir(exist_ok=True)
 for file in dist.files or []:
  path=Path(file)
  if '..' in path.parts or path.suffix=='.pyc' or path.suffix.lower() in {'.dll','.pyd','.exe','.so','.a','.lib'}:continue
  original=dist.locate_file(file)
  if original.is_file():
   target=dest/path;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(original,target)
 records.append(dict(package=name,version=dist.version))
shutil.copytree(ROOT/'_tts_ready_pack/moss-source',SRC/'superdl-tts-runtime',dirs_exist_ok=True)
fetch('SuperDL-TTS-futtato-GPL-3.txt','https://raw.githubusercontent.com/espeak-ng/espeak-ng/1.52.0/COPYING')
(SRC/'EPITES.txt').write_text('''A SuperDL önálló TTS-futtató saját forrása a superdl-tts-runtime mappában van, GPL-3.0-or-later alatt. OpenMOSS ort_cpu_runtime.py: Apache-2.0, eredeti LICENSE megtartva. A PyInstaller bootloaderre a saját kivétele vonatkozik.\nPython 3.12, numpy, onnxruntime, sentencepiece, audiotsm, phonemizer, espeakng-loader, PyInstaller szükséges az építéshez, nem a felhasználó gépén történő futtatáshoz.\nA pontos PyInstaller spec ugyanitt található. MBROLA NG CMake forrás az eredeti v0.2.1 ZIP-ben, benne az external/mbrola és synth forrásával. A fonémázó eSpeak NG 1.52.0 forrása és az espeakng-loader építési szkriptje is mellékelve. A Sherpa C API eredeti 1.13.4 forrása és CMake fájljai szintén mellékelve.\nA MBROLA HU1 adata nem értékesíthető és fizetős termékbe nem építhető külön engedély nélkül; a teljes csomag ingyenes felhasználásra/terjesztésre készült a licencek szerint.\n''',encoding='utf-8')
(PACK/'FORRASOK.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8')
(PACK/'multivox/FORRAS.txt').write_text('Multivox 4 – BME TTT, eredeti, a fejlesztőtől kapott csomag. Eredeti motor és hangadatok változatlanul, minden kapcsolódó eredeti fájllal. Saját licence: license.txt; teljes eredeti csomag: eredeti-csomag. Kizárólag ingyenesen terjeszthető.\n',encoding='utf-8')

