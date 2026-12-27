// Optional Playwright PNG comparison. Keep the package version pinned as the API is internal.
const fs = require('node:fs');
const load = id => require(require.resolve(id, {paths: [process.cwd(), __dirname]}));
const version = load('playwright-core/package.json').version;
if (version !== '1.62.1') throw Error('Install playwright-core 1.62.1 for this matcher');
const match = load('playwright-core/lib/coreBundle').utils.getComparator('image/png');
const checks = {};
for (const {a,b,id} of JSON.parse(fs.readFileSync(0, 'utf8'))) {
  const result = match(fs.readFileSync(b), fs.readFileSync(a), {});
  checks[id] = {pass: !result, version, message: result?.errorMessage ?? ''};
}
process.stdout.write(JSON.stringify(checks));
