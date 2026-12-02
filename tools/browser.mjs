// Boots a headless Chromium for Miyu (tests, screenshots, QA).
// Uses @sparticuz/chromium, which ships the browser binary plus the NSS/NSPR libraries that are not
// installed on this machine — no system package manager needed.
// Usage: node tools/browser.mjs [--version] [--port 0] [-- extra chromium flags]
import chromium, { inflate, setupLambdaEnvironment } from '@sparticuz/chromium';
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { basename, dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const binDir = join(here, '..', 'node_modules', '@sparticuz', 'chromium', 'bin');

export async function chromiumPath() {
  const executablePath = await chromium.executablePath();
  const libs = join(tmpdir(), 'al2023', 'lib');
  if (!existsSync(libs)) await inflate(join(binDir, 'al2023.tar.br'));
  setupLambdaEnvironment(libs);
  return executablePath;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  if (args.includes('--version')) { console.log(await chromiumPath()); process.exit(0); }
  const executablePath = await chromiumPath();
  const portIndex = args.indexOf('--port');
  const port = portIndex >= 0 ? args[portIndex + 1] : '0';
  const extra = args.filter((a, i) => a !== '--port' && args[i - 1] !== '--port');
  const child = spawn(executablePath, [
    ...chromium.args.filter(a => !a.startsWith('--headless')),
    '--headless=shell', '--no-zygote', '--mute-audio', '--disable-dev-shm-usage', '--hide-scrollbars',
    '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader',
    `--remote-debugging-port=${port}`, '--remote-allow-origins=*', ...extra, 'about:blank',
  ], { stdio: ['ignore', 'pipe', 'pipe'], env: process.env });
  let out = '';
  const onData = d => {
    out += d; const m = out.match(/DevTools listening on (ws:\/\/\S+)/);
    if (m) { console.log(m[1]); child.stdout.off('data', onData); child.stderr.off('data', onData); }
  };
  child.stdout.on('data', onData); child.stderr.on('data', onData);
  child.on('exit', code => { console.error('chromium exited', code); process.exit(code ?? 1); });
  process.on('SIGTERM', () => child.kill());
}
