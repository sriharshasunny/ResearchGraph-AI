import React, { useCallback, useEffect, useRef, useState } from 'react';
import { motion, useReducedMotion } from 'framer-motion';
import { useApp } from '../context/AppContext';
import { useAuth } from '../context/AuthContext';
import {
  Activity,
  BookOpen,
  Bookmark,
  ChevronRight,
  Clock3,
  FolderKanban,
  GitCompare,
  Home,
  MessageSquare,
  Network,
  Search,
  UserRound,
} from 'lucide-react';
import type { PageType } from '../types';
import { ProfileModal } from './ProfileModal';

type NavItem = {
  id: PageType;
  label: string;
  shortLabel: string;
  description: string;
  icon: React.ComponentType<{ className?: string }>;
  /** Restrained icon color applied on active & hover */
  iconActive: string;
  iconHover: string;
  /** Subtle colored glass halo strictly on the active indicator */
  activeIndicator: string;
  activeText: string;
};

const NAV_GROUPS: ReadonlyArray<{ label: string; items: ReadonlyArray<NavItem> }> = [
  {
    label: 'Library',
    items: [
      {
        id: 'dashboard',
        label: 'Home',
        shortLabel: 'Home',
        description: 'Overview & recent papers',
        icon: Home,
        iconActive: 'text-[#0A84FF] dark:text-[#60A5FA]',
        iconHover: 'group-hover:text-[#0A84FF] dark:group-hover:text-[#60A5FA]',
        activeIndicator:
          'bg-sky-500/10 ring-1 ring-inset ring-sky-500/25 shadow-[0_4px_14px_-4px_rgba(14,165,233,0.35)] dark:bg-sky-400/15 dark:ring-sky-400/30',
        activeText: 'text-slate-950 dark:text-white',
      },
      {
        id: 'workspace',
        label: 'Space',
        shortLabel: 'Space',
        description: 'Projects, PDFs & folders',
        icon: FolderKanban,
        iconActive: 'text-[#5E5CE6] dark:text-[#818CF8]',
        iconHover: 'group-hover:text-[#5E5CE6] dark:group-hover:text-[#818CF8]',
        activeIndicator:
          'bg-indigo-500/10 ring-1 ring-inset ring-indigo-500/25 shadow-[0_4px_14px_-4px_rgba(99,102,241,0.35)] dark:bg-indigo-400/15 dark:ring-indigo-400/30',
        activeText: 'text-slate-950 dark:text-white',
      },
      {
        id: 'search',
        label: 'Search',
        shortLabel: 'Search',
        description: 'Discover academic papers',
        icon: Search,
        iconActive: 'text-[#0284C7] dark:text-[#38BDF8]',
        iconHover: 'group-hover:text-[#0284C7] dark:group-hover:text-[#38BDF8]',
        activeIndicator:
          'bg-cyan-500/10 ring-1 ring-inset ring-cyan-500/25 shadow-[0_4px_14px_-4px_rgba(6,182,212,0.35)] dark:bg-cyan-400/15 dark:ring-cyan-400/30',
        activeText: 'text-slate-950 dark:text-white',
      },
      {
        id: 'saved',
        label: 'Saved',
        shortLabel: 'Saved',
        description: 'Bookmarked collection',
        icon: Bookmark,
        iconActive: 'text-[#D97706] dark:text-[#FBBF24]',
        iconHover: 'group-hover:text-[#D97706] dark:group-hover:text-[#FBBF24]',
        activeIndicator:
          'bg-amber-500/10 ring-1 ring-inset ring-amber-500/30 shadow-[0_4px_14px_-4px_rgba(245,158,11,0.3)] dark:bg-amber-400/15 dark:ring-amber-400/30',
        activeText: 'text-slate-950 dark:text-white',
      },
      {
        id: 'history',
        label: 'History',
        shortLabel: 'History',
        description: 'Research activity log',
        icon: Clock3,
        iconActive: 'text-slate-700 dark:text-slate-200',
        iconHover: 'group-hover:text-slate-800 dark:group-hover:text-slate-100',
        activeIndicator:
          'bg-slate-500/10 ring-1 ring-inset ring-slate-400/30 shadow-[0_4px_14px_-4px_rgba(71,85,105,0.25)] dark:bg-white/10 dark:ring-white/20',
        activeText: 'text-slate-950 dark:text-white',
      },
    ],
  },
  {
    label: 'Intelligence',
    items: [
      {
        id: 'chat',
        label: 'Chat',
        shortLabel: 'Chat',
        description: 'Cited RAG assistant',
        icon: MessageSquare,
        iconActive: 'text-[#9333EA] dark:text-[#C084FC]',
        iconHover: 'group-hover:text-[#9333EA] dark:group-hover:text-[#C084FC]',
        activeIndicator:
          'bg-purple-500/10 ring-1 ring-inset ring-purple-500/25 shadow-[0_4px_14px_-4px_rgba(147,51,234,0.35)] dark:bg-purple-400/15 dark:ring-purple-400/30',
        activeText: 'text-slate-950 dark:text-white',
      },
      {
        id: 'graph',
        label: 'Graph',
        shortLabel: 'Graph',
        description: 'Knowledge graph map',
        icon: Network,
        iconActive: 'text-[#059669] dark:text-[#34D399]',
        iconHover: 'group-hover:text-[#059669] dark:group-hover:text-[#34D399]',
        activeIndicator:
          'bg-emerald-500/10 ring-1 ring-inset ring-emerald-500/25 shadow-[0_4px_14px_-4px_rgba(16,185,129,0.35)] dark:bg-emerald-400/15 dark:ring-emerald-400/30',
        activeText: 'text-slate-950 dark:text-white',
      },
      {
        id: 'compare',
        label: 'Compare',
        shortLabel: 'Compare',
        description: 'Side-by-side matrix',
        icon: GitCompare,
        iconActive: 'text-[#E11D48] dark:text-[#FB7185]',
        iconHover: 'group-hover:text-[#E11D48] dark:group-hover:text-[#FB7185]',
        activeIndicator:
          'bg-rose-500/10 ring-1 ring-inset ring-rose-500/25 shadow-[0_4px_14px_-4px_rgba(244,63,94,0.32)] dark:bg-rose-400/15 dark:ring-rose-400/30',
        activeText: 'text-slate-950 dark:text-white',
      },
      {
        id: 'literature',
        label: 'Review',
        shortLabel: 'Review',
        description: 'Synthesis & exports',
        icon: BookOpen,
        iconActive: 'text-[#0D9488] dark:text-[#2DD4BF]',
        iconHover: 'group-hover:text-[#0D9488] dark:group-hover:text-[#2DD4BF]',
        activeIndicator:
          'bg-teal-500/10 ring-1 ring-inset ring-teal-500/25 shadow-[0_4px_14px_-4px_rgba(20,184,166,0.32)] dark:bg-teal-400/15 dark:ring-teal-400/30',
        activeText: 'text-slate-950 dark:text-white',
      },
      {
        id: 'gaps',
        label: 'Gaps',
        shortLabel: 'Gaps',
        description: 'Open research directions',
        icon: Activity,
        iconActive: 'text-[#EA580C] dark:text-[#FB923C]',
        iconHover: 'group-hover:text-[#EA580C] dark:group-hover:text-[#FB923C]',
        activeIndicator:
          'bg-orange-500/10 ring-1 ring-inset ring-orange-500/25 shadow-[0_4px_14px_-4px_rgba(249,115,22,0.32)] dark:bg-orange-400/15 dark:ring-orange-400/30',
        activeText: 'text-slate-950 dark:text-white',
      },
    ],
  },
];

const SPRING = { type: 'spring', stiffness: 440, damping: 32, mass: 0.72 } as const;

export const Sidebar: React.FC = () => {
  const { activePage, setActivePage, isSidebarOpen, toggleSidebar, workspaces, activeWorkspace } = useApp();
  const { user } = useAuth();
  const [isProfileOpen, setIsProfileOpen] = useState(false);
  const [hoveredTip, setHoveredTip] = useState<{ label: string; top: number; left: number } | null>(null);
  const reduceMotion = useReducedMotion();
  const wasOpenRef = useRef(false);
  const railRef = useRef<HTMLElement>(null);

  const showRailTip = useCallback(
    (el: HTMLElement, label: string) => {
      if (isSidebarOpen) return;
      const rect = el.getBoundingClientRect();
      const railRight = railRef.current?.getBoundingClientRect().right ?? rect.right + 8;
      setHoveredTip({
        label,
        top: rect.top + rect.height / 2,
        left: railRight + 10,
      });
    },
    [isSidebarOpen],
  );

  const hideRailTip = useCallback(() => {
    setHoveredTip(null);
  }, []);

  const userEmail = user?.email || '';
  const displayName =
    (typeof user?.user_metadata?.full_name === 'string' && user.user_metadata.full_name.trim()) ||
    userEmail.split('@')[0] ||
    'Researcher';
  const initials =
    displayName
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((part: string) => part[0]?.toUpperCase() || '')
      .join('') || 'RG';

  const restoreToggleFocus = useCallback(() => {
    if (typeof document === 'undefined') return;
    const toggleBtn = document.getElementById('sidebar-toggle-button');
    if (toggleBtn instanceof HTMLElement) toggleBtn.focus();
  }, []);

  const closeSidebar = useCallback(() => {
    if (isSidebarOpen) toggleSidebar();
  }, [isSidebarOpen, toggleSidebar]);

  const handleNavClick = useCallback(
    (id: PageType) => {
      setActivePage(id);
      if (isSidebarOpen) toggleSidebar();
    },
    [isSidebarOpen, setActivePage, toggleSidebar],
  );

  const isRouteActive = (id: PageType) =>
    activePage === id ||
    (id === 'workspace' && activePage === 'papers') ||
    (id === 'search' && activePage === 'details');

  useEffect(() => {
    if (wasOpenRef.current && !isSidebarOpen) restoreToggleFocus();
    wasOpenRef.current = isSidebarOpen;
  }, [isSidebarOpen, restoreToggleFocus]);

  useEffect(() => {
    if (!hoveredTip) return;
    const clear = () => setHoveredTip(null);
    window.addEventListener('resize', clear);
    window.addEventListener('scroll', clear, true);
    return () => {
      window.removeEventListener('resize', clear);
      window.removeEventListener('scroll', clear, true);
    };
  }, [hoveredTip]);

  useEffect(() => {
    if (!isSidebarOpen) return;
    const nav = document.querySelector('#primary-sidebar-drawer nav');
    const target = nav?.querySelector<HTMLButtonElement>('[aria-current="page"]') ?? nav?.querySelector('button');
    target?.focus({ preventScroll: true });
  }, [isSidebarOpen]);

  useEffect(() => {
    if (!isSidebarOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') closeSidebar();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isSidebarOpen, closeSidebar]);

  useEffect(() => {
    if (!isSidebarOpen || typeof window === 'undefined' || typeof document === 'undefined') return;
    if (window.innerWidth >= 768) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = prevOverflow;
    };
  }, [isSidebarOpen]);

  return (
    <>
      {/* Dim frosted backdrop behind the floating drawer */}
      <div
        aria-hidden="true"
        onClick={closeSidebar}
        className={`fixed inset-x-0 bottom-0 top-[64px] z-40 bg-slate-950/20 backdrop-blur-[3px] transition-opacity duration-200 motion-reduce:transition-none dark:bg-slate-950/60 ${
          isSidebarOpen ? 'pointer-events-auto opacity-100' : 'pointer-events-none opacity-0'
        }`}
      />

      {/* Desktop floating dock rail — calm, minimal, architectural */}
      <div className="relative z-30 hidden w-[72px] shrink-0 p-2 md:flex md:flex-col">
        <aside
          ref={railRef}
          aria-label="Collapsed navigation rail"
          inert={isSidebarOpen}
          className="flex h-full w-full flex-col items-center rounded-[22px] border border-white/80 bg-white/75 py-2.5 shadow-[0_12px_32px_-16px_rgba(15,23,42,0.18),inset_0_1px_0_rgba(255,255,255,0.95)] ring-1 ring-slate-200/70 backdrop-blur-2xl dark:border-white/10 dark:bg-[#0d1528]/80 dark:shadow-[0_16px_40px_-16px_rgba(0,0,0,0.75)] dark:ring-white/5"
        >
          <nav
            aria-label="Compact primary navigation"
            onScroll={hideRailTip}
            onMouseLeave={hideRailTip}
            className="scrollbar-thin flex w-full flex-1 flex-col items-center overflow-y-auto overflow-x-hidden px-1.5"
          >
            <div className="flex min-h-full w-full flex-1 flex-col justify-between gap-2 py-0.5">
              {NAV_GROUPS.map((group, groupIndex) => (
                <div
                  key={group.label}
                  className={`flex flex-1 flex-col items-center justify-evenly gap-1 ${
                    groupIndex > 0 ? 'border-t border-slate-200/70 pt-2 dark:border-white/10' : ''
                  }`}
                >
                  {group.items.map(item => {
                    const Icon = item.icon;
                    const active = isRouteActive(item.id);
                    return (
                      <motion.button
                        key={item.id}
                        type="button"
                        onClick={() => {
                          hideRailTip();
                          handleNavClick(item.id);
                        }}
                        onMouseEnter={e => showRailTip(e.currentTarget, item.shortLabel)}
                        onMouseLeave={hideRailTip}
                        onFocus={e => showRailTip(e.currentTarget, item.shortLabel)}
                        onBlur={hideRailTip}
                        whileTap={reduceMotion ? undefined : { scale: 0.9 }}
                        transition={reduceMotion ? { duration: 0 } : SPRING}
                        aria-label={item.label}
                        aria-current={active ? 'page' : undefined}
                        className="group relative flex h-10 w-10 shrink-0 items-center justify-center rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/40"
                      >
                        {active && (
                          <motion.span
                            layoutId="dock-active-glass"
                            transition={reduceMotion ? { duration: 0 } : SPRING}
                            aria-hidden="true"
                            className={`pointer-events-none absolute inset-0 rounded-xl backdrop-blur-md ${item.activeIndicator}`}
                          />
                        )}
                        {!active && (
                          <span
                            aria-hidden="true"
                            className="pointer-events-none absolute inset-0 rounded-xl transition-colors duration-150 group-hover:bg-slate-900/5 dark:group-hover:bg-white/10"
                          />
                        )}
                        <Icon
                          className={`relative size-[19px] transition-[color,transform] duration-150 group-hover:scale-105 ${
                            active
                              ? `${item.iconActive} stroke-[2.2]`
                              : `text-slate-500 stroke-[1.85] dark:text-slate-400 ${item.iconHover}`
                          }`}
                        />
                      </motion.button>
                    );
                  })}
                </div>
              ))}
            </div>
          </nav>

          {/* Compact footer profile anchor */}
          <div className="mt-2 w-full shrink-0 border-t border-slate-200/70 px-1.5 pt-2.5 dark:border-white/10">
            <motion.button
              type="button"
              onClick={() => {
                hideRailTip();
                setIsProfileOpen(true);
              }}
              onMouseEnter={e => showRailTip(e.currentTarget, 'Profile')}
              onMouseLeave={hideRailTip}
              onFocus={e => showRailTip(e.currentTarget, 'Profile')}
              onBlur={hideRailTip}
              whileTap={reduceMotion ? undefined : { scale: 0.9 }}
              transition={reduceMotion ? { duration: 0 } : SPRING}
              aria-label="Account profile"
              className="group relative mx-auto flex h-9 w-9 items-center justify-center rounded-full bg-gradient-to-br from-[#0A84FF] via-[#5E5CE6] to-[#AF52DE] text-[10.5px] font-bold tracking-tight text-white shadow-[0_4px_12px_-3px_rgba(94,92,230,0.5)] ring-2 ring-white/90 transition-transform duration-150 hover:scale-105 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 dark:ring-[#0d1528]"
            >
              {initials}
            </motion.button>
          </div>
        </aside>
      </div>

      {/* Unclipped fixed floating tooltip for collapsed dock rail */}
      {hoveredTip && !isSidebarOpen && (
        <div
          role="tooltip"
          style={{ top: hoveredTip.top, left: hoveredTip.left }}
          className="pointer-events-none fixed z-50 hidden -translate-y-1/2 whitespace-nowrap rounded-lg border border-slate-200/90 bg-white/95 px-2.5 py-1 text-[11px] font-semibold text-slate-900 shadow-[0_10px_28px_-10px_rgba(15,23,42,0.28)] backdrop-blur-xl md:block dark:border-white/15 dark:bg-[#0f1b33]/95 dark:text-white dark:shadow-[0_14px_32px_-10px_rgba(0,0,0,0.8)]"
        >
          {hoveredTip.label}
        </div>
      )}

      {/* Expandable floating frosted sheet drawer */}
      <aside
        id="primary-sidebar-drawer"
        aria-label="Primary navigation drawer"
        aria-hidden={!isSidebarOpen}
        inert={!isSidebarOpen}
        className={`fixed bottom-2 left-2 top-[72px] z-50 flex w-[calc(100vw-16px)] max-w-[292px] flex-col overflow-hidden rounded-[24px] border border-white/80 bg-white/95 shadow-[0_28px_70px_-20px_rgba(15,23,42,0.3)] ring-1 ring-slate-200/75 backdrop-blur-2xl transition-[transform,opacity] motion-reduce:transition-none dark:border-white/10 dark:bg-[#0b1325]/95 dark:shadow-[0_28px_72px_-16px_rgba(0,0,0,0.85)] dark:ring-white/5 ${
          isSidebarOpen
            ? 'translate-x-0 opacity-100 duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]'
            : 'pointer-events-none -translate-x-[calc(100%+16px)] opacity-0 duration-200 ease-[cubic-bezier(0.4,0,0.6,1)]'
        }`}
      >
        {/* Drawer workspace summary header */}
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-slate-200/75 px-4 py-3 dark:border-white/10">
          <div className="min-w-0">
            <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-400 dark:text-slate-500">
              Active Space
            </p>
            <p className="mt-0.5 truncate text-[13px] font-bold tracking-tight text-slate-900 dark:text-white">
              {activeWorkspace.name}
            </p>
          </div>
          <span className="shrink-0 rounded-full bg-indigo-500/10 px-2 py-0.5 text-[10px] font-bold tabular-nums text-indigo-700 ring-1 ring-inset ring-indigo-500/20 dark:bg-indigo-400/15 dark:text-indigo-300 dark:ring-indigo-400/25">
            {workspaces.length} {workspaces.length === 1 ? 'space' : 'spaces'}
          </span>
        </div>

        {/* Navigation groups filling vertical height cleanly */}
        <nav aria-label="Primary navigation" className="scrollbar-thin flex flex-1 flex-col overflow-y-auto overflow-x-hidden px-3 py-3">
          <div className="flex min-h-full flex-1 flex-col justify-between gap-3">
            {NAV_GROUPS.map((group, groupIndex) => (
              <div
                key={group.label}
                className={`flex flex-1 flex-col justify-evenly gap-0.5 ${
                  groupIndex > 0 ? 'border-t border-slate-200/70 pt-3 dark:border-white/10' : ''
                }`}
              >
                <p className="shrink-0 px-3 pb-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-400 dark:text-slate-500">
                  {group.label}
                </p>
                {group.items.map(item => {
                  const Icon = item.icon;
                  const active = isRouteActive(item.id);
                  return (
                    <motion.button
                      key={item.id}
                      type="button"
                      onClick={() => handleNavClick(item.id)}
                      whileTap={reduceMotion ? undefined : { scale: 0.98 }}
                      transition={reduceMotion ? { duration: 0 } : SPRING}
                      aria-label={item.label}
                      aria-current={active ? 'page' : undefined}
                      className="group relative flex h-[44px] w-full shrink-0 items-center gap-3 rounded-xl px-3 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/40"
                    >
                      {active && (
                        <motion.span
                          layoutId="drawer-active-glass"
                          transition={reduceMotion ? { duration: 0 } : SPRING}
                          aria-hidden="true"
                          className={`pointer-events-none absolute inset-0 rounded-xl backdrop-blur-md ${item.activeIndicator}`}
                        />
                      )}
                      {!active && (
                        <span
                          aria-hidden="true"
                          className="pointer-events-none absolute inset-0 rounded-xl transition-colors duration-150 group-hover:bg-slate-900/5 dark:group-hover:bg-white/[0.06]"
                        />
                      )}
                      <Icon
                        className={`relative size-[18px] shrink-0 transition-colors duration-150 ${
                          active
                            ? `${item.iconActive} stroke-[2.2]`
                            : `text-slate-500 stroke-[1.85] dark:text-slate-400 ${item.iconHover}`
                        }`}
                      />
                      <div className="relative min-w-0 flex-1">
                        <span
                          className={`block truncate text-[13px] font-semibold leading-tight ${
                            active ? item.activeText : 'text-slate-700 group-hover:text-slate-950 dark:text-slate-200 dark:group-hover:text-white'
                          }`}
                        >
                          {item.label}
                        </span>
                        <span className="block truncate text-[10.5px] leading-tight text-slate-400 dark:text-slate-500">
                          {item.description}
                        </span>
                      </div>
                      <ChevronRight
                        className={`relative h-3.5 w-3.5 shrink-0 transition-all duration-150 ${
                          active
                            ? `${item.iconActive} opacity-90`
                            : 'text-slate-300 opacity-0 group-hover:translate-x-0.5 group-hover:text-slate-400 group-hover:opacity-100 dark:text-slate-600'
                        }`}
                      />
                    </motion.button>
                  );
                })}
              </div>
            ))}
          </div>
        </nav>

        {/* Drawer account footer */}
        <div className="shrink-0 border-t border-slate-200/75 p-3 dark:border-white/10">
          <button
            type="button"
            onClick={() => {
              setIsProfileOpen(true);
              closeSidebar();
            }}
            aria-label="Account profile"
            className="group flex w-full items-center gap-3 rounded-2xl border border-slate-200/75 bg-slate-50/80 px-3 py-2.5 text-left transition-[background-color,border-color] duration-150 hover:border-indigo-200 hover:bg-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:border-white/10 dark:bg-white/[0.04] dark:hover:border-indigo-400/30 dark:hover:bg-white/10"
          >
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-[#0A84FF] via-[#5E5CE6] to-[#AF52DE] text-[11px] font-bold text-white shadow-[0_3px_10px_-2px_rgba(94,92,230,0.45)]">
              {initials}
            </span>
            <div className="min-w-0 flex-1">
              <p className="truncate text-[12.5px] font-bold text-slate-900 dark:text-white">{displayName}</p>
              <p className="truncate text-[10.5px] text-slate-500 dark:text-slate-400">
                {userEmail || 'Profile & preferences'}
              </p>
            </div>
            <UserRound className="h-4 w-4 shrink-0 text-slate-400 transition-colors group-hover:text-indigo-600 dark:group-hover:text-indigo-400" />
          </button>
        </div>
      </aside>

      <ProfileModal isOpen={isProfileOpen} onClose={() => setIsProfileOpen(false)} />
    </>
  );
};
