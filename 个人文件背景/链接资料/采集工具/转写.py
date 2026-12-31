from pathlib import Path
import json, os, subprocess, sys, time, re
import numpy as np, kaldi_native_fbank as knf, imageio_ffmpeg as ff, onnxruntime as ort
from concurrent.futures import ThreadPoolExecutor
work=Path(__file__).resolve().parent
base=work.parent
model=work/'模型'/'SenseVoiceSmall'
tokens=json.loads((model/'tokens.json').read_text(encoding='utf8'))
bias,scale=[np.fromstring(i.split('[')[1].split(']')[0],dtype=np.float32,sep=' ') for i in (model/'am.mvn').read_text().splitlines() if 'LearnRateCoef' in i]
so=ort.SessionOptions()
so.intra_op_num_threads=2
so.inter_op_num_threads=1
so.add_session_config_entry('session.intra_op.allow_spinning','0')
sess=ort.InferenceSession(str(model/'model_quant.onnx'),so,providers=['CPUExecutionProvider'])
spec=sess.get_inputs()
print([(i.name,i.shape,i.type) for i in spec],flush=True)
def decode(x):
    opts=knf.FbankOptions()
    opts.frame_opts.window_type='hamming';opts.frame_opts.dither=0
    opts.mel_opts.num_bins=80
    fb=knf.OnlineFbank(opts)
    fb.accept_waveform(16000,x.astype(np.float32).tolist())
    f=np.array([fb.get_frame(i) for i in range(fb.num_frames_ready)],dtype=np.float32)
    if len(f)<2:return ''
    z=np.pad(f,((3,6),(0,0)),mode='edge')
    features=(z[np.arange(0,len(f),6)[:,None]+np.arange(7)].reshape(-1,560)+bias)*scale
    raw=[features[None],[len(features)],[3],[14]]
    inputs={i.name:np.array(v,dtype={'tensor(int32)':np.int32,'tensor(int64)':np.int64,'tensor(float)':np.float32}[i.type]) for i,v in zip(spec,raw)}
    logits=sess.run(None,inputs)[0]
    ids=np.argmax(logits[0],axis=-1)
    text=''.join(tokens[k] for j,k in enumerate(ids) if k and (not j or k!=ids[j-1]))
    return re.sub(r'<\|.*?\|>','',text.replace('▁',' ')).strip()
def stamp(sec):
    m,s=divmod(int(sec),60)
    return f'{m:02}:{s:02}'
def trans(p):
    out=p.with_name('转写.txt')
    if out.exists():return
    started=time.monotonic()
    buf=subprocess.check_output([ff.get_ffmpeg_exe(),'-v','error','-i',str(p),'-ac','1','-ar','16000','-f','s16le','-'])
    x=np.frombuffer(buf,dtype='<i2')
    a=0;lines=[]
    while a<len(x):
        b=len(x)
        if b-a>25*16000:
            energy=np.abs(x[a+14*16000:a+24*16000].astype(np.float32).reshape(-1,160)).mean(1)
            b=a+14*16000+(int(np.convolve(energy,np.ones(20),mode='valid').argmin())+10)*160
        line=decode(x[a:b])
        lines.append(f'[{stamp(a/16000)}–{stamp(b/16000)}] {line}')
        if len(lines)==1:print(p.parent.name,line[:64],flush=True)
        a=b
    out.write_text('SenseVoiceSmall 自动转写，分段时间仅供定位。数字、专名和公式请核对原音或画面。\n'+'\n'.join(lines)+'\n',encoding='utf8')
    print('完成',p.parent.name,len(lines),round(time.monotonic()-started,1),flush=True)
files=sorted(base.glob('专题/*/音频.m4a'))+sorted(base.glob('定投/*/音频.m4a'))
with ThreadPoolExecutor(3) as pool:list(pool.map(trans,files))
