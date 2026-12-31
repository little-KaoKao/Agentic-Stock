export const $=(s,p=document)=>p.querySelector(s), $$=(s,p=document)=>[...p.querySelectorAll(s)];
export const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export const fmt=(n,d=2,sign=false)=>n==null||!Number.isFinite(+n)?'—':(sign&&+n>0?'+':'')+Number(n).toLocaleString('zh-CN',{minimumFractionDigits:d,maximumFractionDigits:d});
export const pct=(n,d=2)=>n==null?'—':fmt(n,d,true)+'%';
export const tone=n=>n>0?'up':n<0?'down':'';
export const icon=(name,size=16)=>`<i data-lucide="${esc(name)}" width="${size}" height="${size}" aria-hidden="true"></i>`;
export function icons(){window.lucide?.createIcons({attrs:{'stroke-width':1.8}})}
export const CASE='SZ.ETF.159770.CASE';
export const state={home:null,symbol:CASE,page:'chart',chart:null,query:null,plots:[],cleanup:[],generation:0};
export const symbolInfo=(id=state.symbol)=>state.home?.symbols.find(x=>x.id===id);
export function go(page){window.dispatchEvent(new CustomEvent('stock-page',{detail:page}))}
export async function api(name,body={},withRevision=false){
 let r;
 try {r=await fetch('/api/'+name,{method:'POST',headers:{'X-Stock':'local','Content-Type':'application/json'},body:JSON.stringify(body)})}
 catch {throw new Error('本机服务未连接，请重新启动工作台。')}
 const result=await r.json().catch(()=>({error:'本机服务返回格式有误，请重试。'}));
 if(!r.ok||result?.error)throw new Error(result?.error||'没有可用结果。');
 return withRevision?{result,revision:r.headers.get('X-Stock-Revision')}:result;
}
export function toast(message,type=''){
 const item=document.createElement('div');item.className='toast '+type;
 const toasts=$('#toasts');($('#modal').open?$('#modal'):document.body).append(toasts);
 if(type!=='error')$$('.toast:not(.error)',toasts).forEach(el=>el.remove());
 item.textContent=message;toasts.append(item);setTimeout(()=>item.remove(),type==='error'?7000:3600);
}
export const guard=fn=>async(...a)=>{try{return await fn(...a)}catch(e){console.error(e);toast(e?.message||'操作未完成。','error')}};
export const on=(selector,fn,event='click',root=document)=>{const el=$(selector,root);if(el)el.addEventListener(event,guard(fn));return el};
export function modal(title,html,wide=false){
 releaseModalPlots();
 const d=$('#modal');$('#dialogTitle').textContent=title;$('#dialogBody').innerHTML=html;
 d.classList.toggle('wide',wide);if(!d.open)d.showModal();icons();$('#dialogBody').scrollTop=0;
}
export function closeModal(){$('#modal').close()}
function releaseModalPlots(){
 state.plots=state.plots.filter(x=>{
  if(x.el.isConnected&&!$('#dialogBody').contains(x.el))return true;
  x.observer.disconnect();x.chart.dispose();return false
 })
}
$('#modal').addEventListener('close',()=>{if(!$('#modal').open){releaseModalPlots();document.body.append($('#toasts'))}});
export function wait(text='读取本地数据…'){return `<div class="loading"><i></i>${esc(text)}</div>`}
export const empty=msg=>`<div class="empty">${esc(msg)}</div>`;
export const button=(id,label,ico,classes='ghost')=>`<button class="${classes}" id="${id}">${ico?icon(ico):''}${label}</button>`;
export const option=(v,label,current)=>`<option value="${esc(v)}" ${current===v?'selected':''}>${esc(label)}</option>`;
export const head=(title,subtitle,actions='')=>`<div class="page-head"><div><h1>${esc(title)}</h1><p>${esc(subtitle)}</p></div><div class="actions">${actions}</div></div>`;
export const instrumentOpts=(current=state.symbol,onlyFunds=false)=>state.home.symbols.filter(m=>!onlyFunds||!['INDEX','TRI'].includes(m.kind)).map(m=>option(m.id,`${m.code} · ${m.name}${m.id===CASE?'（练习）':''}${m.source==='csv'?'（导入）':''}`,current)).join('');
export const metric=(label,value,sub='',css='')=>`<div class="metric"><span>${label}</span><strong class="${css}">${value}</strong>${sub?`<small>${sub}</small>`:''}</div>`;
export const color={red:'#d14c42',green:'#09846f',navy:'#294551',gold:'#c58931',blue:'#3873c8',purple:'#9766ba',grid:'#e8eeef'};
export const axis={axisLine:{show:false},axisTick:{show:false},axisLabel:{color:'#72848b',fontSize:11,hideOverlap:true},splitLine:{lineStyle:{type:'dashed',color:color.grid}}};
export const tooltip={trigger:'axis',confine:true,borderWidth:1,borderColor:'#dce7e5',textStyle:{color:'#213d43',fontSize:12},backgroundColor:'rgba(255,255,255,.96)',extraCssText:'box-shadow:0 8px 24px #1f484115;border-radius:9px'};
export function plot(selector,options){
 const el=typeof selector==='string'?$(selector):selector;
 if(!el)return;
 if(!window.echarts)throw new Error('找不到离线图表组件。');
 const old=state.plots.findIndex(x=>x.el===el);if(old>=0){const [x]=state.plots.splice(old,1);x.observer.disconnect();x.chart.dispose()}
 el.classList.add('chart-container');
 const chart=window.echarts.init(el,null,{renderer:'canvas'});
 chart.setOption({animation:false,textStyle:{fontFamily:'Microsoft YaHei UI, PingFang SC, sans-serif'},...options});
 let w=el.clientWidth,h=el.clientHeight;
 const observer=new ResizeObserver(()=>{if(!chart.isDisposed()&&(w!==el.clientWidth||h!==el.clientHeight)){w=el.clientWidth;h=el.clientHeight;chart.resize()}});
 observer.observe(el);state.plots.push({el,observer,chart});return chart;
}
export function disposePlots(){
 state.plots.forEach(({chart,observer})=>{observer.disconnect();chart.dispose()});state.plots=[];
}
export function cleanup(){disposePlots();state.cleanup.splice(0).forEach(f=>f())}
export function curves(el,rows,keys,{zoom=true,unit='',scale=true}={}){
 return plot(el,{color:[color.green,color.gold,color.blue,color.purple,color.red],grid:{left:15,right:24,top:40,bottom:zoom?53:24,containLabel:true},
 xAxis:{...axis,type:'category',boundaryGap:false,data:rows.map(x=>x.date),splitLine:{show:false}},
 yAxis:{...axis,type:'value',scale},legend:{right:14,top:2,itemWidth:18,itemHeight:6,textStyle:{color:'#537078'}},
 tooltip:{...tooltip,renderMode:'richText',valueFormatter:n=>fmt(n,2)+unit},dataZoom:zoom?[{type:'inside'},{type:'slider',height:18,bottom:8,borderColor:'transparent',fillerColor:'#128a7718',showDetail:false}]:[],
 series:keys.map(([key,name,type='line'],i)=>({type,name,data:rows.map(r=>r[key]),showSymbol:false,symbolSize:5,
 lineStyle:{width:2,type:i===1?'dashed':'solid'},emphasis:{focus:'series'},barMaxWidth:24}))});
}
export async function refreshHome(){state.home=await api('home');window.dispatchEvent(new Event('stock-home'));return state.home}
export async function updateJob(task,params={},onProgress=()=>{}){
 const j=await api('refresh',{task,params});
 let result=j;
 do {
   await new Promise(r=>setTimeout(r,600));result=await api('job',{uid:j.id});
   if(result.running&&task==='etf'){const s=await api('etf-status');onProgress(s.progress)}
 }while(result.running);
 if(result.error)throw new Error(result.error);
 await refreshHome();
 return result.result;
}
export function reportActions(r){
 return `<div class="actions"><a class="primary" target="_blank" rel="noopener" href="${esc(r.url)}">${icon('external-link')}打开图文</a><a class="ghost" href="${esc(r.zip)}">${icon('download')}下载研究包</a><a class="text-link" href="${r.url.replace('index.html','report.md')}">MD</a><a class="text-link" href="${r.url.replace('index.html','data.json')}">JSON</a></div>`
}
export async function exportResearch(kind,params,expected){
 modal('正在导出',wait('正在本地生成可独立打开的研究包…'));
 try{
  const r=await api('export',{kind,params,expected});await refreshHome();
  $('#reports')?.dispatchEvent(new Event('bundles-changed'));
  modal('研究包已保存',`<div class="stack"><div class="success"><b>${esc(r.label)}</b></div>${reportActions(r)}<p>包含图文网页、SVG、Markdown、结构化 JSON 和校验清单。图表中的手画标注会随图留存，不包含判断文字和个人流水。</p><code class="filepath">${esc(r.path)}</code></div>`);
 }catch(e){closeModal();throw e}
}
export function link(url,label){
 if(!/^https:\/\//.test(url||''))return esc(label);
 return `<a href="${esc(url)}" target="_blank" rel="noreferrer noopener" class="text-link">${esc(label)}${icon('arrow-up-right',13)}</a>`
}
export const asDate=s=>String(s||'').slice(0,19).replace('T',' ')||'—';
export const formObj=form=>Object.fromEntries([...new FormData(form)].filter(([,v])=>v!==''));
export function noteRow(n){
 const type=({decision:'判断',review:'复查',experiment:'实验',opinion:'意见'})[n.kind];
 return `<button class="record-row" data-note="${esc(n.id)}"><span class="chip">${type}</span><div><strong>${esc(n.label)}</strong><small>${esc(n.symbol)}　·　${esc(n.day)}</small></div><span class="muted">${n.due?(n.reviewed?'已复查':'复查 '+n.due):''}</span>${icon('chevron-right')}</button>`
}
