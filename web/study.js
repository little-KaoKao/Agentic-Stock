import {$,$$,api,esc,fmt,pct,tone,icon,icons,toast,guard,on,modal,closeModal,state,CASE,go,refreshHome,disposePlots,curves,empty,button,option,metric,formObj,head,link,instrumentOpts,exportResearch,updateJob,symbolInfo} from './lib.js';

let request,test,ledgerTab='timing',basis='assets',generation=0;
const defaults={budget:1000,threshold:8,window:20,reserve:30,fee:0.05,lot:100};
const accounts={fixed:'甲 · 固定定投',timing:'乙 · 回撤加仓'};
const graphs={assets:[['fixed','甲 · 定投'],['timing','乙 · 择时'],['invested','累计投入']],nav:[['fixed_nav','甲 · 组合净值'],['timing_nav','乙 · 组合净值']],cash:[['fixed_cash','甲 · 现金'],['timing_cash','乙 · 现金']],gap:[['gap','乙减甲 · 资产差']]};
function full(id){
 const m=symbolInfo(id),same=id===state.symbol;
 const end=same&&state.query?.asof?state.query.asof:m.last_available||m.last;
 const start=m.kind==='FUND'&&m.first<'2024-01-01'&&end>='2024-01-01'?'2024-01-01':m.first;
 return {symbol:id,start,end,...defaults,...(same&&state.query?.revision?{revision:state.query.revision}:{})}
}
function input(id,label,n,min,max,step='any'){
 return `<label class="field">${label}<input name="${id}" id="exp-${id}" type="number" required value="${n}" min="${min}" max="${max}" step="${step}"></label>`
}
function editor(q){
 const m=symbolInfo(q.symbol);
 return `<form id="strategyForm" class="panel stack experiment-controls">
 <div class="panel-head"><h2>两账户共用条件</h2><button type="button" class="text-link" id="fullStudy">用完整样本</button></div>
 <label class="field">研究标的<select name="symbol" id="exp-symbol">${instrumentOpts(q.symbol,true)}</select></label>
 <div class="grid2 form-grid">
 <label class="field">起始日<input type="date" required id="exp-start" name="start" value="${q.start}" max="${state.home.today}"></label>
 <label class="field">截止日<input type="date" required id="exp-end" name="end" value="${q.end}" max="${state.home.today}"></label>
 ${input('budget','每月入金（元）',q.budget,1,100000000)}
 ${input('fee','每笔费率（%）',q.fee,0,20)}
 </div>
 <div><h3>乙账户 · 回撤触发规则</h3><p class="muted-line">先留一笔现金，回撤达标后按下一可用价格投入。</p></div>
 <div class="grid2 form-grid">
 ${input('threshold','加仓阈值（%）',q.threshold,.01,99.99)}
 ${input('reserve','每月预留（%）',q.reserve,0,100)}
 ${input('window','前高回看（期）',q.window,1,500,1)}
 ${m.adjustment==='raw'?input('lot','交易单位（份）',q.lot,1,100000,1):''}
 </div>
 <button class="primary" type="submit" id="calculate">${icon('play',15)}重新计算</button>
 <div class="hint"><b>${esc(m.basis)}</b>　${m.adjustment==='raw'?'按交易单位取整，使用开盘价。未另计分红与折算。':m.kind==='FUND'?'按有净值的可受理日申购。仅做教学，真实开放日和渠道费率可能不同。':'使用归一化价格，允许碎份额。不能当作可成交账单。'}</div>
 </form>`
}
function testSummary(r){
 const dd=r.timing.max_drawdown_pct-r.fixed.max_drawdown_pct;
 return `<div class="metrics strategy-metrics">
 ${metric('累计投入 · 元',fmt(r.invested),'两边同日等额入金')}
 ${metric('甲 · 期末资产',fmt(r.fixed.assets),'含现金 '+fmt(r.fixed.cash))}
 ${metric('乙 · 期末资产',fmt(r.timing.assets),'含现金 '+fmt(r.timing.cash))}
 ${metric('择时减定投 · 元',fmt(r.delta,2,true),'回撤差 '+fmt(dd,2,true)+' 个百分点',tone(r.delta))}
 </div>`
}
export function accountsTable(r){
 return `<div class="table-wrap"><table><thead><tr><th>方案</th><th>持有市值</th><th>剩余现金</th><th>交易次数</th><th>费用</th><th>投入收益率</th><th>净值最大回撤</th><th>XIRR</th><th>修复日</th></tr></thead>
 <tbody>${Object.entries(accounts).map(([k,name])=>{
 const a=r[k];
 return `<tr><td><b>${name}</b></td><td>${fmt(a.market)}</td><td>${fmt(a.cash)}</td><td>${a.trades}</td><td>${fmt(a.fees)}</td><td class="${tone(a.return_pct)}">${pct(a.return_pct)}</td><td>${fmt(a.max_drawdown_pct)}%</td><td title="${esc(a.xirr_note)}">${pct(a.xirr_pct)}</td><td>${a.recovery_date||'尚未修复'}</td></tr>`
 }).join('')}</tbody></table></div>`
}
function drawTest(){
 curves('#studyGraph',test.curve,graphs[basis],{unit:basis==='nav'?'':' 元'});
 $('#studyBrief').textContent=basis==='nav'?'剔除外部入金影响，从 1 开始，用于比较最大回撤。':basis==='gap'?'高于零时乙的总资产更多。':'包含未投入的现金。滚轮或底部滑块可缩放。';
 $$('#curveBasis button').forEach(b=>b.classList.toggle('active',b.dataset.basis===basis))
}
function ledger(r){
 const a=r[ledgerTab];
 $('#ledgerTitle').textContent=`${a.ledger.length} 笔记录 · ${a.pending.length} 笔待处理`;
 $('#ledger').innerHTML=`<div class="table-wrap scroll-table"><table>
 <thead><tr><th>信号日</th><th>办理日</th><th>动作</th><th>价格</th><th>数量 / 份</th><th>金额 / 元</th><th>费用</th><th>剩余现金</th><th>状态</th><th>查看</th></tr></thead>
 <tbody>${a.ledger.map((b,i)=>`<tr>
 <td>${b.signal_date} · ${esc(b.signal_time)}</td><td>${b.execution_date||'—'} ${esc(b.execution_time)}</td><td>${esc(b.action)}</td><td>${fmt(b.price,4)}</td><td>${fmt(b.quantity,4)}</td><td>${fmt(b.amount)}</td><td>${fmt(b.fee)}</td><td>${fmt(b.cash)}</td><td>${esc(b.status)}</td>
 <td><button class="text-link" data-entry="${i}">依据 ${icon('chevron-right',13)}</button></td></tr>`).join('')}</tbody></table></div>`;
 $$('#ledgerTabs button').forEach(b=>b.classList.toggle('active',b.dataset.ledger===ledgerTab));icons();
}
function trade(row){
 const s=test.signals.find(s=>s.date===row.signal_date&&row.kind==='drop');
 modal(row.action+' · '+row.status,`<div class="stack">
 <div class="success">${esc(row.reason)}</div>
 ${s?`<p>前高 ${s.peak_date} 为 ${fmt(s.peak,4)}，${s.observation_date} 为 ${fmt(s.close,4)}，回撤 ${fmt(s.drawdown_pct)}%。已达到 ${test.params.threshold}% 触发线。</p>`:''}
 <div class="grid2"><div><small>信号形成</small><h3>${row.signal_date} ${esc(row.signal_time)}</h3></div><div><small>实际办理</small><h3>${row.execution_date||'未办理'} ${esc(row.execution_time)}</h3></div></div>
 <div class="metrics">${metric('不含费金额',fmt(row.amount),'手续费 '+fmt(row.fee)+' 元')}${metric('剩余现金',fmt(row.cash),'持有 '+fmt(row.units,4)+' 份')}</div>
 <p class="muted-line">${row.price?'价格 '+fmt(row.price,4)+' 元，成交 '+fmt(row.quantity,4)+' 份。':''}金额按分计，数量按选定模型处理。</p></div>`)
}
function formState(){
 const q=formObj($('#strategyForm'));
 for(const key in defaults)if(key in q)q[key]=Number(q[key]);
 if(q.symbol===request.symbol&&request.revision)q.revision=request.revision;
 return q
}
function bindEditor(){
 on('#strategyForm',e=>{e.preventDefault();return runTest(formState())},'submit');
 on('#strategyForm',()=>{
  generation++;
  for(const sel of ['#testExport','#testSave'])if($(sel))$(sel).disabled=true;
  $('#staleParams').hidden=false;$('#strategyResults').classList.add('stale-results')
 },'input');
 on('#exp-symbol',e=>runTest(full(e.target.value)),'change');
 on('#fullStudy',()=>{const q=formState(),m=symbolInfo(q.symbol);q.start=m.first;q.end=m.last_available||m.last;q.revision=m.revision;return runTest(q)})
}
function saveTest(){
 const p=test.params;
 modal('保存本次实验',`<form id="testName" class="stack">
 <label class="field">归档名称<input name="label" required value="${esc(test.instrument.name)} · ${p.threshold}% 回撤 / ${p.budget} 元" maxlength="120"></label>
 <p class="hint">保存计算输入、规则版本、两条曲线和逐笔账本。可在研究档案勾选两次实验对比。</p>
 <button class="primary">保存到研究档案</button></form>`);
 on('#testName',async e=>{
  e.preventDefault();const form=e.currentTarget;
  await api('save-test',{request,label:form.elements.label.value});
  await refreshHome();closeModal();toast('实验已保存。')
 },'submit')
}

async function runTest(q){
 const i=++generation;
 if(q.start>q.end)throw new Error('起始日不能晚于截止日。');
 const result=await api('strategy',q);
 if(i!==generation||state.page!=='strategy')return;
 test=result;request={...q,...result.params,revision:result.revision};delete request.mode;
 const r=test;
 disposePlots();
 $('#main').innerHTML=head('策略实验','同一只基金、同一天入金、同一笔预算。用现金和持仓合计比较期末结果。',
 button('openWeekdays','定投日对照','calendar-days')+button('testExport','导出实验','download')+button('testSave','保存实验','bookmark-plus','primary'))+
 `<div class="stack" id="strategyResults">
 <div id="staleParams" class="warn between" role="status" hidden>
 <span><b>参数已改，结果尚未更新。</b> 图表和账本仍是上次计算的结果，重算后可保存和导出。</span>
 <button class="ghost small-btn" form="strategyForm" type="submit">立即重算</button></div>${testSummary(r)}
 <div class="experiment-grid">${editor(request)}
 <section class="panel stack exp-chart">
  <div class="between"><h2>${esc(r.instrument.name)} · ${esc(r.instrument.code)}</h2><div class="seg" id="curveBasis">
  ${Object.entries({assets:'总资产',nav:'净值',cash:'现金',gap:'差额'}).map(([k,n])=>`<button data-basis="${k}">${n}</button>`).join('')}</div></div>
  <div class="muted-line">${r.start} 至 ${r.end}　·　${r.days} 个样本日　·　<span id="studyBrief"></span></div>
  <div id="studyGraph"></div><div class="success">${esc(r.summary)}</div>
 </section>
 </div>
 <section class="panel"><div class="panel-head"><h2>收益与风险</h2><small>金额单位为元 · 回撤按剔除入金的组合净值计算</small></div>${accountsTable(r)}</section>
 <section class="panel"><div class="panel-head"><h2>逐笔账本 <small id="ledgerTitle"></small></h2><div class="seg" id="ledgerTabs"><button data-ledger="fixed">固定定投</button><button data-ledger="timing">回撤加仓</button></div></div><div id="ledger"></div></section>
 <section class="panel stack">
 <p class="warn">${r.warnings.map(esc).join(' ')}</p>
 <details><summary>展开成交规则、收益口径与限制 · ${esc(r.version)}</summary>${r.rules.map(x=>`<p>${esc(x)}</p>`).join('')}</details>
 </section></div>`;
 icons();drawTest();ledger(r);bindEditor();
 on('#curveBasis',e=>{const b=e.target.closest('[data-basis]');if(b){basis=b.dataset.basis;drawTest()}});
 on('#ledgerTabs',e=>{const b=e.target.closest('[data-ledger]');if(b){ledgerTab=b.dataset.ledger;ledger(test)}});
 on('#ledger',e=>{const b=e.target.closest('[data-entry]');if(b)trade(test[ledgerTab].ledger[b.dataset.entry])});
 on('#openWeekdays',async()=>{const next=formState();const {weekdayPage}=await import('./weekdays.js');if(state.page==='strategy')return weekdayPage(next,()=>runTest(request),full)});
 on('#testExport',()=>exportResearch('strategy',request));on('#testSave',saveTest)
}
let sourceContext='';
export async function strategyPage(){
 const m=symbolInfo(),id=m&&!['INDEX','TRI'].includes(m.kind)?m.id:CASE;
 const context=state.symbol+'@'+state.query?.asof+'#'+state.query?.revision;
 if(!request||context!==sourceContext){request=full(id);sourceContext=context}
 try{await runTest(request)}catch(e){
  if(state.page!=='strategy')return;
  $('#main').innerHTML=head('策略实验','调整区间，或选择另一只标的。')+`<div class="experiment-grid">${editor({...defaults,...request})}<div class="panel"><div class="warn">${esc(e.message)}</div></div></div>`;
  bindEditor()
 }
}
let divRequest={mode:'tri'};
function product(info){
 const c=info.contract;
 if(!c)return '<p class="hint">此截止日还没有已归档的产品文件版本，未展示之后的产品关系与费率。</p>';
 return `<section class="panel stack">
 <div class="between"><h2>场外产品 · ${esc(c.name)}</h2><button class="text-link" data-symbol="${c.id}">看净值 ${icon('arrow-right',14)}</button></div>
 <div class="product-chain">
 <button data-symbol="${c.id}"><small>场外联接 · A 类</small><b>${esc(c.code)}</b></button>${icon('arrow-right')}
 <button data-symbol="${c.target}"><small>目标 ETF</small><b>${esc(c.target.split('.').at(-1))}</b></button>${icon('arrow-right')}
 <button data-symbol="${c.index}"><small>沪深 300 指数</small><b>${esc(c.index.split('.').at(-1))}</b></button></div>
 <p>${esc(c.scope)} ${esc(c.operation)}</p>
 <details><summary>申购赎回费率与分红记录</summary>
 <p>${esc(c.fees)} ${esc(c.redeem)}　费率取自 ${c.date} 资料概要，历史规则需另核。</p>
 <div class="table-wrap scroll-table"><table><thead><tr><th>登记日</th><th>除息日</th><th>每十份分红 / 元</th><th>发放日</th></tr></thead><tbody>
 ${info.dividends.map(x=>`<tr><td>${x.record}</td><td>${x.date}</td><td>${fmt(x.per_ten,4)}</td><td>${x.paid}</td></tr>`).join('')}</tbody></table></div></details>
 <div class="row">${link(c.url,'联接基金资料概要')}${link(c.etf_url,'目标 ETF 文件')}${link(info.source,'分红来源')}</div></section>`
}
function historyCards(data){
 const series=data.valuations.map(x=>x.history);
 if(!series.some(x=>x.count))return '';
 return `<section class="panel stack"><div class="between"><h2>历史估值参考</h2><small>按各自可见样本计算 · 点击查看分布</small></div>
 <div class="history-references">${series.map(x=>`<button class="value-card" data-history="${x.code}" ${!x.count?'disabled':''}>
 <div class="between"><b>${esc(x.name)}</b>${icon('chevron-right',14)}</div>
 <small>${x.code} · ${x.last||'未覆盖'} · ${x.count} 日</small>
 <div class="between"><strong>${fmt(x.current)}</strong><span>分位 ${x.percentile==null?'—':fmt(x.percentile)+'%'}</span></div>
 <div class="pctl"><b style="width:${x.percentile??0}%"></b></div></button>`).join('')}</div>
 <p class="muted-line">${esc(data.history_note)}</p></section>`
}
function showHistory(data,code){
 const x=data.valuations.find(r=>r.code===code).history;
 const short=x.since_change;
 const dual=short&&x.count!==short.count;
 modal('历史估值参考 · '+x.name,`<div class="stack">
 <div id="historySummary" class="stack"><div class="between"><b>${esc(x.code)} · ${x.first} 至 ${x.last}</b><small>来源字段 peg · 截止日内全部正值样本</small></div>
 <div class="metrics">${metric('末值',fmt(x.current),'有效 '+x.count+' 日，缺失 '+x.missing+' 日')}
 ${metric('样本中位数',fmt(x.median),'按交易日计数')}
 ${metric('末值的样本分位',x.percentile==null?'—':fmt(x.percentile)+'%',x.le==null?'缺末值':x.le+' / '+x.count+' 个有效日不高于末值')}</div>
 ${dual?`<div class="hint"><b>换一个起点，答案会变。</b> 若从 ${short.date} 调样日算起，不高于末值的观察有 <b>${short.le} / ${short.count}</b>，分位为 <b>${fmt(short.percentile)}%</b>。前后成分不同，短样本容易受个别日期影响。${link(short.source,'调样日权重')}</div>`:''}</div>
 <div id="valuationHistory" class="plot-sm"></div><p class="muted-line">${esc(data.history_note)}</p>
 <div class="row">${link('https://www.csindex.com.cn/zh-CN/indices/index-detail/'+code,'中证指数详情')}<span class="small">缩放只改变视野，分位始终按上方区间计算。</span></div>
 <details><summary>查看原始数值与版本</summary><code class="filepath">${esc(x.hash)}</code><div class="table-wrap scroll-table"><table><thead><tr><th>交易日</th><th>peg 参考值</th></tr></thead><tbody>${[...x.rows].reverse().map(row=>`<tr><td>${row.date}</td><td>${fmt(row.value)}</td></tr>`).join('')}</tbody></table></div></details>
 </div>`,true);
 curves('#valuationHistory',x.rows.map(r=>({...r,median:x.median})),[['value','历史参考值'],['median','样本中位数']])
}
function valueCards(data){
 return `<section class="panel stack">
 <div class="between"><h2>估值观察 · 中证指数</h2><select id="valueField" aria-label="估值口径"><option value="pe1">市盈率 1 · 倍</option><option value="pe2">市盈率 2 · 倍</option><option value="yield1">股息率 1 · %</option><option value="yield2">股息率 2 · %</option></select></div>
 <div class="table-wrap"><table><thead><tr><th>价格指数</th><th>末日</th><th>样本</th><th>P/E 1</th><th>P/E 2</th><th>D/P 1</th><th>D/P 2</th><th>最大 P/E 1 单日变动</th><th>资料</th></tr></thead><tbody>
 ${data.valuations.map(x=>{const last=x.rows.at(-1);return `<tr><td>${esc(x.name)} <small>${x.code}</small></td><td>${last?.date||'—'}</td><td>${x.rows.length}</td><td>${fmt(last?.pe1)}</td><td>${fmt(last?.pe2)}</td><td>${fmt(last?.yield1)}</td><td>${fmt(last?.yield2)}</td><td>${x.jump?`<button class="text-link" data-jump="${x.code}">${x.jump.date}　${pct(x.jump.delta)} ${icon('chevron-right',13)}</button>`:'样本不足'}</td><td>${x.url?link(x.url,'XLS'):'—'}</td></tr>`}).join('')}</tbody></table></div>
 <div id="valueGraph" class="plot-sm"></div><p class="hint">${esc(data.warning)} 点击变动日期可对照价格、两种市盈率和定期调样日。</p>
 </section>`
}
function renderValue(data,key='pe1'){
 const series={};
 for(const v of data.valuations){
  for(const row of v.rows){series[row.date]??={date:row.date};series[row.date][v.code]=row[key]}
 }
 const rows=Object.values(series).sort((a,b)=>a.date.localeCompare(b.date));
 if(!rows.length){$('#valueGraph').innerHTML=empty('该截止日没有已归档估值。');return}
 curves('#valueGraph',rows,data.valuations.map(x=>[x.code,x.name]),{zoom:false,unit:key.startsWith('pe')?' 倍':'%'})
}
export async function dividendPage(){
 const params={...divRequest};
 const r=await api('dividend',params),f=r.fundamentals;
 if(state.page!=='dividend')return;
 disposePlots();
 $('#main').innerHTML=head('红利研究','同一天、同一基准，区分跌得少和真正赚钱。全收益包含分红再投资效应。',
 button('classCost','联接 A / C 试算','calculator','tinted')+button('divUpdates','更新资料','refresh-cw')+button('exportDiv','导出研究','download','primary'))+
 `<div class="stack">
 <section class="panel stack"><form class="between" id="divForm">
 <div class="seg" id="divBasis"><button type="button" data-mode="tri" class="${r.mode==='tri'?'active':''}">全收益指数</button><button type="button" data-mode="price" class="${r.mode==='price'?'active':''}">价格指数</button></div>
 <div class="actions"><input type="date" name="start" aria-label="红利比较起始日" value="${params.start||r.start}"><span>至</span><input type="date" name="end" aria-label="红利比较截止日" value="${params.end||r.end}" max="${state.home.today}"><button class="ghost">重算</button><button type="button" class="text-link" id="resetDiv">重置区间</button></div></form>
 <div class="between"><h2>指数表现 <small> · 统一起点为 100</small></h2><small>实际共同样本 ${r.start} 至 ${r.end}　共 ${r.curve.length} 日</small></div>
 <div id="divGraph" class="plot-lg"></div>
 <div class="success">${esc(r.summary)}</div>
 <div class="table-wrap"><table><thead><tr><th>点击指数查看走势</th><th>区间收益率</th><th>最大回撤</th><th>谷底日</th><th>修复天数</th><th>少跌月份</th><th>跌市平均超额</th><th>最差超额</th></tr></thead><tbody>
 ${r.metrics.map((m,i)=>`<tr><td><button data-symbol="${m.series}" class="text-link">${esc(m.name)}</button><small>${m.series.split('.').at(-1)}</small></td><td class="${tone(m.return_pct)}">${pct(m.return_pct)}</td><td>${fmt(m.drawdown_pct)}%</td><td>${m.trough}</td><td>${m.recovery_sessions??'尚未修复'}</td><td>${i?m.defensive+' / '+r.down_months:'基准'}</td><td>${i&&m.average_excess!=null?fmt(m.average_excess,2,true)+' 个百分点':'—'}</td><td>${i&&m.worst_excess!=null?fmt(m.worst_excess,2,true)+' 个百分点':'—'}</td></tr>`).join('')}
 </tbody></table></div>
 <details><summary>展开 ${r.monthly.length} 个完整月份的逐月收益</summary><div class="table-wrap scroll-table"><table><thead><tr><th>月份</th>${r.metrics.map(m=>`<th>${esc(m.name)}</th>`).join('')}</tr></thead><tbody>
 ${[...r.monthly].reverse().map(m=>`<tr><td>${m.month}</td>${r.metrics.map(x=>`<td class="${tone(m[x.code])}">${pct(m[x.code])}</td>`).join('')}</tr>`).join('')}</tbody></table></div></details>
 <p class="muted-line">${r.warnings.map(esc).join(' ')} ${link('https://www.csindex.com.cn/','中证指数')}</p>
 </section>
 ${valueCards(f)}
 ${historyCards(f)}
 ${product(f.fund)}
 </div>`;
 curves('#divGraph',r.curve,r.metrics.map(x=>[x.code,x.name]));renderValue(f);
 $$('[data-jump]').forEach(b=>b.onclick=()=>jumpDetails(f.valuations.find(x=>x.code===b.dataset.jump)));
 $$('[data-history]').forEach(b=>b.onclick=()=>showHistory(f,b.dataset.history));
 on('#valueField',e=>renderValue(f,e.target.value),'change');
 on('#exportDiv',()=>exportResearch('dividend',{...params,start:r.requested_start,end:r.requested_end,revisions:r.revisions,aux_versions:r.aux_versions,price_revisions:r.price_revisions,history_versions:r.history_versions}));
 const change=async next=>{const old=divRequest;divRequest=next;try{await dividendPage()}catch(e){divRequest=old;throw e}};
 on('#divForm',e=>{e.preventDefault();return change({mode:r.mode,...formObj(e.currentTarget)})},'submit');
 on('#divBasis',e=>{const b=e.target.closest('[data-mode]');if(b)return change({...params,mode:b.dataset.mode})});
 on('#resetDiv',()=>change({mode:r.mode}));
 on('#divUpdates',()=>updateResearch());
 $('#divUpdates').disabled=state.home.offline;
 $('#classCost').disabled=r.end<'2026-05-29';
 $('#classCost').title='使用 2026-05-29 已核费率表，可试算此后的共同净值区间';
 on('#classCost',()=>feeTrial({end:r.end}));
 icons()
}
export function updateResearch(){
 modal('选择公开数据源',`<form id="researchUpdate" class="stack"><label class="field">选择要核对的数据<select name="scope"><option value="value">中证指数 · 估值工作表</option><option value="indices">中证指数 · 四组价格和全收益</option><option value="fund">天天基金 · 三类场外净值及 460300 分红</option><option value="all">全部三类</option></select></label><p class="hint">仅经本机代理，保留上次成功批次。公开接口可能限频或暂时不可用。</p><button class="primary">开始更新</button><div id="updateMessage"></div></form>`);
 on('#researchUpdate',async e=>{
  e.preventDefault();const form=e.currentTarget,b=$('button',form),msg=$('#updateMessage');
  b.disabled=true;msg.textContent='正在逐项校验，请稍候…';
  try{
   const r=await updateJob('dividend',formObj(form));msg.innerHTML=r.results.map(x=>`<div class="${x.success?'down':'up'}">${esc(x.id)} · ${esc(x.success?'已核对至 '+x.last:x.error)}</div>`).join('');
   await refreshHome();
   if(state.page==='dividend')await dividendPage()
   else if(state.page==='sources')await (await import('./research.js')).sourcesPage()
  }catch(e){msg.textContent=e.message}finally{b.disabled=false}
 },'submit')
}

async function feeTrial(params){
 const r=await api('feeder',params);
 const c=r.product;
 modal('红利质量联接 · A 类与 C 类',`<div class="stack">
 <div class="product-chain">
 <button data-symbol="${r.sources.A.symbol}"><small>联接 A 类</small><b>016440</b></button>
 <button data-symbol="${r.sources.C.symbol}"><small>联接 C 类</small><b>016441</b></button>${icon('arrow-right')}
 <button data-symbol="${c.target}"><small>目标 ETF</small><b>159758</b></button>${icon('arrow-right')}
 <button data-symbol="${c.index}"><small>中证红利质量</small><b>931468</b></button></div>
 <p class="muted-line">${esc(c.name)}。${esc(c.relationship)}</p>
 <form class="stack" id="feeForm">
 <div class="fee-grid">
 <label class="field">拟申购日<input required type="date" name="start" min="${c.document}" max="${state.home.today}" value="${r.requested_start}"></label>
 <label class="field">拟赎回日<input required type="date" name="end" max="${state.home.today}" value="${r.requested_end}"></label>
 <label class="field">含费金额（元）<input required type="number" min="1" max="100000000" name="amount" step=".01" value="${r.amount}"></label>
 <label class="field">A 类费率折后比例（%）<input required name="discount" type="number" min="0" max="100" step=".01" value="${r.discount}"></label></div>
 <div class="between"><small>全价填 100，一折填 10。仅作费率情景演练。</small><div class="actions"><button class="text-link" type="button" id="oneDiscount">试试一折</button><button class="primary">重新试算</button></div></div>
 </form>
 <div class="success"><b>${esc(r.summary)}</b><br>实际共同区间 ${r.start} 至 ${r.end} · 估算持有 ${r.holding_days} 天</div>
 <div class="table-wrap"><table><thead><tr><th>类别</th><th>申购净值</th><th>申购费</th><th>份额</th><th>赎回净值</th><th>赎回费</th><th>到手金额</th><th>净收益率</th></tr></thead><tbody>
 ${Object.entries(r.results).map(([k,x])=>`<tr><td>${k} 类</td><td>${fmt(x.entry,4)}</td><td>${fmt(x.front_fee)}<small>${x.actual_pct==null?'固定费':fmt(x.actual_pct,3)+'%'}</small></td><td>${fmt(x.shares)}</td><td>${fmt(x.exit,4)}</td><td>${fmt(x.redemption_fee)}<small>${fmt(x.redemption_pct)}%</small></td><td><b>${fmt(x.cash)}</b></td><td class="${tone(x.net_pct)}">${pct(x.net_pct)}</td></tr>`).join('')}</tbody></table></div>
 <div class="between"><h3>申购后持仓市值 · 未扣最后赎回费</h3>${button('saveFee','导出费率试算','download','ghost small-btn')}</div>
 <div id="feeCurve" class="plot-sm"></div>
 <p class="hint">${esc(c.accrual)}</p>
 <details><summary>费率、文件日期与推算假设</summary><p>${esc(c.purchase)} ${esc(c.redemption)}</p>
 ${r.warnings.map(x=>`<p>${esc(x)}</p>`).join('')}</details>
 <div class="row">${link(c.url,'招募说明书 '+c.document)}${link(c.a_url,'A 类概要')}${link(c.c_url,'C 类概要')}${link(c.etf_url,'目标 ETF')}</div></div>`,true);
 curves('#feeCurve',r.curve,[['A','A 类'],['C','C 类']],{unit:' 元',zoom:false});
 on('#feeForm',e=>{e.preventDefault();return feeTrial(formObj(e.currentTarget))},'submit');
 on('#feeForm',()=>{$('#saveFee').disabled=true},'input');
 on('#oneDiscount',()=>{const form=$('#feeForm');form.elements.discount.value=10;form.requestSubmit()});
 on('#saveFee',()=>exportResearch('feeder',{start:r.requested_start,end:r.requested_end,amount:r.amount,discount:r.discount,revisions:r.revisions}))
}

function weightCheck(w){
 if(!w)return '';
 return `<section class="panel stack"><div class="between"><b>两次官方权重表 · 保留 ${w.kept} / ${w.count} 只</b><small>事后核查　${w.before_date} → ${w.date}</small></div>
 <p>后表新出现 <b>${w.added_count} 只</b>，合计占后表 <b>${fmt(w.added_weight_pct,3)}%</b>。退出 ${w.removed_count} 只，合计占前表 ${fmt(w.removed_weight_pct,3)}%。</p>
 <details id="weightChanges"><summary>展开新增与退出清单</summary><div class="table-wrap scroll-table"><table><thead><tr><th>所属表</th><th>代码</th><th>证券</th><th>该表权重</th></tr></thead><tbody>
 ${['added','removed'].map(side=>w[side].map(row=>`<tr><td>${side==='added'?'后表新增':'前表退出'}</td><td>${esc(row.code)}</td><td>${esc(row.name)}</td><td>${fmt(row.weight_pct,3)}%</td></tr>`).join('')).join('')}
 </tbody></table></div></details><p class="muted-line">${esc(w.note)} 抓取于 ${esc(w.fetched.slice(0,10))}。</p>
 <div class="row">${link(w.source_before,'前表 · 官网滚动更新')}${link(w.source_after,'调样日权重表')}${link(w.announcement,'调整公告')}</div></section>`
}
function jumpDetails(x){
 const d=x.diagnostic;
 if(!d)return;
 const b=d.before,a=d.after;
 modal('估值联查 · '+x.name,`<div class="stack">
 <p>选取样本中 P/E 1 变化幅度最大的相邻交易日。股息率用百分点相减，其他变动按相对变化率。</p>
 <div class="table-wrap"><table><thead><tr><th>指标</th><th>${b.date}</th><th>${a.date}</th><th>变化</th></tr></thead><tbody>
 ${[['价格指数',d.price_before,d.price_after,d.price_pct],['P/E 1 · 倍',b.pe1,a.pe1,x.jump.delta],['P/E 2 · 倍',b.pe2,a.pe2,d.pe2_pct],['D/P 1 · %',b.yield1,a.yield1],['D/P 2 · %',b.yield2,a.yield2]].map(([label,u,v,percent])=>`<tr><td>${label}</td><td>${fmt(u)}</td><td>${fmt(v)}</td><td><b>${percent===undefined?(u==null||v==null?'—':fmt(v-u,2,true)+' 个百分点'):pct(percent)}</b></td></tr>`).join('')}</tbody></table></div>
 <p class="hint"><b>${esc(d.context)}</b>${esc(d.uncertainty)}</p>
 ${weightCheck(d.weights)}
 <h3>怎么理解</h3><p>市盈率同时受股价、利润、股本口径和样本构成影响。价格指数的涨跌与市盈率变化可以方向相反。仅凭这两行，不能判断指数变得便宜或昂贵。</p>
 <div class="row">${link(x.url,'估值工作表')}${link(d.method,'调样规则原文')}${link('https://www.csindex.com.cn/zh-CN/indices/index-detail/'+x.code,'指数详情')}</div>
 </div>`,true)
}
