import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { arms, fleshArms, faults, steps, groups, observationMode, verified, expected } from './protocol.mjs';
import { bloodPin, driverPin, checkMemory } from './flesh-data.mjs';

const positive = value => Number.isFinite(value) && value > 0;
export function quantile(values, q = 0.5) {
  assert(values.length && values.every(positive) && q > 0 && q <= 1);
  return values.slice().sort((a, b) => a - b)[Math.ceil(values.length * q) - 1];
}

export function paired(rows) {
  assert.equal(rows.length, 20);
  for (const [index, row] of rows.entries()) {
    assert.equal(row.length, 6);
    assert(row[0] === index && [0, 1].includes(row[1]) && row.slice(2).every(positive));
  }
  assert.equal(rows.filter(r => r[1] === 0).length, 10);
  const by = n => quantile(rows.map(row => row[n]));
  const ratios = rows.map(row => row[3] / row[2]);
  return { wins: ratios.filter(x => x > 1).length, ratioOfMedians: by(3) / by(2),
    p10: quantile(ratios, .1), medianRatio: quantile(ratios), p90: quantile(ratios, .9),
    rssReduction: 1 - by(4) / by(5) };
}

function checkTransport(row, calls) {
  const { arm, bytes, deltas } = row;
  assert(Number.isInteger(deltas) && deltas >= 0);
  if (arm === 'playwright') {
    assert(row.calls === null && bytes === null && deltas === 0);
  } else {
    assert.equal(row.calls, calls);
    assert(Number.isSafeInteger(bytes) && bytes > 0);
    assert(deltas <= calls && (arm.endsWith('delta') || deltas === 0));
  }
}

function checkTrace(row) {
  const { arm, fault, trace, completed, ok } = row;
  const length = { wrong: 4, duplicate: 4, partial: 6, stale: 3 }[fault];
  const separate = arm.startsWith('step-');
  // A step client stops sending after the failed action. A batch already
  // contains the trailing click, which must not appear in the completed count.
  const calls = separate ? completed + (ok ? 0 : 1) : 1;
  assert(Array.isArray(trace), 'missing trace');
  assert.equal(trace.length, calls, 'missing or replayed request');
  checkTransport(row, calls);
  let deltas = 0;
  for (const [i, reply] of trace.entries()) {
    const succeeded = ok || i < calls - 1;
    assert.equal(reply.observe, observationMode(arm));
    assert.equal(reply.sent, separate ? 1 : length);
    assert.equal(reply.ok, succeeded);
    assert.equal(reply.completed, separate ? Number(succeeded) : completed);
    if (reply.observe === 'none') assert.equal(reply.received, null);
    else if (succeeded || reply.received !== null) {
      assert(reply.received === 'full' || reply.received === reply.observe, 'invalid observation');
      if (succeeded && reply.received === 'delta') deltas++;
    }
  }
  assert.equal(row.deltas, deltas);
}

// The archived v1 run has six transaction probes and one shared identity
// check. Never allow that evidence to qualify as a complete five-mode run.
export function probes(rows, version = 2) {
  assert([1, 2, 3].includes(version), 'unknown report version');
  const modes = version === 3 ? fleshArms : arms;
  const required = version >= 2
    ? new Set(modes.flatMap(arm => faults.map(fault => arm + '/' + fault)))
    : new Set(['bloodwright/stale', 'playwright/wrong', 'playwright/duplicate', 'playwright/partial',
      'batch-none/wrong', 'batch-none/duplicate', 'batch-none/partial']);
  for (const row of rows) {
    const key = row.arm + '/' + row.fault;
    assert(required.delete(key), 'unknown or duplicate probe ' + key);
    if (row.fault === 'stale') {
      assert(row.moved === true && row.replaced === true && row.ok === false);
      // v2 includes the replacement click in the attempted sequence.
      assert.equal(row.completed, version >= 2 ? 1 : 0);
      if (version >= 2) assert.equal(row.reads, 0);
      assert.deepEqual(row.writes, []);
    } else {
      const partial = row.fault === 'partial';
      assert(row.ok === !partial && row.completed === steps.length && row.reads === 1);
      assert.deepEqual(row.writes, {
        wrong: ['Other site'], duplicate: [expected, expected], partial: [expected],
      }[row.fault]);
    }
    assert(!verified(row), 'accepted a faulty transaction');
    if (version >= 2) {
      assert.equal(row.pageTitle, 'Assignments', 'unexpected click in ' + key);
      if (row.fault !== 'stale') assert.equal(row.confirmed, true, 'missing confirmation in ' + key);
      assert.deepEqual(row.submitted, row.fault === 'stale' ? [] : [expected]);
      assert(positive(row.openMs) && positive(row.actionMs), 'invalid probe time');
      checkTrace(row);
    }
  }
  assert.equal(required.size, 0, 'missing probes: ' + [...required].join(', '));
}

export function score(data) {
  assert([1, 2, 3].includes(data.version), 'unknown report version');
  const flesh = data.version === 3;
  const modes = flesh ? fleshArms : arms;
  assert.equal(data.bloodwright, '0.1.1');
  if (flesh) {
    assert.equal(data.platform, 'darwin-arm64');
    assert.equal(data.browserVersion, 'blood-browser 0.1.10');
    assert.equal(data.browserSha256, bloodPin);
    assert.equal(data.driverSha256, driverPin);
    assert(!('playwright' in data || 'chromiumSha256' in data));
    assert.equal(data.blocks, 4);
  } else {
    assert.equal(data.playwright, '1.66.1');
    assert(data.browserVersion.includes('161.0.8219.4'));
    for (const hash of [data.driverSha256, data.chromiumSha256]) assert(/^[a-f0-9]{64}$/.test(hash));
  }
  const blocks = data.blocks;
  assert(Number.isInteger(blocks) && blocks >= 2 && blocks <= 12 && blocks % 2 === 0);
  const required = new Set();
  const launchCount = flesh ? 1 : 2;
  assert.equal(data.launches.length, launchCount * blocks);
  for (let b = 0; b < blocks; b++) {
    for (let i = 0; i < launchCount; i++) {
      const l = data.launches[launchCount * b + i];
      assert(l.block === b && positive(l.firstSaveMs));
      assert.equal(l.label, flesh || (b + i) % 2 ? 'bloodwright' : 'playwright');
      if (flesh) checkMemory(l.rssKiB);
    }
    for (let v = 0; v < 5; v++) for (const arm of modes) required.add([b, v, arm].join('/'));
  }
  for (const row of data.rows) {
    const { block, visit, arm, openMs, actionMs } = row;
    assert(Number.isInteger(block) && Number.isInteger(visit) && modes.includes(arm));
    assert(required.delete([block, visit, arm].join('/')), 'duplicate or unexpected sample');
    assert(positive(openMs) && positive(actionMs), 'invalid time');
    assert(verified(row), 'save failed verification');
    if (flesh) checkMemory(row.rssKiB);
    checkTransport(row, groups(arm).length);
  }
  assert.equal(required.size, 0, 'missing sample');
  probes(data.probes, data.version);
  return Object.fromEntries(modes.map(arm => {
    const rows = data.rows.filter(r => r.arm === arm);
    const times = rows.map(r => r.actionMs);
    return [arm, { saves: rows.length, openP50: quantile(rows.map(r => r.openMs)),
      actionP50: quantile(times), actionP95: quantile(times, .95),
      calls: rows[0].calls, bytesP50: rows[0].bytes === null ? null : quantile(rows.map(r => r.bytes)),
      deltaReplies: rows.reduce((n, r) => n + r.deltas, 0),
      ...(flesh ? {
        openAndActionP50: quantile(rows.map(r => Math.round((r.openMs + r.actionMs) * 1000) / 1000)),
        pairRssKiB: quantile(rows.map(r => r.rssKiB.browser + r.rssKiB.driver)),
      } : {}) }];
  }));
}

if (import.meta.main) {
  const source = JSON.parse(readFileSync(new URL('runner-samples.json', import.meta.url)));
  console.table({ cold: paired(source.cold), warm: paired(source.warm) });
  if (process.argv[2]) {
    const data = JSON.parse(readFileSync(process.argv[2]));
    console.table(score(data));
    console.log(data.version === 1
      ? 'Legacy report verified. Seven probes only, with incomplete mode coverage.'
      : `Verified ${data.rows.length} saves and ${data.probes.length} failure probes across ${arms.length} modes.`);
  }
}
