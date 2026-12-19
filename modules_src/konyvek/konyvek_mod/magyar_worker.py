"""One resident engine in the user's separately installed voice collection.

This file is executed by that collection's Python, never by the frozen Core.
The protocol sends text and PCM through pipes, not temporary text files.
"""
import base64,contextlib,io,json,sys,threading,wave,os
from pathlib import Path
os.environ['HF_HUB_OFFLINE']='1'
os.environ['TRANSFORMERS_OFFLINE']='1'
protocol=sys.stdout
root=Path(sys.argv[1]).resolve();sys.path.insert(0,str(root))
engine=None;family=None;quit_event=threading.Event()
def send(row):protocol.write(json.dumps(row)+'\n');protocol.flush()
send({'ready':True})
for line in sys.stdin:
    try:
        request=json.loads(line)
        with contextlib.redirect_stdout(io.StringIO()):
            import numpy as np
            import requests
            def offline(*args,**kwargs):raise RuntimeError('A csatlakoztatott hanggyűjtemény csak offline futtatható.')
            requests.sessions.Session.request=offline
            import core as voice_collection  # Loaded from the separate voice collection root.
            key=request['voice']
            if voice_collection.voice_language(key)!='hu':raise ValueError('Hungarian voices only')
            current=None
            if key in voice_collection.EXTRA_VOICES:
                current,name=voice_collection.EXTRA_VOICES[key]
                if current not in {'retro_flexvoice','retro_mbrola','retro_sam','retro_sapi','retro_dec','moss','supertonic'}:raise ValueError('Unsupported engine')
            elif key in {'hu_HU-anna-medium','hu_HU-berta-medium'}:current='piper';name=key
            else:raise ValueError('Unknown voice')
            if family!=current:
                if engine is not None and hasattr(engine,'close'):engine.close()
                engine=None
                import gc;gc.collect()
                if current=='piper':
                    # The public Piper loader is used without its playback/UI host.
                    from piper import PiperVoice
                    engine={}
                else:
                    from extra_engines import create_engine
                    engine=create_engine(current,lambda *a:None,quit_event,lambda:True)
                family=current
            speed=max(.5,min(2,1+int(request.get('rate',0))*.08))
            if current=='piper':
                from piper import PiperVoice,SynthesisConfig
                if name not in engine:
                    engine.clear();engine[name]=PiperVoice.load(str(root/'models/piper'/(name+'.onnx')))
                chunks=list(engine[name].synthesize(request['text'],SynthesisConfig(length_scale=1/speed)))
            else:chunks=list(engine.synthesize(request['text'],name,speed,lambda:True))
            if not chunks:raise ValueError('Empty audio')
            pcm=np.concatenate([c.audio_float_array for c in chunks]);rate=chunks[0].sample_rate
            if not len(pcm) or not np.isfinite(pcm).all():raise ValueError('Invalid audio')
            output=io.BytesIO()
            with wave.open(output,'wb') as wav:
                wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(rate)
                wav.writeframes((np.clip(pcm,-1,1)*32767).astype('<i2').tobytes())
        send({'audio':base64.b64encode(output.getvalue()).decode('ascii')})
    except Exception as exc:
        # Do not echo source text or engine stderr into the SuperDL log.
        send({'error':type(exc).__name__+': A helyi hangmotor nem készített hangot. Ellenőrizd a saját hangcsomagot és a kiválasztott profilt.'})
if engine is not None and hasattr(engine,'close'):engine.close()
