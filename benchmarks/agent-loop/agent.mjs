import assert from 'node:assert/strict';
import { createInterface } from 'node:readline';
import { receipt } from './protocol.mjs';

// Both launchers use the same JSON-lines protocol. This module needs only Node.
export function connectAgent(proc) {
  const exit = new Promise(resolve => proc.once('close', resolve));
  const lines = createInterface({ input: proc.stdout, crlfDelay: Infinity })[Symbol.asyncIterator]();
  let sequence = 0;
  let streamError;
  proc.stdin.on('error', error => { streamError = error; });
  proc.on('error', error => { streamError = error; });
  async function send(actions, observe = 'none', reset = false) {
    if (streamError) throw streamError;
    const id = String(++sequence).padStart(6, '0');
    const line = JSON.stringify({ id, actions, observe, reset }) + '\n';
    assert(actions.length <= 32 && Buffer.byteLength(line) <= 1048576);
    proc.stdin.write(line);
    let timer;
    try {
      const reply = await Promise.race([
        lines.next(),
        new Promise((_, reject) => {
          timer = setTimeout(() => reject(new Error('Bloodwright timed out')), 15000);
        }),
      ]);
      if (reply.done) throw streamError ?? new Error('Bloodwright closed the stream');
      const data = receipt(JSON.parse(reply.value), id, actions.length);
      return { ...data, bytes: Buffer.byteLength(reply.value) + 1 };
    } finally {
      clearTimeout(timer);
    }
  }
  return {
    send,
    async open(url) {
      const reply = await send([
        { op: 'goto', url },
        { op: 'expectText', selector: '#state', value: 'Empty' },
      ], 'full', true);
      assert(reply.ok, 'navigation or context isolation failed: ' + JSON.stringify(reply.error ?? reply.completed));
      return reply.observation;
    },
    async close() {
      proc.stdin.end();
      const timer = setTimeout(() => {
        try { process.kill(-proc.pid, 'SIGKILL'); }
        catch (err) { if (err.code !== 'ESRCH') throw err; }
      }, 4000);
      try { assert.equal(await exit, 0, 'Bloodwright exited abnormally'); }
      finally { clearTimeout(timer); }
    },
  };
}
