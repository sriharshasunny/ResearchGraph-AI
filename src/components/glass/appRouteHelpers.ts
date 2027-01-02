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

export interface RouteSyncInput {
  pathname: string;
  activePage: PageType;
  lastPath: string;
  lastPage: PageType;
  pendingPath: string | null;
}

export type RouteSyncResult =
  | { action: 'none'; nextLastPath: string; nextLastPage: PageType; nextPendingPath: string | null }
  | { action: 'set_page'; page: PageType; nextLastPath: string; nextLastPage: PageType; nextPendingPath: string | null }
  | { action: 'navigate'; path: string; nextLastPath: string; nextLastPage: PageType; nextPendingPath: string | null };

/**
 * Deterministic bidirectional sync between /app/:page URL and AppContext activePage.
 * Prevents a stale URL from overwriting an in-flight setActivePage() navigation
 * (e.g. clicking History while on /app/workspace before Router commits /app/history).
 */
export function resolveRouteSyncAction(input: RouteSyncInput): RouteSyncResult {
  const { pathname, activePage, lastPath, lastPage, pendingPath } = input;
  const urlChanged = pathname !== lastPath;
  const stateChanged = activePage !== lastPage;
  const urlPage = parseAppPageFromPath(pathname);

  // If a state-initiated navigation reached its destination, clear pending guard.
  if (pendingPath && pathname === pendingPath) {
    if (urlPage !== activePage) {
      return {
        action: 'set_page',
        page: urlPage,
        nextLastPath: pathname,
        nextLastPage: urlPage,
        nextPendingPath: null,
      };
    }
    return {
      action: 'none',
      nextLastPath: pathname,
      nextLastPage: activePage,
      nextPendingPath: null,
    };
  }

  // While a state-initiated navigation is still pending, only break out if the user
  // triggered a new URL change (e.g. browser back/forward) or a new state change.
  if (pendingPath && pathname !== pendingPath) {
    if (stateChanged) {
      const expectedPath = buildAppPathForPage(activePage);
      if (pathname === expectedPath) {
        return {
          action: 'none',
          nextLastPath: pathname,
          nextLastPage: activePage,
          nextPendingPath: null,
        };
      }
      return {
        action: 'navigate',
        path: expectedPath,
        nextLastPath: pathname,
        nextLastPage: activePage,
        nextPendingPath: expectedPath,
      };
    }
    if (urlChanged) {
      return {
        action: urlPage !== activePage ? 'set_page' : 'none',
        page: urlPage,
        nextLastPath: pathname,
        nextLastPage: urlPage,
        nextPendingPath: null,
      } as RouteSyncResult;
    }
    // Stale pathname while pendingPath has not committed yet: never revert activePage.
    return {
      action: 'none',
      nextLastPath: pathname,
      nextLastPage: activePage,
      nextPendingPath: pendingPath,
    };
  }

  if (urlChanged) {
    if (urlPage !== activePage) {
      return {
        action: 'set_page',
        page: urlPage,
        nextLastPath: pathname,
        nextLastPage: urlPage,
        nextPendingPath: null,
      };
    }
    return {
      action: 'none',
      nextLastPath: pathname,
      nextLastPage: activePage,
      nextPendingPath: null,
    };
  }

  if (stateChanged) {
    const expectedPath = buildAppPathForPage(activePage);
    if (pathname !== expectedPath) {
      return {
        action: 'navigate',
        path: expectedPath,
        nextLastPath: pathname,
        nextLastPage: activePage,
        nextPendingPath: expectedPath,
      };
    }
    return {
      action: 'none',
      nextLastPath: pathname,
      nextLastPage: activePage,
      nextPendingPath: null,
    };
  }

  // No pending navigation and neither changed: recover deep links after provider hydration.
  if (urlPage !== activePage) {
    return {
      action: 'set_page',
      page: urlPage,
      nextLastPath: pathname,
      nextLastPage: urlPage,
      nextPendingPath: null,
    };
  }

  return {
    action: 'none',
    nextLastPath: pathname,
    nextLastPage: activePage,
    nextPendingPath: null,
  };
}
