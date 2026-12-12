import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import {
  APP_PAGE_ROUTES,
  buildAppPathForPage,
  parseAppPageFromPath,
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
  assert.ok(appTsx.includes('MotionConfig reducedMotion="user"'));
  assert.ok(appTsx.includes('rg-app-shell rg-app-backdrop'));
  assert.ok(appTsx.includes('<ProtectedRoute>'));
  assert.ok(appTsx.includes('parseAppPageFromPath'));
  assert.ok(appTsx.includes('buildAppPathForPage'));
  assert.ok(appTsx.includes('lazy('));
  assert.ok(appTsx.includes('path="/auth"'));
  assert.ok(appTsx.includes('path="/launch"'));
  assert.ok(appTsx.includes('path="/app/*"'));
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
