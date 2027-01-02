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
  activeIcon: string;
  activeRow: string;
  activeText: string;
  activeBar: string;
  activeBadge: string;
};

// Soft, low-border blended liquid styling: icons float cleanly without heavy button-like outlines; active icon glows with its own color beside a thicker glowing indicator bar.
const TONES: Record<string, NavTone> = {
  dashboard: {
    idle: 'bg-transparent text-blue-600/85 ring-1 ring-inset ring-blue-400/[0.15] group-hover:bg-blue-500/[0.06] group-hover:ring-blue-400/35 dark:text-sky-400/90 dark:ring-sky-400/[0.12] dark:group-hover:bg-sky-400/[0.08] dark:group-hover:ring-sky-400/30',
    activeTile: 'bg-blue-500/[0.14] text-blue-600 ring-1 ring-inset ring-blue-400/55 shadow-[inset_0_1px_0_rgba(255,255,255,0.75),0_0_16px_-1px_rgba(59,130,246,0.52),0_4px_12px_-2px_rgba(59,130,246,0.34)] dark:bg-sky-400/[0.16] dark:text-sky-300 dark:ring-sky-400/55 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_0_20px_-1px_rgba(56,189,248,0.58),0_4px_14px_-2px_rgba(56,189,248,0.36)]',
    activeIcon: 'drop-shadow-[0_0_6px_rgba(59,130,246,0.68)] dark:drop-shadow-[0_0_8px_rgba(56,189,248,0.82)]',
    activeRow: 'bg-blue-500/[0.07] ring-1 ring-inset ring-blue-400/25 dark:bg-sky-400/[0.06] dark:ring-sky-400/25',
    activeText: 'text-blue-700 dark:text-sky-300',
    activeBar: 'bg-gradient-to-b from-blue-600 via-blue-500 to-sky-400 shadow-[0_0_12px_rgba(59,130,246,0.6)] dark:shadow-[0_0_14px_rgba(56,189,248,0.7)]',
    activeBadge: 'bg-blue-500/10 text-blue-700 dark:bg-sky-400/15 dark:text-sky-300',
  },
  workspace: {
    idle: 'bg-transparent text-indigo-600/85 ring-1 ring-inset ring-indigo-400/[0.15] group-hover:bg-indigo-500/[0.06] group-hover:ring-indigo-400/35 dark:text-indigo-400/90 dark:ring-indigo-400/[0.12] dark:group-hover:bg-indigo-400/[0.08] dark:group-hover:ring-indigo-400/30',
    activeTile: 'bg-indigo-500/[0.14] text-indigo-600 ring-1 ring-inset ring-indigo-400/55 shadow-[inset_0_1px_0_rgba(255,255,255,0.75),0_0_16px_-1px_rgba(99,102,241,0.52),0_4px_12px_-2px_rgba(99,102,241,0.34)] dark:bg-indigo-400/[0.16] dark:text-indigo-300 dark:ring-indigo-400/55 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_0_20px_-1px_rgba(129,140,248,0.58),0_4px_14px_-2px_rgba(129,140,248,0.36)]',
    activeIcon: 'drop-shadow-[0_0_6px_rgba(99,102,241,0.68)] dark:drop-shadow-[0_0_8px_rgba(129,140,248,0.82)]',
    activeRow: 'bg-indigo-500/[0.07] ring-1 ring-inset ring-indigo-400/25 dark:bg-indigo-400/[0.06] dark:ring-indigo-400/25',
    activeText: 'text-indigo-700 dark:text-indigo-300',
    activeBar: 'bg-gradient-to-b from-indigo-600 via-indigo-500 to-violet-400 shadow-[0_0_12px_rgba(99,102,241,0.6)] dark:shadow-[0_0_14px_rgba(129,140,248,0.7)]',
    activeBadge: 'bg-indigo-500/10 text-indigo-700 dark:bg-indigo-400/15 dark:text-indigo-300',
  },
  search: {
    idle: 'bg-transparent text-sky-600/85 ring-1 ring-inset ring-sky-400/[0.15] group-hover:bg-sky-500/[0.06] group-hover:ring-sky-400/35 dark:text-cyan-400/90 dark:ring-cyan-400/[0.12] dark:group-hover:bg-cyan-400/[0.08] dark:group-hover:ring-cyan-400/30',
    activeTile: 'bg-sky-500/[0.14] text-sky-600 ring-1 ring-inset ring-sky-400/55 shadow-[inset_0_1px_0_rgba(255,255,255,0.75),0_0_16px_-1px_rgba(14,165,233,0.52),0_4px_12px_-2px_rgba(14,165,233,0.34)] dark:bg-cyan-400/[0.16] dark:text-cyan-300 dark:ring-cyan-400/55 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_0_20px_-1px_rgba(34,211,238,0.58),0_4px_14px_-2px_rgba(34,211,238,0.36)]',
    activeIcon: 'drop-shadow-[0_0_6px_rgba(14,165,233,0.68)] dark:drop-shadow-[0_0_8px_rgba(34,211,238,0.82)]',
    activeRow: 'bg-sky-500/[0.07] ring-1 ring-inset ring-sky-400/25 dark:bg-cyan-400/[0.06] dark:ring-cyan-400/25',
    activeText: 'text-sky-700 dark:text-cyan-300',
    activeBar: 'bg-gradient-to-b from-sky-600 via-sky-500 to-cyan-400 shadow-[0_0_12px_rgba(14,165,233,0.6)] dark:shadow-[0_0_14px_rgba(34,211,238,0.7)]',
    activeBadge: 'bg-sky-500/10 text-sky-700 dark:bg-cyan-400/15 dark:text-cyan-300',
  },
  saved: {
    idle: 'bg-transparent text-amber-600/85 ring-1 ring-inset ring-amber-400/[0.18] group-hover:bg-amber-500/[0.06] group-hover:ring-amber-400/38 dark:text-amber-400/90 dark:ring-amber-400/[0.14] dark:group-hover:bg-amber-400/[0.08] dark:group-hover:ring-amber-400/32',
    activeTile: 'bg-amber-500/[0.15] text-amber-600 ring-1 ring-inset ring-amber-400/58 shadow-[inset_0_1px_0_rgba(255,255,255,0.75),0_0_16px_-1px_rgba(245,158,11,0.52),0_4px_12px_-2px_rgba(245,158,11,0.34)] dark:bg-amber-400/[0.16] dark:text-amber-300 dark:ring-amber-400/55 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_0_20px_-1px_rgba(251,191,36,0.56),0_4px_14px_-2px_rgba(251,191,36,0.34)]',
    activeIcon: 'drop-shadow-[0_0_6px_rgba(245,158,11,0.68)] dark:drop-shadow-[0_0_8px_rgba(251,191,36,0.8)]',
    activeRow: 'bg-amber-500/[0.07] ring-1 ring-inset ring-amber-400/25 dark:bg-amber-400/[0.06] dark:ring-amber-400/25',
    activeText: 'text-amber-700 dark:text-amber-300',
    activeBar: 'bg-gradient-to-b from-amber-500 via-amber-400 to-orange-400 shadow-[0_0_12px_rgba(245,158,11,0.6)] dark:shadow-[0_0_14px_rgba(251,191,36,0.7)]',
    activeBadge: 'bg-amber-500/10 text-amber-700 dark:bg-amber-400/15 dark:text-amber-300',
  },
  history: {
    idle: 'bg-transparent text-slate-600/85 ring-1 ring-inset ring-slate-400/[0.16] group-hover:bg-slate-500/[0.06] group-hover:ring-slate-400/35 dark:text-slate-300/85 dark:ring-slate-400/[0.12] dark:group-hover:bg-slate-400/[0.08] dark:group-hover:ring-slate-400/30',
    activeTile: 'bg-slate-500/[0.14] text-slate-700 ring-1 ring-inset ring-slate-400/55 shadow-[inset_0_1px_0_rgba(255,255,255,0.75),0_0_16px_-1px_rgba(100,116,139,0.46),0_4px_12px_-2px_rgba(100,116,139,0.3)] dark:bg-slate-400/[0.16] dark:text-slate-100 dark:ring-slate-300/50 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_0_20px_-1px_rgba(148,163,184,0.52),0_4px_14px_-2px_rgba(148,163,184,0.32)]',
    activeIcon: 'drop-shadow-[0_0_6px_rgba(100,116,139,0.6)] dark:drop-shadow-[0_0_8px_rgba(203,213,225,0.75)]',
    activeRow: 'bg-slate-500/[0.07] ring-1 ring-inset ring-slate-400/25 dark:bg-slate-400/[0.06] dark:ring-slate-400/25',
    activeText: 'text-slate-800 dark:text-slate-200',
    activeBar: 'bg-gradient-to-b from-slate-600 via-slate-500 to-blue-400 shadow-[0_0_12px_rgba(100,116,139,0.55)] dark:shadow-[0_0_14px_rgba(148,163,184,0.65)]',
    activeBadge: 'bg-slate-500/10 text-slate-700 dark:bg-slate-400/15 dark:text-slate-200',
  },
  chat: {
    idle: 'bg-transparent text-purple-600/85 ring-1 ring-inset ring-purple-400/[0.15] group-hover:bg-purple-500/[0.06] group-hover:ring-purple-400/35 dark:text-purple-400/90 dark:ring-purple-400/[0.12] dark:group-hover:bg-purple-400/[0.08] dark:group-hover:ring-purple-400/30',
    activeTile: 'bg-purple-500/[0.14] text-purple-600 ring-1 ring-inset ring-purple-400/55 shadow-[inset_0_1px_0_rgba(255,255,255,0.75),0_0_16px_-1px_rgba(168,85,247,0.52),0_4px_12px_-2px_rgba(168,85,247,0.34)] dark:bg-purple-400/[0.16] dark:text-purple-300 dark:ring-purple-400/55 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_0_20px_-1px_rgba(192,132,252,0.58),0_4px_14px_-2px_rgba(192,132,252,0.36)]',
    activeIcon: 'drop-shadow-[0_0_6px_rgba(168,85,247,0.68)] dark:drop-shadow-[0_0_8px_rgba(192,132,252,0.82)]',
    activeRow: 'bg-purple-500/[0.07] ring-1 ring-inset ring-purple-400/25 dark:bg-purple-400/[0.06] dark:ring-purple-400/25',
    activeText: 'text-purple-700 dark:text-purple-300',
    activeBar: 'bg-gradient-to-b from-purple-600 via-purple-500 to-fuchsia-400 shadow-[0_0_12px_rgba(168,85,247,0.6)] dark:shadow-[0_0_14px_rgba(192,132,252,0.7)]',
    activeBadge: 'bg-purple-500/10 text-purple-700 dark:bg-purple-400/15 dark:text-purple-300',
  },
  graph: {
    idle: 'bg-transparent text-emerald-600/85 ring-1 ring-inset ring-emerald-400/[0.15] group-hover:bg-emerald-500/[0.06] group-hover:ring-emerald-400/35 dark:text-emerald-400/90 dark:ring-emerald-400/[0.12] dark:group-hover:bg-emerald-400/[0.08] dark:group-hover:ring-emerald-400/30',
    activeTile: 'bg-emerald-500/[0.14] text-emerald-600 ring-1 ring-inset ring-emerald-400/55 shadow-[inset_0_1px_0_rgba(255,255,255,0.75),0_0_16px_-1px_rgba(16,185,129,0.52),0_4px_12px_-2px_rgba(16,185,129,0.34)] dark:bg-emerald-400/[0.16] dark:text-emerald-300 dark:ring-emerald-400/55 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_0_20px_-1px_rgba(52,211,153,0.58),0_4px_14px_-2px_rgba(52,211,153,0.36)]',
    activeIcon: 'drop-shadow-[0_0_6px_rgba(16,185,129,0.68)] dark:drop-shadow-[0_0_8px_rgba(52,211,153,0.82)]',
    activeRow: 'bg-emerald-500/[0.07] ring-1 ring-inset ring-emerald-400/25 dark:bg-emerald-400/[0.06] dark:ring-emerald-400/25',
    activeText: 'text-emerald-700 dark:text-emerald-300',
    activeBar: 'bg-gradient-to-b from-emerald-600 via-emerald-500 to-teal-400 shadow-[0_0_12px_rgba(16,185,129,0.6)] dark:shadow-[0_0_14px_rgba(52,211,153,0.7)]',
    activeBadge: 'bg-emerald-500/10 text-emerald-700 dark:bg-emerald-400/15 dark:text-emerald-300',
  },
  compare: {
    idle: 'bg-transparent text-rose-600/85 ring-1 ring-inset ring-rose-400/[0.15] group-hover:bg-rose-500/[0.06] group-hover:ring-rose-400/35 dark:text-rose-400/90 dark:ring-rose-400/[0.12] dark:group-hover:bg-rose-400/[0.08] dark:group-hover:ring-rose-400/30',
    activeTile: 'bg-rose-500/[0.14] text-rose-600 ring-1 ring-inset ring-rose-400/55 shadow-[inset_0_1px_0_rgba(255,255,255,0.75),0_0_16px_-1px_rgba(244,63,94,0.52),0_4px_12px_-2px_rgba(244,63,94,0.34)] dark:bg-rose-400/[0.16] dark:text-rose-300 dark:ring-rose-400/55 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_0_20px_-1px_rgba(251,113,133,0.58),0_4px_14px_-2px_rgba(251,113,133,0.36)]',
    activeIcon: 'drop-shadow-[0_0_6px_rgba(244,63,94,0.68)] dark:drop-shadow-[0_0_8px_rgba(251,113,133,0.82)]',
    activeRow: 'bg-rose-500/[0.07] ring-1 ring-inset ring-rose-400/25 dark:bg-rose-400/[0.06] dark:ring-rose-400/25',
    activeText: 'text-rose-700 dark:text-rose-300',
    activeBar: 'bg-gradient-to-b from-rose-600 via-rose-500 to-pink-400 shadow-[0_0_12px_rgba(244,63,94,0.6)] dark:shadow-[0_0_14px_rgba(251,113,133,0.7)]',
    activeBadge: 'bg-rose-500/10 text-rose-700 dark:bg-rose-400/15 dark:text-rose-300',
  },
  literature: {
    idle: 'bg-transparent text-teal-600/85 ring-1 ring-inset ring-teal-400/[0.15] group-hover:bg-teal-500/[0.06] group-hover:ring-teal-400/35 dark:text-teal-400/90 dark:ring-teal-400/[0.12] dark:group-hover:bg-teal-400/[0.08] dark:group-hover:ring-teal-400/30',
    activeTile: 'bg-teal-500/[0.14] text-teal-600 ring-1 ring-inset ring-teal-400/55 shadow-[inset_0_1px_0_rgba(255,255,255,0.75),0_0_16px_-1px_rgba(20,184,166,0.52),0_4px_12px_-2px_rgba(20,184,166,0.34)] dark:bg-teal-400/[0.16] dark:text-teal-300 dark:ring-teal-400/55 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_0_20px_-1px_rgba(45,212,191,0.58),0_4px_14px_-2px_rgba(45,212,191,0.36)]',
    activeIcon: 'drop-shadow-[0_0_6px_rgba(20,184,166,0.68)] dark:drop-shadow-[0_0_8px_rgba(45,212,191,0.82)]',
    activeRow: 'bg-teal-500/[0.07] ring-1 ring-inset ring-teal-400/25 dark:bg-teal-400/[0.06] dark:ring-teal-400/25',
    activeText: 'text-teal-700 dark:text-teal-300',
    activeBar: 'bg-gradient-to-b from-teal-600 via-teal-500 to-emerald-400 shadow-[0_0_12px_rgba(20,184,166,0.6)] dark:shadow-[0_0_14px_rgba(45,212,191,0.7)]',
    activeBadge: 'bg-teal-500/10 text-teal-700 dark:bg-teal-400/15 dark:text-teal-300',
  },
  gaps: {
    idle: 'bg-transparent text-orange-600/85 ring-1 ring-inset ring-orange-400/[0.15] group-hover:bg-orange-500/[0.06] group-hover:ring-orange-400/35 dark:text-orange-400/90 dark:ring-orange-400/[0.12] dark:group-hover:bg-orange-400/[0.08] dark:group-hover:ring-orange-400/30',
    activeTile: 'bg-orange-500/[0.14] text-orange-600 ring-1 ring-inset ring-orange-400/55 shadow-[inset_0_1px_0_rgba(255,255,255,0.75),0_0_16px_-1px_rgba(249,115,22,0.52),0_4px_12px_-2px_rgba(249,115,22,0.34)] dark:bg-orange-400/[0.16] dark:text-orange-300 dark:ring-orange-400/55 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_0_20px_-1px_rgba(251,146,60,0.58),0_4px_14px_-2px_rgba(251,146,60,0.36)]',
    activeIcon: 'drop-shadow-[0_0_6px_rgba(249,115,22,0.68)] dark:drop-shadow-[0_0_8px_rgba(251,146,60,0.82)]',
    activeRow: 'bg-orange-500/[0.07] ring-1 ring-inset ring-orange-400/25 dark:bg-orange-400/[0.06] dark:ring-orange-400/25',
    activeText: 'text-orange-700 dark:text-orange-300',
    activeBar: 'bg-gradient-to-b from-orange-600 via-orange-500 to-rose-400 shadow-[0_0_12px_rgba(249,115,22,0.6)] dark:shadow-[0_0_14px_rgba(251,146,60,0.7)]',
    activeBadge: 'bg-orange-500/10 text-orange-700 dark:bg-orange-400/15 dark:text-orange-300',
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
                        : 'bg-transparent text-slate-700 hover:bg-slate-100/65 hover:text-slate-950 dark:text-slate-200 dark:hover:bg-white/[0.04] dark:hover:text-white'
                    }`}
                  >
                    {isActive && (
                      <motion.span
                        layoutId={`sidebar-active-bar-${surfaceId}`}
                        aria-hidden="true"
                        transition={reduceMotion ? { duration: 0 } : { type: 'spring', stiffness: 450, damping: 36 }}
                        className={`pointer-events-none absolute inset-y-1.5 left-0 w-[5px] rounded-r-full ${tone.activeBar}`}
                      />
                    )}
                    <span
                      className={`grid size-8 shrink-0 place-items-center rounded-[10px] transition-[background-color,color,box-shadow,transform] duration-150 ${
                        isActive ? tone.activeTile : tone.idle
                      }`}
                    >
                      <Icon className={`size-[17px] transition-[filter] duration-150 ${isActive ? `stroke-[2.2] ${tone.activeIcon}` : 'stroke-[1.9]'}`} />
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
                                : 'bg-slate-200/80 text-slate-700 dark:bg-white/10 dark:text-slate-200'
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
          className="group flex h-[clamp(44px,calc(10dvh-26px),52px)] w-full items-center gap-3 rounded-xl border border-slate-200/60 bg-white/60 px-2.5 text-left text-slate-700 transition-[background-color,border-color,color,transform] duration-150 hover:border-indigo-200/80 hover:bg-white/90 hover:text-slate-950 active:scale-[0.985] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/60 dark:border-white/[0.07] dark:bg-white/[0.025] dark:text-slate-200 dark:hover:border-sky-400/25 dark:hover:bg-white/[0.06] dark:hover:text-white"
        >
          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-[10px] bg-transparent text-indigo-600/85 ring-1 ring-inset ring-indigo-400/[0.15] group-hover:bg-indigo-500/[0.06] group-hover:ring-indigo-400/35 dark:text-indigo-300/90 dark:ring-indigo-400/[0.12]">
            <UserRound className="size-[17px] stroke-[1.9]" />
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
                        className={`pointer-events-none absolute -left-1.5 top-2 h-7 w-[5px] rounded-r-full ${tone.activeBar}`}
                      />
                    )}
                    <span
                      className={`relative grid size-9 place-items-center rounded-xl transition-[background-color,color,box-shadow,transform] duration-150 ${
                        isActive ? tone.activeTile : tone.idle
                      }`}
                    >
                      <Icon className={`size-[18px] transition-[filter] duration-150 ${isActive ? `stroke-[2.2] ${tone.activeIcon}` : 'stroke-[1.9]'}`} />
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
          <span className="grid size-9 place-items-center rounded-xl bg-transparent text-indigo-600/85 ring-1 ring-inset ring-indigo-400/[0.15] transition-[background-color,color,box-shadow] duration-150 group-hover:bg-indigo-500/[0.06] group-hover:ring-indigo-400/35 dark:text-indigo-300/90 dark:ring-indigo-400/[0.12] dark:group-hover:bg-indigo-400/[0.08] dark:group-hover:ring-indigo-400/30">
            <UserRound className="size-[18px] stroke-[1.9]" />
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
