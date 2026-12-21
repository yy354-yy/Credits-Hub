#!/usr/bin/env node
/** 定位移动端 /accounts 横向溢出的具体元素（仅本机，Chromium CDP）。 */
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const QA = path.resolve(__dirname, '..');
const BASE = process.argv[2] || 'http://127.0.0.1:8081';
const CHROME = path.join(process.env.LOCALAPPDATA, 'ms-playwright', 'chromium-1255', 'chrome-win64', 'chrome.exe');
const PORT = 9334;
const profile = path.join(QA, 'tmp', 'cdp-probe-profile');
const getJson = (p) => new Promise((res, rej) => http.get({ host: '127.0.0.1', port: PORT, path: p }, (r) => {
  let d = ''; r.on('data', (c) => (d += c)); r.on('end', () => { try { res(JSON.parse(d)); } catch (e) { rej(e); } });
}).on('error', rej));

class CDP {
  constructor(url) {
    this.ws = new WebSocket(url); this.id = 0; this.pending = new Map();
    this.ws.onmessage = (ev) => {
      const m = JSON.parse(ev.data);
      if (m.id && this.pending.has(m.id)) { const p = this.pending.get(m.id); this.pending.delete(m.id); m.error ? p.rej(m.error) : p.res(m.result); }
    };
  }
  open() { return new Promise((res, rej) => { this.ws.onopen = res; this.ws.onerror = rej; }); }
  send(method, params = {}) { const id = ++this.id; return new Promise((res, rej) => { this.pending.set(id, { res, rej }); this.ws.send(JSON.stringify({ id, method, params })); }); }
}

const evalJs = async (cdp, expression) => {
  const r = await cdp.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.text);
  return r.result.value;
};
const nav = async (cdp, url) => {
  await cdp.send('Page.navigate', { url });
  for (let i = 0; i < 60; i++) { await new Promise((r) => setTimeout(r, 200)); try { if (await evalJs(cdp, 'document.readyState') === 'complete') { await new Promise((r) => setTimeout(r, 600)); return; } } catch {} }
};

const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-first-run', '--disable-background-networking',
  `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, 'about:blank'], { stdio: 'ignore' });
try {
  let ver = null;
  for (let i = 0; i < 50 && !ver; i++) { try { ver = await getJson('/json/version'); } catch { await new Promise((r) => setTimeout(r, 200)); } }
  const page = (await getJson('/json/list')).find((p) => p.type === 'page');
  const cdp = new CDP(page.webSocketDebuggerUrl); await cdp.open();
  await cdp.send('Page.enable'); await cdp.send('Runtime.enable');
  await cdp.send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: false });
  await nav(cdp, `${BASE}/login`);
  await evalJs(cdp, `fetch('/api/v1/auth/login',{method:'POST',headers:{'Content-Type':'application/json','Origin':location.origin},body:JSON.stringify({username:'admin',password:'password123'})}).then(r=>r.status)`);
  await nav(cdp, `${BASE}/accounts`);
  const out = await evalJs(cdp, `(() => {
    const vw = innerWidth;
    const all = Array.from(document.querySelectorAll('*'));
    const wide = all.map(el => { const r = el.getBoundingClientRect(); const cs = getComputedStyle(el);
      return { tag: el.tagName, cls: (el.className||'').toString().slice(0,70), right: Math.round(r.right), width: Math.round(r.width), overflowX: cs.overflowX, minWidth: cs.minWidth, position: cs.position, display: cs.display };
    }).filter(x => x.right > vw + 1);
    const table = document.querySelector('table.account-table');
    const ancestors = [];
    for (let el = table; el && el !== document.documentElement; el = el.parentElement) {
      const cs = getComputedStyle(el); const r = el.getBoundingClientRect();
      ancestors.push({ tag: el.tagName, cls: (el.className||'').toString().slice(0,70), width: Math.round(r.width), right: Math.round(r.right), overflowX: cs.overflowX, minWidth: cs.minWidth, padding: cs.padding, margin: cs.margin });
    }
    return { vw, docScrollWidth: document.documentElement.scrollWidth, bodyScrollWidth: document.body.scrollWidth, wide: wide.slice(0,25), ancestors };
  })()`);
  console.log(JSON.stringify(out, null, 2));
  fs.writeFileSync(path.join(QA, 'logs', 'cdp-overflow-probe.json'), JSON.stringify(out, null, 2), 'utf-8');
} finally { chrome.kill(); }
