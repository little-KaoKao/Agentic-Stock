import {$,on,api,esc,fmt,pct,tone,icon,icons,toast,modal,closeModal,state,go,refreshHome,plot,axis,tooltip,color,button,metric,head,empty,noteRow,asDate,updateJob,symbolInfo,link} from './lib.js';
import {chooseSymbol,resetPractice} from './chart.js';

const timestamp=s=>s?asDate(s).slice(0,16):'尚未核对';
const short=(v,k='')=>v==null?'—':fmt(v,k==='点'?2:4);
const dateLabel=day=>day||'暂无';
function health(x){
 if(!x.updatable)return '<span class="chip gray">本地序列</span>';
 if(x.check?.ok===false)return '<span class="chip gold" title="'+esc(x.check.message)+'">更新未通过</span>';
 if(x.behind)return '<span class="chip gold">待核日期</span>';
 return '<span class="chip">已存档</span>'
}
function watchCard(x){
 return `<button data-overview="${esc(x.id)}" class="watch-quote"><div class="between"><b>${esc(x.name)}</b>${health(x)}</div>
 <small>${esc(x.id)}　·　${esc(x.basis)}</small>
 <div class="row quote-close"><strong>${short(x.close,x.unit)}</strong> <span class="${tone(x.change_pct)}">${pct(x.change_pct)}</span><small>${dateLabel(x.last)}</small></div></button>`
}
function valueState(v){
 const {latest:l,check:c}=v;
 return `<tr><td class="left"><b>${esc(v.name)}</b><small>${esc(v.code)}</small></td><td>${dateLabel(l?.date)}</td><td>${fmt(l?.pe1)}</td><td>${fmt(l?.yield1)}</td><td>${!c?'尚未核对':!c.ok?'<span class="up">最近失败</span>':'已核对'}<small>${c?.last_success?timestamp(c.last_success):'—'}</small></td></tr>`
}
function sharePanel(d){
 const s=d.shares,main=s.total;
 if(!s.ok)return `<div class="warn">${esc(s.warnings?.join(' ')||'尚无可比区间，请在每日份额页补采。')}</div>`;
 const driver=main.drivers?.[0];
 return `<div class="desk-etf"><div><b class="${tone(main.delta)}">${fmt(main.delta==null?null:main.delta/10000,2,true)} 亿份</b>
 <span class="${tone(main.pct)}">${pct(main.pct,4)}</span><small>${s.start}　→　${s.end}　·　${fmt(main.count,0)} 只可比</small></div>
 <div class="desk-counts">${Object.entries(s.markets).map(([k,x])=>`<div><b>${k==='SH'?'上交所':'深交所'}　${x.received} / ${x.scope_known?x.expected:'待核'}</b><small>披露至 ${dateLabel(x.latest)}</small></div>`).join('')}</div></div>
 ${driver?`<p class="hint">绝对变化最大的是 ${esc(driver.name)}（${esc(driver.code)}），变化 ${fmt(driver.delta/10000,3,true)} 亿份。不含这只产品，其余合计 ${fmt(driver.net_without/10000,3,true)} 亿份。份额无法确认买方或现金流。</p>`:''}`
}
function shareLinks(s){
 const x=s.connections;
 if(!s.ok||!x||(!x.products.length&&!x.unknown.length))return '';
 const value=n=>`<span class="${tone(n)}">${fmt(n,2,true)}</span>`;
 return `<section class="panel stack" id="relatedShares">
  <div class="between"><h2>关注标的与 ETF 份额</h2><small>${s.start} → ${s.end}　·　万份</small></div>
  ${x.products.length?`<div class="table-wrap"><table>
   <thead><tr><th class="left">场内产品</th><th class="left">关注关系</th><th>单只日差</th><th>增幅</th><th class="left">同指数可比组</th><th>组内净变化</th><th>扣除该只后</th></tr></thead>
   <tbody>${x.products.map(p=>`<tr>
    <td class="left"><button class="text-link" data-target-etf="${esc(p.code)}" data-market="${p.market}"><b>${esc(p.name)}</b>${icon('chevron-right',14)}</button><small>${p.market} · ${esc(p.code)}</small></td>
    <td class="left">${p.related.map(ref=>ref.direct?'直接关注':`<span title="${esc(ref.name)} · ${ref.document}">${link(ref.url,ref.code+' 联接')}</span>`).join('<br>')}</td>
    <td>${p.comparable?value(p.delta):esc(p.status)}</td>
    <td class="${tone(p.pct)}">${pct(p.pct,4)}</td>
    <td class="left">${esc(p.group?.name||p.index)}<small>${esc(p.index_code||'待核')}　${p.group?p.group.count+' 只':''}</small></td>
    <td>${value(p.group?.delta)}</td><td>${p.comparable&&p.group?.count===1?'仅此一只':value(p.other_delta)}</td></tr>`).join('')}</tbody>
  </table></div>`:''}
  ${x.unknown.length?`<details><summary>未能关联 ${x.unknown.length} 条关注</summary>${x.unknown.map(v=>`<p>${esc(v.id)} · ${esc(v.reason)}</p>`).join('')}</details>`:''}
  <p class="muted-line">${esc(x.note)} 点击场内产品可核对原始行。</p></section>`
}
function currentWatch(d,index){
 const item=d.watch[index];if(!item)return;
 const label=esc;
 document.querySelectorAll('#overviewWatch [data-overview]').forEach((e,i)=>e.setAttribute('aria-pressed',i===index));
 const data=item.series,positive=item.span_pct>0,stroke=item.span_pct==null||item.span_pct===0?color.blue:positive?color.red:color.green;
 $('#watchTitle').innerHTML=`<b>${label(item.name)}</b><small>${esc(item.provider)} · ${esc(item.basis)} · ${esc(item.unit)}　|　${data.length} 条可见记录</small>`;
 $('#watchDelta').innerHTML=`<small>区间变化</small><strong class="${tone(item.span_pct)}">${pct(item.span_pct)}</strong>`;
 $('#watchInfo').textContent=item.distribution?'区间内含分红或份额事件，暂不展示跨事件的变化率。':!data.length?'当前还没有可见记录。':item.check?.ok===false?'最近核对失败　'+item.check.message+'。保留原版。':item.updatable?'最近成功核对　'+timestamp(item.check?.last_success):'本地序列不参与联网更新。';
 $('#watchChart').onclick=()=>chooseSymbol(item.id);
 plot('#watchView',{grid:{left:7,right:18,top:18,bottom:7,containLabel:true},
  xAxis:{...axis,type:'category',boundaryGap:false,data:data.map(x=>x.date),axisLabel:{...axis.axisLabel,formatter:v=>v.slice(5)}},
  yAxis:{...axis,type:'value',scale:true,splitNumber:4},tooltip:{...tooltip,renderMode:'richText',valueFormatter:v=>short(v,item.unit)+' '+item.unit},
  series:[{name:item.basis,type:'line',data:data.map(x=>x.value),showSymbol:data.length<2,symbol:'circle',symbolSize:7,lineStyle:{width:2.4,color:stroke},itemStyle:{color:stroke},
   areaStyle:{color:{type:'linear',x:0,y:0,x2:0,y2:1,colorStops:[{offset:0,color:stroke+'38'},{offset:1,color:stroke+'02'}]}}}]})
}
function watchRefresh(d){
 const online=d.watch.filter(x=>x.updatable);
 modal('更新关注标的',`<div class="stack">
 <p>仅通过已配置的本机代理向相应公开数据源请求行情。按序更新，某一只失败时仍可用原来的数据。教学快照和导入文件将跳过。</p>
 <div class="table-wrap"><table><thead><tr><th class="left">更新标的</th><th>来源</th><th>本地末日</th></tr></thead><tbody>
 ${online.map(x=>`<tr><td class="left">${esc(x.name)}<small>${esc(x.id)}</small></td><td>${esc(x.provider)}</td><td>${x.last||'—'}</td></tr>`).join('')}</tbody></table></div>
 <label class="row"><input id="staleWatch" type="checkbox" ${d.behind?'checked':'disabled'}> 只更新早于最近交易日的 ${d.behind} 条</label>
 <button id="doWatch" class="primary">${icon('refresh-cw')}开始核对</button><div id="watchResult"></div></div>`);
 on('#doWatch',async e=>{
  const b=e.currentTarget;b.disabled=true;b.textContent='正在核对关注标的…';
  try{
   const r=await updateJob('watch',{stale_only:$('#staleWatch').checked});
   if(state.page==='desk')await deskPage();
   if(!b.isConnected||!$('#modal').open){toast('关注更新完成，请核对各标的数据日期。');return}
   modal('关注更新结果',`<div class="stack">${r.results.map(v=>`<div class="${v.success?'success':'warn'}"><b>${esc(v.id)}</b><p>${v.success?`核对至 ${v.last}，新增 ${v.added} 条，修订 ${v.revised} 条。`:esc(v.message)+' 已保留 '+dateLabel(v.previous)+' 的本地版本。'}</p></div>`).join('')||empty('没有需要更新的在线序列。')}
    ${button('doneWatch','返回概览','','primary')}</div>`);
   on('#doneWatch',closeModal)
  }catch(err){
   if($('#watchResult')){$('#watchResult').className='warn';$('#watchResult').textContent=err.message}
   else toast(err.message,'error');
   b.disabled=false;b.textContent='重试核对'
  }
 })
}
export async function deskPage(){
 const n=state.generation,[d,h]=await Promise.all([api('desk'),refreshHome()]);
 if(state.page!=='desk'||n!==state.generation)return;
 const pending=h.notes.filter(x=>x.kind==='decision'&&!x.reviewed).sort((a,b)=>a.due.localeCompare(b.due));
 const ready=pending.filter(x=>x.due<=d.today);
 const online=d.watch.filter(x=>x.updatable);
 const last=h.recent?.[0];
 const watchLabel=!online.length?'还没有可更新的关注':!d.session?'交易日历待核':d.behind?d.behind+' 条日期待核':'已覆盖最近交易日';
 $('#main').innerHTML=head('研究概览',`上海日期 ${d.today}　·　最近已收盘交易日 ${dateLabel(d.session)}　·　仅展示本地记录`,
 button('deskPractice','画线练习','graduation-cap')+button('refreshWatch','更新关注','refresh-cw','primary'))+
 `<div class="stack desk">
 <div class="metrics">${metric('我的关注',d.watch.length+' 条',watchLabel)}
 ${metric('已到复查日',ready.length+' 条',pending.length?'待复查合计 '+pending.length+' 条':'可以先在图表页写下判断')}
 ${metric('两市最近可比日',dateLabel(d.shares.end),h.offline?'离线使用快照':h.shares.paused?'自动检查已暂停':'下次检查 '+timestamp(h.shares.next_check))}
 ${metric('已归档研究包',h.reports.length+' 份','可脱机阅读与复算')}</div>
 <div class="desk-grid"><section class="panel"><div class="panel-head"><h2>我的关注</h2><button class="text-link" data-go="sources">管理关注 ${icon('chevron-right')}</button></div>
 ${d.watch.length?`<div class="desk-price"><div id="overviewWatch">${d.watch.map(watchCard).join('')}</div>
 <div class="price-detail"><div class="between"><div id="watchTitle"></div><div id="watchDelta"></div></div><div id="watchView"></div><div class="between"><small id="watchInfo"></small><button id="watchChart" class="text-link">进入图表 ${icon('arrow-right',14)}</button></div></div></div>`:empty('请在数据中心星标想跟踪的标的。')}
 <p class="muted-line">${esc(d.note)}</p></section>
 <section class="panel"><div class="panel-head"><h2>继续研究</h2><button class="text-link" data-go="records">研究档案 ${icon('chevron-right')}</button></div>
 ${last?`<button class="resume-desk" id="continueDesk">${icon('chart-candlestick',22)}<div><b>${esc(symbolInfo(last.symbol)?.name)}</b><small>上次观察　${esc(last.day)} · ${last.period==='week'?'周':'日'}线</small></div>${icon('arrow-right')}</button>`:`<p class="hint">从画线练习开始，记录一次预期和反证，再逐日揭晓。</p>`}
 <h3>待复查</h3><div id="dueNotes">${pending.slice(0,3).map(noteRow).join('')||empty('还没有待复查的判断。')}</div>
 <button class="ghost" data-go="learning">${icon('headphones')}检索课程与原音</button></section></div>
 ${shareLinks(d.shares)}
 <div class="grid2"><section class="panel stack"><div class="between"><h2>每日份额</h2><button class="text-link" data-go="etf">逐只核对 ${icon('arrow-right',14)}</button></div>${sharePanel(d)}</section>
 <section class="panel stack"><div class="between"><h2>指数估值</h2><button class="text-link" data-go="dividend">红利研究 ${icon('arrow-right',14)}</button></div>
 <div class="table-wrap"><table><thead><tr><th class="left">指数</th><th>截至</th><th>PE1</th><th>DP1 %</th><th>来源检查</th></tr></thead><tbody>${d.valuations.map(valueState).join('')}</tbody></table></div>
 <p class="muted-line">中证指数近期估值表。460300 A 的分红文件最近核对于 ${timestamp(d.distribution.check?.last_success)}，本地已核 ${d.distribution.count} 次。</p>
 </section></div></div>`;
 $('#refreshWatch').disabled=h.offline||!online.length;
 if(h.offline)$('#refreshWatch').title='离线模式不会检查远程数据源';
 on('#deskPractice',resetPractice);
 on('#continueDesk',()=>chooseSymbol(last.symbol,null,true));
 on('#refreshWatch',()=>watchRefresh(d));
 on('#relatedShares',e=>{
  const b=e.target.closest('[data-target-etf]');if(!b)return;
  state.openEtf={market:b.dataset.market,code:b.dataset.targetEtf,end:d.shares.end};go('etf')
 });
 on('#overviewWatch',e=>{const b=e.target.closest('[data-overview]');if(b)currentWatch(d,d.watch.findIndex(v=>v.id===b.dataset.overview))});
 currentWatch(d,0);icons()
}
