import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createInterface } from 'node:readline';
import { join } from 'node:path';
import { chromium } from 'playwright-core';
import { receipt } from './protocol.mjs';

const timeout = 3500;

export async function playwright(shell) {
  const browser = await chromium.launch({
    executablePath: shell, chromiumSandbox: true, timeout: 15000,
  });
  let context, page;
  return {
    async open(url) {
      await context?.close();
      context = await browser.newContext({ viewport: null });
      page = await context.newPage();
      page.setDefaultTimeout(timeout);
      await page.goto(url);
      assert.equal(await page.locator('#state').textContent(), 'Empty');
    },
    async movedChoice() {
      // A locator would resolve the replacement. Pin the original DOM node for
      // this identity test only. Normal actions still use locators.
      const original = await page.locator('#choose').elementHandle();
      assert(await original.evaluate(node => node.matches('#targets > #choose:first-child')));
      await page.locator('#rotate').click();
      assert(await original.evaluate(node =>
        node.isConnected && node.matches('#targets > #choose:last-child')));
      return original;
    },
    async auditProbe(original) {
      const audit = { pageTitle: await page.title() };
      if (original) {
        audit.replaced = await original.evaluate(node => !node.isConnected) &&
          await page.locator('#choose').textContent() === 'Choose River Bend';
        await original.dispose();
      } else {
        audit.confirmed = await page.locator('#save').textContent() === 'Confirmed';
      }
      return audit;
    },
    async send(actions) {
      let completed = 0;
      for (const step of actions) {
        assert(['click', 'expectText'].includes(step.op));
        try {
          if (step.op === 'click') await (step.ref ?? page.locator(step.selector)).click();
          else await page.waitForFunction(({ selector, value }) => {
            const matches = document.querySelectorAll(selector);
            return matches.length === 1 && matches[0].textContent === value;
          }, step);
        } catch (e) {
          if (step.ref ? !/not attached to the DOM/i.test(e.message) : e.name !== 'TimeoutError') throw e;
          return { ok: false, completed };
        }
        completed++;
      }
      return { ok: true, completed };
    },
    close: () => browser.close(),
  };
}

// Single outstanding request. A broken stream or timeout ends this session.
export function bloodwright(shell) {
  const env = {
    HOME: process.env.HOME, PATH: process.env.PATH, CHROMIUM: shell, BLOOD_FAST_FRAMES: '0',
  };
  if (process.env.TMPDIR) env.TMPDIR = process.env.TMPDIR;
  const cli = join(import.meta.dirname, 'node_modules/bloodwright/bin.mjs');
  const proc = spawn(process.execPath, [cli, 'agent', 'chromium'], {
    env, stdio: ['pipe', 'pipe', 'inherit'], detached: true,
  });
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
      assert(reply.ok, 'navigation or context isolation failed');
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
