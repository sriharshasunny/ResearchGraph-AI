import { createResearchSession, type ResearchChatSession } from '../services/api';
import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import type {
  ChatMessage,
  PageType,
  Paper,
  ProjectTaskItem,
  WorkspaceChatSessionItem,
  WorkspaceColor,
  WorkspaceFolderItem,
  WorkspaceItem,
} from '../types';
import { useAuth } from './AuthContext';
import { useFeedback } from './feedbackStore';
import { normalizeAuthenticatedUserId } from '../lib/userStorage';
import { parseAppPageFromPath } from '../components/glass/appRouteHelpers';
import {
  addPaperToWorkspace as apiAddPaperToWorkspace,
  appendWorkspaceChatMessage as apiAppendWorkspaceChatMessage,
  createWorkspace as apiCreateWorkspace,
  createWorkspaceChatSession as apiCreateWorkspaceChatSession,
  createWorkspaceFolder as apiCreateWorkspaceFolder,
  createWorkspaceMilestone as apiCreateWorkspaceMilestone,
  deleteWorkspace as apiDeleteWorkspace,
  deleteWorkspaceChatSession as apiDeleteWorkspaceChatSession,
  deleteWorkspaceFolder as apiDeleteWorkspaceFolder,
  deleteWorkspaceMilestone as apiDeleteWorkspaceMilestone,
  getWorkspaceOrganizer as apiGetWorkspaceOrganizer,
  ingestPaper as apiIngestPaper,
  listOwnedPapers,
  getPaperIngestionStatus,
  listWorkspaceChatMessages as apiListWorkspaceChatMessages,
  listWorkspacePaperIds,
  listWorkspaces,
  removePaperFromWorkspace as apiRemovePaperFromWorkspace,
  renameWorkspaceFolder as apiRenameWorkspaceFolder,
  updateWorkspace as apiUpdateWorkspace,
  updateWorkspaceChatSession as apiUpdateWorkspaceChatSession,
  updateWorkspaceMilestone as apiUpdateWorkspaceMilestone,
  updateWorkspacePaperState as apiUpdateWorkspacePaperState,
  type OwnedPaperSummary,
  type WorkspaceChatMessageSummary,
  type WorkspaceChatSessionSummary,
  type WorkspaceFolderSummary,
  type WorkspaceMilestoneSummary,
  type WorkspaceSummary,
} from '../services/api';
import {
  applyCloudOrganizerBundle,
  CLEAR_CHAT_MESSAGE_CONTENT,
  createDefaultLocalWorkspace,
  createEmptyWorkspaceState,
  createWelcomeChatMessage,
  DEFAULT_LOCAL_WORKSPACE_ID,
  DEFAULT_PROJECT_FOLDERS,
  loadWorkspaceStateForUser,
  migrateLegacyWorkspaceDataOnce,
  resolveCloudReadFailure,
  saveUserWorkspaces,
  saveWorkspacePaperNotes,
  saveWorkspaceReadingStatus,
  saveWorkspaceSavedPapers,
  saveWorkspaceScratchpad,
  type ReadingStatus,
  type WorkspaceState,
} from './workspaceIsolation';
import { persistWorkspacePaperAttachment } from './workspacePaperAttachment';

export type { ReadingStatus } from './workspaceIsolation';

export type UIMode = 'simple' | 'expert';

interface InternalWorkspaceState extends WorkspaceState {
  persistSavedPapers: boolean;
}

interface AppContextType {
  activePage: PageType;
  setActivePage: (page: PageType) => void;
  chatLaunch: { session: ResearchChatSession; question: string } | null;
  openPaperChat: (question: string, ids: string[]) => Promise<void>;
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
  setComparisonPaperIds: (ids: string[]) => void;
  clearComparison: () => void;
  activeProject: string;
  setActiveProject: (p: string) => void;
  workspaces: WorkspaceItem[];
  activeWorkspaceId: string;
  activeWorkspace: WorkspaceItem;
  activeWorkspacePapers: Paper[];
  setActiveWorkspaceId: (workspaceId: string) => void;
  createUserWorkspace: (name: string, description?: string, color?: WorkspaceColor) => Promise<WorkspaceItem>;
  updateWorkspaceMeta: (
    workspaceId: string,
    patch: Partial<Pick<WorkspaceItem, 'name' | 'description' | 'pinned' | 'color' | 'notes' | 'preferences'>>,
  ) => Promise<void>;
  deleteLocalWorkspace: (workspaceId: string) => Promise<void>;
  addFolderToWorkspace: (workspaceId: string, folderName: string) => Promise<WorkspaceFolderItem | null>;
  renameFolderInWorkspace: (workspaceId: string, folderId: string, newName: string) => Promise<void>;
  deleteFolderInWorkspace: (workspaceId: string, folderId: string) => Promise<void>;
  assignPaperFolder: (workspaceId: string, paperId: string, folderId: string | null) => Promise<void>;
  savePaperNoteToWorkspace: (workspaceId: string, paperId: string, note: string) => Promise<void>;
  addProjectTask: (
    workspaceId: string,
    label: string,
    description?: string,
    targetDate?: string | null,
  ) => Promise<void>;
  editProjectTask: (
    workspaceId: string,
    taskId: string,
    patch: { label?: string; description?: string; targetDate?: string | null; clearTargetDate?: boolean; done?: boolean },
  ) => Promise<void>;
  toggleProjectTask: (workspaceId: string, taskId: string) => Promise<void>;
  removeProjectTask: (workspaceId: string, taskId: string) => Promise<void>;
  chatSessionsByWorkspace: Record<string, WorkspaceChatSessionItem[]>;
  loadChatMessagesForSession: (workspaceId: string, sessionId: string, signal?: AbortSignal) => Promise<ChatMessage[]>;
  createChatSessionInWorkspace: (
    workspaceId: string,
    payload?: { title?: string; scopeMode?: 'workspace' | 'folder' | 'selected'; scopedPaperIds?: string[] },
  ) => Promise<WorkspaceChatSessionItem>;
  updateChatSessionInWorkspace: (
    workspaceId: string,
    sessionId: string,
    patch: { title?: string; pinned?: boolean; scopeMode?: 'workspace' | 'folder' | 'selected'; scopedPaperIds?: string[] },
  ) => Promise<void>;
  deleteChatSessionInWorkspace: (workspaceId: string, sessionId: string) => Promise<void>;
  persistChatMessageInSession: (
    workspaceId: string,
    sessionId: string,
    msg: ChatMessage,
    scopedPaperIds?: string[],
  ) => Promise<void>;
  addPaperToWorkspaceState: (paper: Paper, workspaceId?: string, folderId?: string | null, options?: { notifySuccess?: boolean }) => Promise<void>;
  removePaperFromWorkspaceState: (paperId: string, workspaceId?: string) => Promise<void>;
  updatePapersMetadataLocal: (updates: Array<{ id: string } & Partial<Paper>>) => void;
  refreshRemoteWorkspaces: () => Promise<void>;
  refreshActiveWorkspaceOrganizer: () => Promise<void>;
  workspaceSyncLoading: boolean;
  workspaceSyncError: string | null;
  workspaceBundleLoading: boolean;
  workspaceBundleError: string | null;
  workspaceMutationError: string | null;
  clearWorkspaceMutationError: () => void;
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
  accessType: (item.access_type as Paper['accessType']) || undefined,
  source: item.access_type === 'private_upload' ? 'Uploaded Paper' : 'Library',
  vectorReady: Boolean(item.vector_ready),
  graphReady: Boolean(item.graph_ready),
  ingestionStatus: item.ingestion_status,
  metadataStatus: item.metadata_status,
  metadataSource: item.metadata_source,
  needsReview: item.needs_review,
  processingStatus:
    item.ingestion_status === 'ready'
      ? 'indexed'
      : item.ingestion_status === 'failed'
        ? 'failed'
        : item.ingestion_status === 'downloading' ||
            item.ingestion_status === 'extracting' ||
            item.ingestion_status === 'indexing'
          ? 'processing'
          : undefined,
});

const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const VALID_COLORS = new Set<WorkspaceColor>(['blue', 'violet', 'emerald', 'amber', 'rose', 'cyan']);

const normalizeColor = (raw?: string | null): WorkspaceColor => {
  const c = (raw || 'blue').toLowerCase() as WorkspaceColor;
  return VALID_COLORS.has(c) ? c : 'blue';
};

const toFolderItem = (f: WorkspaceFolderSummary): WorkspaceFolderItem => ({
  id: f.id,
  workspaceId: f.workspace_id,
  name: f.name,
  isDefault: Boolean(f.is_default),
  sortOrder: Number(f.sort_order ?? 0),
  createdAt: f.created_at ?? null,
  updatedAt: f.updated_at ?? null,
});

const toTaskItem = (m: WorkspaceMilestoneSummary): ProjectTaskItem => ({
  id: m.id,
  label: m.title,
  description: m.description || '',
  targetDate: m.target_date ?? null,
  done: Boolean(m.completed),
  completedAt: m.completed_at ?? null,
  createdAt: m.created_at ?? null,
  updatedAt: m.updated_at ?? null,
});

const toChatSessionItem = (s: WorkspaceChatSessionSummary): WorkspaceChatSessionItem => ({
  id: s.id,
  workspaceId: s.workspace_id,
  title: s.title,
  scopeMode: s.scope_mode || 'workspace',
  scopedPaperIds: Array.isArray(s.scoped_paper_ids) ? s.scoped_paper_ids : [],
  pinned: Boolean(s.pinned),
  createdAt: s.created_at ?? null,
  updatedAt: s.updated_at ?? null,
});

const toChatMessageFromSummary = (m: WorkspaceChatMessageSummary): ChatMessage => ({
  id: m.id,
  sender: m.role,
  content: m.content,
  timestamp: m.created_at
    ? new Date(m.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    : new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
  answerType: m.answer_type ?? undefined,
  citations: Array.isArray(m.citations)
    ? m.citations.map(c => ({
        id: c.paper_id,
        index: c.index,
        paperId: c.paper_id,
        sourceId: c.source_id,
        sourceType: c.source_type,
        chunkId: c.chunk_id,
        title: c.title,
        url: resolveUrlFromCit(c),
        doi: c.doi || undefined,
        doiUrl: c.doi_url || undefined,
        page: c.page,
        section: c.section,
        supportingPassage: c.supporting_passage,
        accessType: c.access_type,
        score: c.score,
      }))
    : undefined,
  relatedConcepts: Array.isArray(m.related_concepts) ? m.related_concepts : undefined,
});

function resolveUrlFromCit(c: { doi_url?: string | null; doi?: string | null; url?: string | null }): string | undefined {
  if (c.doi_url) return c.doi_url;
  if (c.doi) return `https://doi.org/${c.doi.replace(/^https?:\/\/doi\.org\//i, '')}`;
  return c.url || undefined;
}

const mapWorkspaceSummary = (ws: WorkspaceSummary, paperIds: string[], prev?: WorkspaceItem): WorkspaceItem => ({
  id: ws.id,
  name: ws.name,
  description: ws.description || '',
  paperIds,
  isBackendSynced: true,
  createdAt: ws.created_at ?? null,
  updatedAt: ws.updated_at ?? null,
  color: normalizeColor(ws.color || prev?.color),
  pinned: ws.pinned ?? prev?.pinned ?? false,
  notes: ws.notes ?? prev?.notes ?? '',
  preferences: ws.preferences ?? prev?.preferences ?? {},
  folders: prev?.folders?.length ? prev.folders : [...DEFAULT_PROJECT_FOLDERS],
  folderItems: prev?.folderItems,
  paperFolders: prev?.paperFolders ?? {},
  paperReadingStatuses: prev?.paperReadingStatuses ?? {},
  paperNotesMap: prev?.paperNotesMap ?? {},
  tasks: prev?.tasks ?? [],
});

export const AppProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const { user, loading: authLoading } = useAuth();
  const { notify } = useFeedback();
  const activeUserId = authLoading ? null : normalizeAuthenticatedUserId(user?.id);

  const [launch, setLaunch] = useState<{ owner: string; session: ResearchChatSession; question: string } | null>(null);
  const pendingLaunch = useRef(false);
  const [isSidebarOpen, setIsSidebarOpen] = useState(false);
  const [workspaceVersion, setWorkspaceVersion] = useState(0);
  const [workspaceSyncLoading, setWorkspaceSyncLoading] = useState(false);
  const [workspaceSyncError, setWorkspaceSyncError] = useState<string | null>(null);
  const [workspaceBundleLoading, setWorkspaceBundleLoading] = useState(false);
  const [workspaceBundleError, setWorkspaceBundleError] = useState<string | null>(null);
  const [workspaceMutationError, setWorkspaceMutationError] = useState<string | null>(null);
  const [chatSessionsByWorkspace, setChatSessionsByWorkspace] = useState<Record<string, WorkspaceChatSessionItem[]>>({});
  const organizerAbortRef = useRef<AbortController | null>(null);
  const organizerWorkspaceIdRef = useRef<string | null>(null);
  const activeWorkspaceIdRef = useRef<string>(DEFAULT_LOCAL_WORKSPACE_ID);
  const remoteRefreshSequenceRef = useRef(0);
  const paperStatusVersionsRef = useRef(new Map<string, number>());

  const clearWorkspaceMutationError = useCallback(() => setWorkspaceMutationError(null), []);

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
    const loaded = loadWorkspaceStateForUser(activeUserId);
    const urlPage =
      typeof window !== 'undefined' && window.location.pathname.startsWith('/app')
        ? parseAppPageFromPath(window.location.pathname)
        : loaded.activePage;
    setWorkspace({
      ...loaded,
      activePage: urlPage,
      persistSavedPapers: false,
    });
  }, [activeUserId]);

  // Immediately reflect empty/new-user state on the render pass where activeUserId changes
  const effectiveWorkspace: InternalWorkspaceState =
    workspace.ownerUserId === activeUserId
      ? workspace
      : {
          ...loadWorkspaceStateForUser(activeUserId),
          activePage:
            typeof window !== 'undefined' && window.location.pathname.startsWith('/app')
              ? parseAppPageFromPath(window.location.pathname)
              : 'dashboard',
          persistSavedPapers: false,
        };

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
    organizerAbortRef.current?.abort();
    organizerAbortRef.current = null;
    organizerWorkspaceIdRef.current = null;
    setWorkspaceBundleLoading(false);
    setChatSessionsByWorkspace({});
    setWorkspaceSyncError(null);
    setWorkspaceBundleError(null);
    setWorkspaceMutationError(null);
    setWorkspace({
      ...createEmptyWorkspaceState(activeUserId),
      persistSavedPapers: false,
    });
    setWorkspaceVersion((prev) => prev + 1);
  }, [activeUserId]);

  const setActivePage = useCallback((activePage: PageType) => {
    setLaunch(null);
    updateWorkspace((prev) => ({ ...prev, activePage }));
  }, [updateWorkspace]);

  const openPaperChat = useCallback(async (question: string, ids: string[]) => {
    if (!activeUserId || pendingLaunch.current) return;
    if (!ids.length || ids.some(id => !id.trim() || id.startsWith('upload-'))) {
      notify({ type: 'error', title: 'Attach these papers to a cloud workspace before starting a scoped chat.' });
      return;
    }
    pendingLaunch.current = true;
    try {
      const session = await createResearchSession({
        title: question.slice(0, 80), scope_mode: 'selected', scoped_paper_ids: [...new Set(ids)],
      });
      setLaunch({ owner: activeUserId, session, question });
      updateWorkspace(prev => ({ ...prev, activePage: 'chat' }));
    } catch (cause) {
      notify({ type: 'error', title: 'Could not start research chat', description: cause instanceof Error ? cause.message : 'Try again.' });
    } finally {
      pendingLaunch.current = false;
    }
  }, [activeUserId, notify, updateWorkspace]);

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
    activeWorkspaceIdRef.current = workspaceId;
    setWorkspaceBundleError(null);
    updateWorkspace((prev) => {
      const target = prev.workspaces.find((ws) => ws.id === workspaceId);
      if (!target) return prev;
      return {
        ...prev,
        activeWorkspaceId: target.id,
        activeProject: target.name,
        paperReadingStatus: target.paperReadingStatuses ? { ...prev.paperReadingStatus, ...target.paperReadingStatuses } : prev.paperReadingStatus,
        paperNotes: target.paperNotesMap ? { ...prev.paperNotes, ...target.paperNotesMap } : prev.paperNotes,
      };
    });
  }, [updateWorkspace]);

  const loadWorkspaceOrganizer = useCallback(async (workspaceId: string, force = false) => {
    if (!activeUserId || !UUID_REGEX.test(workspaceId)) {
      return;
    }
    const currentRequest = organizerAbortRef.current;
    if (
      !force &&
      currentRequest &&
      !currentRequest.signal.aborted &&
      organizerWorkspaceIdRef.current === workspaceId
    ) {
      return;
    }
    organizerAbortRef.current?.abort();
    const controller = new AbortController();
    organizerAbortRef.current = controller;
    organizerWorkspaceIdRef.current = workspaceId;
    setWorkspaceBundleLoading(true);
    setWorkspaceBundleError(null);
    try {
      const bundle = await apiGetWorkspaceOrganizer(workspaceId, controller.signal);
      if (controller.signal.aborted || activeWorkspaceIdRef.current !== workspaceId) {
        return;
      }
      const folders = bundle.folders.map(toFolderItem);
      const paperIds = bundle.paper_states.map(ps => ps.paper_id);
      const paperFolders: Record<string, string> = {};
      const paperReadingStatuses: Record<string, ReadingStatus> = {};
      const paperNotesMap: Record<string, string> = {};
      for (const ps of bundle.paper_states) {
        if (ps.folder_id) paperFolders[ps.paper_id] = ps.folder_id;
        paperReadingStatuses[ps.paper_id] = ps.reading_status;
        if (ps.notes) paperNotesMap[ps.paper_id] = ps.notes;
      }
      const tasks = bundle.milestones.map(toTaskItem);
      const sessions = bundle.chat_sessions.map(toChatSessionItem);

      setChatSessionsByWorkspace(prev => ({ ...prev, [workspaceId]: sessions }));
      updateWorkspace((prev) => {
        const currentWs = prev.workspaces.find((ws) => ws.id === workspaceId);
        return applyCloudOrganizerBundle(prev, {
          workspaceId,
          activeWorkspaceId: workspaceId,
          aborted: controller.signal.aborted,
          cloudWorkspace: mapWorkspaceSummary(bundle.workspace, paperIds, currentWs),
          folders,
          paperIds,
          paperFolders,
          paperReadingStatuses,
          paperNotesMap,
          tasks,
        });
      });
    } catch (error) {
      if (controller.signal.aborted || activeWorkspaceIdRef.current !== workspaceId) return;
      const failureMsg =
        error instanceof Error && error.message.trim().length > 0
          ? error.message
          : 'Failed to load workspace organizer from cloud.';
      updateWorkspace((prev) => resolveCloudReadFailure(prev, error, failureMsg).state);
      setWorkspaceBundleError(failureMsg);
    } finally {
      if (organizerAbortRef.current === controller) {
        organizerAbortRef.current = null;
        organizerWorkspaceIdRef.current = null;
        setWorkspaceBundleLoading(false);
      }
    }
  }, [activeUserId, updateWorkspace]);

  const refreshRemoteWorkspaces = useCallback(async () => {
    if (!activeUserId) return;
    const refreshSequence = ++remoteRefreshSequenceRef.current;
    const statusVersionsAtStart = new Map(paperStatusVersionsRef.current);
    setWorkspaceSyncLoading(true);
    setWorkspaceSyncError(null);
    try {
      const [wsResult, papersResult] = await Promise.all([
        listWorkspaces(),
        listOwnedPapers(),
      ]);
      const statusRefreshSucceeded = new Set<string>();
      const remotePapers = await Promise.all((papersResult.papers || []).map(async (item) => {
        const paper = toFrontendPaper(item);
        try {
          const status = await getPaperIngestionStatus(item.id);
          statusRefreshSucceeded.add(item.id);
          return {
            ...paper,
            ingestionStatus: status.status,
            processingStatus: status.processing_status ?? (
              status.status === 'ready' ? 'indexed' : status.status === 'failed' ? 'failed' :
                ['metadata_available', 'downloading', 'extracting', 'indexing'].includes(status.status) ? 'processing' : undefined
            ),
            vectorReady: Boolean(status.vector_ready),
            graphReady: Boolean(status.graph_ready),
          };
        } catch {
          return paper;
        }
      }));
      const remoteWsEntries = await Promise.all(
        (wsResult.workspaces || []).map(async (ws) => {
          const idsRes = await listWorkspacePaperIds(ws.id);
          return mapWorkspaceSummary(ws, idsRes.paper_ids || []);
        }),
      );

      if (refreshSequence !== remoteRefreshSequenceRef.current) return;

      // Idempotent, owner-scoped legacy scratchpad migration to primary cloud workspace only
      if (remoteWsEntries.length > 0) {
        const mig = await migrateLegacyWorkspaceDataOnce({
          userId: activeUserId,
          cloudWorkspaces: remoteWsEntries.map(w => ({ id: w.id, notes: w.notes })),
          saveWorkspaceNotes: async (wsId, notes) => {
            const updated = await apiUpdateWorkspace(wsId, { notes });
            const target = remoteWsEntries.find(w => w.id === wsId);
            if (target) target.notes = updated.notes ?? notes;
          },
        });
        void mig;
      }

      updateWorkspace((prev) => {
        const mergedPaperMap = new Map(prev.allPapers.map((p) => [p.id, p]));
        for (const rp of remotePapers) {
          const existing = mergedPaperMap.get(rp.id);
          const statusChangedSinceRequest = (paperStatusVersionsRef.current.get(rp.id) || 0) !==
            (statusVersionsAtStart.get(rp.id) || 0);
          mergedPaperMap.set(rp.id, existing
            ? (() => {
              const merged = { ...existing, ...rp };
              if (statusChangedSinceRequest || !statusRefreshSucceeded.has(rp.id)) {
                merged.ingestionStatus = existing.ingestionStatus;
                merged.processingStatus = existing.processingStatus;
                merged.vectorReady = existing.vectorReady;
                merged.graphReady = existing.graphReady;
              }
              return merged;
            })()
            : rp);
        }
        const savedSet = new Set(prev.savedPaperIds);
        for (const rp of remotePapers) savedSet.add(rp.id);

        const localOnlyWorkspaces = prev.workspaces.filter((ws) => !ws.isBackendSynced);
        const mergedRemote = remoteWsEntries.map((remoteWs) => {
          const prevLocal = prev.workspaces.find((w) => w.id === remoteWs.id);
          return {
            ...remoteWs,
            folders: prevLocal?.folders?.length ? prevLocal.folders : remoteWs.folders,
            folderItems: prevLocal?.folderItems?.length ? prevLocal.folderItems : remoteWs.folderItems,
            paperFolders: prevLocal?.paperFolders ?? {},
            paperReadingStatuses: prevLocal?.paperReadingStatuses ?? {},
            paperNotesMap: prevLocal?.paperNotesMap ?? {},
            tasks: prevLocal?.tasks ?? [],
            // Cloud workspace membership is authoritative on the server. Keep browser-only IDs
            // in local workspaces only; merging them here made cloud UI scope disagree with RAG.
            paperIds: remoteWs.paperIds,
          };
        });
        const filteredLocal = mergedRemote.length > 0
          ? localOnlyWorkspaces.filter((ws) => ws.id !== DEFAULT_LOCAL_WORKSPACE_ID || ws.paperIds.length > 0)
          : localOnlyWorkspaces;
        const nextWorkspaces = [...mergedRemote, ...filteredLocal];
        const fallbackList = nextWorkspaces.length > 0 ? nextWorkspaces : [createDefaultLocalWorkspace()];
        const chosenActive =
          fallbackList.find((ws) => ws.id === prev.activeWorkspaceId) || fallbackList[0];
        activeWorkspaceIdRef.current = chosenActive.id;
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
      setWorkspaceSyncError(error instanceof Error ? error.message : 'Could not sync workspaces with cloud.');
    } finally {
      setWorkspaceSyncLoading(false);
    }
  }, [activeUserId, updateWorkspace]);

  useEffect(() => {
    if (!activeUserId) return;
    void refreshRemoteWorkspaces();
    return () => {
      organizerAbortRef.current?.abort();
    };
  }, [activeUserId, refreshRemoteWorkspaces]);

  const activeWorkspaceForOrganizer = effectiveWorkspace.workspaces.find(
    workspaceItem => workspaceItem.id === effectiveWorkspace.activeWorkspaceId,
  );
  const activeWorkspaceIsBackendSynced = Boolean(
    activeWorkspaceForOrganizer?.isBackendSynced && UUID_REGEX.test(effectiveWorkspace.activeWorkspaceId),
  );

  useEffect(() => {
    activeWorkspaceIdRef.current = effectiveWorkspace.activeWorkspaceId;
    if (activeUserId && activeWorkspaceIsBackendSynced) {
      void loadWorkspaceOrganizer(effectiveWorkspace.activeWorkspaceId);
    } else if (organizerAbortRef.current) {
      organizerAbortRef.current.abort();
    }
  }, [activeUserId, effectiveWorkspace.activeWorkspaceId, activeWorkspaceIsBackendSynced, loadWorkspaceOrganizer]);

  const refreshActiveWorkspaceOrganizer = useCallback(async () => {
    await loadWorkspaceOrganizer(activeWorkspaceIdRef.current, true);
  }, [loadWorkspaceOrganizer]);

  const createUserWorkspace = useCallback(async (
    name: string,
    description = '',
    color: WorkspaceColor = 'blue',
  ): Promise<WorkspaceItem> => {
    const cleanedName = name.trim() || 'Untitled Project';
    const cleanedDesc = description.trim();
    setWorkspaceSyncError(null);
    setWorkspaceMutationError(null);
    const created = await apiCreateWorkspace(cleanedName, cleanedDesc, { color });
    const item = mapWorkspaceSummary(created, []);
    activeWorkspaceIdRef.current = item.id;
    updateWorkspace((prev) => ({
      ...prev,
      workspaces: [item, ...prev.workspaces],
      activeWorkspaceId: item.id,
      activeProject: item.name,
    }));
    notify({ type: 'success', title: 'Workspace created', description: `“${item.name}” is ready to organize.` });
    return item;
  }, [notify, updateWorkspace]);

  const updateWorkspaceMeta = useCallback(async (
    workspaceId: string,
    patch: Partial<Pick<WorkspaceItem, 'name' | 'description' | 'pinned' | 'color' | 'notes' | 'preferences'>>,
  ) => {
    setWorkspaceMutationError(null);
    const targetWs = effectiveWorkspace.workspaces.find(ws => ws.id === workspaceId);
    if (targetWs?.isBackendSynced && UUID_REGEX.test(workspaceId)) {
      try {
        const updated = await apiUpdateWorkspace(workspaceId, {
          name: patch.name,
          description: patch.description,
          color: patch.color,
          pinned: patch.pinned,
          notes: patch.notes,
          preferences: patch.preferences,
        });
        updateWorkspace((prev) => {
          const nextWorkspaces = prev.workspaces.map((ws) =>
            ws.id === workspaceId ? mapWorkspaceSummary(updated, ws.paperIds, ws) : ws,
          );
          const updatedActive = nextWorkspaces.find((ws) => ws.id === prev.activeWorkspaceId);
          return {
            ...prev,
            workspaces: nextWorkspaces,
            activeProject: updatedActive?.name || prev.activeProject,
          };
        });
      } catch (error) {
        const msg = error instanceof Error ? error.message : 'Could not update workspace in cloud.';
        setWorkspaceMutationError(msg);
        notify({ type: 'error', title: 'Workspace update failed', description: msg });
        throw error;
      }
      if (patch.name !== undefined || patch.description !== undefined || patch.color !== undefined || patch.pinned !== undefined) {
        notify({ type: 'success', title: 'Workspace updated', description: 'Your workspace details were saved.' });
      }
      return;
    }

    updateWorkspace((prev) => {
      const nextWorkspaces = prev.workspaces.map((ws) =>
        ws.id === workspaceId ? { ...ws, ...patch } : ws,
      );
      const updatedActive = nextWorkspaces.find((ws) => ws.id === prev.activeWorkspaceId);
      return {
        ...prev,
        workspaces: nextWorkspaces,
        activeProject: updatedActive?.name || prev.activeProject,
      };
    });
    if (patch.name !== undefined || patch.description !== undefined || patch.color !== undefined || patch.pinned !== undefined) {
      notify({ type: 'success', title: 'Workspace updated', description: 'Your workspace details were saved.' });
    }
  }, [effectiveWorkspace.workspaces, notify, updateWorkspace]);

  const deleteLocalWorkspace = useCallback(async (workspaceId: string) => {
    setWorkspaceMutationError(null);
    const targetWs = effectiveWorkspace.workspaces.find(ws => ws.id === workspaceId);
    if (targetWs?.isBackendSynced && UUID_REGEX.test(workspaceId)) {
      try {
        await apiDeleteWorkspace(workspaceId);
      } catch (error) {
        const msg = error instanceof Error ? error.message : 'Could not delete workspace.';
        setWorkspaceMutationError(msg);
        throw error;
      }
    }
    updateWorkspace((prev) => {
      const remaining = prev.workspaces.filter((ws) => ws.id !== workspaceId);
      const safeList = remaining.length > 0 ? remaining : [createDefaultLocalWorkspace()];
      const nextActive = safeList.find((ws) => ws.id === prev.activeWorkspaceId) || safeList[0];
      activeWorkspaceIdRef.current = nextActive.id;
      return {
        ...prev,
        workspaces: safeList,
        activeWorkspaceId: nextActive.id,
        activeProject: nextActive.name,
      };
    });
    notify({ type: 'success', title: 'Workspace deleted', description: targetWs ? `“${targetWs.name}” was deleted.` : 'The workspace was deleted.' });
  }, [effectiveWorkspace.workspaces, notify, updateWorkspace]);

  const addFolderToWorkspace = useCallback(async (workspaceId: string, folderName: string): Promise<WorkspaceFolderItem | null> => {
    const trimmed = folderName.trim();
    if (!trimmed) return null;
    setWorkspaceMutationError(null);
    const targetWs = effectiveWorkspace.workspaces.find(ws => ws.id === workspaceId);
    if (targetWs?.folderItems?.some(folder => folder.name.toLowerCase() === trimmed.toLowerCase())) return null;
    if (targetWs?.isBackendSynced && UUID_REGEX.test(workspaceId)) {
      try {
        const created = await apiCreateWorkspaceFolder(workspaceId, trimmed);
        const item = toFolderItem(created);
        updateWorkspace(prev => ({
          ...prev,
          workspaces: prev.workspaces.map(ws => {
            if (ws.id !== workspaceId) return ws;
            const nextItems = [...(ws.folderItems || []), item];
            return { ...ws, folderItems: nextItems, folders: nextItems.map(f => f.name) };
          }),
        }));
        notify({ type: 'success', title: 'Folder created', description: `“${trimmed}” was added to the workspace.` });
        return item;
      } catch (error) {
        const message = error instanceof Error ? error.message : 'Failed to create folder.';
        setWorkspaceMutationError(message);
        notify({ type: 'error', title: 'Folder creation failed', description: message });
        return null;
      }
    }

    const localFolder: WorkspaceFolderItem = {
      id: `local-folder-${Date.now()}`,
      workspaceId,
      name: trimmed,
      isDefault: false,
      sortOrder: (targetWs?.folderItems || []).length,
    };
    updateWorkspace((prev) => ({
      ...prev,
      workspaces: prev.workspaces.map((ws) => {
        if (ws.id !== workspaceId) return ws;
        const currentItems = ws.folderItems || [];
        if (currentItems.some((f) => f.name.toLowerCase() === trimmed.toLowerCase())) return ws;
        const nextItems = [...currentItems, localFolder];
        return { ...ws, folderItems: nextItems, folders: nextItems.map(f => f.name) };
      }),
    }));
    notify({ type: 'success', title: 'Folder created', description: `“${trimmed}” was added to the workspace.` });
    return localFolder;
  }, [effectiveWorkspace.workspaces, notify, updateWorkspace]);

  const renameFolderInWorkspace = useCallback(async (workspaceId: string, folderId: string, newName: string) => {
    const trimmed = newName.trim();
    if (!trimmed) return;
    setWorkspaceMutationError(null);
    const targetWs = effectiveWorkspace.workspaces.find(ws => ws.id === workspaceId);
    if (targetWs?.isBackendSynced && UUID_REGEX.test(workspaceId) && UUID_REGEX.test(folderId)) {
      try {
        const updated = await apiRenameWorkspaceFolder(workspaceId, folderId, trimmed);
        const mapped = toFolderItem(updated);
        updateWorkspace(prev => ({
          ...prev,
          workspaces: prev.workspaces.map(ws => {
            if (ws.id !== workspaceId) return ws;
            const nextItems = (ws.folderItems || []).map(f => (f.id === folderId ? mapped : f));
            return { ...ws, folderItems: nextItems, folders: nextItems.map(f => f.name) };
          }),
        }));
        notify({ type: 'success', title: 'Folder renamed', description: `The folder is now “${trimmed}”.` });
      } catch (error) {
        const message = error instanceof Error ? error.message : 'Failed to rename folder.';
        setWorkspaceMutationError(message);
        notify({ type: 'error', title: 'Folder rename failed', description: message });
      }
      return;
    }

    updateWorkspace(prev => ({
      ...prev,
      workspaces: prev.workspaces.map(ws => {
        if (ws.id !== workspaceId) return ws;
        const nextItems = (ws.folderItems || []).map(f => (f.id === folderId ? { ...f, name: trimmed } : f));
        return { ...ws, folderItems: nextItems, folders: nextItems.map(f => f.name) };
      }),
    }));
    notify({ type: 'success', title: 'Folder renamed', description: `The folder is now “${trimmed}”.` });
  }, [effectiveWorkspace.workspaces, notify, updateWorkspace]);

  const deleteFolderInWorkspace = useCallback(async (workspaceId: string, folderId: string) => {
    setWorkspaceMutationError(null);
    const targetWs = effectiveWorkspace.workspaces.find(ws => ws.id === workspaceId);
    if (targetWs?.isBackendSynced && UUID_REGEX.test(workspaceId) && UUID_REGEX.test(folderId)) {
      try {
        await apiDeleteWorkspaceFolder(workspaceId, folderId);
      } catch (error) {
        const message = error instanceof Error ? error.message : 'Failed to delete folder.';
        setWorkspaceMutationError(message);
        notify({ type: 'error', title: 'Folder deletion failed', description: message });
        return;
      }
    }
    updateWorkspace(prev => ({
      ...prev,
      workspaces: prev.workspaces.map(ws => {
        if (ws.id !== workspaceId) return ws;
        const nextItems = (ws.folderItems || []).filter(f => f.id !== folderId);
        const nextMap = { ...(ws.paperFolders || {}) };
        for (const [pid, fid] of Object.entries(nextMap)) {
          if (fid === folderId) delete nextMap[pid];
        }
        return {
          ...ws,
          folderItems: nextItems,
          folders: nextItems.map(f => f.name),
          paperFolders: nextMap,
        };
      }),
    }));
    notify({ type: 'success', title: 'Folder deleted', description: 'The folder was removed from the workspace.' });
  }, [effectiveWorkspace.workspaces, notify, updateWorkspace]);

  const assignPaperFolder = useCallback(async (workspaceId: string, paperId: string, folderId: string | null) => {
    setWorkspaceMutationError(null);
    const targetWs = effectiveWorkspace.workspaces.find(ws => ws.id === workspaceId);
    if (targetWs?.isBackendSynced && UUID_REGEX.test(workspaceId) && UUID_REGEX.test(paperId)) {
      try {
        await apiUpdateWorkspacePaperState(
          workspaceId,
          paperId,
          folderId ? { folder_id: folderId } : { clear_folder: true },
        );
      } catch (error) {
        setWorkspaceMutationError(error instanceof Error ? error.message : 'Failed to update paper folder.');
        return;
      }
    }
    updateWorkspace((prev) => ({
      ...prev,
      workspaces: prev.workspaces.map((ws) => {
        if (ws.id !== workspaceId) return ws;
        const nextMap = { ...(ws.paperFolders || {}) };
        if (folderId && folderId.trim()) {
          nextMap[paperId] = folderId.trim();
        } else {
          delete nextMap[paperId];
        }
        return { ...ws, paperFolders: nextMap };
      }),
    }));
  }, [effectiveWorkspace.workspaces, updateWorkspace]);

  const savePaperNoteToWorkspace = useCallback(async (workspaceId: string, paperId: string, note: string) => {
    setWorkspaceMutationError(null);
    const targetWs = effectiveWorkspace.workspaces.find(ws => ws.id === workspaceId);
    if (targetWs?.isBackendSynced && UUID_REGEX.test(workspaceId) && UUID_REGEX.test(paperId)) {
      try {
        await apiUpdateWorkspacePaperState(workspaceId, paperId, { notes: note });
      } catch (error) {
        setWorkspaceMutationError(error instanceof Error ? error.message : 'Failed to save paper notes to cloud.');
        return;
      }
    }
    updateWorkspace(prev => {
      const nextNotes = { ...prev.paperNotes, [paperId]: note };
      saveWorkspacePaperNotes(activeUserId, nextNotes);
      return {
        ...prev,
        paperNotes: nextNotes,
        workspaces: prev.workspaces.map(ws =>
          ws.id === workspaceId
            ? { ...ws, paperNotesMap: { ...(ws.paperNotesMap || {}), [paperId]: note } }
            : ws,
        ),
      };
    });
  }, [activeUserId, effectiveWorkspace.workspaces, updateWorkspace]);

  const addProjectTask = useCallback(async (
    workspaceId: string,
    label: string,
    description = '',
    targetDate: string | null = null,
  ) => {
    const trimmed = label.trim();
    if (!trimmed) return;
    setWorkspaceMutationError(null);
    const targetWs = effectiveWorkspace.workspaces.find(ws => ws.id === workspaceId);
    if (targetWs?.isBackendSynced && UUID_REGEX.test(workspaceId)) {
      try {
        const created = await apiCreateWorkspaceMilestone(workspaceId, {
          title: trimmed,
          description,
          target_date: targetDate || null,
        });
        const item = toTaskItem(created);
        updateWorkspace(prev => ({
          ...prev,
          workspaces: prev.workspaces.map(ws =>
            ws.id === workspaceId ? { ...ws, tasks: [...(ws.tasks || []), item] } : ws,
          ),
        }));
      } catch (error) {
        const message = error instanceof Error ? error.message : 'Failed to create milestone.';
        setWorkspaceMutationError(message);
        notify({ type: 'error', title: 'Milestone creation failed', description: message });
        return;
      }
      notify({ type: 'success', title: 'Milestone created', description: `“${trimmed}” was added to the project.` });
      return;
    }

    updateWorkspace((prev) => ({
      ...prev,
      workspaces: prev.workspaces.map((ws) =>
        ws.id === workspaceId
          ? {
              ...ws,
              tasks: [
                ...(ws.tasks || []),
                { id: `task-${Date.now()}`, label: trimmed, description, targetDate, done: false },
              ],
            }
          : ws,
      ),
    }));
    notify({ type: 'success', title: 'Milestone created', description: `“${trimmed}” was added to the project.` });
  }, [effectiveWorkspace.workspaces, notify, updateWorkspace]);

  const editProjectTask = useCallback(async (
    workspaceId: string,
    taskId: string,
    patch: { label?: string; description?: string; targetDate?: string | null; clearTargetDate?: boolean; done?: boolean },
  ) => {
    setWorkspaceMutationError(null);
    const targetWs = effectiveWorkspace.workspaces.find(ws => ws.id === workspaceId);
    if (targetWs?.isBackendSynced && UUID_REGEX.test(workspaceId) && UUID_REGEX.test(taskId)) {
      try {
        const updated = await apiUpdateWorkspaceMilestone(workspaceId, taskId, {
          title: patch.label,
          description: patch.description,
          target_date: patch.targetDate,
          clear_target_date: patch.clearTargetDate,
          completed: patch.done,
        });
        const item = toTaskItem(updated);
        updateWorkspace(prev => ({
          ...prev,
          workspaces: prev.workspaces.map(ws =>
            ws.id === workspaceId
              ? { ...ws, tasks: (ws.tasks || []).map(t => (t.id === taskId ? item : t)) }
              : ws,
          ),
        }));
      } catch (error) {
        const message = error instanceof Error ? error.message : 'Failed to update milestone.';
        setWorkspaceMutationError(message);
        notify({ type: 'error', title: 'Milestone update failed', description: message });
        return;
      }
      notify({ type: 'success', title: 'Milestone updated', description: 'Your project milestone was saved.' });
      return;
    }

    updateWorkspace(prev => ({
      ...prev,
      workspaces: prev.workspaces.map(ws =>
        ws.id === workspaceId
          ? {
              ...ws,
              tasks: (ws.tasks || []).map(t =>
                t.id === taskId
                  ? {
                      ...t,
                      ...(patch.label !== undefined ? { label: patch.label } : {}),
                      ...(patch.description !== undefined ? { description: patch.description } : {}),
                      ...(patch.clearTargetDate
                        ? { targetDate: null }
                        : patch.targetDate !== undefined
                          ? { targetDate: patch.targetDate }
                          : {}),
                      ...(patch.done !== undefined ? { done: patch.done } : {}),
                    }
                  : t,
              ),
            }
          : ws,
      ),
    }));
    notify({ type: 'success', title: 'Milestone updated', description: 'Your project milestone was saved.' });
  }, [effectiveWorkspace.workspaces, notify, updateWorkspace]);

  const toggleProjectTask = useCallback(async (workspaceId: string, taskId: string) => {
    const targetWs = effectiveWorkspace.workspaces.find(ws => ws.id === workspaceId);
    const task = (targetWs?.tasks || []).find(t => t.id === taskId);
    if (!task) return;
    await editProjectTask(workspaceId, taskId, { done: !task.done });
  }, [editProjectTask, effectiveWorkspace.workspaces]);

  const removeProjectTask = useCallback(async (workspaceId: string, taskId: string) => {
    setWorkspaceMutationError(null);
    const targetWs = effectiveWorkspace.workspaces.find(ws => ws.id === workspaceId);
    if (targetWs?.isBackendSynced && UUID_REGEX.test(workspaceId) && UUID_REGEX.test(taskId)) {
      try {
        await apiDeleteWorkspaceMilestone(workspaceId, taskId);
      } catch (error) {
        const message = error instanceof Error ? error.message : 'Failed to delete milestone.';
        setWorkspaceMutationError(message);
        notify({ type: 'error', title: 'Milestone deletion failed', description: message });
        return;
      }
    }
    updateWorkspace((prev) => ({
      ...prev,
      workspaces: prev.workspaces.map((ws) =>
        ws.id === workspaceId
          ? {
              ...ws,
              tasks: (ws.tasks || []).filter((t) => t.id !== taskId),
            }
          : ws,
      ),
    }));
    notify({ type: 'success', title: 'Milestone deleted', description: 'The milestone was removed from the project.' });
  }, [effectiveWorkspace.workspaces, notify, updateWorkspace]);

  const loadChatMessagesForSession = useCallback(async (
    workspaceId: string,
    sessionId: string,
    signal?: AbortSignal,
  ): Promise<ChatMessage[]> => {
    const res = await apiListWorkspaceChatMessages(workspaceId, sessionId, signal);
    return (res.messages || []).map(toChatMessageFromSummary);
  }, []);

  const createChatSessionInWorkspace = useCallback(async (
    workspaceId: string,
    payload: { title?: string; scopeMode?: 'workspace' | 'folder' | 'selected'; scopedPaperIds?: string[] } = {},
  ): Promise<WorkspaceChatSessionItem> => {
    setWorkspaceMutationError(null);
    const targetWs = effectiveWorkspace.workspaces.find(ws => ws.id === workspaceId);
    if (targetWs?.isBackendSynced && UUID_REGEX.test(workspaceId)) {
      const created = await apiCreateWorkspaceChatSession(workspaceId, {
        title: payload.title || 'New Research Session',
        scope_mode: payload.scopeMode || 'workspace',
        scoped_paper_ids: (payload.scopedPaperIds || []).filter(id => UUID_REGEX.test(id)),
      });
      const item = toChatSessionItem(created);
      setChatSessionsByWorkspace(prev => ({
        ...prev,
        [workspaceId]: [item, ...(prev[workspaceId] || [])],
      }));
      notify({ type: 'success', title: 'Research session created', description: `“${item.title}” is ready.` });
      return item;
    }
    const localSession: WorkspaceChatSessionItem = {
      id: `local-sess-${Date.now()}`,
      workspaceId,
      title: payload.title || 'New Research Session',
      scopeMode: payload.scopeMode || 'workspace',
      scopedPaperIds: payload.scopedPaperIds || [],
      pinned: false,
      createdAt: new Date().toISOString(),
    };
    setChatSessionsByWorkspace(prev => ({
      ...prev,
      [workspaceId]: [localSession, ...(prev[workspaceId] || [])],
    }));
    notify({ type: 'success', title: 'Research session created', description: `“${localSession.title}” is ready.` });
    return localSession;
  }, [effectiveWorkspace.workspaces, notify]);

  const updateChatSessionInWorkspace = useCallback(async (
    workspaceId: string,
    sessionId: string,
    patch: { title?: string; pinned?: boolean; scopeMode?: 'workspace' | 'folder' | 'selected'; scopedPaperIds?: string[] },
  ) => {
    setWorkspaceMutationError(null);
    const targetWs = effectiveWorkspace.workspaces.find(ws => ws.id === workspaceId);
    if (targetWs?.isBackendSynced && UUID_REGEX.test(workspaceId) && UUID_REGEX.test(sessionId)) {
      const updated = await apiUpdateWorkspaceChatSession(workspaceId, sessionId, {
        title: patch.title,
        pinned: patch.pinned,
        scope_mode: patch.scopeMode,
        scoped_paper_ids: patch.scopedPaperIds?.filter(id => UUID_REGEX.test(id)),
      });
      const mapped = toChatSessionItem(updated);
      setChatSessionsByWorkspace(prev => ({
        ...prev,
        [workspaceId]: (prev[workspaceId] || []).map(s => (s.id === sessionId ? mapped : s)),
      }));
      notify({
        type: 'success',
        title: patch.scopeMode !== undefined || patch.scopedPaperIds !== undefined ? 'Session scope updated' : patch.title !== undefined ? 'Session renamed' : 'Session updated',
        description: patch.scopeMode !== undefined || patch.scopedPaperIds !== undefined ? 'The sources for this conversation were updated.' : undefined,
      });
      return;
    }
    setChatSessionsByWorkspace(prev => ({
      ...prev,
      [workspaceId]: (prev[workspaceId] || []).map(s =>
        s.id === sessionId ? { ...s, ...patch } : s,
      ),
    }));
    notify({
      type: 'success',
      title: patch.scopeMode !== undefined || patch.scopedPaperIds !== undefined ? 'Session scope updated' : patch.title !== undefined ? 'Session renamed' : 'Session updated',
      description: patch.scopeMode !== undefined || patch.scopedPaperIds !== undefined ? 'The sources for this conversation were updated.' : undefined,
    });
  }, [effectiveWorkspace.workspaces, notify]);

  const deleteChatSessionInWorkspace = useCallback(async (workspaceId: string, sessionId: string) => {
    setWorkspaceMutationError(null);
    const targetWs = effectiveWorkspace.workspaces.find(ws => ws.id === workspaceId);
    if (targetWs?.isBackendSynced && UUID_REGEX.test(workspaceId) && UUID_REGEX.test(sessionId)) {
      await apiDeleteWorkspaceChatSession(workspaceId, sessionId);
    }
    setChatSessionsByWorkspace(prev => ({
      ...prev,
      [workspaceId]: (prev[workspaceId] || []).filter(s => s.id !== sessionId),
    }));
    notify({ type: 'success', title: 'Research session deleted', description: 'The conversation was removed.' });
  }, [effectiveWorkspace.workspaces, notify]);

  const persistChatMessageInSession = useCallback(async (
    workspaceId: string,
    sessionId: string,
    msg: ChatMessage,
    scopedPaperIds: string[] = [],
  ) => {
    const targetWs = effectiveWorkspace.workspaces.find(ws => ws.id === workspaceId);
    if (!(targetWs?.isBackendSynced && UUID_REGEX.test(workspaceId) && UUID_REGEX.test(sessionId))) {
      return;
    }
    await apiAppendWorkspaceChatMessage(workspaceId, sessionId, {
      role: msg.sender,
      content: msg.content,
      answer_type: msg.answerType ?? null,
      citations: (msg.citations || []).map(c => ({
        index: c.index,
        source_id: c.sourceId,
        source_type: c.sourceType,
        paper_id: c.id,
        title: c.title,
        doi: c.doi ?? null,
        url: c.url ?? null,
        page: c.page ?? null,
        section: c.section ?? null,
        chunk_id: c.chunkId || `${c.id}-${c.index}`,
        supporting_passage: c.supportingPassage || '',
      })),
      related_concepts: msg.relatedConcepts || [],
      scoped_paper_ids: scopedPaperIds.filter(id => UUID_REGEX.test(id)),
    });
  }, [effectiveWorkspace.workspaces]);

  const addPaperToWorkspaceState = useCallback(async (paper: Paper, workspaceId?: string, folderId: string | null = null, options: { notifySuccess?: boolean } = {}) => {
    const targetWorkspaceId = workspaceId || effectiveWorkspace.activeWorkspaceId;
    const targetWs = effectiveWorkspace.workspaces.find((ws) => ws.id === targetWorkspaceId);
    const alreadyAttached = Boolean(targetWs?.paperIds.includes(paper.id));
    let persistedPaper = paper;
    if (targetWs?.isBackendSynced && UUID_REGEX.test(targetWs.id)) {
      try {
        persistedPaper = await persistWorkspacePaperAttachment(paper, targetWs.id, folderId, {
          ingest: apiIngestPaper,
          attach: async (workspace, paperId, folder) => apiAddPaperToWorkspace(workspace, paperId, {
            folder_id: folder && UUID_REGEX.test(folder) ? folder : undefined,
          }),
        });
      } catch (error) {
        const message = error instanceof Error ? error.message : 'Failed to persist paper in backend workspace.';
        setWorkspaceSyncError(message);
        notify({ type: 'error', title: 'Could not add paper', description: message });
        throw error;
      }
    }
    updateWorkspace((prev) => {
      const exists = prev.allPapers.some((p) => p.id === persistedPaper.id);
      const nextPapers = exists
        ? prev.allPapers.map((p) => (p.id === persistedPaper.id ? { ...p, ...persistedPaper } : p))
        : [persistedPaper, ...prev.allPapers];
      const nextSaved = prev.savedPaperIds.includes(persistedPaper.id)
        ? prev.savedPaperIds
        : [persistedPaper.id, ...prev.savedPaperIds];
      const nextWorkspaces = prev.workspaces.map((ws) =>
        ws.id === targetWorkspaceId
          ? {
              ...ws,
              paperIds: ws.paperIds.includes(persistedPaper.id) ? ws.paperIds : [persistedPaper.id, ...ws.paperIds],
              paperFolders: folderId
                ? { ...(ws.paperFolders || {}), [persistedPaper.id]: folderId }
                : ws.paperFolders,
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
    if (!alreadyAttached && options.notifySuccess !== false) {
      notify({ type: 'success', title: 'Paper added to workspace', description: `“${persistedPaper.title}” is now in this workspace.` });
    }
  }, [activeUserId, effectiveWorkspace.activeWorkspaceId, effectiveWorkspace.workspaces, notify, updateWorkspace]);

  const removePaperFromWorkspaceState = useCallback(async (paperId: string, workspaceId?: string) => {
    const targetWorkspaceId = workspaceId || effectiveWorkspace.activeWorkspaceId;
    const targetWs = effectiveWorkspace.workspaces.find((ws) => ws.id === targetWorkspaceId);
    if (!targetWs?.paperIds.includes(paperId)) return;
    if (targetWs.isBackendSynced && UUID_REGEX.test(targetWs.id) && UUID_REGEX.test(paperId)) {
      try {
        await apiRemovePaperFromWorkspace(targetWs.id, paperId);
      } catch (error) {
        const message = error instanceof Error ? error.message : 'Failed to remove paper from backend workspace.';
        setWorkspaceSyncError(message);
        notify({ type: 'error', title: 'Could not remove paper', description: message });
        throw error;
      }
    }
    updateWorkspace((prev) => ({
      ...prev,
      workspaces: prev.workspaces.map((ws) =>
        ws.id === targetWorkspaceId
          ? { ...ws, paperIds: ws.paperIds.filter((id) => id !== paperId) }
          : ws,
      ),
    }));
    notify({ type: 'success', title: 'Paper removed', description: 'The paper was removed from this workspace.' });
  }, [effectiveWorkspace.activeWorkspaceId, effectiveWorkspace.workspaces, notify, updateWorkspace]);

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
    const activeWs = effectiveWorkspace.workspaces.find(w => w.id === effectiveWorkspace.activeWorkspaceId);
    updateWorkspace((prev) => {
      const nextStatus = { ...prev.paperReadingStatus, [id]: status };
      saveWorkspaceReadingStatus(activeUserId, nextStatus);
      return {
        ...prev,
        paperReadingStatus: nextStatus,
        workspaces: prev.workspaces.map(ws =>
          ws.id === prev.activeWorkspaceId
            ? { ...ws, paperReadingStatuses: { ...(ws.paperReadingStatuses || {}), [id]: status } }
            : ws,
        ),
      };
    });
    if (activeWs?.isBackendSynced && UUID_REGEX.test(activeWs.id) && UUID_REGEX.test(id)) {
      void apiUpdateWorkspacePaperState(activeWs.id, id, { reading_status: status }).catch((error) => {
        setWorkspaceMutationError(error instanceof Error ? error.message : 'Failed to persist reading status.');
      });
    }
  }, [activeUserId, effectiveWorkspace.activeWorkspaceId, effectiveWorkspace.workspaces, updateWorkspace]);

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

  const setComparisonPaperIds = useCallback((ids: string[]) => {
    updateWorkspace((prev) => ({ ...prev, comparisonPaperIds: Array.from(new Set(ids)).slice(0, 10) }));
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

  const updatePapersMetadataLocal = useCallback((updates: Array<{ id: string } & Partial<Paper>>) => {
    if (!updates.length) return;
    const byId = new Map(updates.map((u) => [u.id, u]));
    for (const update of updates) {
      paperStatusVersionsRef.current.set(update.id, (paperStatusVersionsRef.current.get(update.id) || 0) + 1);
    }
    updateWorkspace((prev) => ({
      ...prev,
      allPapers: prev.allPapers.map((paper) => {
        const patch = byId.get(paper.id);
        return patch ? { ...paper, ...patch } : paper;
      }),
    }));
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
        chatLaunch: launch?.owner === activeUserId ? launch : null,
        openPaperChat,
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
        setComparisonPaperIds,
        clearComparison,
        activeProject: activeWorkspace.name || effectiveWorkspace.activeProject,
        setActiveProject,
        workspaces: effectiveWorkspace.workspaces,
        activeWorkspaceId: activeWorkspace.id,
        activeWorkspace,
        activeWorkspacePapers,
        setActiveWorkspaceId,
        createUserWorkspace,
        updateWorkspaceMeta,
        deleteLocalWorkspace,
        addFolderToWorkspace,
        renameFolderInWorkspace,
        deleteFolderInWorkspace,
        assignPaperFolder,
        savePaperNoteToWorkspace,
        addProjectTask,
        editProjectTask,
        toggleProjectTask,
        removeProjectTask,
        chatSessionsByWorkspace,
        loadChatMessagesForSession,
        createChatSessionInWorkspace,
        updateChatSessionInWorkspace,
        deleteChatSessionInWorkspace,
        persistChatMessageInSession,
        addPaperToWorkspaceState,
        removePaperFromWorkspaceState,
        updatePapersMetadataLocal,
        refreshRemoteWorkspaces,
        refreshActiveWorkspaceOrganizer,
        workspaceSyncLoading,
        workspaceSyncError,
        workspaceBundleLoading,
        workspaceBundleError,
        workspaceMutationError,
        clearWorkspaceMutationError,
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
