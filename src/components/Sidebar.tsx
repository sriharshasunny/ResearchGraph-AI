import React, { useCallback, useEffect, useState } from 'react';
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
      { id: 'dashboard', label: 'Home', rail: 'Home', description: 'Dashboard & overview', icon: Home, accent: 'text-blue-600 dark:text-sky-400 bg-blue-500/12 dark:bg-blue-500/20 border border-white/60 dark:border-blue-400/20' },
      { id: 'workspace', label: 'Workspace', rail: 'Space', description: 'Projects, upload & chat', icon: FolderKanban, accent: 'text-sky-600 dark:text-cyan-400 bg-sky-500/12 dark:bg-sky-500/20 border border-white/60 dark:border-sky-400/20' },
      { id: 'search', label: 'Search', rail: 'Search', description: 'Find papers & authors', icon: Search, accent: 'text-fuchsia-600 dark:text-fuchsia-400 bg-fuchsia-500/12 dark:bg-fuchsia-500/20 border border-white/60 dark:border-fuchsia-400/20' },
      { id: 'saved', label: 'Saved', rail: 'Saved', description: 'Your saved papers', icon: Bookmark, accent: 'text-rose-600 dark:text-rose-400 bg-rose-500/12 dark:bg-rose-500/20 border border-white/60 dark:border-rose-400/20' },
      { id: 'history', label: 'History', rail: 'History', description: 'Recent activity', icon: Clock3, accent: 'text-indigo-600 dark:text-indigo-400 bg-indigo-500/12 dark:bg-indigo-500/20 border border-white/60 dark:border-indigo-400/20' },
    ],
  },
  {
    group: 'Research Intelligence',
    items: [
      { id: 'chat', label: 'Chat', rail: 'Chat', description: 'Grounded RAG assistant', icon: MessageSquare, accent: 'text-violet-600 dark:text-violet-400 bg-violet-500/12 dark:bg-violet-500/20 border border-white/60 dark:border-violet-400/20' },
      { id: 'graph', label: 'Graph', rail: 'Graph', description: 'Neo4j knowledge explorer', icon: Network, accent: 'text-emerald-600 dark:text-emerald-400 bg-emerald-500/12 dark:bg-emerald-500/20 border border-white/60 dark:border-emerald-400/20' },
      { id: 'compare', label: 'Compare', rail: 'Compare', description: 'Compare methods & results', icon: GitCompare, accent: 'text-amber-600 dark:text-amber-400 bg-amber-500/12 dark:bg-amber-500/20 border border-white/60 dark:border-amber-400/20' },
      { id: 'literature', label: 'Review', rail: 'Review', description: 'Literature synthesis', icon: BookOpen, accent: 'text-purple-600 dark:text-purple-400 bg-purple-500/12 dark:bg-purple-500/20 border border-white/60 dark:border-purple-400/20' },
      { id: 'gaps', label: 'Gaps', rail: 'Gaps', description: 'Candidate research gaps', icon: Activity, accent: 'text-cyan-600 dark:text-cyan-400 bg-cyan-500/12 dark:bg-cyan-500/20 border border-white/60 dark:border-cyan-400/20' },
    ],
  },
] as const;

export const Sidebar: React.FC = () => {
  const { activePage, setActivePage, isSidebarOpen, toggleSidebar, workspaces, activeWorkspace } = useApp();
  const [isProfileOpen, setIsProfileOpen] = useState(false);
  const [tooltip, setTooltip] = useState<{ label: string; top: number } | null>(null);

  const handleNavClick = useCallback((id: string) => {
    setActivePage(id as PageType);
    if (isSidebarOpen) toggleSidebar();
  }, [isSidebarOpen, setActivePage, toggleSidebar]);

  useEffect(() => {
    if (!isSidebarOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        toggleSidebar();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isSidebarOpen, toggleSidebar]);

  const navigation = (
    <>
      <nav aria-label="Primary navigation" className="scrollbar-thin flex-1 overflow-y-auto overflow-x-hidden py-2.5">
        <div className="flex flex-col gap-3 px-2">
          {navGroups.map(({ group, items }) => (
            <div key={group} className="flex flex-col gap-1">
              {isSidebarOpen && (
                <p className="px-2.5 pb-0.5 text-[10px] font-bold uppercase tracking-[0.14em] text-slate-400 dark:text-slate-500">
                  {group}
                </p>
              )}
              {items.map(({ id, label, rail, description, icon: Icon, accent }) => {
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
                    onMouseEnter={event => !isSidebarOpen && setTooltip({ label, top: event.currentTarget.getBoundingClientRect().top + 16 })}
                    onMouseLeave={() => setTooltip(null)}
                    onFocus={event => !isSidebarOpen && setTooltip({ label, top: event.currentTarget.getBoundingClientRect().top + 16 })}
                    onBlur={() => setTooltip(null)}
                    className={`group relative flex items-center rounded-xl transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 ${
                      isSidebarOpen
                        ? 'h-[50px] w-full px-2.5'
                        : 'mx-auto h-[54px] w-full flex-col justify-center px-1'
                    } ${
                      isActive
                        ? 'border border-blue-200/80 bg-gradient-to-r from-blue-500/15 via-sky-500/10 to-indigo-500/10 text-blue-700 shadow-xs before:absolute before:inset-y-2 before:left-0 before:w-[3.5px] before:rounded-r-full before:bg-gradient-to-b before:from-blue-600 before:to-indigo-500 dark:border-sky-400/30 dark:from-blue-600/25 dark:via-sky-600/15 dark:to-indigo-600/15 dark:text-sky-300'
                        : 'text-slate-600 hover:bg-white/70 hover:text-slate-950 dark:text-slate-400 dark:hover:bg-slate-800/60 dark:hover:text-white'
                    }`}
                  >
                    <div className="flex min-w-0 w-full items-center">
                      <span className={`relative grid h-8 w-8 shrink-0 place-items-center rounded-xl transition-transform duration-150 group-hover:scale-105 ${accent} ${!isSidebarOpen ? 'mx-auto' : ''}`}>
                        <Icon className="h-[17px] w-[17px] stroke-[2]" />
                        {badgeText && !isSidebarOpen && (
                          <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-blue-600 px-1 text-[9px] font-bold text-white shadow-xs">
                            {badgeText}
                          </span>
                        )}
                      </span>
                      <div
                        className={`min-w-0 overflow-hidden text-left transition-all duration-200 ease-[cubic-bezier(0.16,1,0.3,1)] ${
                          isSidebarOpen
                            ? 'ml-3 max-w-44 translate-x-0 opacity-100'
                            : 'pointer-events-none ml-0 max-w-0 -translate-x-2 opacity-0'
                        }`}
                      >
                        <span className="block truncate text-[13px] font-semibold text-slate-800 dark:text-slate-100">{label}</span>
                        <span className="block truncate text-[11px] text-slate-500 dark:text-slate-400">
                          {id === 'workspace' ? `${activeWorkspace.name} (${workspaces.length})` : description}
                        </span>
                      </div>
                      {isSidebarOpen && (
                        <ChevronRight className="ml-auto h-4 w-4 shrink-0 text-slate-400 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-blue-600 dark:text-slate-500 dark:group-hover:text-sky-400" />
                      )}
                    </div>
                    {!isSidebarOpen && (
                      <span className="mt-1 block text-[10px] font-medium leading-none text-slate-600 dark:text-slate-400">
                        {rail}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          ))}
        </div>
      </nav>

      <div className="shrink-0 border-t border-slate-200/70 px-2 py-2.5 dark:border-slate-800/70">
        {isSidebarOpen && <p className="px-2 pb-1 text-[10px] font-bold uppercase tracking-[0.14em] text-slate-400 dark:text-slate-500">Account</p>}
        <button
          type="button"
          onClick={() => setIsProfileOpen(true)}
          aria-label="Account profile"
          onMouseEnter={event => !isSidebarOpen && setTooltip({ label: 'Account', top: event.currentTarget.getBoundingClientRect().top + 16 })}
          onMouseLeave={() => setTooltip(null)}
          onFocus={event => !isSidebarOpen && setTooltip({ label: 'Account', top: event.currentTarget.getBoundingClientRect().top + 16 })}
          onBlur={() => setTooltip(null)}
          className={`group relative flex items-center rounded-xl text-slate-600 transition-colors duration-150 hover:bg-white/70 hover:text-slate-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 dark:text-slate-300 dark:hover:bg-slate-800/60 dark:hover:text-white ${
            isSidebarOpen ? 'h-[50px] w-full px-2.5' : 'mx-auto h-[52px] w-full flex-col justify-center px-1'
          }`}
        >
          <div className="flex min-w-0 w-full items-center">
            <span className={`grid h-8 w-8 shrink-0 place-items-center rounded-xl border border-white/70 bg-sky-500/12 text-sky-600 shadow-xs transition-transform duration-150 group-hover:scale-105 dark:border-sky-400/20 dark:bg-sky-500/20 dark:text-sky-400 ${!isSidebarOpen ? 'mx-auto' : ''}`}>
              <UserRound className="h-[17px] w-[17px] stroke-[2]" />
            </span>
            <div
              className={`min-w-0 overflow-hidden text-left transition-all duration-200 ease-[cubic-bezier(0.16,1,0.3,1)] ${
                isSidebarOpen
                  ? 'ml-3 max-w-44 translate-x-0 opacity-100'
                  : 'pointer-events-none ml-0 max-w-0 -translate-x-2 opacity-0'
              }`}
            >
              <span className="block truncate text-[13px] font-semibold text-slate-800 dark:text-slate-100">Account</span>
              <span className="mt-0.5 block truncate text-[11px] text-slate-500 dark:text-slate-400">Profile & Workspace</span>
            </div>
            {isSidebarOpen && (
              <ChevronRight className="ml-auto h-4 w-4 shrink-0 text-slate-400 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-blue-600 dark:text-slate-500 dark:group-hover:text-sky-400" />
            )}
          </div>
          {!isSidebarOpen && (
            <span className="mt-1 block text-[10px] font-medium leading-none text-slate-600 dark:text-slate-400">
              Profile
            </span>
          )}
        </button>
      </div>
    </>
  );

  return (
    <>
      {isSidebarOpen && (
        <button
          type="button"
          aria-label="Close navigation menu"
          onClick={toggleSidebar}
          className="fixed inset-x-0 bottom-0 top-[64px] z-30 cursor-default bg-slate-950/25 backdrop-blur-xs transition-opacity duration-200 dark:bg-slate-950/55"
        />
      )}

      <div className="relative z-40 hidden w-[78px] shrink-0 md:block">
        <aside
          aria-label="Primary navigation"
          className={`rg-glass-elevated absolute inset-y-0 left-0 flex flex-col overflow-hidden border-y-0 border-l-0 transition-[width] duration-250 ease-[cubic-bezier(0.16,1,0.3,1)] will-change-[width] [transform:translateZ(0)] ${
            isSidebarOpen ? 'w-[260px]' : 'w-[78px]'
          }`}
        >
          {navigation}
        </aside>
      </div>

      <aside
        aria-label="Mobile navigation"
        className={`rg-glass-elevated fixed bottom-0 left-0 top-[64px] z-40 flex w-[260px] max-w-[85vw] flex-col border-y-0 border-l-0 transition-transform duration-250 ease-[cubic-bezier(0.16,1,0.3,1)] will-change-transform md:hidden ${
          isSidebarOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        {navigation}
      </aside>

      {tooltip && !isSidebarOpen && (
        <span
          role="tooltip"
          className="pointer-events-none fixed left-[88px] z-[60] -translate-y-1/2 rounded-lg border border-slate-700/60 bg-slate-900/95 px-2.5 py-1.5 text-xs font-medium text-white shadow-lg backdrop-blur-md"
          style={{ top: tooltip.top }}
        >
          {tooltip.label}
        </span>
      )}
      <ProfileModal isOpen={isProfileOpen} onClose={() => setIsProfileOpen(false)} />
    </>
  );
};
