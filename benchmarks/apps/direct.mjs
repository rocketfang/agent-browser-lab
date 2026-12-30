// Diagnostic only. No Playwright objects, locator helpers, synthetic DOM clicks or DOM value assignment.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';

function until({ predicate, argument, timeout }) {
  return new Promise(resolve => {
    const started = performance.now();
    function poll() {
      if (predicate(argument)) return resolve(true);
      if (performance.now() - started >= timeout) return resolve(false);
      requestAnimationFrame(poll);
    }
    poll();
  });
}

async function aim({ selector, frame, shadow, op }, timeout) {
  const end = performance.now() + timeout;
  const tick = () => new Promise(resolve => requestAnimationFrame(resolve));
  const iframe = frame ? document.querySelector('#child') : null;
  const scope = frame ? iframe.contentDocument : shadow ? document.querySelector('#host').shadowRoot : document;
  let previous, pinned;
  const bounds = node => {
    const r = node.getBoundingClientRect();
    return [r.left, r.top, r.width, r.height];
  };
  while (performance.now() < end) {
    const nodes = scope.querySelectorAll(selector);
    if (nodes.length > 1) throw new Error('Ambiguous target');
    const node = nodes[0];
    if (pinned && node !== pinned) throw new Error('Replaced target');
    if (!node || node.matches(':disabled')) { await tick(); continue; }
    if (!pinned) {
      pinned = node;
      node.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'instant' });
    }
    const current = bounds(node);
    const [left, top, w, h] = current;
    const x = left + w / 2, y = top + h / 2;
    if (previous && previous.every((v, i) => v === current[i]) && w && h && node.contains(scope.elementFromPoint(x, y))) {
      if (op === 'fill' || op === 'press') {
        node.focus();
        if (node.ownerDocument.activeElement !== node) throw new Error('Focus failed');
        if (op === 'fill') node.select();
      }
      if (frame) {
        const r = iframe.getBoundingClientRect();
        return { x: x + r.x + iframe.clientLeft, y: y + r.y + iframe.clientTop };
      }
      return { x, y };
    }
    previous = current;
    await tick();
  }
  return null;
}

export async function direct({ executablePath, viewport, matches, texts, timeout, file }) {
  const proc = spawn(executablePath, [
    '--remote-debugging-pipe', '--headless', '--no-startup-window', '--no-first-run',
    '--disable-background-networking', '--disable-component-update', '--disable-extensions',
    '--disable-default-apps', '--disable-sync', '--disable-popup-blocking', '--no-default-browser-check',
    '--enable-automation', '--force-color-profile=srgb', '--use-mock-keychain',
  ], { stdio: ['ignore', 'ignore', 'inherit', 'pipe', 'pipe'] });
  const exit = once(proc, 'exit');
  let serial = 0, pending = '', context, sessionId;
  const queue = new Map();
  const loads = new Set();
  proc.stdio[4].setEncoding('utf8');
  proc.stdio[4].on('data', chunk => {
    pending += chunk;
    let i;
    while ((i = pending.indexOf('\0')) !== -1) {
      const message = JSON.parse(pending.slice(0, i));
      pending = pending.slice(i + 1);
      if (message.sessionId === sessionId && message.method === 'Page.lifecycleEvent' &&
          message.params.name === 'load') loads.add(message.params.loaderId);
      if (!queue.has(message.id)) continue;
      const { resolve, reject, timer } = queue.get(message.id);
      clearTimeout(timer);
      queue.delete(message.id);
      if (message.error) reject(new Error(message.error.message));
      else resolve(message.result);
    }
  });
  proc.once('exit', () => {
    for (const { reject, timer } of queue.values()) {
      clearTimeout(timer);
      reject(new Error('Chromium exited'));
    }
    queue.clear();
  });
  const send = (method, params = {}, sid) => new Promise((resolve, reject) => {
    const id = ++serial;
    const timer = setTimeout(() => {
      queue.delete(id);
      reject(new Error('No CDP response for ' + method));
    }, 8000);
    queue.set(id, { resolve, reject, timer });
    proc.stdio[3].write(JSON.stringify({ id, method, params, sessionId: sid }) + '\0');
  });
  const page = (method, params) => send(method, params, sessionId);
  async function evaluate(expression) {
    const res = await page('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (res.exceptionDetails) throw new Error(res.exceptionDetails.exception?.description || 'Page error');
    return res.result.value;
  }
  async function wait(fn, argument, ms = timeout) {
    const opts = '{predicate:(' + fn + '), argument:' + JSON.stringify(argument) + ',timeout:' + ms + '}';
    if (!await evaluate('(' + until + ')(' + opts + ')')) throw new Error('Condition timeout');
  }
  async function close() {
    if (proc.exitCode === null && proc.signalCode === null) {
      try { await send('Browser.close'); } catch { /* check process exit below */ }
      const timer = setTimeout(() => proc.kill('SIGTERM'), 2000);
      await exit;
      clearTimeout(timer);
    }
    assert.equal(proc.exitCode, 0);
  }
  let version;
  try {
    version = await send('Browser.getVersion');
  } catch (error) {
    await close();
    throw error;
  }
  return {
    info: { browser: version.product.split('/').pop() },
    async reset() {
      if (context) await send('Target.disposeBrowserContext', { browserContextId: context });
      context = (await send('Target.createBrowserContext', { disposeOnDetach: true })).browserContextId;
      const { targetId } = await send('Target.createTarget', { url: 'about:blank', browserContextId: context });
      ({ sessionId } = await send('Target.attachToTarget', { targetId, flatten: true }));
      await page('Page.enable');
      await page('Page.setLifecycleEventsEnabled', { enabled: true });
      await page('Emulation.setDeviceMetricsOverride', { ...viewport, deviceScaleFactor: 1, mobile: false });
    },
    async step(action) {
      const { op, value, url } = action;
      if (op === 'goto') {
        const result = await page('Page.navigate', { url });
        assert(!result.errorText, result.errorText);
        // A reload can have the same URL. Require the new loader's own load event.
        const until = Date.now() + 7000;
        while (!loads.has(result.loaderId)) {
          if (Date.now() > until) throw new Error('Navigation timeout');
          await new Promise(resolve => setTimeout(resolve, 2));
        }
        loads.delete(result.loaderId);
        return;
      }
      if (op === 'expectText' || op === 'expectValue') return wait(matches, action);
      if (op === 'file') {
        const { root } = await page('DOM.getDocument');
        const { nodeId } = await page('DOM.querySelector', { nodeId: root.nodeId, selector: '#pick' });
        return page('DOM.setFileInputFiles', { files: [file], nodeId });
      }
      const point = await evaluate('(' + aim + ')(' + JSON.stringify(action) + ',' + timeout + ')');
      if (!point) throw new Error('Unstable or covered target');
      if (op === 'click') {
        await page('Input.dispatchMouseEvent', { type: 'mouseMoved', ...point });
        for (const type of ['mousePressed', 'mouseReleased']) {
          await page('Input.dispatchMouseEvent', { type, ...point, button: 'left', clickCount: 1 });
        }
      } else if (op === 'fill') {
        await page('Input.insertText', { text: value });
      } else if (op === 'press') {
        const code = { ArrowDown: 40, Enter: 13 }[value];
        assert(code);
        for (const type of ['rawKeyDown', 'keyUp']) {
          await page('Input.dispatchKeyEvent', { type, key: value, code: value, windowsVirtualKeyCode: code });
        }
      } else throw new Error('Unknown action');
    },
    texts: selectors => evaluate('(' + texts + ')(' + JSON.stringify(selectors) + ')'),
    screenshot: async () => (await page('Page.captureScreenshot', { format: 'png' })).data,
    close,
  };
}
