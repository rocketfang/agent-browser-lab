// Two private stdio adapters. CDP uses only Node built-ins and Chromium's anonymous pipes.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';
import { direct } from './direct.mjs';

const [mode, executablePath, origin, width, height] = process.argv.slice(2);
assert(['cdp', 'playwright'].includes(mode));
assert(/^http:\/\/127\.0\.0\.1:\d+$/.test(origin));
const viewport = { width: Number(width), height: Number(height) };
const timeout = 3000;
const file = fileURLToPath(new URL('./web/schedule.js', import.meta.url));

// Used by both Chromium adapters. Wait on a condition and never write from an assertion.
function matches({ selector, op, value }) {
  const nodes = document.querySelectorAll(selector);
  if (nodes.length !== 1) return false;
  const node = nodes[0];
  if (op === 'expectValue') return node.value === value;
  return node.textContent.trim().replace(/\s+/g, ' ') === value.trim().replace(/\s+/g, ' ');
}

function texts(selectors) {
  return selectors.map(selector => {
    const nodes = document.querySelectorAll(selector);
    if (nodes.length > 1) throw new Error('Ambiguous read');
    return nodes.length === 1 ? nodes[0].textContent : null;
  });
}

async function playwright() {
  const require = createRequire(new URL('../agent-loop/package.json', import.meta.url));
  const { chromium } = require('playwright-core');
  const browser = await chromium.launch({ executablePath, headless: true, chromiumSandbox: true, timeout: 15000 });
  let context, page;
  return {
    info: { browser: browser.version(), playwright: require('playwright-core/package.json').version },
    async reset() {
      if (context) await context.close();
      context = await browser.newContext({ viewport, deviceScaleFactor: 1 });
      page = await context.newPage();
      page.setDefaultTimeout(timeout);
    },
    async step(action) {
      const { op, selector, value, url } = action;
      if (op === 'goto') return page.goto(url, { waitUntil: 'load', timeout: 7000 });
      if (op === 'expectText' || op === 'expectValue') {
        const result = await page.waitForFunction(matches, action, { timeout });
        await result.dispose();
        return;
      }
      const target = action.frame ? page.frameLocator('#child').locator(selector) : page.locator(selector);
      if (op === 'click') return target.click();
      if (op === 'fill') return target.fill(value);
      if (op === 'press') return target.press(value);
      if (op === 'file') return target.setInputFiles(file);
      throw new Error('Unknown action');
    },
    texts: selectors => page.evaluate(texts, selectors),
    screenshot: async () => (await page.screenshot({ type: 'png', timeout: 7000 })).toString('base64'),
    close: () => browser.close(),
  };
}

let engine;
async function call(name, args) {
  if (name === 'flesh_screenshot') {
    return { content: [{ type: 'image', data: await engine.screenshot(), mimeType: 'image/png' }] };
  }
  const answer = { ok: true, completed: 0, observation: null };
  try {
    if (name === 'flesh_step') {
      if (args.reset) await engine.reset();
      for (const action of args.actions) {
        if (action.op === 'goto') {
          const url = new URL(action.url);
          assert(url.origin === origin && /^\/[a-f0-9]{32}\/$/.test(url.pathname));
        }
        await engine.step(action);
        answer.completed++;
      }
    } else assert.equal(name, 'flesh_read');
    if (args.selectors) answer.texts = await engine.texts(args.selectors);
  } catch (err) {
    answer.ok = false;
    answer.retrySafe = false;
    answer.error = (err.name + ' ' + err.message.split('\n')[0]).replace(/https?:\/\/\S+/g, '[url]').slice(0, 155);
  }
  return { isError: !answer.ok, content: [{ type: 'text', text: JSON.stringify(answer) }] };
}

const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
try {
  for await (const line of lines) {
    const { id, method, params } = JSON.parse(line);
    let result;
    if (method === 'initialize') {
      assert(!engine);
      engine = mode === 'playwright' ? await playwright()
        : await direct({ executablePath, viewport, matches, texts, timeout, file });
      result = { mode, ...engine.info };
    } else {
      assert.equal(method, 'tools/call');
      result = await call(params.name, params.arguments);
    }
    process.stdout.write(JSON.stringify({ jsonrpc: '2.0', id, result }) + '\n');
  }
} finally {
  await engine?.close();
}
