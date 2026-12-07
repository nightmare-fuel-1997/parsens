import assert from 'node:assert/strict';
import test from 'node:test';
import { ApiError, tokens } from '../src/lib/api.ts';
import { errorMessage, retryAfterSec } from '../src/lib/errors.ts';

test('tokens scopedAccess overrides regular access and clears cleanly', () => {
  let cleared = 0;
  const unsub = tokens.onClear(() => {
    cleared += 1;
  });

  tokens.set({ access: 'tenant-jwt', refresh: 'tenant-refresh' });
  assert.equal(tokens.access, 'tenant-jwt');

  tokens.setScopedAccess('support-scoped-jwt');
  assert.equal(tokens.access, 'support-scoped-jwt');
  assert.equal(tokens.scopedAccess, 'support-scoped-jwt');

  tokens.setScopedAccess(null);
  assert.equal(tokens.access, 'tenant-jwt');

  tokens.clear();
  assert.equal(tokens.access, null);
  assert.equal(cleared, 1);
  unsub();
});

test('errorMessage translates known auth codes and HTTP statuses into Persian', () => {
  assert.equal(
    errorMessage(new ApiError(401, { error: 'invalid credentials' })),
    'شناسه یا رمز عبور درست نیست.',
  );
  assert.equal(
    errorMessage(new ApiError(403, { error: 'mfa_required' })),
    'کد تأیید دومرحله‌ای (TOTP) لازم است.',
  );
  assert.equal(
    errorMessage(new ApiError(401, {})),
    'نشست شما منقضی شده است. دوباره وارد شوید.',
  );
  assert.equal(errorMessage(new ApiError(403, {})), 'دسترسی به این بخش را ندارید.');
  assert.equal(errorMessage(new ApiError(404, {})), 'مورد درخواستی پیدا نشد.');
  assert.equal(errorMessage(new ApiError(0, {})), 'ارتباط با سرور برقرار نشد. اتصال اینترنت را بررسی کنید.');
  assert.equal(errorMessage(new Error('boom')), 'خطای غیرمنتظره‌ای رخ داد. دوباره تلاش کنید.');
});

test('retryAfterSec extracts positive cooldown seconds', () => {
  assert.equal(retryAfterSec({ retry_after_sec: 45 }), 45);
  assert.equal(retryAfterSec({ retry_after_sec: 0 }), null);
  assert.equal(retryAfterSec(null), null);
});
