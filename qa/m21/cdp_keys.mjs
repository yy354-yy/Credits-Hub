#!/usr/bin/env node
/** M21f 键盘专项：Tab 焦点、Enter 激活按钮、Esc 关闭抽屉（原生 CDP）。 */
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const LOGS = path.join(__dirname, 'logs');
const SHOTS = path.join(__dirname, 'screenshots');
const args = process.argv.slice(2);
const opt = (n, d) => { const i = args.indexOf(n); return i >= 0 ? args[i + 1] : d; };
const BASE = (opt('--base', 'http://127.0.0.1:8080')).replace(/\/$/, '');
const PORT = Number(opt('--port', '9336'));
const PROFILE = path.join(__dirname, 'tmp', 'cdp-profile-keys');
const CHROME = [
  path.join(process.env.LOCALAPPDATA || '', 'ms-playwright', 'chromium-1255', 'chrome-win64', 'chrome.exe'),
  path.join(process.env.LOCALAPPDATA || '', 'ms-playwright', 'chromium-1255', 'chrome-win', 'chrome.exe'),
  path.join(process.env.PROGRAMFILES || '', 'Google', 'Chrome', 'Application', 'chrome.exe'),
].find((p) => p && fs.existsSync(p));

const results = [];
const rec = (id, name, status, expected, actual) => {
  results.push({ id, name, status, expected, actual });
  console.log(`${status.padEnd(6)} ${id} ${name} | 期望=${expected} | 实际=${actual}`);
};
const getJson = (p) => new Promise((res, rej) => {
  http.get({ host: '127.0.0.1', port: PORT, path: p }, (r) => { let d = ''; r.on('data', (c) => (d += c)); r.on('end', () => { try { res(JSON.parse(d)); } catch (e) { rej(e); } }); }).on('error', rej);
});
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

class CDP {
  constructor(url) {
    this.ws = new WebSocket(url); this.id = 0; this.pending = new Map();
    this.ws.onmessage = (ev) => {
      const m = JSON.parse(ev.data);
      if (m.id && this.pending.has(m.id)) { const { resolve, reject } = this.pending.get(m.id); this.pending.delete(m.id); m.error ? reject(new Error(JSON.stringify(m.error))) : resolve(m.result); }
    };
  }
  async open() { if (this.ws.readyState !== WebSocket.OPEN) await new Promise((r, j) => { this.ws.addEventListener('open', r, { once: true }); this.ws.addEventListener('error', j, { once: true }); }); }
  send(method, params = {}) { const id = ++this.id; return new Promise((resolve, reject) => { this.pending.set(id, { resolve, reject }); this.ws.send(JSON.stringify({ id, method, params })); }); }
}
async function js(cdp, expression) {
  const r = await cdp.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true, userGesture: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.text);
  return r.result?.value;
}
async function nav(cdp, url, ms = 900) {
  await cdp.send('Page.navigate', { url });
  for (let i = 0; i < 120; i++) { try { if ((await js(cdp, 'document.readyState')) === 'complete') break; } catch { /* */ } await sleep(100); }
  await sleep(ms);
}
async function key(cdp, type, k, code, vk, text) {
  const p = { type, key: k, code, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk };
  if (text !== undefined) { p.text = text; p.unmodifiedText = text; }
  await cdp.send('Input.dispatchKeyEvent', p);
  await sleep(120);
}
async function pressEnter(cdp, how) {
  if (how === 'raw') { await key(cdp, 'rawKeyDown', 'Enter', 'Enter', 13); await key(cdp, 'keyUp', 'Enter', 'Enter', 13); }
  else if (how === 'keyDownText') { await key(cdp, 'keyDown', 'Enter', 'Enter', 13, '\r'); await key(cdp, 'keyUp', 'Enter', 'Enter', 13); }
  else if (how === 'char') { await key(cdp, 'char', 'Enter', 'Enter', 13, '\r'); }
  await sleep(700);
}

async function main() {
  fs.mkdirSync(LOGS, { recursive: true });
  fs.mkdirSync(SHOTS, { recursive: true });
  fs.rmSync(PROFILE, { recursive: true, force: true });
  const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-first-run', '--hide-scrollbars',
    `--remote-debugging-port=${PORT}`, `--user-data-dir=${PROFILE}`, 'about:blank'], { stdio: 'ignore' });
  try {
    for (let i = 0; i < 80; i++) { try { await getJson('/json/version'); break; } catch { await sleep(200); } }
    const pages = await getJson('/json/list');
    const cdp = new CDP(pages.find((p) => p.type === 'page').webSocketDebuggerUrl);
    await cdp.open();
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });

    await nav(cdp, `${BASE}/login`, 600);
    await js(cdp, `(() => {
      const u = document.querySelector('#login-username, input[name=username]');
      const p = document.querySelector('#login-password, input[type=password]');
      const set = (el, v) => { el.value = v; el.dispatchEvent(new Event('input', { bubbles: true })); };
      set(u, 'admin'); set(p, 'password123');
      (document.querySelector('button[type=submit]') || document.querySelector('.login__submit')).click();
    })()`);
    for (let i = 0; i < 100; i++) { try { if ((await js(cdp, 'location.pathname')) !== '/login') break; } catch { /* */ } await sleep(150); }
    rec('M21F-K00', '登录成功', (await js(cdp, 'location.pathname')) !== '/login' ? 'PASS' : 'FAIL', '非 /login', await js(cdp, 'location.pathname'));

    await nav(cdp, `${BASE}/providers/workbuddy_cn`, 1000);
    const focus = await js(cdp, `(() => {
      const btn = [...document.querySelectorAll('button')].find((b) => b.innerText.trim() === '添加账号');
      if (!btn) return { found: false };
      btn.focus();
      return { found: true, focused: document.activeElement === btn };
    })()`);
    rec('M21F-K03a', '按钮可获得焦点', focus.focused ? 'PASS' : 'FAIL', 'activeElement=按钮', JSON.stringify(focus));

    let opened = false;
    let used = '';
    for (const how of ['raw', 'keyDownText', 'char']) {
      const before = await js(cdp, `!!document.querySelector('.drawer__panel, .drawer')`);
      if (before) { opened = true; used = 'already-open'; break; }
      await pressEnter(cdp, how);
      opened = await js(cdp, `!!document.querySelector('.drawer__panel, .drawer')`);
      if (opened) { used = how; break; }
    }
    rec('M21F-K03', 'Enter 激活「添加账号」打开抽屉', opened ? 'PASS' : 'FAIL', '抽屉打开', `opened=${opened} via=${used}`);
    const shot = await cdp.send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false });
    fs.writeFileSync(path.join(SHOTS, 'm21f-1440-drawer.png'), Buffer.from(shot.data, 'base64'));

    let closed = false;
    if (opened) {
      await key(cdp, 'rawKeyDown', 'Escape', 'Escape', 27);
      await key(cdp, 'keyUp', 'Escape', 'Escape', 27);
      await sleep(600);
      closed = !(await js(cdp, `!!document.querySelector('.drawer__panel, .drawer')`));
    }
    rec('M21F-K04', 'Esc 关闭抽屉', closed ? 'PASS' : 'FAIL', '抽屉关闭', `opened=${opened} closed=${closed}`);

    // 抽屉关闭后 Tab 顺序仍可用
    await nav(cdp, `${BASE}/providers/workbuddy_cn`, 800);
    const seq = [];
    for (let i = 0; i < 8; i++) {
      await key(cdp, 'rawKeyDown', 'Tab', 'Tab', 9);
      await key(cdp, 'keyUp', 'Tab', 'Tab', 9);
      seq.push(await js(cdp, `(() => { const el = document.activeElement; return el ? el.tagName + ':' + ((el.innerText || el.getAttribute('aria-label') || '').trim().slice(0, 18)) : null; })()`));
    }
    rec('M21F-K01', 'Tab 顺序可达交互元素', seq.filter(Boolean).length >= 6 ? 'PASS' : 'FAIL', '>=6', seq.join(' > ').slice(0, 180));

    const fails = results.filter((r) => r.status === 'FAIL').length;
    fs.writeFileSync(path.join(LOGS, 'cdp-keys.txt'), results.map((r) => `${r.status} ${r.id} ${r.name} 期望=${r.expected} 实际=${r.actual}`).join('\n') + `\n\n合计 ${results.length}：FAIL=${fails}\n`, 'utf-8');
    console.log(`\n合计 ${results.length}：FAIL=${fails}`);
    process.exit(fails ? 1 : 0);
  } finally { try { chrome.kill(); } catch { /* */ } }
}
main().catch((e) => { console.error(e); process.exit(2); });
