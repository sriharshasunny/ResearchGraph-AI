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
  /** Color applied strictly to the icon glyph itself — never as a box background */
  iconColor: string;
  /** Subtle matching text color when active */
  activeText: string;
  /** Subtle matching accent gradient for the thin active indicator */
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
          iconColor: 'text-[#0A84FF] dark:text-[#4FA8FF]',
          activeText: 'text-[#0066CC] dark:text-[#7CC0FF]',
          bar: 'from-[#0A84FF] to-[#0066CC]',
        },
      },
      {
        id: 'workspace',
        label: 'Workspace',
        rail: 'Workspace',
        description: 'Projects, upload & chat',
        icon: FolderKanban,
        tone: {
          iconColor: 'text-[#5E5CE6] dark:text-[#8E8CFF]',
          activeText: 'text-[#4F46E5] dark:text-[#A5B4FC]',
          bar: 'from-[#5E5CE6] to-[#4338CA]',
        },
      },
      {
        id: 'search',
        label: 'Search',
        rail: 'Search',
        description: 'Find papers & authors',
        icon: Search,
        tone: {
          iconColor: 'text-[#0EA5E9] dark:text-[#5AC8FA]',
          activeText: 'text-[#0284C7] dark:text-[#7DD3FC]',
          bar: 'from-[#0EA5E9] to-[#0284C7]',
        },
      },
      {
        id: 'saved',
        label: 'Saved',
        rail: 'Saved',
        description: 'Your saved papers',
        icon: Bookmark,
        tone: {
          iconColor: 'text-[#F59E0B] dark:text-[#FBBF24]',
          activeText: 'text-[#D97706] dark:text-[#FCD34D]',
          bar: 'from-[#F59E0B] to-[#EA580C]',
        },
      },
      {
        id: 'history',
        label: 'History',
        rail: 'History',
        description: 'Recent activity',
        icon: Clock3,
        tone: {
          iconColor: 'text-[#64748B] dark:text-[#94A3B8]',
          activeText: 'text-slate-900 dark:text-white',
          bar: 'from-[#64748B] to-[#334155]',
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
          iconColor: 'text-[#AF52DE] dark:text-[#C87EFF]',
          activeText: 'text-[#7E22CE] dark:text-[#D8B4FE]',
          bar: 'from-[#AF52DE] to-[#7E22CE]',
        },
      },
      {
        id: 'graph',
        label: 'Graph',
        rail: 'Graph',
        description: 'Neo4j knowledge explorer',
        icon: Network,
        tone: {
          iconColor: 'text-[#10B981] dark:text-[#34D399]',
          activeText: 'text-[#059669] dark:text-[#6EE7B7]',
          bar: 'from-[#10B981] to-[#059669]',
        },
      },
      {
        id: 'compare',
        label: 'Compare',
        rail: 'Compare',
        description: 'Compare methods & results',
        icon: GitCompare,
        tone: {
          iconColor: 'text-[#F43F5E] dark:text-[#FB7185]',
          activeText: 'text-[#E11D48] dark:text-[#FDA4AF]',
          bar: 'from-[#F43F5E] to-[#DB2777]',
        },
      },
      {
        id: 'literature',
        label: 'Review',
        rail: 'Review',
        description: 'Literature synthesis',
        icon: BookOpen,
        tone: {
          iconColor: 'text-[#0D9488] dark:text-[#2DD4BF]',
          activeText: 'text-[#0F766E] dark:text-[#5EEAD4]',
          bar: 'from-[#0D9488] to-[#0F766E]',
        },
      },
      {
        id: 'gaps',
        label: 'Gaps',
        rail: 'Gaps',
        description: 'Candidate research gaps',
        icon: Activity,
        tone: {
          iconColor: 'text-[#EF4444] dark:text-[#F87171]',
          activeText: 'text-[#DC2626] dark:text-[#FCA5A5]',
          bar: 'from-[#EF4444] to-[#DC2626]',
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

const LIQUID_SPRING = { type: 'spring', stiffness: 460, damping: 34, mass: 0.72 } as const;
const LIQUID_BAR_SPRING = { type: 'spring', stiffness: 520, damping: 38, mass: 0.65 } as const;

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

  useEffect(() => {
    if (wasOpenRef.current && !isSidebarOpen) {
      restoreToggleFocus();
    }
    wasOpenRef.current = isSidebarOpen;
  }, [isSidebarOpen, restoreToggleFocus]);

  useEffect(() => {
    if (!isSidebarOpen) return;
    const nav = document.querySelector('#primary-sidebar-drawer nav');
    const target = nav?.querySelector<HTMLButtonElement>('[aria-current="page"]') ?? nav?.querySelector('button');
    target?.focus({ preventScroll: true });
  }, [isSidebarOpen]);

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
        <div className="flex flex-col gap-3 px-2.5">
          {navGroups.map(({ group, items }, groupIndex) => (
            <div
              key={group}
              className={`flex flex-col gap-0.5 ${
                groupIndex > 0 ? 'border-t border-slate-200/70 pt-3 dark:border-white/[0.07]' : ''
              }`}
            >
              <p className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-400 dark:text-slate-500">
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
                    whileTap={reduceMotion ? undefined : { scale: 0.975 }}
                    transition={reduceMotion ? { duration: 0 } : LIQUID_SPRING}
                    onClick={() => handleNavClick(id)}
                    aria-label={label}
                    aria-current={isActive ? 'page' : undefined}
                    className="group relative flex h-[clamp(44px,calc(9dvh-20px),50px)] w-full items-center gap-3 rounded-2xl px-3 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/40"
                  >
                    {isActive && (
                      <motion.span
                        layoutId={`sidebar-active-pill-${surfaceId}`}
                        aria-hidden="true"
                        transition={reduceMotion ? { duration: 0 } : LIQUID_SPRING}
                        className="pointer-events-none absolute inset-0 rounded-2xl border border-slate-200/80 bg-white/90 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),0_4px_16px_-6px_rgba(15,23,42,0.14)] backdrop-blur-xl dark:border-white/15 dark:bg-white/10 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.14),0_6px_18px_-8px_rgba(0,0,0,0.65)]"
                      />
                    )}
                    {isActive && (
                      <motion.span
                        layoutId={`sidebar-active-bar-${surfaceId}`}
                        aria-hidden="true"
                        transition={reduceMotion ? { duration: 0 } : LIQUID_BAR_SPRING}
                        className={`pointer-events-none absolute inset-y-3 left-0 w-[3px] rounded-r-full bg-gradient-to-b ${tone.bar}`}
                      />
                    )}
                    {!isActive && (
                      <span
                        aria-hidden="true"
                        className="pointer-events-none absolute inset-0 rounded-2xl bg-slate-900/0 transition-colors duration-150 group-hover:bg-slate-900/5 dark:group-hover:bg-white/[0.06]"
                      />
                    )}
                    <motion.span
                      animate={reduceMotion ? undefined : { scale: isActive ? 1.08 : 1 }}
                      transition={reduceMotion ? { duration: 0 } : LIQUID_SPRING}
                      className={`relative grid size-7 shrink-0 place-items-center bg-transparent transition-opacity duration-150 ${tone.iconColor} ${
                        isActive ? 'opacity-100' : 'opacity-80 group-hover:opacity-100'
                      }`}
                    >
                      <Icon className={`size-[19px] ${isActive ? 'stroke-[2.25]' : 'stroke-[1.9]'}`} />
                    </motion.span>
                    <div className="relative min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span
                          className={`truncate text-[13px] font-semibold leading-tight transition-colors duration-150 ${
                            isActive ? tone.activeText : 'text-slate-800 dark:text-slate-100'
                          }`}
                        >
                          {label}
                        </span>
                        {badgeText && (
                          <span className="shrink-0 rounded-full bg-slate-200/80 px-1.5 py-0.5 text-[10px] font-semibold tabular-nums leading-none text-slate-600 dark:bg-white/10 dark:text-slate-300">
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
                          ? `${tone.iconColor} opacity-80`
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

      <div className="shrink-0 border-t border-slate-200/70 px-2.5 py-2.5 dark:border-white/[0.07]">
        <motion.button
          type="button"
          whileTap={reduceMotion ? undefined : { scale: 0.975 }}
          transition={reduceMotion ? { duration: 0 } : LIQUID_SPRING}
          onClick={() => {
            setIsProfileOpen(true);
            closeSidebar();
          }}
          aria-label="Account profile"
          className="group flex h-12 w-full items-center gap-3 rounded-2xl border border-slate-200/75 bg-white/80 px-3 text-left text-slate-700 shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_2px_8px_-4px_rgba(15,23,42,0.08)] backdrop-blur-xl transition-colors duration-150 hover:bg-white dark:border-white/10 dark:bg-white/[0.05] dark:text-slate-200 dark:shadow-none dark:hover:bg-white/10"
        >
          <span className="grid size-7 shrink-0 place-items-center text-[#5E5CE6] dark:text-[#8E8CFF]">
            <UserRound className="size-[19px] stroke-[2]" />
          </span>
          <div className="min-w-0 flex-1">
            <span className="block truncate text-[13px] font-semibold text-slate-900 dark:text-white">
              Account
            </span>
            <span className="mt-0.5 block truncate text-[11px] text-slate-500 dark:text-slate-400">
              Profile &amp; Workspace
            </span>
          </div>
          <ChevronRight className="ml-auto h-4 w-4 shrink-0 text-slate-400 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-slate-700 dark:text-slate-500 dark:group-hover:text-slate-200" />
        </motion.button>
      </div>
    </>
  );

  const renderCollapsedRail = () => (
    <>
      <nav aria-label="Compact primary navigation" className="scrollbar-thin flex-1 overflow-y-auto overflow-x-hidden py-2">
        <div className="flex flex-col gap-1.5 px-1.5">
          {navGroups.map(({ group, items }, groupIndex) => (
            <div
              key={group}
              className={`flex flex-col gap-0.5 ${
                groupIndex > 0 ? 'border-t border-slate-200/70 pt-1.5 dark:border-white/[0.07]' : ''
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
                    whileTap={reduceMotion ? undefined : { scale: 0.92 }}
                    transition={reduceMotion ? { duration: 0 } : LIQUID_SPRING}
                    onClick={() => handleNavClick(id)}
                    aria-label={label}
                    aria-current={isActive ? 'page' : undefined}
                    className="group relative mx-auto flex w-full flex-col items-center justify-center rounded-2xl py-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/40"
                  >
                    {isActive && (
                      <motion.span
                        layoutId="compact-nav-pill"
                        transition={reduceMotion ? { duration: 0 } : LIQUID_SPRING}
                        aria-hidden="true"
                        className="pointer-events-none absolute inset-x-0.5 inset-y-0 rounded-2xl border border-slate-200/80 bg-white/95 shadow-[inset_0_1px_0_rgba(255,255,255,1),0_4px_14px_-5px_rgba(15,23,42,0.16)] dark:border-white/15 dark:bg-white/10 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.16),0_6px_16px_-6px_rgba(0,0,0,0.6)]"
                      />
                    )}
                    {isActive && (
                      <motion.span
                        layoutId="compact-nav-bar"
                        transition={reduceMotion ? { duration: 0 } : LIQUID_BAR_SPRING}
                        aria-hidden="true"
                        className={`pointer-events-none absolute -left-1.5 top-2.5 h-6 w-[3px] rounded-r-full bg-gradient-to-b ${tone.bar}`}
                      />
                    )}
                    {!isActive && (
                      <span
                        aria-hidden="true"
                        className="pointer-events-none absolute inset-x-0.5 inset-y-0 rounded-2xl bg-slate-900/0 transition-colors duration-150 group-hover:bg-slate-900/5 dark:group-hover:bg-white/[0.06]"
                      />
                    )}
                    <motion.span
                      animate={reduceMotion ? undefined : { scale: isActive ? 1.1 : 1 }}
                      transition={reduceMotion ? { duration: 0 } : LIQUID_SPRING}
                      className={`relative grid size-7 place-items-center bg-transparent transition-opacity duration-150 ${tone.iconColor} ${
                        isActive ? 'opacity-100' : 'opacity-80 group-hover:opacity-100'
                      }`}
                    >
                      <Icon className={`size-[19px] ${isActive ? 'stroke-[2.25]' : 'stroke-[1.9]'}`} />
                    </motion.span>
                    <span
                      className={`relative mt-0.5 block max-w-full truncate text-[9.5px] leading-tight tracking-[-0.01em] transition-colors duration-150 ${
                        isActive
                          ? `font-bold ${tone.activeText}`
                          : 'font-medium text-slate-500 group-hover:text-slate-900 dark:text-slate-400 dark:group-hover:text-white'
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
      <div className="shrink-0 border-t border-slate-200/70 px-1.5 py-2 dark:border-white/[0.07]">
        <motion.button
          type="button"
          title="Account profile"
          whileTap={reduceMotion ? undefined : { scale: 0.92 }}
          transition={reduceMotion ? { duration: 0 } : LIQUID_SPRING}
          onClick={() => setIsProfileOpen(true)}
          aria-label="Account profile"
          className="group relative mx-auto flex w-full flex-col items-center justify-center rounded-2xl py-1.5 transition-colors duration-150 hover:bg-slate-900/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:hover:bg-white/[0.06]"
        >
          <span className="grid size-7 place-items-center text-[#5E5CE6] opacity-85 transition-opacity duration-150 group-hover:opacity-100 dark:text-[#8E8CFF]">
            <UserRound className="size-[19px] stroke-[1.95]" />
          </span>
          <span className="mt-0.5 block text-[9.5px] font-medium leading-tight text-slate-500 group-hover:text-slate-900 dark:text-slate-400 dark:group-hover:text-white">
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
        className={`fixed inset-x-0 bottom-0 top-[64px] z-40 bg-slate-950/20 backdrop-blur-[3px] transition-opacity duration-200 motion-reduce:transition-none dark:bg-slate-950/55 ${
          isSidebarOpen ? 'pointer-events-auto opacity-100' : 'pointer-events-none opacity-0'
        }`}
      />

      {/* Desktop collapsed rail — pure frosted Liquid Glass aligned under the 72px navbar cap */}
      <div className="relative z-30 hidden w-[72px] shrink-0 md:block">
        <aside
          aria-label="Collapsed navigation rail"
          inert={isSidebarOpen}
          className="flex h-full w-[72px] flex-col border-r border-slate-200/75 bg-white/85 backdrop-blur-2xl dark:border-white/[0.08] dark:bg-[#090f1d]/85"
        >
          {renderCollapsedRail()}
        </aside>
      </div>

      {/* Unified expandable navigation drawer — frosted Liquid Glass slide */}
      <aside
        id="primary-sidebar-drawer"
        aria-label="Primary navigation drawer"
        aria-hidden={!isSidebarOpen}
        inert={!isSidebarOpen}
        className={`fixed bottom-0 left-0 top-[64px] z-50 flex w-[88vw] max-w-[320px] flex-col border-r border-slate-200/80 bg-white/95 shadow-[0_24px_64px_-18px_rgba(15,23,42,0.24)] backdrop-blur-2xl transition-transform motion-reduce:transition-none dark:border-white/10 dark:bg-[#090f1d]/95 dark:shadow-[0_24px_64px_-16px_rgba(0,0,0,0.82)] md:w-[276px] md:max-w-[276px] ${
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
