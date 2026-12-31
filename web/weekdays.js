import {$,$$,api,esc,icon,icons,on,head,button,fmt,pct,metric,option,empty,curves,disposePlots,exportResearch,formObj,instrumentOpts,symbolInfo,state,tone} from './lib.js';

const week=['周一','周二','周三','周四','周五'];
let order=0;
function inputs(q){
 const field=(label,key,extra)=>`<label class="field">${label}<input name="${key}" id="wk-${key}" required value="${esc(q[key])}" ${extra}></label>`;
 const date=`type="date" max="${state.home.today}"`,m=symbolInfo(q.symbol);
 return `<form class="panel stack experiment-controls" id="weekdayForm">
 <div class="panel-head"><h2>五组共用条件</h2><button class="text-link" type="button" id="wkFull">用完整样本</button></div>
 <label class="field">研究标的<select name="symbol" id="wk-symbol">${instrumentOpts(q.symbol,true)}</select></label>
 <div class="grid2 form-grid">${field('起始日','start',date)}${field('截止日','end',date)}
 ${field('每周入金（元）','budget','type="number" min=".01" max="100000000" step=".01"')}
 ${field('每笔费率（%）','fee','type="number" min="0" max="100" step="any"')}
 ${field('滚动周数','weeks','type="number" min="4" max="104" step="1"')}
 ${m.adjustment==='raw'?field('交易单位（份）','lot','type="number" min="1" max="1000000" step="1"'):''}
 </div>
 <button class="primary" id="wkRun">${icon('play',15)}重新计算</button>
 <div class="hint"><b>每周一统一入金</b><br>五个计划只改扣款日。休市顺延，期末未花的钱计入总资产。每隔四周换一次起点。</div>
 <small>${esc(m.basis)} · ${m.kind==='FUND'?'按未知净值试算。费率为输入假设，请核对实际渠道。':m.adjustment==='raw'?'开盘按整手计，不足一手留现金。':'教学模拟允许碎份额。'}</small>
 </form>`
}
function plansTable(r){
 return `<section class="panel stack"><div class="between"><h2>周一到周五，结果差多少？</h2><small>按期末总资产排名 · 元</small></div>
 <div class="table-wrap"><table id="weeklyPlans">
 <thead><tr><th>扣款日</th><th>总资产</th><th>较平均</th><th>名次</th><th>现金</th><th>费用</th><th>成交</th><th>顺延成交</th><th>最大回撤</th><th>XIRR</th></tr></thead>
 <tbody>${r.accounts.map((a,i)=>`<tr class="${i===3?'wk-focus':''}"><td><button class="text-link" data-plan="${i}">${a.name} ${icon('chevron-down',13)}</button></td>
 <td><b>${fmt(a.assets)}</b></td><td class="${tone(a.gap)}">${fmt(a.gap,2,true)}</td><td>${a.rank}</td>
 <td>${fmt(a.cash)}</td><td>${fmt(a.fees)}</td><td>${a.trades}</td><td>${a.delayed}</td>
 <td>${fmt(a.max_drawdown_pct)}%</td><td title="${esc(a.xirr_note)}">${pct(a.xirr_pct)}</td></tr>`).join('')}</tbody>
 </table></div><small>点扣款日查看逐笔记录。最大回撤按剔除入金后的组合净值计算。年化收益率使用每周一的实际资金到位日。</small>
 </section>`
}
function periods(rows){
 if(!rows.length)return empty('区间不足或末周缺少价格。可以缩短滚动周数。');
 return `<div class="table-wrap scroll-table"><table><thead><tr><th>起点</th><th>终点</th><th>入金</th>${week.map(d=>`<th>${d}</th>`).join('')}<th>周四排名</th><th>较平均</th></tr></thead>
 <tbody>${rows.map(x=>`<tr><td>${x.start}</td><td title="实际估值 ${x.valued}">${x.end}${x.end!==x.valued?' *':''}</td>
 <td>${fmt(x.invested)}</td>${x.assets.map((v,i)=>`<td class="${i===3?'wk-focus':''}">${x.highest.includes(week[i])?`<b class="wk-best">${fmt(v)}</b>`:fmt(v)}</td>`).join('')}
 <td>${x.thu_rank}</td><td class="${tone(x.thu_gap)}">${fmt(x.thu_gap,2,true)}</td></tr>`).join('')}</tbody></table></div>`
}
function windows(r){
 const x=r.rolling;
 return `<section class="panel stack"><div class="between"><div><h2>换个起点，周四还占优吗？</h2><small>五列均为含现金总资产，粗体为当期最高。每段开始时重新入金。</small></div><div class="seg" id="wkWindows"><button class="active" data-view="rolling">滚动 ${x.weeks} 周</button><button data-view="annual">分年重算</button></div></div>
 <div id="wkPeriodView" class="stack"></div></section>`
}
function windowRows(r,kind){
 const rolling=kind==='rolling',x=r.rolling;
 $$('#wkWindows button').forEach(b=>b.classList.toggle('active',b.dataset.view===kind));
 $('#wkPeriodView').innerHTML=rolling?`${x.count?`<div class="hint">周四比五日平均多的有 <b>${x.positive}</b> 个窗口，少的有 <b>${x.negative}</b> 个。差额中位数 <b>${fmt(x.median_gap,2,true)} 元</b>。${x.weeks>4?'这些窗口有重叠，不能当作独立胜率。':''}</div>`:''}
 ${periods(x.rows)}
 <small>终点取最后一周的周五。带 * 的窗口按该周最后一个可见价格估值。${x.skipped.length?'有 '+x.skipped.length+' 段末周全缺，已跳过。':''}</small>`:
 `${periods(r.annual)}<small>各年从区间内首个周一重新入金，首尾年份可能不完整。不同年份的入金次数可能不同，请横向比较。</small>`;
}
function ledger(r,i=3,only=false){
 const a=r.accounts[i];
 const transactions=a.ledger.filter(t=>!only||(t.kind==='weekly'&&t.signal_date!==t.execution_date));
 $('#wkLedger').innerHTML=`<div class="between"><h2>逐笔核对</h2><div class="row"><label class="muted-line"><input type="checkbox" id="wkLate" ${only?'checked':''}> 仅顺延或未成交</label><div class="seg">${week.map((d,j)=>`<button class="${j===i?'active':''}" data-day="${j}">${d}</button>`).join('')}</div></div></div>
 <div class="muted-line">${a.name}计划 · 成交 ${a.trades} 笔，其中 ${a.delayed} 笔顺延。未成交 ${a.missed} 笔，待成交 ${a.pending.length} 笔，${a.unscheduled} 周未到计划日。</div>
 ${transactions.length?`<div class="table-wrap scroll-table"><table><thead><tr><th>计划日</th><th>办理日</th><th>项目</th><th>预算</th><th>价格</th><th>份额</th><th>净额</th><th>费用</th><th>余款</th><th>状态</th></tr></thead>
 <tbody>${transactions.map(t=>`<tr title="${esc(t.reason)}"><td>${t.signal_date}</td><td>${t.execution_date||'—'}</td><td>${t.action}</td>
 <td>${fmt(t.planned)}</td><td>${fmt(t.price,4)}</td><td>${fmt(t.quantity,4)}</td><td>${fmt(t.amount)}</td><td>${fmt(t.fee)}</td><td>${fmt(t.cash)}</td>
 <td>${t.status==='已成交'&&t.execution_date!==t.signal_date?'顺延成交':esc(t.status)}</td></tr>`).join('')}</tbody></table></div>`:empty('没有符合条件的订单。')}`;
 on('#wkLate',e=>ledger(r,i,e.target.checked),'change');
 $$('#wkLedger button').forEach(b=>b.onclick=()=>ledger(r,+b.dataset.day,only));
}
function graph(r,basis){
 const suffix=basis==='assets'?'':'_gap';
 $$('#wkBasis button').forEach(b=>b.classList.toggle('active',b.dataset.basis===basis));
 curves('#wkGraph',r.curve,r.accounts.map(a=>[a.key+suffix,a.name]),{unit:' 元'});
 $('#wkHint').textContent=suffix?'高于零时，该组总资产高于五个计划的平均值。':'含现金。曲线重叠时，可切换到“较平均”比较差异。'
}
export async function weekdayPage(initial,back,standard){
 async function show(q){
  const generation=++order;
  const title=head('定投日对照','先固定每周的入金时间和金额，再分别试试周一到周五。',button('wkBack','回撤加仓实验','arrow-left')+button('wkExport','导出对照','download','primary'));
  let r,error;
  try{r=await api('weekdays',q)}catch(e){error=e.message}
  if(generation!==order||state.page!=='strategy'||state.generation!==page)return;
  disposePlots();
  const form=inputs(q);
  const main=$('#main');
  if(!r)main.innerHTML=title+`<div class="experiment-grid">${form}<div class="panel"><p class="warn">${esc(error)}</p></div></div>`;
  else{
   q.revision=r.revision;
   const x=r.rolling;
   main.innerHTML=title+`<div class="stack">
   <div class="metrics strategy-metrics">
   ${metric('各组入金 · 元',fmt(r.invested),'每周 '+fmt(q.budget)+' × '+r.weeks+' 周')}
   ${metric('最高与最低相差 · 元',fmt(r.spread),'五组均计入剩余现金')}
   ${metric('周四较平均 · 元',fmt(r.thu_gap,2,true),'全期排名 '+r.thu_rank+' / 5',tone(r.thu_gap))}
   ${metric('周四单独最高',x.count?x.sole_top+' / '+x.count:'—',x.weeks+' 周窗口 · 并列最高 '+x.shared_top+' 次')}
   </div><div class="experiment-grid">${form}<section class="panel stack exp-chart">
   <div class="between"><h2>${esc(r.instrument.name)} · ${esc(r.instrument.code)}</h2><div class="seg" id="wkBasis"><button data-basis="gap">较平均</button><button data-basis="assets">总资产</button></div></div>
   <small>${r.start} 至 ${r.end} · 元　<span id="wkHint"></span></small><div id="wkGraph"></div><div id="wkSummary" class="success">${esc(r.summary)}</div>
   </section></div>${plansTable(r)}${windows(r)}
   <section class="panel stack" id="wkLedger"></section>
   <section class="panel stack"><div class="warn">${r.warnings.map(esc).join(' ')}</div>
   <details><summary>展开成交规则与统计口径 · ${esc(r.version)}</summary>${r.rules.map(x=>`<p>${esc(x)}</p>`).join('')}</details></section></div>`;
   graph(r,'gap');ledger(r);windowRows(r,'rolling');
   on('#wkBasis',e=>{const b=e.target.closest('button');if(b)graph(r,b.dataset.basis)});
   on('#wkWindows',e=>{const b=e.target.closest('button');if(b)windowRows(r,b.dataset.view)});
   on('#weeklyPlans',e=>{const b=e.target.closest('[data-plan]');if(b){ledger(r,+b.dataset.plan);$('#wkLedger').scrollIntoView({block:'center'})}});
   on('#wkExport',()=>exportResearch('weekdays',q));
  }
  icons();$('#wkExport').disabled=!r;
  const params=()=>{
   const next=formObj($('#weekdayForm'));
   for(const k of ['lot','budget','fee','weeks'])if(k in next)next[k]=Number(next[k]);
   if(next.symbol===q.symbol&&q.revision)next.revision=q.revision;
   return next
  };
  on('#wkBack',()=>{order++;return back()});
  on('#weekdayForm',()=>{order++;$('#wkExport').disabled=true;$('#wkRun').textContent='应用参数并重算'},'input');
  on('#weekdayForm',e=>{e.preventDefault();return show(params())},'submit');
  on('#wkFull',()=>{const next=params(),m=symbolInfo(next.symbol);return show({...next,start:m.first,end:m.last_available||m.last,revision:m.revision})});
  on('#wk-symbol',e=>{const next=params(),m=standard(e.target.value);return show({symbol:m.symbol,start:m.start,end:m.end,revision:m.revision,budget:next.budget||500,fee:next.fee??0.05,weeks:next.weeks||26,lot:100})},'change');
 }
 const page=state.generation;
 const {symbol,start,end,revision,fee,lot}=initial;
 await show({symbol,start,end,revision,budget:500,fee:fee??0.05,lot:lot??100,weeks:26});
}
