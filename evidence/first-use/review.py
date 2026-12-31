"""Run via .venv\Scripts\python.exe -B evidence\first-use\review.py from the project root."""
from pathlib import Path
import os,sys,json,re,hashlib,traceback,time
from urllib.parse import urlsplit
from datetime import datetime
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(__file__).resolve().parent
assert OUT==ROOT/'evidence'/'first-use' and sys.version_info[:2]==(3,11)
os.chdir(ROOT)
os.environ.update(STOCK_OFFLINE='1',PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1',UV_CACHE_DIR=str(ROOT/'.cache'/'uv'),TMP=str(ROOT/'.cache'),TEMP=str(ROOT/'.cache'),TMPDIR=str(ROOT/'.cache'))
sys.path.insert(0,str(ROOT/'tools'))
from check_env import isolated, started
from browser_check import browser
report={'at':datetime.now().astimezone().isoformat(),'browser':'Edge headless, new browser contexts, loopback only','viewport':[1366,768],'locale':'zh-CN','offline':True,'runtime':sys.version.split()[0],'app_files':{},'steps':[],'network_and_page_errors':[]}
for path in [ROOT/'验收.md',*sorted((ROOT/'web').glob('*.js')),*sorted((ROOT/'web').glob('*.css'))]:
    report['app_files'][path.relative_to(ROOT).as_posix()]=hashlib.sha256(path.read_bytes()).hexdigest()
def save():
    (OUT/'observations.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
def settle():
    p.wait_for_timeout(360)
def capture(name,extra=None,show=0):
    settle()
    fn=name+'.png'
    p.screenshot(path=str(OUT/fn),animations='disabled',full_page=False)
    visible=p.locator('body').inner_text() if 'audio' not in name else p.locator('#lessonCount').inner_text()
    controls=p.locator('button:visible,input:visible,select:visible,textarea:visible,a:visible,summary:visible').evaluate_all("""els=>els.map(x=>[x.tagName,x.id||x.name||'',(x.tagName=='SELECT'?x.selectedOptions[0]?.textContent:x.innerText||x.placeholder||x.title||x.getAttribute('aria-label')||'').trim().slice(0,64),x.value||'',Math.round(x.getBoundingClientRect().top),x.disabled||false])""")
    if 'audio' in name:controls=[]
    observed={'name':name,'hash':urlsplit(p.url).fragment,'screenshot':fn,'scroll_y':p.evaluate('scrollY'),'visible_text':visible[:4000],'interactive':controls[:100],'extra':extra}
    report['steps'].append(observed)
    save()
    print(name,visible[:show] if show else '',flush=True)
    return observed
def exact(text):
    return p.get_by_text(text,exact=True).filter(visible=True).first
def click(text):
    exact(text).click()
    settle()
def start():
    p.goto(url,wait_until='domcontentloaded')
    p.locator('#mainChart canvas').first.wait_for(state='visible',timeout=19500)
    settle()

def btn(selector):
    p.locator(selector).first.click()
    settle()
def escape():
    p.keyboard.press('Escape')
    settle()
def chart_status():
    return {'day':p.locator('#asof').input_value(),'lock':p.locator('#lock').inner_text(),'demonstration':p.locator('#demonstrate').inner_text(),'undo':p.locator('#undo').is_enabled(),'legend':p.locator('#chartLegend').inner_text(),'snap':p.locator('#snap').input_value(),'oscillator':p.locator('#osc').input_value(),'has_drawings':'手绘' in p.locator('#chartLegend').inner_text()}
def capture_chart(k):
    p.locator('#asof').wait_for()
    p.mouse.move(198,68)
    settle()
    s=chart_status()
    print(s,flush=True)
    capture(k,s)
def mark(x,y):
    p.mouse.click(x,y)
    p.wait_for_timeout(155)
def nav(label):
    p.get_by_role('button',name=label,exact=True).first.click()
    settle()
def action():
    start()
    capture_chart('01-start')
    click('示范已开')
    click('两点线')
    p.locator('#snap').select_option('low')
    mark(841,363)
    capture('02-first-point')
    mark(895,322)
    capture_chart('03-line')
    click('水平区')
    mark(782,338)
    mark(850,369)
    capture('04-zone')
    btn('#undo')
    click('看示范')
    capture_chart('05-auto-plus-manual')
    click('记录判断')
    for key,value in [('label','首次试用 · 两点支撑'),('reason','验收专用理由 4769'),('counter','验收专用反证 2915'),('due','2025-09-19')]:
        p.locator('#decisionForm [name='+key+']').fill(value)
    click('保存判断与快照')
    p.locator('dialog[open]').wait_for(state='hidden')
    for i in range(3):click('下一日')
    capture_chart('06-reveal')
    click('上日')
    capture_chart('07-back-one')
    p.mouse.move(758,390)
    p.mouse.wheel(0,-390)
    settle()
    p.mouse.wheel(0,-390)
    settle()
    capture_chart('08-zoom')
    nav('每日份额')
    p.locator('#findEtf').wait_for()
    p.locator('#etfTo').select_option('2026-12-25')
    for code in ('159770','510300'):
        p.locator('#findEtf').fill(code)
        btn('#productTable tr[data-code="'+code+'"] button.product-name')
        btn('dialog[open] [data-raw]')
        capture('09-source-'+code,show=0)
        escape()
    click('跟踪指数')
    click('近 5 日')
    settle()
    p.locator('#findEtf').fill('510300')
    btn('#productTable tr[data-code="510300"] button.product-name')
    click('核查公告')
    capture('10-notices')
    escape()
    nav('图表研究')
    capture_chart('11-chart-return')
    nav('策略实验')
    p.locator('#fullStudy').wait_for()
    capture('12-strategy-before')
    click('用完整样本')
    p.locator('#exp-end').wait_for()
    for t in ('8','10'):
        p.locator('#exp-threshold').fill(t)
        capture('13-edit-'+t,{'button':p.locator('#calculate').inner_text(),'save_enabled':p.locator('#testSave').is_enabled()})
        btn('#calculate')
        p.locator('#testSave:enabled').wait_for()
        if t=='8':
            capture('14-strategy-after')
            click('回撤加仓')
            row=p.locator('#ledger tbody tr').filter(has_text='加仓').first
            row.locator('button').click()
            capture('15-trade')
            escape()
        click('保存实验')
        click('保存到研究档案')
        p.locator('dialog[open]').wait_for(state='hidden')
    nav('研究档案')
    p.locator('[data-compare]').first.wait_for()
    for i in range(2):
        p.locator('[data-compare]').nth(i).check()
    capture('16-archive')
    btn('#pair')
    p.locator('#pairGraph canvas').first.wait_for()
    capture('17-pair')
    escape()
    btn('[data-note]:has-text("首次试用")')
    p.locator('#exportNote').wait_for()
    capture('18-snapshot')
    click('仅导出市场图')
    p.locator('dialog[open] a[href$="research.zip"]').wait_for()
    capture('19-export')
    inspect_export('first')
    escape()
    click('继续读图')
    capture_chart('20-after-archive')

def inspect_export(key):
    from zipfile import ZipFile
    with p.expect_download() as event:
        p.locator('dialog[open] a[href$="research.zip"]').click()
    dn=event.value
    path=Path(dn.path())
    assert path.resolve().is_relative_to((ROOT/'.cache').resolve())
    with ZipFile(path) as z:
        assert z.testzip() is None
        manifest=json.loads(z.read('manifest.json'))
        for file,digest in manifest['sha256'].items():
            assert hashlib.sha256(z.read(file)).hexdigest()==digest
        payload=json.loads(z.read('data.json'))['result']
        private=any(word.encode() in z.read(f) for word in ['验收专用理由','验收专用反证','首次试用 · 两点支撑'] for f in z.namelist())
        report[key+'_export']={'files':sorted(z.namelist()),'date':payload.get('asof'),'freeze':payload.get('freeze'),'drawings':payload.get('drawings'),'svg_hash':manifest['sha256']['chart.svg'],'contains_judgment':private}
        print('export',report[key+'_export'],flush=True)
    with p.context.expect_page() as event:
        p.locator('dialog[open] a[href$="index.html"]').click()
    extra=event.value
    extra.wait_for_load_state('domcontentloaded')
    extra.screenshot(path=str(OUT/(key+'-open-report.png')),animations='disabled')
    assert extra.url.startswith(url)
    extra.close()
    save()

def restart():
    start()
    nav('研究档案')
    p.locator('[data-note]:has-text("首次试用")').wait_for()
    capture('21-relaunch')
    btn('[data-note]:has-text("首次试用")')
    p.locator('#exportNote').wait_for()
    capture('22-reopen-after-restart')
    click('仅导出市场图')
    p.locator('dialog[open] a[href$="research.zip"]').wait_for()
    inspect_export('relaunch')
    escape()
    nav('学习资料')
    p.locator('#lessonQ').fill('固定市值')
    p.locator('#lines mark').first.wait_for()
    p.locator('#lines button').first.click()
    p.wait_for_function("!document.querySelector('audio').paused && document.querySelector('audio').currentTime>0.1")
    audio=p.locator('audio').evaluate("a=>[a.currentTime,a.paused,a.duration]")
    p.wait_for_timeout(550)
    later=p.locator('audio').evaluate('a=>a.currentTime')
    report['audio_playback']={'initial_time':audio[0],'paused':audio[1],'duration':audio[2],'then':later}
    capture('23-audio',report['audio_playback'])
    p.locator('audio').evaluate('a=>a.pause()')

def run(handler,folder):
    global p,url
    with started(folder,offline=True) as info:
        with browser(1366,768,base_url=info['url']) as (p,url,errors):
            report['browser_version']=p.context.browser.version
            try:handler()
            except Exception:
                report['trace']=traceback.format_exc()
                capture('zz-probe')
                raise
            finally:
                report['network_and_page_errors'].extend(errors)
                save()
if __name__=='__main__':
    with isolated() as folder:
        assert folder.resolve().is_relative_to((ROOT/'.cache').resolve())
        assert os.environ['STOCK_DATA_DIR']==str(folder)
        run(action,folder)
        run(restart,folder)
    save()
