import assert from 'node:assert/strict';
import test from 'node:test';
import {
  DEFAULT_PRODUCTION_API_URL,
  assertValidPreviewConfig,
  isVercelPreviewBuild,
  resolveApiBaseUrl,
} from '../src/config/previewIsolation.ts';

function makeUnsignedJwt(payload: Record<string, unknown>): string {
  const encode = (obj: Record<string, unknown>) =>
    Buffer.from(JSON.stringify(obj), 'utf8').toString('base64url');
  return `${encode({ alg: 'HS256', typ: 'JWT' })}.${encode(payload)}.fixture_sig`;
}

const VALID_PREVIEW = {
  VERCEL_ENV: 'preview',
  VITE_API_BASE_URL: 'https://staging-api.example.org',
  VITE_SUPABASE_URL: 'https://stagingprojexample.supabase.co',
  VITE_SUPABASE_ANON_KEY: 'sb_publishable_staging_fixture_only',
  VITE_PREVIEW_ALLOWED_API_ORIGINS: 'https://staging-api.example.org',
  VITE_PREVIEW_ALLOWED_SUPABASE_URLS: 'https://stagingprojexample.supabase.co',
};

test('isVercelPreviewBuild detects preview only', () => {
  assert.equal(isVercelPreviewBuild({ VERCEL_ENV: 'preview' }), true);
  assert.equal(isVercelPreviewBuild({ VITE_VERCEL_ENV: 'Preview' }), true);
  assert.equal(isVercelPreviewBuild({ VERCEL_ENV: 'production' }), false);
  assert.equal(isVercelPreviewBuild({ VERCEL_ENV: 'development' }), false);
  assert.equal(isVercelPreviewBuild({}), false);
});

test('non-preview environments preserve existing local dev and production defaults', () => {
  assert.deepEqual(assertValidPreviewConfig({ VERCEL_ENV: 'production' }), { enforced: false, ok: true });
  assert.deepEqual(assertValidPreviewConfig({}), { enforced: false, ok: true });
  assert.equal(resolveApiBaseUrl({ configuredUrl: '', isDev: true, isPreview: false }), '/backend');
  assert.equal(resolveApiBaseUrl({ configuredUrl: '', isDev: false, isPreview: false }), DEFAULT_PRODUCTION_API_URL);
  assert.equal(
    resolveApiBaseUrl({ configuredUrl: 'https://custom.example.org/', isDev: false, isPreview: false }),
    'https://custom.example.org',
  );
});

test('valid preview configuration passes with explicit allowlists and normalizes trailing slash', () => {
  const result = assertValidPreviewConfig({
    ...VALID_PREVIEW,
    VITE_API_BASE_URL: 'https://staging-api.example.org/',
    VITE_SUPABASE_URL: 'https://stagingprojexample.supabase.co/',
    VITE_PREVIEW_ALLOWED_API_ORIGINS: 'https://other-staging.example.org, https://staging-api.example.org/',
    VITE_PREVIEW_ALLOWED_SUPABASE_URLS: 'https://stagingprojexample.supabase.co/, https://otherstagingref.supabase.co',
  });
  assert.equal(result.enforced, true);
  assert.equal(result.apiBaseUrl, 'https://staging-api.example.org');
  assert.equal(result.supabaseUrl, 'https://stagingprojexample.supabase.co');
  assert.equal(
    resolveApiBaseUrl({
      configuredUrl: 'https://staging-api.example.org/',
      allowedApiOrigins: 'https://staging-api.example.org',
      isDev: false,
      isPreview: true,
    }),
    'https://staging-api.example.org',
  );
});

test('valid legacy anon JWT passes preview validation', () => {
  const anonJwt = makeUnsignedJwt({ role: 'anon', ref: 'stagingprojexample' });
  const result = assertValidPreviewConfig({
    ...VALID_PREVIEW,
    VITE_SUPABASE_ANON_KEY: anonJwt,
  });
  assert.equal(result.enforced, true);
  assert.equal(result.ok, true);
});

test('preview rejects missing required variables and missing/empty allowlists', () => {
  assert.throws(() => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_API_BASE_URL: '' }), /VITE_API_BASE_URL/);
  assert.throws(() => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_SUPABASE_URL: '' }), /VITE_SUPABASE_URL/);
  assert.throws(() => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_SUPABASE_ANON_KEY: '   ' }), /VITE_SUPABASE_ANON_KEY/);
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_PREVIEW_ALLOWED_API_ORIGINS: '' }),
    /VITE_PREVIEW_ALLOWED_API_ORIGINS/,
  );
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_PREVIEW_ALLOWED_API_ORIGINS: ' ,  , ' }),
    /VITE_PREVIEW_ALLOWED_API_ORIGINS/,
  );
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_PREVIEW_ALLOWED_SUPABASE_URLS: undefined }),
    /VITE_PREVIEW_ALLOWED_SUPABASE_URLS/,
  );
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_PREVIEW_ALLOWED_SUPABASE_URLS: '   ' }),
    /VITE_PREVIEW_ALLOWED_SUPABASE_URLS/,
  );
  assert.throws(
    () => resolveApiBaseUrl({ configuredUrl: '', allowedApiOrigins: 'https://staging-api.example.org', isDev: false, isPreview: true }),
    /production fallback is blocked/,
  );
  assert.throws(
    () => resolveApiBaseUrl({ configuredUrl: '', allowedApiOrigins: '', isDev: true, isPreview: true }),
    /VITE_API_BASE_URL/,
  );
  assert.throws(
    () => resolveApiBaseUrl({ configuredUrl: 'https://staging-api.example.org', allowedApiOrigins: '', isDev: false, isPreview: true }),
    /VITE_PREVIEW_ALLOWED_API_ORIGINS/,
  );
});

test('preview rejects unapproved HTTPS hosts, unapproved Supabase projects, and production allowlist entries', () => {
  assert.throws(
    () =>
      assertValidPreviewConfig({
        ...VALID_PREVIEW,
        VITE_API_BASE_URL: 'https://arbitrary-third-party.example.net',
      }),
    (err: unknown) => {
      assert.ok(err instanceof Error);
      assert.match(err.message, /not permitted by VITE_PREVIEW_ALLOWED_API_ORIGINS/);
      assert.equal(err.message.includes('arbitrary-third-party.example.net'), false);
      return true;
    },
  );
  assert.throws(
    () =>
      assertValidPreviewConfig({
        ...VALID_PREVIEW,
        VITE_SUPABASE_URL: 'https://otherunapprovedref.supabase.co',
      }),
    (err: unknown) => {
      assert.ok(err instanceof Error);
      assert.match(err.message, /not permitted by VITE_PREVIEW_ALLOWED_SUPABASE_URLS/);
      assert.equal(err.message.includes('otherunapprovedref'), false);
      return true;
    },
  );
  assert.throws(
    () =>
      assertValidPreviewConfig({
        ...VALID_PREVIEW,
        VITE_PREVIEW_ALLOWED_API_ORIGINS: DEFAULT_PRODUCTION_API_URL,
      }),
    /production backend/,
  );
  assert.throws(
    () =>
      assertValidPreviewConfig({
        ...VALID_PREVIEW,
        VITE_PREVIEW_ALLOWED_SUPABASE_URLS: 'https://uhwsbovuzmwvbgrynfiy.supabase.co',
      }),
    /production Supabase project/,
  );
});

test('preview rejects strict origin violations: path, query, fragment, credentials, HTTP, localhost', () => {
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_API_BASE_URL: 'https://staging-api.example.org/api' }),
    /without a path/,
  );
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_API_BASE_URL: 'https://staging-api.example.org//' }),
    /without a path/,
  );
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_SUPABASE_URL: 'https://stagingprojexample.supabase.co/rest/v1' }),
    /without a path/,
  );
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_API_BASE_URL: 'https://staging-api.example.org?env=staging' }),
    /query string/,
  );
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_API_BASE_URL: 'https://staging-api.example.org?' }),
    /query string/,
  );
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_SUPABASE_URL: 'https://stagingprojexample.supabase.co#section' }),
    /fragment/,
  );
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_API_BASE_URL: 'https://staging-api.example.org#' }),
    /fragment/,
  );
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_API_BASE_URL: 'https://user:pass@staging-api.example.org' }),
    /credentials/,
  );
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_API_BASE_URL: 'http://staging-api.example.org' }),
    /https:\/\//,
  );
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_API_BASE_URL: 'https://localhost:8000' }),
    /localhost/,
  );
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_API_BASE_URL: 'https://127.0.0.1:8000' }),
    /localhost/,
  );
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_API_BASE_URL: 'https://[::1]:8000' }),
    /localhost/,
  );
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_SUPABASE_URL: 'https://not-supabase.example.org' }),
    /supabase\.co/,
  );
});

test('preview rejects modern sb_secret_ keys, legacy service_role JWTs, and unreadable JWT payloads without leaking values', () => {
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_SUPABASE_ANON_KEY: 'sb_secret_fixture_do_not_leak' }),
    (err: unknown) => {
      assert.ok(err instanceof Error);
      assert.match(err.message, /never a secret key/);
      assert.equal(err.message.includes('sb_secret_fixture_do_not_leak'), false);
      return true;
    },
  );

  const serviceRoleJwt = makeUnsignedJwt({ role: 'service_role', ref: 'stagingprojexample' });
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_SUPABASE_ANON_KEY: serviceRoleJwt }),
    (err: unknown) => {
      assert.ok(err instanceof Error);
      assert.match(err.message, /service_role JWT/);
      assert.equal(err.message.includes(serviceRoleJwt), false);
      assert.equal(err.message.includes('fixture_sig'), false);
      return true;
    },
  );

  const uppercaseServiceRoleJwt = makeUnsignedJwt({ role: ' SERVICE_ROLE ', ref: 'stagingprojexample' });
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_SUPABASE_ANON_KEY: uppercaseServiceRoleJwt }),
    /service_role JWT/,
  );

  const malformedJwt = 'eyJhbGciOiJIUzI1NiJ9.not-valid-base64!!!.fixture_sig_leak';
  assert.throws(
    () => assertValidPreviewConfig({ ...VALID_PREVIEW, VITE_SUPABASE_ANON_KEY: malformedJwt }),
    (err: unknown) => {
      assert.ok(err instanceof Error);
      assert.match(err.message, /invalid JWT payload/);
      assert.equal(err.message.includes('fixture_sig_leak'), false);
      return true;
    },
  );
});
