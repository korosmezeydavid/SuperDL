"""Standalone offline MOSS + MBROLA host. Source distributed with the pack.
SPDX-License-Identifier: GPL-3.0-or-later
Uses OpenMOSS's Apache-2.0 ONNX runtime as a separate inference component.
"""
import base64,contextlib,io,json,sys,wave,struct,subprocess,os
from pathlib import Path
import numpy as np
import sentencepiece as spm
from audiotsm import wsola
from audiotsm.io.array import ArrayReader,ArrayWriter
ROOT=Path(sys.argv[1]).resolve()
protocol=sys.stdout
model=None;tokenizer=None

def send(row):protocol.write(json.dumps(row)+'\n');protocol.flush()

def moss(text,voice):
    global model,tokenizer
    if voice not in {'Ava','Bella'}:raise ValueError('Unknown MOSS profile')
    from ort_cpu_runtime import OrtCpuRuntime
    if model is None:
        model=OrtCpuRuntime(ROOT/'moss/models',thread_count=2,max_new_frames=750,do_sample=True,sample_mode='fixed')
        tokenizer=spm.SentencePieceProcessor(model_file=str(model.resolve_manifest_relative_path(model.manifest['model_files']['tokenizer_model'])))
    row=next(x for x in model.list_builtin_voices() if x['voice']==voice)
    request=model.build_voice_clone_request_rows(row['prompt_audio_codes'],[int(x) for x in tokenizer.encode(text,out_type=int)])
    chunks=[];pending=[];model.codec_streaming_session.reset()
    def decode():
        if not pending:return
        result=model.codec_streaming_session.run_frames(pending);pending.clear()
        if result is not None:
            audio,length=result
            if length:chunks.append(np.asarray(audio[0,:,:length],dtype=np.float32).mean(axis=0))
    def frame(all_frames,index,item):
        pending.append(list(item))
        if len(pending)>=12:decode()
    try:
        generated=model.generate_audio_frames(request,on_frame=frame);decode()
        if len(generated)>=750:raise ValueError('Generation limit')
    finally:model.codec_streaming_session.reset()
    return np.concatenate(chunks),int(model.codec_meta['codec_config']['sample_rate'])

def mbrola(text):
    import mbrola_worker
    mbrola_worker.MODELS=ROOT/'mbrola'
    mbrola_worker.NG=ROOT/'mbrola/ng/synthDrivers/mbrola_ng'
    raw,rate=mbrola_worker.hu_audio(dict(text=text,speed=1))
    return np.frombuffer(raw,dtype='<i2').astype(np.float32)/32768,rate

send({'ready':True})
for line in sys.stdin:
    try:
        request=json.loads(line);voice=request['voice'];text=request['text']
        if len(text)>1200:raise ValueError('Text too long')
        with contextlib.redirect_stdout(io.StringIO()):
            if voice.startswith('moss:'):samples,rate=moss(text,voice.split(':')[1])
            elif voice=='retro_mbrola:hu1':samples,rate=mbrola(text)
            else:raise ValueError('Unsupported voice')
            speed=max(.5,min(2,1+int(request.get('rate',0))*.08))
            if abs(speed-1)>.0001:
                output=ArrayWriter(1);wsola(1,speed=speed,frame_length=1024).run(ArrayReader(samples.reshape(1,-1)),output);samples=output.data.reshape(-1)
            if not len(samples) or not np.isfinite(samples).all():raise ValueError('Invalid audio')
            out=io.BytesIO()
            with wave.open(out,'wb') as wav:
                wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(rate);wav.writeframes((np.clip(samples,-1,1)*32767).astype('<i2').tobytes())
        send({'audio':base64.b64encode(out.getvalue()).decode('ascii')})
    except Exception as exc:send({'error':type(exc).__name__+': A helyi hangmotor nem készített hangot.'})
