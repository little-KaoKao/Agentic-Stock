from 网页 import *
for n in ['01-ETF份额','02-行业资金','06-北邮人论坛']:
    folder=base/'网页'/n
    for i in range(4):
        try:
            r=pull(sources[n] if n!='06-北邮人论坛' else 'https://m.byr.cn/article/Talking/6447201')
            if n=='06-北邮人论坛':
                doc=BeautifulSoup(r.content,'html.parser')
                print(r.status_code,doc.title,len(doc.get_text(strip=True)),doc.get_text(' ',strip=True)[:85])
                break
            s=r.content.decode('utf-8')
            for line in s.splitlines():
                if len(line)>2200:
                    print(n,len(line),line.strip()[:90],flush=True)
                    if len(line)>8000:write(folder/'图表数据片段.txt',line)
            break
        except Exception as e:print(type(e).__name__,flush=True);time.sleep(1.5)