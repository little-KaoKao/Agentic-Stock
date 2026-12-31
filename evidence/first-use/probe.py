"""Independent edge cases after the main walkthrough. Run with project Python 3.11."""
import review as ui
import json
def save():
    (ui.OUT/'edge-cases.json').write_text(json.dumps(ui.report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
ui.save=save

def edges():
    p=ui.p
    vals=[]
    for x in (245,925,198):
        p.mouse.move(x,390)
        p.wait_for_timeout(140)
        vals.append(p.locator('#cross strong').inner_text())
    return dict(zip(('left_bar','right_bar','cursor_out'),vals))
def frame(note,meta):
    ui.capture(note,meta)
    print(note,meta,flush=True)

def action():
    p=ui.p
    ui.start()
    ui.click('示范已开')
    ui.click('两点线')
    ui.mark(841,363)
    ui.mark(895,322)
    ui.click('看示范')
    ui.click('记录判断')
    for k,v in dict(label='隔离的导出试验',reason='试验记录',counter='试验条件',due='2025-09-19').items():
        p.locator('[name='+k+']').fill(v)
    ui.click('保存判断与快照')
    p.locator('dialog[open]').wait_for(state='hidden')
    boxes={id:p.locator('#'+id).bounding_box() for id in ('step','back','toasts')}
    frame('24-overlap',boxes)
    for _ in range(2):ui.click('下一日')
    p.mouse.move(758,390)
    for _ in range(2):
        p.mouse.wheel(0,-390)
        ui.settle()
    frame('25-visible-edges',edges())
    p.mouse.move(925,390)
    ui.capture('26-last-visible-hover')
    ui.nav('每日份额')
    p.locator('#findEtf').wait_for()
    ui.nav('图表研究')
    p.locator('#asof').wait_for()
    frame('27-return-edges',edges())
    ui.nav('研究档案')
    ui.btn('[data-note]:has-text("隔离的导出试验")')
    ui.click('仅导出市场图')
    p.locator('dialog[open] a[href$="research.zip"]').wait_for()
    ui.escape()
    def rec(label):
        return frame(label,{'reports':p.locator('#reports').inner_text()[:500],'metrics':p.locator('.metrics').first.inner_text(),'chart_draft':p.locator('.recents').inner_text()})
    rec('28-after-export')
    p.reload()
    p.locator('#reports').wait_for()
    rec('29-refreshed')
    ui.click('继续读图')
    p.locator('#asof').wait_for()
    ui.click('下一日')
    ui.click('两点线')
    ui.mark(748,330)
    ui.mark(872,320)
    ui.capture_chart('30-draft-before')
    ui.nav('策略实验')
    p.locator('#fullStudy').wait_for()
    ui.nav('图表研究')
    p.locator('#asof').wait_for()
    ui.capture_chart('31-draft-after-tab')
    ui.btn('#practice')
    if p.locator('dialog[open]').count():
        ui.capture('32-practice-warning')
        ui.escape()
    else:
        ui.capture_chart('32-practice-result')
    p.reload()
    p.locator('#asof').wait_for()
    ui.capture_chart('33-practice-reload')
    ui.nav('研究档案')
    p.locator('#reports').wait_for()
    rec('34-draft-on-disk')
if __name__=='__main__':
    with ui.isolated() as folder:
        assert folder.resolve().is_relative_to((ui.ROOT/'.cache').resolve())
        ui.run(action,folder)
    save()
