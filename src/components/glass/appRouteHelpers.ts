import type { PageType } from '../../types';

export const APP_PAGE_ROUTES: readonly PageType[] = [
  'dashboard',
  'workspace',
  'search',
  'chat',
  'graph',
  'compare',
  'literature',
  'gaps',
  'saved',
  'history',
  'details',
  'papers',
];

const PAGE_SET = new Set<string>(APP_PAGE_ROUTES);

export function parseAppPageFromPath(pathname: string): PageType {
  const cleaned = pathname.replace(/\/+$/, '');
  if (cleaned === '/app' || cleaned === '') return 'dashboard';
  if (!cleaned.startsWith('/app/')) return 'dashboard';
  const seg = cleaned.slice('/app/'.length).split('/')[0]?.trim().toLowerCase() || '';
  if (seg === 'home' || seg === 'overview') return 'dashboard';
  return PAGE_SET.has(seg) ? (seg as PageType) : 'dashboard';
}

export function buildAppPathForPage(page: PageType): string {
  if (page === 'dashboard') return '/app';
  if (page === 'papers') return '/app/workspace';
  return `/app/${page}`;
}
