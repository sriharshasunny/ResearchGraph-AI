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
  idle: string;
  activeTile: string;
  activeRow: string;
  activeText: string;
  activeBar: string;
  activeBadge: string;
};

const TONES: Record<string, NavTone> = {
  dashboard: {
    idle: 'bg-gradient-to-br from-blue-500/[0.14] via-sky-400/[0.08] to-white/60 text-blue-600 ring-1 ring-inset ring-blue-500/[0.18] shadow-[inset_0_1px_0_rgba(255,255,255,0.75)] group-hover:from-blue-500/[0.22] group-hover:to-sky-400/[0.14] group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_4px_12px_-4px_rgba(37,99,235,0.38)] dark:from-blue-400/[0.20] dark:via-sky-500/[0.10] dark:to-white/[0.02] dark:text-sky-400 dark:ring-sky-400/[0.24] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.12)]',
    activeTile: 'bg-gradient-to-br from-blue-500 via-blue-600 to-indigo-600 text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.42),0_6px_14px_-4px_rgba(37,99,235,0.58)]',
    activeRow: 'bg-gradient-to-r from-blue-500/[0.11] via-sky-400/[0.06] to-transparent ring-1 ring-inset ring-blue-400/30 dark:from-blue-500/[0.18] dark:via-sky-400/[0.08] dark:ring-sky-400/25',
    activeText: 'text-blue-700 dark:text-sky-300',
    activeBar: 'bg-gradient-to-b from-blue-500 to-indigo-600 shadow-[0_0_8px_rgba(37,99,235,0.5)] dark:from-sky-400 dark:to-blue-500',
    activeBadge: 'bg-blue-600 text-white dark:bg-sky-400 dark:text-slate-950',
  },
  workspace: {
    idle: 'bg-gradient-to-br from-indigo-500/[0.14] via-violet-400/[0.08] to-white/60 text-indigo-600 ring-1 ring-inset ring-indigo-500/[0.18] shadow-[inset_0_1px_0_rgba(255,255,255,0.75)] group-hover:from-indigo-500/[0.22] group-hover:to-violet-400/[0.14] group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_4px_12px_-4px_rgba(79,70,229,0.38)] dark:from-indigo-400/[0.20] dark:via-violet-500/[0.10] dark:to-white/[0.02] dark:text-indigo-400 dark:ring-indigo-400/[0.24] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.12)]',
    activeTile: 'bg-gradient-to-br from-indigo-500 via-indigo-600 to-violet-600 text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.42),0_6px_14px_-4px_rgba(79,70,229,0.58)]',
    activeRow: 'bg-gradient-to-r from-indigo-500/[0.11] via-violet-400/[0.06] to-transparent ring-1 ring-inset ring-indigo-400/30 dark:from-indigo-500/[0.18] dark:via-violet-400/[0.08] dark:ring-indigo-400/25',
    activeText: 'text-indigo-700 dark:text-indigo-300',
    activeBar: 'bg-gradient-to-b from-indigo-500 to-violet-600 shadow-[0_0_8px_rgba(79,70,229,0.5)] dark:from-indigo-400 dark:to-violet-500',
    activeBadge: 'bg-indigo-600 text-white dark:bg-indigo-400 dark:text-slate-950',
  },
  search: {
    idle: 'bg-gradient-to-br from-sky-500/[0.15] via-cyan-400/[0.09] to-white/60 text-sky-600 ring-1 ring-inset ring-sky-500/[0.20] shadow-[inset_0_1px_0_rgba(255,255,255,0.75)] group-hover:from-sky-500/[0.24] group-hover:to-cyan-400/[0.15] group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_4px_12px_-4px_rgba(2,132,199,0.38)] dark:from-sky-400/[0.20] dark:via-cyan-500/[0.10] dark:to-white/[0.02] dark:text-cyan-400 dark:ring-cyan-400/[0.24] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.12)]',
    activeTile: 'bg-gradient-to-br from-sky-400 via-sky-500 to-cyan-600 text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.42),0_6px_14px_-4px_rgba(2,132,199,0.58)]',
    activeRow: 'bg-gradient-to-r from-sky-500/[0.12] via-cyan-400/[0.06] to-transparent ring-1 ring-inset ring-sky-400/30 dark:from-sky-500/[0.18] dark:via-cyan-400/[0.08] dark:ring-cyan-400/25',
    activeText: 'text-sky-700 dark:text-cyan-300',
    activeBar: 'bg-gradient-to-b from-sky-400 to-cyan-600 shadow-[0_0_8px_rgba(14,165,233,0.5)]',
    activeBadge: 'bg-sky-600 text-white dark:bg-cyan-400 dark:text-slate-950',
  },
  saved: {
    idle: 'bg-gradient-to-br from-amber-500/[0.16] via-orange-400/[0.08] to-white/60 text-amber-600 ring-1 ring-inset ring-amber-500/[0.22] shadow-[inset_0_1px_0_rgba(255,255,255,0.75)] group-hover:from-amber-500/[0.25] group-hover:to-orange-400/[0.14] group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_4px_12px_-4px_rgba(217,119,6,0.38)] dark:from-amber-400/[0.20] dark:via-orange-500/[0.10] dark:to-white/[0.02] dark:text-amber-400 dark:ring-amber-400/[0.26] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.12)]',
    activeTile: 'bg-gradient-to-br from-amber-400 via-amber-500 to-orange-500 text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.42),0_6px_14px_-4px_rgba(217,119,6,0.58)]',
    activeRow: 'bg-gradient-to-r from-amber-500/[0.12] via-orange-400/[0.06] to-transparent ring-1 ring-inset ring-amber-400/35 dark:from-amber-500/[0.18] dark:via-orange-400/[0.08] dark:ring-amber-400/25',
    activeText: 'text-amber-700 dark:text-amber-300',
    activeBar: 'bg-gradient-to-b from-amber-400 to-orange-500 shadow-[0_0_8px_rgba(245,158,11,0.5)]',
    activeBadge: 'bg-amber-500 text-white dark:bg-amber-400 dark:text-slate-950',
  },
  history: {
    idle: 'bg-gradient-to-br from-slate-500/[0.15] via-blue-400/[0.08] to-white/60 text-slate-600 ring-1 ring-inset ring-slate-500/[0.20] shadow-[inset_0_1px_0_rgba(255,255,255,0.75)] group-hover:from-slate-500/[0.23] group-hover:to-blue-400/[0.14] group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_4px_12px_-4px_rgba(71,85,105,0.34)] dark:from-slate-400/[0.20] dark:via-blue-400/[0.10] dark:to-white/[0.02] dark:text-slate-300 dark:ring-slate-400/[0.24] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.12)]',
    activeTile: 'bg-gradient-to-br from-slate-500 via-slate-600 to-blue-700 text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.42),0_6px_14px_-4px_rgba(71,85,105,0.55)]',
    activeRow: 'bg-gradient-to-r from-slate-500/[0.12] via-blue-400/[0.06] to-transparent ring-1 ring-inset ring-slate-400/35 dark:from-slate-400/[0.18] dark:via-blue-400/[0.08] dark:ring-slate-400/25',
    activeText: 'text-slate-800 dark:text-slate-200',
    activeBar: 'bg-gradient-to-b from-slate-500 to-blue-700 shadow-[0_0_8px_rgba(71,85,105,0.45)] dark:from-slate-300 dark:to-sky-400',
    activeBadge: 'bg-slate-600 text-white dark:bg-slate-300 dark:text-slate-950',
  },
  chat: {
    idle: 'bg-gradient-to-br from-purple-500/[0.15] via-fuchsia-400/[0.08] to-white/60 text-purple-600 ring-1 ring-inset ring-purple-500/[0.20] shadow-[inset_0_1px_0_rgba(255,255,255,0.75)] group-hover:from-purple-500/[0.24] group-hover:to-fuchsia-400/[0.14] group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_4px_12px_-4px_rgba(147,51,234,0.38)] dark:from-purple-400/[0.20] dark:via-fuchsia-500/[0.10] dark:to-white/[0.02] dark:text-purple-400 dark:ring-purple-400/[0.24] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.12)]',
    activeTile: 'bg-gradient-to-br from-purple-500 via-purple-600 to-fuchsia-600 text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.42),0_6px_14px_-4px_rgba(147,51,234,0.58)]',
    activeRow: 'bg-gradient-to-r from-purple-500/[0.11] via-fuchsia-400/[0.06] to-transparent ring-1 ring-inset ring-purple-400/30 dark:from-purple-500/[0.18] dark:via-fuchsia-400/[0.08] dark:ring-purple-400/25',
    activeText: 'text-purple-700 dark:text-purple-300',
    activeBar: 'bg-gradient-to-b from-purple-500 to-fuchsia-600 shadow-[0_0_8px_rgba(147,51,234,0.5)]',
    activeBadge: 'bg-purple-600 text-white dark:bg-purple-400 dark:text-slate-950',
  },
  graph: {
    idle: 'bg-gradient-to-br from-emerald-500/[0.15] via-green-400/[0.08] to-white/60 text-emerald-600 ring-1 ring-inset ring-emerald-500/[0.20] shadow-[inset_0_1px_0_rgba(255,255,255,0.75)] group-hover:from-emerald-500/[0.24] group-hover:to-green-400/[0.14] group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_4px_12px_-4px_rgba(5,150,105,0.38)] dark:from-emerald-400/[0.20] dark:via-green-500/[0.10] dark:to-white/[0.02] dark:text-emerald-400 dark:ring-emerald-400/[0.24] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.12)]',
    activeTile: 'bg-gradient-to-br from-emerald-400 via-emerald-500 to-green-600 text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.42),0_6px_14px_-4px_rgba(5,150,105,0.58)]',
    activeRow: 'bg-gradient-to-r from-emerald-500/[0.11] via-green-400/[0.06] to-transparent ring-1 ring-inset ring-emerald-400/30 dark:from-emerald-500/[0.18] dark:via-green-400/[0.08] dark:ring-emerald-400/25',
    activeText: 'text-emerald-700 dark:text-emerald-300',
    activeBar: 'bg-gradient-to-b from-emerald-400 to-green-600 shadow-[0_0_8px_rgba(16,185,129,0.5)]',
    activeBadge: 'bg-emerald-600 text-white dark:bg-emerald-400 dark:text-slate-950',
  },
  compare: {
    idle: 'bg-gradient-to-br from-rose-500/[0.14] via-pink-400/[0.08] to-white/60 text-rose-600 ring-1 ring-inset ring-rose-500/[0.20] shadow-[inset_0_1px_0_rgba(255,255,255,0.75)] group-hover:from-rose-500/[0.23] group-hover:to-pink-400/[0.14] group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_4px_12px_-4px_rgba(225,29,72,0.36)] dark:from-rose-400/[0.20] dark:via-pink-500/[0.10] dark:to-white/[0.02] dark:text-rose-400 dark:ring-rose-400/[0.24] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.12)]',
    activeTile: 'bg-gradient-to-br from-rose-500 via-rose-500 to-pink-600 text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.42),0_6px_14px_-4px_rgba(225,29,72,0.56)]',
    activeRow: 'bg-gradient-to-r from-rose-500/[0.11] via-pink-400/[0.06] to-transparent ring-1 ring-inset ring-rose-400/30 dark:from-rose-500/[0.18] dark:via-pink-400/[0.08] dark:ring-rose-400/25',
    activeText: 'text-rose-700 dark:text-rose-300',
    activeBar: 'bg-gradient-to-b from-rose-500 to-pink-600 shadow-[0_0_8px_rgba(225,29,72,0.5)]',
    activeBadge: 'bg-rose-600 text-white dark:bg-rose-400 dark:text-slate-950',
  },
  literature: {
    idle: 'bg-gradient-to-br from-teal-500/[0.15] via-cyan-400/[0.08] to-white/60 text-teal-600 ring-1 ring-inset ring-teal-500/[0.20] shadow-[inset_0_1px_0_rgba(255,255,255,0.75)] group-hover:from-teal-500/[0.24] group-hover:to-cyan-400/[0.14] group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_4px_12px_-4px_rgba(13,148,136,0.38)] dark:from-teal-400/[0.20] dark:via-cyan-500/[0.10] dark:to-white/[0.02] dark:text-teal-400 dark:ring-teal-400/[0.24] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.12)]',
    activeTile: 'bg-gradient-to-br from-teal-400 via-teal-500 to-emerald-600 text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.42),0_6px_14px_-4px_rgba(13,148,136,0.58)]',
    activeRow: 'bg-gradient-to-r from-teal-500/[0.11] via-cyan-400/[0.06] to-transparent ring-1 ring-inset ring-teal-400/30 dark:from-teal-500/[0.18] dark:via-cyan-400/[0.08] dark:ring-teal-400/25',
    activeText: 'text-teal-700 dark:text-teal-300',
    activeBar: 'bg-gradient-to-b from-teal-400 to-emerald-600 shadow-[0_0_8px_rgba(20,184,166,0.5)]',
    activeBadge: 'bg-teal-600 text-white dark:bg-teal-400 dark:text-slate-950',
  },
  gaps: {
    idle: 'bg-gradient-to-br from-orange-500/[0.15] via-red-400/[0.08] to-white/60 text-orange-600 ring-1 ring-inset ring-orange-500/[0.20] shadow-[inset_0_1px_0_rgba(255,255,255,0.75)] group-hover:from-orange-500/[0.24] group-hover:to-red-400/[0.14] group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_4px_12px_-4px_rgba(234,88,12,0.38)] dark:from-orange-400/[0.20] dark:via-red-500/[0.10] dark:to-white/[0.02] dark:text-orange-400 dark:ring-orange-400/[0.24] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.12)]',
    activeTile: 'bg-gradient-to-br from-orange-500 via-orange-500 to-red-500 text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.42),0_6px_14px_-4px_rgba(234,88,12,0.58)]',
    activeRow: 'bg-gradient-to-r from-orange-500/[0.11] via-red-400/[0.06] to-transparent ring-1 ring-inset ring-orange-400/30 dark:from-orange-500/[0.18] dark:via-red-400/[0.08] dark:ring-orange-400/25',
    activeText: 'text-orange-700 dark:text-orange-300',
    activeBar: 'bg-gradient-to-b from-orange-500 to-red-500 shadow-[0_0_8px_rgba(234,88,12,0.5)]',
    activeBadge: 'bg-orange-600 text-white dark:bg-orange-400 dark:text-slate-950',
  },
};

const navGroups = [
  {
    group: 'Overview & Library',
    items: [
      { id: 'dashboard', label: 'Home', rail: 'Home', description: 'Dashboard & overview', icon: Home },
      { id: 'workspace', label: 'Workspace', rail: 'Workspace', description: 'Projects, upload & chat', icon: FolderKanban },
      { id: 'search', label: 'Search', rail: 'Search', description: 'Find papers & authors', icon: Search },
      { id: 'saved', label: 'Saved', rail: 'Saved', description: 'Your saved papers', icon: Bookmark },
      { id: 'history', label: 'History', rail: 'History', description: 'Recent activity', icon: Clock3 },
    ],
  },
  {
    group: 'Research Intelligence',
    items: [
      { id: 'chat', label: 'Chat', rail: 'Chat', description: 'Grounded RAG assistant', icon: MessageSquare },
      { id: 'graph', label: 'Graph', rail: 'Graph', description: 'Neo4j knowledge explorer', icon: Network },
      { id: 'compare', label: 'Compare', rail: 'Compare', description: 'Compare methods & results', icon: GitCompare },
      { id: 'literature', label: 'Review', rail: 'Review', description: 'Literature synthesis', icon: BookOpen },
      { id: 'gaps', label: 'Gaps', rail: 'Gaps', description: 'Candidate research gaps', icon: Activity },
    ],
  },
] as const;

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
        <div className="flex flex-col gap-3 px-3">
          {navGroups.map(({ group, items }, groupIndex) => (
            <div
              key={group}
              className={`flex flex-col gap-0.5 ${
                groupIndex > 0 ? 'border-t border-slate-200/75 pt-3 dark:border-white/[0.07]' : ''
              }`}
            >
              <p className="px-2.5 pb-1.5 text-[10px] font-bold uppercase tracking-[0.14em] text-slate-400 dark:text-slate-500">
                {group}
              </p>
              {items.map(({ id, label, description, icon: Icon }) => {
                const isActive =
                  activePage === id ||
                  (id === 'workspace' && activePage === 'papers') ||
                  (id === 'search' && activePage === 'details');
                const badgeText = id === 'workspace' ? `${workspaces.length}` : undefined;
                const tone = TONES[id] ?? TONES.dashboard;
                return (
                  <button
                    key={id}
                    type="button"
                    onClick={() => handleNavClick(id)}
                    aria-label={label}
                    aria-current={isActive ? 'page' : undefined}
                    className={`group relative flex h-[clamp(44px,calc(10dvh-26px),52px)] w-full items-center gap-3 rounded-xl px-2.5 text-left transition-[background-color,color,transform,box-shadow] duration-150 active:scale-[0.985] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/60 focus-visible:ring-offset-1 focus-visible:ring-offset-white dark:focus-visible:ring-offset-[#081020] ${
                      isActive
                        ? `${tone.activeRow} ${tone.activeText}`
                        : 'bg-transparent text-slate-700 hover:bg-slate-100/80 hover:text-slate-950 dark:text-slate-200 dark:hover:bg-white/[0.05] dark:hover:text-white'
                    }`}
                  >
                    {isActive && (
                      <motion.span
                        layoutId={`sidebar-active-bar-${surfaceId}`}
                        aria-hidden="true"
                        transition={reduceMotion ? { duration: 0 } : { type: 'spring', stiffness: 450, damping: 36 }}
                        className={`pointer-events-none absolute inset-y-2.5 left-0 w-[3.5px] rounded-r-full ${tone.activeBar}`}
                      />
                    )}
                    <span
                      className={`grid size-8 shrink-0 place-items-center rounded-[10px] backdrop-blur-md transition-[background-color,color,box-shadow,transform] duration-150 ${
                        isActive ? tone.activeTile : tone.idle
                      }`}
                    >
                      <Icon className="size-[17px] stroke-[1.95]" />
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className={`truncate text-[13px] font-semibold leading-tight ${isActive ? tone.activeText : 'text-slate-800 dark:text-slate-100'}`}>
                          {label}
                        </span>
                        {badgeText && (
                          <span
                            className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-bold tabular-nums leading-none ${
                              isActive
                                ? tone.activeBadge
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
                  </button>
                );
              })}
            </div>
          ))}
        </div>
      </nav>

      <div className="shrink-0 border-t border-slate-200/75 bg-slate-50/70 px-3 py-2.5 dark:border-white/[0.07] dark:bg-white/[0.02]">
        <p className="px-2.5 pb-1.5 text-[10px] font-bold uppercase tracking-[0.14em] text-slate-400 dark:text-slate-500">
          Account
        </p>
        <button
          type="button"
          onClick={() => {
            setIsProfileOpen(true);
            closeSidebar();
          }}
          aria-label="Account profile"
          className="group flex h-[clamp(44px,calc(10dvh-26px),52px)] w-full items-center gap-3 rounded-xl border border-slate-200/70 bg-white/80 px-2.5 text-left text-slate-700 shadow-[0_1px_2px_rgba(15,23,42,0.03)] transition-[background-color,border-color,color,transform] duration-150 hover:border-indigo-200/80 hover:bg-white hover:text-slate-950 active:scale-[0.985] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/60 dark:border-white/[0.08] dark:bg-white/[0.03] dark:text-slate-200 dark:hover:border-sky-400/25 dark:hover:bg-white/[0.07] dark:hover:text-white"
        >
          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-[10px] bg-gradient-to-br from-indigo-500/[0.15] via-blue-400/[0.08] to-white/60 text-indigo-600 ring-1 ring-inset ring-indigo-500/[0.20] shadow-[inset_0_1px_0_rgba(255,255,255,0.75)] backdrop-blur-md dark:from-indigo-400/[0.20] dark:via-sky-500/[0.10] dark:to-white/[0.02] dark:text-indigo-300 dark:ring-indigo-400/[0.26]">
            <UserRound className="size-[17px] stroke-[1.95]" />
          </span>
          <div className="min-w-0 flex-1">
            <span className="block truncate text-[13px] font-semibold text-slate-900 dark:text-slate-100">
              Account
            </span>
            <span className="mt-0.5 block truncate text-[11px] text-slate-500 dark:text-slate-400">
              Profile &amp; Workspace
            </span>
          </div>
          <ChevronRight className="ml-auto h-4 w-4 shrink-0 text-slate-400 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-indigo-600 dark:text-slate-500 dark:group-hover:text-indigo-300" />
        </button>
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
                groupIndex > 0 ? 'border-t border-slate-200/70 pt-2.5 dark:border-white/[0.07]' : ''
              }`}
            >
              {items.map(({ id, label, rail, icon: Icon }) => {
                const isActive =
                  activePage === id ||
                  (id === 'workspace' && activePage === 'papers') ||
                  (id === 'search' && activePage === 'details');
                const tone = TONES[id] ?? TONES.dashboard;
                return (
                  <button
                    key={id}
                    type="button"
                    title={label}
                    onClick={() => handleNavClick(id)}
                    aria-label={label}
                    aria-current={isActive ? 'page' : undefined}
                    className="group relative mx-auto flex w-full flex-col items-center justify-center rounded-xl py-1 transition-transform duration-150 active:scale-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40"
                  >
                    {isActive && (
                      <motion.span
                        layoutId="compact-nav-bar"
                        transition={reduceMotion ? { duration: 0 } : { type: 'spring', stiffness: 500, damping: 38 }}
                        aria-hidden="true"
                        className={`pointer-events-none absolute -left-1.5 top-2.5 h-6 w-[3px] rounded-r-full ${tone.activeBar}`}
                      />
                    )}
                    <span
                      className={`relative grid size-9 place-items-center rounded-xl backdrop-blur-md transition-[background-color,color,box-shadow,transform] duration-150 ${
                        isActive ? tone.activeTile : tone.idle
                      }`}
                    >
                      <Icon className="size-[18px] stroke-[1.95]" />
                    </span>
                    <span
                      className={`mt-1 block max-w-full truncate text-[10px] leading-none tracking-[-0.01em] ${
                        isActive
                          ? `font-bold ${tone.activeText}`
                          : 'font-medium text-slate-600 group-hover:text-slate-900 dark:text-slate-400 dark:group-hover:text-slate-100'
                      }`}
                    >
                      {rail}
                    </span>
                  </button>
                );
              })}
            </div>
          ))}
        </div>
      </nav>
      <div className="shrink-0 border-t border-slate-200/70 px-1.5 py-2.5 dark:border-white/[0.07]">
        <button
          type="button"
          title="Account profile"
          onClick={() => setIsProfileOpen(true)}
          aria-label="Account profile"
          className="group mx-auto flex w-full flex-col items-center justify-center rounded-xl py-1 transition-transform duration-150 active:scale-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40"
        >
          <span className="grid size-9 place-items-center rounded-xl bg-gradient-to-br from-indigo-500/[0.15] via-blue-400/[0.08] to-white/60 text-indigo-600 ring-1 ring-inset ring-indigo-500/[0.20] shadow-[inset_0_1px_0_rgba(255,255,255,0.75)] backdrop-blur-md transition-[background-color,color,box-shadow] duration-150 group-hover:from-indigo-500/[0.24] group-hover:to-blue-400/[0.14] dark:from-indigo-400/[0.20] dark:via-sky-500/[0.10] dark:to-white/[0.02] dark:text-indigo-300 dark:ring-indigo-400/[0.26]">
            <UserRound className="size-[18px] stroke-[1.95]" />
          </span>
          <span className="mt-1 block text-[10px] font-medium leading-none text-slate-600 group-hover:text-slate-900 dark:text-slate-400 dark:group-hover:text-slate-100">
            Profile
          </span>
        </button>
      </div>
    </>
  );

  return (
    <>
      {/* Separate backdrop overlay behind the navigation drawer */}
      <div
        aria-hidden="true"
        onClick={closeSidebar}
        className={`fixed inset-x-0 bottom-0 top-[64px] z-40 bg-slate-950/25 backdrop-blur-[2px] transition-opacity duration-200 motion-reduce:transition-none dark:bg-slate-950/55 ${
          isSidebarOpen ? 'pointer-events-auto opacity-100' : 'pointer-events-none opacity-0'
        }`}
      />

      {/* Desktop collapsed rail — seamless pure surface aligned directly under the 72px navbar toggle cap */}
      <div className="relative z-30 hidden w-[72px] shrink-0 md:block">
        <aside
          aria-label="Collapsed navigation rail"
          inert={isSidebarOpen}
          className="flex h-full w-[72px] flex-col border-r border-slate-200/75 bg-white dark:border-white/[0.07] dark:bg-[#090f1d]"
        >
          {renderCollapsedRail()}
        </aside>
      </div>

      {/* Unified expandable navigation drawer — transform-based slide */}
      <aside
        id="primary-sidebar-drawer"
        aria-label="Primary navigation drawer"
        aria-hidden={!isSidebarOpen}
        inert={!isSidebarOpen}
        className={`fixed bottom-0 left-0 top-[64px] z-50 flex w-[88vw] max-w-[320px] flex-col border-r border-slate-200/80 bg-white shadow-[0_24px_64px_-18px_rgba(15,23,42,0.22)] transition-transform motion-reduce:transition-none dark:border-white/[0.08] dark:bg-[#090f1d] dark:shadow-[0_24px_64px_-16px_rgba(0,0,0,0.78)] md:w-[276px] md:max-w-[276px] ${
          isSidebarOpen ? 'translate-x-0 duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]' : 'pointer-events-none -translate-x-full duration-200 ease-[cubic-bezier(0.4,0,0.6,1)]'
        }`}
      >
        {renderExpandedContent('drawer')}
      </aside>

      <ProfileModal isOpen={isProfileOpen} onClose={() => setIsProfileOpen(false)} />
    </>
  );
};
