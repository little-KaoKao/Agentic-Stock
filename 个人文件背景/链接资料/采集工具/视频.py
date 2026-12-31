from 网页 import *
import yt_dlp,sys
work=Path(__file__).parent
source=work/'临时'/'view.json'
if not source.exists():write(source,pull('https://api.bilibili.com/x/web-interface/view?bvid=BV1ma4y1W78b').text)
eps=json.loads(source.read_text(encoding='utf-8'))['data']['ugc_season']['sections'][0]['episodes']
items=[('专题/'+n,b) for n,b in [('01-画线','BV1Xz1QB2Eox'),('02-建仓成本','BV1epkezCELZ'),('03-跟踪方法','BV1mQUszsEnJ'),('04-手机教程','BV1FdytzyEBG')]]
items+=[(f'定投/{i:02}',e['bvid']) for i,e in enumerate(eps,1)]
class Log:
    def debug(self,s):pass
    def warning(self,s):pass
    def error(self,s):print(re.sub(r'https?://\S+','[url]',s)[:110],flush=True)
def fetch(item):
    n,b=item
    folder=base/n
    folder.mkdir(exist_ok=True,parents=True)
    url=f'https://www.bilibili.com/video/{b}/'
    audio=folder/'音频.m4a'
    if audio.is_file() or (folder/'平台字幕.json').exists():return
    opt=dict(proxy=proxy,cachedir=False,noplaylist=True,quiet=True,logger=Log(),socket_timeout=20,retries=2,extractor_retries=1,format='worstaudio[ext=m4a]',outtmpl=str(folder/'音频.%(ext)s'),writesubtitles=True,subtitleslangs=['zh.*','ai-zh.*'],fixup='never',windowsfilenames=True)
    try:
        with yt_dlp.YoutubeDL(opt) as y:
            data=y.extract_info(url,download=False)
            subs={k:v for k,v in (data.get('subtitles') or {}).items() if k!='danmaku'}
            meta={k:data.get(k) for k in ('title','duration','description','uploader','upload_date','chapters')}
            meta.update(url=url,subtitles=list(subs))
            save(folder/'来源.json',meta)
            for lang,lst in subs.items():
                if 'zh' not in lang:continue
                try:
                    sub=pull(lst[0]['url']).json()
                    if not sub.get('body'):continue
                    save(folder/'平台字幕.json',sub)
                    print(n,'字幕',lang,flush=True);return
                except Exception:pass
            print(n,meta['title'],meta['duration'],list(subs),'下载音频',flush=True)
            y.params['writesubtitles']=False
            y.process_info(data)
            print(n,'已下载',audio.stat().st_size,flush=True)
    except Exception as e: print(n,'未完成',type(e).__name__,flush=True)
    time.sleep(1.3)
if __name__=='__main__':
    save(base/'定投'/'目录.json',[dict(集=i,标题=e['title'],视频=e['bvid'],时长=e['pages'][0]['duration']) for i,e in enumerate(eps,1)])
    order=[0,4,1,2,36,21,25,30,3]
    for i in order+[i for i in range(len(items)) if i not in order]:
        fetch(items[i])
