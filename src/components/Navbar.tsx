import React, { useEffect, useRef, useState } from 'react';
import { useApp } from '../context/AppContext';
import { useAuth } from '../context/AuthContext';
import {
  Bell,
  ChevronDown,
  FolderKanban,
  LogOut,
  Menu,
  PanelLeft,
  X,
  Moon,
  Network,
  Search,
  Settings,
  Sun,
  UserRound,
} from 'lucide-react';
import { ProfileModal } from './ProfileModal';
import { SettingsModal } from './SettingsModal';

interface NavbarProps {
  onLogout?: () => void | Promise<void>;
  isLoggingOut?: boolean;
}

export const Navbar: React.FC<NavbarProps> = ({ onLogout, isLoggingOut = false }) => {
  const {
    setSearchQuery,
    setActivePage,
    toggleSidebar,
    isSidebarOpen,
    theme,
    toggleTheme,
    activeWorkspace,
    activeWorkspacePapers,
  } = useApp();
  const { user } = useAuth();
  const [isAvatarOpen, setIsAvatarOpen] = useState(false);
  const [isBellOpen, setIsBellOpen] = useState(false);
  const [isProfileOpen, setIsProfileOpen] = useState(false);
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [shortcut] = useState(() =>
    typeof navigator !== 'undefined' && navigator.platform.toUpperCase().includes('MAC')
      ? '⌘ K'
      : 'Ctrl K',
  );
  const inputRef = useRef<HTMLInputElement>(null);
  const avatarRef = useRef<HTMLDivElement>(null);
  const bellRef = useRef<HTMLDivElement>(null);

  const userEmail = user?.email || 'researcher@researchgraph.ai';
  const rawName =
    (typeof user?.user_metadata?.full_name === 'string' && user.user_metadata.full_name.trim()) ||
    userEmail.split('@')[0] ||
    'Researcher';
  const initials = rawName
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part: string) => part[0]?.toUpperCase() || '')
    .join('') || 'RG';

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        inputRef.current?.focus();
        inputRef.current?.select();
      } else if (event.key === 'Escape') {
        setIsAvatarOpen(false);
        setIsBellOpen(false);
      }
    };
    const handleClickOutside = (event: MouseEvent) => {
      const target = event.target as Node;
      if (avatarRef.current && !avatarRef.current.contains(target)) setIsAvatarOpen(false);
      if (bellRef.current && !bellRef.current.contains(target)) setIsBellOpen(false);
    };
    window.addEventListener('keydown', handleKeyDown);
    document.addEventListener('mousedown', handleClickOutside);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      document.removeEventListener('mousedown', handleClickOutside);
    };
  }, []);

  const submitSearch = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = query.trim();
    if (!trimmed) return;
    setSearchQuery(trimmed);
    setActivePage('search');
  };

  return (
    <>
      <header className="sticky top-0 z-50 flex h-16 shrink-0 items-center border-b border-slate-200/80 bg-white/96 shadow-[0_1px_2px_rgba(15,23,42,0.03)] backdrop-blur-xl dark:border-white/[0.07] dark:bg-[#090f1d]/94 dark:shadow-[0_1px_0_rgba(255,255,255,0.03)]">
        {/* Left rail-aligned toggle cap — forms a continuous vertical hairline with the 72px desktop sidebar rail */}
        <div className="flex h-full shrink-0 items-center justify-center pl-2 sm:pl-3 md:w-[72px] md:border-r md:border-slate-200/75 md:px-0 dark:md:border-white/[0.07]">
          <button
            id="sidebar-toggle-button"
            type="button"
            onClick={toggleSidebar}
            aria-label="Toggle navigation"
            aria-expanded={isSidebarOpen}
            aria-controls="primary-sidebar-drawer"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-transparent text-slate-500 transition-[background-color,border-color,color,transform] duration-150 hover:bg-slate-100 hover:text-slate-900 active:scale-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 dark:text-slate-400 dark:hover:bg-white/[0.07] dark:hover:text-white"
          >
            <span className={`motion-safe:transition-transform motion-safe:duration-200 ${isSidebarOpen ? 'rotate-90' : ''}`}>
              {isSidebarOpen ? <X className="size-[19px] stroke-[1.9]" /> : (
                <>
                  <Menu className="size-[19px] stroke-[1.9] md:hidden" />
                  <PanelLeft className="hidden size-[19px] stroke-[1.85] md:block" />
                </>
              )}
            </span>
          </button>
        </div>

        <div className="flex min-w-0 flex-1 items-center gap-2 px-2 sm:gap-3.5 sm:px-5">
          <button
            type="button"
            onClick={() => setActivePage('dashboard')}
            aria-label="ResearchGraph AI home"
            className="group flex min-w-0 shrink-0 items-center gap-2.5 rounded-xl py-1 pr-2 text-left transition-colors duration-150 active:scale-[0.99] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40"
          >
            <span className="grid size-8 place-items-center rounded-[10px] bg-gradient-to-br from-blue-600 via-blue-600 to-indigo-600 text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.35),0_4px_12px_-3px_rgba(37,99,235,0.45)] motion-safe:transition-transform duration-200 motion-safe:group-hover:scale-105 sm:size-9 sm:rounded-[11px]">
              <Network className="size-[18px] stroke-[1.9]" />
            </span>
            <span className="hidden truncate text-[16px] font-bold tracking-[-0.03em] text-slate-900 dark:text-white sm:inline">
              ResearchGraph <span className="bg-gradient-to-r from-blue-600 to-indigo-600 bg-clip-text text-transparent dark:from-sky-400 dark:to-indigo-400">AI</span>
            </span>
          </button>

          <span aria-hidden="true" className="hidden h-5 w-px shrink-0 bg-slate-200/80 lg:block dark:bg-white/10" />

          <button
            type="button"
            onClick={() => setActivePage('workspace')}
            title="Switch or manage active research workspace"
            className="hidden h-8 min-w-0 items-center gap-2 rounded-full border border-slate-200/85 bg-white px-3 text-xs font-semibold text-slate-700 shadow-[0_1px_2px_rgba(15,23,42,0.03)] transition-[background-color,border-color,color,box-shadow] duration-150 hover:border-blue-300/80 hover:text-blue-700 hover:shadow-[0_2px_8px_-3px_rgba(37,99,235,0.2)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 lg:inline-flex dark:border-white/10 dark:bg-white/[0.04] dark:text-slate-200 dark:hover:border-sky-400/35 dark:hover:bg-white/[0.08] dark:hover:text-sky-300"
          >
            <FolderKanban className="h-3.5 w-3.5 shrink-0 text-blue-600 dark:text-sky-400" />
            <span className="max-w-[144px] truncate">{activeWorkspace.name}</span>
            <span className="inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-slate-100 px-1.5 text-[10px] font-bold tabular-nums text-slate-600 dark:bg-white/10 dark:text-slate-200">
              {activeWorkspacePapers.length}
            </span>
          </button>

          <form role="search" onSubmit={submitSearch} className="group relative mx-auto flex min-w-0 flex-1 items-center sm:max-w-[500px]">
            <Search aria-hidden="true" className="pointer-events-none absolute left-3.5 h-4 w-4 text-slate-400 transition-colors duration-150 group-focus-within:text-blue-600 dark:text-slate-500 dark:group-focus-within:text-sky-400" />
            <input
              ref={inputRef}
              type="search"
              value={query}
              onChange={event => setQuery(event.target.value)}
              aria-label="Search papers, authors, and topics"
              placeholder="Search papers, authors, topics..."
              className="h-9 min-w-0 w-full rounded-full border border-slate-200/85 bg-slate-50/90 pl-10 pr-3 text-[12.5px] font-medium text-slate-900 shadow-[inset_0_1px_1px_rgba(15,23,42,0.02)] outline-none transition-[background-color,box-shadow,border-color] duration-200 placeholder:text-slate-400 max-sm:placeholder:text-transparent hover:border-slate-300 hover:bg-white focus:border-blue-400/80 focus:bg-white focus:ring-4 focus:ring-blue-500/10 sm:h-10 sm:pr-[76px] sm:text-[13px] dark:border-white/10 dark:bg-white/[0.04] dark:text-white dark:shadow-none dark:hover:border-white/15 dark:hover:bg-white/[0.06] dark:sm:placeholder:text-slate-500 dark:focus:border-sky-400/50 dark:focus:bg-[#0e192e] dark:focus:ring-sky-500/15"
            />
            {!query && (
              <span aria-hidden="true" className="pointer-events-none absolute left-10 text-xs text-slate-400 dark:text-slate-500 sm:hidden">
                Search
              </span>
            )}
            <button
              type="submit"
              aria-label="Submit search"
              className="hidden sm:inline-flex absolute right-2.5 rounded-full px-1 py-0.5 text-slate-400 transition-colors hover:text-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 dark:hover:text-sky-400"
            >
              <kbd className="rounded-full border border-slate-200/90 bg-white px-2 py-0.5 text-[10px] font-semibold tracking-wide text-slate-500 shadow-[0_1px_1px_rgba(15,23,42,0.05)] dark:border-white/10 dark:bg-white/[0.06] dark:text-slate-400 dark:shadow-none">{shortcut}</kbd>
            </button>
          </form>

          <div className="flex shrink-0 items-center gap-1 sm:gap-1.5">
            <div className="relative" ref={bellRef}>
              <button
                type="button"
                onClick={() => setIsBellOpen(value => !value)}
                aria-label="Notifications"
                aria-expanded={isBellOpen}
                className={`relative flex h-9 w-9 items-center justify-center rounded-full border transition-[background-color,border-color,color,transform] duration-150 active:scale-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 ${
                  isBellOpen
                    ? 'border-blue-200 bg-blue-50 text-blue-700 dark:border-sky-400/30 dark:bg-sky-400/10 dark:text-sky-300'
                    : 'border-transparent text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-white/[0.07] dark:hover:text-white'
                }`}
              >
                <Bell className="h-[18px] w-[18px] stroke-[1.8]" />
                <span className="sr-only">Notifications</span>
              </button>
              {isBellOpen && (
                <div role="status" className="absolute -right-[76px] top-12 z-50 w-72 max-w-[calc(100vw-24px)] rounded-2xl border border-slate-200/80 bg-white/98 p-4 shadow-[0_20px_50px_-16px_rgba(15,23,42,0.2)] backdrop-blur-xl sm:right-0 dark:border-white/10 dark:bg-[#0d182d]/98 dark:shadow-[0_24px_56px_-16px_rgba(0,0,0,0.72)]">
                  <div className="flex items-center justify-between">
                    <p className="text-xs font-bold tracking-tight text-slate-900 dark:text-white">Research Alerts</p>
                    <span className="rounded-full bg-emerald-500/10 px-2 py-0.5 text-[10px] font-semibold text-emerald-700 ring-1 ring-inset ring-emerald-500/20 dark:bg-emerald-400/10 dark:text-emerald-300 dark:ring-emerald-400/25">All clear</span>
                  </div>
                  <p className="mt-2 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                    Workspace <span className="font-semibold text-slate-900 dark:text-white">{activeWorkspace.name}</span> is synchronized ({activeWorkspacePapers.length} {activeWorkspacePapers.length === 1 ? 'paper' : 'papers'}).
                  </p>
                </div>
              )}
            </div>

            <button
              type="button"
              onClick={toggleTheme}
              aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
              title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
              className="flex h-9 w-9 items-center justify-center rounded-full border border-transparent text-slate-500 transition-[background-color,border-color,color,transform] duration-150 hover:bg-slate-100 hover:text-amber-600 active:scale-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 dark:text-slate-400 dark:hover:bg-white/[0.07] dark:hover:text-amber-300"
            >
              {theme === 'dark' ? (
                <Sun className="h-[18px] w-[18px] text-amber-400" />
              ) : (
                <Moon className="h-[18px] w-[18px] stroke-[1.8]" />
              )}
            </button>

            <div className="relative sm:ml-1.5 sm:border-l sm:border-slate-200/80 sm:pl-3 dark:sm:border-white/10" ref={avatarRef}>
              <button
                type="button"
                onClick={() => setIsAvatarOpen(value => !value)}
                aria-label="Open user menu"
                aria-haspopup="menu"
                aria-expanded={isAvatarOpen}
                className="group flex items-center gap-1 rounded-full p-0.5 pr-1 transition-[background-color,transform] duration-150 hover:bg-slate-100 active:scale-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 dark:hover:bg-white/[0.07]"
              >
                <span className="flex h-8 w-8 items-center justify-center rounded-full bg-gradient-to-br from-blue-600 via-indigo-600 to-violet-700 text-[11px] font-bold tracking-tight text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.35),0_2px_8px_-2px_rgba(79,70,229,0.5)] ring-2 ring-white dark:ring-[#090f1d] sm:h-8 sm:w-8">
                  {initials}
                </span>
                <ChevronDown className={`hidden h-3.5 w-3.5 text-slate-400 transition-transform duration-150 group-hover:text-slate-700 dark:group-hover:text-slate-200 sm:block ${isAvatarOpen ? 'rotate-180' : ''}`} />
              </button>
              {isAvatarOpen && (
                <div role="menu" className="absolute right-0 top-12 z-50 w-60 overflow-hidden rounded-2xl border border-slate-200/80 bg-white/98 py-1.5 shadow-[0_20px_50px_-16px_rgba(15,23,42,0.2)] backdrop-blur-xl dark:border-white/10 dark:bg-[#0d182d]/98 dark:shadow-[0_24px_56px_-16px_rgba(0,0,0,0.72)]">
                  <div className="border-b border-slate-200/70 px-3.5 py-2.5 dark:border-white/[0.08]">
                    <p className="truncate text-xs font-bold text-slate-900 dark:text-white">{rawName}</p>
                    <p className="truncate text-[11px] text-slate-500 dark:text-slate-400">{userEmail}</p>
                  </div>
                  <div className="p-1">
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => { setIsAvatarOpen(false); setIsProfileOpen(true); }}
                      className="flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-left text-xs font-medium text-slate-700 transition-colors hover:bg-slate-100 hover:text-slate-950 dark:text-slate-200 dark:hover:bg-white/[0.07] dark:hover:text-white"
                    >
                      <UserRound className="h-4 w-4 text-slate-400" />Profile &amp; Workspace
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => { setIsAvatarOpen(false); setIsSettingsOpen(true); }}
                      className="flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-left text-xs font-medium text-slate-700 transition-colors hover:bg-slate-100 hover:text-slate-950 dark:text-slate-200 dark:hover:bg-white/[0.07] dark:hover:text-white"
                    >
                      <Settings className="h-4 w-4 text-slate-400" />Settings
                    </button>
                  </div>
                  <div className="border-t border-slate-200/70 p-1 dark:border-white/[0.08]">
                    <button
                      type="button"
                      role="menuitem"
                      disabled={isLoggingOut}
                      onClick={() => {
                        if (isLoggingOut) return;
                        setIsAvatarOpen(false);
                        void onLogout?.();
                      }}
                      className="flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-left text-xs font-medium text-rose-600 transition-colors hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-60 dark:text-rose-400 dark:hover:bg-rose-500/10"
                    >
                      <LogOut className="h-4 w-4" />{isLoggingOut ? 'Logging out...' : 'Log out'}
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      </header>

      <SettingsModal isOpen={isSettingsOpen} onClose={() => setIsSettingsOpen(false)} />
      <ProfileModal isOpen={isProfileOpen} onClose={() => setIsProfileOpen(false)} />
    </>
  );
};
