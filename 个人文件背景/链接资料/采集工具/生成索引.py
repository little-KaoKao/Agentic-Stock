from pathlib import Path
import json,re,math
work=Path(__file__).resolve().parent
base=work.parent
def read(p):return p.read_text(encoding='utf8')
def parse(p):return json.loads(read(p))
def tm(m,s):return int(m)*60+int(s)
def label(t):return '%02d:%02d'%divmod(int(t),60)
def stamp(t):return '00:'+label(t).replace(':',':')+',000'
items=[]
rows=[]
for p in sorted(base.glob('定投/*/来源.json'))+sorted(base.glob('专题/*/来源.json')):
    d=p.parent
    meta=parse(p); url=meta['url']; folder=d.relative_to(base).as_posix()
    if (d/'平台字幕.json').exists() and not (d/'转写.txt').exists():
        seg=parse(d/'平台字幕.json')['body']
        (d/'转写.txt').write_text('平台字幕，时间已取整。\n'+'\n'.join(f"[{label(i['from'])}–{label(i['to'])}] {i['content']}" for i in seg),encoding='utf8')
    if not (d/'转写.txt').exists():continue
    lines=[]; chunks=[];end=0
    for match in re.finditer(r'^\[(\d+):(\d+)–(\d+):(\d+)\] *(.*)$',read(d/'转写.txt'),re.M):
        a,b,c,e,s=match.groups()
        start=tm(a,b)
        assert start==end,(d,start,end)
        end=tm(c,e)
        if not s.strip():continue
        lines.append([start,label(start),s.strip()])
        chunks.append(f'{len(chunks)+1}\n{stamp(start)} --> {stamp(end)}\n{s.strip()}\n')
    assert lines and abs(meta['duration']-end)<2,(d,end)
    (d/'分段字幕.srt').write_text('\n'.join(chunks),encoding='utf8')
    name=meta['title'].replace('基金定投实操详解','')
    if folder.startswith('专题'):name='专题 · '+name
    items.append(dict(folder=folder,title=name,url=url,author=meta['uploader'],duration=label(round(meta['duration'])),lines=lines))
    rows.append(f"| [{name}]({url}) | {label(round(meta['duration']))} | [播放](听课.html#{d.name}) · [文字]({folder}/转写.txt) · [音频]({folder}/音频.m4a) · [字幕]({folder}/分段字幕.srt) · [来源]({folder}/来源.json) |")
print('可回听',len(items),'段落',sum(len(d['lines']) for d in items))
if len(items)==38:
    (base/'听课.html').write_text(read(work/'听课模板.html').replace('__LECTURES__',json.dumps(items,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')),encoding='utf8')
    (base/'分集目录.md').write_text('# 定投课与专题回听\n\n[返回资料总览](资料总览.md) · [搜索转写并定位音频](听课.html) · [定投课学习笔记](定投/学习笔记.md)\n\n时长按音频秒数四舍五入。分段字幕由本地语音识别生成，供定位和回听，含同音字与数字错误。点击标题返回 B 站。\n\n| 原视频 | 时长 | 离线材料 |\n|---|---:|---|\n'+'\n'.join(rows)+'\n',encoding='utf8')