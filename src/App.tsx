import React, { Suspense, lazy, useEffect, useRef, useState } from 'react';
import { Routes, Route, Navigate, useLocation, useNavigate, useNavigationType } from 'react-router-dom';
import { AnimatePresence, MotionConfig, motion } from 'framer-motion';
import { useApp } from './context/AppContext';
import { useAuth } from './context/AuthContext';
import { FeedbackViewport } from './context/FeedbackContext';
import { ProtectedRoute } from './components/ProtectedRoute';
import { Navbar } from './components/Navbar';
import { Sidebar } from './components/Sidebar';
import { executeLogout } from './features/auth/routeGuard';
import { buildAppPathForPage, parseAppPageFromPath } from './components/glass/appRouteHelpers';

const Dashboard = lazy(() => import('./features/dashboard/Dashboard').then((m) => ({ default: m.Dashboard })));
const ChatPage = lazy(() => import('./features/chat/ChatPage').then((m) => ({ default: m.ChatPage })));
const KnowledgeGraphPage = lazy(() =>
  import('./features/graph/KnowledgeGraphPage').then((m) => ({ default: m.KnowledgeGraphPage }))
);
const LaunchSequence = lazy(() =>
  import('./features/auth/LaunchSequence').then((m) => ({ default: m.LaunchSequence }))
);
const AuthPage = lazy(() => import('./features/auth/AuthPage').then((m) => ({ default: m.AuthPage })));
const SearchPage = lazy(() => import('./features/search/SearchPage').then((m) => ({ default: m.SearchPage })));
const PaperDetailsPage = lazy(() =>
  import('./features/details/PaperDetailsPage').then((m) => ({ default: m.PaperDetailsPage }))
);
const SavedPage = lazy(() => import('./features/saved/SavedPage').then((m) => ({ default: m.SavedPage })));
const ComparePage = lazy(() => import('./features/compare/ComparePage').then((m) => ({ default: m.ComparePage })));
const LiteratureReviewPage = lazy(() =>
  import('./features/literature/LiteratureReviewPage').then((m) => ({ default: m.LiteratureReviewPage }))
);
const ResearchGapsPage = lazy(() =>
  import('./features/gaps/ResearchGapsPage').then((m) => ({ default: m.ResearchGapsPage }))
);
const HistoryPage = lazy(() => import('./features/history/HistoryPage').then((m) => ({ default: m.HistoryPage })));
const WorkspacesPage = lazy(() =>
  import('./features/workspace/WorkspacesPage').then((m) => ({ default: m.WorkspacesPage }))
);

const RouteLoadingFallback: React.FC = () => (
  <div className="flex h-full min-h-[280px] w-full items-center justify-center p-8">
    <div className="rg-glass flex items-center gap-3 rounded-2xl px-5 py-3 text-xs font-semibold text-slate-600 dark:text-slate-300">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-blue-500/30 border-t-blue-600 dark:border-t-sky-400" />
      <span>Loading ResearchGraph module...</span>
    </div>
  </div>
);

const MainAppLayout = () => {
  const {
    activePage,
    setActivePage,
    setSelectedPaperId,
    setActiveWorkspaceId,
    resetPrivateState,
    workspaceVersion,
  } = useApp();
  const { user, signOut } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const navigationType = useNavigationType();
  const mainScrollRef = useRef<HTMLElement | null>(null);
  const lastPathRef = useRef(location.pathname);
  const lastPageRef = useRef(activePage);
  const scrollByPageRef = useRef<Record<string, number>>({});
  const isRestoringScrollRef = useRef(false);
  const [isLoggingOut, setIsLoggingOut] = useState(false);
  const [logoutError, setLogoutError] = useState<string | null>(null);

  // Sync deep-link query params (?paper=... or ?workspace=...) on initial load or query updates
  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const paperParam = params.get('paper');
    const wsParam = params.get('workspace');
    if (paperParam && paperParam.trim()) {
      setSelectedPaperId(paperParam.trim());
    }
    if (wsParam && wsParam.trim()) {
      setActiveWorkspaceId(wsParam.trim());
    }
  }, [location.search, setActiveWorkspaceId, setSelectedPaperId]);

  // Bidirectional sync between /app/:page URL (browser back/forward/refresh) and AppContext activePage
  useEffect(() => {
    const urlChanged = location.pathname !== lastPathRef.current;
    const stateChanged = activePage !== lastPageRef.current;
    lastPathRef.current = location.pathname;
    lastPageRef.current = activePage;

    if (urlChanged) {
      const targetPage = parseAppPageFromPath(location.pathname);
      if (targetPage !== activePage) {
        setActivePage(targetPage);
      }
      return;
    }

    if (stateChanged) {
      const expectedPath = buildAppPathForPage(activePage);
      if (location.pathname !== expectedPath) {
        navigate(expectedPath);
      }
      return;
    }

    // Ensure direct deep links (/app/workspace, /app/details?paper=...) survive parent AppProvider hydration resets
    const urlPage = parseAppPageFromPath(location.pathname);
    if (urlPage !== activePage) {
      setActivePage(urlPage);
    }
  }, [activePage, location.pathname, navigate, setActivePage, user?.id, workspaceVersion]);

  // Honor direct /app/<subpath> visits on initial mount
  useEffect(() => {
    const initialPage = parseAppPageFromPath(window.location.pathname);
    if (initialPage !== 'dashboard' && initialPage !== activePage) {
      setActivePage(initialPage);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Route-aware scroll handling: preserve per-route position on browser Back/Forward (POP), reset on forward page switch
  useEffect(() => {
    const scroller = mainScrollRef.current;
    if (!scroller) return;
    const urlPage = parseAppPageFromPath(location.pathname);
    if (urlPage !== activePage) return;

    let restoreTimer: number | undefined;
    let rafId = 0;

    if (navigationType === 'POP') {
      const savedTop = scrollByPageRef.current[activePage] ?? 0;
      isRestoringScrollRef.current = true;
      scroller.scrollTop = savedTop;
      rafId = window.requestAnimationFrame(() => {
        scroller.scrollTop = savedTop;
      });
      // Re-apply after motion entrance finishes so tall pages don't clamp before child height settles
      restoreTimer = window.setTimeout(() => {
        scroller.scrollTop = savedTop;
        isRestoringScrollRef.current = false;
      }, 190);
    } else {
      isRestoringScrollRef.current = false;
      scroller.scrollTop = 0;
    }

    const onScroll = () => {
      if (isRestoringScrollRef.current) return;
      scrollByPageRef.current[activePage] = scroller.scrollTop;
    };
    scroller.addEventListener('scroll', onScroll, { passive: true });
    return () => {
      if (rafId) window.cancelAnimationFrame(rafId);
      if (restoreTimer !== undefined) window.clearTimeout(restoreTimer);
      isRestoringScrollRef.current = false;
      scroller.removeEventListener('scroll', onScroll);
    };
  }, [activePage, location.pathname, navigationType]);

  const handleLogout = async () => {
    if (isLoggingOut) return;
    setIsLoggingOut(true);
    setLogoutError(null);
    const result = await executeLogout({
      signOut,
      resetPrivateState,
      navigateToAuth: () => navigate('/auth', { replace: true }),
    });
    if (!result.ok) {
      setLogoutError(result.error);
    }
    setIsLoggingOut(false);
  };

  const userWorkspaceKey = `${user?.id ?? 'guest'}-${workspaceVersion}`;

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.25, ease: [0.16, 1, 0.3, 1] }}
      className="rg-app-shell rg-app-backdrop relative flex h-screen w-full overflow-hidden font-sans text-slate-900 dark:text-slate-100 transition-colors duration-200"
    >
      <div className="relative z-10 flex h-full w-full min-w-0 flex-col">
        <Navbar onLogout={handleLogout} isLoggingOut={isLoggingOut} />
        {logoutError && (
          <div
            role="alert"
            className="flex items-center justify-between gap-3 border-b border-rose-500/30 bg-rose-500/15 px-4 py-2 text-xs font-medium text-rose-800 backdrop-blur-md dark:text-rose-200"
          >
            <span>Sign out failed: {logoutError}</span>
            <button
              type="button"
              onClick={() => setLogoutError(null)}
              className="rounded px-2 py-0.5 text-[11px] font-semibold hover:bg-rose-500/20"
            >
              Dismiss
            </button>
          </div>
        )}
        <div className="relative flex min-h-0 min-w-0 flex-1">
          <Sidebar />
          <main
            ref={mainScrollRef}
            className="relative z-0 min-w-0 flex-1 overflow-x-hidden overflow-y-auto"
          >
            <Suspense fallback={<RouteLoadingFallback />}>
              <motion.div
                key={activePage === 'papers' ? 'workspace' : activePage}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                className="min-h-full w-full"
              >
                {activePage === 'dashboard'  && <Dashboard />}
                {(activePage === 'workspace' || activePage === 'papers') && <WorkspacesPage />}
                {activePage === 'chat'       && <ChatPage />}
                {activePage === 'graph'      && <KnowledgeGraphPage />}
                {activePage === 'search'     && <SearchPage />}
                {activePage === 'details'    && <PaperDetailsPage />}
                {activePage === 'saved'      && <SavedPage />}
                {activePage === 'compare'    && <ComparePage />}
                {activePage === 'literature' && <LiteratureReviewPage key={userWorkspaceKey} />}
                {activePage === 'gaps'       && <ResearchGapsPage />}
                {activePage === 'history'    && <HistoryPage />}
              </motion.div>
            </Suspense>
          </main>
        </div>
      </div>
      <FeedbackViewport />
    </motion.div>
  );
};

export const App = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const { theme } = useApp();

  React.useEffect(() => {
    if (!location.pathname.startsWith('/app')) {
      document.documentElement.classList.add('dark');
    } else {
      if (theme === 'dark') {
        document.documentElement.classList.add('dark');
      } else {
        document.documentElement.classList.remove('dark');
      }
    }
  }, [location.pathname, theme]);

  return (
    <MotionConfig reducedMotion="user">
      <Suspense fallback={<RouteLoadingFallback />}>
        <AnimatePresence mode="wait">
          <Routes location={location} key={location.pathname.startsWith('/app') ? '/app' : location.pathname}>
            <Route
              path="/auth"
              element={
                <motion.div
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0, scale: 0.95 }}
                  transition={{ duration: 0.6, ease: [0.16, 1, 0.3, 1] }}
                  className="h-screen w-full"
                >
                  <AuthPage onAuthComplete={() => navigate('/launch')} />
                </motion.div>
              }
            />
            <Route
              path="/launch"
              element={
                <ProtectedRoute>
                  <LaunchSequence onComplete={() => navigate('/app')} />
                </ProtectedRoute>
              }
            />
            <Route
              path="/app/*"
              element={
                <ProtectedRoute>
                  <MainAppLayout />
                </ProtectedRoute>
              }
            />
            <Route path="/" element={<Navigate to="/auth" replace />} />
            <Route path="*" element={<Navigate to="/auth" replace />} />
          </Routes>
        </AnimatePresence>
      </Suspense>
    </MotionConfig>
  );
};
