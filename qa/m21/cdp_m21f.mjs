#!/usr/bin/env node
/**
 * M21f 复跑 E2E：三档视口（375/768/1440）× 六个页面 + 新供应商入口 + Tab/Enter/Esc。
 * 原生 CDP，无 npm 依赖；只访问 127.0.0.1:8080，不修改后端数据。
 *
 * 用法（项目根）：
 *   node qa/m21/cdp_m21f.mjs --base http://127.0.0.1:8080 --user admin --pass password123
 * 输出：qa/m21/screenshots/m21f-*.png、qa/m21/logs/cdp-m21f.{json,txt}
 */
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SHOTS = path.join(__dirname, 'screenshots');
const LOGS = path.join(__dirname, 'logs');
const args = process.argv.slice(2);
const opt = (n, d) => { const i = args.indexOf(n); return i >= 0 ? args[i + 1] : d; };
const BASE = (opt('--base', process.env.QA_BASE_URL || 'http://127.0.0.1:8080')).replace(/\/$/, '');
const USER = opt('--user', process.env.QA_USER || 'admin');
const PASS = opt('--pass', process.env.QA_PASS || 'password123');
const DEBUG_PORT = Number(opt('--port', '9335'));
const PROFILE = path.join(__dirname, 'tmp', 'cdp-profile-f');

const chromeCandidates = [
  path.join(process.env.LOCALAPPDATA || '', 'ms-playwright', 'chromium-1255', 'chrome-win64', 'chrome.exe'),
  path.join(process.env.LOCALAPPDATA || '', 'ms-playwright', 'chromium-1255', 'chrome-win', 'chrome.exe'),
  path.join(process.env.PROGRAMFILES || '', 'Google', 'Chrome', 'Application', 'chrome.exe'),
];
const CHROME = chromeCandidates.find((p) => p && fs.existsSync(p));

const VIEWPORTS = [
  { name: '375', width: 375, height: 812 },
  { name: '768', width: 768, height: 1024 },
  { name: '1440', width: 1440, height: 900 },
];
const PAGES = [
  { path: '/', name: 'overview', must: ['总览'] },
  { path: '/providers', name: 'providers', must: ['供应商'] },
  { path: '/accounts', name: 'accounts', must: ['账号'] },
  { path: '/schedule', name: 'schedule', must: ['签到任务'] },
  { path: '/runs', name: 'runs', must: ['执行记录'] },
  { path: '/settings', name: 'settings', must: ['设置'] },
];

const results = [];
const consoleErrors = [];
let capturedSummary = null;

function record(id, name, status, expected, actual, note = '') {
  results.push({ id, name, status, expected, actual: String(actual).slice(0, 2000), note });
  console.log(`${status.padEnd(9)} ${id.padEnd(12)} ${name}  | 期望=${expected} | 实际=${String(actual).slice(0, 260)}`);
}
const pass = (id, name, cond, expected, actual, note) =>
  record(id, name, cond ? 'PASS' : 'FAIL', expected, actual, note);

function getJson(p) {
  return new Promise((resolve, reject) => {
    http.get({ host: '127.0.0.1', port: DEBUG_PORT, path: p }, (res) => {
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
async function press(cdp, key, code, vk, text) {
  const params = { key, code, windowsVirtualKeyCode: vk };
  if (text !== undefined) { params.text = text; params.unmodifiedText = text; }
  await cdp.send('Input.dispatchKeyEvent', { type: text !== undefined ? 'keyDown' : 'rawKeyDown', ...params });
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key, code, windowsVirtualKeyCode: vk });
  await sleep(150);
}
async function overflowInfo(cdp) {
  return js(cdp, `(() => {
    const de = document.documentElement;
    const iw = window.innerWidth;
    const bad = [...document.querySelectorAll('*')].map((el) => {
      const r = el.getBoundingClientRect();
      return { tag: el.tagName, cls: String(el.className || '').slice(0, 50), right: Math.round(r.right), width: Math.round(r.width) };
    }).filter((x) => x.right > iw + 1 && x.width > 0).slice(0, 5);
    return { scrollWidth: de.scrollWidth, bodyScrollWidth: document.body ? document.body.scrollWidth : 0, innerWidth: iw, offenders: bad };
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
  pass('M21F-A01', '管理员登录离开 /login', left, '非 /login', await js(cdp, 'location.pathname'));
  return left;
}

/* ---------------- 注入：错误 / 空 / 慢 ---------------- */
const fetchState = { mode: null, summary: null };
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
    if (fetchState.mode === 'nocheckin' && isSummary) {
      const base = { ...(fetchState.summary || {}) };
      delete base.checkin;
      delete base.accounts;
      return json(base);
    }
    if (fetchState.mode === 'delay' && isSummary) {
      setTimeout(() => { json(fetchState.summary || {}).catch(() => {}); }, 3000);
      return;
    }
    return cdp.send('Fetch.continueRequest', { requestId: p.requestId }).catch(() => {});
  });
}
async function enableFetch(cdp, mode) {
  fetchState.mode = mode;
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

async function main() {
  if (!CHROME) { console.error('找不到 Chromium'); process.exit(2); }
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

    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
    record('M21F-A00', 'Chromium/CDP 就绪', 'PASS', 'CDP ready', (await getJson('/json/version'))['Browser']);

    for (const vp of [{ name: '375', width: 375, height: 812 }, { name: '1440', width: 1440, height: 900 }]) {
      await cdp.send('Emulation.setDeviceMetricsOverride', { width: vp.width, height: vp.height, deviceScaleFactor: 1, mobile: false });
      await navigate(cdp, `${BASE}/login`, 700);
      const info = await overflowInfo(cdp);
      const o = info.scrollWidth > info.innerWidth + 1 || info.bodyScrollWidth > info.innerWidth + 1;
      pass(`M21F-V-${vp.name}-login`, `${vp.name} 登录页无横向溢出`, !o, 'scrollWidth<=innerWidth',
        `${info.scrollWidth}/${info.bodyScrollWidth} vs ${info.innerWidth}`, JSON.stringify(info.offenders));
      await shot(cdp, `m21f-${vp.name}-login`);
    }

    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
    if (!(await login(cdp))) console.error('登录失败');
    consoleErrors.length = 0;

    for (const vp of VIEWPORTS) {
      await cdp.send('Emulation.setDeviceMetricsOverride', { width: vp.width, height: vp.height, deviceScaleFactor: 1, mobile: false });
      for (const page of PAGES) {
        try {
          await navigate(cdp, `${BASE}${page.path}`, 1000);
          const text = await bodyText(cdp);
          const info = await overflowInfo(cdp);
          const o = info.scrollWidth > info.innerWidth + 1 || info.bodyScrollWidth > info.innerWidth + 1;
          pass(`M21F-V-${vp.name}-${page.name}`, `${vp.name} ${page.name} 无横向溢出`, !o, 'scrollWidth<=innerWidth',
            `${info.scrollWidth}/${info.bodyScrollWidth} vs ${info.innerWidth}`, JSON.stringify(info.offenders));
          const pathOk = (await js(cdp, 'location.pathname')) === page.path;
          pass(`M21F-R-${vp.name}-${page.name}`, `${vp.name} ${page.name} 可渲染`, pathOk && text.trim().length > 0,
            page.path, `${await js(cdp, 'location.pathname')} text=${text.length}`);
          for (const must of page.must) {
            pass(`M21F-T-${vp.name}-${page.name}`, `${vp.name} ${page.name} 含「${must}」`, text.includes(must), must, text.slice(0, 60).replace(/\n/g, ' | '));
          }
          pass(`M21F-B-${vp.name}-${page.name}`, `${vp.name} ${page.name} 无 NaN/undefined`, !/NaN|undefined/.test(text),
            '无', /NaN/.test(text) ? 'NaN' : /undefined/.test(text) ? 'undefined' : '无');
          await shot(cdp, `m21f-${vp.name}-${page.name}`);
        } catch (err) {
          record(`M21F-V-${vp.name}-${page.name}`, `${vp.name} ${page.name}`, 'UNTESTED', '页面可用', String(err).slice(0, 300));
        }
      }
    }

    // ---------- 首页口径一致性（1440） ----------
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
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
          text: (c.innerText || '').replace(/\s+/g, ' ').trim(),
        }));
        return { summary, accounts, platforms, balances, jobs, cards, text: document.body.innerText };
      })()`);
      capturedSummary = data.summary;
      const exp = expectedFromApi(data);
      const card = (needle) => (data.cards.find((c) => c.label.includes(needle)) || { value: '' }).value;
      const signedCard = card('今日已签').replace(/\s+/g, ' ').trim();
      const expectSigned = exp.total > 0 ? `${exp.signed} / ${exp.total}` : '—';
      pass('M21F-O01', '首页「今日已签」与 /accounts+/jobs 复算一致', signedCard === expectSigned, expectSigned, `${signedCard} cards=${JSON.stringify(data.cards)}`);
      const incidentCard = card('需处理异常').trim();
      pass('M21F-O02', '首页「需处理异常」= 现存账号可操作异常数', incidentCard === String(exp.incidents), String(exp.incidents), incidentCard);
      const balanceText = card('可领积分合计');
      const totalsOk = exp.totals.length === 0 ? balanceText.includes('—') : exp.totals.every((t) => balanceText.includes(t.text));
      pass('M21F-O03', '首页「可领积分合计」按单位复算一致', totalsOk, JSON.stringify(exp.totals), balanceText.replace(/\s+/g, '|'));
      pass('M21F-O04', '首页业务日期与 /summary 一致', (data.text || '').includes(exp.businessDate || 'NO_DATE'), exp.businessDate, (data.text || '').slice(0, 100));
      pass('M21F-O05', '首页无 NaN/undefined', !/NaN|undefined/.test(data.text || ''), '无', 'ok');

      const s = data.summary || {};
      const ck = s.checkin || {};
      const ac = s.accounts || {};
      const hasFields = ['expected', 'signed', 'checked', 'need_login'].every((k) => Number.isFinite(ck[k]))
        && ['total', 'archived', 'disabled', 'enabled'].every((k) => Number.isFinite(ac[k]));
      pass('M21F-O06', '/summary 含稳定字段 checkin/accounts', hasFields,
        'checkin{expected,signed,checked,need_login}+accounts{total,archived,disabled,enabled}',
        JSON.stringify({ checkin: ck, accounts: ac }).slice(0, 300));
      const signedCell = data.cards.find((c) => c.label.includes('今日已签')) || { value: '', text: '' };
      const signedText = (signedCell.value || '').replace(/\s+/g, ' ').trim();
      const signedCardText = signedCell.text || '';
      const expectUi = ck.expected > 0 ? `${ck.signed} / ${ck.expected}` : '—';
      const noteOk = ck.expected > 0
        ? (ck.expected - ck.signed > 0
          ? signedCardText.includes(`${ck.expected - ck.signed} 个还没签`)
          : signedCardText.includes('今天都签完了'))
        : signedCardText.includes('今天没有可签到的账号');
      pass('M21F-O07', '首页「今日已签」= summary.checkin.signed/expected', signedText === expectUi && noteOk,
        expectUi, `${signedText} | ${signedCardText.slice(0, 120)}`);
      const archivedNote = ac.archived > 0 ? `（另有 ${ac.archived} 个归档）` : '';
      const disabledNote = ac.disabled > 0 ? ` · ${ac.disabled} 个已停用` : '';
      const expectAccounts = `共 ${ac.total} 个账号${archivedNote}${disabledNote}`;
      pass('M21F-O08', '首页账号计数子行 = summary.accounts.total/archived/disabled',
        signedCardText.includes(expectAccounts), expectAccounts, signedCardText.slice(0, 160));
      pass('M21F-O09', '首页数字无空白/0 回归（checkin 有值时）',
        ck.expected === 0 || (signedText !== '—' && signedText !== '0 / 0' && signedText !== ''),
        '非空且非 0 / 0', `signed="${signedText}" expected=${ck.expected} signed=${ck.signed}`);
    } catch (err) {
      record('M21F-O01', '首页数字一致性', 'UNTESTED', '与接口一致', String(err).slice(0, 300));
    }

    // ---------- 字段缺失回退：应显示「—」而不是本地估算 ----------
    try {
      fetchState.summary = capturedSummary;
      await enableFetch(cdp, 'nocheckin');
      await navigate(cdp, `${BASE}/`, 1300);
      const c = await js(cdp, `(() => {
        const card = [...document.querySelectorAll('.status-card')].find((x) => (x.innerText || '').includes('今日已签'));
        if (!card) return null;
        return { value: (card.querySelector('.status-card__value')?.innerText || '').trim(), text: (card.innerText || '').replace(/\\s+/g, ' ').trim() };
      })()`);
      const noEstimate = !!c && c.value === '—' && !/个账号/.test(c.text);
      pass('M21F-O10', 'summary 缺 checkin/accounts 时显示「—」，不本地估算', noEstimate,
        'value=— 且无账号子行', JSON.stringify(c));
      await shot(cdp, 'm21f-state-no-checkin');
      await disableFetch(cdp);
    } catch (err) {
      record('M21F-O10', '字段缺失回退', 'UNTESTED', '显示 —', String(err).slice(0, 300));
      await disableFetch(cdp).catch(() => {});
    }

    // ---------- 新供应商卡片与登录入口（1440） ----------
    const cardInfo = async (needle) => js(cdp, `(() => {
      const card = [...document.querySelectorAll('.provider-card')].find((el) => (el.getAttribute('aria-label') || '').includes(${JSON.stringify(needle)}));
      return card ? { text: card.innerText, aria: card.getAttribute('aria-label') } : null;
    })()`);
    try {
      await navigate(cdp, `${BASE}/providers`, 1200);
      const mm = await cardInfo('MiniMax');
      pass('M21F-P01', '供应商卡片 MiniMax 显示「仅查询」', !!mm && mm.text.includes('仅查询'), '仅查询', mm ? mm.text.replace(/\n/g, ' | ').slice(0, 160) : 'card missing');
      const tr = await cardInfo('Trae');
      pass('M21F-P02', '供应商卡片 Trae 显示「已接入」', !!tr && tr.text.includes('已接入'),
        '已接入（登录入口在详情页验证）', tr ? tr.text.replace(/\n/g, ' | ').slice(0, 160) : 'card missing');
      const qd = await cardInfo('Qoder');
      pass('M21F-P03', '供应商卡片 Qoder 显示「已接入」', !!qd && qd.text.includes('已接入'),
        '已接入（登录入口在详情页验证）', qd ? qd.text.replace(/\n/g, ' | ').slice(0, 160) : 'card missing');

      await navigate(cdp, `${BASE}/providers/minimax_cn`, 1100);
      let t = await bodyText(cdp);
      pass('M21F-P04', 'MiniMax 详情登录方式=导入登录态', /导入登录态/.test(t), '导入登录态', (t.split('\n').find((l) => l.includes('登录方式')) || t.slice(0, 100)).trim());
      const mmBtn = await js(cdp, `(() => {
        const btn = [...document.querySelectorAll('button')].find((b) => b.innerText.trim() === '添加账号');
        return btn ? { disabled: btn.disabled } : { missing: true };
      })()`);
      pass('M21F-P05', 'MiniMax 详情「添加账号」可用', mmBtn.found !== false && !mmBtn.disabled && !mmBtn.missing, 'enabled', JSON.stringify(mmBtn));
      const checkinBtns = await js(cdp, `[...document.querySelectorAll('button')].filter((b) => /签到/.test(b.innerText)).length`);
      pass('M21F-P06', 'MiniMax 详情无签到按钮（仅查询客户端）', checkinBtns === 0, '0 个签到按钮', `count=${checkinBtns}`);
      await shot(cdp, 'm21f-1440-minimax');

      await navigate(cdp, `${BASE}/providers/qoder_cn`, 1100);
      t = await bodyText(cdp);
      pass('M21F-P07', 'Qoder 详情登录方式含 PAT', /访问令牌（PAT）/.test(t), '访问令牌（PAT）', (t.split('\n').find((l) => l.includes('登录方式')) || '').trim());
      await shot(cdp, 'm21f-1440-qoder');

      await navigate(cdp, `${BASE}/providers/trae_cn`, 1100);
      t = await bodyText(cdp);
      pass('M21F-P08', 'TRAE 详情登录方式=导入登录态', /导入登录态/.test(t), '导入登录态', (t.split('\n').find((l) => l.includes('登录方式')) || '').trim());
      await shot(cdp, 'm21f-1440-trae');

      await navigate(cdp, `${BASE}/providers/qwen_office`, 1000);
      const qwenBtn = await js(cdp, `(() => {
        const btn = [...document.querySelectorAll('button')].find((b) => b.innerText.trim() === '添加账号');
        return btn ? { disabled: btn.disabled, title: btn.title } : { missing: true };
      })()`);
      pass('M21F-P09', '未接入平台按钮禁用', !!qwenBtn.disabled, 'disabled=true', JSON.stringify(qwenBtn));
      const qwenDetail = await js(cdp, `({ text: document.body.innerText, disabled: (() => { const b = [...document.querySelectorAll('button')].find((x) => x.innerText.trim() === '添加账号'); return b ? b.disabled : null; })() })`);
      pass('M21F-P12', '详情页：千问仍「尚未接入」+「添加账号」禁用',
        /尚未接入/.test(qwenDetail.text) && qwenDetail.disabled === true,
        '尚未接入 且 disabled=true', JSON.stringify({ disabled: qwenDetail.disabled, hasText: /尚未接入/.test(qwenDetail.text) }));

      await navigate(cdp, `${BASE}/providers`, 1000);
      const manualCards = [];
      for (const name of ['千问办公', 'CodeArts Doer', '豆包工作']) {
        manualCards.push([name, await cardInfo(name)]);
      }
      const badManual = manualCards.filter(([, c]) => !c || !c.text.includes('仅人工记账') || c.text.includes('尚未接入'));
      pass('M21F-P10', '卡片：千问/CodeArts/豆包显示「仅人工记账」，不混用「尚未接入」', badManual.length === 0,
        '3/3 仅人工记账', badManual.length ? JSON.stringify(badManual.map(([n, c]) => [n, c && c.text.replace(/\n/g, ' | ').slice(0, 90)])) : '3/3 ok');
      const lob = await cardInfo('LobsterAI');
      pass('M21F-P11', '卡片：LobsterAI 仍「尚未接入」，不混用「仅人工记账」',
        !!lob && lob.text.includes('尚未接入') && !lob.text.includes('仅人工记账'),
        '尚未接入', lob ? lob.text.replace(/\n/g, ' | ').slice(0, 160) : 'card missing');
    } catch (err) {
      record('M21F-P01', '新供应商入口', 'UNTESTED', '按 login_methods 渲染', String(err).slice(0, 300));
    }

    // ---------- Tab / Enter / Esc ----------
    try {
      await navigate(cdp, `${BASE}/providers`, 1000);
      const seq = [];
      for (let i = 0; i < 14; i++) {
        await press(cdp, 'Tab', 'Tab', 9);
        seq.push(await js(cdp, `(() => {
          const el = document.activeElement;
          if (!el) return null;
          const cs = getComputedStyle(el);
          return { tag: el.tagName, text: (el.innerText || el.getAttribute('aria-label') || '').trim().slice(0, 24),
            role: el.getAttribute('role'), tab: el.getAttribute('tabindex'),
            outline: cs.outlineStyle + ' ' + cs.outlineWidth, shadow: cs.boxShadow !== 'none' };
        })()`));
      }
      const good = seq.filter((s) => s && ['A', 'BUTTON', 'INPUT', 'SELECT', 'TEXTAREA'].includes(s.tag));
      const distinct = new Set(good.map((s) => `${s.tag}:${s.text}`));
      pass('M21F-K01', 'Tab 可依次到达交互元素', good.length >= 10 && distinct.size >= 6, '>=10 次命中 / >=6 个不同元素',
        `hits=${good.length} distinct=${distinct.size} seq=${seq.map((s) => s && s.tag + ':' + s.text).join(' > ').slice(0, 200)}`);
      const outlined = good.filter((s) => s.shadow || !/none 0px/.test(s.outline));
      pass('M21F-K02', '焦点有可见样式（outline 或 shadow）', outlined.length > 0, '>=1 个焦点可见', `${outlined.length}/${good.length}`);
      await shot(cdp, 'm21f-1440-focus');

      // Enter 打开 WorkBuddy 抽屉，Esc 关闭
      await navigate(cdp, `${BASE}/providers/workbuddy_cn`, 1000);
      const focusResult = await js(cdp, `(() => {
        const btn = [...document.querySelectorAll('button')].find((b) => b.innerText.trim() === '添加账号');
        if (!btn) return { found: false };
        btn.focus();
        return { found: true, focused: document.activeElement === btn };
      })()`);
      let opened = false;
      if (focusResult.focused) {
        await press(cdp, 'Enter', 'Enter', 13, '\r');
        opened = await waitFor(cdp, `!!document.querySelector('.drawer__panel, .drawer')`, 4000);
      }
      pass('M21F-K03', 'Enter 可激活「添加账号」打开抽屉', opened, '抽屉打开', JSON.stringify(focusResult));
      let closed = false;
      if (opened) {
        await press(cdp, 'Escape', 'Escape', 27);
        closed = await waitFor(cdp, `!document.querySelector('.drawer__panel, .drawer')`, 4000);
      }
      pass('M21F-K04', 'Esc 可关闭抽屉', closed, '抽屉关闭', `opened=${opened}`);
    } catch (err) {
      record('M21F-K01', '键盘可达性', 'UNTESTED', 'Tab/Enter/Esc', String(err).slice(0, 300));
    }

    // ---------- 加载态 / 错误态 / 空态 ----------
    try {
      await enableFetch(cdp, 'delay');
      await cdp.send('Page.navigate', { url: `${BASE}/` });
      await sleep(700);
      const t = await bodyText(cdp);
      const skeletons = await js(cdp, 'document.querySelectorAll(".skeleton, .skeleton--line").length');
      pass('M21F-S01', '加载态有骨架屏', skeletons > 0 || /正在读取|加载中/.test(t), 'skeleton>0', `skeletons=${skeletons}`);
      await shot(cdp, 'm21f-state-loading');
      await sleep(4000);
      await disableFetch(cdp);
    } catch (err) {
      record('M21F-S01', '加载态', 'UNTESTED', '骨架屏', String(err).slice(0, 300));
      await disableFetch(cdp).catch(() => {});
    }
    try {
      await enableFetch(cdp, 'error');
      await navigate(cdp, `${BASE}/`, 1200);
      const t = await bodyText(cdp);
      pass('M21F-S02', '总览 500 显示错误态', /总览加载失败|加载失败|重试/.test(t), '总览加载失败', t.slice(0, 100).replace(/\n/g, ' | '));
      pass('M21F-S03', '错误态无假余额/NaN', !/可领积分合计\s*[0-9]/.test(t) && !/NaN|undefined/.test(t), '无', t.slice(0, 100).replace(/\n/g, ' | '));
      await shot(cdp, 'm21f-state-error');
      await disableFetch(cdp);
    } catch (err) {
      record('M21F-S02', '错误态', 'UNTESTED', '错误态', String(err).slice(0, 300));
      await disableFetch(cdp).catch(() => {});
    }
    try {
      fetchState.summary = capturedSummary;
      await enableFetch(cdp, 'empty');
      await navigate(cdp, `${BASE}/`, 1200);
      const t = await bodyText(cdp);
      pass('M21F-S04', '无账号显示空态', /还没有账号|去添加账号/.test(t), '还没有账号', t.slice(0, 100).replace(/\n/g, ' | '));
      pass('M21F-S05', '空态无假数字', !/可领积分合计\s*[0-9]/.test(t) && !/NaN|undefined/.test(t), '无', t.slice(0, 100).replace(/\n/g, ' | '));
      await shot(cdp, 'm21f-state-empty');
      await disableFetch(cdp);
    } catch (err) {
      record('M21F-S04', '空态', 'UNTESTED', '空态', String(err).slice(0, 300));
      await disableFetch(cdp).catch(() => {});
    }

    // 注入产生的资源错误属预期，从这里开始重新计页面错误
    consoleErrors.length = 0;
    for (const [p, name] of [['/providers', 'providers'], ['/providers/minimax_cn', 'minimax'], ['/accounts', 'accounts'], ['/schedule', 'schedule'], ['/runs', 'runs'], ['/settings', 'settings']]) {
      await navigate(cdp, `${BASE}${p}`, 800).catch(() => {});
    }
    pass('M21F-C01', '常规页面无控制台错误', consoleErrors.filter((e) => !/favicon/i.test(e)).length === 0,
      '0 errors', consoleErrors.slice(0, 4).join(' | ') || '0');

    const passedN = results.filter((r) => r.status === 'PASS').length;
    const failedN = results.filter((r) => r.status === 'FAIL').length;
    const untestedN = results.filter((r) => r.status === 'UNTESTED').length;
    const payload = { base: BASE, generated_at: new Date().toISOString(), chrome: CHROME,
      counts: { total: results.length, pass: passedN, fail: failedN, untested: untestedN }, results, console: consoleErrors };
    fs.writeFileSync(path.join(LOGS, 'cdp-m21f.json'), JSON.stringify(payload, null, 2), 'utf-8');
    fs.writeFileSync(path.join(LOGS, 'cdp-m21f.txt'),
      results.map((r) => `${r.status.padEnd(9)} ${r.id}  ${r.name}  期望=${r.expected}  实际=${r.actual}`).join('\n')
      + `\n\n合计 ${results.length}：PASS=${passedN} FAIL=${failedN} UNTESTED=${untestedN}\n`, 'utf-8');
    console.log(`\n合计 ${results.length}：PASS=${passedN} FAIL=${failedN} UNTESTED=${untestedN}`);
    cdp.close();
    process.exit(failedN === 0 ? 0 : 1);
  } finally {
    try { chrome.kill(); } catch { /* ignore */ }
  }
}

main().catch((err) => { console.error('E2E 失败：', err); process.exit(2); });
