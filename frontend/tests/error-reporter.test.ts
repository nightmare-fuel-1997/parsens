import assert from 'node:assert/strict';
import test from 'node:test';
import { ApiError } from '../src/lib/api.ts';
import {
  addBreadcrumb,
  buildClientErrorPayload,
  reportClientError,
  resetErrorReporterStateForTest,
} from '../src/lib/errorReporter.ts';

test('buildClientErrorPayload redacts sensitive query tokens and attaches breadcrumbs', () => {
  resetErrorReporterStateForTest();
  addBreadcrumb('api', 'GET /slots/1/?token=secret123 -> 500');

  const err = new ApiError(502, { error: 'bad_gateway' }, 'req-xyz-1');
  const payload = buildClientErrorPayload(err, {
    kind: 'api_error',
    url: 'https://parsense.ir/slots/1?token=topsecretjwt&tab=live',
    route: '/slots/1',
    apiPath: '/api/v1/slots/1/',
    apiMethod: 'GET',
    componentStack: 'in SlotDetailPage\n  in ErrorBoundary',
  });

  assert.equal(payload.kind, 'api_error');
  assert.equal(payload.http_status, 502);
  assert.equal(payload.request_id, 'req-xyz-1');
  assert.equal(payload.route, '/slots/1');
  assert.ok(!payload.url.includes('topsecretjwt'));
  assert.ok(payload.url.includes('token=[REDACTED]'));
  assert.equal(payload.breadcrumbs.length, 1);
  assert.ok(!payload.breadcrumbs[0].detail.includes('secret123'));
  assert.ok(payload.breadcrumbs[0].detail.includes('token=[REDACTED]'));
});

test('reportClientError deduplicates identical errors and never reports client-errors endpoint', () => {
  resetErrorReporterStateForTest();
  const originalFetch = globalThis.fetch;
  let calls = 0;
  globalThis.fetch = (async () => {
    calls += 1;
    return new Response(JSON.stringify({ accepted: true }), { status: 202 });
  }) as typeof fetch;

  try {
    const err = new Error('Render crash');
    assert.equal(reportClientError(err, { kind: 'react_error_boundary', route: '/alerts' }), true);
    assert.equal(reportClientError(err, { kind: 'react_error_boundary', route: '/alerts' }), false);
    assert.equal(calls, 1);

    // Must never create a reporting loop on /api/v1/client-errors/
    assert.equal(
      reportClientError(new Error('Endpoint down'), {
        kind: 'api_error',
        apiPath: '/api/v1/client-errors/',
        route: '/alerts',
      }),
      false,
    );
    assert.equal(calls, 1);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('ApiError keeps backward compatibility when requestId is omitted', () => {
  const legacyErr = new ApiError(404, { error: 'not found' });
  assert.equal(legacyErr.status, 404);
  assert.equal(legacyErr.requestId, null);
});
