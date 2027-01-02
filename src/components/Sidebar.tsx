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
  /** Color applied to the icon glyph itself */
  iconColor: string;
  /** Matching text color when active */
  activeText: string;
  /** Color-matched Liquid Glass halo pill when active (background + border + inner specular + outer glow) */
  activeGlass: string;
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
          activeGlass:
            'border-[#0A84FF]/35 bg-gradient-to-b from-sky-50/95 via-white/85 to-sky-100/70 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),inset_0_-1px_0_rgba(10,132,255,0.12),0_6px_18px_-5px_rgba(10,132,255,0.38)] dark:border-[#4FA8FF]/45 dark:from-[#0A84FF]/25 dark:via-[#0A84FF]/15 dark:to-[#0A84FF]/20 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.22),0_6px_20px_-6px_rgba(10,132,255,0.55)]',
        },
      },
      {
        id: 'workspace',
        label: 'Workspace',
        rail: 'Space',
        description: 'Projects, upload & chat',
        icon: FolderKanban,
        tone: {
          iconColor: 'text-[#5E5CE6] dark:text-[#8E8CFF]',
          activeText: 'text-[#4F46E5] dark:text-[#A5B4FC]',
          activeGlass:
            'border-[#5E5CE6]/35 bg-gradient-to-b from-indigo-50/95 via-white/85 to-indigo-100/70 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),inset_0_-1px_0_rgba(94,92,230,0.12),0_6px_18px_-5px_rgba(94,92,230,0.38)] dark:border-[#8E8CFF]/45 dark:from-[#5E5CE6]/25 dark:via-[#5E5CE6]/15 dark:to-[#5E5CE6]/20 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.22),0_6px_20px_-6px_rgba(94,92,230,0.55)]',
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
          activeGlass:
            'border-[#0EA5E9]/35 bg-gradient-to-b from-cyan-50/95 via-white/85 to-cyan-100/70 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),inset_0_-1px_0_rgba(14,165,233,0.12),0_6px_18px_-5px_rgba(14,165,233,0.38)] dark:border-[#5AC8FA]/45 dark:from-[#0EA5E9]/25 dark:via-[#0EA5E9]/15 dark:to-[#0EA5E9]/20 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.22),0_6px_20px_-6px_rgba(14,165,233,0.55)]',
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
          activeGlass:
            'border-[#F59E0B]/40 bg-gradient-to-b from-amber-50/95 via-white/85 to-amber-100/70 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),inset_0_-1px_0_rgba(245,158,11,0.15),0_6px_18px_-5px_rgba(245,158,11,0.38)] dark:border-[#FBBF24]/45 dark:from-[#F59E0B]/25 dark:via-[#F59E0B]/15 dark:to-[#F59E0B]/20 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.22),0_6px_20px_-6px_rgba(245,158,11,0.55)]',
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
          activeGlass:
            'border-slate-400/40 bg-gradient-to-b from-slate-100/95 via-white/90 to-slate-200/70 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),inset_0_-1px_0_rgba(100,116,139,0.12),0_6px_18px_-5px_rgba(71,85,105,0.32)] dark:border-slate-400/40 dark:from-slate-400/20 dark:via-slate-400/10 dark:to-slate-400/15 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.22),0_6px_20px_-6px_rgba(148,163,184,0.4)]',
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
          activeGlass:
            'border-[#AF52DE]/35 bg-gradient-to-b from-purple-50/95 via-white/85 to-purple-100/70 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),inset_0_-1px_0_rgba(175,82,222,0.12),0_6px_18px_-5px_rgba(175,82,222,0.38)] dark:border-[#C87EFF]/45 dark:from-[#AF52DE]/25 dark:via-[#AF52DE]/15 dark:to-[#AF52DE]/20 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.22),0_6px_20px_-6px_rgba(175,82,222,0.55)]',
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
          activeGlass:
            'border-[#10B981]/35 bg-gradient-to-b from-emerald-50/95 via-white/85 to-emerald-100/70 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),inset_0_-1px_0_rgba(16,185,129,0.12),0_6px_18px_-5px_rgba(16,185,129,0.38)] dark:border-[#34D399]/45 dark:from-[#10B981]/25 dark:via-[#10B981]/15 dark:to-[#10B981]/20 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.22),0_6px_20px_-6px_rgba(16,185,129,0.55)]',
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
          activeGlass:
            'border-[#F43F5E]/35 bg-gradient-to-b from-rose-50/95 via-white/85 to-rose-100/70 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),inset_0_-1px_0_rgba(244,63,94,0.12),0_6px_18px_-5px_rgba(244,63,94,0.38)] dark:border-[#FB7185]/45 dark:from-[#F43F5E]/25 dark:via-[#F43F5E]/15 dark:to-[#F43F5E]/20 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.22),0_6px_20px_-6px_rgba(244,63,94,0.55)]',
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
          activeGlass:
            'border-[#0D9488]/35 bg-gradient-to-b from-teal-50/95 via-white/85 to-teal-100/70 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),inset_0_-1px_0_rgba(13,148,136,0.12),0_6px_18px_-5px_rgba(13,148,136,0.38)] dark:border-[#2DD4BF]/45 dark:from-[#0D9488]/25 dark:via-[#0D9488]/15 dark:to-[#0D9488]/20 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.22),0_6px_20px_-6px_rgba(13,148,136,0.55)]',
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
          activeGlass:
            'border-[#EF4444]/35 bg-gradient-to-b from-red-50/95 via-white/85 to-red-100/70 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),inset_0_-1px_0_rgba(239,68,68,0.12),0_6px_18px_-5px_rgba(239,68,68,0.38)] dark:border-[#F87171]/45 dark:from-[#EF4444]/25 dark:via-[#EF4444]/15 dark:to-[#EF4444]/20 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.22),0_6px_20px_-6px_rgba(239,68,68,0.55)]',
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

const LIQUID_SPRING = { type: 'spring', stiffness: 420, damping: 30, mass: 0.78 } as const;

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
      <nav aria-label="Primary navigation" className="scrollbar-thin flex flex-1 flex-col overflow-y-auto overflow-x-hidden py-3">
        <div className="flex min-h-full flex-1 flex-col gap-2 px-3">
          {navGroups.map(({ group, items }, groupIndex) => (
            <div
              key={group}
              className={`flex flex-1 flex-col justify-evenly gap-1 ${
                groupIndex > 0 ? 'border-t border-slate-200/75 pt-2.5 dark:border-white/10' : ''
              }`}
            >
              <p className="shrink-0 px-3 pb-0.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-400 dark:text-slate-500">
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
                    transition={reduceMotion ? { duration: 0 } : LIQUID_SPRING}
                    onClick={() => handleNavClick(id)}
                    aria-label={label}
                    aria-current={isActive ? 'page' : undefined}
                    className="group relative flex min-h-[44px] max-h-[64px] w-full flex-1 items-center gap-3 rounded-2xl px-3 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/40"
                  >
                    {isActive && (
                      <motion.span
                        layoutId={`sidebar-active-pill-${surfaceId}`}
                        aria-hidden="true"
                        transition={reduceMotion ? { duration: 0 } : LIQUID_SPRING}
                        className={`pointer-events-none absolute inset-0 rounded-2xl border backdrop-blur-xl ${tone.activeGlass}`}
                      >
                        <span className="pointer-events-none absolute inset-x-2 top-0 h-1/2 rounded-t-2xl bg-gradient-to-b from-white/70 to-transparent dark:from-white/15 dark:to-transparent" />
                      </motion.span>
                    )}
                    {!isActive && (
                      <span
                        aria-hidden="true"
                        className="pointer-events-none absolute inset-0 rounded-2xl border border-transparent transition-colors duration-150 group-hover:border-slate-200/75 group-hover:bg-white/75 group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_2px_8px_-4px_rgba(15,23,42,0.08)] dark:group-hover:border-white/10 dark:group-hover:bg-white/[0.06] dark:group-hover:shadow-none"
                      />
                    )}
                    <motion.span
                      animate={reduceMotion ? undefined : { scale: isActive ? 1.1 : 1 }}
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
                          <span className="shrink-0 rounded-full border border-slate-200/80 bg-white/80 px-1.5 py-0.5 text-[10px] font-semibold tabular-nums leading-none text-slate-600 dark:border-white/10 dark:bg-white/10 dark:text-slate-300">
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
                          ? `${tone.iconColor} opacity-90`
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

      <div className="shrink-0 border-t border-slate-200/75 px-3 py-3 dark:border-white/10">
        <motion.button
          type="button"
          whileTap={reduceMotion ? undefined : { scale: 0.97 }}
          transition={reduceMotion ? { duration: 0 } : LIQUID_SPRING}
          onClick={() => {
            setIsProfileOpen(true);
            closeSidebar();
          }}
          aria-label="Account profile"
          className="group flex h-12 w-full items-center gap-3 rounded-2xl border border-slate-200/80 bg-white/85 px-3 text-left text-slate-700 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),0_2px_10px_-4px_rgba(15,23,42,0.08)] backdrop-blur-xl transition-[background-color,border-color,box-shadow] duration-150 hover:border-[#5E5CE6]/35 hover:bg-white hover:shadow-[inset_0_1px_0_rgba(255,255,255,1),0_6px_16px_-6px_rgba(94,92,230,0.28)] dark:border-white/10 dark:bg-white/[0.05] dark:text-slate-200 dark:shadow-none dark:hover:border-[#8E8CFF]/40 dark:hover:bg-white/10"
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
          <ChevronRight className="ml-auto h-4 w-4 shrink-0 text-slate-400 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-[#5E5CE6] dark:text-slate-500 dark:group-hover:text-[#8E8CFF]" />
        </motion.button>
      </div>
    </>
  );

  const renderCollapsedRail = () => (
    <>
      <nav aria-label="Compact primary navigation" className="scrollbar-thin flex flex-1 flex-col overflow-y-auto overflow-x-hidden py-2.5">
        <div className="flex min-h-full flex-1 flex-col gap-2 px-2">
          {navGroups.map(({ group, items }, groupIndex) => (
            <div
              key={group}
              className={`flex flex-1 flex-col justify-evenly gap-1 ${
                groupIndex > 0 ? 'border-t border-slate-200/75 pt-2 dark:border-white/10' : ''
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
                    transition={reduceMotion ? { duration: 0 } : LIQUID_SPRING}
                    onClick={() => handleNavClick(id)}
                    aria-label={label}
                    aria-current={isActive ? 'page' : undefined}
                    className="group relative mx-auto flex min-h-[46px] max-h-[68px] w-full flex-1 flex-col items-center justify-center rounded-2xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/40"
                  >
                    {isActive && (
                      <motion.span
                        layoutId="compact-nav-pill"
                        transition={reduceMotion ? { duration: 0 } : LIQUID_SPRING}
                        aria-hidden="true"
                        className={`pointer-events-none absolute inset-0 rounded-2xl border backdrop-blur-xl ${tone.activeGlass}`}
                      >
                        <span className="pointer-events-none absolute inset-x-1.5 top-0 h-1/2 rounded-t-2xl bg-gradient-to-b from-white/75 to-transparent dark:from-white/15 dark:to-transparent" />
                      </motion.span>
                    )}
                    {!isActive && (
                      <span
                        aria-hidden="true"
                        className="pointer-events-none absolute inset-0 rounded-2xl border border-transparent transition-[background-color,border-color,box-shadow] duration-150 group-hover:border-slate-200/80 group-hover:bg-white/75 group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_2px_8px_-4px_rgba(15,23,42,0.1)] dark:group-hover:border-white/10 dark:group-hover:bg-white/[0.06] dark:group-hover:shadow-none"
                      />
                    )}
                    <motion.span
                      animate={reduceMotion ? undefined : { scale: isActive ? 1.12 : 1 }}
                      transition={reduceMotion ? { duration: 0 } : LIQUID_SPRING}
                      className={`relative grid size-6 place-items-center bg-transparent transition-opacity duration-150 ${tone.iconColor} ${
                        isActive ? 'opacity-100' : 'opacity-85 group-hover:opacity-100'
                      }`}
                    >
                      <Icon className={`size-[19px] ${isActive ? 'stroke-[2.25]' : 'stroke-[1.9]'}`} />
                    </motion.span>
                    <span
                      className={`relative mt-1 block max-w-full truncate px-1 text-[9.5px] leading-none tracking-[-0.01em] transition-colors duration-150 ${
                        isActive
                          ? `font-bold ${tone.activeText}`
                          : 'font-medium text-slate-600 group-hover:text-slate-950 dark:text-slate-300 dark:group-hover:text-white'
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
      <div className="shrink-0 border-t border-slate-200/75 px-2 py-2.5 dark:border-white/10">
        <motion.button
          type="button"
          title="Account profile"
          whileTap={reduceMotion ? undefined : { scale: 0.9 }}
          transition={reduceMotion ? { duration: 0 } : LIQUID_SPRING}
          onClick={() => setIsProfileOpen(true)}
          aria-label="Account profile"
          className="group relative mx-auto flex h-[50px] w-full flex-col items-center justify-center rounded-2xl border border-transparent transition-[background-color,border-color,box-shadow] duration-150 hover:border-[#5E5CE6]/30 hover:bg-white/85 hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.95),0_4px_12px_-5px_rgba(94,92,230,0.3)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500/40 dark:hover:border-[#8E8CFF]/35 dark:hover:bg-white/10 dark:hover:shadow-none"
        >
          <span className="grid size-6 place-items-center text-[#5E5CE6] opacity-85 transition-opacity duration-150 group-hover:opacity-100 dark:text-[#8E8CFF]">
            <UserRound className="size-[19px] stroke-[1.95]" />
          </span>
          <span className="mt-1 block text-[9.5px] font-medium leading-none tracking-[-0.01em] text-slate-600 group-hover:text-slate-950 dark:text-slate-300 dark:group-hover:text-white">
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

      {/* Desktop collapsed rail — frosted Liquid Glass surface aligned directly under the 72px navbar cap */}
      <div className="relative z-30 hidden w-[72px] shrink-0 md:block">
        <aside
          aria-label="Collapsed navigation rail"
          inert={isSidebarOpen}
          className="flex h-full w-[72px] flex-col border-r border-slate-200/80 bg-white/85 shadow-[inset_-1px_0_0_rgba(255,255,255,0.75)] backdrop-blur-2xl dark:border-white/10 dark:bg-[#090f1d]/85 dark:shadow-none"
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
        className={`fixed bottom-0 left-0 top-[64px] z-50 flex w-[88vw] max-w-[320px] flex-col border-r border-slate-200/85 bg-white/95 shadow-[0_24px_64px_-18px_rgba(15,23,42,0.24)] backdrop-blur-2xl transition-transform motion-reduce:transition-none dark:border-white/10 dark:bg-[#090f1d]/95 dark:shadow-[0_24px_64px_-16px_rgba(0,0,0,0.82)] md:w-[276px] md:max-w-[276px] ${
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
