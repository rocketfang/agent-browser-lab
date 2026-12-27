// Exercise the exact PNG matcher bundled in the installed Playwright Core release.
// This version-pinned internal API is for a measurement, not a public dependency.
const fs = require('node:fs');
const core = require('playwright-core/lib/coreBundle');
const comparator = core.utils.getComparator('image/png');
const pairs = JSON.parse(fs.readFileSync(0, 'utf8'));
const report = {version:require('playwright-core/package.json').version, pairs:[]};
for (const pair of pairs) {
  const actual = fs.readFileSync(pair.b);
  const reference = fs.readFileSync(pair.a);
  const result = comparator(actual, reference, {});
  const n = result ? Number(result.errorMessage.match(/^(\d+) pixels/)[1]) : 0;
  const loose = comparator(actual, reference, {maxDiffPixelRatio:0.001});
  report.pairs.push({name:pair.name, mismatch:n, defaultPass:!result, passAtOnePerThousand:!loose});
}
console.log(JSON.stringify(report));
