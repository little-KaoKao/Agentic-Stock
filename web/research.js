import {$,$$,api,esc,fmt,pct,tone,icon,icons,toast,guard,on,modal,closeModal,state,CASE,go,refreshHome,plot,curves,empty,button,option,metric,head,link,exportResearch,updateJob,symbolInfo,noteRow,reportActions,asDate,formObj} from './lib.js';
import {accountsTable,updateResearch} from './study.js';
import {chooseSymbol,resetPractice,replaySnapshot,manualCards} from './chart.js';

const topicNames={chart:'读图复盘',strategy:'同预算实验',weekdays:'定投日对照',etf:'每日份额',detail:'单只 ETF 复核',dividend:'红利观察',feeder:'联接份额对照'};
const flags={decision:'判断',experiment:'实验',review:'复查',opinion:'意见'};
function frozenQuery(r){
 return {symbol:r.instrument.id,revision:r.revision,period:r.period,view:r.view,asof:r.asof,freeze:r.freeze||r.asof,drawings:r.drawings,...r.params}
}
function reportRow(r){
 return `<div class="report-row"><div class="report-icon">${icon(({chart:'chart-candlestick',strategy:'chart-no-axes-combined',etf:'layers-3',dividend:'sprout'})[r.kind]||'file-text',20)}</div>
  <div class="report-body"><b>${esc(r.label)}</b><small>${asDate(r.stamp)}　·　${topicNames[r.kind]||'本地研究'}　·　${esc(r.path)}</small></div>
  ${reportActions(r)}</div>`
}
export async function openRecord(uid){
 const n=await api('note',{uid}),r=n.result;
 const title=`${flags[n.kind]} · ${n.label}`;
 const top=`<div class="muted-line">${esc(n.symbol)} · 观察日 ${n.day} · 归档 ${asDate(n.stamp)}<br>记录 ID　${esc(uid)}</div>`;
 // In a blind exercise, even the title of a later note can disclose the answer.
 const linked=state.page==='chart'?[]:state.home.notes.filter(x=>x.parent===uid);
 if(n.kind==='experiment'){
  modal(title,`<div class="stack">${top}
   <p>${r.start} 至 ${r.end}　·　每月 ${fmt(r.params.budget)} 元，前高 ${r.params.window} 期，加仓阈值 ${r.params.threshold}%，预留 ${r.params.reserve}%，费率 ${r.params.fee}%。</p>
   <div id="savedGraph" class="plot-sm"></div>${accountsTable(r)}<p class="hint">${esc(r.summary)}</p>
   <details><summary>查看归档的交易与参数</summary><pre>${esc(JSON.stringify({params:r.params,fixed:r.fixed.ledger,timing:r.timing.ledger},null,2))}</pre></details>
   ${button('exportSaved','导出归档实验','download','primary')}${linked.map(noteRow).join('')}</div>`,true);
  curves('#savedGraph',r.curve,[['fixed','固定定投'],['timing','回撤加仓']],{unit:' 元'});
  on('#exportSaved',()=>exportResearch('archived',{uid}));
  return
 }
 if(n.kind==='opinion'||n.kind==='review'){
  modal(title,`<div class="stack">${top}${n.kind==='review'?`<p>当时预期　${esc(n.expected)}</p><p>实际　${esc(n.observation)}</p><p>价格变化　${pct(n.change_pct)}</p>${probabilityReview(n)}${manualReview(n)}<div class="success">下次观察　${esc(n.next_step)}</div>`:`<p>${esc(n.body)}</p>`}
   <button class="text-link" data-note="${n.parent}">回到原记录</button></div>`);
  return
 }
 modal(title,`<div class="stack">${top}
 <div class="grid2"><div><h3>当时依据</h3><p class="long-text">${esc(n.reason)}</p></div><div><h3>反证或失效条件</h3><p class="long-text">${esc(n.counter)}</p></div></div>
 ${n.up_probability?`<div class="hint">当时填写的上涨概率为 <b>${n.up_probability}%</b>，比较基准是 ${r.actual} 的 ${fmt(r.bars.at(-1).close,4)}。持平算未涨。</div>`:''}
 <div class="between"><small>复查日 ${n.due}　·　规则 ${esc(r.version)}　·　序列版本 ${r.revision}</small><div class="actions">${button('openFrozen','从此日回放','history')}${button('exportNote','仅导出市场图','download')}</div></div>
 <div class="review-box" id="reviewArea"><div class="between"><div><h3>对照预期和实际</h3><p class="muted-line">主动揭晓后，按复查日或之后首条可见记录比较。</p></div><button class="primary" id="revealReview" ${n.due>state.home.today?'disabled':''}>${icon('eye')}揭晓复查结果</button></div></div>
 ${linked.length?`<div><h3>已追加记录</h3>${linked.map(noteRow).join('')}</div>`:''}
 <h3>保存时的原图</h3><a href="/figures/${uid}" target="_blank" rel="noopener"><img alt="${esc(n.label)}的原始标注图" src="/figures/${uid}"></a>
 </div>`,true);
 on('#openFrozen',()=>replaySnapshot(frozenQuery(r)));
 on('#exportNote',()=>exportResearch('archived',{uid}));
 on('#revealReview',async()=>{
  const d=await api('review',{uid,asof:state.home.today});
  $('#reviewArea').innerHTML=`<form class="stack" id="reviewForm"><h3>实际复查日 ${d.actual}　·　<span class="${tone(d.change_pct)}">${pct(d.change_pct)}</span></h3>
  <p>从 ${fmt(d.initial,4)} 至 ${fmt(d.close,4)}。${esc(d.observation)} ${d.original_revision!==d.revision?'后续行情来自更新版本。':''}</p>
  ${probabilityReview(d)}${manualReview(d)}
  <label class="field">预期哪里偏了？下次要看什么？<textarea required name="next_step" maxlength="2000"></textarea></label>
  <button class="primary">保存复查，不改原判断</button></form>`;
  on('#reviewForm',async e=>{
   e.preventDefault();const b=$('button',e.currentTarget);b.disabled=true;
   try{
    await api('review',{uid,asof:state.home.today,next_step:e.currentTarget.elements.next_step.value});
    await refreshHome();closeModal();toast('复查记录已追加。');
    if(state.page==='records')await recordsPage()
   }finally{b.disabled=false}
  },'submit')
 })
}
function manualReview(d){
 if(!d.manual_checks?.length)return '';
 return `<details id="reviewDrawings"><summary>核对当时的 ${d.manual_checks.length} 处手绘 · 截至复查日</summary>
 <div class="stack"><p class="muted-line">两种假设分别核对，请以原判断写下的方向为准。</p>
 ${manualCards(d.manual_checks,'support')}${manualCards(d.manual_checks,'resistance')}</div></details>`
}
async function compareRecords(ids){
 const [a,b]=await Promise.all(ids.map(uid=>api('note',{uid})));
 const same=a.symbol===b.symbol&&a.result.start===b.result.start&&a.result.end===b.result.end&&a.result.invested===b.result.invested&&a.result.revision===b.result.revision;
 modal('两次归档实验',`<div class="stack"><div class="${same?'success':'warn'}">${same?'同一标的、版本、实际区间和预算。还需核对费用及其他参数。':'标的、版本、预算或时间范围有差异。只能并列查看，不能单独归因于策略。'}</div>
 <div class="table-wrap"><table><thead><tr><th>比较项</th><th>${esc(a.label)}</th><th>${esc(b.label)}</th></tr></thead><tbody>
 ${[['标的',r=>r.instrument.id],['区间',r=>r.start+' 至 '+r.end],['入金',r=>fmt(r.invested)],['每月预算',r=>fmt(r.params.budget)],['预留比例',r=>r.params.reserve+'%'],['回看期数',r=>r.params.window],['回撤阈值',r=>r.params.threshold+'%'],['费用率',r=>r.params.fee+'%'],['定投总资产',r=>fmt(r.fixed.assets)],['择时总资产',r=>fmt(r.timing.assets)],['择时减定投',r=>fmt(r.delta,2,true)],['择时净值回撤',r=>fmt(r.timing.max_drawdown_pct)+'%'],['择时交易次数',r=>r.timing.trades],['择时现金',r=>fmt(r.timing.cash)]].map(([k,f])=>`<tr><td>${k}</td><td>${esc(f(a.result))}</td><td>${esc(f(b.result))}</td></tr>`).join('')}</tbody></table></div>
 ${same?'<div id="pairGraph" class="plot-sm"></div>':''}</div>`,true);
 if(same)curves('#pairGraph',a.result.curve.map((x,i)=>({...x,b:b.result.curve[i].timing})),[['timing','第一次择时'],['b','第二次择时']],{unit:' 元'})
}
function probabilityReview(d){
 if(!d.up_probability)return '';
 return `<div class="hint">当时填了 <b>${d.up_probability}%</b> 的上涨概率，复查值${d.above?'高于':'没有高于'}当时的值。<br>
  本次概率误差平方　(${fmt(d.up_probability/100)} − ${d.above?1:0})² = <b>${fmt(d.brier)}</b>。只看一次不能评价判断能力。</div>`
}
function calibrationGroup(g){
 const sections=g.bins.map(b=>`<div class="prediction-bin">
 <strong>${b.probability}%</strong>
 <svg viewBox="0 0 200 14" preserveAspectRatio="none" aria-hidden="true">
  <rect width="200" height="14" rx="3" fill="#e6edef"></rect>
  <rect width="${b.observed_pct*2}" height="14" rx="3" fill="#188677"></rect>
  <path d="M${b.probability*2} 0v14" stroke="#b25107" stroke-width="2.5"></path>
 </svg>
 <span>${b.above} / ${b.reviewed}　<b>${fmt(b.observed_pct,1)}%</b></span></div>`).join('');
 return `<section class="cal-group">
  <div class="between"><h3>${esc(g.label)}</h3><small>已复查 ${g.reviewed} / ${g.registered}　·　待复查 ${g.pending}　·　已到期未复查 ${g.due}</small></div>
  ${g.reviewed?`<div class="metrics">${metric('平均预估',fmt(g.predicted_pct,1)+'%','上涨概率')}${metric('实际上涨',fmt(g.observed_pct,1)+'%',g.above+' 次 / '+g.reviewed+' 次')}${metric('布里尔分数',fmt(g.brier,4),'越接近 0 越好')}</div>
  <div class="prediction-bin"><small>预估</small><small>橙线为预估，条长为实际</small><small>上涨次数 / 已复查</small></div>
  ${sections}${g.reviewed<20?'<small>已复查样本较少，先逐条找原因，避免根据几次结果调整规则。</small>':''}`:
  '<p class="muted-line">还没有已保存的复查。揭晓后写下次观察的要点并保存，这里才会计分。</p>'}
 </section>`
}
async function showCalibration(){
 const s=await api('calibration');
 if(state.page!=='records')return;
 const symbols=[...new Set(state.home.notes.filter(n=>n.kind==='decision').map(n=>n.symbol))].sort();
 modal('判断统计 · 我说七成把握时，后来涨了几次？',`<div class="stack">
 <div class="between"><span>只读本机保存的复查，不会自动揭晓行情。</span>
 ${symbols.length>1?`<select id="calSymbol" class="compact" aria-label="按判断标的筛选"><option value="">全部标的</option>${symbols.map(v=>option(v,v)).join('')}</select>`:''}</div>
 <div id="calibrationView" class="stack" aria-live="polite"></div>
 <div class="hint">${esc(s.metric)}<br>例如填 70%，复查上涨，这次是 0.09。若未涨则是 0.49。比较时应使用相同的一批样本。</div>
 <details><summary>哪些判断会计入，如何看待误差？</summary><p>${esc(s.rule)}${esc(s.group_rule)}</p><p>${esc(s.limits)}</p></details></div>`,true);
 const root=$('#calibrationView');
 function render(d){
  root.innerHTML=`<p class="muted-line">有效概率记录 ${d.registered}　·　已复查 ${d.reviewed}　·　仅有文字 ${d.unscored}　·　同一观察重复填写 ${d.duplicates}</p>`+
    ([d.prior,d.practice].filter(x=>x.registered).map(calibrationGroup).join('')||
     empty('在图表页点“记录判断”，可选填上涨概率。没有填写的文字判断仍可正常复查。'))+
    (d.registered?'<small>复查日当天或之后保存的归为历史练习。区间可能重叠，未复查样本可能影响结论。统计不代表实际收益。</small>':'')
 }
 render(s);
 on('#calSymbol',async e=>{
  const el=e.currentTarget,v=el.value;
  const next=v?await api('calibration',{symbol:v}):s;
  if(root.isConnected&&el.value===v)render(next)
 },'change')
}
export async function recordsPage(){
 await refreshHome();if(state.page!=='records')return;
 const h=state.home;
 const decisions=h.notes.filter(n=>n.kind==='decision'),pending=decisions.filter(n=>!n.reviewed),
 tests=h.notes.filter(x=>x.kind==='experiment');
 $('#main').innerHTML=head('研究档案','保留最初的判断、原图和反证。复查与外部意见均为追加记录。',
 button('openCalibration','判断统计','chart-no-axes-combined')+button('returnChart','继续读图','chart-candlestick','primary'))+
 `<div class="stack">
 <div class="metrics">${metric('历史判断',decisions.length,'含当时图表快照')}${metric('待复查',pending.length,`其中 ${pending.filter(x=>x.due<=h.today).length} 条已到期`)}
 ${metric('策略实验',tests.length,'勾选两条可比较')}${metric('图文研究包',`<span id="reportCount">${h.reports.length}</span>`,'可独立打开')}</div>
 ${h.recent?.length?`<section class="panel recent-work"><div class="panel-head"><h2>继续研究</h2><button class="text-link" data-go="sources">关注与数据日期 ${icon('arrow-right',14)}</button></div>
 <div class="recents">${h.recent.map(x=>`<button data-reopen="${esc(x.symbol)}"><b>${esc(symbolInfo(x.symbol)?.name||x.symbol)}</b><small>${esc(x.day)} · ${x.period==='week'?'周':'日'}线 · ${x.count} 处手绘</small>
 <small>${esc(x.symbol)}</small></button>`).join('')}</div></section>`:''}
 <section class="panel">
 <div class="panel-head"><h2>研究记录</h2><div class="actions"><select id="recordType" class="compact" aria-label="按类型筛选"><option value="">全部记录</option><option value="pending">待复查</option>${Object.entries(flags).map(([k,v])=>option(k,v)).join('')}</select>
 <button class="ghost small-btn" id="pair" disabled>${icon('columns-2',14)}对比实验 <span id="pairCount">0 / 2</span></button></div></div>
 <div id="notes"></div></section>
 <section class="panel"><div class="panel-head"><h2>已导出的研究包</h2><div class="inline-search">${icon('search',15)}<input type="search" id="findReport" placeholder="按标的、类型或日期检索"></div></div><div id="reports"></div>
 <p class="muted-line">报告仅含本次市场研究及图表标注。个人流水、判断文字和整份学习资料均不包含在内。</p></section></div>`;
 function list(){
  const type=$('#recordType').value;
  const rows=(type==='pending'?pending:h.notes.filter(n=>!type||n.kind===type));
  $('#notes').innerHTML=rows.map(n=>`<div class="note-entry">${n.kind==='experiment'?`<input type="checkbox" data-compare="${n.id}" aria-label="勾选 ${esc(n.label)}">`:''}${noteRow(n)}</div>`).join('')||
   empty('还没有这类记录。从图表页保存一次带反证的判断，或在策略实验中保存运行结果。');
  count();icons()
 }
 function count(){
  const checks=$$('[data-compare]:checked');$('#pairCount').textContent=checks.length+' / 2';$('#pair').disabled=checks.length!==2;
  $$('[data-compare]').forEach(x=>x.disabled=!x.checked&&checks.length>=2)
 }
 function show(){
  const term=$('#findReport').value.toLowerCase().trim(),groups=new Map();
  $('#reportCount').textContent=state.home.reports.length;
  for(const item of state.home.reports){
    if(![item.label,item.path,item.stamp,topicNames[item.kind]].some(x=>x?.toLowerCase().includes(term)))continue;
    const key=item.kind+' '+item.label;
    if(!groups.has(key))groups.set(key,[]);
    groups.get(key).push(item)
  }
  $('#reports').innerHTML=[...groups.values()].map(([first,...same])=>`<div class="report-set">${reportRow(first)}
    ${same.length?`<details class="older-reports"><summary>更早导出的同标题报告 · ${same.length} 份</summary>
    <p class="muted-line">各份研究的参数和数据版本可能不同，保留各自生成时的结果。</p>${same.map(reportRow).join('')}</details>`:''}</div>`).join('')||empty('尚无匹配报告。');icons()
 }
 on('.recents',e=>{const b=e.target.closest('[data-reopen]');if(b)return chooseSymbol(b.dataset.reopen,null,true)});
 on('#notes',count,'change');on('#pair',()=>compareRecords($$('[data-compare]:checked').map(x=>x.dataset.compare)));
 on('#openCalibration',showCalibration);
 on('#reports',show,'bundles-changed');on('#recordType',list,'change');on('#findReport',show,'input');on('#returnChart',()=>go('chart'));list();show()
}
let lessonQ='',selected,lessonRun=0;
function highlight(s,word){
 const idx=s.toLowerCase().indexOf(word.toLowerCase());
 if(idx===-1||!word)return esc(s);
 return esc(s.slice(0,idx))+'<mark>'+esc(s.slice(idx,idx+word.length))+'</mark>'+esc(s.slice(idx+word.length))
}
async function lessonResults(course){
 const n=++lessonRun;const q=lessonQ.trim(),res=await api('lesson',{q,course});
 if(n!==lessonRun||state.page!=='learning')return;
 const a=res.active;selected=a?.id;
 $('#lessonCount').textContent=q?`${res.courses.length} 个条目 · ${res.matches} 段匹配`:`全部 ${res.total} 个条目`;
 $('#courseList').innerHTML=res.courses.map(c=>`<button class="course ${c.id===selected?'active':''}" data-course="${c.id}"><span>${esc(c.title)}</span><small>${esc(c.duration)}${q?' · '+c.count+' 段':''}</small></button>`).join('')||empty('没有检索到内容。可换用更短的关键词。');
 const pane=$('#player');
 if(!a){pane.innerHTML=empty('选一集开始，检索结果来自本机识别稿。');return}
 pane.innerHTML=`<div class="between"><small>${esc(a.author)} · ${esc(a.duration)}</small>${link(a.url,'原始视频')}</div>
 <h2>${esc(a.title)}</h2>
 <div class="row audio-line"><audio id="audio" controls preload="metadata" src="/audio/${a.id}"></audio><select aria-label="播放速度" id="speed" class="compact">${[1,1.25,1.5,1.75,2].map(x=>option(x,x+' 倍',1)).join('')}</select></div>
 ${a.id===34?`<div class="row" id="moments">${[[65,'识别均线'],[325,'支撑区域'],[950,'布林带参数'],[1120,'机器人 ETF'],[1178,'周线']].map(([t,label])=>`<button class="chip" data-time="${t}">${label}</button>`).join('')}</div>`:''}
 <div class="between"><small>点击下方一段文字，从对应时刻回听。识别内容可能有误。</small><button id="showAllLines" class="text-link" ${!q?'hidden':''}>查看前后文</button></div>
 <div id="lines"></div>`;
 const audio=$('#audio');
 function transcript(all=false){
  $('#lines').innerHTML=a.lines.map(([t,stamp,text],i)=>all||!q||a.hits.includes(i)||!a.hits.length?`<button class="audio-row" data-time="${t}"><b>${esc(stamp)}</b><span>${highlight(text,q)}</span></button>`:'').join('');
 }
 transcript();
 const play=async t=>{audio.currentTime=+t;audio.playbackRate=+$('#speed').value;await audio.play();sync()};
 pane.onclick=guard(e=>{const b=e.target.closest('[data-time]');if(b)return play(b.dataset.time)});
 function sync(){
  const current=a.lines.findLast(row=>row[0]<=audio.currentTime);
  $$('#lines button').forEach(b=>b.classList.toggle('playing',+b.dataset.time===current?.[0]))
 }
 audio.ontimeupdate=sync;audio.onerror=()=>toast('原音加载失败，请检查本机素材。','error');
 on('#speed',e=>audio.playbackRate=+e.target.value,'change');
 on('#showAllLines',e=>{transcript(true);sync();e.currentTarget.hidden=true;$('#lines .playing')?.scrollIntoView({block:'nearest'})});
 icons()
}
export async function learningPage(){
 if(state.learnTopic==='画线'){lessonQ='';selected=34;state.learnTopic=null}
 $('#main').innerHTML=head('学习资料','复用本机音频与时间索引。原文和视频仅供个人学习，重要数字请回听核对。',button('returnLesson','回到图表','chart-candlestick'))+
 `<div class="learning-grid">
 <aside class="panel stack course-list"><label class="search-field">${icon('search')}<input id="lessonQ" aria-label="搜索课程" type="search" value="${esc(lessonQ)}" placeholder="全文检索，例如固定市值"></label>
 <div class="row" id="quickLesson">${['固定市值','最大回撤','画线','场外基金'].map(x=>`<button class="chip" data-topic="${x}">${x}</button>`).join('')}</div>
 <small id="lessonCount"></small><div id="courseList"></div></aside><section class="panel stack" id="player"></section></div>`;
 let timer;
 on('#lessonQ',e=>{lessonQ=e.target.value;clearTimeout(timer);timer=setTimeout(guard(()=>lessonResults()),180)},'input');
 on('#courseList',e=>{const b=e.target.closest('[data-course]');if(b)return lessonResults(+b.dataset.course)});
 on('#quickLesson',e=>{const b=e.target.closest('[data-topic]');if(!b)return;
  const chart=b.dataset.topic==='画线';lessonQ=chart?'':b.dataset.topic;$('#lessonQ').value=lessonQ;return lessonResults(chart?34:undefined)
 });
 state.cleanup.push(()=>{clearTimeout(timer);$('#audio')?.pause()});
 on('#returnLesson',()=>go('chart'));await lessonResults(selected);
}

let sourceQ='',sourceType='';
async function refreshSymbol(uid,b){
 const old=b.innerHTML;b.disabled=true;b.textContent='核对中…';
 const f=$('#newMessage');
 try{
  const r=await updateJob('quote',{symbol:uid});
  if(state.page!=='sources')return;
  toast(`核对至 ${r.last}，新增 ${r.added} 条，修订 ${r.revised} 条。`);
  if(f)closeModal();
  sourceQ=uid;sourceType='';await sourcesPage()
 }catch(e){
  if(f){f.className='warn';f.textContent=e.message+' 本地已验证数据仍可使用。'}
  else{toast(e.message+' 已保留之前的快照。','error');if(state.page==='sources')await sourcesPage()}
 }finally{b.disabled=false;b.innerHTML=old;icons()}
}
function newSource(){
 modal('添加在线标的',`<form id="newSeries" class="stack">
 <div class="grid2"><label class="field">品种<select name="market"><option value="SH">沪市 ETF</option><option value="SZ">深市 ETF</option><option value="OF">场外基金</option></select></label>
 <label class="field">六位产品代码<input name="code" autocomplete="off" required maxlength="6" pattern="[0-9]{6}" placeholder="510300"></label></div>
 <label class="field" hidden id="newShare">份额类别<input name="share" maxlength="8" value="A" pattern="[a-zA-Z0-9]{1,8}"></label>
 <p class="hint">ETF 读取腾讯证券的不复权日线，场外基金读取天天基金单位净值。请核对市场、份额和返回的产品名。接口可能限频，不会在代理失败后尝试直连。</p>
 <div id="newMessage"></div><button class="primary">检查并加入本地数据</button></form>`);
 on('#newSeries select',e=>{const v=e.target.value;$('#newShare').hidden=v!=='OF';$('#newSeries [name="code"]').placeholder=v==='OF'?'460300':v==='SH'?'510300':'159770'},'change');
 on('#newSeries',e=>{
  e.preventDefault();const f=e.currentTarget,{market,code,share}=formObj(f);
  return refreshSymbol(market==='OF'?`OF.FUND.${code}.${(share||'A').toUpperCase()}`:`${market}.ETF.${code}`,$('button',f))
 },'submit')
}
function sourceInfo(uid){
 const s=symbolInfo(uid);
 modal(s.name,`<div class="stack">
 <div><h3>${esc(s.id)}　·　版本 ${s.revision}</h3><p>${s.first} 至 ${s.last}　·　${s.count} 条</p></div>
 <div class="grid2"><div>来源　${link(s.url,s.provider)}</div><div>口径　${esc(s.basis)} · ${esc(s.unit)}</div></div>
 <p class="hint">${esc(s.disclosure)} ${esc(s.note)}</p>
 <p>版本创建　${asDate(s.created)}<br>最近成功　${s.last_success?asDate(s.last_success):'本地输入'}<br>最近结果　${esc(s.refresh_status||'无需在线更新')}</p>
 ${s.raw_hash?`<details><summary>该版本首次保存时的原始响应 SHA-256</summary><code class="filepath">${esc(s.raw_hash)}</code></details>`:''}
 <div class="actions"><button class="primary" data-symbol="${esc(uid)}">打开图表</button>${s.id===CASE?button('fromSourceLesson','重置练习','history'):''}</div>
 </div>`);on('#fromSourceLesson',resetPractice)
}
export async function sourcesPage(){
 await refreshHome();if(state.page!=='sources')return;
 const h=state.home,s=h.shares,updated=h.symbols.filter(q=>q.source!=='sample'&&q.source!=='csv').map(q=>q.last).sort().at(-1);
 const kinds={ETF:'场内 ETF',FUND:'场外基金',INDEX:'价格指数',TRI:'全收益指数'};
 $('#main').innerHTML=head('数据中心','按市场、类别、代码和份额区分。日期取自各自最后一条已保存数据。',button('doImport','导入 CSV','upload')+button('addSymbol','添加在线标的','plus','primary'))+
 `<div class="stack">${h.offline?'<div class="warn">当前为离线模式。仍可读历史、导入文件和导出研究。</div>':''}
 <div class="metrics">
 ${metric('本地序列',h.symbols.length,`关注 ${h.watch.length} 条`)}
 ${metric('行情与净值中最新日期',updated||'—','每一份数据请查下表')}
 ${metric('两市份额',s.latest||'—',s.paused?'检查已暂停':h.offline?'离线保留':'在运行期间检查')}
 ${metric('研究方式','本机计算','离线图表 · 无需模型')}</div>
 <section class="panel">
 <div class="panel-head"><h2>标的与版本</h2><div class="actions">
 <label class="inline-search">${icon('search',15)}<input id="sourceQ" type="search" placeholder="代码、名称或数据源" value="${esc(sourceQ)}"></label>
 <select class="compact" id="sourceType" aria-label="序列类型">${Object.entries({'':'所有类型',watch:'我的关注',...kinds,csv:'本地导入'}).map(([k,v])=>option(k,v,sourceType)).join('')}</select></div></div>
 <div class="table-wrap sources-table"><table><thead><tr><th>关注</th><th>名称 · 身份</th><th>数据源</th><th>起始日</th><th>截至日</th><th>条数</th><th>最近成功核对</th><th>操作</th></tr></thead><tbody id="seriesRows"></tbody></table></div>
 <p class="muted-line">点击名称查看图表。来源详情包含口径、更新时间与最近结果。更新后可在图表切到最新，已归档的判断仍保留原版本。</p></section>
 <div class="grid2">
 <section class="panel stack"><h2>集中更新</h2><p>交易所逐只份额独立入库，可按日期补采。中证指数与估值、联接基金分红可选择数据源分别检查。</p>
 <div class="actions"><button data-go="etf" class="ghost">${icon('layers-3')}份额更新与补采</button>${button('researchRefresh','指数、估值与分红','refresh-cw')}</div></section>
 <section class="panel stack"><h2>本地交接</h2><p>在项目目录运行以下命令可列出相同序列。通过「研究档案」打开图文与结构化数据，分享前请检查图中手绘。</p>
 <div class="between"><code class="filepath">.\\stock.cmd symbols</code><button class="text-link" data-go="records">查看研究包 ${icon('arrow-right')}</button></div></section></div></div>`;
 $('#researchRefresh').disabled=h.offline;$('#addSymbol').disabled=h.offline;
 function rows(){
  const q=sourceQ.trim().toLowerCase();
  const match=h.symbols.filter(m=>(!sourceType||m.kind===sourceType||m.source===sourceType||(sourceType==='watch'&&h.watch.includes(m.id)))&&[m.id,m.name,m.provider,m.basis].join(' ').toLowerCase().includes(q));
  $('#seriesRows').innerHTML=match.map(m=>{
   const w=h.watch.includes(m.id),id=esc(m.id),online=!['csv','sample'].includes(m.source);
   return `<tr><td><button class="star ${w?'watched':''}" data-watch="${id}" aria-label="${w?'取消关注':'关注'} ${esc(m.name)}" aria-pressed="${w}">${icon('star',18)}</button></td>
   <td><button class="source-title" data-symbol="${id}"><b>${esc(m.name)}</b><small>${id}</small></button></td>
   <td>${esc(m.provider)}<small>${esc(m.basis)}</small></td><td>${m.first}</td><td><b>${m.last}</b></td><td>${fmt(m.count,0)}</td>
   <td title="${esc(m.refresh_status)}">${m.last_success?asDate(m.last_success).slice(0,16):'本地保存'}${online&&m.refresh_status&&!m.refresh_status.startsWith('已核对')?'<small class="up">最近检查失败</small>':''}</td>
   <td><div class="actions"><button class="text-link" data-info="${id}">详情</button>${online?`<button class="ghost small-btn" ${h.offline?'disabled':''} data-refresh="${id}">更新</button>`:''}</div></td></tr>`
  }).join('')||'<tr><td colspan="8">没有匹配的标的。</td></tr>';icons()
 }
 on('#seriesRows',async e=>{
  const b=e.target.closest('button');if(!b)return;
  if(b.dataset.watch){b.disabled=true;h.watch=await api('watch',{symbol:b.dataset.watch});window.dispatchEvent(new Event('stock-home'));$('.metrics .metric small').textContent=`关注 ${h.watch.length} 条`;rows()}
  else if(b.dataset.info)sourceInfo(b.dataset.info);
  else if(b.dataset.refresh)await refreshSymbol(b.dataset.refresh,b)
 });
 on('#sourceQ',e=>{sourceQ=e.target.value;rows()},'input');
 on('#sourceType',e=>{sourceType=e.target.value;rows()},'change');
 on('#addSymbol',newSource);on('#doImport',()=>window.dispatchEvent(new Event('stock-import')));
 on('#researchRefresh',updateResearch);rows()
}
