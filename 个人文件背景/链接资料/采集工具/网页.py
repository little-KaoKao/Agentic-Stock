from pathlib import Path
from bs4 import BeautifulSoup
import httpx, json, re, time
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor
base=Path(__file__).resolve().parents[1]
proxy='http://127.0.0.1:7890'
headers={'user-agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36'}
def write(path,s):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(s,encoding='utf-8')
def save(path,obj): write(path,json.dumps(obj,ensure_ascii=False,indent=2))
def pull(url):
    with httpx.Client(proxy=proxy,trust_env=False,headers=headers,follow_redirects=True,timeout=23) as c:
        r=c.get(url);r.raise_for_status();return r
sources={'01-ETF份额':'https://etf-share.pages.dev/','02-行业资金':'https://etf-flow-d0j.pages.dev/','03-价值投资看板':'https://www.jzzglod.site/','04-量化资料':'https://www.bilibili.com/opus/1259410099152093187','05-多因子数据库':'https://www.bilibili.com/opus/1263613879959683078','06-北邮人论坛':'https://bbs.byr.cn/article/Talking/6447201','同款':'https://b23.tv/AgezxWD','电脑':'https://bili2233.cn/IofL6cU','手机':'https://bili2233.cn/WOcpbLR'}
def page(pair):
    name,url=pair
    try:
        r=pull(url); link=str(r.url).split('?')[0]
        soup=BeautifulSoup(r.content,'html.parser',from_encoding='utf-8')
        title=soup.title.get_text(strip=True) if soup.title else ''
        print(name,r.status_code,link,title[:80],len(r.content),flush=True)
        if name in ['同款','电脑','手机']:return (name,link)
        page=soup.select_one('.opus-module-content') or soup.select_one('article') or soup.body
        if not page: return
        for tag in page.select('script,style,noscript,iframe,svg'):tag.decompose()
        s=page.get_text('\n',strip=True)
        if len(s)<160:print(name,'简短页面',s[:110]);return
        folder=base/'网页'/name
        write(folder/'页面摘录.txt',url+'\n'+title+'\n'+s)
        if 'bilibili' in url:save(folder/'相关链接.json',[{'标题':a.get_text(strip=True),'网址':a['href'].split('?')[0]} for a in page.select('a[href]') if a.get_text(strip=True)])
        for i,t in enumerate(page.select('table')):
            rows=['\t'.join(td.get_text(' ',strip=True) for td in tr.select('th,td')) for tr in t.select('tr')]
            if len(rows)>1:write(folder/f'表{i+1:02}.tsv','\n'.join(rows))
    except Exception as e:print(name,type(e).__name__,str(e)[:90],flush=True)
if __name__=='__main__':
    with ThreadPoolExecutor(3) as pool:
        out=dict(x for x in pool.map(page,sources.items()) if x)
    if out:save(base/'网页'/'教程跳转.json',out)
