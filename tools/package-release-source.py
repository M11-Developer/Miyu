#!/usr/bin/env python3
"""Refresh the checked-in portable/source bundle for the current release."""
from __future__ import annotations

import hashlib
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / 'Miyu AI'
SOURCE = BUNDLE / 'Miyu-Source'
PORTABLE = ROOT / 'deliverables' / 'Miyu-Portable.html'
if not PORTABLE.is_file():
    raise SystemExit('Build the portable file first: npm run build:portable')

# Keep one source tree, without nested release packages, caches, or compiled artifacts.
shutil.rmtree(SOURCE, ignore_errors=True)
SOURCE.mkdir(parents=True)
root_files = [
    '.gitignore', 'LICENSE', 'THIRD-PARTY-NOTICES.txt', 'package.json',
    'package-lock.json', 'vite.config.js', 'index.html', 'README.md',
    'README-Windows.md', 'README-Linux.md', 'README-Android.md', 'README-iOS.md',
    'TESTING.md', 'START HERE.txt', 'RELEASE-NOTES-1.2.6.md',
    'CHANGES-1.2.6.txt', 'FINAL-1.2.6.txt',
]
source_paths = [ROOT / name for name in root_files]
source_paths.extend(p for p in (ROOT / 'licenses').rglob('*') if p.is_file())
for folder in ['app', 'desktop', 'mobile', 'shared', 'public', 'tools', 'tests', 'docs', '.github/workflows']:
    base = ROOT / folder
    if base.exists():
        source_paths.extend(p for p in base.rglob('*') if p.is_file())
for p in sorted(set(source_paths)):
    if not p.is_file() or '.git' in p.parts or 'node_modules' in p.parts:
        continue
    if any(x in p.parts for x in ('__pycache__', 'preview')):
        continue
    target = SOURCE / p.relative_to(ROOT)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(p, target)

# Ensure checked-in convenience files match this release, and retire the stale 1.2.5 EXE.
shutil.copy2(PORTABLE, BUNDLE / 'Miyu-Portable.html')
for name in ['README.md', 'TESTING.md', 'THIRD-PARTY-NOTICES.txt', 'LICENSE', 'START HERE.txt']:
    shutil.copy2(ROOT / name, BUNDLE / name)
(BUNDLE / 'README.md').write_text(
    '# Miyu 1.2.6 release bundle\n\n'
    'This folder contains the current self-contained portable app and a source snapshot. '
    'The current native Windows/Linux/Android/macOS binaries are published as verified assets '
    'on the GitHub Releases page: https://github.com/M11-Developer/Miuy/releases .\n\n'
    '- `Miyu-Portable.html` — offline-capable browser edition (includes both 3D models).\n'
    '- `Miyu-Source.zip` — source snapshot for this release.\n'
    '- `RELEASE-NOTES-1.2.6.md`, `TESTING.md`, `LICENSE`, and third-party notices.\n\n'
    'Do not use older native binaries from previous releases as a substitute for the 1.2.6 assets.\n',
    encoding='utf8')
(BUNDLE / 'START HERE.txt').write_text(
    'MIYU 1.2.6\n\n'
    'Portable edition: open Miyu-Portable.html in a current browser.\n'
    'Native Windows, Linux, and Android builds: download the matching verified asset from\n'
    'https://github.com/M11-Developer/Miuy/releases\n\n'
    'Source: Miyu-Source.zip. Read README.md and RELEASE-NOTES-1.2.6.md first.\n'
    'This folder intentionally contains no stale 1.2.5 native executable.\n',
    encoding='utf8')
exe = BUNDLE / 'Miyu.exe'
if exe.exists():
    exe.unlink()

archive = BUNDLE / 'Miyu-Source.zip'
with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=8) as z:
    for p in sorted(x for x in SOURCE.rglob('*') if x.is_file()):
        z.write(p, 'Miyu-Source/' + p.relative_to(SOURCE).as_posix())
with zipfile.ZipFile(archive) as z:
    bad = z.testzip()
    if bad:
        raise SystemExit(f'Source ZIP failed integrity test: {bad}')

checks = []
for name in ['Miyu-Portable.html', 'Miyu-Source.zip']:
    data = (BUNDLE / name).read_bytes()
    checks.append(f'{hashlib.sha256(data).hexdigest()}  {name}  ({len(data)} bytes)')
(BUNDLE / 'SHA256SUMS.txt').write_text('\n'.join(checks) + '\n', encoding='utf8')
print(f'Refreshed {BUNDLE}: {len(list(SOURCE.rglob("*")))} source entries, '
      f'portable={PORTABLE.stat().st_size:,} bytes, source={archive.stat().st_size:,} bytes; no stale EXE.')
