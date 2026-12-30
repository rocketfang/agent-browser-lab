// An independent check of Playwright's normal native-select API on the identical picker page.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require = createRequire(new URL('../../agent-loop/package.json', import.meta.url));
const { chromium } = require('playwright-core');
const [executablePath, url] = process.argv.slice(2);
assert(/^http:\/\/127\.0\.0\.1:\d+\/[0-9a-f]{32}\/$/.test(url));
const browser = await chromium.launch({ executablePath, chromiumSandbox: true, headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1100, height: 760 } });
  page.setDefaultTimeout(3000);
  await page.goto(url);
  const values = await page.locator('#pick').selectOption({label: 'Chosen'});
  console.log(JSON.stringify({ values, text: await page.locator('#result').textContent(), browser: browser.version() }));
} finally {
  await browser.close();
}
