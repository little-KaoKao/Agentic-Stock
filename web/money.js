import { api, esc, fmt, pct, tone, icon, icons, toast, state, modal, closeModal, guard,
  metric, wait, plot, axis, color, tooltip, option, disposePlots } from './lib.js';

const SAMPLE = 'SZ.ETF.159770.CASE';
const part = (el, selector) => el.querySelector(selector);
const usable = n => typeof n === 'number' && Number.isFinite(n);
const num = (n, places = 2, signed = false) => usable(n) ? fmt(n, places, signed) : '—';
const price = n => usable(n) ? fmt(n, 6).replace(/(\.\d{3}\d*?)0+$/, '$1') : '—';
const qty = n => usable(n) ? fmt(n, 6).replace(/\.?0+$/, '') : '—';
const rate = n => usable(n) ? pct(n, 2) : '—';
const sign = n => usable(n) ? tone(n) : '';
const signed = n => `<b class="${sign(n)}">${num(n, 2, true)}</b>`;
const notice = (text, warn = false) => `<div class="${warn ? 'warn' : 'hint'} money-note">
  ${icon(warn ? 'triangle-alert' : 'info', 16)}<span>${esc(text)}</span></div>`;
const heading = (title, hint = '', extra = '') => `
  <div class="money-head"><div><h2>${esc(title)}</h2>${hint ? `<p>${esc(hint)}</p>` : ''}</div>${extra}</div>`;
const blank = text => `<div class="money-empty">${esc(text)}</div>`;
const templates = () => `<div class="actions money-links">
  <a href="/templates/portfolio.csv" download>${icon('file-down')} 空白模板</a>
  <a href="/templates/portfolio-sample.csv" download>${icon('file-spreadsheet')} 虚拟样例 CSV</a></div>`;

function mount(id) {
  const main = document.querySelector('#main');
  main.innerHTML = `<div class="money stack" data-money="${id}" aria-live="polite"></div>`;
  return main.firstElementChild;
}

function on(root, selector, action, event = 'click') {
  const el = part(root, selector);
  if (!el) return;
  el.addEventListener(event, guard(async e => {
    if (el.disabled) return;
    const lock = el.matches('button');
    if (lock) el.disabled = true;
    try { await action(e, el); }
    finally { if (lock) el.disabled = false; }
  }));
}

function table(labels, rows, empty = '暂无记录') {
  if (!rows.length) return blank(empty);
  return `<div class="table-wrap money-table" tabindex="0" role="region" aria-label="${esc(labels[0])}明细">
    <table><thead><tr>${labels.map(s => `<th scope="col">${esc(s)}</th>`).join('')}</tr></thead>
    <tbody>${rows.join('')}</tbody></table></div>`;
}

function listTable(node, rows, labels, renderRow, filters = null, per = 10) {
  const items = [...rows].reverse();
  const kinds = filters ? Array.from(new Set(items.map(filters))) : [];
  let page = 0, kind = '';
  node.innerHTML = `${kinds.length > 1 ? `<div class="money-tools">
    <label>筛选 <select data-filter aria-label="流水类型">
      <option value="">全部类型</option>${kinds.map(k => `<option>${esc(k)}</option>`).join('')}
    </select></label></div>` : ''}<div data-content></div><div data-pager class="money-pager"></div>`;
  function render() {
    const matches = kind ? items.filter(row => filters(row) === kind) : items;
    const total = Math.max(1, Math.ceil(matches.length / per));
    page = Math.min(Math.max(0, page), total - 1);
    part(node, '[data-content]').innerHTML = table(labels, matches.slice(page * per, (page + 1) * per).map(renderRow));
    const pager = part(node, '[data-pager]');
    pager.innerHTML = total === 1 ? '' : `<span>${matches.length} 条 · 第 ${page + 1} / ${total} 页</span>
      <button class="ghost" data-prev ${!page ? 'disabled' : ''}>上一页</button>
      <button class="ghost" data-next ${page >= total - 1 ? 'disabled' : ''}>下一页</button>`;
    on(pager, '[data-prev]', () => { page--; render(); });
    on(pager, '[data-next]', () => { page++; render(); });
  }
  on(node, '[data-filter]', e => { kind = e.target.value; page = 0; render(); }, 'change');
  render();
}

const bookEntry = () => `
  <header class="page-head">
    <div><h1>持仓账本</h1><p>用已确认的流水核对现金、持有份额与真实盈亏。</p></div>
    ${templates()}
  </header>
  <div class="grid2 money-choice">
    <section class="panel money-choice-demo">
      <div class="money-stamp">${icon('book-open', 23)}</div>
      <h2>先看虚拟样例</h2>
      <p>用两只虚拟产品练习读账。看看一次分红、一次部分赎回，如何影响现金和剩余成本。</p>
      <div class="actions"><button class="primary" data-demo>查看虚拟样例 ${icon('arrow-right')}</button>
      <span class="muted">只读 · 与个人数据隔离</span></div>
    </section>
    <section class="panel">
      <div class="money-stamp">${icon('wallet', 23)}</div>
      <h2>个人账本</h2>
      <p>只读取你在本机确认导入的 CSV。可以先预览逐行校验和试算结果，再决定是否入账。</p>
      <div class="actions"><button class="ghost" data-personal>打开个人账本 ${icon('arrow-right')}</button></div>
    </section>
  </div>
  ${notice('这里不连接证券或银行账户。导入前去除姓名、证件、账号和联系方式。个人账本保存在本机项目目录，未额外加密。')}
  ${formatHelp()}`;

function formatHelp() {
  return `<details class="panel money-help">
    <summary>怎样填写持仓 CSV</summary>
    <p>请使用 UTF-8 文件，保留模板的九个表头。先入金，再按确认日期从早到晚排列，同日按行顺序记账。流水号不能复用，前缀 DEMO- 仅用于隔离的样例。</p>
    <ul>
      <li>标的采用完整身份，例如 OF.FUND.460300.A、SH.ETF.510300，保留前导零和份额类别。</li>
      <li>入金、出金与独立费用只填流水号、日期、类型和金额，数值填正数。</li>
      <li>申购填净买入额，赎回和分红填扣费前金额。费用另列，无费用也要填 0。申购或赎回另填确认份额。</li>
      <li>估值填代码、名称和当日单位净值或原始市价，金额和费用留空。要核算总资产，同一天需为每项在持产品分别估值。</li>
      <li>持有成本含申购费。部分赎回按移动平均成本计算。现金分红若再投，分别记录一次分红和一次申购。</li>
    </ul>${templates()}</details>`;
}

function positions(data) {
  const rows = data.positions.map(p => `<tr>
    <td><b>${esc(p.name)}</b><small>${esc(p.code)}</small></td>
    <td>${qty(p.units)}</td><td>${num(p.cost)}</td><td>${price(p.avg_cost)}</td>
    <td>${p.closed ? '已结清' : usable(p.price) ? price(p.price) : '缺估值'}
      <small>${p.price_date ? esc((usable(p.price) ? '' : '上次 ') + p.price_date) : ''}</small></td>
    <td>${num(p.market)}</td><td>${signed(p.realized)}</td>
    <td>${signed(p.unrealized)}</td><td>${num(p.dividends)}</td>
  </tr>`);
  return table(['产品与类别', '持有份额', '持有成本', '均摊成本', '价格 / 净值', '持仓市值', '已实现', '未实现', '分红'], rows,
    '尚无申购流水。现金和入金可在下方明细中查看。');
}

function composition(data) {
  if (!usable(data.assets) || data.assets <= 0) {
    const missing = data.positions.filter(p => !p.closed && !usable(p.price)).map(p => p.name).join('、');
    return blank(missing ? `请为 ${missing} 补充同日估值。` : '待总资产可计算后展示构成。');
  }
  const parts = data.positions.filter(p => p.market > 0)
    .sort((a, b) => b.market - a.market).map(p => ({name: p.name, value: p.market}));
  if (parts.length > 5) {
    const rest = parts.splice(4);
    parts.push({ name: `其他 ${rest.length} 只产品`, value: rest.reduce((s, a) => s + a.value, 0) });
  }
  parts.push({ name: '现金', value: data.cash });
  const palette = ['#137969', '#5286a5', '#b38749', '#7a76af', '#71828c', '#b8c7cc'];
  const tint = i => i === parts.length - 1 ? '#a3b6bf' : palette[i];
  return `<div class="money-bar" aria-hidden="true">${parts.map((p, i) =>
    `<i style="width:${p.value / data.assets * 100}%;background:${tint(i)}"></i>`).join('')}</div>
    <div class="money-breakdown">${parts.map((p, i) => `<div>
      <span><i class="money-dot" style="background:${tint(i)}"></i>${esc(p.name)}</span>
      <b>${num(p.value)}</b><span>${num(p.value / data.assets * 100, 1)}%</span></div>`).join('')}</div>`;
}

function reconciliation(data) {
  return `<div class="money-sums">
    <div><span>累计净入金</span><b>${num(data.net_deposits)}</b></div>
    <div><span>已实现盈亏</span>${signed(data.realized)}</div>
    <div><span>未实现盈亏</span>${signed(data.unrealized)}</div>
    <div><span>期末总资产</span><b>${num(data.assets)}</b></div>
    <small>累计分红 ${num(data.dividends)} 元，费用 ${num(data.fees)} 元，均已计入。资产等于净入金与两项盈亏之和。</small>
  </div>`;
}

function flowRow(r) {
  return `<tr>
    <td>${esc(r.date)}<small title="${esc(r.id)}">${r.source ? esc(r.source.provider) + ' · v' + esc(r.source.revision) : esc(r.id)}</small></td><td>${esc(r.action)}</td>
    <td>${esc(r.name || '账户现金')}<small>${esc(r.code)}</small></td>
    <td>${r.units ? qty(r.units) : '—'}</td>
    <td>${r.action === '估值' ? price(r.price) : num(r.amount)}</td>
    <td>${num(r.fee)}</td><td>${num(r.cash)}</td><td>${qty(r.holding_units)}</td>
    <td>${r.realized ? signed(r.realized) : '—'}</td></tr>`;
}

function snapshotBody(data, dated) {
  const history = !data.sample && data.batches.length ? `
    <section class="panel">${heading('已生效的导入批次', '可按从新到旧的顺序撤销。撤销后原始行仍保留在本地审计记录中。')}
      ${table(['导入时间', '本批新增', '批次标识', '操作'], data.batches.map(b => `<tr>
        <td>${esc(b.created.replace('T', ' ').slice(0,19))}</td><td>${b.count} 条</td>
        <td><code>${esc(b.id.slice(0,12))}</code></td>
        <td>${b.can_undo ? `<button class="ghost" data-undo>撤销最近一批</button>` : '—'}</td></tr>`))}
    </section>` : '';
  return `<div class="page-head"><div><h1>持仓账本</h1>
    <p>${esc(data.label)} · ${data.asof ? '截至 ' + esc(data.asof) : '尚无流水'} · 人民币元</p></div>
    <div class="actions">
      <button class="ghost" data-exit>${icon('arrow-left')} 选择账本</button>
      ${!data.sample && !dated && data.positions.some(p => !p.closed)
        ? `<button class="ghost" data-mark>${icon('calculator')} 本地估值</button>` : ''}
      ${data.sample ? '<span class="chip">只读样例</span>' : dated ? '' :
        `<button class="primary" data-import>${icon('file-up')} 导入流水</button>
        <input hidden data-csv type="file" accept=".csv,text/csv">`}
    </div></div>
    ${data.sample ? notice('虚拟样例里的标的、金额与收益只用于读账练习。个人账本没有写入这些记录。') : ''}
    <div class="actions money-dates">
      <label class="field">历史截止日<input data-asof type="date" max="${esc(state.home.today)}"
        value="${esc(data.asof || '')}"></label>
      <button class="ghost" data-look>查看当日账本</button>
      ${dated ? '<button class="ghost" data-current>回到最新</button>' : ''}
      <span class="muted">${data.count} 条确认流水 · ${dated ? '历史只读' : '按最近流水日估值'}</span>
    </div>
    ${data.warnings.filter(w => !w.startsWith('虚拟样例')).map(w => notice(w, !!data.missing.length)).join('')}
    ${data.count ? `
    <div class="metrics money-metrics">
      ${metric('总资产', num(data.assets), '持有市值加现金')}
      ${metric('可用现金', num(data.cash), '仅按已确认流水')}
      ${metric('累计盈亏', num(data.profit, 2, true), '已扣费用，含分红', sign(data.profit))}
      ${metric('资金加权年化', rate(data.xirr_pct), 'XIRR · 按实际入金日', sign(data.xirr_pct))}
    </div>
    <div class="grid2">
      <section class="panel">${heading('资产构成', '持有市值与可用现金的占比')}${composition(data)}</section>
      <section class="panel">${heading('盈亏核对', '以实际投入与取出的差额为起点')}${reconciliation(data)}</section>
    </div>
    <section class="panel">${heading('持有与成本', data.method)}${positions(data)}</section>
    <section class="panel">${heading('逐笔流水', '最新在前。金额列在估值行显示每份价格，其余行显示不含费金额。')}
      <div data-flows></div></section>
    ` : ''}
    ${history}${formatHelp()}`;
}

function confirmation(title, body, confirmName, submit, danger = false) {
  modal(title, `<div class="money stack" data-approval>
    ${body}<div class="actions money-confirm"><button class="ghost" data-cancel>取消</button>
      ${submit ? `<button class="${danger ? 'danger' : 'primary'}" data-agree>${esc(confirmName)}</button>` : ''}
    </div></div>`, true);
  const dialog = document.querySelector('#modal');
  const approval = part(dialog, '[data-approval]');
  // Native close events are queued. A rapid second upload can already have
  // opened a new dialog by the time the previous event is delivered.
  function clearPrivatePreview() {
    if (approval.isConnected && dialog.open) return;
    approval.remove();
    dialog.removeEventListener('close', clearPrivatePreview);
  }
  dialog.addEventListener('close', clearPrivatePreview);
  on(approval, '[data-cancel]', closeModal);
  on(approval, '[data-agree]', async () => {
    await submit();
    if (approval.isConnected) closeModal();
  });
}

async function upload(port, file, show) {
  if (!file) return;
  if (file.size > 4900000) throw new Error('上传文件过大，请按日期拆成小于 4.9 MB 的 CSV。');
  let text;
  try {
    text = new TextDecoder('utf-8', {fatal: true}).decode(await file.arrayBuffer());
  } catch {
    throw new Error('无法读取文件，请另存为 UTF-8 编码的 CSV。');
  }
  if (new Blob([JSON.stringify({text})]).size > 4990000) {
    throw new Error('CSV 转换后超过请求大小限制。请按日期分批导入。');
  }
  const result = await api('portfolio', {action: 'preview', text});
  if (!port.isConnected) return;
  const preview = result.projected;
  const body = `
    <div class="row"><span class="chip">仅预览 · 尚未写入</span><b>${esc(file.name)}</b></div>
    <div class="metrics">
      ${metric('读取行数', num(result.count, 0))}${metric('可新增', num(result.added, 0))}
      ${metric('重复跳过', num(result.duplicates, 0))}${metric('发现问题', num(result.errors.length, 0))}
    </div>
    ${result.ok ? `
      ${notice(result.added ? '下方为导入后的预估结果，确认前请核对。重复的流水号和内容不会再次入账。' : '这些流水已经存在，不需要再次导入。')}
      <div class="metrics">
        ${metric('试算现金', num(preview.cash))}${metric('试算市值', num(preview.market))}
        ${metric('试算总资产', num(preview.assets))}
      </div>
      ${preview.warnings.map(w => notice(w, !!preview.missing.length)).join('')}
      ${result.added ? `<h3>新增流水${result.truncated ? ' · 前 100 条' : ''}</h3>
        ${table(['行号', '日期', '类型', '标的', '份额', '金额', '费用', '净值'], result.rows.map(r => `
          <tr><td>${r.line}</td><td>${esc(r.date)}</td><td>${esc(r.action)}</td>
          <td>${esc(r.code || '账户现金')}</td><td>${esc(r.units || '—')}</td>
          <td>${esc(r.amount || '—')}</td><td>${esc(r.fee || '—')}</td><td>${esc(r.price || '—')}</td></tr>`))}
        ${notice('将写入个人账本。日后只能从最近一批开始撤销，原始行仍留作本机审计。')}` : ''}
    ` : `
      ${notice('本批未通过，原有账本保持不变。请按行号修正后重新选择文件。', true)}
      ${table(['源文件行号', '问题'], result.errors.map(e => `<tr><td>第 ${e.line} 行</td><td>${esc(e.message)}</td></tr>`))}
      ${templates()}`}`;
  confirmation('预览个人流水', body, `确认写入 ${result.added} 条`, result.ok && result.added ? async () => {
    if (!port.isConnected) throw new Error('账本页面已切换，请重新预览。');
    const updated = await api('portfolio', {action: 'commit', text, digest: result.digest});
    if (port.isConnected) show(updated, false);
    toast(`已新增 ${updated.added} 条流水，跳过 ${updated.duplicates} 条重复记录。`);
  } : null);
}

function markDialog(port, data, show) {
  const held = data.positions.filter(p => !p.closed).map(p => p.code);
  const available = state.home.symbols.filter(s => held.includes(s.id) && ['nav','raw'].includes(s.adjustment));
  const last = available.map(s => s.last).filter(d => d >= data.asof && d <= state.home.today).sort()[0];
  confirmation('用本机价格追加估值', `
    <p>只读取已经保存在工作台的行情或单位净值，不向外部发送持仓代码。请先核对截至估值日的全部申赎、分红和费用。</p>
    <div class="actions money-dates">
      <label class="field">估值日期<input type="date" data-mark-date value="${esc(last || data.asof)}"
        min="${esc(data.asof)}" max="${esc(state.home.today)}" required></label>
      <button class="ghost" data-check-prices>${icon('search')} 预览当日估值</button>
    </div>
    <div data-mark-preview>${notice('只用所选日的不复权 ETF 收盘价或场外单位净值，缺少时留空。已有估值不会覆盖。')}</div>`,
    '', null);
  const approval = document.querySelector('#dialogBody [data-approval]');
  const date = part(approval, '[data-mark-date]');
  const content = part(approval, '[data-mark-preview]');
  date.addEventListener('input', () => {content.replaceChildren();});
  on(approval, '[data-check-prices]', async () => {
    if (!date.reportValidity()) return;
    const stamp = date.value;
    content.innerHTML = wait('检查本机精确日期与份额类别…');
    let r;
    try { r = await api('portfolio', {action:'marks', asof:stamp}); }
    catch (e) { content.innerHTML = notice(e.message, true); return; }
    if (!approval.isConnected || date.value !== stamp) return;
    const rows = r.sources.map(s => `<tr>
      <td>${esc(s.name)}<small>${esc(s.code)}</small></td>
      <td>${esc(s.price)}</td>
      <td>${esc(s.provider)} · v${esc(s.revision)}<small>${esc(s.basis)}</small></td>
      <td>${esc(s.available_date || '事后重建')}</td></tr>`);
    content.innerHTML = `<div class="stack">
      ${r.existing.length ? notice(`保留已有当日估值 ${r.existing.length} 项。`) : ''}
      ${r.missing.length ? notice('下列产品缺少可用价格，整户总资产和 XIRR 仍将留空。', true) +
        table(['未匹配的标的','原因'], r.missing.map(v => `<tr><td>${esc(v.code)}</td><td>${esc(v.message)}</td></tr>`)) : ''}
      ${rows.length ? table(['产品 / 类别','当日价格','来源与口径','公布日'], rows) : blank('所选日期没有可追加的有效估值。')}
      ${r.sources.some(s=>s.distribution_event) ? notice('有产品出现分红或折算事件。请先确认对应流水完整。',true) : ''}
      ${r.errors.map(e => notice(e.message, true)).join('')}
      ${r.ok ? `<div class="metrics">
        ${metric('估值后市值',num(r.projected.market))}
        ${metric('估值后总资产',num(r.projected.assets))}
        ${metric('估值后累计盈亏',num(r.projected.profit,2,true),'',sign(r.projected.profit))}
      </div>
      <div class="actions"><button class="primary" data-post-prices>确认追加 ${r.added} 条估值</button>
        <small>可作为独立批次撤销。入账后只能继续追加同日或更晚的流水。</small></div>` : ''}
    </div>`;
    icons();
    on(content, '[data-post-prices]', async () => {
      if (stamp !== date.value || !port.isConnected) throw new Error('日期或账本已切换，请重新预览。');
      const posted = await api('portfolio', {action:'commit', text:r.text, digest:r.digest});
      if (approval.isConnected) closeModal();
      if (port.isConnected) show(posted,false);
      toast(`已追加 ${posted.added} 条估值，未更改现金和持有份额。`);
    });
  });
}

export async function portfolioPage() {
  const root = mount('portfolio');
  let request = 0;
  function choose() {
    request++;
    root.innerHTML = bookEntry();
    icons();
    on(root, '[data-demo]', () => load(true));
    on(root, '[data-personal]', () => load(false));
  }
  async function load(sample, asof = null) {
    const run = ++request;
    const data = await api('portfolio', {action: 'status', sample, asof});
    if (root.isConnected && request === run) show(data, !!asof);
  }
  function show(data, dated) {
    request++;
    root.innerHTML = `<div data-book class="stack">${snapshotBody(data, dated)}</div>`;
    const port = root.firstElementChild;
    icons();
    on(port, '[data-exit]', choose);
    on(port, '[data-look]', () => {
      const date = part(port, '[data-asof]');
      if (!date.value || !date.checkValidity()) throw new Error('请选择有效的历史日期。');
      return load(data.sample, date.value);
    });
    on(port, '[data-current]', () => load(data.sample));
    on(port, '[data-mark]', () => markDialog(port, data, show));
    on(port, '[data-import]', () => part(port, '[data-csv]').click());
    on(port, '[data-csv]', async (_, input) => {
      const file = input.files[0];
      input.value = '';
      const button = part(port, '[data-import]');
      button.disabled = true;
      try { await upload(port, file, show); } finally { button.disabled = false; }
    }, 'change');
    on(port, '[data-undo]', () => {
      const b = data.batches.find(b => b.can_undo);
      if (!b) return;
      confirmation('撤销最近一批导入', `
        <p>将从当前持仓计算中移除 ${esc(b.created.replace('T', ' ').slice(0,19))} 写入的 ${b.count} 条流水。</p>
        ${notice('撤销后重新计算现金、持仓与盈亏。本地保留批次审计记录，可用原 CSV 重新预览。', true)}`,
        '确认撤销这批流水', async () => {
          if (!port.isConnected) throw new Error('账本页面已切换。');
          const result = await api('portfolio', {action: 'undo', batch_id: b.id});
          if (port.isConnected) show(result, false);
          toast(`最近一批 ${b.count} 条流水已撤销。`);
        }, true);
    });
    if (data.count) listTable(part(port, '[data-flows]'), data.ledger,
      ['日期 / 流水号', '类型', '标的', '份额', '金额 / 净值', '费用', '剩余现金', '剩余份额', '本笔已实现'],
      flowRow, r => r.action);
  }
  choose();
}

function plotWeekly(node, data, mode = 'assets') {
  if (!node || !data.length) return;
  const isAssets = mode === 'assets';
  const rows = data.map(w => w.end);
  plot(node, {
    grid: {left: 12, right: isAssets ? 39 : 20, top: 40, bottom: 46, containLabel: true},
    legend: {right: 8, top: 2, itemWidth: 17, itemHeight: 6, textStyle:{color:'#537078'}},
    tooltip: {...tooltip, renderMode: 'richText', valueFormatter: n => num(n, 2, !isAssets) + ' 元'},
    xAxis: {...axis, type:'category', boundaryGap: !isAssets, data: rows, splitLine: {show: false}},
    yAxis: {...axis, type:'value', scale: true},
    dataZoom: rows.length > 6 ? [{type:'inside'}, {type:'slider', bottom: 4, height: 17,
      borderColor:'transparent', fillerColor:'#128a7718', showDetail: false}] : [],
    series: isAssets ? [
      {name:'期末资产', type:'line', data:data.map(w=>w.assets), color:color.green, showSymbol:rows.length < 3,
        lineStyle:{width:2.4}, areaStyle:{color:'rgba(10,119,106,.10)'}},
      {name:'累计入金', type:'line', data:data.map(w=>w.invested), color:color.gold, showSymbol:rows.length < 3,
        lineStyle:{type:'dashed', width:1.8}}
    ] : [
      {name:'剔除入金后的周盈亏', type:'bar', barMaxWidth:24,
        data:data.map(w=>({value:w.pnl, itemStyle:{color:w.pnl > 0 ? color.red : w.pnl < 0 ? color.green : '#a3b6bf'}}))}
    ],
  });
}

function weeklyRow(r) {
  return `<tr><td>${esc(r.week)}<small>${esc(r.start)} — ${esc(r.end)}</small></td>
    <td>${num(r.opening)}</td><td>${num(r.deposit)}</td><td>${num(r.assets)}</td>
    <td>${signed(r.pnl)}</td><td class="${sign(r.return_pct)}">${rate(r.return_pct)}</td>
    <td>${r.trades}</td><td>${num(r.fees)}</td><td>${num(r.cash)}</td></tr>`;
}

function orderRow(r) {
  return `<tr>
    <td>${esc(r.signal_date)}<small>${esc(r.signal_time)}</small></td><td>${esc(r.action)}</td>
    <td>${esc(r.status)}<small>${esc(r.execution_date || '未执行')} ${esc(r.execution_time || '')}</small></td>
    <td>${num(r.planned)}</td><td>${price(r.price)}</td><td>${r.quantity ? qty(r.quantity) : '—'}</td>
    <td>${num(r.fee)}</td><td>${num(r.cash)}</td><td><span class="money-cause">${esc(r.reason)}</span></td></tr>`;
}

function saveReport(result) {
  const blob = new Blob(['\ufeff', result.report], {type:'text/markdown;charset=utf-8'});
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = `模拟周报-${result.code}-${result.scenario}-${result.asof}.md`;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 15000);
}

const defaults = {budget: 1000, reserve: 30, window: 20, threshold: 8, fee: 0.05};
const paperChoice = {book: 'history', symbol: SAMPLE, scenario: 'main', chart: ''};

function paperFields(m, snap, clock) {
  const config = {...defaults, ...snap.params};
  const locked = snap.last_date ? 'disabled' : '';
  const minStart = m.first > '2024-01-01' ? m.first : '2024-01-01';
  return `<details class="money-settings" data-settings>
    <summary>${locked ? '查看当前规则' : '调整模拟规则'} · 每月 ${num(config.budget, 0)} 元 · 预留 ${num(config.reserve,1)}% ·
      较前 ${config.window} 期高点回撤 ${num(config.threshold, 1)}% 加仓</summary>
    <div class="money-inputs">
      ${clock ? '' : `<label class="field">起始日<input type="date" data-param="start" required
        value="${esc(snap.start || minStart)}" min="${esc(minStart)}" max="${esc(m.last)}" ${locked}></label>`}
      ${[
        ['budget','每月预算（元）',.01,100000000,.01], ['reserve','预留比例（%）',0,100,'any'],
        ['window','前高窗口（期）',1,5000,1], ['threshold','回撤阈值（%）',.0001,100,'any'],
        ['fee','买入费率（%）',0,100,'any'],
      ].map(([key,label,min,max,step]) => `<label class="field">${label}
        <input type="number" data-param="${key}" min="${min}" max="${max}" step="${step}"
          required value="${esc(config[key])}" ${locked}></label>`).join('')}
    </div>
    <p class="muted">${locked ? '已生效的订单和初始规则会保留，想改起点或参数请新建情景。' :
      '首次运行后锁定起点和规则。模拟价按来源选择，原始 ETF 行情每手 100 份，归一化练习允许碎份额。'}</p>
  </details>`;
}

function paperEntry(ctx, snap, cutoff) {
  const {m, clock, symbols, scenario} = ctx;
  const paused = snap.state === 'paused';
  const capped = cutoff && cutoff < m.last;
  const labels = {ready:'尚未启动', running:snap.scheduled ? '等待首个交易日' : '已记账',
    paused:'已暂停', frozen:'委托冻结'};
  const target = capped ? cutoff : m.last;
  const dates = !clock ? `<label class="field">推进至<input type="date" data-till value="${esc(target)}"
    min="${esc(snap.asof || (m.first > '2024-01-01' ? m.first : '2024-01-01'))}"
    max="${esc(target)}" required></label>` : '';
  const scenarios = Array.from(new Set(['main', ...(snap.scenarios || []), scenario]));
  const step = !clock && snap.next_date && snap.next_date <= target;
  const canUpdate = !clock && ['tencent', 'fund'].includes(m.source) && !capped;
  const frozen = snap.state === 'frozen';
  return `<section class="panel money-controls">
    <div class="money-head">
      <div class="actions">
        <span class="chip ${frozen || paused ? 'gold' : snap.last_date ? '' : 'gray'}">${labels[snap.state]}</span>
        <b>${esc(m.code)} · ${esc(m.name)}</b><span class="muted">${esc(m.basis)} · ${esc(m.provider)}</span>
      </div>
      <div class="actions">
        ${snap.report ? `<button class="ghost small-btn" data-download>${icon('download')} 导出周报</button>` : ''}
        ${snap.last_date || frozen || paused ? `<button class="ghost small-btn" data-toggle>
          ${icon(paused ? 'play' : 'pause')} ${paused ? '恢复任务' : '暂停任务'}</button>` : ''}
      </div>
    </div>
    <div class="money-picker">
      <label class="field money-instrument">模拟标的<select data-symbol>${symbols.map(s => option(
         s.id, `${s.code} · ${s.name}${s.id === SAMPLE ? '（练习）' : s.source === 'csv' ? '（导入）' : ''}`, m.id)).join('')}</select></label>
      <label class="field">情景<select data-scenario>${scenarios.map(id => option(id, id === 'main' ? '默认情景' : id, scenario)).join('')}</select></label>
      <button class="ghost" data-new>${icon('plus')} 新情景</button>
      ${dates}
      ${step ? `<button class="tinted" data-step ${paused ? 'disabled' : ''}>${icon('step-forward')} 下一交易日</button>` : ''}
      <button class="primary" data-run ${paused ? 'disabled' : ''}>${icon(clock ? 'refresh-cw' : 'play')}
        ${clock ? '更新并模拟' : '运行至所选日'}</button>
    </div>
    ${canUpdate ? `<label class="money-check"><input type="checkbox" data-refresh> 运行前更新在线行情或净值，失败时冻结委托</label>` : ''}
    ${paperFields(m, snap, clock)}
    <div class="money-feedback" data-busy hidden></div>
  </section>
  ${frozen || paused ? notice(snap.reason, true) : ''}
  ${clock ? notice('实时时钟仅接受沪深 ETF 原始价格。点击运行后通过现有数据源更新，从下一交易日开始。暂停、缺检或价格过期时不补做成交。') : ''}
  ${capped ? notice(`图表在历史练习中。当前模拟最多推进至 ${cutoff}，退出图表回放后可看完整区间。`) : ''}`;
}

function demoPreview(projection) {
  if (!projection) return '';
  const signal = projection.signals.find(s => s.budget > 0);
  const line = signal ? `<div class="money-peek">
    <div><span>前高收盘价</span><b>${price(signal.peak)}</b><small>${esc(signal.peak_date)}</small></div>
    <div><span>触发时收盘价</span><b>${price(signal.close)}</b><small>${esc(signal.observation_date)}</small></div>
    <div><span>较前高回落</span><b class="down">${rate(-signal.drawdown_pct)}</b><small>收盘后确认</small></div>
    <div><span>预留现金</span><b>${num(signal.budget)}</b><small>元 · 含费预算</small></div>
  </div>` : '';
  return `<section class="panel money-preview" data-demo-preview>
    <div class="money-head"><div><h2>${signal ? '跟一笔加仓从计划走到成交' : '样本尚未出现可加仓的信号'}</h2>
      <p>根据本地 159770 真实历史行情预览 · 默认参数 · 尚未记账</p></div><span class="chip">历史练习</span></div>
    ${line}
    ${signal ? `<div class="actions"><button class="primary" data-first>${icon('calendar-check')} 生成 ${esc(signal.date)} 的计划</button>
      <span>再点“下一交易日”，看预留金按什么价格成交。</span></div>` :
      '<p>可以调整窗口和阈值，再运行至所选日。没有触发时预留金继续作为现金。</p>'}
  </section>`;
}

function latestOrder(snap) {
  const order = snap.pending.at(-1) || snap.orders.at(-1);
  if (!order) return blank('暂无委托，预留金仍计为现金。');
  return `<div class="money-order">
    <div><span>${icon('scan-line')} 信号</span><strong>${esc(order.signal_date)} · ${esc(order.signal_time)}</strong></div>
    <div><span>${icon('receipt-text')} ${esc(order.action)}</span><strong>${num(order.planned)} 元预算</strong></div>
    <div><span>${icon('clock')} ${esc(order.status)}</span><strong>${order.execution_date ?
      `${esc(order.execution_date)} · ${price(order.price)} 元` : '尚无成交价'}</strong></div>
    <p>${esc(order.reason)}</p>
  </div>`;
}

function paperBody(snap) {
  if (snap.scheduled) return notice(snap.summary);
  if (!snap.last_date) return '';
  const recent = snap.weekly.at(-1);
  const pnl = recent?.pnl;
  const description = snap.orders_frozen ? '上次成功快照' : '已核验至';
  return `<div class="metrics money-metrics">
    ${metric('模拟总资产', num(snap.assets), `${description} ${esc(snap.last_date)}`)}
    ${metric('可用及待成交现金', num(snap.cash), `待成交 ${snap.pending.length} 笔`)}
    ${metric('累计模拟盈亏', num(snap.profit, 2, true), `累计入金 ${num(snap.invested)} 元`, sign(snap.profit))}
    ${metric('最近样本周盈亏', num(pnl, 2, true), `${esc(recent?.week || '')} · 已剔除入金`, sign(pnl))}
  </div>
  <div class="money-charts">
    <section class="panel">
      ${heading('每周回看', '按已入账的样本周统计，单位为元',
        '<div class="seg"><button data-assets class="active">总资产</button><button data-pnl>周盈亏</button></div>')}
      <div data-week-plot class="money-plot" role="img" aria-label="周度图，数值可在下方周报表中逐条读取"></div>
    </section>
    <section class="panel">
      ${heading(snap.pending.length ? '待成交计划' : '最近一笔委托',
        `累计成交 ${snap.trades} 笔 · 已扣买入费用 ${num(snap.fees)} 元`)}
      ${latestOrder(snap)}
    </section>
  </div>
  ${notice(snap.summary)}
  <section class="panel">
    ${heading('模拟账本', '最新在前。入金不计成交次数，未成交预算仍保留为现金。')}
    <div data-orders></div>
  </section>
  <section class="panel">
    ${heading('复盘周报', '周盈亏 = 期末资产 − 期初资产 − 本周入金。首尾可以是不完整的交易周。')}
    <div data-weeks></div>
  </section>
  <details class="panel money-help"><summary>计算依据、风险与数据版本</summary>
    <ul>${[...snap.rules, ...snap.warnings].map(line => `<li>${esc(line)}</li>`).join('')}</ul>
    <p class="muted">${esc(snap.version)} · 计算字段指纹 <code>${esc(snap.fingerprint)}</code></p>
  </details>`;
}

function chartCutoff(symbol) {
  const lookup = id => state.home.symbols.find(s => s.id === id);
  const chartCode = lookup(state.symbol)?.code;
  if (state.symbol !== symbol && (!chartCode || chartCode !== lookup(symbol)?.code)) return null;
  // A chart exercise may be frozen. Honour its visible end even after navigation.
  const seen = state.chart?.bars?.at(-1)?.date || state.query?.asof;
  if (!seen) return null;
  return state.query?.freeze || state.chart?.freeze || state.query?.replay ? seen : null;
}

export async function paperPage() {
  const root = mount('paper');
  let serial = 0;
  const choices = state.home.symbols.filter(s => ['FUND','ETF'].includes(s.kind));
  if (paperChoice.chart !== state.symbol && choices.some(s => s.id === state.symbol)) {
    paperChoice.chart = state.symbol;
    Object.assign(paperChoice, {book:'history', symbol:state.symbol, scenario:'main'});
  }
  async function screen(offer = null) {
    if (!root.isConnected) return;
    const token = ++serial;
    const clock = paperChoice.book === 'clock';
    const symbols = choices.filter(s => !clock || (s.adjustment === 'raw' && s.source === 'tencent' && s.kind === 'ETF'));
    const m = symbols.find(s => s.id === paperChoice.symbol) || symbols[0];
    const header = `<div class="page-head"><div><h1>模拟盘</h1>
      <p>用独立账本检验加仓计划。只在你主动运行时推进，不连接证券账户。</p></div>
      <div class="seg">
        <button data-history aria-pressed="${!clock}">历史时钟</button>
        <button data-clock aria-pressed="${clock}">实时时钟</button>
      </div></div>`;
    const bindModes = () => ['history','clock'].forEach(id => on(root, `[data-${id}]`, () => {
      if (id === paperChoice.book) return;
      Object.assign(paperChoice, {book:id, scenario:'main', symbol:id === 'history' ? SAMPLE : ''});
      return screen();
    }));
    disposePlots();
    root.innerHTML = header + wait('核对本地模拟账本…');
    bindModes();
    if (!m) {
      root.innerHTML = header + notice(clock ? '本机暂无原始沪深 ETF 日线，请先在图表研究下载市场行情，再来启动实时时钟。'
        : '本机暂无适用的行情或净值。请先下载或导入数据。', true);
      bindModes(); icons(); return;
    }
    paperChoice.symbol = m.id;
    const {symbol, book, scenario} = paperChoice;
    const common = {symbol,book,scenario};
    const maximum = !clock ? chartCutoff(m.id) : null;
    let snap;
    try {
      snap = offer || await api('simulate', {action:'status', ...common});
    } catch (error) {
      if (token !== serial || !root.isConnected) return;
      root.innerHTML = header + notice(error.message, true) + '<div><button class="ghost" data-retry>重新读取</button></div>';
      bindModes(); icons(); on(root, '[data-retry]', () => screen()); return;
    }
    if (token !== serial || !root.isConnected) return;
    if (maximum && snap.asof > maximum) {
      const hidden = 'review_' + maximum.replaceAll('-','');
      if (scenario !== hidden) { paperChoice.scenario = hidden; return screen(); }
      root.innerHTML = header + notice('当前练习隐藏了后续行情，完整模拟结果已折叠。退出图表回放后可重新查看。');
      bindModes(); icons(); return;
    }
    const scenarios = snap.scenarios || offer?.scenarios || [];
    const ctx = {m,clock,symbols,scenario};
    const first = !snap.last_date && !clock && m.id === SAMPLE && snap.state === 'ready';
    root.innerHTML = header + `<div class="stack" data-current-paper>
      ${paperEntry(ctx,snap,maximum)}
      ${first ? '<div data-preview></div>' : ''}
      ${!snap.last_date && !first && snap.state === 'ready' ? notice(clock ?
        '首次启动只登记计划。下一交易日收盘后再次运行，按最新可用行情检验模拟订单。' :
        '这是一个独立的空情景。核对预算和费率，点击“运行至所选日”开始。') : ''}
      ${paperBody(snap)}
    </div>`;
    bindModes(); icons();
    const current = part(root, '[data-current-paper]');
    const change = opts => { Object.assign(paperChoice, opts); return screen(); };
    on(current, '[data-symbol]', e => change({symbol:e.target.value,scenario:'main'}), 'change');
    on(current, '[data-scenario]', e => change({scenario:e.target.value}), 'change');
    on(current, '[data-new]', () => {
      const suggested = 'study_' + Date.now().toString(36);
      confirmation('新建独立模拟情景', `<label class="field">情景编号
        <input data-new-name value="${suggested}" maxlength="32" pattern="[A-Za-z0-9_\\-]{1,32}"></label>
        <span class="muted">请输入字母、数字、下划线或横线。历史账本会保留，首次运行时才保存新规则。</span>`,
        '打开新情景', async () => {
          const text = document.querySelector('[data-new-name]').value.trim();
          if (!/^[A-Za-z0-9_-]{1,32}$/.test(text)) throw new Error('请核对情景编号的格式。');
          if (scenarios.includes(text) || ['main', scenario].includes(text)) throw new Error('编号已存在，请换一个。');
          if (current.isConnected) await change({scenario:text});
        });
    });
    on(current, '[data-download]', () => saveReport(snap));
    let busy = false;
    async function execute(action, explicit) {
      if (busy || !current.isConnected) return;
      const params = {action, ...common};
      if (action === 'run') {
        if (!clock) {
          const until = part(current, '[data-till]');
          if (!explicit && !until.reportValidity()) return;
          params.asof = explicit || until.value;
          if (maximum && params.asof > maximum) throw new Error('请先退出图表回放再查看后续行情。');
          if (part(current, '[data-refresh]')?.checked) params.refresh = true;
        }
        for (const input of current.querySelectorAll('[data-param]:not(:disabled)')) {
          if (!input.checkValidity()) {
            part(current, '[data-settings]').open = true;
            input.reportValidity(); return;
          }
          params[input.dataset.param] = input.type === 'date' ? input.value : input.valueAsNumber;
        }
        if (params.start && params.start > params.asof) throw new Error('模拟起始日不能晚于推进日期。');
      }
      busy = true;
      const feedback = part(current, '[data-busy]');
      feedback.hidden = false;
      feedback.textContent = clock && action === 'run' || params.refresh ? '更新行情并核对订单中…' : '正在核对模拟账本…';
      const controls = Array.from(root.querySelectorAll('button:not(:disabled),input:not(:disabled),select:not(:disabled)'));
      controls.forEach(x => {x.disabled=true;});
      try {
        const result = await api('simulate', params);
        if (!current.isConnected) return;
        if (action === 'run' && result.state === 'running') {
          toast(result.duplicate ? '该交易日已核验，没有重复入账。' :
            `已新增 ${result.added_orders} 笔委托、${result.added} 条入金或成交记录。`);
        }
        result.scenarios = Array.from(new Set([...scenarios, scenario]));
        await screen(result);
      } finally {
        busy = false; feedback.hidden = true;
        controls.forEach(x => {x.disabled=false;});
      }
    }
    on(current, '[data-run]', () => execute('run'));
    on(current, '[data-step]', () => execute('run',snap.next_date));
    on(current, '[data-toggle]', () => execute(snap.state === 'paused' ? 'resume' : 'stop'));
    if (snap.weekly.length) {
      const chart = part(current, '[data-week-plot]');
      const switchMode = mode => {
        part(current, '[data-assets]').classList.toggle('active', mode === 'assets');
        part(current, '[data-pnl]').classList.toggle('active', mode === 'pnl');
        plotWeekly(chart, snap.weekly, mode);
      };
      on(current, '[data-assets]', () => switchMode('assets'));
      on(current, '[data-pnl]', () => switchMode('pnl'));
      listTable(part(current, '[data-orders]'), snap.ledger,
        ['信号日','类型','状态 / 执行日','含费预算','成交价','份额','费用','剩余现金','依据'], orderRow, r=>r.action);
      listTable(part(current, '[data-weeks]'), snap.weekly,
        ['周次与样本日期','期初资产','本周入金','期末资产','周盈亏','净值变化','成交','费用','期末现金'],
        weeklyRow, null, 8);
      switchMode('assets');
    }
    if (first) {
      const preview = part(current, '[data-preview]');
      const hide = () => {preview.hidden=true;};
      current.querySelectorAll('[data-param],[data-till]').forEach(input => input.addEventListener('input',hide));
      try {
        const projection = await api('strategy', {symbol, end:maximum || m.last});
        if (!preview.isConnected) return;
        preview.innerHTML = demoPreview(projection);
        icons();
        const signal = projection.signals.find(s => s.budget > 0);
        if (signal) on(preview, '[data-first]', () => execute('run',signal.date));
      } catch (err) {
        if (preview.isConnected) preview.innerHTML = notice('练习预览暂不可用。' + err.message, true);
      }
    }
  }
  await screen();
}

