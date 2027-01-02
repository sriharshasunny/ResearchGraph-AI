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

// Clean blended liquid-border glass styling: neutral translucent icon tiles with delicate per-item colored liquid borders.
const TONES: Record<string, NavTone> = {
  dashboard: {
    idle: 'bg-white/60 text-blue-600/85 ring-1 ring-inset ring-blue-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_1px_2px_rgba(15,23,42,0.04)] group-hover:bg-blue-50/50 group-hover:ring-blue-500/55 group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_3px_10px_-4px_rgba(37,99,235,0.28)] dark:bg-white/[0.025] dark:text-sky-400/90 dark:ring-sky-400/25 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.10)] dark:group-hover:bg-sky-400/[0.07] dark:group-hover:ring-sky-400/45',
    activeTile: 'bg-white/85 text-blue-600 ring-[1.5px] ring-inset ring-blue-500/65 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),0_4px_14px_-4px_rgba(37,99,235,0.34)] dark:bg-sky-400/[0.12] dark:text-sky-300 dark:ring-sky-400/60 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_4px_14px_-4px_rgba(56,189,248,0.30)]',
    activeRow: 'bg-white/75 ring-1 ring-inset ring-blue-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.8),0_4px_14px_-8px_rgba(37,99,235,0.25)] dark:bg-white/[0.04] dark:ring-sky-400/25',
    activeText: 'text-blue-700 dark:text-sky-300',
    activeBar: 'bg-gradient-to-b from-blue-500 to-sky-400 shadow-[0_0_6px_rgba(37,99,235,0.4)]',
    activeBadge: 'bg-blue-50 text-blue-700 ring-1 ring-inset ring-blue-300/60 dark:bg-sky-400/15 dark:text-sky-300 dark:ring-sky-400/30',
  },
  workspace: {
    idle: 'bg-white/60 text-indigo-600/85 ring-1 ring-inset ring-indigo-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_1px_2px_rgba(15,23,42,0.04)] group-hover:bg-indigo-50/50 group-hover:ring-indigo-500/55 group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_3px_10px_-4px_rgba(79,70,229,0.28)] dark:bg-white/[0.025] dark:text-indigo-400/90 dark:ring-indigo-400/25 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.10)] dark:group-hover:bg-indigo-400/[0.07] dark:group-hover:ring-indigo-400/45',
    activeTile: 'bg-white/85 text-indigo-600 ring-[1.5px] ring-inset ring-indigo-500/65 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),0_4px_14px_-4px_rgba(79,70,229,0.34)] dark:bg-indigo-400/[0.12] dark:text-indigo-300 dark:ring-indigo-400/60 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_4px_14px_-4px_rgba(129,140,248,0.30)]',
    activeRow: 'bg-white/75 ring-1 ring-inset ring-indigo-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.8),0_4px_14px_-8px_rgba(79,70,229,0.25)] dark:bg-white/[0.04] dark:ring-indigo-400/25',
    activeText: 'text-indigo-700 dark:text-indigo-300',
    activeBar: 'bg-gradient-to-b from-indigo-500 to-violet-400 shadow-[0_0_6px_rgba(79,70,229,0.4)]',
    activeBadge: 'bg-indigo-50 text-indigo-700 ring-1 ring-inset ring-indigo-300/60 dark:bg-indigo-400/15 dark:text-indigo-300 dark:ring-indigo-400/30',
  },
  search: {
    idle: 'bg-white/60 text-sky-600/85 ring-1 ring-inset ring-sky-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_1px_2px_rgba(15,23,42,0.04)] group-hover:bg-sky-50/50 group-hover:ring-sky-500/55 group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_3px_10px_-4px_rgba(2,132,199,0.28)] dark:bg-white/[0.025] dark:text-cyan-400/90 dark:ring-cyan-400/25 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.10)] dark:group-hover:bg-cyan-400/[0.07] dark:group-hover:ring-cyan-400/45',
    activeTile: 'bg-white/85 text-sky-600 ring-[1.5px] ring-inset ring-sky-500/65 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),0_4px_14px_-4px_rgba(2,132,199,0.34)] dark:bg-cyan-400/[0.12] dark:text-cyan-300 dark:ring-cyan-400/60 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_4px_14px_-4px_rgba(34,211,238,0.30)]',
    activeRow: 'bg-white/75 ring-1 ring-inset ring-sky-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.8),0_4px_14px_-8px_rgba(2,132,199,0.25)] dark:bg-white/[0.04] dark:ring-cyan-400/25',
    activeText: 'text-sky-700 dark:text-cyan-300',
    activeBar: 'bg-gradient-to-b from-sky-500 to-cyan-400 shadow-[0_0_6px_rgba(14,165,233,0.4)]',
    activeBadge: 'bg-sky-50 text-sky-700 ring-1 ring-inset ring-sky-300/60 dark:bg-cyan-400/15 dark:text-cyan-300 dark:ring-cyan-400/30',
  },
  saved: {
    idle: 'bg-white/60 text-amber-600/85 ring-1 ring-inset ring-amber-400/38 shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_1px_2px_rgba(15,23,42,0.04)] group-hover:bg-amber-50/50 group-hover:ring-amber-500/55 group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_3px_10px_-4px_rgba(217,119,6,0.28)] dark:bg-white/[0.025] dark:text-amber-400/90 dark:ring-amber-400/25 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.10)] dark:group-hover:bg-amber-400/[0.07] dark:group-hover:ring-amber-400/45',
    activeTile: 'bg-white/85 text-amber-600 ring-[1.5px] ring-inset ring-amber-500/65 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),0_4px_14px_-4px_rgba(217,119,6,0.34)] dark:bg-amber-400/[0.12] dark:text-amber-300 dark:ring-amber-400/60 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_4px_14px_-4px_rgba(251,191,36,0.30)]',
    activeRow: 'bg-white/75 ring-1 ring-inset ring-amber-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.8),0_4px_14px_-8px_rgba(217,119,6,0.25)] dark:bg-white/[0.04] dark:ring-amber-400/25',
    activeText: 'text-amber-700 dark:text-amber-300',
    activeBar: 'bg-gradient-to-b from-amber-500 to-orange-400 shadow-[0_0_6px_rgba(245,158,11,0.4)]',
    activeBadge: 'bg-amber-50 text-amber-700 ring-1 ring-inset ring-amber-300/60 dark:bg-amber-400/15 dark:text-amber-300 dark:ring-amber-400/30',
  },
  history: {
    idle: 'bg-white/60 text-slate-600/90 ring-1 ring-inset ring-slate-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_1px_2px_rgba(15,23,42,0.04)] group-hover:bg-slate-50/70 group-hover:ring-slate-500/55 group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_3px_10px_-4px_rgba(71,85,105,0.25)] dark:bg-white/[0.025] dark:text-slate-300/90 dark:ring-slate-400/25 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.10)] dark:group-hover:bg-slate-400/[0.07] dark:group-hover:ring-slate-400/45',
    activeTile: 'bg-white/85 text-slate-700 ring-[1.5px] ring-inset ring-slate-500/60 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),0_4px_14px_-4px_rgba(71,85,105,0.30)] dark:bg-slate-400/[0.12] dark:text-slate-200 dark:ring-slate-300/55 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_4px_14px_-4px_rgba(148,163,184,0.25)]',
    activeRow: 'bg-white/75 ring-1 ring-inset ring-slate-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.8),0_4px_14px_-8px_rgba(71,85,105,0.22)] dark:bg-white/[0.04] dark:ring-slate-400/25',
    activeText: 'text-slate-800 dark:text-slate-200',
    activeBar: 'bg-gradient-to-b from-slate-500 to-blue-500 shadow-[0_0_6px_rgba(71,85,105,0.35)]',
    activeBadge: 'bg-slate-100 text-slate-700 ring-1 ring-inset ring-slate-300/60 dark:bg-slate-400/15 dark:text-slate-200 dark:ring-slate-400/30',
  },
  chat: {
    idle: 'bg-white/60 text-purple-600/85 ring-1 ring-inset ring-purple-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_1px_2px_rgba(15,23,42,0.04)] group-hover:bg-purple-50/50 group-hover:ring-purple-500/55 group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_3px_10px_-4px_rgba(147,51,234,0.28)] dark:bg-white/[0.025] dark:text-purple-400/90 dark:ring-purple-400/25 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.10)] dark:group-hover:bg-purple-400/[0.07] dark:group-hover:ring-purple-400/45',
    activeTile: 'bg-white/85 text-purple-600 ring-[1.5px] ring-inset ring-purple-500/65 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),0_4px_14px_-4px_rgba(147,51,234,0.34)] dark:bg-purple-400/[0.12] dark:text-purple-300 dark:ring-purple-400/60 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_4px_14px_-4px_rgba(192,132,252,0.30)]',
    activeRow: 'bg-white/75 ring-1 ring-inset ring-purple-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.8),0_4px_14px_-8px_rgba(147,51,234,0.25)] dark:bg-white/[0.04] dark:ring-purple-400/25',
    activeText: 'text-purple-700 dark:text-purple-300',
    activeBar: 'bg-gradient-to-b from-purple-500 to-fuchsia-400 shadow-[0_0_6px_rgba(147,51,234,0.4)]',
    activeBadge: 'bg-purple-50 text-purple-700 ring-1 ring-inset ring-purple-300/60 dark:bg-purple-400/15 dark:text-purple-300 dark:ring-purple-400/30',
  },
  graph: {
    idle: 'bg-white/60 text-emerald-600/85 ring-1 ring-inset ring-emerald-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_1px_2px_rgba(15,23,42,0.04)] group-hover:bg-emerald-50/50 group-hover:ring-emerald-500/55 group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_3px_10px_-4px_rgba(5,150,105,0.28)] dark:bg-white/[0.025] dark:text-emerald-400/90 dark:ring-emerald-400/25 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.10)] dark:group-hover:bg-emerald-400/[0.07] dark:group-hover:ring-emerald-400/45',
    activeTile: 'bg-white/85 text-emerald-600 ring-[1.5px] ring-inset ring-emerald-500/65 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),0_4px_14px_-4px_rgba(5,150,105,0.34)] dark:bg-emerald-400/[0.12] dark:text-emerald-300 dark:ring-emerald-400/60 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_4px_14px_-4px_rgba(52,211,153,0.30)]',
    activeRow: 'bg-white/75 ring-1 ring-inset ring-emerald-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.8),0_4px_14px_-8px_rgba(5,150,105,0.25)] dark:bg-white/[0.04] dark:ring-emerald-400/25',
    activeText: 'text-emerald-700 dark:text-emerald-300',
    activeBar: 'bg-gradient-to-b from-emerald-500 to-teal-400 shadow-[0_0_6px_rgba(16,185,129,0.4)]',
    activeBadge: 'bg-emerald-50 text-emerald-700 ring-1 ring-inset ring-emerald-300/60 dark:bg-emerald-400/15 dark:text-emerald-300 dark:ring-emerald-400/30',
  },
  compare: {
    idle: 'bg-white/60 text-rose-600/85 ring-1 ring-inset ring-rose-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_1px_2px_rgba(15,23,42,0.04)] group-hover:bg-rose-50/50 group-hover:ring-rose-500/55 group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_3px_10px_-4px_rgba(225,29,72,0.28)] dark:bg-white/[0.025] dark:text-rose-400/90 dark:ring-rose-400/25 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.10)] dark:group-hover:bg-rose-400/[0.07] dark:group-hover:ring-rose-400/45',
    activeTile: 'bg-white/85 text-rose-600 ring-[1.5px] ring-inset ring-rose-500/65 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),0_4px_14px_-4px_rgba(225,29,72,0.34)] dark:bg-rose-400/[0.12] dark:text-rose-300 dark:ring-rose-400/60 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_4px_14px_-4px_rgba(251,113,133,0.30)]',
    activeRow: 'bg-white/75 ring-1 ring-inset ring-rose-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.8),0_4px_14px_-8px_rgba(225,29,72,0.25)] dark:bg-white/[0.04] dark:ring-rose-400/25',
    activeText: 'text-rose-700 dark:text-rose-300',
    activeBar: 'bg-gradient-to-b from-rose-500 to-pink-400 shadow-[0_0_6px_rgba(225,29,72,0.4)]',
    activeBadge: 'bg-rose-50 text-rose-700 ring-1 ring-inset ring-rose-300/60 dark:bg-rose-400/15 dark:text-rose-300 dark:ring-rose-400/30',
  },
  literature: {
    idle: 'bg-white/60 text-teal-600/85 ring-1 ring-inset ring-teal-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_1px_2px_rgba(15,23,42,0.04)] group-hover:bg-teal-50/50 group-hover:ring-teal-500/55 group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_3px_10px_-4px_rgba(13,148,136,0.28)] dark:bg-white/[0.025] dark:text-teal-400/90 dark:ring-teal-400/25 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.10)] dark:group-hover:bg-teal-400/[0.07] dark:group-hover:ring-teal-400/45',
    activeTile: 'bg-white/85 text-teal-600 ring-[1.5px] ring-inset ring-teal-500/65 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),0_4px_14px_-4px_rgba(13,148,136,0.34)] dark:bg-teal-400/[0.12] dark:text-teal-300 dark:ring-teal-400/60 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_4px_14px_-4px_rgba(45,212,191,0.30)]',
    activeRow: 'bg-white/75 ring-1 ring-inset ring-teal-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.8),0_4px_14px_-8px_rgba(13,148,136,0.25)] dark:bg-white/[0.04] dark:ring-teal-400/25',
    activeText: 'text-teal-700 dark:text-teal-300',
    activeBar: 'bg-gradient-to-b from-teal-500 to-emerald-400 shadow-[0_0_6px_rgba(20,184,166,0.4)]',
    activeBadge: 'bg-teal-50 text-teal-700 ring-1 ring-inset ring-teal-300/60 dark:bg-teal-400/15 dark:text-teal-300 dark:ring-teal-400/30',
  },
  gaps: {
    idle: 'bg-white/60 text-orange-600/85 ring-1 ring-inset ring-orange-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_1px_2px_rgba(15,23,42,0.04)] group-hover:bg-orange-50/50 group-hover:ring-orange-500/55 group-hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_3px_10px_-4px_rgba(234,88,12,0.28)] dark:bg-white/[0.025] dark:text-orange-400/90 dark:ring-orange-400/25 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.10)] dark:group-hover:bg-orange-400/[0.07] dark:group-hover:ring-orange-400/45',
    activeTile: 'bg-white/85 text-orange-600 ring-[1.5px] ring-inset ring-orange-500/65 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),0_4px_14px_-4px_rgba(234,88,12,0.34)] dark:bg-orange-400/[0.12] dark:text-orange-300 dark:ring-orange-400/60 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_4px_14px_-4px_rgba(251,146,60,0.30)]',
    activeRow: 'bg-white/75 ring-1 ring-inset ring-orange-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.8),0_4px_14px_-8px_rgba(234,88,12,0.25)] dark:bg-white/[0.04] dark:ring-orange-400/25',
    activeText: 'text-orange-700 dark:text-orange-300',
    activeBar: 'bg-gradient-to-b from-orange-500 to-rose-400 shadow-[0_0_6px_rgba(234,88,12,0.4)]',
    activeBadge: 'bg-orange-50 text-orange-700 ring-1 ring-inset ring-orange-300/60 dark:bg-orange-400/15 dark:text-orange-300 dark:ring-orange-400/30',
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
                        : 'bg-transparent text-slate-700 hover:bg-slate-100/70 hover:text-slate-950 dark:text-slate-200 dark:hover:bg-white/[0.04] dark:hover:text-white'
                    }`}
                  >
                    {isActive && (
                      <motion.span
                        layoutId={`sidebar-active-bar-${surfaceId}`}
                        aria-hidden="true"
                        transition={reduceMotion ? { duration: 0 } : { type: 'spring', stiffness: 450, damping: 36 }}
                        className={`pointer-events-none absolute inset-y-2.5 left-0 w-[3px] rounded-r-full ${tone.activeBar}`}
                      />
                    )}
                    <span
                      className={`grid size-8 shrink-0 place-items-center rounded-[10px] backdrop-blur-md transition-[background-color,color,box-shadow,transform] duration-150 ${
                        isActive ? tone.activeTile : tone.idle
                      }`}
                    >
                      <Icon className="size-[17px] stroke-[1.9]" />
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
          className="group flex h-[clamp(44px,calc(10dvh-26px),52px)] w-full items-center gap-3 rounded-xl border border-slate-200/70 bg-white/80 px-2.5 text-left text-slate-700 shadow-[0_1px_2px_rgba(15,23,42,0.03)] transition-[background-color,border-color,color,transform] duration-150 hover:border-indigo-200/80 hover:bg-white hover:text-slate-950 active:scale-[0.985] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/60 dark:border-white/[0.08] dark:bg-white/[0.03] dark:text-slate-200 dark:hover:border-sky-400/25 dark:hover:bg-white/[0.07] dark:hover:text-white"
        >
          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-[10px] bg-white/60 text-indigo-600/85 ring-1 ring-inset ring-indigo-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_1px_2px_rgba(15,23,42,0.04)] backdrop-blur-md dark:bg-white/[0.025] dark:text-indigo-300/90 dark:ring-indigo-400/25">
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
                        className={`pointer-events-none absolute -left-1.5 top-2.5 h-6 w-[3px] rounded-r-full ${tone.activeBar}`}
                      />
                    )}
                    <span
                      className={`relative grid size-9 place-items-center rounded-xl backdrop-blur-md transition-[background-color,color,box-shadow,transform] duration-150 ${
                        isActive ? tone.activeTile : tone.idle
                      }`}
                    >
                      <Icon className="size-[18px] stroke-[1.9]" />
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
          <span className="grid size-9 place-items-center rounded-xl bg-white/60 text-indigo-600/85 ring-1 ring-inset ring-indigo-400/35 shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_1px_2px_rgba(15,23,42,0.04)] backdrop-blur-md transition-[background-color,color,box-shadow] duration-150 group-hover:bg-indigo-50/50 group-hover:ring-indigo-500/55 dark:bg-white/[0.025] dark:text-indigo-300/90 dark:ring-indigo-400/25 dark:group-hover:bg-indigo-400/[0.07] dark:group-hover:ring-indigo-400/45">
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
