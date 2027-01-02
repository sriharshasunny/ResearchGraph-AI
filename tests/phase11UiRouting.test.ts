import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import {
  APP_PAGE_ROUTES,
  buildAppPathForPage,
  parseAppPageFromPath,
  resolveRouteSyncAction,
} from '../src/components/glass/appRouteHelpers.ts';

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function readRepoFile(relPath: string): string {
  return fs.readFileSync(path.join(REPO_ROOT, relPath), 'utf8');
}

test('appRouteHelpers: parses all /app/* routes and aliases deterministically', () => {
  assert.equal(parseAppPageFromPath('/app'), 'dashboard');
  assert.equal(parseAppPageFromPath('/app/'), 'dashboard');
  assert.equal(parseAppPageFromPath('/app/home'), 'dashboard');
  assert.equal(parseAppPageFromPath('/app/overview'), 'dashboard');
  assert.equal(parseAppPageFromPath('/app/workspace'), 'workspace');
  assert.equal(parseAppPageFromPath('/app/graph/'), 'graph');
  assert.equal(parseAppPageFromPath('/app/literature'), 'literature');
  assert.equal(parseAppPageFromPath('/app/gaps'), 'gaps');
  assert.equal(parseAppPageFromPath('/app/details'), 'details');
  assert.equal(parseAppPageFromPath('/app/non-existent-route'), 'dashboard');
  assert.equal(parseAppPageFromPath('/other/path'), 'dashboard');
});

test('appRouteHelpers: builds canonical URLs for every PageType', () => {
  assert.equal(buildAppPathForPage('dashboard'), '/app');
  assert.equal(buildAppPathForPage('papers'), '/app/workspace');
  assert.equal(buildAppPathForPage('workspace'), '/app/workspace');
  assert.equal(buildAppPathForPage('graph'), '/app/graph');
  assert.equal(buildAppPathForPage('literature'), '/app/literature');

  for (const route of APP_PAGE_ROUTES) {
    const built = buildAppPathForPage(route);
    assert.ok(built.startsWith('/app'), `Expected ${built} to start with /app`);
    if (route !== 'papers') {
      assert.equal(parseAppPageFromPath(built), route);
    }
  }
});

test('Phase 11 CSS: Liquid Glass design tokens and reduced-motion safeguards exist alongside preserved landing shell', () => {
  const css = readRepoFile('src/index.css');
  for (const token of [
    '.landing-shell',
    '.rg-app-shell',
    '.rg-app-backdrop',
    '.rg-glass',
    '.rg-glass-elevated',
    '.rg-glass-subtle',
    '.rg-glass-interactive',
    '@media (prefers-reduced-motion: reduce)',
  ]) {
    assert.ok(css.includes(token), `Missing expected CSS token/rule: ${token}`);
  }
});

test('Phase 11 App shell: enforces MotionConfig reducedMotion, ProtectedRoute, /app/* URL sync, and lazy chunks', () => {
  const appTsx = readRepoFile('src/App.tsx');
  const routeHelpers = readRepoFile('src/components/glass/appRouteHelpers.ts');
  assert.ok(appTsx.includes('MotionConfig reducedMotion="user"'));
  assert.ok(appTsx.includes('rg-app-shell rg-app-backdrop'));
  assert.ok(appTsx.includes('<ProtectedRoute>'));
  assert.ok(appTsx.includes('parseAppPageFromPath'));
  assert.ok(appTsx.includes('resolveRouteSyncAction'));
  assert.ok(routeHelpers.includes('buildAppPathForPage'));
  assert.ok(appTsx.includes('lazy('));
  assert.ok(appTsx.includes('path="/auth"'));
  assert.ok(appTsx.includes('path="/launch"'));
  assert.ok(appTsx.includes('path="/app/*"'));
});

test('resolveRouteSyncAction: clicking History from Workspace never reverts to stale /app/workspace', () => {
  // Step 1: user is on /app/workspace and clicks History -> activePage updates to 'history'
  const s1 = resolveRouteSyncAction({
    pathname: '/app/workspace',
    activePage: 'history',
    lastPath: '/app/workspace',
    lastPage: 'workspace',
    pendingPath: null,
  });
  assert.equal(s1.action, 'navigate');
  if (s1.action === 'navigate') assert.equal(s1.path, '/app/history');
  assert.equal(s1.nextPendingPath, '/app/history');

  // Step 2: effect re-runs before Router commits /app/history (e.g. StrictMode / hydration / dep change)
  const s2 = resolveRouteSyncAction({
    pathname: '/app/workspace',
    activePage: 'history',
    lastPath: s1.nextLastPath,
    lastPage: s1.nextLastPage,
    pendingPath: s1.nextPendingPath,
  });
  assert.equal(s2.action, 'none');
  assert.equal(s2.nextPendingPath, '/app/history');

  // Step 3: Router commits /app/history -> clears pendingPath cleanly
  const s3 = resolveRouteSyncAction({
    pathname: '/app/history',
    activePage: 'history',
    lastPath: s2.nextLastPath,
    lastPage: s2.nextLastPage,
    pendingPath: s2.nextPendingPath,
  });
  assert.equal(s3.action, 'none');
  assert.equal(s3.nextPendingPath, null);

  // Step 4: Browser Back to /app/workspace syncs activePage to workspace
  const s4 = resolveRouteSyncAction({
    pathname: '/app/workspace',
    activePage: 'history',
    lastPath: s3.nextLastPath,
    lastPage: s3.nextLastPage,
    pendingPath: s3.nextPendingPath,
  });
  assert.equal(s4.action, 'set_page');
  if (s4.action === 'set_page') assert.equal(s4.page, 'workspace');

  // Step 5: Browser Forward back to /app/history syncs activePage to history
  const s5 = resolveRouteSyncAction({
    pathname: '/app/history',
    activePage: 'workspace',
    lastPath: s4.nextLastPath,
    lastPage: 'workspace',
    pendingPath: null,
  });
  assert.equal(s5.action, 'set_page');
  if (s5.action === 'set_page') assert.equal(s5.page, 'history');

  // Step 6: Refresh directly on /app/history preserves History even if provider resets state to dashboard
  const s6 = resolveRouteSyncAction({
    pathname: '/app/history',
    activePage: 'dashboard',
    lastPath: '/app/history',
    lastPage: 'dashboard',
    pendingPath: null,
  });
  assert.equal(s6.action, 'set_page');
  if (s6.action === 'set_page') assert.equal(s6.page, 'history');
});

test('Protected public Landing, Auth, LaunchSequence, and Home Hero section remain untouched visually', () => {
  const dashboardTsx = readRepoFile('src/features/dashboard/Dashboard.tsx');
  assert.ok(dashboardTsx.includes('aria-labelledby="dashboard-search-title"'));
  assert.ok(dashboardTsx.includes('<ResearchKnowledgeCore'));
  assert.ok(dashboardTsx.includes('hero_academic_bg.jpg'));

  for (const protectedRelPath of [
    'src/features/auth/LandingView.tsx',
    'src/features/auth/AuthPage.tsx',
    'src/features/auth/LaunchSequence.tsx',
  ]) {
    const src = readRepoFile(protectedRelPath);
    assert.equal(
      src.includes('rg-glass'),
      false,
      `Protected public/auth file ${protectedRelPath} should not be redesigned with .rg-glass`,
    );
  }
});
