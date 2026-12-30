import assert from 'node:assert/strict';
import { basename } from 'node:path';

// The native driver is the one in macos-probes.json. The browser digest is
// for the executable after verifying and decompressing the upstream gzip.
export const bloodPin = 'e4ec817813b99eb56e0d7c03623fbfb787880860a517880b943cff466376cbd3';
export const driverPin = '8cfc8e82b28a99d96ca66e09a5bd033428c6cee592edb105397fa087a5e0705b';

export function checkMemory(sample) {
  for (const key of ['browser', 'driver', 'harness', 'browserProcesses']) {
    assert(Number.isSafeInteger(sample[key]) && sample[key] > 0, 'invalid RSS for ' + key);
  }
}

// Include all Blood Browser workers descended from this driver. Reject
// other processes, even if their names resemble the expected executable.
export function measure(ps, pid, native, browser, harness, identify) {
  const records = [];
  for (const line of ps.split('\n')) {
    const match = line.match(/^\s*(\d+)\s+(\d+)\s+(\d+)\s+(.+)$/);
    if (match) records.push({ pid: +match[1], ppid: +match[2], rss: +match[3], exe: match[4].trim() });
  }
  const driver = records.find(p => p.pid === pid);
  assert(driver?.exe === native, 'native driver path mismatch');
  const children = records.filter(p => p.ppid === pid);
  assert(children.length > 0, 'browser missing');
  let total = 0;
  const seen = new Set([pid]);
  for (const child of children) {
    assert(!seen.has(child.pid), 'duplicate process ID');
    const path = child.exe.startsWith('/') ? child.exe : identify?.(child.pid);
    assert(path === browser, 'unexpected process: ' + basename(child.exe));
    seen.add(child.pid);
    total += child.rss;
    children.push(...records.filter(p => p.ppid === child.pid));
  }
  const sample = { browser: total, browserProcesses: children.length, driver: driver.rss, harness };
  checkMemory(sample);
  return sample;
}
