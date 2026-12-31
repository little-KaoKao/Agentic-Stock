import {$,$$,api,esc,fmt,pct,tone,icon,icons,toast,guard,on,modal,closeModal,state,CASE,go,refreshHome,cleanup,plot,axis,color,empty,button,option,exportResearch,noteRow,symbolInfo,link} from './lib.js';

const viewDefault=()=>({layer:'bare',oscillator:'macd',show_auto:true,show_zones:false,window:65});
const initial=()=>({symbol:CASE,period:'day',asof:'2025-09-16',freeze:'2025-09-16',view:viewDefault(),drawings:[],other:[],side:'support',tab:'evidence',snap:'low',basis:'wick',boll_n:21,boll_k:1.382,radius:2,zone_pct:1.5});
import {disposePlots} from './lib.js';
let plotRef, tool='cursor', picked=null, serial=0, draftChain=Promise.resolve(), busy=false, cursorIndex=-1;
let zoomSave=null;
const PALETTE={support:'#326bcd',resistance:'#c18a34',manual:'#915cb8'};
const LAYERS={bare:'裸 K',ema:'EMA',long:'隧道',boll:'布林带'};
const OSC={macd:'MACD',kdj:'KDJ',rsi:'RSI',none:'关闭副图'};
const indicators={
 ema:[['ema8','EMA 8','#317bcb'],['ema13','EMA 13','#c78924'],['ema21','EMA 21','#7f57bc']],
 long:[['ema144','144','#3873c8'],['ema169','169','#637fd9'],['ema288','288','#c28432'],['ema338','338','#d68d55']],
 boll:[['boll_upper','上轨','#c18a34'],['boll_mid','中轨','#3473c4'],['boll_lower','下轨','#9168b2']],
 macd:[['dif','DIF','#3972c0'],['dea','DEA','#ce9238'],['macd','柱值','#607885']],
 kdj:[['k','K','#3873c8'],['d','D','#c28432'],['j','J','#9e67bb']],
 rsi:[['rsi','RSI 14','#9066b2']]
};
const labels={support:'支撑',resistance:'压力'};
const timeLabel=()=>state.query.period==='week'?'周':'日';
function query(){const {symbol,period,asof,freeze,revision,drawings,view,boll_n,boll_k,radius,basis,zone_pct}=state.query;
 return {symbol,period,asof,freeze,revision,drawings,view:{...view,side:state.query.side},boll_n,boll_k,radius,basis,zone_pct}
}
export function saveDraft(){
 const value=structuredClone(state.query);
 draftChain=draftChain.catch(()=>{}).then(()=>api('draft',{value})).catch(e=>toast('保存草稿失败，'+e.message,'error'));
 return draftChain
}
let changeId=0;
export async function chooseSymbol(id,asof,resume=false){
 if(!symbolInfo(id))throw new Error('本机没有此标的的行情。');
 const n=++changeId,gen=state.generation;
 if(state.symbol!==id||asof||resume){
  await draftChain;
  const {value}=await api('resume-chart',{symbol:id});
  if(n!==changeId||gen!==state.generation)return;
  state.symbol=id;
  if(asof){
   const daily=value?.period==='week'?value?.other:value?.drawings;
   const week=value?.period==='week'?value?.drawings:value?.other;
   state.query={...initial(),symbol:id,asof,freeze:null,drawings:daily||[],other:week||[]}
  }else state.query=value||{...initial(),symbol:id,asof:null,freeze:null}
 }
 go('chart')
}
export async function resetPractice(){
 const gen=state.generation,token=++changeId;
 await draftChain;
 const [draft,copy]=await Promise.all([api('resume-chart',{symbol:CASE}),api('resume-chart',{symbol:CASE,before_reset:true})]);
 if(gen!==state.generation||token!==changeId)return;
 const show=q=>{state.symbol=CASE;state.query=q;picked=null;tool='cursor';go('chart')};
 if(!draft.value&&!copy.value){show(initial());return}
 modal('159770 · 画线练习',`<div class="stack">
  <p>可以接着画，也可以回到 2025-09-16，重新检验支撑线。</p>
  <button class="primary" id="practiceContinue">${icon('play')}继续上次练习</button>
  <div class="hint">重新开始会替换练习草稿，并保留一次恢复机会。已归档的判断、实验和其他标的均不受影响。</div>
  <button class="ghost" id="practiceNew">${icon('rotate-ccw')}从 09-16 重新开始</button>
  ${copy.value?'<button class="text-link" id="practiceUndo">恢复上次重置前的练习草稿</button>':''}
 </div>`);
 on('#practiceContinue',()=>show(draft.value||initial()));
 const change=async next=>{
   if(!next||gen!==state.generation||token!==changeId)return;
   const panel=$('#dialogBody');
   const buttons=$$('button',panel);
   buttons.forEach(b=>b.disabled=true);
   try{
     await api('draft',{value:next,checkpoint:true});
     if(gen===state.generation&&token===changeId)show(next)
   }finally{buttons.forEach(b=>b.disabled=false)}
 };
 on('#practiceNew',()=>change(initial()));on('#practiceUndo',()=>change(copy.value))
}
export async function replaySnapshot(snapshot){
 const ticket=++changeId,gen=state.generation;
 await draftChain;
 const {value}=await api('resume-chart',{symbol:snapshot.symbol});
 if(ticket!==changeId||gen!==state.generation)return;
 const previous=value?.symbol===snapshot.symbol?value:null;
 state.query={...initial(),...snapshot,returnTo:previous};
 state.symbol=snapshot.symbol;go('chart')
}
function seg(id,opts,value){
 return `<div class="seg" id="${id}">${Object.entries(opts).map(([k,t])=>`<button data-key="${k}" class="${k===value?'active':''}" aria-pressed="${k===value}">${t}</button>`).join('')}</div>`
}
function segAction(id,fn){
 on('#'+id,e=>{const b=e.target.closest('[data-key]');if(b&&!b.disabled)return fn(b.dataset.key)})
}
const prices=(n,r=state.chart)=>fmt(n,r.instrument.unit==='点'?2:r.kind==='nav'?4:3);
function chartHeader(r){
 const m=r.instrument,last=r.bars.at(-1),prev=r.bars.at(-2),delta=prev?last.close-prev.close:null;
 const watched=state.home.watch.includes(m.id);
 return `<div class="chart-head">
 <div class="ticker"><div class="row">
 <button class="ticker-name" id="symbolBtn" title="切换标的">${esc(m.name)} ${icon('chevron-down',18)}</button><span class="code">${esc(m.code)} · ${esc(m.market)}</span>
 <button title="${watched?'取消关注':'加入关注'}" aria-label="${watched?'取消关注':'加入关注'}" class="flat star ${watched?'starred':''}" id="starBtn">${icon('star',16)}</button>
 </div><div class="row ticker-meta"><span class="chip ${m.id===CASE?'gold':'gray'}">${m.id===CASE?'历史练习':esc(m.basis)}</span>
 <span>${r.actual} ${r.price_label||'收盘'}</span><span>·</span><button class="source-btn" id="sourceInfo">${esc(m.provider)} ${icon('info',13)}</button></div></div>
 <div class="price-head"><strong class="${tone(delta)}">${prices(last.close,r)}</strong>
 <div><div class="${tone(delta)}">${delta===null?'—':pct(100*delta/prev.close)}</div><small>比上${timeLabel()} · ${esc(m.unit)}</small></div></div>
 <div class="head-ops actions">
 ${state.query.returnTo?button('returnStudy','返回原图','undo-2','ghost'):button('practice','画线练习','graduation-cap','ghost')}
 ${button('exportChart','导出报告','download','ghost')}
 ${button('decide','记录判断','notebook-pen','primary')}
 </div></div>`
}
function board(r){
 const q=state.query,v=q.view,automatic=v.show_auto;
 const tools=[['cursor','mouse-pointer-2','移动或缩放'],['line','chart-no-axes-combined','两点线'],['zone','rectangle-horizontal','水平区']];
 return `<section class="panel board">
 <div class="board-opts">
  ${seg('period',{day:'日线',week:'周线'},q.period)}
  ${seg('layer',{...LAYERS,bare:r.kind==='nav'?'折线':'裸 K'},v.layer)}
  <div class="grow"></div>
  <button id="demonstrate" class="auto-btn ${automatic?'on':''}" aria-pressed="${automatic}">${icon('wand-sparkles',15)}${automatic?'示范已开':'看示范'}</button>
  <button class="flat square" id="params" title="指标与选点参数" aria-label="指标与选点参数">${icon('sliders-horizontal')}</button>
 </div>
 <div class="data-row" id="cross"></div>
 <div class="plot-shell">
  <div id="mainChart" role="img" aria-label="${esc(r.instrument.name)} ${timeLabel()}线，截止 ${r.actual}。可滚轮缩放和两点画线。"></div>
  <div class="chart-legend" id="chartLegend"></div>
  <div class="osc-legend" id="oscLegend" ${v.oscillator==='none'?'hidden':''}></div>
  <div id="drawTip" hidden></div>
  <button class="window-focus" id="windowFocus" title="将视窗移回已揭晓的最后一根" hidden></button>
 </div>
 <div class="drawing-strip">
  <div class="toolset" id="tools">${tools.map(([k,ico,name])=>`<button data-draw="${k}" title="${name}" aria-label="${name}" class="tool ${tool===k?'active':''}">${icon(ico,16)}${k==='cursor'?'':name}</button>`).join('')}</div>
  <select id="snap" aria-label="吸附方式" class="compact">${Object.entries(r.kind==='nav'?{close:'按折线',free:'自由落点'}:{low:'吸附低点',high:'吸附高点',close:'吸附收盘',free:'自由落点'}).map(([k,v])=>option(k,v,q.snap)).join('')}</select>
  <button class="tool" id="undo" aria-label="撤销" title="撤销上一步">${icon('undo-2')}</button>
  <button class="tool" id="clear" aria-label="清除手绘" title="清除当前可见的手绘">${icon('eraser')}</button>
  <button class="tool manual-audit" id="manualAudit" hidden>核对手绘</button>
  <div class="grow"></div>
  <select id="osc" aria-label="副图指标" class="compact">${Object.entries(OSC).filter(([k])=>k!=='kdj'||r.kind!=='nav').map(([k,name])=>option(k,name,v.oscillator)).join('')}</select>
  <button class="tool" id="zoomReset" title="重置视野" aria-label="重置视野">${icon('scan',16)}</button>
 </div>
 <div class="replay">
  <div class="row replay-day"><span class="play-tag">${icon('history')} 历史回放</span>
  <input type="date" aria-label="图表截止日" id="asof" value="${r.asof}" max="${state.home.today}"></div>
  <div class="actions steps">
  <button id="back5" title="回退五根" aria-label="回退五根" class="tool">${icon('chevrons-left',17)}</button>
  <button id="back" title="上一个交易${timeLabel()}" class="ghost small-btn">${icon('chevron-left',15)}上${timeLabel()}</button>
  <button id="step" class="primary small-btn">下一${timeLabel()}${icon('chevron-right',15)}</button>
  <button id="fast5" title="快进五根" aria-label="快进五根" class="tool">${icon('chevrons-right',17)}</button>
  </div>
  <button id="lock" class="lock ${q.freeze?'locked':''}" title="${q.freeze>r.asof?'按当前可见数据预览。点击改为冻结此日。':q.freeze?'固定这组锚点，点击解除':'固定现在的锚点，继续验证'}">${icon(q.freeze?'lock-keyhole':'lock-keyhole-open',14)} ${q.freeze>r.asof?'回退预览':q.freeze?'冻结 '+r.freeze.slice(5):'冻结选点'}</button>
 </div></section>`
}
function anchors(line,side){
 if(!line)return `<div class="hint">可见样本中已确认的${side==='support'?'低':'高'}点不足两个，暂不画线。可以调整选点半径。</div>`;
 return `<div class="level-stats"><span>${labels[side]}线 · 当根值</span><strong>${fmt(line.value,4)}</strong>
 <span class="chip ${line.invalid?'red':''}">${line.invalid?'已失效':'未失效'}</span></div>
 <div class="anchors">${line.anchors.map((a,i)=>`<div class="anchor-row">
 <span class="anchor-label">${'AB'[i]}</span><div><b>${a.date}</b><small>${a.confirmed.slice(5)} 收盘确认</small></div><strong>${prices(a.price)}</strong></div>`).join('')}</div>
 <div class="teaching"><h4>为什么选这两个点？</h4><p>${esc(line.reason)}</p>
 <h4>怎样算失效？</h4><p>${esc(line.rule)}</p></div>
 ${line.invalid?`<div class="status-alert">${icon('circle-alert')}<span>${line.invalid.date} ${esc(line.invalid.reason)}。收盘 ${prices(line.invalid.close)}，线值 ${fmt(line.invalid.value,4)}。</span></div>`:
 line.first_probe?`<div class="status-alert probe">${icon('scan-eye')}<span>${line.first_probe.date.slice(5)} 盘中越线，收盘收回。对照预设条件，暂未失效。</span></div>`:''}`
}
function guideContent(r){
 const q=state.query;
 if(q.tab==='indicators'){
  const keys=[['candle',r.kind==='nav'?r.price_label:'一根 K 线'],['ema','指数均线与隧道'],['boll','布林带'],['macd','MACD'],['rsi','RSI'],['kdj','KDJ']];
  return `<div class="teaching lesson-card"><div id="candleDetail"></div>${keys.slice(1).filter(([k])=>k!=='kdj'||r.kind!=='nav').map(([k,name])=>`<details ${[q.view.layer,q.view.oscillator].includes(k)?'open':''}><summary>${name}</summary><p>${esc(r.lessons[k])}</p></details>`).join('')}<button class="text-link" id="learnMore">${icon('headphones')} 从对应视频回听</button></div>`
 }
 const side=q.side,line=r.lines[side];
 return `<div class="line-card ${side}">${seg('side',{support:'支撑线',resistance:'压力线'},side)}
 ${q.view.show_auto?anchors(line,side):`<div class="hint">示范已隐藏。先在图下选「两点线」，再点两根不同的${timeLabel()}线。用同一种价格标准选点。</div><button class="primary" id="showDemo">查看示范</button>`}
 ${q.view.show_auto?`<div class="row zone-control"><label><input type="checkbox" id="zones" ${q.view.show_zones?'checked':''}> 显示水平区域</label>
 <button class="text-link" id="cases">历史检验 ${icon('arrow-up-right',13)}</button></div>`:''}
 ${q.view.show_auto&&q.view.show_zones?r.zones.map(z=>`<div class="muted-line">${labels[z.side]}区 ${prices(z.low)}–${prices(z.high)} · ${z.confirmed} 确认${z.invalid?'，已失效':''}</div>`).join('')||'<div class="muted-line">未找到符合容差的同类拐点。</div>':''}
 </div>`
}
function guide(r){
 return `<aside class="panel analysis-panel"><div class="guide-head"><h2 class="title-icon">${icon('book-open-text',19)}读图助手</h2><span class="chip gray">规则讲解</span></div>
 <div class="under-tabs" id="guideTab">${Object.entries({evidence:'画线依据',indicators:'指标解读'}).map(([k,t])=>`<button class="${state.query.tab===k?'active':''}" data-key="${k}">${t}</button>`).join('')}</div>
 <div id="guideContent">${guideContent(r)}</div>
 </aside>`
}
function cursor(r,i){
 if(i<0||i>=r.bars.length||!$('#cross'))return;
 cursorIndex=i;
 const b=r.bars[i],prev=r.bars[i-1],change=prev?100*(b.close/prev.close-1):null;
 const items=b.open==null?[[r.price_label||'净值',b.close]]:[['开',b.open],['高',b.high],['低',b.low],['收',b.close]];
 $('#cross').innerHTML=`<strong>${b.date}</strong> ${items.map(([k,val])=>`<span>${k} <b>${prices(val)}</b></span>`).join('')}<b class="${tone(change)}">${pct(change)}</b> ${b.volume==null?'':`<span title="按当前行情源原值展示，未换算为交易所成交份额">量·原值 <b>${b.volume>=10000?fmt(b.volume/10000,1)+'万':fmt(b.volume,0)}</b></span>`}`;
 const p=$('#candleDetail');
 if(p)p.innerHTML=`<h4>${b.date}　${b.open==null?r.price_label:'这根 K 线'}</h4><p>${b.open==null?'仅记录当日点位或净值，未提供开高低。':
 `${b.close>b.open?'阳线':b.close<b.open?'阴线':'开收相同'}，实体 ${prices(Math.abs(b.close-b.open))}，上影 ${prices(b.high-Math.max(b.close,b.open))}，下影 ${prices(Math.min(b.close,b.open)-b.low)}。颜色比较开盘和收盘，涨跌幅比较前一根的收盘。`}</p>`;
 const values=k=>(indicators[k]||[]).map(([key,name,c])=>`<span style="color:${c}">${name} ${fmt(r.indicators[key][i],4)}</span>`).join('');
 const v=state.query.view;
 $('#oscLegend').innerHTML=`<b>${OSC[v.oscillator]}</b>${values(v.oscillator)}`;
 $('#chartLegend').innerHTML=(v.show_auto?`<span class="legend-${state.query.side}">━ ${labels[state.query.side]}候选</span><span>┄ 延长</span>`:'')+(r.drawings.length?'<span class="legend-manual">━ 手绘</span>':'')+values(v.layer)
}

function drawPlot(r,refit=false){
 const q=state.query,v=q.view,s=r.bars,dates=s.map(b=>b.date),n=s.length;
 const sub=v.oscillator!=='none', series=[], marker=r.kind==='nav',
  points=Object.fromEntries(dates.map((d,i)=>[d,i]));
 const side=q.side, mainCol=PALETTE[side];
 const quote=marker?{type:'line',data:s.map(b=>b.close),symbol:'none',lineStyle:{color:'#177e76',width:2},areaStyle:{color:'rgba(17,126,115,.08)'}}:
  {type:'candlestick',data:s.map(b=>[b.open,b.close,b.low,b.high]),barMaxWidth:18,itemStyle:{color:color.red,color0:color.green,borderColor:color.red,borderColor0:color.green,borderWidth:1.2}};
 series.push({...quote,name:'价格',z:3});
 const regions=[];
 function region(a,b,c){
  regions.push([{xAxis:a.date,yAxis:Math.min(a.price,b.price),itemStyle:{color:c+'18',borderColor:c+'70',borderWidth:1,borderType:'dashed'}},
    {xAxis:dates[n-1],yAxis:Math.max(a.price,b.price)}])
 }
 const mark=[];
 function segment(a,b,c,isAuto=false){
  const i=points[a.date],j=points[b.date];if(i==null||j==null||i>=j)return;
  const slope=(b.price-a.price)/(j-i), y=k=>a.price+(k-i)*slope;
  // Keep the chart zoomed to actual candles when an old trend line has drifted far outside.
  const end=Math.min(n-1,Math.max(j,points[r.lines[side]?.invalid?.date]||0));
  const last=(isAuto&&r.lines[side]?.invalid&&n-end>6)?end:n-1;
  const draw=(start,stop,style)=>{
   if(start===stop)return;
   series.push({type:'line',name:isAuto?'自动候选':'手绘',data:s.map((_,k)=>k>=start&&k<=stop?y(k):null),
    showSymbol:false,silent:true,clip:true,lineStyle:{width:isAuto?2.1:2.4,color:c,type:style},z:6})
  };
  draw(i,j,'solid');draw(j,last,'dashed');
  [a,b].forEach((p,idx)=>{
   mark.push({coord:[p.date,p.price],symbol:'circle',symbolSize:isAuto?9:7,
    itemStyle:{color:c,borderColor:'white',borderWidth:1.5},
    label:isAuto?{show:true,position:side==='support'?'bottom':'top',distance:6,
     formatter:'AB'[idx]+'  '+prices(p.price),offset:[window.innerWidth<600?-15:(idx?9:-14),0],
     color:c,backgroundColor:'#ffffffed',fontSize:11,fontWeight:620,padding:[2,3],borderRadius:3}:{show:false}})
  })
 }
 if(v.show_auto){
  const l=r.lines[side];
  if(l){
   segment(l.anchors[0],l.anchors[1],mainCol,true);
   if(l.invalid)mark.push({coord:[l.invalid.date,l.invalid.close],symbol:'diamond',symbolSize:11,
    label:{show:true,position:'left',formatter:'首次失效',fontSize:11,color:'#a84237',backgroundColor:'#fff0ec',padding:[3,5],borderRadius:3},
    itemStyle:{color:'#d24b37',borderWidth:1,borderColor:'white'}})
  }
  if(v.show_zones)r.zones.forEach(z=>region({date:z.anchors[0].date,price:z.low},{date:z.anchors.at(-1).date,price:z.high},PALETTE[z.side]));
 }
 for(const d of r.drawings){
   if(d.type==='line')segment(...d.points,PALETTE.manual);else region(...d.points,PALETTE.manual)
 }
 if(picked)mark.push({coord:[picked.date,picked.price],symbol:'circle',symbolSize:11,itemStyle:{color:PALETTE.manual,borderColor:'white',borderWidth:2},
  label:{show:true,position:'bottom',formatter:prices(picked.price),fontSize:11,color:PALETTE.manual}});
 series[0].markPoint={data:mark,silent:true,animation:false};
 series[0].markArea={data:regions,silent:true,animation:false};
 const formula=(name,idx)=>{for(const [key,title,c] of indicators[name]||[]){
  const bar=key==='macd';
  series.push({name:title,xAxisIndex:idx,yAxisIndex:idx,type:bar?'bar':'line',showSymbol:false,silent:true,
   barMaxWidth:12,data:r.indicators[key],lineStyle:{color:c,width:1.45},itemStyle:{color:bar?o=>o.value>=0?color.red:color.green:c},z:bar?1:4})
 }};
 formula(v.layer,0);if(sub)formula(v.oscillator,1);
 const x=(i)=>({...axis,type:'category',data:dates,gridIndex:i,axisPointer:{show:true,label:{show:!!i||!sub}},
  axisLabel:{...axis.axisLabel,show:!!i||!sub,formatter:val=>q.period==='day'&&n>1?val.slice(5):val.slice(2),showMaxLabel:true,showMinLabel:true},
  axisLine:{show:true,lineStyle:{color:color.grid}},splitLine:{show:false},boundaryGap:true});
 const y=i=>({...axis,scale:true,type:'value',gridIndex:i,splitNumber:i?3:5,position:'right',axisPointer:{show:true,label:{precision:r.kind==='nav'||i?4:3}},
  axisLabel:{...axis.axisLabel,formatter:val=>fmt(val,i?3:r.instrument.unit==='点'?0:r.kind==='nav'?4:3)}});
 const edge=(!refit&&v.viewport_end&&points[v.viewport_end]!=null)?points[v.viewport_end]:n-1;
 const zoom={startValue:Math.max(0,edge+1-v.window),endValue:edge};
 function showView(end){
   const b=$('#windowFocus');if(!b)return;
   b.hidden=end===n-1;
   b.textContent=b.hidden?'':`视窗至 ${dates[end]}　·　回到 ${r.actual.slice(5)} →`
 }
 showView(edge);
 const size={left:10,right:68},main=$('#mainChart');
 $('#oscLegend').hidden=!sub;
 const cfg={animation:false,grid:sub?[{...size,top:30,height:'59%'},{...size,top:'75%',bottom:28}]:[{...size,top:32,bottom:29}],
  axisPointer:{link:[{xAxisIndex:'all'}],label:{backgroundColor:'#294551',fontSize:11},lineStyle:{color:'#799396',type:'dashed'},snap:true},
  tooltip:{trigger:'axis',showContent:false,axisPointer:{type:'cross',snap:true,crossStyle:{color:'#a8babc'}}},
  xAxis:sub?[x(0),x(1)]:[x(0)],yAxis:sub?[y(0),y(1)]:[y(0)],
  dataZoom:[{type:'inside',xAxisIndex:sub?[0,1]:[0],filterMode:'filter',minValueSpan:Math.min(19,n-1),maxValueSpan:359,moveOnMouseMove:tool==='cursor',zoomOnMouseWheel:true,preventDefaultMouseMove:tool==='cursor',...zoom}],
  series};
 plotRef=plot(main,cfg);
 plotRef.on('updateAxisPointer',e=>{const i=e.axesInfo?.find(d=>d.axisDim==='x')?.value;if(i!=null)cursor(r,i)});
 plotRef.on('datazoom',()=>{
   const x=plotRef.getOption().dataZoom[0];
   const end=Math.min(n-1,Math.round(x.endValue));
   if(!s[end])return;
   if(end<n-1)q.view.viewport_end=s[end].date;else delete q.view.viewport_end;
   q.view.window=Math.min(360,Math.max(20,end-Math.round(x.startValue)+1));
   showView(end);
   clearTimeout(zoomSave);zoomSave=setTimeout(()=>{zoomSave=null;if(q===state.query&&!busy)saveDraft()},240)
 });
 const zr=plotRef.getZr();
 zr.on('globalout',()=>cursor(r,points[q.view.viewport_end]??(n-1)));
 zr.on('click',guard(e=>{
  if(tool==='cursor'||busy||plotRef.isDisposed())return;
  const p=[e.offsetX,e.offsetY];
  if(!plotRef.containPixel({gridIndex:0},p))return;
  const [ind,val]=plotRef.convertFromPixel({gridIndex:0},p);
  const b=s[Math.round(ind)];if(!b)return;
  const price=q.snap==='free'||tool==='zone'?+val.toFixed(5):(b[q.snap]??b.close);
  // Let ECharts finish dispatching its own click before replacing this canvas.
  const active=plotRef;
  setTimeout(guard(()=>{if(active===plotRef&&!active.isDisposed())addPoint({date:b.date,price})}),0);
 }));
 cursor(r,edge);syncTools();
}
function syncTools(){
 $$('[data-draw]').forEach(b=>{b.classList.toggle('active',b.dataset.draw===tool);b.setAttribute('aria-pressed',b.dataset.draw===tool)});
 const tip=$('#drawTip');
 if(!tip)return;
 $('#mainChart').classList.toggle('drawing',tool!=='cursor');tip.hidden=tool==='cursor';
 tip.textContent=tool==='zone'?(picked?'再点一次，确定区域另一边界':'在图上点击上下边界 · 自由取价'):(picked?'已选 '+picked.date+' · 再点一根完成连线':'点选两根不同的 K 线 · Esc 退出');
 $('#undo').disabled=!picked&&!state.chart.drawings.length;
 $('#clear').disabled=!state.chart.drawings.length&&!picked;
 $('#manualAudit').hidden=!state.chart.drawings.length;
 $('#snap').disabled=tool==='zone';
}
function visibleDrawing(d){
 const r=state.chart;
 return (!d.created_asof||d.created_asof<=r.asof)&&d.points.every(p=>r.bars.some(b=>b.date===p.date))
}
function redraw(){
 const r=state.chart;
 r.drawings=state.query.drawings.filter(visibleDrawing);
 r.view=state.query.view;
 drawPlot(r);saveDraft()
}
function addPoint(point){
 if(!picked){picked=point;redraw();return}
 if(picked.date===point.date&&tool==='line'){toast('请选择另一根不同的 K 线。');return}
 if(state.query.drawings.length>=100){toast('已达 100 组标注，请先撤销或清理。');return}
 const pts=[picked,point].sort((a,b)=>a.date.localeCompare(b.date));
 state.query.drawings.push({type:tool,points:pts,created_asof:state.chart.asof});picked=null;tool='cursor';redraw();
 toast('手绘已保存到当前标的草稿。')
}
function nextDay(s,n=7){
 const d=new Date(s+'T12:00:00Z');d.setUTCDate(d.getUTCDate()+n);return d.toISOString().slice(0,10)
}
function decide(){
 const q=state.query;
 modal('记录当时的判断',`<form id="decisionForm" class="stack">
 <div class="hint">${esc(state.chart.instrument.name)} · 截至 ${q.asof} · ${timeLabel()}线。提交时一并保存当前图、标注、规则和行情快照。</div>
 <label class="field">我的预期<input name="label" required maxlength="160" placeholder="例如，低点抬高的结构可能延续"></label>
 <label class="field">依据<textarea required name="reason" maxlength="2000" placeholder="我看到了什么？为什么选这两个点？"></textarea></label>
 <label class="field">反证或失效条件<textarea required name="counter" maxlength="2000" placeholder="哪一种变化会推翻我的判断？"></textarea></label>
 <div class="grid2 form-grid"><label class="field">计划复查日<input type="date" required name="due" min="${nextDay(q.asof,1)}" value="${nextDay(q.asof)}"></label>
 <label class="field">上涨概率 · 可选<select name="up_probability" aria-describedby="probabilityRule"><option value="">只记录想法</option>${[10,20,30,40,50,60,70,80,90].map(p=>option(p,p+'%'+(p===50?' · 各半':''))).join('')}</select></label></div>
 <small id="probabilityRule">到复查日或之后首个完整周期，收盘值高于当前 ${fmt(state.chart.bars.at(-1).close,4)} 的可能性有多大？持平算未涨。保存复查后可在研究档案看统计。</small>
 <div class="actions end"><button class="primary" type="submit">${icon('lock-keyhole')}保存判断与快照</button></div></form>`);
 on('#decisionForm',async e=>{
  e.preventDefault();
  const form=e.currentTarget;const fields=Object.fromEntries(new FormData(form));
  const b=$('button',form);b.disabled=true;
  try{
   const r=await api('decide',{request:query(),...fields});
   await refreshHome();closeModal();toast('已保存到研究档案 · '+r.day);
   if(!q.freeze||q.freeze>q.asof){q.freeze=q.asof;await loadChart()}
   else drawNotes()
  }finally{b.disabled=false}
 },'submit')
}
function parameters(){
 const q=state.query;
 modal('选点和指标参数',`<form id="setParams" class="stack">
 <div class="grid2 form-grid">
 <label class="field">选点依据<select name="basis">${[['wick','影线极值'],['body','实体边缘'],['close','收盘']].map(([k,v])=>option(k,v,q.basis)).join('')}</select></label>
 <label class="field">左右确认根数<input type="number" name="radius" min="1" max="30" value="${q.radius}" required></label>
 <label class="field">布林周期<input type="number" min="2" max="500" name="boll_n" value="${q.boll_n}" required></label>
 <label class="field">总体标准差倍数<input type="number" min="0.01" max="20" step="any" name="boll_k" value="${q.boll_k}" required></label>
 <label class="field">水平区容差（%）<input type="number" min="0" max="30" step="any" name="zone_pct" value="${q.zone_pct}" required></label>
 </div>
 <p class="hint">选点需严格低于或高于左右样本，最早在右侧最后一根收盘后确认。仅净值或点位的序列始终按收盘判断。修改参数会重新计算本次候选，原有档案保持不变。</p>
 <button class="primary">应用并重算</button></form>`);
 on('#setParams',e=>{e.preventDefault();const p=Object.fromEntries(new FormData(e.currentTarget));for(const k in p)if(k!=='basis')p[k]=+p[k];closeModal();return loadChart(p)},'submit')
}
let labVersion=0;
async function examples(horizon=5,key){
 const current=++labVersion, q=state.query, r=state.chart;
 modal('历史检验 · 按信号确认日统计','<div class="loading" id="loadingLab">正在按当时可见记录逐项检验…</div>',true);
 const {symbol,period,revision,asof,radius,basis}=q;
 let lab;
 try{lab=await api('examples',{symbol,period,revision,asof,radius,basis,horizon,limit:5})}
 catch(e){if($('#loadingLab'))$('#loadingLab').textContent=e.message;return}
 if(current!==labVersion||state.page!=='chart'||!$('#modal').open||!$('#loadingLab'))return;
 const rows=lab.rows;
 let selected=rows.find(x=>x.key===(key||q.side))?.key||rows[0].key;
 modal('历史检验 · 按信号确认日统计',`<div class="stack">
 <div class="between"><div>${esc(r.instrument.name)}　·　${lab.asof}　·　${lab.visible} 根${timeLabel()}线</div>
 <label class="row">确认后看<select id="horizon" class="compact">${[1,3,5,10,20,60].map(n=>option(n,n+' 根',horizon)).join('')}</select></label></div>
 <div class="hint">${esc(lab.note)}</div>
 <div class="table-wrap lab-table"><table><thead><tr><th>点击查看案例</th><th>完整</th><th>待揭晓</th><th>涨 / 跌 / 平</th><th>涨跌中位数</th><th>后续失效 / 可跟踪</th></tr></thead><tbody>
 ${rows.map(x=>`<tr data-event="${x.key}"><td><button class="text-link">${esc(x.label)}</button></td><td>${x.complete}</td><td>${x.pending}</td><td>${x.rising} / ${x.falling} / ${x.flat}</td><td class="${tone(x.median_pct)}">${pct(x.median_pct)}</td><td>${x.failed==null?'—':x.failed+' / '+x.eligible}</td></tr>`).join('')}</tbody></table></div>
 <div id="exampleList" class="stack"></div>
 <small>${lab.warnings.map(esc).join(' ')}</small></div>`,true);
 function show(){
  const x=rows.find(v=>v.key===selected)||rows[0];
  $$('[data-event]').forEach(t=>t.classList.toggle('chosen',t.dataset.event===x.key));
  $('#exampleList').innerHTML=`<div><h3>${esc(x.label)}</h3><p>${esc(x.rule)}</p></div>
   <div class="success">${esc(x.conclusion)}<br>仅保留互不重叠的观察区间，剩 ${x.nonoverlap.count} 次，涨跌中位数 ${pct(x.nonoverlap.median_pct)}。</div>
   <div>${x.cases.map((v,i)=>`<div class="signal-row">
   <div><b>${v.confirmed}　·　${esc(v.status)}</b><p>${esc(v.reason)}</p>
   <small>${v.invalid_date?(v.immediate?'确认时已失效':'首次失效 '+v.invalid_date)+'　·　':''}${v.end_date?'到 '+v.end_date+'　'+pct(v.change_pct):'只看到 '+v.observed+' 根，尚未纳入完整样本'}</small></div>
   <button class="ghost small-btn" data-replay="${i}">从确认日回放 ${icon('arrow-right',14)}</button></div>`).join('')||empty('当前范围还没有已确认的样本。')}</div>`;
  icons()
 }
 on('#exampleList',e=>{
  const b=e.target.closest('[data-replay]');if(!b)return;
  const v=rows.find(x=>x.key===selected).cases[+b.dataset.replay];
  const back=state.query.returnTo||structuredClone(state.query);
  state.query={...initial(),...v.replay,returnTo:back,tab:v.replay.view.side?'evidence':'indicators'};
  state.symbol=v.replay.symbol;go('chart')
 });
 on('.lab-table',e=>{const b=e.target.closest('[data-event]');if(b){selected=b.dataset.event;show();$('#exampleList').scrollIntoView({block:'nearest'})}});
 on('#horizon',e=>examples(+e.target.value,selected),'change');show()
}

function drawNotes(){
 const recent=state.home.notes.filter(x=>x.symbol===state.symbol&&x.day<=state.chart.asof&&x.kind==='decision');
 $('#chartNotes').innerHTML=recent.slice(0,3).map(n=>noteRow({...n,reviewed:false,due:null})).join('')||
  `<p class="muted-line">先写下预期、理由和反证，复查时再对照当时的图。你的判断只保存在本机。</p>`
}
function controls(){
 const q=state.query,r=state.chart;
 on('#practice',resetPractice);on('#symbolBtn',()=>window.dispatchEvent(new Event('stock-search')));
 on('#toLatest',async()=>{await refreshHome();await loadChart({asof:null,freeze:null,revision:null,returnTo:null},0,true)});
 on('#returnStudy',()=>{state.query=q.returnTo;state.symbol=state.query.symbol;go('chart')});
 on('#starBtn',async()=>{
  await api('watch',{symbol:q.symbol});await refreshHome();
  $('#starBtn').classList.toggle('starred',state.home.watch.includes(q.symbol));
  const title=state.home.watch.includes(q.symbol)?'取消关注':'加入关注';$('#starBtn').title=title;$('#starBtn').setAttribute('aria-label',title)
 });
 on('#sourceInfo',()=>{
  const m=r.instrument;
  modal('图表数据与计算口径',`<div class="stack"><h3>${esc(m.id)}　${esc(m.name)}</h3><p>${esc(m.provider)} · ${esc(m.basis)} · 单位 ${esc(m.unit)}。实际末条 ${r.actual}，共 ${r.bars.length} 根。</p><p>${esc(m.disclosure)} ${esc(m.note)}</p>
   <p>模型 ${esc(r.version)}　·　序列版本 ${r.revision}　·　成交量按来源原值展示</p>
   <code>${m.data_version}</code>${m.url?link(m.url,'原始来源'):''}
   <button class="ghost" data-go="sources">管理本机数据</button></div>`)
 });
 on('#exportChart',()=>exportResearch('chart',query()));
 on('#manualAudit',async()=>{
   const id=serial, r=await api('chart',query());
   if(id!==serial||state.page!=='chart')return;
   modal('核对手绘 · '+r.actual,`<div class="stack">
    <p class="hint">用当前选点规则核对作画时已确认的拐点。自定价格也能画线。先选定你想验证的方向，避免揭晓后改口径。作画日期是回放观察日。</p>
    <div id="auditSide" class="seg"><button data-check="support">按支撑核对</button><button data-check="resistance">按压力核对</button></div>
    <div id="auditBody" class="stack"></div></div>`,true);
   const show=side=>{
    $$('#auditSide button').forEach(b=>{b.classList.toggle('active',b.dataset.check===side);b.setAttribute('aria-pressed',String(b.dataset.check===side))});
    $('#auditBody').innerHTML=manualCards(r.manual_checks,side)
   };
   on('#auditSide',e=>{const b=e.target.closest('[data-check]');if(b)show(b.dataset.check)});
   show(q.side)
 });
 on('#decide',decide);on('#params',parameters);
 on('#demonstrate',()=>loadChart({view:{...q.view,show_auto:!q.view.show_auto},tab:'evidence'}));
 on('#showDemo',()=>$('#demonstrate').click());
 on('#zones',e=>loadChart({view:{...q.view,show_zones:e.target.checked}}),'change');
 on('#cases',()=>examples());on('#learnMore',()=>{state.learnTopic='画线';go('learning')});
 segAction('side',side=>loadChart({side}));segAction('guideTab',tab=>loadChart({tab}));
 segAction('layer',layer=>loadChart({view:{...q.view,layer},tab:layer==='bare'?q.tab:'indicators'}));
 segAction('period',period=>{
  if(q.period===period)return;
  return loadChart({period,drawings:q.other||[],other:q.drawings},0,true)
 });
 on('#osc',e=>loadChart({view:{...q.view,oscillator:e.target.value},tab:'indicators'}),'change');
 on('#tools',e=>{const btn=e.target.closest('[data-draw]');if(!btn)return;
  const key=btn.dataset.draw;tool=key===tool?'cursor':key;picked=null;redraw()});
 on('#snap',e=>{q.snap=e.target.value;picked=null;redraw()},'change');
 on('#clear',()=>{q.drawings=q.drawings.filter(d=>!visibleDrawing(d));picked=null;tool='cursor';redraw()});
 on('#undo',()=>{
   if(picked)picked=null;
   else {const i=q.drawings.findLastIndex(visibleDrawing);if(i>=0)q.drawings.splice(i,1)}
   redraw()
 });
 on('#zoomReset',()=>{delete q.view.viewport_end;q.view.window=65;redraw()});
 on('#windowFocus',()=>{delete q.view.viewport_end;redraw()});
 on('#asof',e=>{const asof=e.target.value;if(!asof)return;return loadChart({asof},0,true)},'change');
 on('#lock',()=>loadChart({freeze:q.freeze&&q.freeze<=q.asof?null:q.asof}));
 for(const [selector,n] of Object.entries({'#back5':-5,'#back':-1,'#step':1,'#fast5':5})){
  on(selector,()=>loadChart({},n,true))
 }
 on('#resetLesson',resetPractice);on('#compareChart',()=>go('strategy'));on('#extraLesson',()=>{state.learnTopic='画线';go('learning')});
}
function paint(r){
 disposePlots();
 const main=$('#main');
 main.innerHTML=`${chartHeader(r)}<div class="research-grid">${board(r)}${guide(r)}</div>
 ${r.warnings.length?`<div class="chart-warnings">${r.warnings.map(m=>`<span>${icon('info',14)} ${esc(m)}</span>`).join('')}</div>`:''}
 <div class="below-chart grid2">
 <section class="panel"><div class="panel-head"><h3>当前标的 · 判断记录</h3><button class="text-link" data-go="records">研究档案 ${icon('arrow-right',14)}</button></div><div id="chartNotes"></div></section>
 <section class="panel"><div class="panel-head"><h3>下一步</h3><button class="text-link" id="resetLesson">重置画线练习 ${icon('rotate-ccw',14)}</button></div><div class="actions">${button('compareChart','同预算实验','flask-conical')}${button('extraLesson','回听画线课','headphones')}${r.instrument.id===CASE?'':button('toLatest','读至本地最新','skip-forward')}</div></section>
 </div><p class="footline">${icon('shield-check',14)} 仅显示截止日可见的样本　·　历史事后重建　·　候选线用于检验假设</p>`;
 controls();drawNotes();icons();drawPlot(r);
}
async function loadChart(change={},step=0,refit=false){
 const requestId=++serial, q=state.query,prior={...q};
 Object.assign(q,change);busy=true;$('#main').setAttribute('aria-busy','true');
 if(refit){q.view={...q.view};delete q.view.viewport_end}
 const input=query();
 try{
  const r=await api('chart',{...input,step});
  if(requestId!==serial||state.page!=='chart')return;
  if(step&&r.asof===prior.asof)toast('已到该版本的可用数据边界。');
  q.asof=r.asof;q.revision=r.revision; // 仅按当前可见日显示，保留用户上次冻结点。
  if(r.kind==='nav'){if(q.snap!=='free')q.snap='close';if(q.view.oscillator==='kdj')q.view.oscillator='macd'}
  picked=null;tool='cursor';
  state.chart=r;paint(r);saveDraft()
 }catch(e){
  if(requestId===serial){
   state.query=prior;
   const day=$('#asof');if(day&&prior.asof)day.value=prior.asof
  }
  throw e
 }finally{if(requestId===serial){busy=false;$('#main').removeAttribute('aria-busy')}}
}
export async function chartPage(){
 if(!state.query)state.query=initial();
 state.query={...initial(),...state.query,view:{...viewDefault(),...state.query.view}};
 if(['support','resistance'].includes(state.query.view.side)){state.query.side=state.query.view.side;delete state.query.view.side}
 state.symbol=state.query.symbol;
 const working=state.query;
 const keyboard=guard(e=>{
  if($('#modal').open||e.ctrlKey||e.altKey||e.metaKey||e.target.closest('input,select,textarea,button'))return;
  if(e.key==='Escape'){picked=null;tool='cursor';redraw()}
  if(['ArrowLeft','ArrowRight'].includes(e.key)&&!busy){e.preventDefault();return loadChart({},(e.key==='ArrowLeft'?-1:1)*(e.shiftKey?5:1),true)}
 });
 document.addEventListener('keydown',keyboard);
 state.cleanup.push(()=>{
  serial++;busy=false;document.removeEventListener('keydown',keyboard);
  if(zoomSave!==null){clearTimeout(zoomSave);zoomSave=null;if(working===state.query)saveDraft()}
 });
 await loadChart()
}

export function manualCards(checks,side='support'){
 return (checks||[]).map(c=>{
  const t=c.tests[side],p=t.first_probe;
  return `<section class="manual-check panel stack"><div class="between"><h3>手绘 ${c.number} · ${c.type==='line'?'两点线':'水平区'} · ${labels[side]}</h3><small>作画 ${c.created_asof||'未记'}　·　观察到 ${c.checked_to}</small></div>
   <p>${esc(c.geometry)} 用${esc(c.basis_label)}左右各 ${c.radius} 根核对。</p>
   <div class="grid2">${c.anchors.map((p,i)=>`<div class="hint"><b>${'AB'[i]}　${p.date}　${fmt(p.price,5)}</b><br>
    ${esc(p.label)}　·　${p.confirmed.length?p.confirmed.map(x=>x.confirmed+' 确认'+x.label).join('，'):'作画时没有对应的已确认拐点'}</div>`).join('')}</div>
   ${c.warning?`<p class="warn">${esc(c.warning)}</p>`:''}
   <div class="between"><b>当前边界　${fmt(t.value,5)}</b><small>${esc(t.rule)}</small></div>
   <div class="${t.invalid?'warn':'hint'}">${esc(t.summary)}${p?` ${p.date} 盘中越过 ${fmt(p.value,5)}，收盘 ${fmt(p.close,5)} 未越界。`:''}</div>
  </section>`
 }).join('')
}
