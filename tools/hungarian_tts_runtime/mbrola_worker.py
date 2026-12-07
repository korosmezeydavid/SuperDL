"""Offline MBROLA renderer. Hungarian uses text-only phonemization, never eSpeak audio."""
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import wave

ROOT = Path(__file__).resolve().parent
MODELS = ROOT/'models/retro/mbrola'
NG = MODELS/'ng/synthDrivers/mbrola_ng'

# HU1's published SAMPA inventory, with Hungarian eSpeak IPA equivalents.
HU = {'i':'i','ɛ':'E','e':'e:', 'ɒ':'O','ɑ':'O','a':'a:', 'o':'o','ø':'2','u':'u','y':'y',
      'p':'p','b':'b','t':'t','d':'d','c':"t'",'ɟ':"d'",'k':'k','ɡ':'g','g':'g',
      'ts':'ts','tʃ':'tS','dz':'dz','dʒ':'dZ','f':'f','v':'v','ʋ':'v','s':'s','z':'z',
      'ʃ':'S','ʒ':'Z','m':'m','ɱ':'m','n':'n','ŋ':'n','ɲ':'J','r':'r','ɾ':'r',
      'l':'l','j':'j','ʎ':'j','h':'h','ɦ':'h','x':'x','ç':'x'}


def hungarian_pho(text, speed):
    from hu_phonetics import hungarian_ipa
    ipa = hungarian_ipa(text)
    lines = ['_ 70']
    position = 0
    for token in re.split(r'([.,!?;:])|[|\s]+', ipa):
        if not token:
            continue
        stress = 'ˈ' in token
        long = 'ː' in token or 'ˑ' in token
        punctuation = ''.join(c for c in token if c in '.,!?;:')
        phone = token.translate(str.maketrans('', '', 'ˈˌːˑ͜͡.,!?;:'))
        if phone:
            if phone not in HU:
                raise ValueError('Nem támogatott magyar fonéma: ' + phone)
            symbol = HU[phone]
            vowel = phone in {'i','ɛ','e','ɒ','ɑ','a','o','ø','u','y'}
            if long and vowel and not symbol.endswith(':'):
                symbol += ':'
            duration = (145 if long else 90) if vowel else (100 if long else 55)
            duration = round(duration * (1.12 if stress else 1) / speed)
            pitch = max(175, 205 - position * 1.3) + (12 if stress else 0)
            lines.append(f'{symbol} {duration} 0 {pitch:.0f} 100 {pitch-5:.0f}')
            position += 1
        if punctuation:
            lines.append('_ ' + str(round((120 if punctuation == ',' else 220)/speed)))
            position = 0
    return ('\n'.join(lines + ['_ 100', '#', ''])).encode('ascii')


def hu_audio(request):
    pho = hungarian_pho(request['text'], float(request['speed']))
    process = subprocess.run([str(NG/'x64/mbrola_ng_synth.exe'), str(MODELS/'hu1')],
        input=struct.pack('<I', len(pho))+pho, capture_output=True, timeout=25,
        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    data = io.BytesIO(process.stdout)
    if process.returncode or data.read(4) != b'MBNG':
        raise ValueError('A magyar MBROLA motor nem indult el.')
    rate = struct.unpack('<I', data.read(4))[0]
    pcm = bytearray()
    while True:
        size = struct.unpack('<I', data.read(4))[0]
        if size == 0:
            break
        if size == 0xffffffff or size > 2000000:
            raise ValueError('Az MBROLA hibás fonéma- vagy hangadatot jelzett.')
        part = data.read(size)
        if len(part) != size:
            raise ValueError('Hiányos MBROLA hangadat.')
        pcm.extend(part)
    return bytes(pcm), rate


def english_audio(request):
    spec = importlib.util.spec_from_file_location('mbng_private_binding', NG/'_mbng.py')
    binding = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(binding)
    catalog = json.loads((NG/'catalog.json').read_text(encoding='utf-8'))
    row = next(v for v in catalog['voices'] if v['id'] == request['voice'])
    config = row.get('voice_config', {})
    mapping = config.get('phoneme_map', {})
    mapping = ' '.join(f'{a}={b}' for a,b in mapping.items())
    engine = binding.Engine(binding.Library(str(NG/'x64')), str(NG/'languages/en.dat'),
        str(MODELS/request['voice']), basePitch=config.get('base_pitch',0), phonemeMap=mapping)
    try:
        engine.setParam(binding.PARAM_RATE, round(100*float(request['speed'])))
        engine.begin([(binding.SEG_TEXT, request['text'], 0)])
        pcm = bytearray()
        while True:
            data, events = engine.read()
            if not data:
                break
            pcm.extend(data)
        return bytes(pcm), engine.sampleRate
    finally:
        engine.destroy()


def main():
    request = json.load(sys.stdin)
    if request['voice'] not in {'hu1','en1','us1','us2','us3'}:
        raise ValueError('Ismeretlen MBROLA hang.')
    pcm, rate = hu_audio(request) if request['voice'] == 'hu1' else english_audio(request)
    if not pcm:
        raise ValueError('Üres MBROLA hangadat.')
    output = io.BytesIO()
    with wave.open(output, 'wb') as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(rate); wav.writeframes(pcm)
    sys.stdout.buffer.write(output.getvalue())


if __name__ == '__main__':
    main()
