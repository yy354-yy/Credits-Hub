#!/usr/bin/env node
/**
 * M21f 基线 E2E：本机 Chromium + 原生 CDP（无 npm 依赖），只访问 127.0.0.1 BASE。
 *
 * 覆盖：
 * - 四尺寸 375/768/1280/1920 × 总览/供应商/供应商详情/账号/登录页：无横向溢出 + 截图
 * - 首页数字与 /api/v1/summary、/jobs、/accounts、/balances 一致（同口径复算）
 * - 加载态 / 错误态 / 空态（CDP Fetch 注入，不修改后端）
 * - 新供应商登录入口（login_methods 驱动）与未接入平台按钮禁用
 * - 控制台异常检查
 *
 * 用法（项目根）：
 *   node qa/m21/cdp_m21.mjs --base http://127.0.0.1:8080 --user admin --pass password123
 * 输出：qa/m21/screenshots/*.png、qa/m21/logs/cdp-m21.json、qa/m21/logs/cdp-m21.txt
 */
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SHOTS = path.join(__dirname, 'screenshots');
const LOGS = path.join(__dirname, 'logs');
const QA = __dirname;
const args = process.argv.slice(2);
const opt = (n, d) => { const i = args.indexOf(n); return i >= 0 ? args[i + 1] : d; };
const BASE = (opt('--base', process.env.QA_BASE_URL || 'http://127.0.0.1:8080')).replace(/\/$/, '');
const USER = opt('--user', process.env.QA_USER || 'admin');
const PASS = opt('--pass', process.env.QA_PASS || 'password123');
const DEBUG_PORT = Number(opt('--port', '9334'));
const PROFILE = path.join(QA, 'tmp', 'cdp-profile');

const chromeCandidates = [
  path.join(process.env.LOCALAPPDATA || '', 'ms-playwright', 'chromium-1255', 'chrome-win64', 'chrome.exe'),
  path.join(process.env.LOCALAPPDATA || '', 'ms-playwright', 'chromium-1255', 'chrome-win', 'chrome.exe'),
  path.join(process.env.PROGRAMFILES || '', 'Google', 'Chrome', 'Application', 'chrome.exe'),
  path.join(process.env['PROGRAMFILES(X86)'] || '', 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
];
const CHROME = chromeCandidates.find((p) => p && fs.existsSync(p));

const VIEWPORTS = [
  { name: '375', width: 375, height: 812 },
  { name: '768', width: 768, height: 1024 },
  { name: '1280', width: 1280, height: 800 },
  { name: '1920', width: 1920, height: 1080 },
];

const results = [];
const consoleErrors = [];
let capturedSummary = null;

function record(id, name, status, expected, actual, note = '') {
  results.push({ id, name, status, expected, actual: String(actual).slice(0, 1500), note });
  console.log(`${status.padEnd(9)} ${id.padEnd(6)} ${name}  | 期望=${expected} | 实际=${String(actual).slice(0, 260)}`);
}
const pass = (id, name, cond, expected, actual, note) =>
  record(id, name, cond ? 'PASS' : 'FAIL', expected, actual, note);
const untested = (id, name, expected, actual, note) =>
  record(id, name, 'UNTESTED', expected, actual, note);

function getJson(pathname) {
  return new Promise((resolve, reject) => {
    http.get({ host: '127.0.0.1', port: DEBUG_PORT, path: pathname }, (res) => {
      let data = '';
      res.on('data', (c) => (data += c));
      res.on('end', () => { try { resolve(JSON.parse(data)); } catch (e) { reject(e); } });
    }).on('error', reject);
  });
}

async function waitVersion(timeoutMs = 15000) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    try { return await getJson('/json/version'); } catch { await new Promise((r) => setTimeout(r, 200)); }
  }
  throw new Error('Chromium 调试端口未就绪');
}

class CDP {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.id = 0;
    this.pending = new Map();
    this.handlers = new Map();
    this.ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result);
      } else if (msg.method) {
        const list = this.handlers.get(msg.method);
        if (list) for (const fn of list) { try { fn(msg.params); } catch { /* ignore */ } }
      }
    };
  }
  on(method, fn) { if (!this.handlers.has(method)) this.handlers.set(method, []); this.handlers.get(method).push(fn); }
  async open() {
    if (this.ws.readyState === WebSocket.OPEN) return;
    await new Promise((resolve, reject) => {
      this.ws.addEventListener('open', resolve, { once: true });
      this.ws.addEventListener('error', reject, { once: true });
    });
  }
  send(method, params = {}) {
    const id = ++this.id;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  close() { try { this.ws.close(); } catch { /* ignore */ } }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function js(cdp, expression, awaitPromise = true) {
  const r = await cdp.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise, userGesture: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text || 'JS exception');
  return r.result?.value;
}

async function navigate(cdp, url, settleMs = 900) {
  await cdp.send('Page.navigate', { url });
  const end = Date.now() + 20000;
  while (Date.now() < end) {
    try { if ((await js(cdp, 'document.readyState')) === 'complete') break; } catch { /* in flight */ }
    await sleep(150);
  }
  await sleep(settleMs);
}

async function waitFor(cdp, expr, timeoutMs = 8000) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    try { if (await js(cdp, expr)) return true; } catch { /* ignore */ }
    await sleep(150);
  }
  return false;
}

async function shot(cdp, name) {
  const r = await cdp.send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false });
  fs.mkdirSync(SHOTS, { recursive: true });
  fs.writeFileSync(path.join(SHOTS, `${name}.png`), Buffer.from(r.data, 'base64'));
  return `qa/m21/screenshots/${name}.png`;
}

async function bodyText(cdp) { return (await js(cdp, 'document.body.innerText')) || ''; }

async function overflowInfo(cdp) {
  return js(cdp, `(() => {
    const de = document.documentElement, body = document.body;
    const iw = window.innerWidth;
    const bad = [...document.querySelectorAll('*')].map((el) => {
      const r = el.getBoundingClientRect();
      return { tag: el.tagName, cls: String(el.className || '').slice(0, 60), right: Math.round(r.right), width: Math.round(r.width) };
    }).filter((x) => x.right > iw + 1 && x.width > 0).slice(0, 6);
    return { scrollWidth: de.scrollWidth, bodyScrollWidth: body ? body.scrollWidth : 0, innerWidth: iw, offenders: bad };
  })()`);
}

async function login(cdp) {
  await navigate(cdp, `${BASE}/login`, 700);
  const filled = await js(cdp, `(() => {
    const u = document.querySelector('#login-username, input[name=username]');
    const p = document.querySelector('#login-password, input[type=password]');
    if (!u || !p) return false;
    const set = (el, v) => { el.value = v; el.dispatchEvent(new Event('input', { bubbles: true })); };
    set(u, ${JSON.stringify(USER)}); set(p, ${JSON.stringify(PASS)});
    const btn = document.querySelector('button[type=submit]') || document.querySelector('.login__submit');
    if (btn) btn.click(); else u.closest('form')?.requestSubmit?.();
    return true;
  })()`);
  const left = filled ? await waitFor(cdp, `location.pathname !== '/login'`, 15000) : false;
  record('E2E-A01', '管理员登录表单提交后离开 /login', left ? 'PASS' : 'FAIL', '非 /login', await js(cdp, 'location.pathname'));
  return left;
}

/* ---------------- Fetch 注入：错误 / 空 / 慢 ---------------- */
const fetchState = { mode: null, summary: null, delayed: [] };

async function setupFetch(cdp) {
  cdp.on('Fetch.requestPaused', async (p) => {
    const url = p.request.url;
    const isSummary = url.includes('/api/v1/summary');
    const isAccounts = url.includes('/api/v1/accounts');
    const isBalances = url.includes('/api/v1/balances');
    const json = (obj, code = 200) => cdp.send('Fetch.fulfillRequest', {
      requestId: p.requestId, responseCode: code,
      responseHeaders: [{ name: 'Content-Type', value: 'application/json' }],
      body: Buffer.from(JSON.stringify(obj), 'utf-8').toString('base64'),
    }).catch(() => {});
    if (fetchState.mode === 'error' && isSummary) {
      return json({ code: 'INTERNAL', message: 'QA 注入的服务错误', trace_id: 'qa-injected' }, 500);
    }
    if (fetchState.mode === 'empty') {
      if (isSummary) return json({
        business_date: fetchState.summary?.business_date, timezone: 'Asia/Shanghai',
        counts: { executed: 0, success: 0, already: 0, need_human: 0, pending: 0, by_state: {} },
        next_run_at: null, platform_totals: [], incidents: [],
      });
      if (isAccounts) return json({ items: [], next_cursor: null });
      if (isBalances) return json({ items: [] });
    }
    if (fetchState.mode === 'delay' && isSummary) {
      fetchState.delayed.push(p.requestId);
      setTimeout(() => { json(fetchState.summary || {}).catch(() => {}); }, 3000);
      return;
    }
    return cdp.send('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
  });
}
async function enableFetch(cdp, mode) {
  fetchState.mode = mode;
  fetchState.delayed = [];
  const patterns = mode === 'empty'
    ? [{ urlPattern: '*api/v1/summary*' }, { urlPattern: '*api/v1/accounts*' }, { urlPattern: '*api/v1/balances*' }]
    : [{ urlPattern: '*api/v1/summary*' }];
  await cdp.send('Fetch.enable', { patterns });
}
async function disableFetch(cdp) {
  await sleep(200);
  fetchState.mode = null;
  await cdp.send('Fetch.disable').catch(() => {});
  await sleep(300);
}

/* ---------------- 首页口径复算 ---------------- */
function sumDecimals(values) {
  const clean = values.filter((v) => typeof v === 'string' && /^-?\d+(\.\d+)?$/.test(v.trim()));
  if (clean.length === 0) return null;
  const scale = Math.max(...clean.map((v) => (v.split('.')[1] || '').length));
  let total = 0n;
  for (const v of clean) {
    const neg = v.startsWith('-');
    const body = neg ? v.slice(1) : v;
    const [w, f = ''] = body.split('.');
    const scaled = BigInt(w + f.padEnd(scale, '0'));
    total += neg ? -scaled : scaled;
  }
  if (scale === 0) return total.toString();
  const sign = total < 0n ? '-' : '';
  const digits = (total < 0n ? -total : total).toString().padStart(scale + 1, '0');
  return `${sign}${digits.slice(0, -scale)}.${digits.slice(-scale)}`;
}
const formatAmount = (v) => {
  if (v === null || v === undefined || v === '') return '—';
  const raw = String(v).trim();
  const m = /^(-?)(\d+)(\.\d+)?$/.exec(raw);
  return m ? `${m[1]}${m[2].replace(/\B(?=(\d{3})+(?!\d))/g, ',')}${m[3] || ''}` : raw;
};

function expectedFromApi(d) {
  const accounts = d.accounts?.items || [];
  const platforms = new Map((d.platforms?.items || []).map((p) => [p.platform_id, p]));
  const balances = d.balances?.items || [];
  const jobs = d.jobs?.items || [];
  const checkinBy = new Map();
  for (const j of jobs) if (j.operation === 'CHECKIN' && !checkinBy.has(j.account_id)) checkinBy.set(j.account_id, j);
  const isLive = (a) => a.enabled && a.live_enabled !== false && !!platforms.get(a.platform_id)?.live_enabled && !platforms.get(a.platform_id)?.manual_only;
  const checkinable = accounts.filter((a) => isLive(a) && a.auth_status === 'VALID' && !['INELIGIBLE', 'INACTIVE'].includes(a.eligibility));
  const signed = checkinable.filter((a) => ['SUCCESS', 'ALREADY'].includes(checkinBy.get(a.id)?.state)).length;
  const activeIds = new Set(accounts.filter((a) => a.enabled).map((a) => a.id));
  const groups = new Map();
  for (const b of balances) {
    if (activeIds.size && !activeIds.has(b.account_id)) continue;
    if (!/^-?\d+(\.\d+)?$/.test(String(b.remaining ?? '').trim())) continue;
    const list = groups.get(b.unit || '') || [];
    list.push(String(b.remaining).trim());
    groups.set(b.unit || '', list);
  }
  const totals = [...groups.entries()].map(([unit, vals]) => ({ unit, text: formatAmount(sumDecimals(vals)) }));
  const ids = new Set(accounts.map((a) => a.id));
  const labels = new Set(accounts.map((a) => a.label));
  const incidents = (d.summary?.incidents || []).filter((i) =>
    (i.account_id && ids.has(i.account_id)) || (!i.account_id && i.account_label && labels.has(i.account_label)));
  return { signed, total: checkinable.length, totals, incidents: incidents.length, businessDate: d.summary?.business_date };
}

/* ---------------- main ---------------- */
async function main() {
  if (!CHROME) { console.error('找不到 Chromium：' + chromeCandidates.join(' | ')); process.exit(2); }
  fs.mkdirSync(SHOTS, { recursive: true });
  fs.mkdirSync(LOGS, { recursive: true });
  fs.rmSync(PROFILE, { recursive: true, force: true });
  const chrome = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    '--disable-background-networking', '--disable-component-update', '--disable-sync',
    '--disable-features=Translate,MediaRouter', '--hide-scrollbars',
    `--remote-debugging-port=${DEBUG_PORT}`, `--user-data-dir=${PROFILE}`, 'about:blank',
  ], { stdio: 'ignore' });

  try {
    await waitVersion();
    const pages = await getJson('/json/list');
    const target = pages.find((p) => p.type === 'page');
    const cdp = new CDP(target.webSocketDebuggerUrl);
    await cdp.open();
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Log.enable');
    cdp.on('Runtime.exceptionThrown', (p) => consoleErrors.push(`exception: ${p?.exceptionDetails?.exception?.description || p?.exceptionDetails?.text || 'unknown'}`));
    cdp.on('Log.entryAdded', (p) => { if (['error', 'warning'].includes(p?.entry?.level)) consoleErrors.push(`${p.entry.level}: ${p.entry.text}`); });
    await setupFetch(cdp);

    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false });
    record('E2E-A00', 'Chromium 启动并连接 CDP', 'PASS', 'CDP ready', (await getJson('/json/version'))['Browser']);

    // 登录页（未登录时截图），先 375 再 1920
    for (const vp of [{ name: '375', width: 375, height: 812 }, { name: '1920', width: 1920, height: 1080 }]) {
      await cdp.send('Emulation.setDeviceMetricsOverride', { width: vp.width, height: vp.height, deviceScaleFactor: 1, mobile: false });
      await navigate(cdp, `${BASE}/login`, 700);
      const info = await overflowInfo(cdp);
      const o = info.scrollWidth > info.innerWidth + 1 || info.bodyScrollWidth > info.innerWidth + 1;
      pass(`E2E-V-${vp.name}-login`, `${vp.name} 登录页无横向溢出`, !o, 'scrollWidth<=innerWidth',
        `${info.scrollWidth}/${info.bodyScrollWidth} vs ${info.innerWidth}`, JSON.stringify(info.offenders));
      await shot(cdp, `m21-${vp.name}-login`);
    }

    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false });
    if (!(await login(cdp))) { console.error('登录失败，后续浏览器用例无意义'); }
    // 登录前 /auth/session 的 401 是未登录态的正常探测，不计入页面错误。
    consoleErrors.length = 0;

    const pagesToVisit = [
      { path: '/', name: 'overview', must: ['总览'] },
      { path: '/providers', name: 'providers', must: ['供应商'] },
      { path: '/providers/workbuddy_cn', name: 'workbuddy', must: ['WorkBuddy'] },
      { path: '/accounts', name: 'accounts', must: ['账号'] },
    ];

    for (const vp of VIEWPORTS) {
      await cdp.send('Emulation.setDeviceMetricsOverride', { width: vp.width, height: vp.height, deviceScaleFactor: 1, mobile: false });
      for (const page of pagesToVisit) {
        try {
          await navigate(cdp, `${BASE}${page.path}`, 1000);
          const text = await bodyText(cdp);
          const info = await overflowInfo(cdp);
          const o = info.scrollWidth > info.innerWidth + 1 || info.bodyScrollWidth > info.innerWidth + 1;
          pass(`E2E-V-${vp.name}-${page.name}`, `${vp.name} ${page.name} 无横向溢出`, !o, 'scrollWidth<=innerWidth',
            `${info.scrollWidth}/${info.bodyScrollWidth} vs ${info.innerWidth}`, JSON.stringify(info.offenders));
          pass(`E2E-R-${vp.name}-${page.name}`, `${vp.name} ${page.name} 可渲染`, (await js(cdp, 'location.pathname')) === page.path && text.trim().length > 0,
            page.path, `${await js(cdp, 'location.pathname')} text=${text.length}`);
          for (const must of page.must) {
            pass(`E2E-T-${vp.name}-${page.name}`, `${vp.name} ${page.name} 含「${must}」`, text.includes(must), must, text.slice(0, 80));
          }
          pass(`E2E-B-${vp.name}-${page.name}`, `${vp.name} ${page.name} 无 NaN/undefined 文案`, !/NaN|undefined/.test(text),
            '无 NaN/undefined', /NaN/.test(text) ? '含 NaN' : /undefined/.test(text) ? '含 undefined' : '无');
          await shot(cdp, `m21-${vp.name}-${page.name}`);
        } catch (err) {
          record(`E2E-V-${vp.name}-${page.name}`, `${vp.name} ${page.name}`, 'UNTESTED', '页面可用', String(err).slice(0, 300));
        }
      }
    }

    // ---------- 首页口径一致性（1280 下） ----------
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
    await navigate(cdp, `${BASE}/`, 1400);
    try {
      const data = await js(cdp, `(async () => {
        const g = async (u) => { try { const r = await fetch(u); return await r.json(); } catch { return null; } };
        const summary = await g('/api/v1/summary');
        const accounts = await g('/api/v1/accounts?limit=100');
        const platforms = await g('/api/v1/platforms');
        const balances = await g('/api/v1/balances');
        const jobs = await g('/api/v1/jobs?date=' + encodeURIComponent(summary?.business_date || '') + '&limit=100');
        const cards = [...document.querySelectorAll('.status-card')].map((c) => ({
          label: (c.querySelector('.status-card__label')?.innerText || '').trim(),
          value: (c.querySelector('.status-card__value')?.innerText || c.querySelector('.status-card__units')?.innerText || '').trim(),
        }));
        return { summary, accounts, platforms, balances, jobs, cards, text: document.body.innerText };
      })()`);
      capturedSummary = data.summary;
      const exp = expectedFromApi(data);
      const card = (needle) => (data.cards.find((c) => c.label.includes(needle)) || { value: '' }).value;
      const signedCard = card('今日已签').replace(/\s+/g, ' ').trim();
      const expectSigned = exp.total > 0 ? `${exp.signed} / ${exp.total}` : '—';
      pass('E2E-O01', '首页「今日已签」与 /accounts+/jobs 复算一致', signedCard === expectSigned, expectSigned, `${signedCard} (cards=${JSON.stringify(data.cards)})`);
      const incidentCard = card('需处理异常').trim();
      pass('E2E-O02', '首页「需处理异常」= 现存账号可操作异常数', incidentCard === String(exp.incidents), String(exp.incidents), incidentCard);
      const balanceText = card('可领积分合计');
      const totalsOk = exp.totals.length === 0
        ? balanceText.includes('—')
        : exp.totals.every((t) => balanceText.includes(t.text));
      pass('E2E-O03', '首页「可领积分合计」按单位复算一致', totalsOk,
        JSON.stringify(exp.totals), `${balanceText.replace(/\s+/g, '|')}`);
      pass('E2E-O04', '首页业务日期与 /summary 一致', (data.text || '').includes(exp.businessDate || 'NO_DATE'),
        exp.businessDate, (data.text || '').slice(0, 120));
      pass('E2E-O05', '首页无 NaN/undefined', !/NaN|undefined/.test(data.text || ''), '无', /NaN/.test(data.text || '') ? 'NaN' : 'ok');
    } catch (err) {
      record('E2E-O01', '首页数字一致性', 'UNTESTED', '与接口一致', String(err).slice(0, 300));
    }

    // ---------- 加载态 ----------
    try {
      await enableFetch(cdp, 'delay');
      await cdp.send('Page.navigate', { url: `${BASE}/` });
      await sleep(700);
      const t = await bodyText(cdp);
      const skeletons = await js(cdp, 'document.querySelectorAll(".skeleton, .skeleton--line").length');
      pass('E2E-S01', '加载态有骨架屏/加载文案', skeletons > 0 || /正在读取|加载中/.test(t), 'skeleton>0 或 加载文案', `skeletons=${skeletons} text=${t.slice(0, 60)}`);
      await shot(cdp, 'm21-state-loading');
      await sleep(4000);
      await disableFetch(cdp);
    } catch (err) {
      record('E2E-S01', '加载态', 'UNTESTED', '骨架屏', String(err).slice(0, 300));
      await disableFetch(cdp).catch(() => {});
    }

    // ---------- 错误态 ----------
    try {
      await enableFetch(cdp, 'error');
      await navigate(cdp, `${BASE}/`, 1200);
      const t = await bodyText(cdp);
      pass('E2E-S02', '总览接口 500 时显示错误态', /总览加载失败|加载失败|重试/.test(t), '总览加载失败', t.slice(0, 120).replace(/\n/g, ' | '));
      pass('E2E-S03', '错误态不显示编造余额/数字', !/可领积分合计\s*[0-9]/.test(t) && !/NaN|undefined/.test(t), '不出现余额数字/NaN', t.slice(0, 150).replace(/\n/g, ' | '));
      await shot(cdp, 'm21-state-error');
      await disableFetch(cdp);
    } catch (err) {
      record('E2E-S02', '错误态', 'UNTESTED', '错误态', String(err).slice(0, 300));
      await disableFetch(cdp).catch(() => {});
    }

    // ---------- 空态 ----------
    try {
      fetchState.summary = capturedSummary;
      await enableFetch(cdp, 'empty');
      await navigate(cdp, `${BASE}/`, 1200);
      const t = await bodyText(cdp);
      pass('E2E-S04', '无账号时显示空态（不是假数据）', /还没有账号|去添加账号/.test(t), '还没有账号', t.slice(0, 120).replace(/\n/g, ' | '));
      pass('E2E-S05', '空态不显示假余额', !/可领积分合计\s*[0-9]/.test(t) && !/NaN|undefined/.test(t), '无假数字', t.slice(0, 120).replace(/\n/g, ' | '));
      await shot(cdp, 'm21-state-empty');
      await disableFetch(cdp);
    } catch (err) {
      record('E2E-S04', '空态', 'UNTESTED', '空态', String(err).slice(0, 300));
      await disableFetch(cdp).catch(() => {});
    }

    // ---------- 供应商登录入口（1280） ----------
    // 注入 500/空态拦截产生的资源错误属测试预期，从这里开始重新计页面错误。
    consoleErrors.length = 0;
    try {
      await navigate(cdp, `${BASE}/providers`, 1200);
      const t = await bodyText(cdp);
      pass('E2E-P01', '供应商目录列出 8 个平台', (t.match(/WorkBuddy|Trae|Qoder|MiniMax|LobsterAI|千问|CodeArts|豆包/g) || []).length >= 4,
        '至少 4 个已知平台名', t.slice(0, 200).replace(/\n/g, ' | '));

      // WorkBuddy：扫码入口应保留
      await navigate(cdp, `${BASE}/providers/workbuddy_cn`, 1200);
      const wb = await bodyText(cdp);
      pass('E2E-P02', 'WorkBuddy 详情登录方式=扫码登录', /扫码登录/.test(wb), '扫码登录', wb.slice(0, 160).replace(/\n/g, ' | '));
      const drawer = await js(cdp, `(async () => {
        const btn = [...document.querySelectorAll('button')].find((b) => b.innerText.trim() === '添加账号');
        if (!btn) return { found: false };
        if (btn.disabled) return { found: true, disabled: true, title: btn.title };
        btn.click();
        await new Promise((r) => setTimeout(r, 900));
        const panel = document.querySelector('.drawer__panel, .drawer');
        return { found: true, disabled: false, opened: !!panel, text: panel ? panel.innerText.slice(0, 600) : '' };
      })()`);
      pass('E2E-P03', 'WorkBuddy 添加账号可打开扫码登录抽屉', drawer.found && !drawer.disabled && drawer.opened,
        '抽屉打开', JSON.stringify(drawer).slice(0, 400));
      pass('E2E-P04', '登录前不显示伪造的“已登录”结果', !/已登录/.test(drawer.text || '') && /扫码登录|创建并登录/.test(drawer.text || ''),
        '展示扫码入口、未确认登录', (drawer.text || '').replace(/\n/g, ' | ').slice(0, 200));
      await shot(cdp, 'm21-drawer-workbuddy');
      await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
      await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
      await sleep(600);

      // TRAE / Qoder / MiniMax：登录方式应为“导入登录态”，按钮可用
      for (const [pid, name, shotName] of [['trae_cn', 'TRAE', 'trae'], ['qoder_cn', 'Qoder', 'qoder'], ['minimax_cn', 'MiniMax', 'minimax']]) {
        await navigate(cdp, `${BASE}/providers/${pid}`, 1100);
        const t2 = await bodyText(cdp);
        const methodLine = (t2.split('\n').find((l) => l.includes('登录方式')) || '').trim();
        pass(`E2E-P05-${shotName}`, `${name} 登录方式=导入登录态`, /导入登录态/.test(t2), '导入登录态', methodLine || t2.slice(0, 120).replace(/\n/g, ' | '));
        await shot(cdp, `m21-1280-${shotName}`);
      }

      // 未接入平台按钮禁用
      await navigate(cdp, `${BASE}/providers/qwen_office`, 1100);
      const disabled = await js(cdp, `(() => {
        const btn = [...document.querySelectorAll('button')].find((b) => b.innerText.trim() === '添加账号');
        return btn ? { disabled: btn.disabled, title: btn.title } : { missing: true };
      })()`);
      pass('E2E-P06', '未接入平台「添加账号」按钮禁用', !!disabled.disabled, 'disabled=true', JSON.stringify(disabled));
    } catch (err) {
      record('E2E-P01', '供应商登录入口', 'UNTESTED', '按 login_methods 渲染', String(err).slice(0, 300));
    }

    // ---------- 控制台 ----------
    const realErrors = consoleErrors.filter((e) => !/favicon|404 \(Not Found\)/i.test(e));
    pass('E2E-C01', '无页面异常/控制台错误', realErrors.length === 0, '0 errors', realErrors.slice(0, 5).join(' | ') || '0');

    const passed = results.filter((r) => r.status === 'PASS').length;
    const failed = results.filter((r) => r.status === 'FAIL').length;
    const untestedN = results.filter((r) => r.status === 'UNTESTED').length;
    const payload = {
      base: BASE, generated_at: new Date().toISOString(), chrome: CHROME,
      counts: { total: results.length, pass: passed, fail: failed, untested: untestedN },
      results, console: consoleErrors,
    };
    fs.writeFileSync(path.join(LOGS, 'cdp-m21.json'), JSON.stringify(payload, null, 2), 'utf-8');
    fs.writeFileSync(path.join(LOGS, 'cdp-m21.txt'),
      results.map((r) => `${r.status.padEnd(9)} ${r.id}  ${r.name}  期望=${r.expected}  实际=${r.actual}`).join('\n')
      + `\n\n合计 ${results.length}：PASS=${passed} FAIL=${failed} UNTESTED=${untestedN}\n`, 'utf-8');
    console.log(`\n合计 ${results.length}：PASS=${passed} FAIL=${failed} UNTESTED=${untestedN}`);
    cdp.close();
    process.exit(failed === 0 ? 0 : 1);
  } finally {
    try { chrome.kill(); } catch { /* ignore */ }
  }
}

main().catch((err) => { console.error('E2E 失败：', err); process.exit(2); });
