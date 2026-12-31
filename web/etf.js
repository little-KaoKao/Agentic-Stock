import {$,$$,api,esc,fmt,pct,tone,icon,icons,toast,guard,on,modal,closeModal,state,go,refreshHome,disposePlots,plot,axis,color,tooltip,curves,empty,button,option,exportResearch,metric,head,link,asDate,wait,symbolInfo,updateJob,formObj} from './lib.js';
import {chooseSymbol} from './chart.js';
const query={days:1,scope:'all'}, filter={tab:'industries',text:'',group:null,groupText:'',mode:'all',page:0,order:'abs',rank:'desc'};
let daily,status,trendId=0,updating=false,seq=0;
let trendQueue=Promise.resolve();
const trendCache=new Map();
function getTrend(params,id){
 const key=JSON.stringify([params,status.last_success,status.catalog_days]);
 if(trendCache.has(key))return Promise.resolve(trendCache.get(key));
 const ticket=trendQueue.catch(()=>{}).then(async()=>{
  await new Promise(r=>setTimeout(r,90));
  if(id!==trendId||state.page!=='etf')return;
  if(trendCache.has(key))return trendCache.get(key);
  const response=await api('trend',params);
  if(trendCache.size>=24)trendCache.delete(trendCache.keys().next().value);
  trendCache.set(key,response);
  return response
 });
 trendQueue=ticket;
 return ticket
}
const exchanges={SH:'上交所',SZ:'深交所'};
const amount=(n,d=2)=>fmt(n,d,true);
const yi=(n,d=2)=>n==null?'—':amount(n/10000,d);
const at=(s,n=10)=>s?String(s).slice(0,n):'暂无';
const label=(key)=>key==='industries'?'行业与主题':'跟踪指数';
const statusText=(s)=>s.offline?'当前离线':s.paused?'自动检查已暂停':s.busy?'正在采集':'自动检查已启用';
function noteWhere(){
 return `<div class="row source-row">${daily.sources.map(s=>link(s.url,s.name)).join('')}<small>·</small><small>仅本机保存，个人研究使用</small></div>`
}
function coverage(){
 return Object.entries(status.markets).map(([key,s])=>{
  const m=daily.markets[key],known=m?.scope_known;
  const details=m?`<div class="counts">${[['应有',known?m.expected:'未知'],['实得',m.received],['可比',m.comparable],['待披露',m.pending??'未知'],['未分类',m.unclassified]].map(([k,v])=>`<div><small>${k}</small><strong>${v??'—'}</strong></div>`).join('')}</div>`:`<div class="muted-line">未纳入当前筛选 · 最近实得 ${s.received??'—'} 只</div>`;
  return `<section class="panel coverage-card"><div class="exchange-id"><span>${key==='SH'?'沪':'深'}</span><div><b>${exchanges[key]}</b><small>最新 ${at(s.latest)}</small></div></div>${details}
  <span class="chip ${!known?'gold':''}">${!m?'已筛除':known&&m.coverage!=null?fmt(m.coverage,1)+'%':'范围待核'}</span></section>`
 }).join('')
}
function applicableCatalogs(){
 const markets=query.market?[query.market]:['SH','SZ'];
 return (status.catalog_days||[]).filter(d=>markets.every(m=>status.catalog_days_by_market?.[m]?.includes(d)))
}
function laterCatalog(){
 return query.mapping_day||applicableCatalogs().at(-1)
}
function toolbar(){
 const dates=[...status.dates].reverse();
 return `<div class="filter-bar">
 <div id="days" class="seg">${[[1,'单日'],[5,'近 5 日'],[0,'区间']].map(([n,t])=>`<button data-days="${n}" class="${(query.start?0:query.days)===n?'active':''}">${t}</button>`).join('')}</div>
 ${query.start?`<select id="etfFrom" aria-label="份额起始日">${dates.map(d=>option(d,d,query.start)).join('')}</select><span>至</span>`:''}
 <select id="etfTo" aria-label="份额截止日">${dates.map(d=>option(d,d,query.end||daily.end)).join('')}</select>
 <select id="market" aria-label="所属市场">${[['','沪深两市'],['SH','仅沪市'],['SZ','仅深市']].map(([k,v])=>option(k,v,query.market||'')).join('')}</select>
 <select id="scope" aria-label="基金范围">${option('all','全部 ETF',query.scope)}${option('a','A 股股票型',query.scope)}</select>
 ${daily.end<laterCatalog()?`<label class="muted-line"><input type="checkbox" id="retro" ${query.mapping_day?'checked':''}> 用 ${laterCatalog()} 名录事后分组</label>`:''}
 <span class="grow"></span><small>对照 ${daily.start} → ${daily.end}</small>
 </div>`
}
function stats(){
 const x=daily.total;
 return `<div class="metrics etf-stats">
 ${metric('可比份额变化 · 亿份',yi(x.delta),pct(x.pct,4)+'　合计增幅',tone(x.delta))}
 ${metric('可比产品 · 只',fmt(x.count,0),'期末覆盖 '+fmt(daily.products.filter(p=>p.current!=null).length,0)+' 只')}
 ${metric('增加 / 减少 · 只',`<span class="up">${x.up??'—'}</span> <em>/</em> <span class="down">${x.down??'—'}</span>`,`${x.unchanged??'—'} 只持平`)}
 ${metric('单列与缺口 · 只',fmt(daily.products.filter(p=>!p.comparable).length,0),`<button class="text-link" id="seeMissing">核对名单 ${icon('chevron-right',12)}</button>`)}
 </div>`
}
function workZone(){
 const e=daily.estimate,s=e?.sensitivity;
 return `<div class="etf-grid"><section class="panel sector-list">
  <div class="between"><div class="seg" id="rankTabs"><button class="${filter.tab==='industries'?'active':''}" data-tab="industries">行业与主题</button><button class="${filter.tab==='indices'?'active':''}" data-tab="indices">跟踪指数</button></div>
   <select id="rank" class="compact" aria-label="分组排序">${option('desc','增量优先',filter.rank)}${option('asc','减量优先',filter.rank)}${option('pct','增幅优先',filter.rank)}</select></div>
   <label class="inline-search">${icon('search',15)}<input id="groupSearch" value="${esc(filter.groupText)}" placeholder="查行业或指数" aria-label="查行业或指数"></label>
   <div class="rank-head"><span>分组 / 可比只数</span><span>变化 · 亿份</span><span>增幅</span></div>
   <div id="ranks"></div>
  </section>
  <section class="panel contribution">
   <div class="between"><h2 id="groupTitle"></h2><button class="text-link" id="allGroups">查看全市场 ${icon('rotate-ccw',13)}</button></div>
   <div id="driverNote" class="driver-note"></div>
   <div class="muted-line" id="trendCaption"></div><div id="flowTrend"></div>
   <div class="between etf-filters"><div class="inline-search">${icon('search',15)}<input id="findEtf" value="${esc(filter.text)}" placeholder="全市场查代码，如 159770" aria-label="查产品名称或代码"></div>
   <div class="actions"><select class="compact" aria-label="可比状态" id="groupMode">${[['all','全部状态'],['up','份额增加'],['down','份额减少'],['missing','单列与缺口'],['unknown','行业待核'],['noIndex','指数待核']].map(([v,t])=>option(v,t,filter.mode)).join('')}</select>
   <select class="compact" aria-label="贡献排序" id="pOrder">${[['abs','绝对变化'],['high','增加优先'],['low','减少优先']].map(([v,t])=>option(v,t,filter.order)).join('')}</select></div></div>
   <div id="productTable"></div></section>
 </div>
 <details class="panel etf-add" id="amountEvidence"><summary>${icon('calculator')} ${e?.historical?'历史补样 · ':''}估算申赎金额　${e?.available?`<b class="${tone(e.amount)}">${yi(e.amount)} 亿元</b>　净值覆盖 ${e.covered} / ${e.eligible} 只`:esc(e?.reason||'当前区间不估算')}　·　不能视为真实资金流</summary>
 ${e?.historical?`<p class="warn" id="historyCoverage">${Object.entries(e.by_market).map(([m,v])=>`${m==='SH'?'沪市单只补样':'深交所净值表'} ${v.covered} / ${v.eligible} 只`).join('　·　')}。未覆盖产品的金额未知，合计只代表已核对样本。</p>`:''}
 ${e?.available?`<p>${esc(e.note)}</p><p>${Object.entries(e.errors||{}).map(([k,n])=>esc(k)+' '+n+' 只').join('，')||'可估产品均通过校验'}。${link(e.source,e.name)}</p>`:`<p>${esc(e?.reason||'缺少连续两日的有效净值。')}</p>`}
 <div class="between"><span class="muted-line">最新两日优先使用同源净值日表。深市可按日期查缺，沪市可进入单只产品核对。</span>${button('szHistory','深市历史净值','file-search')}</div>
 ${s?.flagged?`<p class="warn">有 ${s.flagged} 只估算样本的单日份额变化幅度达 ${s.threshold_pct}%，包括 ${s.products.slice(0,5).map(v=>esc(v.code)+' '+pct(v.pct)).join('、')}。剔除后，余下 ${s.remaining} 只合计估算 ${yi(s.without_flagged)} 亿元。仅供核对，异动原因待查。</p>`:''}
 </details>`
}
function rankings(){
 const rows=daily[filter.tab];
 const sorted=rows.map((g,i)=>({...g,i})).filter(g=>(g.name+' '+(g.index_code||'')).toLowerCase().includes(filter.groupText.trim().toLowerCase()));
 sorted.sort((a,b)=>filter.rank==='pct'?(b.pct??-Infinity)-(a.pct??-Infinity):filter.rank==='asc'?a.delta-b.delta:b.delta-a.delta);
 const max=Math.max(1,...sorted.map(g=>Math.abs(g.delta)));
 $('#ranks').innerHTML=sorted.map(g=>`<button class="rank-row ${filter.group?.name===g.name&&filter.group?.index_code===g.index_code?'active':''}" data-group="${g.i}">
 <span title="${esc(g.name)}">${esc(g.name)}<small>${g.index_code?esc(g.index_code)+'　':''}${g.count} 只</small></span>
 <em class="${tone(g.delta)}">${yi(g.delta,3)}<i style="width:${Math.max(0,100*Math.abs(g.delta)/max)}%"></i></em>
 <span class="${tone(g.pct)}">${pct(g.pct,2)}</span></button>`).join('')||empty('没有可核实的分组。可取消筛选，或改查其他日期。')
}
function productRows(){
 let rows=daily.products;
 const word=filter.text.trim().toLowerCase();
 if(filter.group&&!word){
  rows=rows.filter(p=>filter.tab==='industries'?p.industry===filter.group.name:filter.group.index_code?p.index_code===filter.group.index_code:p.index===filter.group.name)
 }
 const pick={missing:p=>!p.comparable,up:p=>p.delta>0,down:p=>p.delta<0,unknown:p=>p.industry==='未分类'&&p.current!=null,noIndex:p=>!p.index_code&&p.current!=null,all:()=>true};
 rows=rows.filter(p=>pick[filter.mode](p)&&(!word||[p.code,p.name,p.industry,p.index,p.index_code].some(x=>String(x||'').toLowerCase().includes(word))));
 rows.sort((a,b)=>a.delta==null?b.delta==null?0:1:b.delta==null?-1:filter.order==='abs'?Math.abs(b.delta)-Math.abs(a.delta):filter.order==='low'?a.delta-b.delta:b.delta-a.delta);
 const per=12, pages=Math.max(1,Math.ceil(rows.length/per));filter.page=Math.min(filter.page,pages-1);
 const body=rows.slice(filter.page*per,(filter.page+1)*per).map(p=>`<tr data-code="${p.code}" data-market="${p.market}">
  <td><button class="product-name" title="查看历史与原始数据">${esc(p.name||p.code)}<small>${p.market} · ${p.code}　${esc(!p.comparable?p.status:p.industry)}</small></button></td>
  <td>${fmt(p.previous)}</td><td>${fmt(p.current)}</td><td class="${tone(p.delta)}"><b>${amount(p.delta)}</b></td><td class="${tone(p.pct)}">${pct(p.pct,4)}</td><td>${icon('chevron-right',13)}</td></tr>`).join('');
 $('#productTable').innerHTML=`<div class="table-wrap product-scroll"><table><thead><tr><th>ETF · 份额单位万份</th><th>期初</th><th>期末</th><th>变化</th><th>增幅</th><th></th></tr></thead><tbody>${body}</tbody></table></div>${!rows.length?empty('没有匹配产品。尝试清空代码或切换状态。'):''}
 <div class="between pagination"><small>共 ${fmt(rows.length,0)} 只 · 点产品查原始记录</small><div class="actions"><button class="tool" id="prevRows" aria-label="上一页" ${!filter.page?'disabled':''}>${icon('chevron-left')}</button>${filter.page+1} / ${pages}<button class="tool" id="nextRows" aria-label="下一页" ${filter.page+1>=pages?'disabled':''}>${icon('chevron-right')}</button></div></div>`;
 on('#prevRows',()=>{filter.page--;productRows()});on('#nextRows',()=>{filter.page++;productRows()});icons()
}
async function updateGroup(){
 const id=++trendId;
 rankings();productRows();
 const g=filter.group;
 const params={end:daily.end,days:20,scope:query.scope,market:query.market,mapping_day:query.mapping_day};
 if(g&&filter.tab==='industries')params.industry=g.name;
 if(g&&filter.tab==='indices')params.index_code=g.index_code;
 const group=g||daily.total, top=group.drivers?.[0];
 const region=query.market?exchanges[query.market]:'沪深';
 $('#groupTitle').textContent=(g?g.name:region+(query.scope==='a'?' A 股股票型':' ETF'))+' · 产品贡献';
 $('#driverNote').innerHTML=top?`<span>所选区间净变动 <b class="${tone(group.delta)}">${yi(group.delta,3)} 亿份</b>。绝对变化最大的是 <button class="text-link" id="driverInfo">${esc(top.name)} ${esc(top.code)}</button>（${yi(top.delta,3)} 亿份），占组内绝对变化之和的 ${fmt(top.gross_pct)}%。不计该产品，余下合计 <b class="${tone(top.net_without)}">${yi(top.net_without,3)} 亿份</b>。</span>`:'';
 if(top)on('#driverInfo',()=>detail(top.code,top.market));
 $('#allGroups').disabled=!g&&!filter.text&&filter.mode==='all';
 $('#trendCaption').textContent='近 20 个交易日 · 每日可比份额变化（亿份）';
 if(g&&filter.tab==='indices'&&!g.index_code){$('#flowTrend').innerHTML=empty('缺少指数代码，趋势暂不可用。');return}
 let trend;
 $('#flowTrend').innerHTML=wait('核对相邻交易日…');
 try{trend=await getTrend(params,id)}catch(e){if(id===trendId&&$('#flowTrend'))$('#flowTrend').innerHTML=empty(e.message);return}
 if(!trend||id!==trendId||state.page!=='etf'||!$('#flowTrend'))return;
 $('#flowTrend').replaceChildren();
 const rows=trend.series;
 $('#trendCaption').textContent=`近 ${rows.length} 个交易日 · 日差（亿份） · ${g?'按所选名录回看':'逐日可比'}${rows.some(x=>x.delta==null)?' · 缺口留空':''}`;
 plot('#flowTrend',{grid:{top:16,left:4,right:12,bottom:4,containLabel:true},xAxis:{...axis,type:'category',data:rows.map(x=>x.date.slice(5)),splitLine:{show:false}},
 yAxis:{...axis,type:'value',splitNumber:3},tooltip:{...tooltip,renderMode:'richText',valueFormatter:x=>fmt(x,4,true)+' 亿份'},
 series:[{name:'份额变化',type:'bar',barMaxWidth:23,data:rows.map(x=>x.delta==null?null:x.delta/10000),itemStyle:{color:x=>x.value>0?color.red:color.green,borderRadius:2}}]})
}
function mappingEvidence(d){
 const x=d.mapping||{};
 const lead=x.kind||(x.snapshot?'交易所名录':'尚无可核分组');
 const where=[x.page?'第 '+x.page+' 页':'',x.row?'第 '+x.row+' 行':'',x.locator].filter(Boolean).map(esc).join(' · ');
 return `<div class="small mapped-notes">
   <p>${esc(lead)}${x.effective?' · 自 '+esc(x.effective)+' 引用':''}　${x.source?link(x.source,'查看依据'):''}　${d.retrospective?'事后分组':''}</p>
   ${d.event?`<p>${esc(d.event.note)} ${link(d.event.source,'查公告')}</p>`:''}
   ${(d.warnings||[]).map(w=>`<p>${esc(w)}</p>`).join('')}
   ${x.source?`<details><summary>核对这条分组关系</summary>
    ${where?`<p>${where}${x.table_attribution?' · 原表标注 '+esc(x.table_attribution):''}</p>`:''}
    ${x.period_end?`<p>资料截至 ${esc(x.period_end)}　${x.published?'刊发 '+esc(x.published):'文件修改 '+asDate(x.last_modified)}　${link(x.report_url,'来源页')}</p>`:''}
    <p>原始指数代码 ${esc(x.raw_index||'待核')}　${x.alias?link(x.alias,'代码归并依据'):''}　${x.index_source?link(x.index_source,'指数说明'):''}</p>
    ${x.index_label_evidence?`<p>指数名称另据同代码资料补全 · 自 ${esc(x.index_label_evidence.effective)} 引用　${link(x.index_label_evidence.source,'名称依据')}</p>`:''}
    ${x.mapping_hash?`<code class="filepath">${esc(x.mapping_hash)}</code>`:''}</details>`:''}
 </div>`
}
function disclosureView(d,r){
 const p=r.pcf,day=p&&d.history.find(x=>x.date===p.day);
 const multiples=p&&p.unit>0&&day?.delta!=null?Math.round(day.delta*10000)/p.unit:null;
 const hits=r.items.filter(x=>x.keywords?.length);
 return `<div class="stack">
   <div class="metrics">
   ${metric('区间公告',r.ok?fmt(r.count,0)+' 条':'未知',r.status==='fallback'?'刷新失败，沿用快照':r.ok?(r.cached?'本地已存档':'刚刚核验'):'缺少完整快照')}
   ${metric('标题命中',r.ok?fmt(hits.length,0)+' 条':'—','折算、清盘等关注事项')}
   ${metric('最小申赎单位',p?fmt(p.unit/10000,2)+' 万份':'—',p?esc(p.day):'没有同期清单')}
   </div>
   ${p?`<section class="panel stack"><h3>${esc(p.day)} 申购赎回清单</h3>
     <p>${esc(p.permission)}。对应前一交易日 ${esc(p.nav_day)} 的单位净值为 ${fmt(p.nav,4)} 元。${link(p.url,'查清单')}</p>
     ${multiples!=null?`<div class="hint" id="unitMultiple">${esc(p.day)} 单日份额变化 ${amount(day.delta)} 万份，除以最小申赎单位，约合 <b>${fmt(multiples,2,true)} 个单位</b>。这是数量核对，无法推出实际申赎笔数。</div>`:'<p class="muted-line">缺少清单当日的可比份额，跳过数量核对。</p>'}
   </section>`:''}
   ${r.warnings.map(w=>`<p class="muted-line">${esc(w)}</p>`).join('')}
   ${r.ok?(r.items.length?`<div class="table-wrap"><table class="notices-table"><thead><tr><th>披露日</th><th>公告标题 · 打开原文</th><th>关键词</th></tr></thead><tbody>
   ${r.items.map(x=>`<tr><td>${esc(x.date)}</td><td>${link(x.url,x.title)}<small>${esc(x.category)}</small></td><td>${esc(x.keywords?.join('、')||'—')}</td></tr>`).join('')}</tbody></table></div>`:'<div class="hint">交易所查询完整，所选期间没有该代码的公告记录。</div>'):'<div class="warn">本地未覆盖，条数未知。可缩短日期区间，或在普通模式下点击联网核查。</div>'}
   <details><summary>抓取与校验依据</summary><p class="small">抓取时间 ${asDate(r.observed)}。原文可能包含公告日以后的网站信息。</p>
   ${r.sources.map(x=>`<p>${link(x.url,x.name)}</p><code class="filepath">${esc(x.sha256.join(' '))}</code>`).join('')}</details>
 </div>`
}
async function noticesDialog(d){
 const end=d.end;
 const start=new Date(Date.parse(end)-29*86400000).toISOString().slice(0,10);
 modal('核查公告 · '+d.market+' '+d.code,`<div class="stack">
   <div class="between"><b>${esc(d.name)} · ${esc(exchanges[d.market])}</b>${button('noticeReturn','返回产品','arrow-left')}</div>
   <p class="muted-line">按交易所披露日查公告标题。默认读取本地记录，截止日不晚于当前研究日期 ${esc(end)}。只有点击联网核查才会刷新。</p>
   <form id="noticeForm" class="actions"><label>起始日 <input required name="start" type="date" max="${end}" value="${start}"></label><label>截止日 <input name="end" type="date" required max="${end}" value="${end}"></label>
    <button class="ghost" id="noticeQuery" type="submit">查本地</button><button class="primary" id="noticeRefresh" type="submit" ${state.home.offline?'disabled':''}>${icon('refresh-cw')}${state.home.offline?'离线模式':'联网核查'}</button></form>
   <div id="noticeResult"></div></div>`,true);
 const form=$('#noticeForm'),view=$('#noticeResult');
 async function read(live=false){
   const params={market:d.market,code:d.code,...formObj(form)};
   if(!params.end||params.end>end||!params.start||params.start>params.end){view.innerHTML=empty('请选择有效日期，不能超出当前研究日期。');return}
   for(const e of form.elements)e.disabled=true;
   view.innerHTML=wait(live?'正在核对交易所公告…':'正在检查本地快照…');
   try{
     const r=await (live?updateJob('notices',params):api('notices',params));
     if(!view.isConnected)return;
     view.innerHTML=disclosureView(d,r);icons()
   }catch(e){view.innerHTML=empty(esc(e.message))}
   finally{for(const e of form.elements)e.disabled=state.home.offline&&e.id==='noticeRefresh'}
 }
 on('#noticeReturn',()=>detail(d.code,d.market));
 on('#noticeForm',e=>{e.preventDefault();return read(e.submitter?.id==='noticeRefresh')},'submit');
 await read()
}
function scaleSplit(x){
 const a=x.asset_bridge;
 if(!a)return `<p class="muted-line">规模分解留空。${esc(x.estimate_note||'需要连续两日同一可比产品的份额与已核实单位净值。')}${x.nav_raw?' 该日有净值原始行，可在下方核对。':''}</p>`;
 const direction=n=>n>0?'增加':n<0?'减少':'不变';
 const opposite=a.share_effect*a.scale_change<0;
 return `<div id="assetBridge" class="stack">
   <div class="between"><b>估算规模怎么变了？</b><small>${a.start} → ${a.end}　·　万元</small></div>
   <div class="metrics">
    ${metric('份额变化影响',amount(a.share_effect),amount(x.delta)+' 万份 × '+fmt(a.day_nav,4),tone(a.share_effect))}
    ${metric('净值变化影响',amount(a.nav_effect),fmt(x.previous)+' 万份 × '+amount(a.day_nav-a.base_nav,4),tone(a.nav_effect))}
    ${metric('合计变化',amount(a.scale_change),fmt(a.scale_start)+' → '+fmt(a.scale_end),tone(a.scale_change))}
   </div>
   <p>份额${direction(a.share_effect)}，${opposite?'但':''}估算规模${direction(a.scale_change)}。${opposite?'原有份额的净值变化影响更大。':''}每份净值从 ${fmt(a.base_nav,4)} 元变为 ${fmt(a.day_nav,4)} 元。</p>
   <p class="muted-line">期末估算规模＝期末万份 × 当日净值。份额项按当日净值折算，净值项按上日份额计算。${a.residual?'另有 '+amount(a.residual,6)+' 万元舍入差。':''}分红或折算会影响解读，不能据此认定真实资金流或买方。</p>
  </div>`
}
function navEvidence(x){
 const inputs=[x.nav_raw,x.daily_nav,x.official_nav,x.focus_nav].filter(Boolean);
 const displayed=new Set();
 return inputs.map(n=>{
   if(displayed.has(n.source.hash))return '';
   displayed.add(n.source.hash);
   const s=n.source;
   return `<div class="stack"><p>${link(s.source,s.name||'天天基金场内净值日表')}　${esc(n.name)}　·　${esc(n.unit_nav)} 元/份
    <span class="chip">${n===x.nav_raw&&x.asset_bridge?'用于估算':'仅供核对'}</span></p>
    <div class="muted-line">${esc(n.locator||n.category)}　·　${esc(s.day)}　·　抓取 ${asDate(s.fetched)}${s.verified?'　·　与净值日表交叉核对 '+esc(s.verified):''}</div>
    <code class="filepath">${esc(s.hash)}</code></div>`
 }).join('')+(x.nav_sources||[]).filter(n=>!displayed.has(n.hash)||n.day!==x.date).map(n=>`<span class="muted-line">${n.day}　${link(n.source,n.name||'净值日表')}　抓取 ${asDate(n.fetched)}</span><code class="filepath">${esc(n.hash)}</code>`).join('')
}
function mappedDetails(d,x){
 if(!x.raw)return `<p class="warn">${esc(x.date)}　${esc(x.status)}。该日无可核对的原始行，未补零。</p>`;
 const t=x.turnover;
 return `<div class="stack"><div class="between"><b>${x.date}　·　${esc(exchanges[d.market])} ${esc(d.code)}</b>
 <button class="ghost" data-trade="${x.date}" ${state.home.offline?'disabled':''}>${icon('refresh-cw',14)}${state.home.offline?'离线 · 成交核对':t?'联网复核成交':'联网补查成交'}</button></div>
 <div id="tradeInfo">${t?`<div class="trade-stats">
   <div>成交量 · 万份<strong>${fmt(t.volume/10000)}</strong></div><div>成交金额 · 万元<strong>${fmt(t.amount/10000)}</strong></div>
   <div>收盘价 · 元<strong>${fmt(t.close,3)}</strong></div><div>净值 · 元<strong>${fmt(x.nav,4)}</strong></div>
   <div title="场内收盘价 ÷ 单位净值 − 1">收盘折溢价<strong class="${tone(x.premium_pct)}">${pct(x.premium_pct,3)}</strong></div></div>
   <p class="muted-line">成交记录的是场内买卖，流通份额可以不变。${t.market==='SZ'?'深交所汇总所有交易方式。':''}${x.premium_pct!=null?'折溢价＝场内收盘价 ÷ 单位净值 − 1，仅作收盘后比较。':''}</p>`:
   `<p class="muted-line">该日暂缺已核实的交易所成交记录，未用其他行情源代替。${state.home.offline?'普通模式可逐只补查。':''}</p>`}</div>
 ${scaleSplit(x)}
 ${x.nav_identity?`<div class="muted-line">${link(x.nav_identity.source,'更名公告')}　${esc(x.nav_identity.name)} 的扩位简称为“${esc(x.nav_identity.nav_name)}”，结合代码及指数核对，依据使用下限 ${esc(x.nav_identity.effective)}。</div>`:''}
 ${(x.nav_conflicts||[]).map(n=>`<div class="warn">${esc(n.day)} 净值日表 ${esc(n.daily)}，补充来源 ${esc(n.additional)} 元/份。涉及该日的估算已暂停，请核对原件。</div>`).join('')}
 <details id="tradeSources"><summary>核对成交、净值与估算原值</summary><div class="stack">
 ${t?`<p>${link(t.page,'交易所行情')}　·　${link(t.source,'原始响应')}　·　${esc(t.locator)}</p>
 <p class="muted-line">成交量 ${esc(t.raw_volume)} 万份，金额 ${esc(t.raw_amount)} 万元。抓取 ${asDate(t.fetched)}，版本 ${t.version}，显示精度为 0.01 万。单位换算不增加精度。</p>
 <code class="filepath">${esc(t.sha256)}</code>`:''}
 ${navEvidence(x)}
 ${x.asset_bridge?`<pre>${esc(JSON.stringify(x.asset_bridge,null,2))}</pre>`:''}
 ${!t&&!x.nav_raw?'可用原件仅有下方的份额披露。':''}</div></details>
 <h3>交易所份额原始行</h3>
 <div class="hint">${x.date}　${esc(x.status)}　·　实际首见 ${asDate(x.first_seen)}　·　公告时间 ${esc(x.published||'未知')}　·　版本 ${x.version??'—'}</div>
 <p>${esc(x.normalization)}。${x.page?'来源页 '+x.page+'。':''}${link(x.url,'交易所原始查询')}</p>
 <pre>${esc(JSON.stringify(x.raw,null,2))}</pre>
 <details><summary>核查响应摘要与修订记录</summary><p class="small">抓取 ${asDate(x.fetched)}　·　批次 ${x.batch}</p><code class="filepath">${esc(x.sha256)}</code><pre>${esc(JSON.stringify(x.versions,null,2))}</pre></details>
 <p class="muted-line">${esc(d.as_of_note)}</p></div>`
}
async function detail(code,market){
 const params={code,market,end:daily.end,mapping_day:query.mapping_day};
 modal('核对产品 · '+code,'<div id="lookupDaily">'+wait('正在读取历史份额和原始响应…')+'</div>',true);
 let d,revision;
 try{({result:d,revision}=await api('detail',params,true))}catch(e){if($('#lookupDaily'))$('#lookupDaily').innerHTML=empty(e.message);return}
 if(state.page!=='etf'||!$('#modal').open||!$('#lookupDaily')||params.end!==daily.end)return;
 const latest=d.history.at(-1),p=daily.products.find(x=>x.market===market&&x.code===code);
 const key=market+'.ETF.'+code,m=symbolInfo(key);
 modal(`${d.name||code} · ${market} ${code}`,`<div class="stack">
  <div class="between"><div><b>${esc(d.industry)}　/　${esc(d.index)} · ${esc(d.index_code||'代码待核')}</b>
   ${mappingEvidence(d)}</div>
   <div class="actions">${button('checkNotices','核查公告','files')}${m?button('shareEvents','份额事件检验','flask-conical'):''}<button class="primary" id="toChart" ${!m&&state.home.offline?'disabled':''}>${icon('chart-candlestick')}${m?'进入读图':state.home.offline?'离线缺少行情':'下载日线后读图'}</button></div></div>
  <div class="metrics">${metric('期初 · 万份',fmt(p.previous),daily.start)}${metric('期末 · 万份',fmt(p.current),daily.end)}${metric('区间变化 · 万份',amount(p.delta),pct(p.pct,4),tone(p.delta))}</div>
  <div id="singleTrend" style="height:200px"></div>
  <div class="between"><div><b>单只复核　${d.start} 至 ${d.end}</b>
    <div class="muted-line" id="coverageDetail">${d.coverage.comparable} 日有可比份额。${d.coverage.scale?`${d.coverage.scale} 日可分解规模，其中 ${d.coverage.opposite} 日份额与规模一增一减。`:'未取得连续两日通过估算校验的净值。'}</div></div>
    ${button('exportDetail','导出单只','download')}</div>
  <div class="muted-line">历史份额单位为万份，图表空位表示缺报。上方三项为所选区间比较，以下为逐日信息。</div>
  <div class="table-wrap" id="tradeHistory"><table><thead><tr><th>所属日</th><th>份额 · 万份</th><th>单日变化</th><th>成交 · 万份</th><th>净值 · 元</th><th>估算规模 · 万元</th><th>估算申赎 · 万元</th><th>核对</th></tr></thead><tbody>
  ${d.history.map((x,i)=>`<tr class="${x===latest?'active':''}"><td>${x.date}</td><td>${fmt(x.current)}</td><td class="${tone(x.delta)}">${amount(x.delta)}</td><td data-volume>${fmt(x.turnover?x.turnover.volume/10000:null)}</td><td>${fmt(x.nav,4)}</td><td>${fmt(x.asset_bridge?.scale_end)}</td><td>${amount(x.estimated_amount,3)}</td><td><button class="text-link" data-raw="${i}">查原始行</button></td></tr>`).reverse().join('')}
  </tbody></table></div>
  <div class="muted-line">点“查原始行”查看当日成交和规模分解。净值与估算仅列连续两日通过校验的境内 A 股可比样本。缺失项留空。</div>
  ${market==='SH'?`<div class="between"><span class="muted-line" id="curveInfo">沪市单只历史净值在表内匹配 ${d.history.filter(x=>x.focus_nav).length} 日。来源为天天基金公开曲线，须与本地日表至少两天相符，仅供事后研究。</span><button class="ghost" id="fundNav" ${state.home.offline?'disabled':''}>${icon('file-search',14)}${state.home.offline?'离线 · 单只净值':'复核单只净值'}</button></div>`:''}
  <section class="panel stack" id="rawData">${latest?mappedDetails(d,latest):'尚无原始数据'}</section>
  </div>`,true);
 curves('#singleTrend',d.history,[['current','ETF 份额']],{zoom:false,unit:' 万份'});
 on('#checkNotices',()=>noticesDialog(d));
 on('#exportDetail',()=>exportResearch('detail',params,revision));
 on('#fundNav',async e=>{
   const b=e.currentTarget,n=$('#curveInfo');b.disabled=true;n.textContent='正在核实产品代码、单位净值和交叉日期…';
   try{
    const out=await updateJob('sh-nav',{code,end:params.end});
    if(state.page==='etf'){
     await load();
     if(b.isConnected&&$('#modal').open&&daily?.end===params.end)await detail(code,market)
    }
    toast(`单只曲线核对 ${out.refresh.available} 日，新增或修订 ${out.refresh.updates} 条。`)
   }catch(err){n.textContent=err.message+' 保留原有记录。'}
   finally{b.disabled=false}
 });
 on('#shareEvents',()=>eventsDialog({code,market,end:daily.end}));
 on('#toChart',async e=>{
   const b=e.currentTarget;
   if(!m){b.disabled=true;b.textContent='正在校验日线…';try{await updateJob('quote',{symbol:key})}catch(err){b.disabled=false;b.textContent='重试下载';throw err}}
   const item=symbolInfo(key);
   if(!item||item.first>daily.end)throw new Error('当前标的没有该日期的行情，选择有效日期后再试。');
   closeModal();await chooseSymbol(key,daily.end)
 });
 on('#tradeHistory',e=>{
   const raw=e.target.closest('[data-raw]');if(!raw)return;
   $$('#tradeHistory tr.active').forEach(tr=>tr.classList.remove('active'));raw.closest('tr').classList.add('active');
   $('#rawData').innerHTML=mappedDetails(d,d.history[+raw.dataset.raw]);icons();$('#rawData').scrollIntoView({block:'start'})
 },'click')
 on('#rawData',async e=>{
   const b=e.target.closest('[data-trade]');if(!b||b.disabled)return;
   const day=b.dataset.trade,row=$('#rawData'),table=$('#tradeHistory');
   b.disabled=true;b.textContent='正在向交易所核对…';
   try{
     const checked=await updateJob('turnover',{code,market,end:day});
     if(!table.isConnected)return;
     const i=d.history.findIndex(t=>t.date===day), fresh=await api('detail',params,true);
     if(!table.isConnected||i<0)return;
     const t=d.history[i], entry=fresh.result.history[i];
     const same=(a,z)=>a&&z&&a.date===z.date&&a.version===z.version&&a.sha256===z.sha256&&a.nav===z.nav&&a.estimated_amount===z.estimated_amount&&(a.date===day||a.turnover?.sha256===z.turnover?.sha256);
     if(!entry||fresh.result.history.length!==d.history.length||!d.history.every((v,n)=>same(v,fresh.result.history[n])))throw new Error('份额、净值或其他成交记录已更新，请重开产品核对。');
     revision=fresh.revision;
     t.turnover=entry.turnover;t.premium_pct=t.nav===entry.nav?entry.premium_pct:null;
     const cell=table.querySelector(`[data-raw="${i}"]`).closest('tr').querySelector('[data-volume]');
     cell.textContent=fmt(t.turnover?t.turnover.volume/10000:null);
     if(b.isConnected){row.innerHTML=mappedDetails(d,t);icons()}
     toast(checked.refresh?.unchanged?'成交复核一致，已保留原版本。':'已保存交易所成交记录。')
   }finally{if(b.isConnected){b.disabled=false;b.textContent='联网复核成交'}}
 })
}

function validation(){
 const lacks=daily.products.filter(p=>!p.index_code&&p.current!=null);
 const counts=new Map();
 for(const p of lacks){
   const label=p.name?.includes('主动ETF')?'简称含“主动ETF”':p.industry==='未分类'?'待核其他产品':p.industry;
   counts.set(label,(counts.get(label)||0)+1)
 }
 const gaps=[...counts.entries()].map(([k,v])=>esc(k)+' '+v+' 只').join('、');
 const all=Object.entries(daily.markets).map(([k,x])=>`<div class="hint"><b>${exchanges[k]}</b> · ${esc(x.scope_note)} · ${x.pages??'—'} 页 · 抓取 ${asDate(x.fetched)}</div>`).join('');
 return `<details class="panel etf-add"><summary>${icon('list-checks')} 披露与计算口径　${daily.warnings.length} 条注意事项</summary><div class="stack">
 ${daily.warnings.map(w=>`<p>${esc(w)}</p>`).join('')}${all}
 ${lacks.length?`<p>本范围中有 ${lacks.length} 只没有可核实的唯一指数代码。其中${gaps}。这类产品的份额已披露，指数归属须额外核对。分组缺口和未披露只数不能相加。</p>`:''}
 <p>${esc(daily.rules)} ${esc(daily.as_of_note)}</p>
 <div class="table-wrap"><table><thead><tr><th>日期与覆盖</th><th>缺日</th><th>最近成功</th><th>最近尝试</th></tr></thead><tbody>
 ${Object.entries(status.markets).map(([id,m])=>`<tr><td>${exchanges[id]}</td><td>${esc(m.missing?.join(' / ')||'无内部缺口')}</td><td>${asDate(m.last_success)}</td><td>${esc(m.last_attempt?.message||m.last_attempt?.state||'—')}</td></tr>`).join('')}</tbody></table></div>${noteWhere()}</div></details>`
}
function rangeDialog(){
 modal('按交易日补采',`<form class="stack" id="fetchForm">
 <p>从交易所查询，自动跳过休市和已完整入库的批次。长区间分批处理，保留成功日，可重复提交续采。</p>
 <div class="grid2 form-grid">
 <label class="field">开始日期<input type="date" name="start" value="${status.dates.at(-6)||status.due}" max="${state.home.today}" required></label>
 <label class="field">结束日期<input type="date" name="end" value="${status.due||state.home.today}" max="${state.home.today}" required></label>
 </div>
 <label class="field">市场<select name="market"><option value="">沪深两市</option><option value="SH">仅上交所</option><option value="SZ">仅深交所</option></select></label>
 <label><input name="force" type="checkbox" value="1"> 回查已入库的日期，核对修订</label>
 <div class="hint">代理失败不会转为直连。失败批次保留已有记录和错误原因。长区间可在任务设置中暂停。</div>
 <button class="primary">开始补采</button></form>`);
 on('#fetchForm',e=>{
  e.preventDefault();const p=formObj(e.currentTarget);p.force=!!p.force;
  if(p.start>p.end)throw new Error('开始日期须早于或等于结束日期。');
  closeModal();return refresh(p)
 },'submit')
}
let refreshMessage='';
async function refresh(params={}){
 if(updating)return;
 updating=true;
 const show=text=>{refreshMessage=text;if($('#progress')){$('#progress').textContent=text;$('#progress').hidden=!text}};
 show('已提交本机任务，正在查询两市报表…');
 const setDisabled=v=>{for(const sel of ['#fetchNew','#fetchRange'])if($(sel))$(sel).disabled=v||status.offline||state.home.offline};
 setDisabled(true);
 try{
  const r=await updateJob('etf',params,p=>{if(p)show(`核查 ${p.market||''} ${p.day||''}　已取 ${p.received??0} / ${p.expected??'待确认'} 只　${p.pages??0} 页`)});
  show(r.message+(r.ok?'':(' '+(r.batches||[]).filter(x=>x.state!=='ok').slice(0,3).map(x=>x.day+' '+(x.message||x.state)).join('　'))));
  trendCache.clear();
  if(state.page==='etf'){if(!params.start){delete query.end;delete query.start;delete query.mapping_day;query.days=1;resetGroup()}await load()}
 }catch(e){show(e.message+'　未成功刷新时继续显示历史记录。');throw e}
 finally{updating=false;setDisabled(false)}
}
async function navHistory(){
 const end=daily.end,start=status.dates.filter(x=>x<=end).slice(-21)[0]||end;
 modal('深市历史净值 · 按日核对',`<div class="stack">
  <p>把深交所开放式基金净值表与深市 ETF 份额按所属日、代码和简称匹配。每次最多 25 个交易日。此表与最新场内净值日表分别采集，缺项不会填零。</p>
  <form id="navQuery" class="stack">
   <div class="grid2 form-grid">
   <label class="field">开始日期<input type="date" name="start" value="${start}" max="${state.home.today}" required></label>
   <label class="field">结束日期<input type="date" name="end" value="${end}" max="${state.home.today}" required></label></div>
   <div class="actions"><button class="ghost" type="submit">查本地记录</button><button class="primary" id="szFetch" ${state.home.offline?'disabled':''} type="submit">${state.home.offline?'离线 · 暂停补查':'联网核对本段'}</button></div>
  </form><div id="navStatus" class="stack" aria-live="polite"></div></div>`,true);
 const out=$('#navStatus'),form=$('#navQuery'),goLive=$('#szFetch');
 async function read(online=false){
   const input=formObj(form);
   if(input.start>input.end){out.innerHTML=empty('开始日期须早于或等于结束日期。');return}
   $$('button,input',form).forEach(b=>b.disabled=true);
   out.innerHTML=wait(online?'正在通过本机代理分批核对深交所报表，较长区间需等待几十秒…':'正在读取已保存的净值表…');
   try{
    const r=online?await updateJob('sz-nav',input):await api('sz-nav',input);
    const failure=r.downloads.find(x=>x.error);
    const changes=r.downloads.reduce((n,b)=>n+(b.updated?.length||0),0);
    out.innerHTML=`<div class="between"><b>${r.start} 至 ${r.end}　匹配 ${fmt(r.matched,0)} / ${fmt(r.etfs,0)} 条</b>${link(r.source,r.name)}</div>
     ${failure?`<p class="warn">${esc(failure.start)} 至 ${esc(failure.end)} 补查中止。${esc(failure.error)} 显示本地已核对记录。</p>`:online?`<div class="success">本次核查 ${r.downloads.length} 批，新增或修订 ${changes} 日。空缺请继续查日表或等披露后复核。</div>`:''}
     <p class="muted-line">${esc(r.note)} 匹配条数按“产品 × 日期”计算。点缺口数量可以查看代码。</p>
     <div class="table-wrap"><table><thead><tr><th>净值日期</th><th>匹配 / 份额表</th><th>缺口</th><th>原件与抓取时间</th></tr></thead><tbody>
     ${r.days.slice().reverse().map(x=>`<tr><td>${x.day}</td><td>${x.etfs?x.matched+' / '+x.etfs:'缺份额'}</td>
     <td>${x.missing.length&&x.snapshot?`<details><summary>${x.missing.length} 只</summary><span class="missing-codes">${x.missing.map(esc).join(' ')}</span></details>`:x.etfs&&x.snapshot?'0':'—'}</td>
     <td>${x.snapshot?link(x.snapshot.source,'原表')+'　'+asDate(x.snapshot.fetched):'无本地净值表'}</td></tr>`).join('')}</tbody></table></div>`;
    icons();
    if(online&&state.page==='etf')await load()
   }catch(err){out.innerHTML=`<p class="warn">${esc(err.message)}　既有记录不受影响。</p>`}
   finally{$$('button,input',form).forEach(b=>b.disabled=false);goLive.disabled=state.home.offline}
 }
 on('#navQuery',event=>{event.preventDefault();return read(event.submitter===goLive)},'submit');
 await read()
}
async function weekly(name='机器人',start,end){
 modal('周更对照 · 独立历史快照',wait('正在对齐日期、产品和单位…'),true);
 let r;
 try{r=await api('weekly',{name,start,end})}catch(e){$('#dialogBody').innerHTML=`<div class="warn">${esc(e.message)}。不影响交易所日报。</div>`;return}
 const c=r.comparison,b=r.broad;
 modal('周更对照 · 独立历史快照',`<div class="stack">
 <form id="weekForm" class="row"><input name="name" aria-label="原始快照分组名" value="${esc(name)}" required placeholder="输入快照分组"><input name="start" aria-label="快照起始日" type="date" value="${r.start||''}"><input name="end" aria-label="快照截止日" type="date" value="${r.end||''}"><button class="primary">核对</button></form>
 <div class="row" id="quickGroups">${[...new Set(['机器人','沪深300','红利质量','中证红利质量',...r.matches])].slice(0,18).map(n=>`<button class="chip" data-week="${esc(n)}">${esc(n)}</button>`).join('')}</div>
 <p class="muted-line">生炸瓜周度归档 · ${r.group_count} 个分组。${esc(r.disclaimer)}</p>
 ${r.ok?`<h3>${esc(r.name)} · ${r.start} 至 ${r.end}</h3>
 <div class="metrics">${metric('快照期末 · 亿份',fmt(r.current))}${metric('区间增减 · 亿份',amount(r.delta),pct(r.pct),tone(r.delta))}${c?metric('同代码交易所合计 · 亿份',fmt(c.exchange_sum,5),'已匹配 '+c.matched+' / '+c.expected+' 只'):''}</div>
 <div id="weekGraph" style="height:190px"></div>`:''}
 ${r.warnings.map(w=>`<p class="warn">${esc(w)}</p>`).join('')}
 ${c?`<p>${esc(c.indices?.map(x=>x.name+' '+x.code).join('、'))}　相对分组公布值差 ${amount(c.group_gap,6)} 亿份。${esc(c.note)}</p>
 <div class="table-wrap scroll-table"><table><thead><tr><th>代码</th><th class="left">产品</th><th>快照</th><th>交易所</th><th>差额 · 亿份</th></tr></thead><tbody>
 ${c.products.map(p=>`<tr><td>${p.code}</td><td class="left">${esc(p.name)}</td><td>${fmt(p.snapshot)}</td><td>${fmt(p.exchange,6)}</td><td>${amount(p.gap,6)}</td></tr>`).join('')}</tbody></table></div>`:''}
 ${b?`<p class="hint">行业快照 · 宽基市场 ${b.start} 至 ${b.end}，变动 ${amount(b.delta,1)} 亿份（${pct(b.pct)}）。${esc(b.local?.note)}</p>`:''}
 </div>`,true);
 if(r.ok&&r.trend.length)curves('#weekGraph',r.trend,[['value','快照份额']],{zoom:false,unit:' 亿份'});
 on('#weekForm',e=>{e.preventDefault();const p=formObj(e.currentTarget);return weekly(p.name,p.start,p.end)},'submit');
 on('#quickGroups',e=>{const x=e.target.closest('[data-week]');if(x)return weekly(x.dataset.week,start,end)})
}
function resetGroup(){
 Object.assign(filter,{group:null,page:0,text:'',mode:'all',groupText:''});
 if($('#groupSearch')){$('#groupSearch').value='';$('#findEtf').value='';$('#groupMode').value='all'}
}
function bindings(snapshot,revision){
 const hook=(id,f)=>on('#'+id,e=>f(e.target.value),'change');
 on('#rankTabs',e=>{const b=e.target.closest('[data-tab]');if(!b)return;
  filter.tab=b.dataset.tab;$$('#rankTabs button').forEach(x=>x.classList.toggle('active',x===b));resetGroup();return updateGroup()});
 on('#groupSearch',e=>{filter.groupText=e.target.value;rankings()},'input');
 on('#ranks',e=>{const b=e.target.closest('[data-group]');if(!b)return;
  filter.group=daily[filter.tab][+b.dataset.group];filter.page=0;filter.text='';filter.mode='all';
  $('#findEtf').value='';$('#groupMode').value='all';
  if(innerWidth<940)$('#groupTitle').scrollIntoView({block:'start'});
  return updateGroup()});
 on('#allGroups',()=>{resetGroup();return updateGroup()});
 on('#findEtf',e=>{
  filter.text=e.target.value;filter.page=0;
  if(filter.group){filter.group=null;return updateGroup()}
  $('#allGroups').disabled=!filter.text&&filter.mode==='all';productRows()
 },'input');
 on('#seeMissing',()=>{resetGroup();filter.mode='missing';$('#groupMode').value='missing';$('#productTable').scrollIntoView({block:'center'});return updateGroup()});
 hook('groupMode',v=>{filter.mode=v;filter.page=0;$('#allGroups').disabled=false;productRows()});
 hook('pOrder',v=>{filter.order=v;filter.page=0;productRows()});
 hook('rank',v=>{filter.rank=v;rankings()});
 on('#productTable',e=>{const tr=e.target.closest('[data-code]');if(tr)return detail(tr.dataset.code,tr.dataset.market)});
 on('#days',e=>{const b=e.target.closest('[data-days]');if(!b)return;
  const n=+b.dataset.days;delete query.start;
  if(!n){const end=status.dates.indexOf(query.end||daily.end);query.start=status.dates[Math.max(end-5,0)];query.days=1}else query.days=n;
  resetGroup();return load()
 });
 hook('etfTo',v=>{query.end=v;delete query.mapping_day;if(query.start&&query.start>=v)query.start=status.dates[Math.max(0,status.dates.indexOf(v)-1)];resetGroup();return load()});
 hook('etfFrom',v=>{if(v>=(query.end||daily.end)){$('#etfFrom').value=query.start;throw new Error('起点必须早于终点。')}query.start=v;resetGroup();return load()});
 hook('scope',v=>{query.scope=v;resetGroup();return load()});
 hook('market',v=>{if(v)query.market=v;else delete query.market;resetGroup();return load()});
 on('#retro',e=>{if(e.target.checked){query.end=daily.end;query.mapping_day=laterCatalog()}else delete query.mapping_day;resetGroup();return load()},'change');
 on('#dailyExport',()=>exportResearch('etf',snapshot,revision));
 on('#weekly',()=>weekly('机器人',undefined,daily.end));
 on('#szHistory',navHistory)
}
function updaterBindings(){
 on('#fetchNew',()=>refresh());on('#fetchRange',rangeDialog);
 on('#pauseJob',async e=>{
  const b=e.currentTarget;b.disabled=true;
  try{await api('pause',{paused:!status.paused});if(state.page==='etf')await load()}
  finally{b.disabled=false}
 })
}
async function load(){
 const token=++seq;
 const freshStatus=await api('etf-status');
 if(token!==seq||state.page!=='etf')return;
 status=freshStatus;
  if(query.mapping_day&&(!query.end||query.mapping_day<=query.end||!applicableCatalogs().includes(query.mapping_day)))delete query.mapping_day;
 const off=status.offline||state.home.offline,disabled=updating||off;
 const top=head('每日份额','沪深交易所逐只统计 · 增减份额与估算金额分开研究',
  button('weekly','周更对照','columns-2')+button('fetchRange','历史补采','calendar-range')+
  button('fetchNew','立即刷新','refresh-cw')+button('dailyExport','生成日报','file-down','primary'))+
  `<div class="between update-strip"><div class="row"><span class="chip ${off||status.paused?'gold':''}">${esc(statusText(status))}</span><small>最近成功 ${asDate(status.last_success)}</small><small>下次检查 ${off||status.paused?'暂停':asDate(status.next_check)}</small>
  ${status.queued?`<small>待处理 ${esc(status.queued)} 批</small>`:''}</div><button class="text-link" id="pauseJob" ${off?'disabled':''}>${icon(status.paused?'play':'pause',14)}${status.paused?'恢复自动检查':'暂停自动检查'}</button></div>
  <div id="progress" class="hint" ${!refreshMessage?'hidden':''}>${esc(refreshMessage)}</div>`;
 let error='',response;
 const snapshot={...query};
 try{response=await api('etf',snapshot,true)}catch(e){error=e.message}
 if(token!==seq||state.page!=='etf')return;
 daily=response?.result;
 disposePlots();
 if(error||!daily?.end){
  $('#main').innerHTML=top+`<div class="panel stack"><h2>尚无可比较的批次</h2><p>${esc(error||'请补采连续两个交易日。')}</p><p>${esc(status.warnings.join('　'))}</p><button class="ghost" id="resetRange">恢复默认区间</button></div>`;
  on('#resetRange',()=>{for(const k of Object.keys(query))delete query[k];query.days=1;query.scope='all';resetGroup();return load()});
  on('#weekly',()=>weekly('机器人',undefined,query.end||status.latest));
  $('#dailyExport').disabled=true;
 }else{
  $('#main').innerHTML=top+`<div class="stack etf-page">
    <div class="grid2">${coverage()}</div>${toolbar()}${stats()}
    ${daily.retrospective||daily.warnings.length||status.warnings.length?`<div class="data-warning">${icon('info',15)}<span>${[...new Set([...status.warnings,...daily.warnings])].map(esc).join(' ')}</span></div>`:''}
    ${workZone()}${validation()}</div>`;
  bindings(snapshot,response.revision);$('#dailyExport').disabled=!daily.ok;
 }
 if(token!==seq||state.page!=='etf')return;
 updaterBindings();
 for(const k of ['#fetchNew','#fetchRange'])$(k).disabled=disabled;
 icons();
 if(!error&&daily?.end)await updateGroup()
}
export async function etfPage(){
 trendCache.clear();
 const target=state.openEtf,visit=state.generation;
 if(target){
   state.openEtf=null;
   for(const k of Object.keys(query))delete query[k];
   Object.assign(query,{end:target.end,days:1,scope:'all'});
   resetGroup();filter.text=target.code
 }
 state.cleanup.push(()=>{trendId++;seq++});
 await load();
 if(!target||visit!==state.generation||state.page!=='etf'||$('#modal').open)return;
 if(daily?.end===target.end&&daily.products.some(p=>p.code===target.code&&p.market===target.market)){
   await detail(target.code,target.market);
 }else toast('名录已变更，请重新选择产品。')
}

async function eventsDialog(params){
 const r=await api('events',params),a=r.summary.all,b=r.trackable.all;
 const states={pending:'待观察',complete:'已完成',missing:'有缺口',overlap:'窗口重叠'};
 const brief=[[r.summary,'按所属日回看'],[r.trackable,'入库后跟踪']].flatMap(([group,label])=>
  Object.entries({all:'合计',increase:'份额增加',decrease:'份额减少'}).map(([key,name])=>{
   const x=group[key];
   return `<tr><td>${label} · ${name}</td><td>${x.count}</td><td>${x.complete}</td><td>${x.overlap}</td><td>${x.pending}</td><td>${x.missing}</td><td><b>${x.included}</b></td><td class="${tone(x.median_pct)}">${pct(x.median_pct)}</td><td>${x.up_pct==null?'—':fmt(x.up_pct,1)+'%'}</td></tr>`
  })).join('');
 modal(`份额事件检验 · ${r.code} ${r.name}`,`<div class="stack">
 <div class="between"><small>${r.start} 至 ${r.end} · 可比日 ${r.available_days} / ${r.days} · 不复权收盘</small>${button('backEtf','回到份额明细','arrow-left','ghost small-btn')}</div>
 <form class="event-controls row" id="eventParams">
 <label>回看交易日<input type="number" min="1" max="250" required name="days" value="${r.days}"></label>
 <label>绝对变动 ≥ %<input type="number" step="any" min=".000001" max="1000000" required name="threshold" value="${r.threshold}"></label>
 <label>后续交易日<input type="number" min="1" max="60" required name="horizon" value="${r.horizon}"></label>
 <button class="primary">重新检验</button></form>
 <div class="${b.included?'hint':'warn'}">事后可纳入 ${a.included} 次。按本机真正拿到相邻两天数据后的时间计算，可纳入 ${b.included} 次。${b.included?'仅描述本机可核对的样本。':'历史补采无法证明当时能看到这条信息。'}</div>
 <div class="table-wrap lab-table"><table><thead><tr><th>观察口径</th><th>候选</th><th>完整</th><th>重叠</th><th>待观察</th><th>缺口</th><th>纳入</th><th>中位数</th><th>上涨占比</th></tr></thead><tbody>${brief}</tbody></table></div>
 <h3>逐日观察 · 已完成的重叠区间只作展示</h3>
 <div class="table-wrap scroll-table"><table><thead><tr><th>份额所属日</th><th>增减 · 万份</th><th>增幅</th><th>事后价格变化</th><th>两端入库</th><th>入库后变化</th></tr></thead><tbody>
 ${r.events.map(x=>`<tr><td><button class="text-link" data-chart-day="${x.day}">${x.day}</button></td><td>${amount(x.delta)}</td><td class="${tone(x.pct)}">${pct(x.pct,4)}</td><td title="${esc(x.reason)}">${pct(x.return_pct)}　${states[x.state]}</td><td>${asDate(x.known_at)}</td><td title="${esc(x.track_reason)}">${pct(x.track_return_pct)}　${states[x.track_state]}</td></tr>`).join('')}
 </tbody></table></div>${!r.events.length?empty('本区间没有达到阈值的可比产品日。'):''}
 <p class="muted-line">${esc(r.method)} 点击日期只回到当日价图，不表示当时可见这条份额数据。</p>
 ${r.warnings.map(x=>`<p class="muted-line">${esc(x)}</p>`).join('')}
 <code class="filepath">.\\stock.cmd etf events ${r.code} --market ${r.market} --end ${r.end} --days ${r.days} --horizon ${r.horizon} --threshold ${r.threshold} --revision ${r.revision}</code></div>`,true);
 on('#backEtf',()=>detail(r.code,r.market));
 on('#eventParams',e=>{
  e.preventDefault();const v=formObj(e.currentTarget);
  return eventsDialog({...params,days:+v.days,threshold:+v.threshold,horizon:+v.horizon,revision:r.revision})
 },'submit');
 $$('#dialogBody [data-chart-day]').forEach(b=>b.onclick=()=>{state.query={symbol:r.symbol,revision:r.revision,asof:b.dataset.chartDay,freeze:b.dataset.chartDay};state.symbol=r.symbol;go('chart')})
}
