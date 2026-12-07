import assert from 'node:assert/strict';
import test from 'node:test';
import {
  filterAvailableSteps,
  readTourPreference,
  resolveTourForPath,
  TOURS,
  writeTourPreference,
} from '../src/components/tour/tourSteps.ts';

test('resolveTourForPath maps all platform staff and tenant routes accurately', () => {
  assert.equal(resolveTourForPath('/platform/orgs')?.id, 'staff-orgs');
  assert.equal(resolveTourForPath('/platform')?.id, 'staff-orgs');
  assert.equal(resolveTourForPath('/platform/devices')?.id, 'staff-devices');
  assert.equal(resolveTourForPath('/platform/installations')?.id, 'staff-installations');
  assert.equal(resolveTourForPath('/platform/support')?.id, 'staff-support');
  assert.equal(resolveTourForPath('/platform/audit')?.id, 'staff-audit');

  assert.equal(resolveTourForPath('/')?.id, 'tenant-dashboard');
  assert.equal(resolveTourForPath('/slots/12')?.id, 'tenant-slot-detail');
  assert.equal(resolveTourForPath('/groups')?.id, 'tenant-groups');
  assert.equal(resolveTourForPath('/alerts')?.id, 'tenant-alerts');
  assert.equal(resolveTourForPath('/reports')?.id, 'tenant-reports');
  assert.equal(resolveTourForPath('/members')?.id, 'tenant-members');
  assert.equal(resolveTourForPath('/install-requests')?.id, 'tenant-install-requests');
  assert.equal(resolveTourForPath('/audit')?.id, 'tenant-audit');

  assert.equal(resolveTourForPath('/login'), null);
  assert.equal(resolveTourForPath('/staff/login'), null);
  assert.equal(resolveTourForPath('/forbidden'), null);
});

test('filterAvailableSteps keeps empty-org onboarding step on empty dashboard and omits fleet cards', () => {
  const emptySelectors = new Set(['[data-tour="tenant-live-pill"]', '[data-tour="tenant-nav"]', '[data-tour="dashboard-empty"]']);
  const steps = filterAvailableSteps(TOURS['tenant-dashboard'].steps, (sel) => emptySelectors.has(sel));
  const ids = steps.map((s) => s.id);
  assert.ok(ids.includes('tenant-welcome'));
  assert.ok(ids.includes('dashboard-empty'));
  assert.equal(ids.includes('dashboard-ribbon'), false);
  assert.equal(ids.includes('dashboard-hero'), false);
});

test('filterAvailableSteps falls back to all steps if selector check matches nothing for targeted steps', () => {
  const steps = filterAvailableSteps(TOURS['staff-devices'].steps, () => false);
  // Step 0 has no selector, so only Step 0 matches -> still non-empty.
  assert.equal(steps.length, 1);
  assert.equal(steps[0]?.id, 'staff-devices-intro');
});

test('readTourPreference and writeTourPreference persist opt-in/opt-out cleanly', () => {
  const store = new Map<string, string>();
  const mockStorage = {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => {
      store.set(k, v);
    },
  };
  assert.equal(readTourPreference(mockStorage), 'ask');
  writeTourPreference('declined', mockStorage);
  assert.equal(readTourPreference(mockStorage), 'declined');
  writeTourPreference('enabled', mockStorage);
  assert.equal(readTourPreference(mockStorage), 'enabled');
});
