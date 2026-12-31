import {$,$$,api,esc,fmt,icon,icons,toast,guard,on,modal,closeModal,wait,state,CASE,go,refreshHome,cleanup,symbolInfo,updateJob,empty} from './lib.js';
import {chartPage,chooseSymbol,resetPractice,saveDraft} from './chart.js';

const pages=[
 ['desk','研究概览','layout-dashboard',async()=> (await import('./desk.js')).deskPage()],
 ['chart','图表研究','chart-candlestick',chartPage],
 ['etf','每日份额','layers-3',async()=> (await import('./etf.js')).etfPage()],
 ['strategy','策略实验','flask-conical',async()=> (await import('./study.js')).strategyPage()],
 ['dividend','红利研究','sprout',async()=> (await import('./study.js')).dividendPage()],
 ['records','研究档案','notebook-pen',async()=> (await import('./research.js')).recordsPage()],
 ['learning','学习资料','headphones',async()=> (await import('./research.js')).learningPage()],
 ['portfolio','持仓账本','wallet',async()=> (await import('./money.js')).portfolioPage()],
 ['paper','模拟盘','briefcase-business',async()=> (await import('./money.js')).paperPage()],
 ['sources','数据中心','database',async()=> (await import('./research.js')).sourcesPage()]
];
function nav(){
 $('#nav').innerHTML=pages.map(([id,title,ico],i)=>
  (i===0?'<div class="nav-section">投研</div>':id==='records'?'<div class="nav-section">个人空间</div>':'')+
  `<button data-go="${id}" class="nav-item">${icon(ico,18)}${title}</button>`).join('');
 $('#localState').innerHTML=`<span class="dot ${state.home.offline?'amber':''}"></span>${state.home.offline?'离线模式':'本地运行'}　·　v${esc(state.home.version)}`;
 homeInfo();icons()
}
function homeInfo(){
 const symbols=state.home.watch.map(s=>symbolInfo(s)).filter(Boolean);
 $('#watchList').innerHTML=symbols.slice(0,8).map(s=>`<button class="watch-item ${s.id===state.symbol?'active':''}" data-symbol="${esc(s.id)}" title="${esc(s.name)}"><span>${esc(s.name)}</span><small>${esc(s.code)}</small></button>`).join('')||'<button class="watch-item" data-go="sources">添加关注</button>';
}
function hideRail(){document.body.classList.remove('rail-open')}
async function navigate(id){
 const page=pages.find(x=>x[0]===id)||pages[0];hideRail();
 if($('#modal').open)closeModal();
 cleanup();const n=++state.generation;state.page=page[0];
 history.replaceState(null,'','#'+page[0]);$('#pageTitle').textContent=page[1];
 document.title=page[1]+' · Agentic Stock';
 $$('#nav button').forEach(x=>{x.classList.toggle('active',x.dataset.go===state.page);x.setAttribute('aria-current',x.dataset.go===state.page?'page':'false')});
 $('#main').innerHTML=wait();window.scrollTo(0,0);
 try{await page[3]();if(n===state.generation){homeInfo();icons()}}
 catch(e){
  if(n!==state.generation)return;
  console.error(e);
  $('#main').innerHTML=`<section class="panel stack"><h2>${esc(page[1])}暂时无法打开</h2><p>${esc(e.message)}</p><div class="actions"><button class="primary" data-go="${page[0]}">重试</button><button class="ghost" data-go="sources">检查本地数据</button><button class="ghost" id="restartLesson">重置画线练习</button></div></section>`;
  on('#restartLesson',resetPractice)
 }
}
function openSearch(q=''){
 modal('选择研究标的',`<div class="stack">
  <div class="seg search-scope"><button id="ownHistory" class="active">本地行情</button><button id="shareList">两市 ETF 名录</button></div>
  <label class="search-field">${icon('search')}<input id="searchQ" autocomplete="off" value="${esc(q)}" placeholder="输入代码、名称或完整身份" aria-label="标的关键词"></label>
  <div id="searchHits"></div><div class="between"><span id="searchScopeHint" class="muted-line"></span><button class="text-link" data-go="sources">管理和更新数据 ${icon('chevron-right',14)}</button></div></div>`);
 const input=$('#searchQ'),hits=$('#searchHits'),hint=$('#searchScopeHint');
 let mode='local',timer,ticket=0;
 async function findShares(id,offset){
  if(!input.isConnected||id!==ticket)return;
  try{
    const r=await api('etf-search',{q:input.value.trim(),limit:35,offset});
    if(!input.isConnected||id!==ticket||!$('#modal').open)return;
    hint.textContent=r.available?r.end+' · 共 '+r.count+' 只 · 选中后查份额':'请先在每日份额补采。';
    const next=offset+r.items.length;
    hits.innerHTML=(r.warning?`<p class="muted-line">${esc(r.warning)}</p>`:'')+
     (r.items.map(s=>`<button class="hit" data-universe="${esc(s.code)}" data-day="${esc(r.end)}" data-market="${s.market}">
       <span class="chip gray">${s.market}</span><div><strong>${esc(s.name)} · ${esc(s.code)}</strong>
       <small>${esc(s.industry)}　·　${esc(s.index)} ${esc(s.index_code||'')}</small></div>${icon('chevron-right',15)}</button>`).join('')||empty('没有匹配的本地份额记录。'))+
       (r.count>35?`<div class="between search-next"><button class="ghost" data-shift="${offset-35}" ${offset===0?'disabled':''}>上一页</button><small>${offset+1}–${next} / ${r.count}</small><button class="ghost" data-shift="${next}" ${next>=r.count?'disabled':''}>下一页</button></div>`:'');
    hits.scrollTop=0;icons()
  }catch(e){if(id===ticket){hits.innerHTML=empty(esc(e.message));hint.textContent='当前检索不可用。'}}
 }
 function display(offset=0){
  const id=++ticket;clearTimeout(timer);
  if(mode==='shares'){
    hits.innerHTML=wait('读取最近可比日的份额名录…');hint.textContent='按名称、代码、行业或指数检索';
    timer=setTimeout(()=>findShares(id,offset),120);return
  }
  hint.textContent='本机有 '+state.home.symbols.length+' 条序列 · 选中后进入图表';
  const term=input.value.trim().toUpperCase();
  const items=state.home.symbols.filter(x=>[x.id,x.name,x.code,x.provider].some(v=>v.toUpperCase().includes(term)));
  $('#searchHits').innerHTML=items.map(s=>`<button class="hit" data-symbol="${esc(s.id)}"><span class="chip ${s.id===CASE?'gold':'gray'}">${s.id===CASE?'练习':esc(s.market)}</span>
    <div><strong>${esc(s.name)}</strong><small>${esc(s.id)}　·　${esc(s.basis)}</small></div>${icon('chevron-right',15)}</button>`).join('')||
    empty('未找到行情。可切换到“两市 ETF 名录”查份额，或在数据中心添加行情。');
  icons()
 }
 function scope(next){
  mode=next;
  $('#ownHistory').classList.toggle('active',mode==='local');$('#shareList').classList.toggle('active',mode==='shares');
  input.placeholder=mode==='shares'?'查最近可比日 · 代码、基金、行业或指数':'输入代码、名称或完整身份';
  display();input.focus()
 }
 on('#shareList',()=>scope('shares'));on('#ownHistory',()=>scope('local'));
 on('#searchHits',e=>{
  const page=e.target.closest('[data-shift]');if(page){display(Number(page.dataset.shift));return}
  const item=e.target.closest('[data-universe]');if(!item)return;
  state.openEtf={market:item.dataset.market,code:item.dataset.universe,end:item.dataset.day};
  go('etf')
 });
 input.oninput=()=>display();input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)$('#searchHits .hit')?.click()};display();input.focus();input.select();
}
export function importFile(){
 modal('导入本地行情或净值',`<div class="stack"><p>下载模板后替换示例行。每份文件仅保留一种标的与份额类别，使用 UTF-8 编码。<b>日期与代码请按文本保留。</b></p>
 <div class="actions"><a class="ghost" href="/templates/ohlc.csv">${icon('download')}价格模板</a><a class="ghost" href="/templates/nav.csv">${icon('download')}净值模板</a></div>
 <label class="field">选择 CSV（上限 4 MB）<input id="csvFile" type="file" accept=".csv,text/csv"></label>
 <div id="preview" class="hint">先校验并预览，确认后写入独立的 CSV 序列。坏行将取消整批写入。</div></div>`)
 on('#csvFile',async e=>{
  const file=e.target.files[0];if(!file)return;
  if(file.size>4000000)throw new Error('文件超过 4 MB。');
  const preview=$('#preview');preview.innerHTML=wait('正在校验…');
  try{
   const text=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer());
   const r=await api('import',{text});
   if(!r.valid){
     preview.className='warn';preview.innerHTML='<b>未写入，先修正以下数据</b>'+r.errors.map(x=>`<div>第 ${x.line} 行　${esc(x.error)}</div>`).join('');return
   }
   preview.className='stack';preview.innerHTML=`<div class="success"><h3>${esc(r.name)} · ${esc(r.symbol)}</h3><div>${r.first} 至 ${r.last} · 共 ${r.count} 条</div>
    <div>新增 ${r.added}　修订 ${r.revised}　相同跳过 ${r.skipped}</div></div>
    <div class="table-wrap"><table><thead><tr><th>所属日</th><th>收盘或净值</th><th>可知日</th></tr></thead><tbody>${r.sample.map(b=>`<tr><td>${b.date}</td><td>${b.close}</td><td>${b.available_date||'未提供'}</td></tr>`).join('')}</tbody></table></div>
    <button class="primary" id="confirmImport">确认导入</button>`;
   on('#confirmImport',async ev=>{
    ev.currentTarget.disabled=true;const saved=await api('import',{text,token:r.token});
    await refreshHome();closeModal();toast(`已写入 ${saved.added} 条，修订 ${saved.revised} 条。`);await chooseSymbol(saved.symbol,symbolInfo(saved.symbol)?.last_available)
   })
  }catch(error){preview.textContent=error.message;preview.className='warn'}
 },'change');
}
function guide(){
 modal('五分钟上手',`<div class="stack help-box">
 <p>行情、份额和研究记录都保存在本机。标的的截止日各自独立，历史资料是事后重建。</p>
 <div><h3>1　自己试画，再揭晓</h3><p>关闭示范，选「两点线」，依次点两个你认为已确认的低点。再打开示范核对，再写下你认为这条线会在什么情况下失效。</p><button id="startLesson" class="text-link">打开或重置练习 ${icon('arrow-right')}</button></div>
 <div><h3>2　去查一只 ETF 的份额</h3><p>进入每日份额，在明细中输入 159770。点产品可查原始字段和单位。份额增减不能直接当成资金净流入。</p><button class="text-link" data-go="etf">打开每日份额 ${icon('arrow-right')}</button></div>
 <div><h3>3　用同一笔预算比较</h3><p>试试“定投日对照”，比较周一到周五。也可修改回撤阈值，把两次实验保存到研究档案对比。</p><button class="text-link" data-go="strategy">打开实验 ${icon('arrow-right')}</button></div>
 <div><h3>4　回听原音</h3><p>进入学习资料，检索「固定市值」，点击文字定位到本机音频。</p></div>
 <div class="hint">使用 Ctrl K 搜索。图表页可用方向键逐根回放，Esc 退出画线。演示和模拟均无真实交易。</div></div>`);
 on('#startLesson',resetPractice)
}
window.addEventListener('error',e=>{if(e.message&&e.message.includes('ResizeObserver'))return;console.error(e.message)});
window.addEventListener('stock-page',e=>navigate(e.detail));
window.addEventListener('stock-home',()=>homeInfo());
window.addEventListener('hashchange',()=>navigate(location.hash.slice(1)));
window.addEventListener('stock-search',()=>openSearch());
window.addEventListener('stock-import',importFile);
document.addEventListener('click',guard(async e=>{
 const el=e.target.closest('[data-go],[data-symbol],[data-note]');if(!el)return;
 if(el.dataset.go)go(el.dataset.go);
 else if(el.dataset.symbol)await chooseSymbol(el.dataset.symbol);
 else if(el.dataset.note)await (await import('./research.js')).openRecord(el.dataset.note)
}));
document.addEventListener('keydown',e=>{
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();openSearch()}
 if(e.key==='Escape')hideRail()
});
on('#dismiss',closeModal);on('#modal',e=>{if(e.target===$('#modal')&&e.offsetX<0)closeModal()});
on('#menu',()=>document.body.classList.add('rail-open'));on('#shade',hideRail);
on('#help',guide);on('#import',importFile);on('#openReports',()=>go('records'));
on('#search',()=>openSearch());on('#watchMore',()=>go('sources'));
async function init(){
 try{
  await refreshHome();nav();
  const last=state.home.draft;
  if(last&&symbolInfo(last.symbol)){state.symbol=last.symbol;state.query=last}
  await navigate(location.hash.slice(1)||'chart')
 }catch(e){$('#main').innerHTML=`<div class="panel stack"><h2>工作台启动失败</h2><p>${esc(e.message)}</p><button class="ghost" id="retry">重试</button></div>`;on('#retry',init)}
}
init();
