import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const SRC = path.join(ROOT, 'src');
const DIST = path.join(ROOT, 'dist');

function walk(dir: string): string[] {
  const out: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...walk(full));
    else if (/\.(ts|tsx|css)$/.test(entry.name)) out.push(full);
  }
  return out;
}

const SRC_FILES = walk(SRC);

test('Zero poultry domain terms remain in frontend source', () => {
  const forbidden = /(morghdari|سالن مرغ|مرغداری|مرغ\b|\bflock\b|\bsaloon\b|جوجه)/i;
  for (const file of SRC_FILES) {
    const content = fs.readFileSync(file, 'utf8');
    assert.equal(forbidden.test(content), false, `Found poultry term in ${path.relative(ROOT, file)}`);
  }
});

test('App.tsx has zero PlaceholderPage references', () => {
  const app = fs.readFileSync(path.join(SRC, 'App.tsx'), 'utf8');
  assert.equal(/PlaceholderPage/.test(app), false);
});

test('warn-line Pill tone is restricted to SessionBar dark header surface', () => {
  for (const file of SRC_FILES) {
    if (file.endsWith('SessionBar.tsx')) continue;
    const content = fs.readFileSync(file, 'utf8');
    assert.equal(
      /tone="warn-line"/.test(content),
      false,
      `Found warn-line Pill outside SessionBar in ${path.relative(ROOT, file)}`,
    );
  }
});

test('ThresholdChart splits SVG segments on null values instead of interpolating gaps', () => {
  const chart = fs.readFileSync(path.join(SRC, 'components', 'charts', 'ThresholdChart.tsx'), 'utf8');
  assert.match(chart, /pt\.value === null \|\| !Number\.isFinite\(pt\.value\)/);
  assert.match(chart, /flush\(\)/);
});

test('Pages and components never import mockData fixtures', () => {
  const checkedDirs = [path.join(SRC, 'pages'), path.join(SRC, 'components')];
  for (const dir of checkedDirs) {
    if (!fs.existsSync(dir)) continue;
    for (const file of walk(dir)) {
      const content = fs.readFileSync(file, 'utf8');
      assert.equal(
        /mocks\/mockData/.test(content),
        false,
        `Found runtime/mockData import in ${path.relative(ROOT, file)}`,
      );
    }
  }
});

test('Production build bundle excludes mock API handler when dist exists', () => {
  if (!fs.existsSync(DIST)) return;
  const assets = fs.readdirSync(path.join(DIST, 'assets')).filter((f) => f.endsWith('.js'));
  assert.ok(assets.length > 0, 'expected compiled JS assets in dist/assets');
  for (const jsFile of assets) {
    const bundle = fs.readFileSync(path.join(DIST, 'assets', jsFile), 'utf8');
    assert.equal(
      bundle.includes('mock API enabled'),
      false,
      `Mock API code leaked into production bundle ${jsFile}`,
    );
    assert.equal(
      bundle.includes('LATEST_SEEDS'),
      false,
      `Mock fixture data leaked into production bundle ${jsFile}`,
    );
  }
});
