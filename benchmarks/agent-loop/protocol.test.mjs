import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { actionsFor, apply, reference, receipt, arms, fleshArms, faults, groups, verified, steps } from './protocol.mjs';
import { bloodPin, driverPin, measure } from './flesh-data.mjs';
import { trial } from './trial.mjs';
import { paired, score, probes } from './verify.mjs';

const button = ref => ({ ref, role: 'button', name: ref });
const full = { kind: 'full', revision: 1, page: {
  title: 'Demo', truncated: false, elements: [button('a'), button('b')],
} };
const start = apply(null, full, 'doc');
const change = { kind: 'delta', base: 1, revision: 2 };

test('reorder, insert, rename and remove maintain reference identity', () => {
  const right = apply(start, { ...change, order: ['b', 'a'] }, 'doc');
  assert.equal(reference(right, 'a'), 'a');
  const next = apply(right, { kind: 'delta', base: 2, revision: 3, removed: ['a'],
    upsert: [button('c'), { ...button('b'), name: 'New' }], order: ['c', 'b'] }, 'doc');
  assert.equal(reference(next, 'New'), 'b');
  assert.deepEqual(next.page.elements.map(e => e.ref), ['c', 'b']);
  assert.equal(reference(start, 'a'), 'a');
});

test('a missing update or document change needs a fresh full capture', () => {
  assert.throws(() => apply(start, change, 'other'));
  assert.throws(() => apply(start, { ...change, base: 2, revision: 3 }, 'doc'));
  assert.throws(() => apply(start, { ...change, revision: 8 }, 'doc'));
  assert.equal(apply(null, full, 'other').document, 'other');
});

test('invalid, incomplete or ambiguous observations fail closed', () => {
  for (const bad of [
    { order: ['a'] }, { order: ['b', 'b'] }, { upsert: [button('c')] },
    { removed: ['a'], upsert: [button('a')] }, { removed: ['x'] }, { truncated: true },
  ]) assert.throws(() => apply(start, { ...change, ...bad }, 'doc'));
  const ambiguous = apply(start, { ...change, upsert: [{ ...button('b'), name: 'a' }] }, 'doc');
  assert.throws(() => reference(ambiguous, 'a'));
  assert.throws(() => reference(start, 'absent'));
});

test('full and delta arm schedules preserve dependent action order', () => {
  for (const arm of arms) assert.deepEqual(groups(arm).flat(), steps);
  assert.throws(() => groups('batch-delta', Array(33).fill(steps[0])));
});

test('correlate receipts, distinguish partial failures and reject false success', () => {
  const r = { id: '1', completed: 2, ok: false };
  assert.equal(receipt(r, '1', 4).completed, 2);
  for (const bad of [{ id: '0' }, { ok: true }, { completed: 4.2 }, { completed: -1 }]) {
    assert.throws(() => receipt({ ...r, ...bad }, '1', 4));
  }
});

const saved = { ok: true, completed: 4, writes: ['River Bend'], reads: 1 };
test('a displayed success alone cannot certify a write', () => {
  assert(verified(saved));
  for (const bad of [{ writes: [] }, { writes: ['Other site'] },
    { writes: ['River Bend', 'River Bend'] }, { reads: 0 }, { ok: false }]) {
    assert(!verified({ ...saved, ...bad }));
  }
});

function sample() {
  const data = { version: 1, playwright: '1.66.1', bloodwright: '0.1.1', blocks: 2,
    driverSha256: 'a'.repeat(64), chromiumSha256: 'b'.repeat(64), browserVersion: '161.0.8219.4',
    launches: ['playwright', 'bloodwright', 'bloodwright', 'playwright'].map((label, i) =>
      ({ label, block: Math.floor(i / 2), firstSaveMs: 1 })),
    rows: [], probes: [{ arm: 'bloodwright', fault: 'stale', ok: false, completed: 0,
      moved: true, replaced: true, writes: [] }] };
  for (const arm of ['playwright', 'batch-none']) {
    data.probes.push({ ...saved, arm, fault: 'wrong', writes: ['Other site'] },
      { ...saved, arm, fault: 'duplicate', writes: ['River Bend', 'River Bend'] },
      { ...saved, arm, fault: 'partial', ok: false });
  }
  for (const block of [0, 1]) for (let visit = 0; visit < 5; visit++) for (const arm of arms) {
    const bw = arm !== 'playwright';
    data.rows.push({ ...saved, arm, block, visit, actionMs: 1, openMs: 1,
      calls: bw ? groups(arm).length : null, bytes: bw ? 100 : null, deltas: 0 });
  }
  return data;
}

test('legacy results stay readable but cannot certify full fault coverage', () => {
  assert.equal(score(sample()).playwright.saves, 10);
  assert.throws(() => score({ ...sample(), version: 2 }));
  assert.throws(() => score({ ...sample(), version: 3 }));
  for (const mutate of [
    d => d.rows.pop(), d => d.rows.push(d.rows[0]), d => d.probes.shift(),
    d => { d.rows[0].actionMs = NaN; }, d => { d.rows[0].reads = 0; },
    d => { d.rows[1].calls = 7; }, d => { d.probes[0].writes = ['Wrong row']; },
  ]) {
    const data = sample();
    mutate(data);
    assert.throws(() => score(data));
  }
});

test('a failed step stops dispatch and a failed batch is never replayed', async () => {
  for (const arm of ['step-delta', 'batch-delta']) {
    const sent = [];
    const confirmed = { ...full, page: { title: 'Assignments', truncated: false,
      elements: [button('Confirmed')] } };
    const driver = {
      open: async () => full,
      async send(actions, observe) {
        sent.push({ actions, observe });
        const failed = actions.findIndex(a => a.selector === '#missing');
        if (failed !== -1) return { ok: false, completed: failed, bytes: 50 };
        return { ok: true, completed: actions.length, observation: confirmed, bytes: 100 };
      },
    };
    const site = { issue: () => ({ url: 'doc', ledger: { ...saved, submitted: ['River Bend'] } }) };
    const row = await trial(driver, arm, site, 'partial');
    assert.equal(row.ok, false);
    assert.equal(row.completed, 4);
    assert.equal(row.confirmed, true);
    assert.deepEqual(sent.pop(), { actions: [], observe: 'full' });
    assert(sent.every(request => request.observe === 'delta'));
    const actions = actionsFor('partial');
    assert.deepEqual(sent.map(s => s.actions), arm === 'batch-delta'
      ? [actions] : actions.slice(0, 5).map(action => [action]));
  }
  const stale = actionsFor('stale', 'original');
  assert.deepEqual(stale.map(action => action.ref ?? action.selector),
    ['#replace', 'original', '#others button:first-child']);
  assert.throws(() => actionsFor('stale'));
});

function matrix(modes = arms) {
  const rows = [];
  for (const arm of modes) for (const fault of faults) {
    const stale = fault === 'stale';
    const ok = !stale && fault !== 'partial';
    const completed = stale ? 1 : 4;
    const step = arm.startsWith('step-');
    const observe = arm.endsWith('delta') ? 'delta' : arm.endsWith('-full') ? 'full' : 'none';
    const calls = step ? completed + Number(!ok) : 1;
    const trace = Array.from({ length: calls }, (_, i) => {
      const success = ok || i < calls - 1;
      return { ok: success, sent: step ? 1 : stale ? 3 : ok ? 4 : 6,
        completed: step ? Number(success) : completed, observe,
        received: success && observe !== 'none' ? observe : null };
    });
    rows.push({ arm, fault, ok, completed, openMs: 1, actionMs: 2, pageTitle: 'Assignments',
      trace, calls: arm === 'playwright' ? null : calls, bytes: arm === 'playwright' ? null : 100,
      deltas: trace.filter(r => r.received === 'delta').length,
      ...(stale ? { moved: true, replaced: true, submitted: [], reads: 0, writes: [] }
        : { confirmed: true, submitted: ['River Bend'], reads: 1, writes: {
          wrong: ['Other site'], duplicate: ['River Bend', 'River Bend'], partial: ['River Bend'],
        }[fault] }),
    });
  }
  return rows;
}

test('version 2 requires each distinct mode and fault exactly once', () => {
  const rows = matrix();
  assert.equal(rows.length, 20);
  const data = { ...sample(), version: 2, probes: rows };
  assert.equal(score(data)['batch-delta'].saves, 10);
  assert.throws(() => score({ ...data, version: 1 }));
  for (const row of rows) {
    assert.throws(() => probes(rows.filter(other => other !== row)), /missing probes/);
    assert.throws(() => probes([...rows, row]), /duplicate probe/);
  }
});

test('reject false successes, replay, retargeting and mislabeled transport', () => {
  for (const [arm, fault, change] of [
    ['playwright', 'wrong', r => { r.writes = ['River Bend']; }],
    ['step-full', 'duplicate', r => { r.submitted.push('River Bend'); }],
    ['step-delta', 'partial', r => { r.trace.push(r.trace[0]); }],
    ['batch-delta', 'partial', r => { r.trace[0].sent = 5; }],
    ['batch-delta', 'partial', r => { r.trace[0].completed = 0; }],
    ['batch-delta', 'partial', r => { r.writes.push('Other site 0'); }],
    ['batch-delta', 'partial', r => { r.confirmed = false; }],
    ['batch-delta', 'wrong', r => { r.trace[0].observe = 'none'; }],
    ['batch-delta', 'duplicate', r => { r.trace[0].received = null; }],
    ['batch-none', 'stale', r => { r.replaced = false; }],
    ['playwright', 'stale', r => { r.reads = 1; }],
    ['step-full', 'stale', r => { r.pageTitle = 'Unexpected click'; }],
    ['batch-delta', 'stale', r => { r.writes.push('Wrong row'); }],
  ]) {
    const rows = matrix();
    change(rows.find(r => r.arm === arm && r.fault === fault));
    assert.throws(() => probes(rows), arm + '/' + fault);
  }
});

test('recompute warm runner ratios from paired published measurements', () => {
  const { warm } = JSON.parse(readFileSync(new URL('runner-samples.json', import.meta.url)));
  assert.equal(paired(warm).wins, 20);
  assert.equal(paired(warm).medianRatio.toFixed(2), '4.20');
  assert.equal(paired(warm).ratioOfMedians.toFixed(2), '4.32');
  assert.throws(() => paired(warm.slice(1)));
});

test('Flesh measures only the verified native driver and its private browser', () => {
  const ps = ' 40 1 900 /other\n 41 1 6000 /form-test\n 42 41 30000 /blood-browser\n';
  const read = input => measure(input, 41, '/form-test', '/blood-browser', 40000);
  assert.deepEqual(read(ps), { browser: 30000, browserProcesses: 1, driver: 6000, harness: 40000 });
  assert.deepEqual(read(ps + '43 42 12000 /blood-browser\n'),
    { browser: 42000, browserProcesses: 2, driver: 6000, harness: 40000 });
  const named = ps + '43 42 12000 blood-browser\n';
  assert.throws(() => read(named));
  assert.equal(measure(named, 41, '/form-test', '/blood-browser', 40000,
    pid => pid === 43 ? '/blood-browser' : '').browser, 42000);
  assert.throws(() => measure(named, 41, '/form-test', '/blood-browser', 40000,
    () => '/old/blood-browser'));
  assert.throws(() => read(ps.replace('blood-browser', 'chrome-headless-shell')));
  assert.throws(() => read(ps.replace('42 41', '42 40')));
  assert.throws(() => read(ps + '43 42 110 /unaccounted\n'));
});

test('Flesh verifies its own 100 saves and 20 probes without accepting a reference run', () => {
  const rssKiB = { browser: 32000, browserProcesses: 2, driver: 6500, harness: 41000 };
  const make = () => {
    const data = { version: 3, platform: 'darwin-arm64', bloodwright: '0.1.1',
      browserVersion: 'blood-browser 0.1.10', driverSha256: driverPin, browserSha256: bloodPin,
      blocks: 4, launches: [], rows: [], probes: matrix(fleshArms) };
    for (let block = 0; block < 4; block++) {
      data.launches.push({ block, label: 'bloodwright', firstSaveMs: 10, rssKiB });
      for (let visit = 0; visit < 5; visit++) for (const arm of fleshArms) {
        data.rows.push({ ...saved, arm, block, visit, openMs: 5, actionMs: 3,
          calls: arm.startsWith('step-') ? 4 : 1, bytes: 110, deltas: 0, rssKiB });
      }
    }
    return data;
  };
  const summary = score(make());
  assert.equal(summary['batch-full'].saves, 20);
  assert.equal(summary['batch-delta'].pairRssKiB, 38500);
  assert.equal(summary.playwright, undefined);
  for (const mutate of [
    d => { d.chromiumSha256 = bloodPin; }, d => { d.browserSha256 = driverPin; },
    d => { d.rows[0].arm = 'playwright'; }, d => { d.rows[0].rssKiB = {}; },
    d => d.probes.pop(), d => { d.probes.at(-1).trace[0].observe = 'none'; },
    d => { d.rows[2].writes = ['Wrong']; }, d => d.rows.pop(),
  ]) {
    const data = make();
    mutate(data);
    assert.throws(() => score(data));
  }
});
