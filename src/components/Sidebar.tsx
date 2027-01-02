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

const navGroups = [
  {
    group: 'Overview & Library',
    items: [
      { id: 'dashboard', label: 'Home', rail: 'Home', description: 'Dashboard & overview', icon: Home, iconClass: 'text-blue-600 dark:text-sky-400 bg-blue-50 dark:bg-blue-500/15 border-blue-100 dark:border-blue-400/20' },
      { id: 'workspace', label: 'Workspace', rail: 'Space', description: 'Projects, upload & chat', icon: FolderKanban, iconClass: 'text-sky-600 dark:text-cyan-400 bg-sky-50 dark:bg-sky-500/15 border-sky-100 dark:border-sky-400/20' },
      { id: 'search', label: 'Search', rail: 'Search', description: 'Find papers & authors', icon: Search, iconClass: 'text-fuchsia-600 dark:text-fuchsia-400 bg-fuchsia-50 dark:bg-fuchsia-500/15 border-fuchsia-100 dark:border-fuchsia-400/20' },
      { id: 'saved', label: 'Saved', rail: 'Saved', description: 'Your saved papers', icon: Bookmark, iconClass: 'text-rose-600 dark:text-rose-400 bg-rose-50 dark:bg-rose-500/15 border-rose-100 dark:border-rose-400/20' },
      { id: 'history', label: 'History', rail: 'History', description: 'Recent activity', icon: Clock3, iconClass: 'text-indigo-600 dark:text-indigo-400 bg-indigo-50 dark:bg-indigo-500/15 border-indigo-100 dark:border-indigo-400/20' },
    ],
  },
  {
    group: 'Research Intelligence',
    items: [
      { id: 'chat', label: 'Chat', rail: 'Chat', description: 'Grounded RAG assistant', icon: MessageSquare, iconClass: 'text-violet-600 dark:text-violet-400 bg-violet-50 dark:bg-violet-500/15 border-violet-100 dark:border-violet-400/20' },
      { id: 'graph', label: 'Graph', rail: 'Graph', description: 'Neo4j knowledge explorer', icon: Network, iconClass: 'text-emerald-600 dark:text-emerald-400 bg-emerald-50 dark:bg-emerald-500/15 border-emerald-100 dark:border-emerald-400/20' },
      { id: 'compare', label: 'Compare', rail: 'Compare', description: 'Compare methods & results', icon: GitCompare, iconClass: 'text-amber-600 dark:text-amber-400 bg-amber-50 dark:bg-amber-500/15 border-amber-100 dark:border-amber-400/20' },
      { id: 'literature', label: 'Review', rail: 'Review', description: 'Literature synthesis', icon: BookOpen, iconClass: 'text-purple-600 dark:text-purple-400 bg-purple-50 dark:bg-purple-500/15 border-purple-100 dark:border-purple-400/20' },
      { id: 'gaps', label: 'Gaps', rail: 'Gaps', description: 'Candidate research gaps', icon: Activity, iconClass: 'text-cyan-600 dark:text-cyan-400 bg-cyan-50 dark:bg-cyan-500/15 border-cyan-100 dark:border-cyan-400/20' },
    ],
  },
] as const;

export const Sidebar: React.FC = () => {
  const { activePage, setActivePage, isSidebarOpen, toggleSidebar, workspaces, activeWorkspace } = useApp();
  const [isProfileOpen, setIsProfileOpen] = useState(false);
  const [tooltip, setTooltip] = useState<{ label: string; top: number } | null>(null);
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
        <div className="flex flex-col gap-4 px-3">
          {navGroups.map(({ group, items }, groupIndex) => (
            <div
              key={group}
              className={`flex flex-col gap-1 ${
                groupIndex > 0 ? 'border-t border-slate-200 pt-4 dark:border-slate-800' : ''
              }`}
            >
              <p className="px-2.5 pb-1 text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500 dark:text-slate-400">
                {group}
              </p>
              {items.map(({ id, label, description, icon: Icon, iconClass }) => {
                const isActive =
                  activePage === id ||
                  (id === 'workspace' && activePage === 'papers') ||
                  (id === 'search' && activePage === 'details');
                const badgeText = id === 'workspace' ? `${workspaces.length}` : undefined;
                return (
                  <button
                    key={id}
                    type="button"
                    onClick={() => handleNavClick(id)}
                    aria-label={label}
                    aria-current={isActive ? 'page' : undefined}
                    className={`group relative flex h-[52px] w-full items-center gap-3 rounded-xl px-2.5 text-left transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/60 focus-visible:ring-offset-1 focus-visible:ring-offset-white dark:focus-visible:ring-offset-[#0B1220] ${
                      isActive
                        ? 'bg-blue-50 text-blue-700 dark:bg-blue-950/70 dark:text-sky-300'
                        : 'bg-transparent text-slate-700 hover:bg-slate-100 hover:text-slate-950 dark:text-slate-200 dark:hover:bg-slate-800/80 dark:hover:text-white'
                    }`}
                  >
                    {isActive && (
                      <motion.span
                        layoutId={`sidebar-active-bar-${surfaceId}`}
                        aria-hidden="true"
                        transition={reduceMotion ? { duration: 0 } : { type: 'spring', stiffness: 430, damping: 35 }}
                        className="pointer-events-none absolute inset-y-2 left-0 w-[3.5px] rounded-r-full bg-blue-600 dark:bg-sky-400"
                      />
                    )}
                    <span
                      className={`grid h-8 w-8 shrink-0 place-items-center rounded-lg border transition-colors ${iconClass}`}
                    >
                      <Icon className="h-[17px] w-[17px] stroke-[2]" />
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className={`truncate text-[13px] font-semibold leading-tight ${isActive ? 'text-blue-700 dark:text-sky-300' : 'text-slate-900 dark:text-slate-100'}`}>
                          {label}
                        </span>
                        {badgeText && (
                          <span
                            className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-bold leading-none ${
                              isActive
                                ? 'bg-blue-600 text-white dark:bg-sky-500 dark:text-slate-950'
                                : 'bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200'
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

      <div className="shrink-0 border-t border-slate-200 bg-white px-3 py-3 dark:border-slate-800 dark:bg-[#0B1220]">
        <p className="px-2.5 pb-1.5 text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500 dark:text-slate-400">
          Account
        </p>
        <button
          type="button"
          onClick={() => {
            setIsProfileOpen(true);
            closeSidebar();
          }}
          aria-label="Account profile"
          className="group flex h-[52px] w-full items-center gap-3 rounded-xl px-2.5 text-left text-slate-700 transition-colors duration-150 hover:bg-slate-100 hover:text-slate-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/60 dark:text-slate-200 dark:hover:bg-slate-800/80 dark:hover:text-white"
        >
          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg border border-sky-100 bg-sky-50 text-sky-600 dark:border-sky-400/20 dark:bg-sky-500/15 dark:text-sky-400">
            <UserRound className="h-[17px] w-[17px] stroke-[2]" />
          </span>
          <div className="min-w-0 flex-1">
            <span className="block truncate text-[13px] font-semibold text-slate-900 dark:text-slate-100">
              Account
            </span>
            <span className="mt-0.5 block truncate text-[11px] text-slate-500 dark:text-slate-400">
              Profile &amp; Workspace
            </span>
          </div>
          <ChevronRight className="ml-auto h-4 w-4 shrink-0 text-slate-400 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-blue-600 dark:text-slate-500 dark:group-hover:text-sky-400" />
        </button>
      </div>
    </>
  );

  const renderCollapsedRail = () => (
    <>
      <nav aria-label="Compact primary navigation" className="scrollbar-thin flex-1 overflow-y-auto overflow-x-hidden py-2.5">
        <div className="flex flex-col gap-3 px-2">
          {navGroups.map(({ group, items }, groupIndex) => (
            <div
              key={group}
              className={`flex flex-col gap-1 ${
                groupIndex > 0 ? 'border-t border-slate-200 pt-3 dark:border-slate-800' : ''
              }`}
            >
              {items.map(({ id, label, rail, icon: Icon, iconClass }) => {
                const isActive =
                  activePage === id ||
                  (id === 'workspace' && activePage === 'papers') ||
                  (id === 'search' && activePage === 'details');
                return (
                  <button
                    key={id}
                    type="button"
                    onClick={() => handleNavClick(id)}
                    aria-label={label}
                    aria-current={isActive ? 'page' : undefined}
                    onMouseEnter={event => setTooltip({ label, top: event.currentTarget.getBoundingClientRect().top + 16 })}
                    onMouseLeave={() => setTooltip(null)}
                    onFocus={event => setTooltip({ label, top: event.currentTarget.getBoundingClientRect().top + 16 })}
                    onBlur={() => setTooltip(null)}
                    className={`group relative mx-auto flex h-[54px] w-full flex-col items-center justify-center rounded-xl px-1 transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/60 ${
                      isActive
                        ? 'bg-blue-50 text-blue-700 dark:bg-blue-950/70 dark:text-sky-300'
                        : 'text-slate-600 hover:bg-slate-100 hover:text-slate-950 dark:text-slate-400 dark:hover:bg-slate-800/80 dark:hover:text-white'
                    }`}
                  >
                    {isActive && (
                      <span
                        aria-hidden="true"
                        className="pointer-events-none absolute inset-y-2 left-0 w-[3px] rounded-r-full bg-blue-600 dark:bg-sky-400"
                      />
                    )}
                    <span className={`grid h-8 w-8 shrink-0 place-items-center rounded-lg border ${iconClass}`}>
                      <Icon className="h-[17px] w-[17px] stroke-[2]" />
                    </span>
                    <span className={`mt-1 block truncate text-[10px] font-medium leading-none ${isActive ? 'text-blue-700 dark:text-sky-300' : 'text-slate-600 dark:text-slate-400'}`}>
                      {rail}
                    </span>
                  </button>
                );
              })}
            </div>
          ))}
        </div>
      </nav>
      <div className="shrink-0 border-t border-slate-200 px-2 py-2.5 dark:border-slate-800">
        <button
          type="button"
          onClick={() => setIsProfileOpen(true)}
          aria-label="Account profile"
          onMouseEnter={event => setTooltip({ label: 'Account', top: event.currentTarget.getBoundingClientRect().top + 16 })}
          onMouseLeave={() => setTooltip(null)}
          onFocus={event => setTooltip({ label: 'Account', top: event.currentTarget.getBoundingClientRect().top + 16 })}
          onBlur={() => setTooltip(null)}
          className="group mx-auto flex h-[52px] w-full flex-col items-center justify-center rounded-xl px-1 text-slate-600 transition-colors duration-150 hover:bg-slate-100 hover:text-slate-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/60 dark:text-slate-300 dark:hover:bg-slate-800/80 dark:hover:text-white"
        >
          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg border border-sky-100 bg-sky-50 text-sky-600 dark:border-sky-400/20 dark:bg-sky-500/15 dark:text-sky-400">
            <UserRound className="h-[17px] w-[17px] stroke-[2]" />
          </span>
          <span className="mt-1 block text-[10px] font-medium leading-none text-slate-600 dark:text-slate-400">
            Profile
          </span>
        </button>
      </div>
    </>
  );

  return (
    <>
      {/* Separate backdrop overlay behind the opaque navigation drawer */}
      <div
        aria-hidden="true"
        onClick={closeSidebar}
        className={`fixed inset-x-0 bottom-0 top-[64px] z-40 bg-slate-950/35 backdrop-blur-[2px] transition-opacity duration-200 motion-reduce:transition-none dark:bg-slate-950/65 ${
          isSidebarOpen ? 'pointer-events-auto opacity-100' : 'pointer-events-none opacity-0'
        }`}
      />

      {/* Desktop collapsed rail — solid opaque, preserves layout without jumping */}
      <div className="relative z-30 hidden w-[78px] shrink-0 md:block">
        <aside
          aria-label="Collapsed navigation rail"
          inert={isSidebarOpen}
          className="flex h-full w-[78px] flex-col border-r border-slate-200 bg-white dark:border-slate-800 dark:bg-[#0B1220]"
        >
          {renderCollapsedRail()}
        </aside>
      </div>

      {/* Unified expandable navigation drawer — 100% solid opaque, transform-based slide */}
      <aside
        id="primary-sidebar-drawer"
        aria-label="Primary navigation drawer"
        aria-hidden={!isSidebarOpen}
        inert={!isSidebarOpen}
        className={`fixed bottom-0 left-0 top-[64px] z-50 flex w-[88vw] max-w-[320px] flex-col border-r border-slate-200 bg-white shadow-[0_20px_50px_-15px_rgba(15,23,42,0.28)] transition-transform motion-reduce:transition-none dark:border-slate-800 dark:bg-[#0B1220] dark:shadow-[0_20px_50px_-15px_rgba(0,0,0,0.72)] md:w-[264px] md:max-w-[264px] ${
          isSidebarOpen ? 'translate-x-0 duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]' : 'pointer-events-none -translate-x-full duration-200 ease-[cubic-bezier(0.4,0,0.6,1)]'
        }`}
      >
        {renderExpandedContent('drawer')}
      </aside>

      {tooltip && !isSidebarOpen && (
        <span
          role="tooltip"
          className="pointer-events-none fixed left-[88px] z-[60] hidden -translate-y-1/2 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-semibold text-white shadow-lg md:block"
          style={{ top: tooltip.top }}
        >
          {tooltip.label}
        </span>
      )}
      <ProfileModal isOpen={isProfileOpen} onClose={() => setIsProfileOpen(false)} />
    </>
  );
};
