import assert from 'node:assert/strict';
import { actionsFor, apply, groups, observationMode, reference } from './protocol.mjs';

const elapsed = start => Number((performance.now() - start).toFixed(3));
const label = 'Choose River Bend';

async function freshPage(driver, url) {
  const snapshot = await driver.send([], 'full');
  assert(snapshot.ok);
  return apply(null, snapshot.observation, url);
}

// Set up the same moved target before running the replacement in the mode
// under test. A new full observation advances the baseline for the next delta.
async function moveChoice(driver, initial, url) {
  const ref = reference(initial, label);
  const moved = await driver.send([{ op: 'click', selector: '#rotate' }], 'delta');
  assert(moved.ok);
  const state = apply(initial, moved.observation, url);
  assert.equal(reference(state, label), ref);
  const position = s => s.page.elements.findIndex(e => e.ref === ref);
  assert(position(state) > position(initial), 'choice did not move');
  const fresh = await freshPage(driver, url);
  assert.deepEqual(fresh.page, state.page);
  return { ref, state: fresh };
}

export async function trial(driver, arm, site, fault = null) {
  const { url, ledger } = site.issue(fault);
  const beforeOpen = performance.now();
  const initial = await driver.open(url);
  const openMs = elapsed(beforeOpen);
  const bw = arm !== 'playwright';
  let state = bw ? apply(null, initial, url) : null;
  let ref;
  if (fault === 'stale') {
    if (bw) ({ ref, state } = await moveChoice(driver, state, url));
    else ref = await driver.movedChoice();
  }
  const observe = observationMode(arm);
  const messages = groups(arm, actionsFor(fault, ref));
  const trace = [];
  let ok = true, completed = 0, bytes = 0, calls = 0, deltas = 0;
  const start = performance.now();
  for (const message of messages) {
    const reply = await driver.send(message, observe);
    if (fault) trace.push({ sent: message.length, completed: reply.completed, ok: reply.ok,
      observe, received: reply.observation?.kind ?? null });
    completed += reply.completed;
    if (bw) {
      calls++;
      bytes += reply.bytes;
    }
    if (!reply.ok) {
      // An earlier action may already have committed. Discard the old state
      // and stop the sequence. The audit below uses only read-only operations.
      ok = false;
      state = null;
      break;
    }
    if (observe !== 'none') {
      state = apply(state, reply.observation, url);
      if (reply.observation.kind === 'delta') deltas++;
    }
  }
  const actionMs = elapsed(start);

  // Audit requests sit outside the action timer and the request/byte counts.
  let audit;
  if (bw && (fault || (ok && observe !== 'none'))) {
    const fresh = await freshPage(driver, url);
    if (ok && observe !== 'none') assert.deepEqual(state.page, fresh.page);
    if (fault) {
      audit = { pageTitle: fresh.page.title };
      if (ref) audit.replaced = reference(fresh, label) !== ref;
      else audit.confirmed = fresh.page.elements.some(e => e.role === 'button' && e.name === 'Confirmed');
    }
  } else if (fault) {
    audit = await driver.auditProbe(ref);
  }
  const row = {
    arm, openMs, actionMs, completed, ok, calls: bw ? calls : null,
    bytes: bw ? bytes : null, deltas, writes: ledger.writes, reads: ledger.reads,
  };
  if (fault) {
    Object.assign(row, { fault, trace, submitted: ledger.submitted }, audit);
    if (ref) row.moved = true;
  }
  return row;
}
