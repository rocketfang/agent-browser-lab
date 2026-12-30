// Flesh: Thimorrow's native driver, Blood Browser and the existing loopback fixture.
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { createReadStream, existsSync, mkdtempSync, realpathSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { connectAgent } from './agent.mjs';
import { bloodPin, driverPin, measure } from './flesh-data.mjs';
import { fixture } from './fixture.mjs';
import { fleshArms, faults, verified } from './protocol.mjs';
import { trial } from './trial.mjs';
import { score } from './verify.mjs';

assert(process.platform === 'darwin' && process.arch === 'arm64', 'requires Apple Silicon macOS');
const output = process.argv[2];
assert(output && !existsSync(output), 'provide an unused output path');
const native = realpathSync(join(import.meta.dirname, 'node_modules/bloodwright/native/darwin-arm64/form-test'));
const browser = realpathSync(join(import.meta.dirname, '../../.venv/blood-browser-0.1.10/blood-browser'));
async function sha(path) {
  const hash = createHash('sha256');
  for await (const data of createReadStream(path)) hash.update(data);
  return hash.digest('hex');
}
const report = {
  version: 3, platform: 'darwin-arm64', node: process.version,
  bloodwright: '0.1.1', driverSha256: await sha(native),
  browserVersion: 'blood-browser 0.1.10', browserSha256: await sha(browser),
  blocks: 4, started: new Date().toISOString(), launches: [], rows: [], probes: [],
};
assert.equal(report.browserSha256, bloodPin);
assert.equal(report.driverSha256, driverPin);

function normalPressure() {
  const level = execFileSync('/usr/sbin/sysctl', ['-n', 'kern.memorystatus_vm_pressure_level']);
  assert.equal(level.toString().trim(), '1', 'memory pressure is elevated');
}
// A worker can set a short process name. In that case use the kernel's
// executable path, never just the basename, to establish its identity.
function executable(pid) {
  const script = `import ctypes, os, sys
buf = ctypes.create_string_buffer(4096)
if ctypes.CDLL('/usr/lib/libproc.dylib').proc_pidpath(int(sys.argv[1]), buf, len(buf)) <= 0:
    raise SystemExit('unable to identify worker executable')
print(os.fsdecode(buf.value))`;
  return execFileSync('/usr/bin/python3', ['-IB', '-c', script, String(pid)], { encoding: 'utf8' }).trim();
}
function rss(pid) {
  const ps = execFileSync('/bin/ps', ['-axww', '-o', 'pid=,ppid=,rss=,comm='],
    { encoding: 'utf8', maxBuffer: 4 * 1024 * 1024 });
  return measure(ps, pid, native, browser, Math.ceil(process.memoryUsage.rss() / 1024), executable);
}

async function runBlock(site, block) {
  normalPressure();
  const home = mkdtempSync(join(tmpdir(), 'agent-browser-lab-flesh-'));
  console.log('Isolated home', home);
  // "chromium" selects the driver's CDP dialect. The only executable path
  // supplied to form-test is the verified Blood Browser. No package launcher.
  const env = {
    HOME: home, TMPDIR: home, XDG_CACHE_HOME: home, XDG_CONFIG_HOME: home, PATH: '/usr/bin:/bin',
    BLOOD_AGENT: '1', BLOOD_ENGINE: 'chromium', CHROMIUM: browser, BLOOD_FAST_FRAMES: '0',
  };
  const before = performance.now();
  const proc = spawn(native, [], { cwd: home, env, detached: true, stdio: ['pipe', 'pipe', 'inherit'] });
  const driver = connectAgent(proc);
  try {
    const warmup = await trial(driver, 'batch-none', site);
    assert(verified(warmup), 'warmup failed');
    const firstSaveMs = Number((performance.now() - before).toFixed(3));
    report.launches.push({ block, label: 'bloodwright', firstSaveMs, rssKiB: rss(proc.pid) });
    for (let visit = 0; visit < 5; visit++) {
      normalPressure();
      const k = (block + visit) % fleshArms.length;
      for (const arm of [...fleshArms.slice(k), ...fleshArms.slice(0, k)]) {
        const row = await trial(driver, arm, site);
        report.rows.push({ block, visit, ...row, rssKiB: rss(proc.pid) });
      }
    }
    if (block === 0) {
      for (const arm of fleshArms) {
        normalPressure();
        for (const fault of faults) report.probes.push(await trial(driver, arm, site, fault));
      }
    }
    console.log('Completed block', block + 1, 'measured visits', report.rows.length);
  } finally {
    await driver.close();
  }
}

normalPressure();
const site = await fixture();
try {
  for (let block = 0; block < report.blocks; block++) await runBlock(site, block);
} finally {
  await site.close();
}
writeFileSync(output, JSON.stringify(report, null, 2) + '\n', { flag: 'wx' });
console.table(score(report));
console.log('Verified', report.rows.length, 'saves and', report.probes.length, 'failure probes.');
