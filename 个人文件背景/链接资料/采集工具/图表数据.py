from 网页 import *
for n in ['01-ETF份额','02-行业资金']:
    folder=base/'网页'/n
    p=folder/'图表数据片段.txt'
    if not p.exists():continue
    data=json.JSONDecoder().raw_decode(p.read_text(encoding='utf8').split('=',1)[1].strip())[0]
    if n.startswith('01'):
        save(folder/'全指数份额.json',data)
        dates=data['dates']
        rec=['分类\t名称\t首日\t截至日\t最末值\t序列长度']
        for v in data['indexes']:
            rec.append('\t'.join(map(str,[v['cat'],v['n'],dates[v['s']],dates[v['s']+len(v['v'])-1],v['v'][-1],len(v['v'])])))
        write(folder/'指数目录.tsv','\n'.join(rec))
    else:save(folder/'细分行业与产品.json',data)
url='https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sz159770,day,2024-01-01,2025-11-07,600,qfq'
for i in range(3):
    try:
        d=pull(url).json()['data']['sz159770']
        rows=d.get('qfqday',d.get('day'))
        print(len(rows),rows[0][:6],rows[-1][:6],max(float(v[3]) for v in rows[-60:]))
        save(base/'专题'/'01-画线'/'练习行情.json',dict(url=url,symbol='159770',fields=['日期','开','收','高','低','量'],prices=[x[:6] for x in rows]))
        break
    except Exception as e:print(type(e).__name__);time.sleep(1)