// Visual QA for the 3D character: triggers every reaction, the toy prop, the look preview and a portrait,
// saving stage screenshots to the given folder. Usage: node tools/qa-avatar.mjs [outDir] [url]
import { spawn } from 'node:child_process';
import { chromium } from 'playwright-core';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const outDir = process.argv[2] || '/tmp/shots/avatar';
const url = process.argv[3] || 'http://127.0.0.1:5173/';
await fs.mkdir(outDir, { recursive: true });
const port = 9800 + Math.floor(Math.random() * 150);
const proc = spawn(process.execPath, [path.join(here, 'browser.mjs'), '--port', String(port)], { stdio: ['ignore', 'pipe', 'pipe'] });
const ws = await new Promise((resolve, reject) => {
  let buf = ''; const timer = setTimeout(() => reject(new Error('chromium did not start: ' + buf)), 60000);
  const onData = d => { buf += d; const m = buf.match(/ws:\/\/\S+/); if (m) { clearTimeout(timer); resolve(m[0]); } };
  proc.stdout.on('data', onData); proc.stderr.on('data', onData);
});
const browser = await chromium.connectOverCDP(ws);
const page = await (browser.contexts()[0] || await browser.newContext()).newPage();
await page.setViewportSize({ width: 1440, height: 900 });
const logs = [];
page.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') logs.push(`[${m.type()}] ${m.text()}`); });
page.on('pageerror', e => logs.push(`[pageerror] ${e.message}`));
let failed = 0;
const check = (ok, label) => { console.log(ok ? 'PASS' : 'FAIL', label); if (!ok) failed++; };
try {
  await page.goto(url, { waitUntil: 'load', timeout: 60000 });
  await page.waitForFunction(() => window.miyuStatus?.().avatarReady, null, { timeout: 30000 });
  const mode = await page.evaluate(() => window.miyuStatus().avatarMode);
  check(mode === '3d', `avatar mode is 3d (got ${mode})`);
  await page.waitForTimeout(1500);
  const stage = page.locator('#stage');
  await stage.screenshot({ path: path.join(outDir, '00-idle.png') });
  const info = await page.evaluate(() => { const a = window.miyuAvatar(); return { box: [a.box.min.toArray(), a.box.max.toArray()], chains: a.chains.length, clips: Object.keys(a.actions), meshes: a.morph.eyes.length + a.morph.brows.length + a.morph.mouth.length }; });
  console.log('INFO', JSON.stringify(info));
  for (const action of ['hello', 'pat', 'cheer', 'dance', 'think', 'surprise', 'sleep', 'rest']) {
    await page.click(`[data-reaction="${action}"]`);
    await page.waitForTimeout(100);
    const cur = await page.evaluate(() => { const a = window.miyuAvatar(); return { clip: a.current?.getClip().name, expr: a.expression }; });
    const expectedExpr = { hello: 'happy', pat: 'pat', cheer: 'cheer', dance: 'dance', think: 'think', surprise: 'surprise', sleep: 'sleep', rest: 'rest' }[action];
    check(cur.expr === expectedExpr || (action === 'surprise' && cur.clip === 'Surprise'), `${action} expression is ${cur.expr} (clip ${cur.clip})`);
    await page.waitForTimeout(action === 'dance' ? 1500 : action === 'surprise' ? 100 : 1000);
    await stage.screenshot({ path: path.join(outDir, `10-${action}.png`) });
  }
  await page.keyboard.press('Escape');
  await page.waitForTimeout(600);
  // idle life: rest after a minute, sleep after a while, back to idle on interaction
  await page.evaluate(() => { const a = window.miyuAvatar(); a.speaking = false; a.currentOnce = false; a.autoIdle = false; a.play('Idle', 0); a.idleAt = performance.now() - 61000; });
  await page.waitForFunction(() => window.miyuAvatar().current.getClip().name === 'Rest', null, { timeout: 5000 });
  check(true, 'drifts into rest when idle');
  await page.evaluate(() => { const a = window.miyuAvatar(); a.idleAt = performance.now() - 151000; });
  await page.waitForFunction(() => window.miyuAvatar().current.getClip().name === 'Sleep', null, { timeout: 5000 });
  check(true, 'falls asleep when idle for longer');
  await stage.screenshot({ path: path.join(outDir, '15-sleep-auto.png') });
  await page.evaluate(() => { const a = window.miyuAvatar(); a.idleAt = performance.now(); });
  await page.waitForFunction(() => window.miyuAvatar().current.getClip().name === 'Idle', null, { timeout: 5000 });
  check(true, 'wakes up when something happens');
  // toy prop
  await page.click('[data-toy="teddy"]');
  await page.waitForTimeout(1600);
  await stage.screenshot({ path: path.join(outDir, '20-toy.png') });
  check(await page.evaluate(() => window.miyuAvatar().toy.visible && window.miyuAvatar().toyAlpha > 0.5), 'toy prop is visible while holding');
  // typing attention + pointer tracking
  await page.fill('#chat-input', 'Hello Miyu');
  await page.waitForTimeout(1200);
  await stage.screenshot({ path: path.join(outDir, '21-typing.png') });
  await page.fill('#chat-input', '');
  await page.mouse.move(1100, 420); await page.waitForTimeout(900);
  await stage.screenshot({ path: path.join(outDir, '22-look-right.png') });
  // click on the canvas = head pat
  const box = await page.locator('#avatar-canvas').boundingBox();
  await page.mouse.click(box.x + box.width * 0.64, box.y + box.height * 0.3);
  await page.waitForTimeout(900);
  check(await page.evaluate(() => window.miyuAvatar().current.getClip().name) === 'Pat', 'clicking the character gives a head pat');
  // drag to turn
  await page.mouse.move(box.x + box.width * 0.64, box.y + box.height * 0.5); await page.mouse.down(); await page.mouse.move(box.x + box.width * 0.84, box.y + box.height * 0.5, { steps: 8 }); await page.waitForTimeout(500);
  await stage.screenshot({ path: path.join(outDir, '23-drag.png') });
  await page.mouse.up();
  // look preview + palette
  await page.click('[data-action="personalize"]');
  await page.waitForTimeout(700);
  await page.click('[data-palette="lilac"]');
  await page.waitForTimeout(700);
  await page.screenshot({ path: path.join(outDir, '30-personalize.png') });
  const preview = await page.evaluate(() => document.querySelector('#look-preview-image').src.slice(0, 30));
  check(preview.startsWith('data:image/png'), 'look preview is rendered from the 3D model');
  await page.click('[data-palette="rose"]');
  const modeToggle = page.locator('[data-pref="avatar3d"]');
  if (await modeToggle.isChecked()) await modeToggle.uncheck(); else await modeToggle.check();
  await page.waitForFunction(() => window.miyuStatus().avatarMode === '2d');
  check(true, '3D preference remounts the classic 2D fallback');
  await modeToggle.check();
  await page.waitForFunction(() => window.miyuStatus().avatarMode === '3d');
  check(true, '3D preference remounts the rigged model');
  await page.click('.modal-footer [data-action="close-modal"]');
  // scenes
  await page.click('[data-action="scenes"]'); await page.waitForTimeout(400);
  await page.click('[data-scene-select="garden"]'); await page.waitForTimeout(900);
  await page.click('.modal-footer [data-action="close-modal"]'); await page.waitForTimeout(500);
  await stage.screenshot({ path: path.join(outDir, '40-garden.png') });
  // portrait
  const b64 = await page.evaluate(async () => { const blob = await window.miyuAvatar().portrait('garden'); const buf = new Uint8Array(await blob.arrayBuffer()); let s = ''; for (const c of buf) s += String.fromCharCode(c); return btoa(s); });
  await fs.writeFile(path.join(outDir, '50-portrait.png'), Buffer.from(b64, 'base64'));
  check(b64.length > 100000, 'portrait renders');
  // speech mouth
  await page.evaluate(() => window.miyuAvatar().setSpeaking(true));
  await page.waitForTimeout(700);
  await stage.screenshot({ path: path.join(outDir, '60-talk.png') });
  check(await page.evaluate(() => window.miyuAvatar().mouthLevel) > 0.2, 'mouth moves while speaking');
  await page.evaluate(() => window.miyuAvatar().setSpeaking(false));
  await page.click('[data-action="personalize"]');
  await page.locator('[data-pref="avatarModel"]').selectOption('designer');
  await page.waitForFunction(() => window.miyuAvatar()?.loaded && window.miyuAvatar().options.modelUrl.includes('miyu-user-rigged.glb'), null, { timeout: 30000 });
  await page.waitForFunction(() => document.querySelector('#look-preview-image')?.src.startsWith('data:image/png'), null, { timeout: 10000 });
  await page.screenshot({ path: path.join(outDir, '69-user-design-preview.png') });
  const userRig = await page.evaluate(() => { const a = window.miyuAvatar(); return { clips: Object.keys(a.actions), joints: Object.keys(a.bones).length, texture: Object.values(a.materials).some(m => !!m.map), bounds: [a.box.min.y, a.box.max.y] }; });
  await stage.screenshot({ path: path.join(outDir, '70-user-design-rig.png') });
  await page.locator('#look-preview-image').screenshot({ path: path.join(outDir, '71-user-design-preview.png') });
  check(userRig.joints >= 18 && userRig.clips.length >= 12 && userRig.texture && userRig.bounds[0] > -0.01 && userRig.bounds[1] > 0.9, `uploaded model is textured and rigged (${userRig.joints} joints, ${userRig.clips.length} clips)`);
  await page.evaluate(() => window.miyuAvatar().react('hello'));
  check(await page.evaluate(() => window.miyuAvatar().current.getClip().name === 'Hello' && window.miyuAvatar().actions.Hello.getClip().tracks.length > 0), 'uploaded model plays the newly authored hello animation');
  await page.locator('.modal-footer [data-action="close-modal"]').click();
  await stage.screenshot({ path: path.join(outDir, '72-user-design-stage.png') });
  await page.click('[data-action="personalize"]');
  await page.locator('[data-pref="avatarModel"]').selectOption('studio');
  await page.waitForFunction(() => window.miyuAvatar()?.loaded && window.miyuAvatar().options.modelUrl.endsWith('/assets/miyu.glb'), null, { timeout: 30000 });
  await page.click('.modal-footer [data-action="close-modal"]');
} catch (e) { console.error('ERROR', e.message); failed++; }
if (logs.length) console.log(logs.slice(0, 40).join('\n'));
await browser.close().catch(() => {});
proc.kill();
console.log(failed ? `${failed} check(s) failed` : 'all checks passed');
process.exit(failed ? 1 : 0);
