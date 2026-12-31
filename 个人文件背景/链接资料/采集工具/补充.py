from 网页 import *
page(('07-电脑教程','https://www.bilibili.com/opus/1265780042468687891'))
for n in ['03-价值投资看板','01-ETF份额','02-行业资金']:
    r=pull(sources[n])
    s=r.content.decode('utf-8')
    folder=base/'网页'/n
    # 只提取公开文本和数值，不保留脚本
    soup=BeautifulSoup(s,'html.parser')
    if n[0:2]=='03':
        for tag in soup.select('script,style,noscript,iframe,svg'):tag.decompose()
        write(folder/'页面摘录.txt',sources[n]+'\n'+soup.get_text('\n',strip=True))
    for line in s.splitlines():
        if len(line)>6000:print(n,len(line),line.strip()[:108])
    print(n,len(soup.get_text(strip=True)),flush=True)
