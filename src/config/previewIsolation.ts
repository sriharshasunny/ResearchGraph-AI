/**
 * Fail-closed configuration guards for Vercel Preview deployments.
 * Pure TypeScript ESM (zero Node/Vite-only imports) so it runs identically in
 * vite.config.ts, browser runtime, and node --test.
 */

export const DEFAULT_PRODUCTION_API_URL = 'https://researchgraph-ai-qdl5.onrender.com';

const KNOWN_PRODUCTION_API_HOSTS = new Set<string>([
  'researchgraph-ai-qdl5.onrender.com',
]);

const KNOWN_PRODUCTION_SUPABASE_REFS = new Set<string>([
  'uhwsbovuzmwvbgrynfiy',
]);

const LOCAL_HOSTS = new Set<string>(['localhost', '127.0.0.1', '0.0.0.0', '::1']);

export interface PreviewEnvInput {
  VERCEL_ENV?: string | undefined;
  VITE_VERCEL_ENV?: string | undefined;
  VITE_API_BASE_URL?: string | undefined;
  VITE_SUPABASE_URL?: string | undefined;
  VITE_SUPABASE_ANON_KEY?: string | undefined;
  VITE_PREVIEW_ALLOWED_API_ORIGINS?: string | undefined;
  VITE_PREVIEW_ALLOWED_SUPABASE_URLS?: string | undefined;
}

export interface PreviewValidationResult {
  enforced: boolean;
  ok: true;
  apiBaseUrl?: string;
  supabaseUrl?: string;
}

export function isVercelPreviewBuild(env: PreviewEnvInput): boolean {
  const vercelEnv = (env.VERCEL_ENV ?? env.VITE_VERCEL_ENV ?? '').trim().toLowerCase();
  return vercelEnv === 'preview';
}

function extractSupabaseProjectRef(hostname: string): string | null {
  const match = /^([a-z0-9]{10,40})\.supabase\.co$/i.exec(hostname.trim().toLowerCase());
  return match ? match[1] : null;
}

function isLocalHostname(hostname: string): boolean {
  const normalized = hostname.trim().toLowerCase().replace(/^\[|\]$/g, '');
  return LOCAL_HOSTS.has(normalized);
}

function parseStrictHttpsOrigin(raw: string, varName: string): URL {
  if (raw.includes('?')) {
    throw new Error(`[staging-isolation] ${varName} must not include a query string in Vercel Preview.`);
  }
  if (raw.includes('#')) {
    throw new Error(`[staging-isolation] ${varName} must not include a URL fragment in Vercel Preview.`);
  }
  let parsed: URL;
  try {
    parsed = new URL(raw);
  } catch {
    throw new Error(`[staging-isolation] ${varName} must be a valid HTTPS URL.`);
  }
  if (parsed.protocol !== 'https:') {
    throw new Error(`[staging-isolation] ${varName} must use https:// in Vercel Preview.`);
  }
  if (parsed.username || parsed.password) {
    throw new Error(`[staging-isolation] ${varName} must not include embedded credentials.`);
  }
  if (!parsed.hostname) {
    throw new Error(`[staging-isolation] ${varName} must include a hostname.`);
  }
  if (parsed.search) {
    throw new Error(`[staging-isolation] ${varName} must not include a query string in Vercel Preview.`);
  }
  if (parsed.hash) {
    throw new Error(`[staging-isolation] ${varName} must not include a URL fragment in Vercel Preview.`);
  }
  if (parsed.pathname !== '/') {
    throw new Error(`[staging-isolation] ${varName} must be a bare origin without a path in Vercel Preview.`);
  }
  if (isLocalHostname(parsed.hostname)) {
    throw new Error(`[staging-isolation] ${varName} must not target localhost in Vercel Preview.`);
  }
  return parsed;
}

function parseAllowlist(
  rawList: string | undefined,
  allowlistVarName: string,
  entryValidator: (entry: string, varName: string) => string,
): Set<string> {
  const raw = (rawList ?? '').trim();
  if (!raw) {
    throw new Error(
      `[staging-isolation] ${allowlistVarName} is required for Vercel Preview builds (explicit allowlist cannot be empty).`,
    );
  }
  const items = raw
    .split(',')
    .map((item) => item.trim())
    .filter((item) => item.length > 0);
  if (items.length === 0) {
    throw new Error(
      `[staging-isolation] ${allowlistVarName} must contain at least one valid HTTPS origin.`,
    );
  }
  const allowed = new Set<string>();
  for (const item of items) {
    allowed.add(entryValidator(item, allowlistVarName));
  }
  return allowed;
}

function validateApiOrigin(raw: string, varName: string): string {
  const parsed = parseStrictHttpsOrigin(raw, varName);
  const host = parsed.hostname.toLowerCase();
  if (KNOWN_PRODUCTION_API_HOSTS.has(host)) {
    throw new Error(`[staging-isolation] ${varName} must not target the production backend in Vercel Preview.`);
  }
  return parsed.origin;
}

function validateSupabaseOrigin(raw: string, varName: string): string {
  const parsed = parseStrictHttpsOrigin(raw, varName);
  const ref = extractSupabaseProjectRef(parsed.hostname);
  if (!ref) {
    throw new Error(`[staging-isolation] ${varName} must be a valid Supabase project HTTPS URL (*.supabase.co).`);
  }
  if (KNOWN_PRODUCTION_SUPABASE_REFS.has(ref)) {
    throw new Error(`[staging-isolation] ${varName} must not target the production Supabase project in Vercel Preview.`);
  }
  return parsed.origin;
}

export function validatePreviewApiBaseUrl(
  rawValue: string | undefined,
  rawAllowedOrigins: string | undefined,
): string {
  const raw = (rawValue ?? '').trim();
  if (!raw) {
    throw new Error(
      '[staging-isolation] VITE_API_BASE_URL is required for Vercel Preview builds (production fallback is blocked).',
    );
  }
  const origin = validateApiOrigin(raw, 'VITE_API_BASE_URL');
  const allowedOrigins = parseAllowlist(
    rawAllowedOrigins,
    'VITE_PREVIEW_ALLOWED_API_ORIGINS',
    validateApiOrigin,
  );
  if (!allowedOrigins.has(origin)) {
    throw new Error(
      '[staging-isolation] VITE_API_BASE_URL is not permitted by VITE_PREVIEW_ALLOWED_API_ORIGINS.',
    );
  }
  return origin;
}

export function validatePreviewSupabaseUrl(
  rawValue: string | undefined,
  rawAllowedUrls: string | undefined,
): string {
  const raw = (rawValue ?? '').trim();
  if (!raw) {
    throw new Error(
      '[staging-isolation] VITE_SUPABASE_URL is required for Vercel Preview builds.',
    );
  }
  const origin = validateSupabaseOrigin(raw, 'VITE_SUPABASE_URL');
  const allowedUrls = parseAllowlist(
    rawAllowedUrls,
    'VITE_PREVIEW_ALLOWED_SUPABASE_URLS',
    validateSupabaseOrigin,
  );
  if (!allowedUrls.has(origin)) {
    throw new Error(
      '[staging-isolation] VITE_SUPABASE_URL is not permitted by VITE_PREVIEW_ALLOWED_SUPABASE_URLS.',
    );
  }
  return origin;
}

function decodeBase64UrlSegment(segment: string): string | null {
  if (!segment || !/^[A-Za-z0-9\-_]+$/.test(segment)) {
    return null;
  }
  const remainder = segment.length % 4;
  if (remainder === 1) {
    return null;
  }
  const base64 = segment.replace(/-/g, '+').replace(/_/g, '/') + (remainder === 0 ? '' : '='.repeat(4 - remainder));
  try {
    const binary = globalThis.atob(base64);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) {
      bytes[i] = binary.charCodeAt(i);
    }
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  } catch {
    return null;
  }
}

export function validatePreviewSupabaseAnonKey(rawValue: string | undefined): void {
  const raw = (rawValue ?? '').trim();
  if (!raw) {
    throw new Error(
      '[staging-isolation] VITE_SUPABASE_ANON_KEY is required for Vercel Preview builds.',
    );
  }
  if (raw.toLowerCase().startsWith('sb_secret_')) {
    throw new Error('[staging-isolation] VITE_SUPABASE_ANON_KEY must be a public anon/publishable key, never a secret key.');
  }
  const segments = raw.split('.');
  if (segments.length === 3) {
    const decoded = decodeBase64UrlSegment(segments[1]);
    if (decoded === null) {
      throw new Error('[staging-isolation] VITE_SUPABASE_ANON_KEY contains an invalid JWT payload.');
    }
    let payload: unknown;
    try {
      payload = JSON.parse(decoded);
    } catch {
      throw new Error('[staging-isolation] VITE_SUPABASE_ANON_KEY contains an invalid JWT payload.');
    }
    if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
      throw new Error('[staging-isolation] VITE_SUPABASE_ANON_KEY contains an invalid JWT payload.');
    }
    const role = (payload as { role?: unknown }).role;
    if (typeof role === 'string' && role.trim().toLowerCase() === 'service_role') {
      throw new Error('[staging-isolation] VITE_SUPABASE_ANON_KEY must be a public anon/publishable key, never a service_role JWT.');
    }
  }
}

/**
 * Validates required Preview environment variables and blocks production or unapproved targets.
 * No-op outside Vercel Preview so local development and production builds are preserved.
 */
export function assertValidPreviewConfig(env: PreviewEnvInput): PreviewValidationResult {
  if (!isVercelPreviewBuild(env)) {
    return { enforced: false, ok: true };
  }
  const errors: string[] = [];
  let apiBaseUrl = '';
  let supabaseUrl = '';

  try {
    apiBaseUrl = validatePreviewApiBaseUrl(
      env.VITE_API_BASE_URL,
      env.VITE_PREVIEW_ALLOWED_API_ORIGINS,
    );
  } catch (err) {
    errors.push(err instanceof Error ? err.message : '[staging-isolation] Invalid VITE_API_BASE_URL.');
  }

  try {
    supabaseUrl = validatePreviewSupabaseUrl(
      env.VITE_SUPABASE_URL,
      env.VITE_PREVIEW_ALLOWED_SUPABASE_URLS,
    );
  } catch (err) {
    errors.push(err instanceof Error ? err.message : '[staging-isolation] Invalid VITE_SUPABASE_URL.');
  }

  try {
    validatePreviewSupabaseAnonKey(env.VITE_SUPABASE_ANON_KEY);
  } catch (err) {
    errors.push(err instanceof Error ? err.message : '[staging-isolation] Invalid VITE_SUPABASE_ANON_KEY.');
  }

  if (errors.length > 0) {
    throw new Error(errors.join(' '));
  }

  return {
    enforced: true,
    ok: true,
    apiBaseUrl,
    supabaseUrl,
  };
}

export function resolveApiBaseUrl(options: {
  configuredUrl?: string;
  allowedApiOrigins?: string;
  isDev: boolean;
  isPreview: boolean;
}): string {
  if (options.isPreview) {
    return validatePreviewApiBaseUrl(options.configuredUrl, options.allowedApiOrigins);
  }
  const cleaned = (options.configuredUrl ?? '').trim().replace(/\/+$/, '');
  if (cleaned) return cleaned;
  return options.isDev ? '/backend' : DEFAULT_PRODUCTION_API_URL;
}
