import assert from 'node:assert/strict';
import test from 'node:test';
import { ApiError } from '../src/lib/api.ts';
import { installDomMutationGuard, type MutableNodeLike } from '../src/lib/domGuard.ts';
import { errorMessage } from '../src/lib/errors.ts';

test('errorMessage translates DRF detail invalid credentials properly', () => {
  const err = new ApiError(401, { detail: 'invalid credentials' });
  assert.equal(errorMessage(err), 'شناسه یا رمز عبور درست نیست.');
});

test('errorMessage preserves generic 401 session-expired message for unauthenticated responses', () => {
  const err = new ApiError(401, { detail: 'Authentication credentials were not provided.' });
  assert.equal(errorMessage(err), 'نشست شما منقضی شده است. دوباره وارد شوید.');
});

test('errorMessage translates platform staff org owner 409 conflict clearly', () => {
  const err = new ApiError(409, { error: 'platform staff cannot be org owner' });
  assert.ok(errorMessage(err).includes('کارکنان پلتفرم'));
});

test('errorMessage translates bound and infra device unit 409 conflicts clearly', () => {
  const boundErr = new ApiError(409, { error: 'unit is BOUND to a SensorSlot — use replace-unit first' });
  assert.ok(errorMessage(boundErr).includes('متصل است'));
  const infraErr = new ApiError(409, { error: 'infrastructure unit cannot be modified' });
  assert.ok(errorMessage(infraErr).includes('سرویس داخلی سرور'));
});

test('installDomMutationGuard absorbs detached removeChild and insertBefore safely', () => {
  const appended: unknown[] = [];
  const removedNormal: unknown[] = [];
  const insertedNormal: Array<[unknown, unknown]> = [];

  const mockParent = {
    appendChild(node: unknown) {
      appended.push(node);
      return node;
    },
  };
  const mockProto = {
    removeChild<T>(this: unknown, child: T): T {
      removedNormal.push(child);
      return child;
    },
    insertBefore<T>(this: unknown, node: T, ref: unknown): T {
      insertedNormal.push([node, ref]);
      return node;
    },
  };

  installDomMutationGuard(mockProto as unknown as MutableNodeLike);

  const attachedChild = { parentNode: mockParent } as unknown as Node;
  const detachedChild = { parentNode: {} } as unknown as Node;
  const newNode = { id: 'spinner' } as unknown as Node;

  // Detached removeChild returns child without calling native removeChild.
  const resDetachedRemove = mockProto.removeChild.call(mockParent, detachedChild);
  assert.equal(resDetachedRemove, detachedChild);
  assert.equal(removedNormal.length, 0);

  // Valid removeChild delegates to original.
  const resAttachedRemove = mockProto.removeChild.call(mockParent, attachedChild);
  assert.equal(resAttachedRemove, attachedChild);
  assert.equal(removedNormal.length, 1);

  // Detached insertBefore falls back to appendChild on parent without throwing.
  const resDetachedInsert = mockProto.insertBefore.call(mockParent, newNode, detachedChild);
  assert.equal(resDetachedInsert, newNode);
  assert.equal(appended.length, 1);
  assert.equal(insertedNormal.length, 0);

  // Valid insertBefore delegates to original.
  const resAttachedInsert = mockProto.insertBefore.call(mockParent, newNode, attachedChild);
  assert.equal(resAttachedInsert, newNode);
  assert.equal(insertedNormal.length, 1);
});
