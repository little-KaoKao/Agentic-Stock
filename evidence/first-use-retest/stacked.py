"""Check consecutive saves and overlapping controls at the original viewport."""
import json, hashlib
import retest as ui
with ui.isolated() as folder:
    assert folder.resolve().is_relative_to((ui.ROOT/'.cache').resolve())
    with ui.started(folder,offline=True,conflict=True) as server:
        with ui.browser(1366,768,base_url=server['url']) as (page,url,errors):
            ui.p,ui.url=page,url
            ui.begin()
            ui.make_line((841,363),(895,322))
            first=page.locator('#toasts .toast').first.element_handle()
            ui.make_line((741,337),(788,330))
            page.locator('#toasts .toast').first.wait_for(state='visible',timeout=1600)
            first_gone=not first.evaluate('item=>item.isConnected')
            boxes={k:page.locator('#'+k).bounding_box() for k in ('search','back','step','toasts')}
            count=page.locator('#toasts .toast').count()
            frame=ui.OUT/'22-consecutive-saves.png'
            page.screenshot(path=str(frame),animations='disabled')
            day_before=page.locator('#asof').input_value()
            ui.btn('#step')
            ui.chart_ready()
            day_after=page.locator('#asof').input_value()
            search=boxes['search']
            page.mouse.click(search['x']+search['width']/2,search['y']+search['height']/2)
            ui.wait('dialog[open]')
            search_title=page.locator('#dialogTitle').inner_text()
            overlap={k:ui.overlap(boxes[k],boxes['toasts']) for k in ('search','step','back')}
            summary={'at':ui.report['at'],'browser':page.context.browser.version,'viewport':[1366,768],'style_sha256':ui.report['app_files']['web/style.css'],'prior_notification_replaced':first_gone,'search_dialog':search_title,'notification_count':count,'boxes':boxes,'container_overlap_area_px2':overlap,'before_step':day_before,'after_step':day_after,'browser_errors':errors,'screenshot':frame.name,'screenshot_sha256':hashlib.sha256(frame.read_bytes()).hexdigest()}
summary['passed']=count==1 and first_gone and search_title and overlap['back']==overlap['step']==0 and day_before=='2025-09-16' and day_after=='2025-09-17' and not errors
summary['isolated_workspace_cleaned']=not folder.exists()
(ui.OUT/'stacked.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(summary,flush=True)
assert summary['passed']