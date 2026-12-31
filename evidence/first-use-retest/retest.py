r"""Run via .venv\Scripts\python.exe -B evidence\first-use-retest\retest.py from the project root."""
from pathlib import Path
import os,sys,json,re,hashlib,traceback,time
from urllib.parse import urlsplit
from datetime import datetime
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(__file__).resolve().parent
assert OUT==ROOT/'evidence'/'first-use-retest' and sys.version_info[:2]==(3,11)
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
report['proof']={}
report['checks']=[]
def check(key,passed,observed):
    report['checks'].append({'check':key,'pass':bool(passed),'observed':observed})
    print(key,passed,str(observed)[:500],flush=True)
    save()
def capture(name,extra=None):
    f=name+'.png'
    p.screenshot(path=str(OUT/f),animations='disabled',full_page=False)
    report['steps'].append({'name':name,'page':urlsplit(p.url).fragment,'screenshot':f,'sha256':hashlib.sha256((OUT/f).read_bytes()).hexdigest(),'data':extra})
    save()
def wait(name):
    p.locator(name).first.wait_for(state='visible',timeout=12500)
def chart_ready():
    wait('#mainChart canvas')
    p.locator('#main[aria-busy="true"]').wait_for(state='hidden')
    p.wait_for_timeout(140)
def chart_status():
    return {'day':p.locator('#asof').input_value(),'freeze':p.locator('#lock').inner_text(),'manual':'手绘' in p.locator('#chartLegend').inner_text(),'undo':p.locator('#undo').is_enabled(),'focus':p.locator('#windowFocus').inner_text() if p.locator('#windowFocus').is_visible() else '', 'readout':p.locator('#cross strong').inner_text()}
def edges():
    d={}
    for k,x in [('left',245),('right',925),('cursor_out',198)]:
        p.mouse.move(x,390)
        p.wait_for_timeout(145)
        d[k]=p.locator('#cross strong').inner_text()
    return {**d,**chart_status()}
def begin():
    p.goto(url,wait_until='domcontentloaded')
    chart_ready()
def btn(s):
    p.locator(s).first.click()
    settle()
def nav(t):
    p.get_by_role('button',name=t,exact=True).first.click()
    settle()
def close():
    p.keyboard.press('Escape')
    p.locator('dialog[open]').wait_for(state='hidden')
    p.wait_for_timeout(100)
def mark(x,y):
    p.mouse.click(x,y)
    p.wait_for_timeout(220)
def make_line(a,b):
    btn('[data-draw="line"]')
    mark(*a)
    mark(*b)
def overlap(a,b):
    return max(0,min(a['x']+a['width'],b['x']+b['width'])-max(a['x'],b['x']))*max(0,min(a['y']+a['height'],b['y']+b['height'])-max(a['y'],b['y']))
def top():
    p.keyboard.press('Control+Home')
    p.mouse.move(198,68)
    settle()
def archive():
    wait('#reportCount')
    return {'count':p.locator('#reportCount').inner_text(),'reports':p.locator('#reports').inner_text(),'find':p.locator('#findReport').input_value(),'checked':p.locator('[data-compare]:checked').count(),'draft':p.locator('.recents').inner_text()}
def open_practice(anchor='#practice'):
    btn(anchor)
    wait('#practiceContinue')
    return {'text':p.locator('#dialogBody').inner_text(),'continue':p.locator('#practiceContinue').is_visible(),'new':p.locator('#practiceNew').is_visible(),'undo':p.locator('#practiceUndo').is_visible()}
def choose(id):
    btn('#'+id)
    p.locator('dialog[open]').wait_for(state='hidden')
    chart_ready()
def export_snapshot():
    from zipfile import ZipFile
    btn('[data-note]:has-text("草稿复验")')
    btn('#exportNote')
    wait('dialog[open] a[href$="research.zip"]')
    capture('14-export-ready')
    with p.expect_download() as target:
        p.locator('dialog[open] a[href$="research.zip"]').click()
    tmp=Path(target.value.path())
    assert tmp.resolve().is_relative_to((ROOT/'.cache').resolve())
    with ZipFile(tmp) as z:
        data=json.loads(z.read('data.json'))['result']
        checksums=json.loads(z.read('manifest.json'))['sha256']
        verified=all(hashlib.sha256(z.read(f)).hexdigest()==v for f,v in checksums.items())
        private=any(word.encode() in z.read(f) for word in ['隔离理由4413','隔离反证2920','草稿复验'] for f in z.namelist())
        check('3a.saved_snapshot',z.testzip() is None and verified and not private and data['asof']=='2025-09-16' and len(data['drawings'])==1,{'date':data['asof'],'drawings':data['drawings'],'contains_private_text':private,'hashes_verified':verified})
    close()
def before_reset():
    begin()
    capture('01-start',chart_status())
    btn('#demonstrate')
    make_line((841,363),(895,322))
    btn('#demonstrate')
    btn('#decide')
    for k,v in dict(label='草稿复验',reason='隔离理由4413',counter='隔离反证2920',due='2025-09-19').items():
        p.locator('#decisionForm [name='+k+']').fill(v)
    btn('#decisionForm button[type="submit"]')
    p.locator('dialog[open]').wait_for(state='hidden')
    wait('#toasts .toast')
    boxes={k:p.locator('#'+k).bounding_box() for k in ('back','step','toasts')}
    count=p.locator('#toasts .toast').count()
    capture('02-replay-controls',{'messages':count,'boxes':boxes})
    check('5.notifications_clear_playback',count>0 and all(overlap(boxes['toasts'],boxes[id])==0 for id in ('back','step')),{'messages':count,'boxes':boxes})
    for _ in range(3):
        btn('#step')
        chart_ready()
    capture('03-revealed',chart_status())
    btn('#back')
    chart_ready()
    p.mouse.move(758,390)
    for _ in range(2):
        p.mouse.wheel(0,-390)
        settle()
    a=edges()
    capture('04-zoom',a)
    check('4a.cursor_and_window_end',a['day']=='2025-09-18' and a['right']<a['day'] and a['cursor_out']==a['right'] and a['right'] in a['focus'],a)
    nav('每日份额')
    wait('#findEtf')
    nav('图表研究')
    chart_ready()
    b=edges()
    capture('05-back-from-etf',b)
    check('4b.navigate_preserves_window',a==b,b)
    p.reload()
    chart_ready()
    c=edges()
    capture('06-window-after-reload',c)
    check('4c.reload_preserves_window',a==c,c)
    if p.locator('#windowFocus').is_visible():
        btn('#windowFocus')
    d=edges()
    capture('07-end-of-series',d)
    check('4d.return_to_end',d['right']==d['day']==d['cursor_out']=='2025-09-18' and not d['focus'] and d['manual'],d)
    btn('#zoomReset')
    btn('#step')
    chart_ready()
    make_line((748,330),(872,320))
    second=chart_status()
    capture('08-draft-with-two-lines',second)
    nav('策略实验')
    wait('#fullStudy')
    btn('#fullStudy')
    p.wait_for_function("document.querySelector('#exp-end').value==='2025-11-07'")
    for t in ('8','10'):
        p.locator('#exp-threshold').fill(t)
        wait('#staleParams')
        marker=p.locator('#staleParams button').bounding_box()
        stale={'threshold':t,'banner':p.locator('#staleParams').inner_text(),'visible_box':marker,'metrics':p.locator('.strategy-metrics').inner_text(),'save_disabled':p.locator('#testSave').is_disabled(),'export_disabled':p.locator('#testExport').is_disabled()}
        capture('09-edit-'+t,stale)
        check('2a.banner_before_calc_'+t,stale['save_disabled'] and stale['export_disabled'] and '尚未更新' in stale['banner'] and marker['y']>=0 and marker['y']+marker['height']<768,stale)
        btn('#staleParams button')
        wait('#testSave:enabled')
        after={'metrics':p.locator('.strategy-metrics').inner_text(),'visible_warning':p.locator('#staleParams').is_visible(),'export_enabled':p.locator('#testExport').is_enabled(),'threshold':p.locator('#exp-threshold').input_value()}
        capture('10-computed-'+t,after)
        check('2b.recomputed_'+t,not after['visible_warning'] and after['export_enabled'] and after['threshold']==t and ('-120.22' if t=='8' else '+35.11') in after['metrics'],after)
        btn('#testSave')
        btn('#testName button')
        p.locator('dialog[open]').wait_for(state='hidden')
    nav('研究档案')
    wait('[data-compare]')
    for i in (0,1):
        p.locator('[data-compare]').nth(i).check()
    btn('#pair')
    wait('#pairGraph canvas')
    pair=p.locator('#dialogBody').inner_text()
    capture('11-real-comparison',pair)
    check('2c.saved_comparison',all(x in pair for x in ('8%','10%','-120.22','+35.11','29,716.67','29,872.00')),pair)
    close()
    p.locator('#findReport').fill('159770')
    previous=archive()
    capture('12-before-export',previous)
    check('1a.navigation_keeps_draft','2 处手绘' in previous['draft'] and '09-19' in previous['draft'],previous)
    export_snapshot()
    current=archive()
    capture('15-after-export',current)
    check('3b.dialog_close_refreshes_list',previous['count']=='0' and current['count']=='1' and '2025-09-16' in current['reports'] and '下载研究包' in current['reports'],current)
    check('3c.filters_and_selection_retained',current['find']=='159770' and current['checked']==2,current)
    btn('#returnChart')
    chart_ready()
    info=open_practice()
    capture('16-reset-choice',info)
    check('1b.practice_asks_first',info['continue'] and info['new'] and not info['undo'] and '恢复' in info['text'],info)
    close()
    after_cancel=chart_status()
    check('1c.cancel_keeps_draft',after_cancel==second,after_cancel)
    open_practice()
    choose('practiceContinue')
    after_continue=chart_status()
    capture('17-continued',after_continue)
    check('1d.continue_keeps_draft',after_continue==second,after_continue)
    nav('研究档案')
    check('1e.continue_keeps_both_lines','2 处手绘' in archive()['draft'],archive())
    btn('#returnChart')
    chart_ready()
    lower=open_practice('#resetLesson')
    check('1f.lower_reset_asks_first',lower['continue'] and lower['new'],lower)
    choose('practiceNew')
    reset=chart_status()
    capture('18-reset',reset)
    check('1g.reset_on_explicit_choice',reset['day']=='2025-09-16' and not reset['manual'] and not reset['undo'],reset)
def after_restart():
    begin()
    reset=chart_status()
    info=open_practice()
    capture('19-reopen-undo',info)
    check('1h.undo_offered_after_restart',info['undo'] and reset['day']=='2025-09-16' and not reset['manual'],info)
    if not info['undo']:return
    choose('practiceUndo')
    restored=chart_status()
    capture('20-restored',restored)
    check('1i.restored',restored['manual'] and restored['undo'] and restored['day']=='2025-09-19' and '09-16' in restored['freeze'],restored)
    p.reload()
    chart_ready()
    nav('研究档案')
    info=archive()
    capture('21-archive-after-undo',info)
    check('1j.recovered_both_drawings_and_original_archive',info['count']=='1' and '2 处手绘' in info['draft'] and '09-19' in info['draft'] and p.locator('[data-note]:has-text("草稿复验")').count()==1 and p.locator('[data-compare]').count()==2,info)
    btn('#returnChart')
    chart_ready()
    btn('#undo')
    left=chart_status()
    btn('#undo')
    none=chart_status()
    check('1k.two_separate_lines',left['manual'] and not none['manual'],{'after_one':left,'after_two':none})
def run(handler,folder):
    global p,url
    with started(folder,offline=True,conflict=True) as server:
        report.setdefault('sessions',[]).append({'stage':handler.__name__,'offline':server['offline'],'port':server['port'],'origin':'127.0.0.1','isolated':os.environ.get('STOCK_DATA_DIR')==str(folder)})
        with browser(1366,768,base_url=server['url']) as (p,url,errors):
            report['browser_version']=p.context.browser.version
            try:handler()
            except Exception:
                report['exception']=traceback.format_exc()
                capture('unexpected-stop')
                raise
            finally:
                report['network_and_page_errors'].extend(errors)
                save()
if __name__=='__main__':
    with isolated() as folder:
        assert folder.resolve().is_relative_to((ROOT/'.cache').resolve())
        assert os.environ['STOCK_DATA_DIR']==str(folder)
        run(before_reset,folder)
        run(after_restart,folder)
    report['final']={'passed':sum(c['pass'] for c in report['checks']),'total':len(report['checks']),'no_browser_errors':not report['network_and_page_errors'],'workspace_cleaned':not folder.exists()}
    save()
    print(report['final'],flush=True)
    assert all(c['pass'] for c in report['checks']) and not report['network_and_page_errors']
