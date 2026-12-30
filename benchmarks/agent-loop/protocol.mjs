// A single client owns one context and one document. Refresh on any lost delta.
import assert from 'node:assert/strict';

function unique(items) {
  assert(Array.isArray(items));
  assert(items.every(id => typeof id === 'string' && id.length));
  assert.equal(new Set(items).size, items.length, 'duplicate reference');
}

export function apply(previous, observation, document) {
  assert(typeof document === 'string' && document.length);
  const { kind, revision } = observation;
  assert(Number.isSafeInteger(revision) && revision > 0);
  let page;
  if (kind === 'full') {
    page = observation.page;
  } else {
    assert.equal(kind, 'delta');
    assert(previous && previous.document === document &&
      previous.revision === observation.base && revision === observation.base + 1,
      'refresh required');
    const { removed = [], upsert = [], order } = observation;
    unique(removed);
    unique(upsert.map(e => e.ref));
    const items = new Map(previous.page.elements.map(e => [e.ref, e]));
    for (const id of removed) assert(items.delete(id), 'unknown removal');
    for (const item of upsert) {
      assert(!removed.includes(item.ref), 'ambiguous update');
      if (!items.has(item.ref)) assert(order, 'missing insertion order');
      items.set(item.ref, item);
    }
    const ids = order ?? [...items.keys()];
    unique(ids);
    assert(ids.length === items.size && ids.every(id => items.has(id)), 'incomplete order');
    page = {
      title: observation.title ?? previous.page.title,
      truncated: observation.truncated ?? previous.page.truncated,
      elements: ids.map(id => items.get(id)),
    };
  }
  assert.equal(typeof page.title, 'string');
  assert.equal(page.truncated, false, 'incomplete observation');
  unique(page.elements.map(e => e.ref));
  for (const item of page.elements) {
    assert.equal(typeof item.role, 'string');
    assert.equal(typeof item.name, 'string');
  }
  return { document, revision, page };
}

export function reference(state, name) {
  const found = state.page.elements.filter(e => e.role === 'button' && e.name === name);
  assert.equal(found.length, 1, 'missing or ambiguous control');
  return found[0].ref;
}

// A failed response is evidence of a partial run, never an instruction to replay.
export function receipt(reply, id, count) {
  assert.equal(reply.id, id, 'uncorrelated response');
  assert.equal(typeof reply.ok, 'boolean');
  assert(Number.isInteger(reply.completed) && reply.completed >= 0 && reply.completed <= count);
  if (reply.ok) assert.equal(reply.completed, count, 'incomplete batch');
  return reply;
}

export const arms = ['playwright', 'step-full', 'step-delta', 'batch-delta', 'batch-none'];
// Keep the original four Bloodwright modes. The fifth now measures a full
// observation in one call rather than invoking the Playwright reference.
export const fleshArms = [...arms.slice(1), 'batch-full'];
export const faults = ['wrong', 'duplicate', 'partial', 'stale'];
export const expected = 'River Bend';
export const steps = [
  { op: 'click', selector: '#choose' },
  { op: 'expectText', selector: '#state', value: 'Selected River Bend' },
  { op: 'click', selector: '#save' },
  { op: 'expectText', selector: '#state', value: 'Saved River Bend' },
];

// If either failing action is skipped or retried incorrectly, the trailing click
// leaves an independent trace on both the page and the server.
const trailingClick = { op: 'click', selector: '#others button:first-child' };
export function actionsFor(fault, ref) {
  if (fault === null || fault === 'wrong' || fault === 'duplicate') return steps;
  if (fault === 'partial') return [...steps, { op: 'click', selector: '#missing' }, trailingClick];
  assert(fault === 'stale' && ref, 'expected a pinned target');
  return [{ op: 'click', selector: '#replace' }, { op: 'click', ref }, trailingClick];
}

export function groups(arm, actions = steps) {
  assert(arms.includes(arm) || arm === 'batch-full');
  assert(actions.length > 0 && actions.length <= 32, 'invalid batch length');
  return arm.startsWith('step-') ? actions.map(a => [a]) : [actions];
}

export function observationMode(arm) {
  assert(arms.includes(arm) || arm === 'batch-full');
  return arm === 'playwright' ? 'none' : arm.split('-')[1];
}

export function verified(row) {
  return row.ok === true && row.completed === steps.length &&
    Array.isArray(row.writes) && row.writes.length === 1 &&
    row.writes[0] === expected && row.reads === 1;
}
