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
      <header className="sticky top-0 z-50 flex h-16 shrink-0 items-center gap-1.5 border-b border-slate-200/75 bg-white/88 px-2 shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_8px_24px_-18px_rgba(15,23,42,0.22)] backdrop-blur-xl sm:gap-4 sm:px-5 dark:border-white/[0.08] dark:bg-[#081020]/86 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.04),0_10px_28px_-16px_rgba(0,0,0,0.68)]">
        <div className="flex min-w-0 flex-1 items-center gap-1 sm:gap-3 xl:gap-4">
          <button
            id="sidebar-toggle-button"
            type="button"
            onClick={toggleSidebar}
            aria-label="Toggle navigation"
            aria-expanded={isSidebarOpen}
            aria-controls="primary-sidebar-drawer"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-transparent text-slate-600 transition-[background-color,border-color,color,transform] duration-150 hover:border-slate-200/80 hover:bg-slate-100/80 hover:text-slate-950 active:scale-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50 dark:text-slate-300 dark:hover:border-white/10 dark:hover:bg-white/[0.07] dark:hover:text-white"
          >
            <span className={`motion-safe:transition-transform motion-safe:duration-200 ${isSidebarOpen ? 'rotate-90' : ''}`}>
              {isSidebarOpen ? <X className="size-5" /> : (
                <>
                  <Menu className="size-5 md:hidden" />
                  <PanelLeft className="hidden size-5 md:block" />
                </>
              )}
            </span>
          </button>

          <button
            type="button"
            onClick={() => setActivePage('dashboard')}
            aria-label="ResearchGraph AI home"
            className="group flex min-w-0 shrink-0 items-center gap-2.5 rounded-xl p-1 sm:pr-2.5 text-left transition-colors duration-150 hover:bg-slate-100/70 active:scale-[0.99] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50 dark:hover:bg-white/[0.05]"
          >
            <span className="grid size-8 place-items-center rounded-[11px] sm:size-9 border border-white/60 bg-gradient-to-br from-blue-500 via-blue-600 to-indigo-600 text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.4),0_6px_16px_-4px_rgba(37,99,235,0.5)] motion-safe:transition-transform duration-200 motion-safe:group-hover:scale-105 dark:border-sky-300/25">
              <Network className="size-5 stroke-[1.85]" />
            </span>
            <span className="hidden truncate text-[16.5px] font-bold tracking-[-0.035em] text-slate-900 dark:text-white sm:inline">
              ResearchGraph <span className="bg-gradient-to-r from-blue-600 via-indigo-600 to-violet-600 bg-clip-text text-transparent dark:from-sky-400 dark:via-blue-400 dark:to-indigo-400">AI</span>
            </span>
          </button>

          <span aria-hidden="true" className="hidden h-5 w-px shrink-0 bg-slate-200/80 lg:block dark:bg-white/10" />
          <button
            type="button"
            onClick={() => setActivePage('workspace')}
            title="Switch or manage active research workspace"
            className="hidden h-9 min-w-0 items-center gap-2 rounded-xl border border-slate-200/80 bg-slate-50/90 px-2.5 text-xs font-semibold text-slate-700 shadow-[0_1px_2px_rgba(15,23,42,0.04)] transition-[background-color,border-color,color,box-shadow] duration-150 hover:border-blue-300/80 hover:bg-white hover:text-blue-700 hover:shadow-[0_4px_12px_-6px_rgba(37,99,235,0.3)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50 lg:inline-flex dark:border-white/10 dark:bg-white/[0.04] dark:text-slate-200 dark:hover:border-sky-400/35 dark:hover:bg-white/[0.08] dark:hover:text-sky-300"
          >
            <FolderKanban className="h-3.5 w-3.5 shrink-0 text-blue-600 dark:text-sky-400" />
            <span className="max-w-[152px] truncate">{activeWorkspace.name}</span>
            <span className="rounded-md bg-blue-600/10 px-1.5 py-0.5 text-[10px] font-bold tabular-nums text-blue-700 dark:bg-sky-400/15 dark:text-sky-300">
              {activeWorkspacePapers.length}
            </span>
          </button>

          <form role="search" onSubmit={submitSearch} className="group relative mx-auto flex min-w-0 flex-1 sm:max-w-[540px] items-center">
            <Search aria-hidden="true" className="pointer-events-none absolute left-3 h-4 w-4 text-slate-400 transition-colors duration-150 group-focus-within:text-blue-600 dark:text-slate-400 dark:group-focus-within:text-sky-400 sm:left-3.5" />
            <input
              ref={inputRef}
              type="search"
              value={query}
              onChange={event => setQuery(event.target.value)}
              aria-label="Search papers, authors, and topics"
              placeholder="Search papers, authors, topics..."
              className="h-9 min-w-0 w-full rounded-xl border border-slate-200/85 bg-slate-100/70 pl-9 pr-3 text-[12.5px] font-medium text-slate-900 shadow-[inset_0_1px_2px_rgba(15,23,42,0.04)] outline-none transition-[background-color,box-shadow,border-color] duration-200 placeholder:text-slate-500 max-sm:placeholder:text-transparent hover:border-slate-300/90 hover:bg-slate-100/95 focus:border-blue-400/90 focus:bg-white focus:ring-4 focus:ring-blue-500/12 sm:h-10 sm:pl-10 sm:pr-[76px] sm:text-[13px] dark:border-white/10 dark:bg-white/[0.045] dark:text-white dark:shadow-none dark:hover:border-white/15 dark:hover:bg-white/[0.065] dark:sm:placeholder:text-slate-400 dark:focus:border-sky-400/60 dark:focus:bg-[#0d182d] dark:focus:ring-sky-500/15"
            />
            {!query && (
              <span aria-hidden="true" className="pointer-events-none absolute left-9 text-xs text-slate-500 dark:text-slate-400 sm:hidden">
                Search
              </span>
            )}
            <button
              type="submit"
              aria-label="Submit search"
              className="hidden sm:inline-flex absolute right-2 rounded-lg px-1 py-0.5 text-slate-400 transition-colors hover:text-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 dark:hover:text-sky-400"
            >
              <kbd className="rounded-md border border-slate-200/90 bg-white px-1.5 py-0.5 text-[10px] font-semibold tracking-wide text-slate-500 shadow-[0_1px_0_rgba(15,23,42,0.08)] dark:border-white/10 dark:bg-slate-800/90 dark:text-slate-300 dark:shadow-none">{shortcut}</kbd>
            </button>
          </form>
        </div>

        <div className="flex shrink-0 items-center gap-0.5 sm:gap-1.5">
          <div className="relative" ref={bellRef}>
            <button
              type="button"
              onClick={() => setIsBellOpen(value => !value)}
              aria-label="Notifications"
              aria-expanded={isBellOpen}
              className={`relative flex h-9 w-9 items-center justify-center rounded-xl border transition-[background-color,border-color,color,transform] duration-150 active:scale-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50 ${
                isBellOpen
                  ? 'border-blue-200 bg-blue-50 text-blue-700 dark:border-sky-400/30 dark:bg-sky-400/10 dark:text-sky-300'
                  : 'border-transparent text-slate-600 hover:border-slate-200/80 hover:bg-slate-100/80 hover:text-slate-950 dark:text-slate-300 dark:hover:border-white/10 dark:hover:bg-white/[0.07] dark:hover:text-white'
              }`}
            >
              <Bell className="h-[18px] w-[18px]" />
              <span className="sr-only">Notifications</span>
            </button>
            {isBellOpen && (
              <div role="status" className="absolute -right-[76px] top-12 z-50 w-72 max-w-[calc(100vw-24px)] rounded-2xl border border-slate-200/80 bg-white/95 p-4 shadow-[0_20px_50px_-16px_rgba(15,23,42,0.22)] backdrop-blur-xl sm:right-0 dark:border-white/10 dark:bg-[#0d182d]/95 dark:shadow-[0_24px_56px_-16px_rgba(0,0,0,0.72)]">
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
            className="flex h-9 w-9 items-center justify-center rounded-xl border border-transparent text-slate-600 transition-[background-color,border-color,color,transform] duration-150 hover:border-amber-200/80 hover:bg-amber-50/80 hover:text-amber-600 active:scale-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50 dark:text-slate-300 dark:hover:border-white/10 dark:hover:bg-white/[0.07] dark:hover:text-amber-300"
          >
            {theme === 'dark' ? (
              <Sun className="h-[18px] w-[18px] text-amber-400" />
            ) : (
              <Moon className="h-[18px] w-[18px]" />
            )}
          </button>

          <div className="relative sm:ml-1.5 sm:border-l sm:border-slate-200/80 sm:pl-3.5 dark:sm:border-white/10" ref={avatarRef}>
            <button
              type="button"
              onClick={() => setIsAvatarOpen(value => !value)}
              aria-label="Open user menu"
              aria-haspopup="menu"
              aria-expanded={isAvatarOpen}
              className="group flex items-center gap-1.5 rounded-full p-0.5 transition-[background-color,transform] duration-150 hover:bg-slate-100/80 active:scale-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50 dark:hover:bg-white/[0.06]"
            >
              <span className="flex h-8 w-8 items-center justify-center rounded-full border border-white/80 bg-gradient-to-br from-blue-600 via-indigo-600 to-violet-700 text-[11px] font-bold tracking-tight text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.35),0_4px_12px_-3px_rgba(79,70,229,0.55)] ring-2 ring-slate-200/60 dark:border-sky-300/30 dark:ring-white/10 sm:h-9 sm:w-9">
                {initials}
              </span>
              <ChevronDown className={`hidden h-3.5 w-3.5 text-slate-400 transition-transform duration-150 group-hover:text-slate-700 dark:group-hover:text-slate-200 sm:block ${isAvatarOpen ? 'rotate-180' : ''}`} />
            </button>
            {isAvatarOpen && (
              <div role="menu" className="absolute right-0 top-12 z-50 w-60 overflow-hidden rounded-2xl border border-slate-200/80 bg-white/95 py-1.5 shadow-[0_20px_50px_-16px_rgba(15,23,42,0.22)] backdrop-blur-xl dark:border-white/10 dark:bg-[#0d182d]/95 dark:shadow-[0_24px_56px_-16px_rgba(0,0,0,0.72)]">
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
      </header>

      <SettingsModal isOpen={isSettingsOpen} onClose={() => setIsSettingsOpen(false)} />
      <ProfileModal isOpen={isProfileOpen} onClose={() => setIsProfileOpen(false)} />
    </>
  );
};
