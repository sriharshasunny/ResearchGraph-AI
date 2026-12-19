import React, { useEffect, useRef, useState } from 'react';
import { useApp } from '../context/AppContext';
import { useAuth } from '../context/AuthContext';
import {
  Bell,
  ChevronDown,
  FolderKanban,
  LogOut,
  Menu,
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
      <header className="rg-glass sticky top-0 z-50 flex h-[64px] shrink-0 items-center gap-2 border-x-0 border-t-0 px-3 sm:gap-4 sm:px-5">
        <div className="flex min-w-0 flex-1 items-center gap-2.5 sm:gap-4">
          <button
            id="sidebar-toggle-button"
            type="button"
            onClick={toggleSidebar}
            aria-label="Toggle navigation"
            aria-expanded={isSidebarOpen}
            aria-controls="primary-sidebar-drawer"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-transparent text-slate-600 transition-colors duration-150 hover:border-blue-200/70 hover:bg-blue-50/70 hover:text-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50 dark:text-slate-300 dark:hover:border-slate-700 dark:hover:bg-slate-800/70 dark:hover:text-white"
          >
            <Menu className="h-5 w-5" />
          </button>

          <button
            type="button"
            onClick={() => setActivePage('dashboard')}
            aria-label="ResearchGraph AI home"
            className="group flex min-w-0 shrink-0 items-center gap-2.5 rounded-xl p-1 pr-2 text-left transition-colors duration-150 hover:bg-blue-50/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50 dark:hover:bg-slate-800/60"
          >
            <span className="grid h-8 w-8 place-items-center rounded-xl border border-white/70 bg-gradient-to-br from-blue-500 via-blue-600 to-indigo-600 text-white shadow-[0_3px_12px_rgba(37,99,235,0.3)] transition-transform duration-150 group-hover:scale-105 dark:border-blue-400/30">
              <Network className="h-4 w-4" />
            </span>
            <span className="hidden truncate text-[16px] font-extrabold tracking-tight text-slate-900 dark:text-white sm:inline">
              ResearchGraph <span className="bg-gradient-to-r from-blue-600 to-indigo-600 bg-clip-text text-transparent dark:from-sky-400 dark:to-indigo-400">AI</span>
            </span>
          </button>

          <button
            type="button"
            onClick={() => setActivePage('workspace')}
            title="Switch or manage active research workspace"
            className="hidden items-center gap-2 rounded-full border border-blue-200/70 bg-white/70 px-3 py-1.5 text-xs font-semibold text-slate-700 shadow-2xs backdrop-blur-md transition hover:border-blue-300 hover:bg-white hover:text-blue-700 lg:inline-flex dark:border-slate-700/80 dark:bg-slate-900/65 dark:text-slate-200 dark:hover:border-sky-500/40 dark:hover:text-white"
          >
            <FolderKanban className="h-3.5 w-3.5 text-blue-600 dark:text-sky-400" />
            <span className="max-w-[160px] truncate">{activeWorkspace.name}</span>
            <span className="rounded-full bg-blue-100/90 px-1.5 py-0.2 text-[10px] font-bold text-blue-700 dark:bg-blue-950/70 dark:text-sky-300">
              {activeWorkspacePapers.length}
            </span>
          </button>

          <form role="search" onSubmit={submitSearch} className="group relative ml-auto flex min-w-0 flex-1 sm:max-w-[640px] items-center">
            <Search aria-hidden="true" className="pointer-events-none absolute left-3 h-4 w-4 text-slate-400 transition-colors group-focus-within:text-blue-600 dark:group-focus-within:text-sky-400 sm:left-3.5" />
            <input
              ref={inputRef}
              type="search"
              value={query}
              onChange={event => setQuery(event.target.value)}
              aria-label="Search papers, authors, and topics"
              placeholder="Search papers, authors, topics..."
              className="h-9 w-full rounded-full border border-slate-200/85 bg-white/75 pl-9 pr-3 text-[12.5px] font-medium text-slate-900 outline-none backdrop-blur-md transition-all duration-150 placeholder:text-slate-400 focus:border-blue-400 focus:bg-white focus:ring-4 focus:ring-blue-500/15 sm:h-10 sm:pl-10 sm:pr-[74px] sm:text-[13px] dark:border-slate-700/80 dark:bg-slate-900/75 dark:text-white dark:placeholder:text-slate-500 dark:focus:border-sky-500 dark:focus:bg-slate-900"
            />
            <button
              type="submit"
              aria-label="Submit search"
              className="hidden sm:inline-flex absolute right-2 rounded-lg px-1.5 py-1 text-slate-400 transition-colors hover:text-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 dark:hover:text-sky-400"
            >
              <kbd className="rounded-md border border-slate-200/90 bg-white/90 px-1.5 py-0.5 text-[10px] font-semibold text-slate-500 shadow-2xs dark:border-slate-700 dark:bg-slate-800 dark:text-slate-400">{shortcut}</kbd>
            </button>
          </form>
        </div>

        <div className="flex shrink-0 items-center gap-1 sm:gap-1.5">
          <div className="relative" ref={bellRef}>
            <button
              type="button"
              onClick={() => setIsBellOpen(value => !value)}
              aria-label="Notifications"
              aria-expanded={isBellOpen}
              className="relative flex h-9 w-9 items-center justify-center rounded-xl border border-transparent text-slate-600 transition-colors duration-150 hover:border-blue-200/70 hover:bg-blue-50/70 hover:text-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50 dark:text-slate-300 dark:hover:border-slate-700 dark:hover:bg-slate-800/70 dark:hover:text-white"
            >
              <Bell className="h-[18px] w-[18px]" />
              <span className="sr-only">Notifications</span>
            </button>
            {isBellOpen && (
              <div role="status" className="rg-glass-elevated absolute right-0 top-11 z-50 w-72 rounded-2xl p-4">
                <div className="flex items-center justify-between">
                  <p className="text-xs font-bold text-slate-900 dark:text-white">Research Alerts</p>
                  <span className="rounded-full bg-blue-100 px-2 py-0.5 text-[10px] font-semibold text-blue-700 dark:bg-blue-950/70 dark:text-sky-300">All clear</span>
                </div>
                <p className="mt-2 text-xs text-slate-600 dark:text-slate-300">
                  Workspace <span className="font-semibold">{activeWorkspace.name}</span> is synchronized ({activeWorkspacePapers.length} papers).
                </p>
              </div>
            )}
          </div>

          <button
            type="button"
            onClick={toggleTheme}
            aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            className="flex h-9 w-9 items-center justify-center rounded-xl border border-transparent text-slate-600 transition-colors duration-150 hover:border-amber-200/70 hover:bg-amber-50/70 hover:text-amber-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50 dark:text-slate-300 dark:hover:border-slate-700 dark:hover:bg-slate-800 dark:hover:text-amber-400"
          >
            {theme === 'dark' ? (
              <Sun className="h-[18px] w-[18px] text-amber-400" />
            ) : (
              <Moon className="h-[18px] w-[18px]" />
            )}
          </button>

          <div className="relative" ref={avatarRef}>
            <button
              type="button"
              onClick={() => setIsAvatarOpen(value => !value)}
              aria-label="Open user menu"
              aria-haspopup="menu"
              aria-expanded={isAvatarOpen}
              className="group flex items-center gap-1.5 rounded-full p-0.5 transition-colors duration-150 hover:bg-blue-50/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50 dark:hover:bg-slate-800/70"
            >
              <span className="flex h-8 w-8 items-center justify-center rounded-full border border-white/80 bg-gradient-to-br from-blue-600 via-blue-500 to-indigo-600 text-[11px] font-bold text-white shadow-[0_2px_10px_rgba(37,99,235,0.35)] ring-2 ring-white/80 dark:border-sky-400/30 dark:ring-slate-800 sm:h-9 sm:w-9">
                {initials}
              </span>
              <ChevronDown className="hidden h-3.5 w-3.5 text-slate-400 transition-colors group-hover:text-blue-600 dark:group-hover:text-sky-400 sm:block" />
            </button>
            {isAvatarOpen && (
              <div role="menu" className="rg-glass-elevated absolute right-0 top-11 z-50 w-56 overflow-hidden rounded-2xl py-1.5">
                <div className="border-b border-slate-200/70 px-3.5 py-2.5 dark:border-slate-700/70">
                  <p className="truncate text-xs font-bold text-slate-900 dark:text-white">{rawName}</p>
                  <p className="truncate text-[11px] text-slate-500 dark:text-slate-400">{userEmail}</p>
                </div>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => { setIsAvatarOpen(false); setIsProfileOpen(true); }}
                  className="flex w-full items-center gap-2.5 px-3.5 py-2 text-left text-xs font-medium text-slate-700 transition hover:bg-blue-50/70 hover:text-blue-700 dark:text-slate-300 dark:hover:bg-slate-800/70 dark:hover:text-sky-400"
                >
                  <UserRound className="h-4 w-4" />Profile & Workspace
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => { setIsAvatarOpen(false); setIsSettingsOpen(true); }}
                  className="flex w-full items-center gap-2.5 px-3.5 py-2 text-left text-xs font-medium text-slate-700 transition hover:bg-blue-50/70 hover:text-blue-700 dark:text-slate-300 dark:hover:bg-slate-800/70 dark:hover:text-sky-400"
                >
                  <Settings className="h-4 w-4" />Settings
                </button>
                <button
                  type="button"
                  role="menuitem"
                  disabled={isLoggingOut}
                  onClick={() => {
                    if (isLoggingOut) return;
                    setIsAvatarOpen(false);
                    void onLogout?.();
                  }}
                  className="flex w-full items-center gap-2.5 px-3.5 py-2 text-left text-xs font-medium text-rose-600 transition hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-60 dark:hover:bg-rose-950/40"
                >
                  <LogOut className="h-4 w-4" />{isLoggingOut ? 'Logging out...' : 'Log out'}
                </button>
              </div>
            )}
          </div>
        </div>
      </header>

      <SettingsModal isOpen={isSettingsOpen} onClose={() => setIsSettingsOpen(false)} />
      <ProfileModal isOpen={isProfileOpen} onClose={() => setIsProfileOpen(false)} />
    </>
  );
};
