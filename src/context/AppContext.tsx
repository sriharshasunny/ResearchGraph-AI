import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import type { ChatMessage, PageType, Paper, WorkspaceItem } from '../types';
import { useAuth } from './AuthContext';
import { normalizeAuthenticatedUserId } from '../lib/userStorage';
import {
  addPaperToWorkspace as apiAddPaperToWorkspace,
  createWorkspace as apiCreateWorkspace,
  listOwnedPapers,
  listWorkspacePaperIds,
  listWorkspaces,
  removePaperFromWorkspace as apiRemovePaperFromWorkspace,
  type OwnedPaperSummary,
} from '../services/api';
import {
  CLEAR_CHAT_MESSAGE_CONTENT,
  createDefaultLocalWorkspace,
  createEmptyWorkspaceState,
  createWelcomeChatMessage,
  DEFAULT_LOCAL_WORKSPACE_ID,
  loadWorkspaceStateForUser,
  saveUserWorkspaces,
  saveWorkspacePaperNotes,
  saveWorkspaceReadingStatus,
  saveWorkspaceSavedPapers,
  saveWorkspaceScratchpad,
  type ReadingStatus,
  type WorkspaceState,
} from './workspaceIsolation';

export type { ReadingStatus } from './workspaceIsolation';

export type UIMode = 'simple' | 'expert';

interface InternalWorkspaceState extends WorkspaceState {
  persistSavedPapers: boolean;
}

interface AppContextType {
  activePage: PageType;
  setActivePage: (page: PageType) => void;
  searchQuery: string;
  setSearchQuery: (query: string) => void;
  chatMessages: ChatMessage[];
  addChatMessage: (msg: ChatMessage) => void;
  clearChat: () => void;
  savedPaperIds: string[];
  toggleSavedPaper: (id: string) => void;
  selectedPaperId: string | null;
  setSelectedPaperId: (id: string | null) => void;
  recentlyViewed: string[];
  addToRecentlyViewed: (id: string) => void;
  isSidebarOpen: boolean;
  toggleSidebar: () => void;

  // UI Mode
  uiMode: UIMode;
  setUIMode: (mode: UIMode) => void;

  // Rich Interactive Workspace State
  paperReadingStatus: Record<string, ReadingStatus>;
  setPaperReadingStatus: (id: string, status: ReadingStatus) => void;
  paperNotes: Record<string, string>;
  setPaperNote: (id: string, note: string) => void;
  comparisonPaperIds: string[];
  toggleComparisonPaper: (id: string) => void;
  clearComparison: () => void;
  activeProject: string;
  setActiveProject: (p: string) => void;
  workspaces: WorkspaceItem[];
  activeWorkspaceId: string;
  activeWorkspace: WorkspaceItem;
  activeWorkspacePapers: Paper[];
  setActiveWorkspaceId: (workspaceId: string) => void;
  createUserWorkspace: (name: string, description?: string) => Promise<WorkspaceItem>;
  addPaperToWorkspaceState: (paper: Paper, workspaceId?: string) => Promise<void>;
  removePaperFromWorkspaceState: (paperId: string, workspaceId?: string) => Promise<void>;
  refreshRemoteWorkspaces: () => Promise<void>;
  workspaceSyncLoading: boolean;
  workspaceSyncError: string | null;
  scratchpad: string;
  setScratchpad: (notes: string) => void;
  chatScope: string;
  setChatScope: (scope: string) => void;
  allPapers: Paper[];
  addCustomPaper: (paper: Paper) => void;
  addSearchResults: (papers: Paper[]) => void;
  theme: 'light' | 'dark';
  toggleTheme: () => void;
  setTheme: (theme: 'light' | 'dark') => void;
  workspaceVersion: number;
  resetPrivateState: () => void;
}

const AppContext = createContext<AppContextType | undefined>(undefined);

const readStoredUIMode = (): UIMode => {
  try {
    return (localStorage.getItem('rg_uiMode') as UIMode) || 'simple';
  } catch {
    return 'simple';
  }
};

const toFrontendPaper = (item: OwnedPaperSummary): Paper => ({
  id: item.id,
  title: item.title || 'Untitled paper',
  authors: Array.isArray(item.authors)
    ? item.authors.map((a) => (typeof a === 'string' ? a : a?.name || '')).filter(Boolean)
    : [],
  year: item.year || 0,
  citations: 0,
  citationCountAvailable: false,
  abstract: item.abstract || 'Abstract not available.',
  venue: item.venue || undefined,
  doi: item.doi || undefined,
  url: item.source_url || undefined,
  pdfUrl: item.pdf_url || undefined,
  openAccess: item.open_access ?? undefined,
  source: item.access_type === 'private_upload' ? 'Uploaded Paper' : 'Library',
  vectorReady: Boolean(item.vector_ready),
  graphReady: Boolean(item.graph_ready),
  ingestionStatus: item.ingestion_status,
});

const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const AppProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const { user, loading: authLoading } = useAuth();
  const activeUserId = authLoading ? null : normalizeAuthenticatedUserId(user?.id);

  const [isSidebarOpen, setIsSidebarOpen] = useState(false);
  const [workspaceVersion, setWorkspaceVersion] = useState(0);
  const [workspaceSyncLoading, setWorkspaceSyncLoading] = useState(false);
  const [workspaceSyncError, setWorkspaceSyncError] = useState<string | null>(null);

  // Global application preferences (preserved across users & logout)
  const [uiMode, setUIModeState] = useState<UIMode>(readStoredUIMode);

  const setUIMode = useCallback((mode: UIMode) => {
    setUIModeState(mode);
    try {
      localStorage.setItem('rg_uiMode', mode);
    } catch {
      // ignore storage errors for non-critical preferences
    }
  }, []);

  // Global Dark Mode Theme State
  const [theme, setThemeState] = useState<'light' | 'dark'>(() => {
    try {
      const saved = localStorage.getItem('rg_theme');
      if (saved === 'dark' || saved === 'light') return saved;
      return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    } catch {
      return 'light';
    }
  });

  const setTheme = useCallback((newTheme: 'light' | 'dark') => {
    setThemeState(newTheme);
    try {
      localStorage.setItem('rg_theme', newTheme);
    } catch {
      // ignore
    }
    if (newTheme === 'dark') {
      document.documentElement.classList.add('dark');
    } else {
      document.documentElement.classList.remove('dark');
    }
  }, []);

  const toggleTheme = useCallback(() => {
    setTheme(theme === 'dark' ? 'light' : 'dark');
  }, [theme, setTheme]);

  useEffect(() => {
    if (theme === 'dark') {
      document.documentElement.classList.add('dark');
    } else {
      document.documentElement.classList.remove('dark');
    }
  }, [theme]);

  // Isolated per-user private workspace state
  const [workspace, setWorkspace] = useState<InternalWorkspaceState>(() => ({
    ...loadWorkspaceStateForUser(activeUserId),
    persistSavedPapers: false,
  }));

  useEffect(() => {
    setWorkspace({
      ...loadWorkspaceStateForUser(activeUserId),
      persistSavedPapers: false,
    });
  }, [activeUserId]);

  // Immediately reflect empty/new-user state on the render pass where activeUserId changes
  const effectiveWorkspace: InternalWorkspaceState =
    workspace.ownerUserId === activeUserId
      ? workspace
      : { ...loadWorkspaceStateForUser(activeUserId), persistSavedPapers: false };

  useEffect(() => {
    if (!activeUserId || workspace.ownerUserId !== activeUserId || !workspace.persistSavedPapers) {
      return;
    }
    saveWorkspaceSavedPapers(activeUserId, workspace.allPapers, workspace.savedPaperIds);
  }, [activeUserId, workspace.ownerUserId, workspace.persistSavedPapers, workspace.allPapers, workspace.savedPaperIds]);

  useEffect(() => {
    if (!activeUserId || workspace.ownerUserId !== activeUserId) {
      return;
    }
    saveUserWorkspaces(activeUserId, workspace.workspaces, workspace.activeWorkspaceId);
  }, [activeUserId, workspace.ownerUserId, workspace.workspaces, workspace.activeWorkspaceId]);

  const updateWorkspace = useCallback(
    (updater: (prev: InternalWorkspaceState) => InternalWorkspaceState) => {
      setWorkspace((prev) => {
        const base: InternalWorkspaceState =
          prev.ownerUserId === activeUserId
            ? prev
            : { ...loadWorkspaceStateForUser(activeUserId), persistSavedPapers: false };
        return updater(base);
      });
    },
    [activeUserId],
  );

  const resetPrivateState = useCallback(() => {
    setWorkspace({
      ...createEmptyWorkspaceState(activeUserId),
      persistSavedPapers: false,
    });
    setWorkspaceVersion((prev) => prev + 1);
  }, [activeUserId]);

  const setActivePage = useCallback((activePage: PageType) => {
    updateWorkspace((prev) => ({ ...prev, activePage }));
  }, [updateWorkspace]);

  const setSearchQuery = useCallback((searchQuery: string) => {
    updateWorkspace((prev) => ({ ...prev, searchQuery }));
  }, [updateWorkspace]);

  const setSelectedPaperId = useCallback((selectedPaperId: string | null) => {
    updateWorkspace((prev) => ({ ...prev, selectedPaperId }));
  }, [updateWorkspace]);

  const setActiveProject = useCallback((activeProject: string) => {
    updateWorkspace((prev) => ({ ...prev, activeProject }));
  }, [updateWorkspace]);

  const setActiveWorkspaceId = useCallback((workspaceId: string) => {
    updateWorkspace((prev) => {
      const target = prev.workspaces.find((ws) => ws.id === workspaceId);
      if (!target) return prev;
      return {
        ...prev,
        activeWorkspaceId: target.id,
        activeProject: target.name,
      };
    });
  }, [updateWorkspace]);

  const refreshRemoteWorkspaces = useCallback(async () => {
    if (!activeUserId) return;
    setWorkspaceSyncLoading(true);
    setWorkspaceSyncError(null);
    try {
      const [wsResult, papersResult] = await Promise.all([
        listWorkspaces(),
        listOwnedPapers(),
      ]);
      const remotePapers = (papersResult.papers || []).map(toFrontendPaper);
      const remoteWsEntries = await Promise.all(
        (wsResult.workspaces || []).map(async (ws) => {
          const idsRes = await listWorkspacePaperIds(ws.id);
          return {
            id: ws.id,
            name: ws.name,
            description: ws.description || '',
            paperIds: idsRes.paper_ids || [],
            isBackendSynced: true,
            createdAt: ws.created_at ?? null,
            updatedAt: ws.updated_at ?? null,
          } satisfies WorkspaceItem;
        }),
      );

      updateWorkspace((prev) => {
        const mergedPaperMap = new Map(prev.allPapers.map((p) => [p.id, p]));
        for (const rp of remotePapers) {
          const existing = mergedPaperMap.get(rp.id);
          mergedPaperMap.set(rp.id, existing ? { ...existing, ...rp } : rp);
        }
        const savedSet = new Set(prev.savedPaperIds);
        for (const rp of remotePapers) savedSet.add(rp.id);

        const localOnlyWorkspaces = prev.workspaces.filter((ws) => !ws.isBackendSynced);
        const remoteById = new Map(remoteWsEntries.map((ws) => [ws.id, ws]));
        const mergedRemote = remoteWsEntries.map((remoteWs) => {
          const prevLocal = prev.workspaces.find((w) => w.id === remoteWs.id);
          const extraLocalIds = (prevLocal?.paperIds || []).filter(
            (pid) => !remoteWs.paperIds.includes(pid) && !UUID_REGEX.test(pid),
          );
          return {
            ...remoteWs,
            paperIds: Array.from(new Set([...remoteWs.paperIds, ...extraLocalIds])),
          };
        });
        // Drop empty default placeholder if user has synced workspaces in backend
        const filteredLocal = mergedRemote.length > 0
          ? localOnlyWorkspaces.filter((ws) => ws.id !== DEFAULT_LOCAL_WORKSPACE_ID || ws.paperIds.length > 0)
          : localOnlyWorkspaces;
        const nextWorkspaces = [...mergedRemote, ...filteredLocal];
        const fallbackList = nextWorkspaces.length > 0 ? nextWorkspaces : [createDefaultLocalWorkspace()];
        const chosenActive =
          fallbackList.find((ws) => ws.id === prev.activeWorkspaceId) ||
          (remoteById.size > 0 ? fallbackList[0] : fallbackList[0]);

        return {
          ...prev,
          allPapers: [...mergedPaperMap.values()],
          savedPaperIds: [...savedSet],
          workspaces: fallbackList,
          activeWorkspaceId: chosenActive.id,
          activeProject: chosenActive.name,
        };
      });
    } catch (error) {
      setWorkspaceSyncError(error instanceof Error ? error.message : 'Could not sync workspaces with backend.');
    } finally {
      setWorkspaceSyncLoading(false);
    }
  }, [activeUserId, updateWorkspace]);

  useEffect(() => {
    if (!activeUserId) return;
    void refreshRemoteWorkspaces();
  }, [activeUserId, refreshRemoteWorkspaces]);

  const createUserWorkspace = useCallback(async (name: string, description = ''): Promise<WorkspaceItem> => {
    const cleanedName = name.trim() || 'Untitled Workspace';
    const cleanedDesc = description.trim();
    setWorkspaceSyncError(null);
    try {
      const created = await apiCreateWorkspace(cleanedName, cleanedDesc);
      const item: WorkspaceItem = {
        id: created.id,
        name: created.name,
        description: created.description || cleanedDesc,
        paperIds: [],
        isBackendSynced: true,
        createdAt: created.created_at ?? null,
        updatedAt: created.updated_at ?? null,
      };
      updateWorkspace((prev) => ({
        ...prev,
        workspaces: [item, ...prev.workspaces],
        activeWorkspaceId: item.id,
        activeProject: item.name,
      }));
      return item;
    } catch {
      const localItem: WorkspaceItem = {
        id: `local-ws-${Date.now()}`,
        name: cleanedName,
        description: cleanedDesc || 'Local research workspace',
        paperIds: [],
        isBackendSynced: false,
        createdAt: new Date().toISOString(),
      };
      updateWorkspace((prev) => ({
        ...prev,
        workspaces: [localItem, ...prev.workspaces],
        activeWorkspaceId: localItem.id,
        activeProject: localItem.name,
      }));
      return localItem;
    }
  }, [updateWorkspace]);

  const addPaperToWorkspaceState = useCallback(async (paper: Paper, workspaceId?: string) => {
    const targetWorkspaceId = workspaceId || effectiveWorkspace.activeWorkspaceId;
    const targetWs = effectiveWorkspace.workspaces.find((ws) => ws.id === targetWorkspaceId);
    updateWorkspace((prev) => {
      const exists = prev.allPapers.some((p) => p.id === paper.id);
      const nextPapers = exists
        ? prev.allPapers.map((p) => (p.id === paper.id ? { ...p, ...paper } : p))
        : [paper, ...prev.allPapers];
      const nextSaved = prev.savedPaperIds.includes(paper.id)
        ? prev.savedPaperIds
        : [paper.id, ...prev.savedPaperIds];
      const nextWorkspaces = prev.workspaces.map((ws) =>
        ws.id === targetWorkspaceId
          ? {
              ...ws,
              paperIds: ws.paperIds.includes(paper.id) ? ws.paperIds : [paper.id, ...ws.paperIds],
            }
          : ws,
      );
      return {
        ...prev,
        allPapers: nextPapers,
        savedPaperIds: nextSaved,
        persistSavedPapers: activeUserId !== null,
        workspaces: nextWorkspaces,
      };
    });

    if (targetWs?.isBackendSynced && UUID_REGEX.test(targetWs.id) && UUID_REGEX.test(paper.id)) {
      try {
        await apiAddPaperToWorkspace(targetWs.id, paper.id);
      } catch (error) {
        setWorkspaceSyncError(error instanceof Error ? error.message : 'Failed to persist paper in backend workspace.');
        await refreshRemoteWorkspaces();
      }
    }
  }, [activeUserId, effectiveWorkspace.activeWorkspaceId, effectiveWorkspace.workspaces, refreshRemoteWorkspaces, updateWorkspace]);

  const removePaperFromWorkspaceState = useCallback(async (paperId: string, workspaceId?: string) => {
    const targetWorkspaceId = workspaceId || effectiveWorkspace.activeWorkspaceId;
    const targetWs = effectiveWorkspace.workspaces.find((ws) => ws.id === targetWorkspaceId);
    updateWorkspace((prev) => ({
      ...prev,
      workspaces: prev.workspaces.map((ws) =>
        ws.id === targetWorkspaceId
          ? { ...ws, paperIds: ws.paperIds.filter((id) => id !== paperId) }
          : ws,
      ),
    }));

    if (targetWs?.isBackendSynced && UUID_REGEX.test(targetWs.id) && UUID_REGEX.test(paperId)) {
      try {
        await apiRemovePaperFromWorkspace(targetWs.id, paperId);
      } catch (error) {
        setWorkspaceSyncError(error instanceof Error ? error.message : 'Failed to remove paper from backend workspace.');
        await refreshRemoteWorkspaces();
      }
    }
  }, [effectiveWorkspace.activeWorkspaceId, effectiveWorkspace.workspaces, refreshRemoteWorkspaces, updateWorkspace]);

  const setChatScope = useCallback((chatScope: string) => {
    updateWorkspace((prev) => ({ ...prev, chatScope }));
  }, [updateWorkspace]);

  const setScratchpad = useCallback((text: string) => {
    updateWorkspace((prev) => ({ ...prev, scratchpad: text }));
    saveWorkspaceScratchpad(activeUserId, text);
  }, [activeUserId, updateWorkspace]);

  const toggleSidebar = useCallback(() => setIsSidebarOpen((prev) => !prev), []);

  const addChatMessage = useCallback((msg: ChatMessage) => {
    updateWorkspace((prev) => ({
      ...prev,
      chatMessages: [...prev.chatMessages, msg],
    }));
  }, [updateWorkspace]);

  const clearChat = useCallback(() => {
    updateWorkspace((prev) => ({
      ...prev,
      chatMessages: [createWelcomeChatMessage(CLEAR_CHAT_MESSAGE_CONTENT)],
    }));
  }, [updateWorkspace]);

  const toggleSavedPaper = useCallback((id: string) => {
    updateWorkspace((prev) => ({
      ...prev,
      savedPaperIds: prev.savedPaperIds.includes(id)
        ? prev.savedPaperIds.filter((p) => p !== id)
        : [...prev.savedPaperIds, id],
      persistSavedPapers: activeUserId !== null,
    }));
  }, [activeUserId, updateWorkspace]);

  const addToRecentlyViewed = useCallback((id: string) => {
    updateWorkspace((prev) => {
      const filtered = prev.recentlyViewed.filter((p) => p !== id);
      return {
        ...prev,
        recentlyViewed: [id, ...filtered].slice(0, 10),
      };
    });
  }, [updateWorkspace]);

  const setPaperReadingStatus = useCallback((id: string, status: ReadingStatus) => {
    updateWorkspace((prev) => {
      const nextStatus = { ...prev.paperReadingStatus, [id]: status };
      saveWorkspaceReadingStatus(activeUserId, nextStatus);
      return {
        ...prev,
        paperReadingStatus: nextStatus,
      };
    });
  }, [activeUserId, updateWorkspace]);

  const setPaperNote = useCallback((id: string, note: string) => {
    updateWorkspace((prev) => {
      const nextNotes = { ...prev.paperNotes, [id]: note };
      saveWorkspacePaperNotes(activeUserId, nextNotes);
      return {
        ...prev,
        paperNotes: nextNotes,
      };
    });
  }, [activeUserId, updateWorkspace]);

  const toggleComparisonPaper = useCallback((id: string) => {
    updateWorkspace((prev) => {
      const curr = prev.comparisonPaperIds;
      let next: string[];
      if (curr.includes(id)) {
        next = curr.filter((x) => x !== id);
      } else if (curr.length >= 10) {
        next = [...curr.slice(1), id];
      } else {
        next = [...curr, id];
      }
      return { ...prev, comparisonPaperIds: next };
    });
  }, [updateWorkspace]);

  const clearComparison = useCallback(() => {
    updateWorkspace((prev) => ({ ...prev, comparisonPaperIds: [] }));
  }, [updateWorkspace]);

  const addCustomPaper = useCallback((paper: Paper) => {
    updateWorkspace((prev) => ({
      ...prev,
      allPapers: [paper, ...prev.allPapers],
      savedPaperIds: prev.savedPaperIds.includes(paper.id)
        ? prev.savedPaperIds
        : [paper.id, ...prev.savedPaperIds],
      persistSavedPapers: activeUserId !== null,
    }));
  }, [activeUserId, updateWorkspace]);

  const addSearchResults = useCallback((papers: Paper[]) => {
    updateWorkspace((prev) => {
      const papersById = new Map(prev.allPapers.map((paper) => [paper.id, paper]));
      for (const paper of papers) papersById.set(paper.id, paper);
      return {
        ...prev,
        allPapers: [...papersById.values()],
      };
    });
  }, [updateWorkspace]);

  const activeWorkspace =
    effectiveWorkspace.workspaces.find((ws) => ws.id === effectiveWorkspace.activeWorkspaceId) ||
    effectiveWorkspace.workspaces[0] ||
    createDefaultLocalWorkspace();
  const activeWorkspacePaperSet = new Set(activeWorkspace.paperIds);
  const activeWorkspacePapers = effectiveWorkspace.allPapers.filter((paper) =>
    activeWorkspacePaperSet.has(paper.id),
  );

  return (
    <AppContext.Provider
      value={{
        activePage: effectiveWorkspace.activePage,
        setActivePage,
        searchQuery: effectiveWorkspace.searchQuery,
        setSearchQuery,
        chatMessages: effectiveWorkspace.chatMessages,
        addChatMessage,
        clearChat,
        savedPaperIds: effectiveWorkspace.savedPaperIds,
        toggleSavedPaper,
        selectedPaperId: effectiveWorkspace.selectedPaperId,
        setSelectedPaperId,
        recentlyViewed: effectiveWorkspace.recentlyViewed,
        addToRecentlyViewed,
        isSidebarOpen,
        toggleSidebar,
        uiMode,
        setUIMode,
        paperReadingStatus: effectiveWorkspace.paperReadingStatus,
        setPaperReadingStatus,
        paperNotes: effectiveWorkspace.paperNotes,
        setPaperNote,
        comparisonPaperIds: effectiveWorkspace.comparisonPaperIds,
        toggleComparisonPaper,
        clearComparison,
        activeProject: activeWorkspace.name || effectiveWorkspace.activeProject,
        setActiveProject,
        workspaces: effectiveWorkspace.workspaces,
        activeWorkspaceId: activeWorkspace.id,
        activeWorkspace,
        activeWorkspacePapers,
        setActiveWorkspaceId,
        createUserWorkspace,
        addPaperToWorkspaceState,
        removePaperFromWorkspaceState,
        refreshRemoteWorkspaces,
        workspaceSyncLoading,
        workspaceSyncError,
        scratchpad: effectiveWorkspace.scratchpad,
        setScratchpad,
        chatScope: effectiveWorkspace.chatScope,
        setChatScope,
        allPapers: effectiveWorkspace.allPapers,
        addCustomPaper,
        addSearchResults,
        theme,
        toggleTheme,
        setTheme,
        workspaceVersion,
        resetPrivateState,
      }}
    >
      {children}
    </AppContext.Provider>
  );
};

export const useApp = () => {
  const context = useContext(AppContext);
  if (context === undefined) {
    throw new Error('useApp must be used within an AppProvider');
  }
  return context;
};
