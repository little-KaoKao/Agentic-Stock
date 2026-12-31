from 网页 import *
import hashlib
folder=base/'采集工具'/'模型'/'SenseVoiceSmall'
folder.mkdir(exist_ok=True,parents=True)
repo='iic/SenseVoiceSmall-onnx'
files=pull('https://www.modelscope.cn/api/v1/models/'+repo+'/repo/files?Recursive=true').json()['Data']['Files']
for item in files:
    name=item['Path']
    if name not in ('tokens.json','am.mvn','config.yaml','model_quant.onnx','README.md'):continue
    p=folder/name
    for i in range(3):
        try:
            if not p.exists() or p.stat().st_size!=item['Size']:
                with httpx.stream("GET","https://www.modelscope.cn/models/"+repo+"/resolve/master/"+name,timeout=60,proxy=proxy,trust_env=False,follow_redirects=True) as r:
                    r.raise_for_status()
                    with p.open('wb') as f:
                        for block in r.iter_bytes(1024*256):f.write(block)
            assert hashlib.sha256(p.read_bytes()).hexdigest()==item['Sha256']
            print(name,p.stat().st_size,flush=True);break
        except Exception as e:print(type(e).__name__,flush=True);time.sleep(1)
    else:raise ValueError(name)
