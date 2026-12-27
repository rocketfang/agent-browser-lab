// Synthetic loopback only. Never accepts an application URL or a replay file.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { writeFileSync, readFileSync, existsSync, createReadStream } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { trial } from './trial.mjs';
import { fixture } from './fixture.mjs';
import { bloodwright, playwright } from './drivers.mjs';
import { arms, faults, verified } from './protocol.mjs';
import { score } from './verify.mjs';

const clock = () => performance.now();
const elapsed = start => Number((clock() - start).toFixed(3));
const labels = ['playwright', 'bloodwright'];
const maxBlocks = 12;
const blocks = Number(process.argv[3] ?? 4);
const output = process.argv[2];
assert(output && !existsSync(output), 'provide a new JSON output filename');
assert(Number.isInteger(blocks) && blocks >= 2 && blocks <= maxBlocks && blocks % 2 === 0,
  'supply an even number of blocks from 2 to 12');
const mac = process.platform === 'darwin';
const os = mac ? 'mac' : 'linux';
const arch = process.arch === 'arm64' ? '-arm64' : (mac ? '-x64' : '64');
const cache = process.env.PLAYWRIGHT_BROWSERS_PATH ??
  join(mac ? join(homedir(), 'Library/Caches') : (process.env.XDG_CACHE_HOME ?? join(homedir(), '.cache')), 'ms-playwright');
const shell = join(cache, 'chromium_headless_shell-1260', 'chrome-headless-shell-' + os + arch, 'chrome-headless-shell');
const browserVersion = execFileSync(shell, ['--version'], { encoding: 'utf8' }).trim();
assert(browserVersion.includes('161.0.8219.4'), 'expected Playwright Chromium revision 1260');
const pkg = name => JSON.parse(readFileSync(join(import.meta.dirname, 'node_modules', name, 'package.json'))).version;
async function sha(file) {
  const hash = createHash('sha256');
  for await (const chunk of createReadStream(file)) hash.update(chunk);
  return hash.digest('hex');
}
const report = {
  version: 2, started: new Date().toISOString(), blocks, node: process.version,
  platform: process.platform + '-' + process.arch, browserVersion,
  chromiumSha256: await sha(shell),
  driverSha256: await sha(join(import.meta.dirname, 'node_modules/bloodwright/native',
    process.platform + '-' + process.arch, 'form-test')),
  playwright: pkg('playwright-core'), bloodwright: pkg('bloodwright'),
  launches: [], rows: [], probes: [],
};

const site = await fixture();
try {
  for (let block = 0; block < blocks; block++) {
    for (const label of block % 2 ? [...labels].reverse() : labels) {
      const bw = label === 'bloodwright';
      const before = clock();
      const driver = bw ? bloodwright(shell) : await playwright(shell);
      try {
        const warmup = await trial(driver, bw ? 'batch-none' : 'playwright', site);
        assert(verified(warmup), 'warmup failed');
        report.launches.push({ block, label, firstSaveMs: elapsed(before) });
        const modes = bw ? arms.slice(1) : arms.slice(0, 1);
        for (let visit = 0; visit < 5; visit++) {
          const k = (block + visit) % modes.length;
          for (const mode of [...modes.slice(k), ...modes.slice(0, k)]) {
            const row = await trial(driver, mode, site);
            report.rows.push({ block, visit, ...row });
          }
        }
        if (block === 0) {
          for (const mode of modes) {
            for (const fault of faults) {
              report.probes.push(await trial(driver, mode, site, fault));
            }
          }
        }
      } finally {
        await driver.close();
      }
    }
  }
} finally {
  await site.close();
}
writeFileSync(output, JSON.stringify(report, null, 2) + '\n', { flag: 'wx' });
console.table(score(report));
console.log(`Verified ${report.probes.length} failure probes across ${arms.length} modes.`);
