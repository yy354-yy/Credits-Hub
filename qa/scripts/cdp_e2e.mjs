#!/usr/bin/env node
/**
 * AI Credits Hub 验收 E2E：用本机 Chromium + CDP 驱动，不依赖 npm 包/外网。
 *
 * 覆盖 T24/A07：四尺寸（1920×1080、1440×900、1024×768、390×844）、六页导航、
 * 状态映射文字、无横向溢出、控制台错误检查、截图。
 *
 * 用法（项目根，服务已在 BASE 运行且 HUB_STATIC_DIR 指向 frontend/dist）：
 *   node qa/scripts/cdp_e2e.mjs --base http://127.0.0.1:8081 --user admin --pass password123
 *
 * 输出：qa/screenshots/<project>-<page>.png、qa/logs/cdp-e2e.json、qa/logs/cdp-e2e.txt
 * 说明：Chromium 来自 ms-playwright 缓存；只访问 BASE（localhost），无外部请求。
 */
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const QA = path.resolve(__dirname, '..');
const SHOTS = path.join(QA, 'screenshots');
const LOGS = path.join(QA, 'logs');
const args = process.argv.slice(2);
const opt = (name, def) => {
  const i = args.indexOf(name);
  return i >= 0 ? args[i + 1] : def;
};
const BASE = (opt('--base', 'http://127.0.0.1:8081')).replace(/\/$/, '');
const USER = opt('--user', 'admin');
const PASS = opt('--pass', 'password123');
const chromeCandidates = [
  path.join(process.env.LOCALAPPDATA || '', 'ms-playwright', 'chromium-1255', 'chrome-win64', 'chrome.exe'),
  path.join(process.env.LOCALAPPDATA || '', 'ms-playwright', 'chromium-1255', 'chrome-win', 'chrome.exe'),
];
const CHROME = chromeCandidates.find((p) => fs.existsSync(p));
const DEBUG_PORT = 9333;
const PROFILE = path.join(QA, 'tmp', 'cdp-profile');

const VIEWPORTS = [
  { project: 'desktop-1920', width: 1920, height: 1080 },
  { project: 'desktop-1440', width: 1440, height: 900 },
  { project: 'tablet-1024', width: 1024, height: 768 },
  { project: 'mobile-390', width: 390, height: 844 },
];
const PAGES = [
  { path: '/', name: 'overview', must: ['总览'] },
  { path: '/accounts', name: 'accounts', must: ['账号'] },
  { path: '/balances', name: 'balances', must: ['额度'] },
  { path: '/schedule', name: 'schedule', must: ['调度'] },
  { path: '/runs', name: 'runs', must: ['运行'] },
  { path: '/settings', name: 'settings', must: ['设置'] },
];

const results = [];
const consoleErrors = [];
let creds = null;

function record(id, name, pass, expected, actual) {
  results.push({ id, name, pass: !!pass, expected, actual: String(actual).slice(0, 500) });
  console.log(`${pass ? 'PASS' : 'FAIL'}  ${id}  ${name}  | 实际: ${String(actual).slice(0, 240)}`);
}

function getJson(pathname) {
  return new Promise((resolve, reject) => {
    http.get({ host: '127.0.0.1', port: DEBUG_PORT, path: pathname }, (res) => {
      let data = '';
      res.on('data', (c) => (data += c));
      res.on('end', () => {
        try { resolve(JSON.parse(data)); } catch (e) { reject(new Error(`bad json ${pathname}: ${data.slice(0, 200)}`)); }
      });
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
    this.events = [];
    this.ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result);
      } else if (msg.method) {
        this.events.push(msg);
      }
    };
  }
  async open() {
    if (this.ws.readyState === WebSocket.OPEN) return;
    await new Promise((resolve, reject) => {
      this.ws.onopen = resolve;
      this.ws.onerror = reject;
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

async function evalJs(cdp, expression, awaitPromise = true) {
  const r = await cdp.send('Runtime.evaluate', {
    expression, returnByValue: true, awaitPromise, userGesture: true,
  });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.text || 'JS exception');
  return r.result?.value;
}

async function navigate(cdp, url) {
  cdp.events.length = 0;
  await cdp.send('Page.navigate', { url });
  const end = Date.now() + 20000;
  while (Date.now() < end) {
    try {
      const state = await evalJs(cdp, 'document.readyState');
      if (state === 'complete') { await new Promise((r) => setTimeout(r, 800)); return; }
    } catch { /* navigation in flight */ }
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error(`navigate timeout: ${url}`);
}

async function login(cdp) {
  await navigate(cdp, `${BASE}/login`);
  const filled = await evalJs(cdp, `(() => {
    const u = document.querySelector('input[name=username], input[type=text], input:not([type])');
    const p = document.querySelector('input[type=password]');
    if (!u || !p) return false;
    u.value = ${JSON.stringify(USER)}; u.dispatchEvent(new Event('input', { bubbles: true }));
    p.value = ${JSON.stringify(PASS)}; p.dispatchEvent(new Event('input', { bubbles: true }));
    const form = u.closest('form');
    if (form) form.requestSubmit ? form.requestSubmit() : form.submit();
    else (document.querySelector('button[type=submit], button') || {}).click?.();
    return true;
  })()`);
  record('A07-login', '登录表单可填写并提交', filled, 'true', String(filled));
  const end = Date.now() + 20000;
  let pathname = '';
  while (Date.now() < end) {
    try { pathname = await evalJs(cdp, 'location.pathname'); } catch { /* ignore */ }
    if (pathname && pathname !== '/login') break;
    await new Promise((r) => setTimeout(r, 300));
  }
  record('A07-login', '登录后离开 /login', pathname !== '/login', '非 /login', pathname);
  creds = await evalJs(cdp, `(() => {
    try { return { token: document.cookie }; } catch { return null; }
  })()`);
}

async function checkPage(cdp, viewport, page) {
  await navigate(cdp, `${BASE}${page.path}`);
  const info = await evalJs(cdp, `(() => {
    const de = document.documentElement;
    const body = document.body;
    return {
      pathname: location.pathname,
      title: document.title,
      text: (body ? body.innerText : '').slice(0, 4000),
      scrollWidth: de.scrollWidth,
      innerWidth: window.innerWidth,
      bodyScrollWidth: body ? body.scrollWidth : 0,
      buttons: document.querySelectorAll('button').length,
      links: document.querySelectorAll('a').length,
    };
  })()`);
  const overflow = info.scrollWidth > info.innerWidth + 1 || info.bodyScrollWidth > info.innerWidth + 1;
  let offenders = [];
  if (overflow) {
    offenders = await evalJs(cdp, `(() => Array.from(document.querySelectorAll('*')).map(el => {
      const r = el.getBoundingClientRect();
      return { tag: el.tagName, cls: (el.className || '').toString().slice(0, 60), right: Math.round(r.right), width: Math.round(r.width), text: (el.innerText || '').slice(0, 40) };
    }).filter(x => x.right > window.innerWidth + 1 && x.width > 0).slice(0, 8))()`);
  }
  record('T24', `${viewport.project} ${page.name} 无横向溢出`, !overflow,
    'scrollWidth<=innerWidth',
    `${info.scrollWidth}/${info.bodyScrollWidth} vs ${info.innerWidth}` + (overflow ? ` offenders=${JSON.stringify(offenders)}` : ''));
  record('A07', `${viewport.project} ${page.name} 页面可渲染`, info.pathname === page.path && info.text.length > 0,
    page.path, `${info.pathname} text=${info.text.length}`);
  for (const must of page.must) {
    record('A07', `${viewport.project} ${page.name} 关键词「${must}」`, info.text.includes(must), must, info.text.slice(0, 120));
  }
  if (page.name === 'runs') {
    const hasSuccess = info.text.includes('领取成功');
    const hasAlready = info.text.includes('今日已领');
    const hasDrift = info.text.includes('契约变化');
    record('A07', '状态映射含中文文字（领取成功/今日已领/契约变化）',
      hasSuccess && hasAlready && hasDrift, '三个状态文字', `${hasSuccess}/${hasAlready}/${hasDrift}`);
  }
  const shot = await cdp.send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true });
  fs.mkdirSync(SHOTS, { recursive: true });
  const file = path.join(SHOTS, `${viewport.project}-${page.name}.png`);
  fs.writeFileSync(file, Buffer.from(shot.data, 'base64'));
  return { ...info, file };
}

async function main() {
  if (!CHROME) {
    console.error('找不到 Chromium：' + chromeCandidates.join(' | '));
    process.exit(2);
  }
  fs.mkdirSync(LOGS, { recursive: true });
  fs.mkdirSync(SHOTS, { recursive: true });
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

    const health = await getJson('/json/version');
    record('A07', 'Chromium 启动并连接 CDP', !!health['Browser'], 'CDP ready', health['Browser']);

    for (const vp of VIEWPORTS) {
      await cdp.send('Emulation.setDeviceMetricsOverride', {
        width: vp.width, height: vp.height, deviceScaleFactor: 1, mobile: false,
      });
      if (vp.project === 'desktop-1920') await login(cdp);
      for (const page of PAGES) {
        try {
          await checkPage(cdp, vp, page);
        } catch (err) {
          record('T24', `${vp.project} ${page.name} 打开失败`, false, page.path, String(err).slice(0, 300));
        }
      }
    }

    // 控制台/页面异常
    const runtimeErrors = cdp.events
      .filter((e) => e.method === 'Runtime.exceptionThrown')
      .map((e) => e.params?.exceptionDetails?.text || 'exception');
    const logErrors = cdp.events
      .filter((e) => e.method === 'Log.entryAdded' && ['error', 'warning'].includes(e.params?.entry?.level))
      .map((e) => `${e.params.entry.level}: ${e.params.entry.text}`);
    const allErrors = [...runtimeErrors, ...logErrors];
    record('A07', '无页面异常/控制台错误', allErrors.length === 0, '0 errors', allErrors.slice(0, 5).join(' | ') || '0');

    const pass = results.filter((r) => r.pass).length;
    const fail = results.length - pass;
    const payload = {
      base: BASE, generated_at: new Date().toISOString(), chrome: CHROME,
      counts: { total: results.length, pass, fail }, results, console: allErrors,
    };
    fs.writeFileSync(path.join(LOGS, 'cdp-e2e.json'), JSON.stringify(payload, null, 2), 'utf-8');
    fs.writeFileSync(path.join(LOGS, 'cdp-e2e.txt'),
      results.map((r) => `${r.pass ? 'PASS' : 'FAIL'}  ${r.id}  ${r.name}  期望=${r.expected}  实际=${r.actual}`).join('\n')
      + `\n\n合计 ${results.length}：PASS=${pass} FAIL=${fail}\n`, 'utf-8');
    console.log(`\n合计 ${results.length}：PASS=${pass} FAIL=${fail}`);
    cdp.close();
    process.exit(fail === 0 ? 0 : 1);
  } finally {
    try { chrome.kill(); } catch { /* ignore */ }
  }
}

main().catch((err) => {
  console.error('E2E 失败：', err);
  process.exit(2);
});
