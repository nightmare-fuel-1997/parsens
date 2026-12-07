import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

const SRC_ROOT = path.resolve(import.meta.dirname, '..', 'src');
const BANNED_UI_STRINGS = [
  'AccountActivityLog',
  'PlatformAuditLog',
  'AccountRoleScope',
  'support_session',
  'installer_session',
  'claim_code',
  'roc_config',
  'clock_drift',
  'd/{unit_id}/cfg',
  'DeviceUnit',
  'SensorSlot',
  'SensorGroup',
  'InstallationRequest',
  'InstallationJob',
  'SlotThreshold',
  'ThresholdProfile',
  'Redis alert:paused',
  'metric_daily_aggregates',
];

function collectFiles(dir: string, out: string[] = []): string[] {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) collectFiles(full, out);
    else if (/\.(ts|tsx)$/.test(entry.name)) out.push(full);
  }
  return out;
}

test('No backend DB/table/model/session jargon appears in user-facing UI text or tour steps', () => {
  const dirs = ['pages', 'layouts', 'components'].map((d) => path.join(SRC_ROOT, d));
  const files = dirs.flatMap((d) => collectFiles(d)).filter((f) => !f.endsWith('DevKitPage.tsx'));

  const hits: string[] = [];
  for (const file of files) {
    const lines = fs.readFileSync(file, 'utf-8').split(/\r?\n/);
    lines.forEach((line, idx) => {
      const trimmed = line.trim();
      // Ignore TS imports, type annotations, interfaces, comments, and API JSON body keys.
      if (
        trimmed.startsWith('import ') ||
        trimmed.startsWith('//') ||
        trimmed.startsWith('/*') ||
        trimmed.startsWith('*') ||
        trimmed.startsWith('interface ') ||
        trimmed.startsWith('type ')
      ) {
        return;
      }

      const isTour = file.endsWith('tourSteps.ts');
      for (const term of BANNED_UI_STRINGS) {
        if (!line.includes(term)) continue;
        const escaped = term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        // Strip JSX `{...}` expression blocks before scanning JSX text content so property accesses like `slot.roc_config` aren't flagged.
        const lineWithoutExprs = line.replace(/\{[^{}]*\}/g, '');
        const jsxTextPattern = new RegExp(`>[^<]*${escaped}[^<]*<`);
        const persianContextPattern = new RegExp(`['"\`][^'"\`]*[\\u0600-\\u06FF][^'"\`]*${escaped}|${escaped}[^'"\`]*[\\u0600-\\u06FF][^'"\`]*['"\`]`);
        if (isTour || jsxTextPattern.test(lineWithoutExprs) || persianContextPattern.test(line)) {
          hits.push(`${path.relative(SRC_ROOT, file)}:${idx + 1} (${term}): ${trimmed}`);
        }
      }
    });
  }

  assert.deepEqual(hits, []);
});
