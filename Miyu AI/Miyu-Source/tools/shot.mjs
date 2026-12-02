// Dev helper: open a page in headless Chromium (tools/browser.mjs), run optional steps, save screenshots.
// Usage: node tools/shot.mjs <url> <out.png> [--w 1440] [--h 900] [--wait 2500] [--eval "js"] [--eval-file file.js] [--full]
import { spawn } from 'node:child_process';
import { chromium } from 'playwright-core';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const [url, out, ...rest] = process.argv.slice(2);
const opt = (name, def) => { const i = rest.indexOf('--' + name); return i >= 0 ? rest[i + 1] : def; };
const flag = name => rest.includes('--' + name);
const width = Number(opt('w', 1440)), height = Number(opt('h', 900)), wait = Number(opt('wait', 2500));
const port = 9300 + Math.floor(Math.random() * 500);

const browserProc = spawn(process.execPath, [path.join(here, 'browser.mjs'), '--port', String(port)], { stdio: ['ignore', 'pipe', 'pipe'] });
const ws = await new Promise((resolve, reject) => {
  let buf = ''; const timer = setTimeout(() => reject(new Error('chromium did not start: ' + buf)), 60000);
  const onData = d => { buf += d; const m = buf.match(/ws:\/\/\S+/); if (m) { clearTimeout(timer); resolve(m[0]); } };
  browserProc.stdout.on('data', onData); browserProc.stderr.on('data', onData);
});
const browser = await chromium.connectOverCDP(ws);
const context = browser.contexts()[0] || await browser.newContext();
const page = await context.newPage();
await page.setViewportSize({ width, height });
const logs = [];
page.on('console', m => logs.push(`[${m.type()}] ${m.text()}`));
page.on('pageerror', e => logs.push(`[pageerror] ${e.message}`));
page.on('requestfailed', r => logs.push(`[requestfailed] ${r.url()} ${r.failure()?.errorText}`));
let code = 0;
try {
  await page.goto(url, { waitUntil: 'load', timeout: 60000 });
  await page.waitForTimeout(wait);
  const evalFile = opt('eval-file', '');
  const script = evalFile ? await fs.readFile(evalFile, 'utf8') : opt('eval', '');
  if (script) { const result = await page.evaluate(`(async () => { ${script} })()`); if (result !== undefined) console.log('RESULT', typeof result === 'string' ? result : JSON.stringify(result)); }
  if (out && out !== '-') { await page.screenshot({ path: out, fullPage: flag('full') }); console.log('SAVED', out); }
} catch (e) { console.error('ERROR', e.message); code = 1; }
if (logs.length) console.log(logs.slice(0, 60).join('\n'));
await browser.close().catch(() => {});
browserProc.kill();
process.exit(code);
