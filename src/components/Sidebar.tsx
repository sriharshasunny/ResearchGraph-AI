import React, { useCallback, useEffect, useRef, useState } from 'react';
import { motion, useReducedMotion } from 'framer-motion';
import { useApp } from '../context/AppContext';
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

type NavTone = {
  /** iOS-style vivid gradient for the sculpted icon squircle */
  squircle: string;
  /** Ambient colored glow when active */
  glow: string;
  /** Active text accent color */
  text: string;
  /** Soft glass pill tint behind the active item */
  pill: string;
  /** Vertical edge accent gradient */
  bar: string;
};

const navGroups = [
  {
    group: 'Overview & Library',
    items: [
      {
        id: 'dashboard',
        label: 'Home',
        rail: 'Home',
        description: 'Dashboard & overview',
        icon: Home,
        tone: {
          squircle: 'from-[#38A1FF] via-[#0A84FF] to-[#0066CC]',
          glow: 'shadow-[inset_0_1px_0_rgba(255,255,255,0.45),0_8px_18px_-5px_rgba(10,132,255,0.6)]',
          text: 'text-[#0066CC] dark:text-[#64B5FF]',
          pill: 'bg-sky-500/10 ring-1 ring-inset ring-sky-500/20 dark:bg-sky-400/15 dark:ring-sky-400/25',
          bar: 'from-[#38A1FF] to-[#0066CC]',
        },
      },
      {
        id: 'workspace',
        label: 'Workspace',
        rail: 'Workspace',
        description: 'Projects, upload & chat',
        icon: FolderKanban,
        tone: {
          squircle: 'from-[#7D7AFF] via-[#5E5CE6] to-[#4338CA]',
          glow: 'shadow-[inset_0_1px_0_rgba(255,255,255,0.45),0_8px_18px_-5px_rgba(94,92,230,0.6)]',
          text: 'text-[#4F46E5] dark:text-[#A5B4FC]',
          pill: 'bg-indigo-500/10 ring-1 ring-inset ring-indigo-500/20 dark:bg-indigo-400/15 dark:ring-indigo-400/25',
          bar: 'from-[#7D7AFF] to-[#4338CA]',
        },
      },
      {
        id: 'search',
        label: 'Search',
        rail: 'Search',
        description: 'Find papers & authors',
        icon: Search,
        tone: {
          squircle: 'from-[#5AC8FA] via-[#32ADE6] to-[#0284C7]',
          glow: 'shadow-[inset_0_1px_0_rgba(255,255,255,0.45),0_8px_18px_-5px_rgba(14,165,233,0.6)]',
          text: 'text-[#0284C7] dark:text-[#7DD3FC]',
          pill: 'bg-cyan-500/10 ring-1 ring-inset ring-cyan-500/20 dark:bg-cyan-400/15 dark:ring-cyan-400/25',
          bar: 'from-[#5AC8FA] to-[#0284C7]',
        },
      },
      {
        id: 'saved',
        label: 'Saved',
        rail: 'Saved',
        description: 'Your saved papers',
        icon: Bookmark,
        tone: {
          squircle: 'from-[#FFB340] via-[#FF9F0A] to-[#EA580C]',
          glow: 'shadow-[inset_0_1px_0_rgba(255,255,255,0.45),0_8px_18px_-5px_rgba(245,158,11,0.6)]',
          text: 'text-[#D97706] dark:text-[#FCD34D]',
          pill: 'bg-amber-500/10 ring-1 ring-inset ring-amber-500/25 dark:bg-amber-400/15 dark:ring-amber-400/25',
          bar: 'from-[#FFB340] to-[#EA580C]',
        },
      },
      {
        id: 'history',
        label: 'History',
        rail: 'History',
        description: 'Recent activity',
        icon: Clock3,
        tone: {
          squircle: 'from-[#94A3B8] via-[#64748B] to-[#334155]',
          glow: 'shadow-[inset_0_1px_0_rgba(255,255,255,0.4),0_8px_18px_-5px_rgba(71,85,105,0.55)]',
          text: 'text-slate-700 dark:text-slate-200',
          pill: 'bg-slate-500/10 ring-1 ring-inset ring-slate-500/20 dark:bg-slate-400/15 dark:ring-slate-400/25',
          bar: 'from-[#94A3B8] to-[#475569]',
        },
      },
    ],
  },
  {
    group: 'Research Intelligence',
    items: [
      {
        id: 'chat',
        label: 'Chat',
        rail: 'Chat',
        description: 'Grounded RAG assistant',
        icon: MessageSquare,
        tone: {
          squircle: 'from-[#C084FC] via-[#AF52DE] to-[#7E22CE]',
          glow: 'shadow-[inset_0_1px_0_rgba(255,255,255,0.45),0_8px_18px_-5px_rgba(168,85,247,0.6)]',
          text: 'text-[#7E22CE] dark:text-[#D8B4FE]',
          pill: 'bg-purple-500/10 ring-1 ring-inset ring-purple-500/20 dark:bg-purple-400/15 dark:ring-purple-400/25',
          bar: 'from-[#C084FC] to-[#7E22CE]',
        },
      },
      {
        id: 'graph',
        label: 'Graph',
        rail: 'Graph',
        description: 'Neo4j knowledge explorer',
        icon: Network,
        tone: {
          squircle: 'from-[#34D399] via-[#30D158] to-[#059669]',
          glow: 'shadow-[inset_0_1px_0_rgba(255,255,255,0.45),0_8px_18px_-5px_rgba(16,185,129,0.6)]',
          text: 'text-[#059669] dark:text-[#6EE7B7]',
          pill: 'bg-emerald-500/10 ring-1 ring-inset ring-emerald-500/20 dark:bg-emerald-400/15 dark:ring-emerald-400/25',
          bar: 'from-[#34D399] to-[#059669]',
        },
      },
      {
        id: 'compare',
        label: 'Compare',
        rail: 'Compare',
        description: 'Compare methods & results',
        icon: GitCompare,
        tone: {
          squircle: 'from-[#FF6482] via-[#FF375F] to-[#DB2777]',
          glow: 'shadow-[inset_0_1px_0_rgba(255,255,255,0.45),0_8px_18px_-5px_rgba(244,63,94,0.6)]',
          text: 'text-[#E11D48] dark:text-[#FDA4AF]',
          pill: 'bg-rose-500/10 ring-1 ring-inset ring-rose-500/20 dark:bg-rose-400/15 dark:ring-rose-400/25',
          bar: 'from-[#FF6482] to-[#DB2777]',
        },
      },
      {
        id: 'literature',
        label: 'Review',
        rail: 'Review',
        description: 'Literature synthesis',
        icon: BookOpen,
        tone: {
          squircle: 'from-[#2DD4BF] via-[#00C7BE] to-[#0F766E]',
          glow: 'shadow-[inset_0_1px_0_rgba(255,255,255,0.45),0_8px_18px_-5px_rgba(20,184,166,0.6)]',
          text: 'text-[#0F766E] dark:text-[#5EEAD4]',
          pill: 'bg-teal-500/10 ring-1 ring-inset ring-teal-500/20 dark:bg-teal-400/15 dark:ring-teal-400/25',
          bar: 'from-[#2DD4BF] to-[#0F766E]',
        },
      },
      {
        id: 'gaps',
        label: 'Gaps',
        rail: 'Gaps',
        description: 'Candidate research gaps',
        icon: Activity,
        tone: {
          squircle: 'from-[#FB7185] via-[#FF453A] to-[#DC2626]',
          glow: 'shadow-[inset_0_1px_0_rgba(255,255,255,0.45),0_8px_18px_-5px_rgba(239,68,68,0.6)]',
          text: 'text-[#DC2626] dark:text-[#FCA5A5]',
          pill: 'bg-red-500/10 ring-1 ring-inset ring-red-500/20 dark:bg-red-400/15 dark:ring-red-400/25',
          bar: 'from-[#FB7185] to-[#DC2626]',
        },
      },
    ],
  },
] as const satisfies ReadonlyArray<{
  group: string;
  items: ReadonlyArray<{
    id: string;
    label: string;
    rail: string;
    description: string;
    icon: React.ComponentType<{ className?: string }>;
    tone: NavTone;
  }>;
}>;

const IOS_SPRING = { type: 'spring', stiffness: 460, damping: 32, mass: 0.72 } as const;
const IOS_BAR_SPRING = { type: 'spring', stiffness: 520, damping: 36, mass: 0.65 } as const;

export const Sidebar: React.FC = () => {
  const { activePage, setActivePage, isSidebarOpen, toggleSidebar, workspaces, activeWorkspace } = useApp();
  const [isProfileOpen, setIsProfileOpen] = useState(false);
  const reduceMotion = useReducedMotion();
  const wasOpenRef = useRef(false);

  const restoreToggleFocus = useCallback(() => {
    if (typeof document === 'undefined') return;
    const toggleBtn = document.getElementById('sidebar-toggle-button');
    if (toggleBtn instanceof HTMLElement) {
      toggleBtn.focus();
    }
  }, []);

  const closeSidebar = useCallback(() => {
    if (isSidebarOpen) {
      toggleSidebar();
    }
  }, [isSidebarOpen, toggleSidebar]);

  const handleNavClick = useCallback((id: string) => {
    setActivePage(id as PageType);
    if (isSidebarOpen) toggleSidebar();
  }, [isSidebarOpen, setActivePage, toggleSidebar]);

  // Restore focus to hamburger toggle whenever the drawer closes after being open
  useEffect(() => {
    if (wasOpenRef.current && !isSidebarOpen) {
      restoreToggleFocus();
    }
    wasOpenRef.current = isSidebarOpen;
  }, [isSidebarOpen, restoreToggleFocus]);

  // Move keyboard focus into the drawer without scrolling the page behind it.
  useEffect(() => {
    if (!isSidebarOpen) return;
    const nav = document.querySelector('#primary-sidebar-drawer nav');
    const target = nav?.querySelector<HTMLButtonElement>('[aria-current="page"]') ?? nav?.querySelector('button');
    target?.focus({ preventScroll: true });
  }, [isSidebarOpen]);

  // Close drawer on Escape
  useEffect(() => {
    if (!isSidebarOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        closeSidebar();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isSidebarOpen, closeSidebar]);

  // Prevent background scrolling while the mobile drawer is open
  useEffect(() => {
    if (!isSidebarOpen || typeof window === 'undefined' || typeof document === 'undefined') return;
    const isMobile = window.innerWidth < 768;
    if (!isMobile) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = prevOverflow;
    };
  }, [isSidebarOpen]);

  const renderExpandedContent = (surfaceId: string) => (
    <>
      <nav aria-label="Primary navigation" className="scrollbar-thin flex-1 overflow-y-auto overflow-x-hidden py-3">
        <div className="flex flex-col gap-3.5 px-3">
          {navGroups.map(({ group, items }, groupIndex) => (
            <div
              key={group}
              className={`flex flex-col gap-1 ${
                groupIndex > 0 ? 'border-t border-slate-200/75 pt-3.5 dark:border-white/[0.08]' : ''
              }`}
            >
              <p className="px-2.5 pb-1 text-[10px] font-bold uppercase tracking-[0.14em] text-slate-400 dark:text-slate-500">
                {group}
              </p>
              {items.map(({ id, label, description, icon: Icon, tone }) => {
                const isActive =
                  activePage === id ||
                  (id === 'workspace' && activePage === 'papers') ||
                  (id === 'search' && activePage === 'details');
                const badgeText = id === 'workspace' ? `${workspaces.length}` : undefined;
                return (
                  <motion.button
                    key={id}
                    type="button"
                    whileTap={reduceMotion ? undefined : { scale: 0.97 }}
                    transition={reduceMotion ? { duration: 0 } : IOS_SPRING}
                    onClick={() => handleNavClick(id)}
                    aria-label={label}
                    aria-current={isActive ? 'page' : undefined}
                    className="group relative flex h-[clamp(46px,calc(10dvh-24px),54px)] w-full items-center gap-3 rounded-2xl px-2.5 text-left transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/60 focus-visible:ring-offset-1 focus-visible:ring-offset-white dark:focus-visible:ring-offset-[#090f1d]"
                  >
                    {isActive && (
                      <motion.span
                        layoutId={`sidebar-active-pill-${surfaceId}`}
                        aria-hidden="true"
                        transition={reduceMotion ? { duration: 0 } : IOS_SPRING}
                        className={`pointer-events-none absolute inset-0 rounded-2xl shadow-[0_2px_10px_-4px_rgba(15,23,42,0.12)] ${tone.pill}`}
                      />
                    )}
                    {isActive && (
                      <motion.span
                        layoutId={`sidebar-active-bar-${surfaceId}`}
                        aria-hidden="true"
                        transition={reduceMotion ? { duration: 0 } : IOS_BAR_SPRING}
                        className={`pointer-events-none absolute inset-y-3 left-0 w-[3.5px] rounded-r-full bg-gradient-to-b ${tone.bar}`}
                      />
                    )}
                    {!isActive && (
                      <span
                        aria-hidden="true"
                        className="pointer-events-none absolute inset-0 rounded-2xl bg-slate-100/0 transition-colors duration-150 group-hover:bg-slate-100/80 dark:group-hover:bg-white/[0.06]"
                      />
                    )}
                    <motion.span
                      animate={
                        reduceMotion
                          ? undefined
                          : { scale: isActive ? 1.06 : 1, rotate: isActive ? -2 : 0 }
                      }
                      transition={reduceMotion ? { duration: 0 } : IOS_SPRING}
                      className={`relative grid size-8 shrink-0 place-items-center rounded-[10px] bg-gradient-to-br text-white transition-shadow duration-200 ${tone.squircle} ${
                        isActive
                          ? tone.glow
                          : 'opacity-90 shadow-[inset_0_1px_0_rgba(255,255,255,0.35),0_2px_6px_-2px_rgba(15,23,42,0.28)] group-hover:opacity-100 group-hover:scale-105'
                      }`}
                    >
                      <Icon className="size-[16.5px] stroke-[2.05]" />
                    </motion.span>
                    <div className="relative min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span
                          className={`truncate text-[13px] font-semibold leading-tight transition-colors duration-150 ${
                            isActive ? tone.text : 'text-slate-800 dark:text-slate-100'
                          }`}
                        >
                          {label}
                        </span>
                        {badgeText && (
                          <span
                            className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-bold tabular-nums leading-none transition-colors ${
                              isActive
                                ? `bg-gradient-to-r text-white ${tone.squircle}`
                                : 'bg-slate-200/85 text-slate-700 dark:bg-white/10 dark:text-slate-200'
                            }`}
                          >
                            {badgeText}
                          </span>
                        )}
                      </div>
                      <span className="mt-0.5 block truncate text-[11px] leading-tight text-slate-500 dark:text-slate-400">
                        {id === 'workspace' && activeWorkspace.name
                          ? activeWorkspace.name
                          : description}
                      </span>
                    </div>
                    <ChevronRight
                      className={`relative h-3.5 w-3.5 shrink-0 transition-all duration-150 ${
                        isActive
                          ? `${tone.text} translate-x-0 opacity-80`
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

      <div className="shrink-0 border-t border-slate-200/75 bg-slate-50/80 px-3 py-3 dark:border-white/[0.08] dark:bg-white/[0.03]">
        <p className="px-2.5 pb-1.5 text-[10px] font-bold uppercase tracking-[0.14em] text-slate-400 dark:text-slate-500">
          Account
        </p>
        <motion.button
          type="button"
          whileTap={reduceMotion ? undefined : { scale: 0.97 }}
          transition={reduceMotion ? { duration: 0 } : IOS_SPRING}
          onClick={() => {
            setIsProfileOpen(true);
            closeSidebar();
          }}
          aria-label="Account profile"
          className="group flex h-[clamp(46px,calc(10dvh-24px),54px)] w-full items-center gap-3 rounded-2xl border border-slate-200/80 bg-white px-2.5 text-left text-slate-700 shadow-[0_1px_3px_rgba(15,23,42,0.04)] transition-colors duration-150 hover:border-indigo-200 hover:bg-slate-50 hover:text-slate-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500/60 dark:border-white/10 dark:bg-[#0f1930] dark:text-slate-200 dark:hover:border-indigo-400/30 dark:hover:bg-[#142240] dark:hover:text-white"
        >
          <span className="grid size-8 shrink-0 place-items-center rounded-[10px] bg-gradient-to-br from-[#6366F1] via-[#5856D6] to-[#7C3AED] text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.45),0_4px_12px_-3px_rgba(99,102,241,0.55)]">
            <UserRound className="size-[16.5px] stroke-[2.05]" />
          </span>
          <div className="min-w-0 flex-1">
            <span className="block truncate text-[13px] font-semibold text-slate-900 dark:text-slate-100">
              Account
            </span>
            <span className="mt-0.5 block truncate text-[11px] text-slate-500 dark:text-slate-400">
              Profile &amp; Workspace
            </span>
          </div>
          <ChevronRight className="ml-auto h-4 w-4 shrink-0 text-slate-400 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-indigo-600 dark:text-slate-500 dark:group-hover:text-indigo-400" />
        </motion.button>
      </div>
    </>
  );

  const renderCollapsedRail = () => (
    <>
      <nav aria-label="Compact primary navigation" className="scrollbar-thin flex-1 overflow-y-auto overflow-x-hidden py-3">
        <div className="flex flex-col gap-2.5 px-1.5">
          {navGroups.map(({ group, items }, groupIndex) => (
            <div
              key={group}
              className={`flex flex-col gap-1.5 ${
                groupIndex > 0 ? 'border-t border-slate-200/75 pt-2.5 dark:border-white/[0.08]' : ''
              }`}
            >
              {items.map(({ id, label, rail, icon: Icon, tone }) => {
                const isActive =
                  activePage === id ||
                  (id === 'workspace' && activePage === 'papers') ||
                  (id === 'search' && activePage === 'details');
                return (
                  <motion.button
                    key={id}
                    type="button"
                    title={label}
                    whileTap={reduceMotion ? undefined : { scale: 0.9 }}
                    whileHover={reduceMotion ? undefined : { y: -1 }}
                    transition={reduceMotion ? { duration: 0 } : IOS_SPRING}
                    onClick={() => handleNavClick(id)}
                    aria-label={label}
                    aria-current={isActive ? 'page' : undefined}
                    className="group relative mx-auto flex w-full flex-col items-center justify-center rounded-2xl py-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40"
                  >
                    {isActive && (
                      <motion.span
                        layoutId="compact-nav-pill"
                        transition={reduceMotion ? { duration: 0 } : IOS_SPRING}
                        aria-hidden="true"
                        className={`pointer-events-none absolute inset-x-0.5 inset-y-0 rounded-2xl ${tone.pill}`}
                      />
                    )}
                    {isActive && (
                      <motion.span
                        layoutId="compact-nav-bar"
                        transition={reduceMotion ? { duration: 0 } : IOS_BAR_SPRING}
                        aria-hidden="true"
                        className={`pointer-events-none absolute -left-1.5 top-3 h-7 w-[3.5px] rounded-r-full bg-gradient-to-b ${tone.bar}`}
                      />
                    )}
                    <motion.span
                      animate={
                        reduceMotion
                          ? undefined
                          : { scale: isActive ? 1.07 : 1, rotate: isActive ? -3 : 0 }
                      }
                      transition={reduceMotion ? { duration: 0 } : IOS_SPRING}
                      className={`relative grid size-9 place-items-center rounded-[11px] bg-gradient-to-br text-white transition-shadow duration-200 ${tone.squircle} ${
                        isActive
                          ? tone.glow
                          : 'opacity-85 shadow-[inset_0_1px_0_rgba(255,255,255,0.35),0_2px_6px_-2px_rgba(15,23,42,0.28)] group-hover:opacity-100 group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.45),0_6px_14px_-4px_rgba(15,23,42,0.35)]'
                      }`}
                    >
                      <Icon className="size-[18px] stroke-[2]" />
                    </motion.span>
                    <span
                      className={`relative mt-1.5 block max-w-full truncate text-[10px] leading-none tracking-[-0.01em] transition-colors duration-150 ${
                        isActive
                          ? `font-bold ${tone.text}`
                          : 'font-medium text-slate-500 group-hover:text-slate-900 dark:text-slate-400 dark:group-hover:text-slate-100'
                      }`}
                    >
                      {rail}
                    </span>
                  </motion.button>
                );
              })}
            </div>
          ))}
        </div>
      </nav>
      <div className="shrink-0 border-t border-slate-200/75 px-1.5 py-2.5 dark:border-white/[0.08]">
        <motion.button
          type="button"
          title="Account profile"
          whileTap={reduceMotion ? undefined : { scale: 0.9 }}
          whileHover={reduceMotion ? undefined : { y: -1 }}
          transition={reduceMotion ? { duration: 0 } : IOS_SPRING}
          onClick={() => setIsProfileOpen(true)}
          aria-label="Account profile"
          className="group mx-auto flex w-full flex-col items-center justify-center rounded-2xl py-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500/40"
        >
          <span className="grid size-9 place-items-center rounded-[11px] bg-gradient-to-br from-[#6366F1] via-[#5856D6] to-[#7C3AED] text-white opacity-90 shadow-[inset_0_1px_0_rgba(255,255,255,0.4),0_4px_12px_-4px_rgba(99,102,241,0.55)] transition-opacity duration-150 group-hover:opacity-100">
            <UserRound className="size-[18px] stroke-[2]" />
          </span>
          <span className="mt-1.5 block text-[10px] font-medium leading-none text-slate-500 group-hover:text-slate-900 dark:text-slate-400 dark:group-hover:text-slate-100">
            Profile
          </span>
        </motion.button>
      </div>
    </>
  );

  return (
    <>
      {/* Separate backdrop overlay behind the navigation drawer */}
      <div
        aria-hidden="true"
        onClick={closeSidebar}
        className={`fixed inset-x-0 bottom-0 top-[64px] z-40 bg-slate-950/25 backdrop-blur-[3px] transition-opacity duration-200 motion-reduce:transition-none dark:bg-slate-950/60 ${
          isSidebarOpen ? 'pointer-events-auto opacity-100' : 'pointer-events-none opacity-0'
        }`}
      />

      {/* Desktop collapsed rail — frosted Apple glass surface aligned directly under the 72px navbar cap */}
      <div className="relative z-30 hidden w-[72px] shrink-0 md:block">
        <aside
          aria-label="Collapsed navigation rail"
          inert={isSidebarOpen}
          className="flex h-full w-[72px] flex-col border-r border-slate-200/80 bg-white/95 backdrop-blur-2xl dark:border-white/[0.08] dark:bg-[#090f1d]/95"
        >
          {renderCollapsedRail()}
        </aside>
      </div>

      {/* Unified expandable navigation drawer — silky iOS slide */}
      <aside
        id="primary-sidebar-drawer"
        aria-label="Primary navigation drawer"
        aria-hidden={!isSidebarOpen}
        inert={!isSidebarOpen}
        className={`fixed bottom-0 left-0 top-[64px] z-50 flex w-[88vw] max-w-[320px] flex-col border-r border-slate-200/85 bg-white shadow-[0_24px_64px_-18px_rgba(15,23,42,0.28)] transition-transform motion-reduce:transition-none dark:border-white/10 dark:bg-[#090f1d] dark:shadow-[0_24px_64px_-16px_rgba(0,0,0,0.82)] md:w-[280px] md:max-w-[280px] ${
          isSidebarOpen
            ? 'translate-x-0 duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]'
            : 'pointer-events-none -translate-x-full duration-200 ease-[cubic-bezier(0.4,0,0.6,1)]'
        }`}
      >
        {renderExpandedContent('drawer')}
      </aside>

      <ProfileModal isOpen={isProfileOpen} onClose={() => setIsProfileOpen(false)} />
    </>
  );
};
