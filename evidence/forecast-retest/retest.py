r"""Offline browser acceptance of opt-in forecasts. Run from project root:
.\.venv\Scripts\python.exe -B evidence\forecast-retest\retest.py
"""
from pathlib import Path
import os,sys,json,re,hashlib,traceback,html
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlsplit
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[2]
OUT=Path(__file__).resolve().parent
assert OUT==ROOT/'evidence'/'forecast-retest' and sys.version_info[:2]==(3,11)
os.chdir(ROOT)
os.environ.update(STOCK_OFFLINE='1',PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1',UV_CACHE_DIR=str(ROOT/'.cache'/'uv'),TMP=str(ROOT/'.cache'),TEMP=str(ROOT/'.cache'),TMPDIR=str(ROOT/'.cache'))
sys.path.insert(0,str(ROOT/'tools'))
from check_env import isolated,started
from browser_check import browser

def stamp():
    return datetime.now().astimezone().isoformat()
def digest(blob):
    return hashlib.sha256(blob).hexdigest()
def versions():
    candidates=['web/chart.js','web/research.js','web/style.css','web/lib.js','stock/api.py','stock/research.py','stock/calibration.py','stock/reports.py']
    return {n:digest((ROOT/n).read_bytes()) for n in candidates if (ROOT/n).is_file()}
evidence={'started':stamp(),'python':sys.version.split()[0],'offline':True,'browser':'Edge headless, isolated profile, loopback allowlist','app_sha256':versions(),'sessions':[],'screens':[],'checks':[],'browser_errors':[],'statistics':{},'ui_calls':[]}
ids={}
markers=['FC-BASE-571','FC-NONE-622','FC-DUP-855','FC-WHY-178','FC-STOP-914','FC-REVIEW-532','FC-FOLLOW-439','FC-ORD-269']
base_label=markers[0]+' · 复查日收盘高于观察日'
plain_label=markers[1]+' · 仅写观察'
dup_label=markers[2]+' · 同一期间再记'
def save():
    (OUT/'observations.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
def verify(name,condition,details=None):
    evidence['checks'].append({'name':name,'passed':bool(condition),'observed':details})
    save()
    print('PASS' if condition else 'FAIL',name,str(details)[:390] if not condition else '',flush=True)
def wait(css):
    p.locator(css).first.wait_for(state='visible',timeout=13000)
def pause(ms=175):
    p.wait_for_timeout(ms)
def click(css):
    p.locator(css).first.click()
    pause()
def interaction(css,api):
    with p.expect_response(lambda r:r.url==base+'api/'+api and r.request.method=='POST',timeout=13000) as response:
        click(css)
    r=response.value
    assert r.ok, (api,r.status)
    return r.json()
def end_dialog():
    p.locator('dialog[open]').wait_for(state='hidden',timeout=11000)
    pause()
def close():
    p.keyboard.press('Escape')
    end_dialog()
def screen(name,modal=False,extra=None):
    pause()
    item=OUT/(name+'.png')
    p.screenshot(path=str(item),animations='disabled',full_page=False)
    data={'name':name,'file':item.name,'dimensions':p.viewport_size,'sha256':digest(item.read_bytes())}
    if extra is not None:data['info']=extra
    if modal:data['dialog']=p.locator('#dialogBody').inner_text()[:2600]
    evidence['screens'].append(data)
    save()
def resize(w=1366,h=768):
    p.set_viewport_size({'width':w,'height':h})
    pause(320)
def layout(name):
    facts=p.evaluate("""() => {
       const d=document.querySelector('dialog[open]'),body=d?.querySelector('#dialogBody');
       const dims=x=>x?[x.clientWidth,x.scrollWidth,x.clientHeight,x.scrollHeight]:null;
       const hidden=d?[...d.querySelectorAll('button,select,input,textarea')].filter(x=>x.offsetWidth&&x.getBoundingClientRect().right>innerWidth+1).map(x=>x.id||x.name||x.textContent):[];
       const wrappers=d?[...d.querySelectorAll('div')].filter(x=>x.offsetWidth&&x.scrollWidth>x.clientWidth+1).map(x=>[x.id||x.className,x.clientWidth,x.scrollWidth,getComputedStyle(x).overflowX]).slice(0,10):[];
       return {screen:innerWidth,page:dims(document.documentElement),dialog:dims(d),body:dims(body),outside: hidden,wrappers};
    }""")
    ok=facts['page'][1]<=facts['screen']+1 and not facts['outside']
    for k in ('dialog','body'):
        if facts[k]:ok=ok and facts[k][1]<=facts[k][0]+1
    verify('layout.'+name,ok,facts)
    return facts
def start():
    p.goto(base,wait_until='domcontentloaded')
    wait('#mainChart canvas')
    wait('#asof')
    pause()
def to_records():
    if p.locator('#openReports').is_visible():click('#openReports')
    else:
        click('#menu')
        click('#rail [data-go="records"]')
    wait('#openCalibration')
    wait('#notes')
def to_chart():
    click('#returnChart')
    wait('#mainChart canvas')
    wait('#decide')
def measure_submit(label):
    geometry=p.evaluate("""()=>{
        const el=document.querySelector('#decisionForm button[type=submit]'), box=el.getBoundingClientRect();
        let par=el.parentElement, floor=innerHeight, top=0;const parents=[];
        while(par){const s=getComputedStyle(par),r=par.getBoundingClientRect();
            if(s.overflowY!=='visible'){floor=Math.min(r.bottom,floor);top=Math.max(top,r.top);parents.push([par.id||par.tagName,s.overflowY,par.clientHeight,par.scrollHeight,par.scrollTop])}par=par.parentElement;}
        return {button_top:box.top,button_bottom:box.bottom,visible_floor:floor,visible_top:top,fully_visible:box.top>=top&&box.bottom<=floor,parents};
    }""")
    evidence.setdefault('form_positions',{})[label]=geometry
    print('FORM',label,geometry,flush=True)
    return geometry
def save_decision(key,label,probability=None):
    click('#decide')
    select='#decisionForm select[name="up_probability"]'
    wait(select)
    default=p.locator(select).input_value()
    options=p.locator(select+' option').evaluate_all("els=>els.map(x=>x.value)")
    if key=='main':
        measure_submit('desktop_blank')
        verify('form.optional_and_deciles',not p.locator(select).evaluate('x=>x.required') and default=='' and options==['']+[str(i) for i in range(10,100,10)],options)
    if probability is not None:p.locator(select).select_option(str(probability))
    else:verify('form.no_default_after_scored_note',default=='',default)
    fields={'label':label,'reason':markers[3]+' · 记录收盘与支撑线的位置','counter':markers[4]+' · 复查日收盘未超出观察日','due':'2025-09-19'}
    for field,val in fields.items():
        p.locator('#decisionForm [name="'+field+'"]').fill(val)
    if key=='main':
        large=measure_submit('desktop_filled')
        screen('01-form-70',True,large)
        verify('form.submit_visible_at_1366_768',large['fully_visible'],large)
        resize(1280,720)
        medium=measure_submit('desktop720')
        screen('01b-form-720',True,medium)
        verify('form.submit_visible_at_1280_720',medium['fully_visible'],medium)
        resize(390,844)
        screen('02-form-narrow',True,{'geometry':measure_submit('narrow_filled'),'layout':layout('form390')})
        verify('form.submit_visible_at_390_844',evidence['form_positions']['narrow_filled']['fully_visible'])
        resize()
    elif key=='plain':
        screen('12-form-optional',True)
    result=interaction('#decisionForm button[type="submit"]','decide')
    end_dialog()
    assert result['kind']=='decision'
    ids[key]=result['id']
    verify('saved.'+key,result['day']=='2025-09-16' and result['due']=='2025-09-19' and result['symbol']=='SZ.ETF.159770.CASE',{k:result[k] for k in ('day','due','symbol')})
    wait('#chartNotes [data-note="'+ids[key]+'"]')
def open_note(key):
    note=interaction('#notes [data-note="'+ids[key]+'"]','note')
    wait('#revealReview')
    return note
def calibration(stage,frame=None,narrow=False):
    n=len(evidence['ui_calls'])
    result=interaction('#openCalibration','calibration')
    wait('dialog[open] #dialogBody')
    pause(240)
    wait('#calibrationView .cal-group')
    text=p.locator('#calibrationView').inner_text()
    reported=p.locator('#calibrationView .cal-group').filter(has_text='历史练习').inner_text()
    verify('calibration.group.'+stage,'历史练习' in reported and '已复查' in reported,reported)
    calls=evidence['ui_calls'][n:]
    evidence['statistics'][stage]={'response':result,'text':text,'calls':calls}
    verify('calibration.only_summary.'+stage,calls==['calibration'],calls)
    if frame:
        screen(frame,True,layout(stage))
        if narrow:
            resize(390,844)
            screen(frame+'-390',True,layout(stage+'390'))
            dialog=p.locator('#dialogBody')
            dialog.hover()
            p.mouse.wheel(0,1000)
            pause(220)
            screen(frame+'-390-bottom',True)
            resize(360,800)
            layout(stage+'360')
            resize()
    close()
    return result,text
def empty(stage,raw,text):
    practice=raw['practice']
    verify('unreviewed.'+stage,raw['registered']==practice['registered']==practice['pending']==practice['due']==1 and raw['reviewed']==practice['reviewed']==raw['prior']['registered']==0 and practice['brier'] is None and practice['observed_pct'] is None and not practice['bins'],practice)
    verify('no_answer.'+stage,not any(v in text for v in ('1.106','1.1208','0.49','-1.07%','首次收盘跌破')) and not any(k in json.dumps(raw) for k in ('"close"','"initial"','"observation"','"change_pct"','"next_step"')),text)
def scored(stage,raw,text):
    group=raw['practice']
    verify('practice_only.'+stage,raw['registered']==raw['reviewed']==group['reviewed']==group['registered']==1 and group['pending']==group['due']==group['above']==0 and raw['prior']['reviewed']==raw['prior']['registered']==0,group)
    expected={'probability':70,'reviewed':1,'above':0,'predicted_pct':70,'observed_pct':0,'brier':0.49}
    verify('frequency_score.'+stage,group['bins']==[expected] and group['brier']==0.49 and group['predicted_pct']==70 and group['observed_pct']==0,group['bins'])
    verify('visible_frequency.'+stage,'0 / 1' in text and '0.0%' in text and '70.0%' in text,text)
    verify('visible_score.'+stage,'0.4900' in text and '历史练习' in text and bool(re.search(r'70(?:\.0+)?\s*%',text)),text)
def reveal(key):
    d=interaction('#revealReview','review')
    wait('#reviewForm')
    assert d['actual']=='2025-09-19'
    return d
def append_review(key,marker):
    p.locator('#reviewForm [name="next_step"]').fill(marker+' · 下一次分别观察盘中和收盘')
    d=interaction('#reviewForm button','review')
    end_dialog()
    wait('#openCalibration')
    wait('#notes [data-note="'+d['saved']['id']+'"]')
    verify('review_saved.'+marker,d['saved']['kind']=='review' and d['saved']['parent']==ids[key],d['actual'])
    return d

def before_restart():
    start()
    verify('day_and_symbol',p.locator('#asof').input_value()=='2025-09-16' and '159770' in p.locator('main').inner_text(),'159770 · 2025-09-16')
    save_decision('main',base_label,70)
    to_records()
    screen('03-registered')
    verify('registered_not_revealed','review' not in evidence['ui_calls'] and '1.106' not in p.locator('main').inner_text(),evidence['ui_calls'].copy())
def review_workflow():
    start()
    to_records()
    wait('#notes [data-note="'+ids['main']+'"]')
    raw,text=calibration('before','04-unrevealed',True)
    empty('before',raw,text)
    verify('no_automatic_review','review' not in evidence['ui_calls'],evidence['ui_calls'].copy())
    orig=open_note('main')
    ui=p.locator('#dialogBody').inner_text()
    verify('original_persisted',orig.get('up_probability')==70 and orig['due']=='2025-09-19' and orig['result']['actual']==orig['result']['freeze']=='2025-09-16' and len(orig['result']['bars'])==415 and markers[3] in ui and markers[4] in ui,{'p':orig.get('up_probability'),'actual':orig['result']['actual'],'bars':len(orig['result']['bars'])})
    screen('05-record-before-reveal',True)
    d=reveal('main')
    initial,close_value=Decimal(str(d['initial'])),Decimal(str(d['close']))
    score=(Decimal('0.70')-int(close_value>initial))**2
    verify('manual_reveal_and_rescore',initial==Decimal('1.118') and close_value==Decimal('1.106') and d['above'] is False and d['up_probability']==70 and Decimal(str(d['brier']))==score==Decimal('0.49'),{k:d[k] for k in ('initial','close','actual','above','up_probability','brier')})
    screen('06-revealed-unsaved',True)
    close()
    empty('unsaved',*calibration('unsaved','07-still-unsaved'))
    open_note('main')
    reveal('main')
    p.locator('#reviewForm [name="next_step"]').fill(markers[5]+' · 下一次分别观察盘中和收盘')
    screen('08-next-step',True)
    first=append_review('main',markers[5])
    a,shown=calibration('saved','09-scored',True)
    scored('saved',a,shown)
    open_note('main')
    if p.locator('#revealReview').is_enabled():
        reveal('main')
        repeat=append_review('main',markers[6])
        verify('independent_review_records',first['saved']['id']!=repeat['saved']['id'],'2 separate reviews submitted via UI')
    else:
        verify('repeat_blocked',True,'The UI prevents a second review')
        close()
    b,shown=calibration('repeat','10-repeat-same-weight')
    scored('repeat',b,shown)
    verify('repeat_no_extra_weight',a['practice']==b['practice'] and b['reviewed']==1,b['practice'])
    to_chart()
    save_decision('plain',plain_label)
    to_records()
    plain=open_note('plain')
    d=reveal('plain')
    verify('ordinary_no_score','up_probability' not in plain and 'up_probability' not in d and 'brier' not in d,{'actual':d['actual'],'contains_brier':'brier' in d})
    append_review('plain',markers[7])
    c,shown=calibration('ordinary','13-ordinary-excluded')
    verify('ordinary_excluded',c['unscored']==1 and c['practice']==a['practice'] and c['reviewed']==1,c['unscored'])
    to_chart()
    save_decision('duplicate',dup_label,20)
    to_records()
    copy=open_note('duplicate')
    verify('duplicate_registered_separately',copy.get('up_probability')==20 and ids['main']!=ids['duplicate'])
    reveal('duplicate')
    append_review('duplicate','FC-DUP-855')
    z,shown=calibration('duplicate','14-distinct-decision-same-period')
    verify('duplicate_same_period_does_not_change_weight',z['duplicates']==1 and z['unscored']==1 and z['practice']==a['practice'] and z['reviewed']==1,z)
    snapshot_export()
def snapshot_export():
    open_note('main')
    click('#exportNote')
    wait('dialog[open] a[href$="research.zip"]')
    screen('15-market-only')
    with p.expect_download() as event:
        p.locator('dialog[open] a[href$="research.zip"]').click()
    file=Path(event.value.path())
    assert file.resolve().is_relative_to((ROOT/'.cache').resolve())
    with ZipFile(file) as archive:
        assert archive.testzip() is None
        manifest=json.loads(archive.read('manifest.json'))
        hashes_ok=all(digest(archive.read(key))==val for key,val in manifest['sha256'].items())
        verify('download_zip_integrity',hashes_ok and set(archive.namelist())=={'index.html','data.json','report.md','chart.svg','manifest.json'},manifest['sha256'])
        doc=json.loads(archive.read('data.json'))
        result=doc['result']
        private=markers+list(ids.values())+['up_probability','score_rule','brier','上涨概率','布里尔','隔离理由','下一次分别观察盘中和收盘','FC-','复查日收盘高于观察日','记录收盘与支撑线的位置','复查日收盘未超出观察日']
        hits={}
        for file in archive.namelist():
            raw=archive.read(file)
            search=html.unescape(json.dumps(json.loads(raw),ensure_ascii=False) if file.endswith('.json') else raw.decode('utf-8-sig'))
            hits[file]=[needle for needle in private if needle in search]
        verify('no_personal_forecast_or_notes',not any(hits.values()),hits)
        candidate_keys=[]
        def keys(obj):
            if isinstance(obj,dict):
                candidate_keys.extend(k for k in obj.keys() if re.search('probabilit|forecast|calibrat|brier|next_step|score_rule|judgment|counterevidence',k,re.I))
                for val in obj.values():keys(val)
            elif isinstance(obj,list):
                for val in obj:keys(val)
        keys(doc)
        verify('data_json_excludes_forecast_fields',not candidate_keys,sorted(set(candidate_keys)))
        verify('market_data_cutoff',result['actual']=='2025-09-16' and max(x['date'] for x in result['bars'])=='2025-09-16' and len(result['bars'])==415,{'date':result['actual'],'count':len(result['bars'])})
    with p.context.expect_page() as target:
        p.locator('dialog[open] a[href$="index.html"]').click()
    display=target.value
    display.wait_for_load_state('domcontentloaded')
    assert display.url.startswith(base)
    text=display.locator('body').inner_text()
    verify('opened_html_privacy','159770' in text and all(k not in text for k in private) and '2025-09-16' in text,{'text_length':len(text),'sensitive_hits':[k for k in private if k in text]})
    shot=OUT/'16-public-html.png'
    display.screenshot(path=str(shot),animations='disabled',full_page=False)
    evidence['screens'].append({'name':shot.stem,'file':shot.name,'dimensions':display.viewport_size,'sha256':digest(shot.read_bytes())})
    display.close()
    close()
def narrow():
    start()
    resize(390,844)
    to_records()
    screen('17-narrow-archive',False,layout('archive390'))
    result,text=calibration('restart_after_reviews','18-narrow-calibration')
    scored('restart_after_reviews',result,text)
    verify('restart_retains_dedup',result['unscored']==result['duplicates']==1 and result['practice']==evidence['statistics']['saved']['response']['practice'])
    open_note('main')
    screen('19-narrow-original',True,layout('original390'))
    close()

def run(handler,folder):
    global p,base
    assert os.environ.get('STOCK_OFFLINE')=='1' and os.environ.get('STOCK_DATA_DIR')==str(folder)
    with started(folder,offline=True,conflict=True) as service:
        base=service['url']
        assert urlsplit(base).hostname=='127.0.0.1'
        assert service['offline'] and service['port']!=service['requested_port']
        evidence['sessions'].append({'stage':handler.__name__,'at':stamp(),'offline':True,'isolated':True,'port':service['port'],'pid':service['pid']})
        with browser(1366,768,base_url=base) as (p,origin,errors):
            p.set_default_timeout(10500)
            assert origin==base
            evidence['edge']=p.context.browser.version
            p.on('request',lambda req:evidence['ui_calls'].append(req.url.split('/api/')[-1]) if req.url.startswith(base+'api/') else None)
            try:handler()
            except Exception:
                evidence['exception']=traceback.format_exc()
                print(evidence['exception'],flush=True)
                screen('interrupted',p.locator('dialog[open]').count()>0)
                raise
            finally:
                evidence['browser_errors'].extend(errors)
                save()
if __name__=='__main__':
    with isolated() as folder:
        assert folder.resolve().is_relative_to((ROOT/'.cache').resolve()) and not folder.resolve().is_relative_to((ROOT/'data').resolve())
        for stage in (before_restart,review_workflow,narrow):
            run(stage,folder)
            assert not (folder/'service.json').exists()
    verify('isolation_cleanup',not folder.exists() and len({x['pid'] for x in evidence['sessions']})==3)
    verify('browser_no_error',not evidence['browser_errors'],evidence['browser_errors'])
    evidence['changed_during_run']=[f for f,v in versions().items() if evidence['app_sha256'].get(f)!=v]
    evidence['summary']={'passed':sum(c['passed'] for c in evidence['checks']),'total':len(evidence['checks']),'screenshots':len(evidence['screens']),'services_stopped':True,'cleanup':not folder.exists(),'ended':stamp()}
    save()
    print(evidence['summary'],flush=True)
    assert all(c['passed'] for c in evidence['checks'])