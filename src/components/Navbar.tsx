import React, { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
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
  PanelLeft,
  Search,
  Settings,
  Sun,
  UserRound,
  X,
} from 'lucide-react';
import { ProfileModal } from './ProfileModal';
import { SettingsModal } from './SettingsModal';

interface NavbarProps {
  onLogout?: () => void | Promise<void>;
  isLoggingOut?: boolean;
}

const IOS_POP_SPRING = { type: 'spring', stiffness: 480, damping: 32, mass: 0.7 } as const;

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
  const reduceMotion = useReducedMotion();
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

  const popoverMotion = reduceMotion
    ? { initial: { opacity: 0 }, animate: { opacity: 1 }, exit: { opacity: 0 }, transition: { duration: 0.1 } }
    : {
        initial: { opacity: 0, scale: 0.92, y: -8 },
        animate: { opacity: 1, scale: 1, y: 0 },
        exit: { opacity: 0, scale: 0.94, y: -6 },
        transition: IOS_POP_SPRING,
      };

  return (
    <>
      <header className="sticky top-0 z-50 flex h-16 shrink-0 items-center border-b border-slate-200/80 bg-white/95 shadow-[0_1px_2px_rgba(15,23,42,0.03)] backdrop-blur-2xl dark:border-white/[0.08] dark:bg-[#090f1d]/95 dark:shadow-[0_1px_0_rgba(255,255,255,0.04)]">
        {/* Left rail-aligned toggle cap — forms a continuous vertical hairline with the 72px desktop sidebar rail */}
        <div className="flex h-full shrink-0 items-center justify-center pl-2 sm:pl-3 md:w-[72px] md:border-r md:border-slate-200/80 md:px-0 dark:md:border-white/[0.08]">
          <motion.button
            id="sidebar-toggle-button"
            type="button"
            whileTap={reduceMotion ? undefined : { scale: 0.9 }}
            transition={reduceMotion ? { duration: 0 } : IOS_POP_SPRING}
            onClick={toggleSidebar}
            aria-label="Toggle navigation"
            aria-expanded={isSidebarOpen}
            aria-controls="primary-sidebar-drawer"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-slate-200/70 bg-slate-50 text-slate-600 shadow-[inset_0_1px_0_rgba(255,255,255,0.8)] transition-colors duration-150 hover:bg-slate-100 hover:text-slate-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 dark:border-white/10 dark:bg-white/[0.05] dark:text-slate-300 dark:shadow-none dark:hover:bg-white/10 dark:hover:text-white"
          >
            <AnimatePresence mode="wait" initial={false}>
              <motion.span
                key={isSidebarOpen ? 'open' : 'closed'}
                initial={reduceMotion ? false : { rotate: -60, opacity: 0, scale: 0.7 }}
                animate={{ rotate: 0, opacity: 1, scale: 1 }}
                exit={reduceMotion ? undefined : { rotate: 60, opacity: 0, scale: 0.7 }}
                transition={reduceMotion ? { duration: 0 } : { duration: 0.14 }}
                className="flex items-center justify-center"
              >
                {isSidebarOpen ? (
                  <X className="size-[18px] stroke-[2]" />
                ) : (
                  <>
                    <Menu className="size-[18px] stroke-[2] md:hidden" />
                    <PanelLeft className="hidden size-[18px] stroke-[1.95] md:block" />
                  </>
                )}
              </motion.span>
            </AnimatePresence>
          </motion.button>
        </div>

        <div className="flex min-w-0 flex-1 items-center gap-2 px-2 sm:gap-3.5 sm:px-5">
          <motion.button
            type="button"
            whileTap={reduceMotion ? undefined : { scale: 0.96 }}
            transition={reduceMotion ? { duration: 0 } : IOS_POP_SPRING}
            onClick={() => setActivePage('dashboard')}
            aria-label="ResearchGraph AI home"
            className="group flex min-w-0 shrink-0 items-center gap-2.5 rounded-2xl py-1 pr-2 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40"
          >
            <span className="grid size-8 place-items-center rounded-[11px] bg-gradient-to-br from-[#38A1FF] via-[#0A84FF] to-[#5E5CE6] text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.45),0_6px_16px_-4px_rgba(10,132,255,0.55)] transition-transform duration-200 group-hover:scale-105 sm:size-9 sm:rounded-[12px]">
              <Network className="size-[18px] stroke-[2]" />
            </span>
            <span className="hidden truncate text-[16px] font-bold tracking-[-0.03em] text-slate-900 dark:text-white sm:inline">
              ResearchGraph <span className="bg-gradient-to-r from-[#0A84FF] via-[#5E5CE6] to-[#AF52DE] bg-clip-text text-transparent">AI</span>
            </span>
          </motion.button>

          <span aria-hidden="true" className="hidden h-5 w-px shrink-0 bg-slate-200/80 lg:block dark:bg-white/10" />

          <motion.button
            type="button"
            whileTap={reduceMotion ? undefined : { scale: 0.96 }}
            transition={reduceMotion ? { duration: 0 } : IOS_POP_SPRING}
            onClick={() => setActivePage('workspace')}
            title="Switch or manage active research workspace"
            className="hidden h-9 min-w-0 items-center gap-2 rounded-full border border-slate-200/85 bg-white pl-1.5 pr-3 text-xs font-semibold text-slate-700 shadow-[0_1px_3px_rgba(15,23,42,0.04)] transition-[border-color,color,box-shadow] duration-150 hover:border-indigo-300 hover:text-indigo-700 hover:shadow-[0_4px_14px_-4px_rgba(94,92,230,0.28)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500/40 lg:inline-flex dark:border-white/10 dark:bg-white/[0.05] dark:text-slate-200 dark:hover:border-indigo-400/40 dark:hover:bg-white/10 dark:hover:text-indigo-300"
          >
            <span className="grid size-6 shrink-0 place-items-center rounded-full bg-gradient-to-br from-[#7D7AFF] via-[#5E5CE6] to-[#4338CA] text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.4)]">
              <FolderKanban className="h-3.5 w-3.5 stroke-[2]" />
            </span>
            <span className="max-w-[144px] truncate">{activeWorkspace.name}</span>
            <span className="inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-indigo-500/10 px-1.5 text-[10px] font-bold tabular-nums text-indigo-700 dark:bg-indigo-400/20 dark:text-indigo-200">
              {activeWorkspacePapers.length}
            </span>
          </motion.button>

          <form role="search" onSubmit={submitSearch} className="group relative mx-auto flex min-w-0 flex-1 items-center sm:max-w-[500px]">
            <Search aria-hidden="true" className="pointer-events-none absolute left-3.5 h-4 w-4 text-slate-400 transition-colors duration-150 group-focus-within:text-[#0A84FF] dark:text-slate-500 dark:group-focus-within:text-[#5AC8FA]" />
            <input
              ref={inputRef}
              type="search"
              value={query}
              onChange={event => setQuery(event.target.value)}
              aria-label="Search papers, authors, and topics"
              placeholder="Search papers, authors, topics..."
              className="h-9 min-w-0 w-full rounded-full border border-slate-200/85 bg-slate-100/75 pl-10 pr-3 text-[12.5px] font-medium text-slate-900 shadow-[inset_0_1px_2px_rgba(15,23,42,0.04)] outline-none transition-[background-color,box-shadow,border-color] duration-200 placeholder:text-slate-400 max-sm:placeholder:text-transparent hover:border-slate-300 hover:bg-white focus:border-[#0A84FF]/60 focus:bg-white focus:ring-4 focus:ring-sky-500/15 sm:h-10 sm:pr-[78px] sm:text-[13px] dark:border-white/10 dark:bg-white/[0.06] dark:text-white dark:shadow-none dark:hover:border-white/20 dark:hover:bg-white/10 dark:sm:placeholder:text-slate-400 dark:focus:border-[#5AC8FA]/60 dark:focus:bg-[#0e192e] dark:focus:ring-sky-400/20"
            />
            {!query && (
              <span aria-hidden="true" className="pointer-events-none absolute left-10 text-xs text-slate-400 dark:text-slate-500 sm:hidden">
                Search
              </span>
            )}
            <button
              type="submit"
              aria-label="Submit search"
              className="absolute right-2.5 hidden rounded-full px-1 py-0.5 text-slate-400 transition-colors hover:text-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 sm:inline-flex dark:hover:text-sky-400"
            >
              <kbd className="rounded-full border border-slate-200 bg-white px-2 py-0.5 text-[10px] font-semibold tracking-wide text-slate-500 shadow-[0_1px_2px_rgba(15,23,42,0.06)] dark:border-white/10 dark:bg-[#13203b] dark:text-slate-300 dark:shadow-none">{shortcut}</kbd>
            </button>
          </form>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            <div className="relative" ref={bellRef}>
              <motion.button
                type="button"
                whileTap={reduceMotion ? undefined : { scale: 0.9 }}
                transition={reduceMotion ? { duration: 0 } : IOS_POP_SPRING}
                onClick={() => setIsBellOpen(value => !value)}
                aria-label="Notifications"
                aria-expanded={isBellOpen}
                className={`relative flex h-9 w-9 items-center justify-center rounded-full border transition-[background-color,border-color,color,box-shadow] duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 ${
                  isBellOpen
                    ? 'border-blue-200 bg-gradient-to-br from-[#38A1FF] to-[#0A84FF] text-white shadow-[0_6px_16px_-4px_rgba(10,132,255,0.6)] dark:border-sky-400/30'
                    : 'border-slate-200/75 bg-slate-50 text-slate-600 hover:bg-white hover:text-[#0A84FF] hover:shadow-[0_2px_8px_-2px_rgba(15,23,42,0.12)] dark:border-white/10 dark:bg-white/[0.05] dark:text-slate-300 dark:hover:bg-white/10 dark:hover:text-[#5AC8FA]'
                }`}
              >
                <Bell className="h-[17px] w-[17px] stroke-[1.9]" />
                <span aria-hidden="true" className={`absolute right-1.5 top-1.5 size-2 rounded-full ring-2 ${isBellOpen ? 'bg-white ring-[#0A84FF]' : 'bg-[#FF375F] ring-slate-50 dark:ring-[#0c1425]'}`} />
                <span className="sr-only">Notifications</span>
              </motion.button>
              <AnimatePresence>
                {isBellOpen && (
                  <motion.div
                    role="status"
                    {...popoverMotion}
                    className="absolute -right-[76px] top-12 z-50 w-72 max-w-[calc(100vw-24px)] origin-top-right rounded-2xl border border-slate-200 bg-white p-4 shadow-[0_20px_50px_-14px_rgba(15,23,42,0.25)] sm:right-0 dark:border-white/10 dark:bg-[#0d182d] dark:shadow-[0_24px_56px_-14px_rgba(0,0,0,0.8)]"
                  >
                    <div className="flex items-center justify-between">
                      <p className="text-xs font-bold tracking-tight text-slate-900 dark:text-white">Research Alerts</p>
                      <span className="rounded-full bg-emerald-500/10 px-2 py-0.5 text-[10px] font-semibold text-emerald-700 ring-1 ring-inset ring-emerald-500/20 dark:bg-emerald-400/10 dark:text-emerald-300 dark:ring-emerald-400/25">All clear</span>
                    </div>
                    <p className="mt-2 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                      Workspace <span className="font-semibold text-slate-900 dark:text-white">{activeWorkspace.name}</span> is synchronized ({activeWorkspacePapers.length} {activeWorkspacePapers.length === 1 ? 'paper' : 'papers'}).
                    </p>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>

            <motion.button
              type="button"
              whileTap={reduceMotion ? undefined : { scale: 0.9 }}
              transition={reduceMotion ? { duration: 0 } : IOS_POP_SPRING}
              onClick={toggleTheme}
              aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
              title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
              className={`flex h-9 w-9 items-center justify-center rounded-full border transition-[background-color,border-color,color,box-shadow] duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 ${
                theme === 'dark'
                  ? 'border-amber-400/30 bg-amber-400/15 text-amber-300 hover:bg-amber-400/20 hover:shadow-[0_4px_14px_-4px_rgba(251,191,36,0.45)]'
                  : 'border-slate-200/75 bg-slate-50 text-indigo-600 hover:bg-white hover:text-indigo-700 hover:shadow-[0_2px_8px_-2px_rgba(79,70,229,0.2)]'
              }`}
            >
              <AnimatePresence mode="wait" initial={false}>
                <motion.span
                  key={theme}
                  initial={reduceMotion ? false : { rotate: -90, opacity: 0, scale: 0.6 }}
                  animate={{ rotate: 0, opacity: 1, scale: 1 }}
                  exit={reduceMotion ? undefined : { rotate: 90, opacity: 0, scale: 0.6 }}
                  transition={reduceMotion ? { duration: 0 } : IOS_POP_SPRING}
                  className="flex items-center justify-center"
                >
                  {theme === 'dark' ? (
                    <Sun className="h-[17px] w-[17px] stroke-[2]" />
                  ) : (
                    <Moon className="h-[17px] w-[17px] stroke-[1.9]" />
                  )}
                </motion.span>
              </AnimatePresence>
            </motion.button>

            <div className="relative sm:ml-1 sm:border-l sm:border-slate-200/80 sm:pl-2.5 dark:sm:border-white/10" ref={avatarRef}>
              <motion.button
                type="button"
                whileTap={reduceMotion ? undefined : { scale: 0.94 }}
                transition={reduceMotion ? { duration: 0 } : IOS_POP_SPRING}
                onClick={() => setIsAvatarOpen(value => !value)}
                aria-label="Open user menu"
                aria-haspopup="menu"
                aria-expanded={isAvatarOpen}
                className="group flex items-center gap-1 rounded-full p-0.5 pr-1.5 transition-colors duration-150 hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 dark:hover:bg-white/10"
              >
                <span className="flex h-8 w-8 items-center justify-center rounded-full bg-gradient-to-br from-[#0A84FF] via-[#5E5CE6] to-[#AF52DE] text-[11px] font-bold tracking-tight text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.45),0_4px_12px_-3px_rgba(94,92,230,0.6)] ring-2 ring-white dark:ring-[#090f1d]">
                  {initials}
                </span>
                <ChevronDown className={`hidden h-3.5 w-3.5 text-slate-400 transition-transform duration-200 group-hover:text-slate-700 dark:group-hover:text-slate-200 sm:block ${isAvatarOpen ? 'rotate-180' : ''}`} />
              </motion.button>
              <AnimatePresence>
                {isAvatarOpen && (
                  <motion.div
                    role="menu"
                    {...popoverMotion}
                    className="absolute right-0 top-12 z-50 w-64 origin-top-right overflow-hidden rounded-2xl border border-slate-200 bg-white py-1.5 shadow-[0_20px_50px_-14px_rgba(15,23,42,0.28)] dark:border-white/10 dark:bg-[#0d182d] dark:shadow-[0_24px_56px_-14px_rgba(0,0,0,0.85)]"
                  >
                    <div className="flex items-center gap-2.5 border-b border-slate-200/75 px-3.5 py-2.5 dark:border-white/[0.08]">
                      <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-[#0A84FF] via-[#5E5CE6] to-[#AF52DE] text-xs font-bold text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.4)]">
                        {initials}
                      </span>
                      <div className="min-w-0">
                        <p className="truncate text-xs font-bold text-slate-900 dark:text-white">{rawName}</p>
                        <p className="truncate text-[11px] text-slate-500 dark:text-slate-400">{userEmail}</p>
                      </div>
                    </div>
                    <div className="space-y-0.5 p-1.5">
                      <button
                        type="button"
                        role="menuitem"
                        onClick={() => { setIsAvatarOpen(false); setIsProfileOpen(true); }}
                        className="flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-left text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-100 hover:text-slate-950 dark:text-slate-200 dark:hover:bg-white/[0.07] dark:hover:text-white"
                      >
                        <span className="grid size-6 shrink-0 place-items-center rounded-lg bg-gradient-to-br from-[#38A1FF] to-[#0A84FF] text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.35)]">
                          <UserRound className="h-3.5 w-3.5 stroke-[2]" />
                        </span>
                        Profile &amp; Workspace
                      </button>
                      <button
                        type="button"
                        role="menuitem"
                        onClick={() => { setIsAvatarOpen(false); setIsSettingsOpen(true); }}
                        className="flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-left text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-100 hover:text-slate-950 dark:text-slate-200 dark:hover:bg-white/[0.07] dark:hover:text-white"
                      >
                        <span className="grid size-6 shrink-0 place-items-center rounded-lg bg-gradient-to-br from-[#94A3B8] to-[#475569] text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.35)]">
                          <Settings className="h-3.5 w-3.5 stroke-[2]" />
                        </span>
                        Settings
                      </button>
                    </div>
                    <div className="border-t border-slate-200/75 p-1.5 dark:border-white/[0.08]">
                      <button
                        type="button"
                        role="menuitem"
                        disabled={isLoggingOut}
                        onClick={() => {
                          if (isLoggingOut) return;
                          setIsAvatarOpen(false);
                          void onLogout?.();
                        }}
                        className="flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-left text-xs font-semibold text-rose-600 transition-colors hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-60 dark:text-rose-400 dark:hover:bg-rose-500/10"
                      >
                        <span className="grid size-6 shrink-0 place-items-center rounded-lg bg-gradient-to-br from-[#FF6482] to-[#E11D48] text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.35)]">
                          <LogOut className="h-3.5 w-3.5 stroke-[2]" />
                        </span>
                        {isLoggingOut ? 'Logging out...' : 'Log out'}
                      </button>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          </div>
        </div>
      </header>

      <SettingsModal isOpen={isSettingsOpen} onClose={() => setIsSettingsOpen(false)} />
      <ProfileModal isOpen={isProfileOpen} onClose={() => setIsProfileOpen(false)} />
    </>
  );
};
