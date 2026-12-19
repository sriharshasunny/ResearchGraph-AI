import type {
  ChatMessage,
  PageType,
  Paper,
  ProjectTaskItem,
  WorkspaceFolderItem,
  WorkspaceItem,
} from '../types';
import {
  normalizeAuthenticatedUserId,
  readUserStorageJson,
  readUserStorageString,
  resolveBrowserStorage,
  writeUserStorageJson,
  writeUserStorageString,
  type StorageLike,
} from '../lib/userStorage.ts';

export type ReadingStatus = 'to_read' | 'reading' | 'completed';

export interface LiteratureReviewSection {
  title: string;
  content: string;
}

export interface LiteratureDraftData {
  topic: string;
  selectedPaperIds: string[];
  sections: LiteratureReviewSection[];
}

export interface WorkspaceState {
  ownerUserId: string | null;
  activePage: PageType;
  searchQuery: string;
  allPapers: Paper[];
  chatMessages: ChatMessage[];
  savedPaperIds: string[];
  selectedPaperId: string | null;
  recentlyViewed: string[];
  paperReadingStatus: Record<string, ReadingStatus>;
  paperNotes: Record<string, string>;
  comparisonPaperIds: string[];
  activeProject: string;
  workspaces: WorkspaceItem[];
  activeWorkspaceId: string;
  scratchpad: string;
  chatScope: string;
}

export const DEFAULT_LOCAL_WORKSPACE_ID = 'local-default';

export const DEFAULT_PROJECT_FOLDERS = [
  'Core Literature',
  'Methods & Baselines',
  'Datasets & Evaluation',
];

export function createDefaultLocalWorkspace(): WorkspaceItem {
  return {
    id: DEFAULT_LOCAL_WORKSPACE_ID,
    name: 'Research Workspace',
    description: 'Primary workspace for organizing papers, uploads, and AI Q&A.',
    paperIds: [],
    isBackendSynced: false,
    pinned: false,
    color: 'blue',
    folders: [...DEFAULT_PROJECT_FOLDERS],
    folderItems: DEFAULT_PROJECT_FOLDERS.map((fname, idx) => ({
      id: `local-folder-${idx}`,
      workspaceId: DEFAULT_LOCAL_WORKSPACE_ID,
      name: fname,
      isDefault: true,
      sortOrder: idx,
    })),
    paperFolders: {},
    paperReadingStatuses: {},
    paperNotesMap: {},
    tasks: [
      { id: 't-collect', label: 'Add or upload core papers to project', done: false },
      { id: 't-index', label: 'Index open-access papers for Vector + Graph search', done: false },
      { id: 't-compare', label: 'Compare methodologies and identify shared concepts', done: false },
    ],
    notes: '',
    preferences: {},
  };
}

export const DEFAULT_SCRATCHPAD = `# Working Hypothesis
- Capture your active research questions, comparisons, and experiment notes here.

# Key References To Revisit:
- Add papers from Research Search to keep them in your workspace index.`;

const DEFAULT_WELCOME_MESSAGE_CONTENT =
  'Ask a question about papers you have added to the research index. Answers use retrieved passages and show the source paper and page when available.';

export const CLEAR_CHAT_MESSAGE_CONTENT =
  'Chat cleared. Add open-access papers from Research Search to the index, then ask a question grounded in their passages.';

export function createWelcomeChatMessage(
  content: string = DEFAULT_WELCOME_MESSAGE_CONTENT,
  timestamp: string = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
): ChatMessage {
  return {
    id: 'welcome',
    sender: 'assistant',
    content,
    timestamp,
  };
}

export function createEmptyWorkspaceState(
  ownerUserId: string | null = null,
): WorkspaceState {
  return {
    ownerUserId: normalizeAuthenticatedUserId(ownerUserId),
    activePage: 'dashboard',
    searchQuery: '',
    allPapers: [],
    chatMessages: [createWelcomeChatMessage()],
    savedPaperIds: [],
    selectedPaperId: null,
    recentlyViewed: [],
    paperReadingStatus: {},
    paperNotes: {},
    comparisonPaperIds: [],
    activeProject: 'Research Workspace',
    workspaces: [createDefaultLocalWorkspace()],
    activeWorkspaceId: DEFAULT_LOCAL_WORKSPACE_ID,
    scratchpad: DEFAULT_SCRATCHPAD,
    chatScope: 'all',
  };
}

function isPaperArray(parsed: unknown): parsed is Paper[] {
  return (
    Array.isArray(parsed) &&
    parsed.every(
      (item) =>
        typeof item === 'object' &&
        item !== null &&
        typeof (item as { id?: unknown }).id === 'string' &&
        typeof (item as { title?: unknown }).title === 'string',
    )
  );
}

function isReadingStatusMap(
  parsed: unknown,
): parsed is Record<string, ReadingStatus> {
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
    return false;
  }
  return Object.values(parsed as Record<string, unknown>).every(
    (value) => value === 'to_read' || value === 'reading' || value === 'completed',
  );
}

function isStringRecord(parsed: unknown): parsed is Record<string, string> {
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
    return false;
  }
  return Object.values(parsed as Record<string, unknown>).every(
    (value) => typeof value === 'string',
  );
}

function isWorkspaceArray(parsed: unknown): parsed is WorkspaceItem[] {
  return (
    Array.isArray(parsed) &&
    parsed.every(
      (item) =>
        typeof item === 'object' &&
        item !== null &&
        typeof (item as { id?: unknown }).id === 'string' &&
        typeof (item as { name?: unknown }).name === 'string' &&
        Array.isArray((item as { paperIds?: unknown }).paperIds),
    )
  );
}

function normalizeWorkspaceItem(ws: WorkspaceItem): WorkspaceItem {
  const folderNames =
    Array.isArray(ws.folders) && ws.folders.length > 0 ? ws.folders : [...DEFAULT_PROJECT_FOLDERS];
  const folderItems =
    Array.isArray(ws.folderItems) && ws.folderItems.length > 0
      ? ws.folderItems
      : folderNames.map((fname, idx) => ({
          id: `local-folder-${ws.id}-${idx}`,
          workspaceId: ws.id,
          name: fname,
          isDefault: DEFAULT_PROJECT_FOLDERS.includes(fname),
          sortOrder: idx,
        }));
  return {
    ...ws,
    pinned: Boolean(ws.pinned),
    color: ws.color || 'blue',
    folders: folderItems.map(f => f.name),
    folderItems,
    paperFolders: ws.paperFolders && typeof ws.paperFolders === 'object' ? ws.paperFolders : {},
    paperReadingStatuses:
      ws.paperReadingStatuses && typeof ws.paperReadingStatuses === 'object'
        ? ws.paperReadingStatuses
        : {},
    paperNotesMap: ws.paperNotesMap && typeof ws.paperNotesMap === 'object' ? ws.paperNotesMap : {},
    tasks: Array.isArray(ws.tasks) ? ws.tasks : [],
    notes: typeof ws.notes === 'string' ? ws.notes : '',
    preferences: ws.preferences && typeof ws.preferences === 'object' ? ws.preferences : {},
  };
}

export function loadWorkspaceStateForUser(
  userId: string | null | undefined,
  storage: StorageLike | null = resolveBrowserStorage(),
): WorkspaceState {
  const normalizedUserId = normalizeAuthenticatedUserId(userId);
  if (!normalizedUserId) {
    return createEmptyWorkspaceState(null);
  }

  const savedPapers = readUserStorageJson<Paper[]>(
    normalizedUserId,
    'saved_papers',
    [],
    isPaperArray,
    storage,
  );
  const scratchpad = readUserStorageString(
    normalizedUserId,
    'scratchpad',
    storage,
  );
  const paperReadingStatus = readUserStorageJson<Record<string, ReadingStatus>>(
    normalizedUserId,
    'reading_status',
    {},
    isReadingStatusMap,
    storage,
  );
  const paperNotes = readUserStorageJson<Record<string, string>>(
    normalizedUserId,
    'paper_notes',
    {},
    isStringRecord,
    storage,
  );
  const storedWorkspaces = readUserStorageJson<WorkspaceItem[]>(
    normalizedUserId,
    'workspaces',
    [],
    isWorkspaceArray,
    storage,
  );
  const storedActiveWorkspaceId = readUserStorageString(
    normalizedUserId,
    'active_workspace_id',
    storage,
  );
  const savedPaperIdList = savedPapers.map((paper) => paper.id);
  const workspaces = (
    storedWorkspaces.length > 0
      ? storedWorkspaces
      : [
          {
            ...createDefaultLocalWorkspace(),
            paperIds: savedPaperIdList,
          },
        ]
  ).map(normalizeWorkspaceItem);
  const activeWorkspace =
    workspaces.find((ws) => ws.id === storedActiveWorkspaceId) || workspaces[0];

  return {
    ...createEmptyWorkspaceState(normalizedUserId),
    allPapers: savedPapers,
    savedPaperIds: savedPaperIdList,
    activeProject: activeWorkspace?.name || 'Research Workspace',
    workspaces,
    activeWorkspaceId: activeWorkspace?.id || DEFAULT_LOCAL_WORKSPACE_ID,
    scratchpad: scratchpad !== null ? scratchpad : DEFAULT_SCRATCHPAD,
    paperReadingStatus,
    paperNotes,
  };
}

export function saveUserWorkspaces(
  userId: string | null | undefined,
  workspaces: WorkspaceItem[],
  activeWorkspaceId: string,
  storage: StorageLike | null = resolveBrowserStorage(),
): boolean {
  const normalizedUserId = normalizeAuthenticatedUserId(userId);
  if (!normalizedUserId) {
    return false;
  }
  const savedList = writeUserStorageJson(normalizedUserId, 'workspaces', workspaces, storage);
  const savedActive = writeUserStorageString(normalizedUserId, 'active_workspace_id', activeWorkspaceId, storage);
  return savedList && savedActive;
}

export function saveWorkspaceSavedPapers(
  userId: string | null | undefined,
  allPapers: Paper[],
  savedPaperIds: string[],
  storage: StorageLike | null = resolveBrowserStorage(),
): boolean {
  const normalizedUserId = normalizeAuthenticatedUserId(userId);
  if (!normalizedUserId) {
    return false;
  }
  const savedSet = new Set(savedPaperIds);
  const savedPapers = allPapers.filter((paper) => savedSet.has(paper.id));
  return writeUserStorageJson(normalizedUserId, 'saved_papers', savedPapers, storage);
}

export function saveWorkspaceScratchpad(
  userId: string | null | undefined,
  scratchpad: string,
  storage: StorageLike | null = resolveBrowserStorage(),
): boolean {
  const normalizedUserId = normalizeAuthenticatedUserId(userId);
  if (!normalizedUserId) {
    return false;
  }
  return writeUserStorageString(normalizedUserId, 'scratchpad', scratchpad, storage);
}

export function saveWorkspaceReadingStatus(
  userId: string | null | undefined,
  paperReadingStatus: Record<string, ReadingStatus>,
  storage: StorageLike | null = resolveBrowserStorage(),
): boolean {
  const normalizedUserId = normalizeAuthenticatedUserId(userId);
  if (!normalizedUserId) {
    return false;
  }
  return writeUserStorageJson(normalizedUserId, 'reading_status', paperReadingStatus, storage);
}

export function saveWorkspacePaperNotes(
  userId: string | null | undefined,
  paperNotes: Record<string, string>,
  storage: StorageLike | null = resolveBrowserStorage(),
): boolean {
  const normalizedUserId = normalizeAuthenticatedUserId(userId);
  if (!normalizedUserId) {
    return false;
  }
  return writeUserStorageJson(normalizedUserId, 'paper_notes', paperNotes, storage);
}

export function createEmptyLiteratureDraft(): LiteratureDraftData {
  return {
    topic: '',
    selectedPaperIds: [],
    sections: [],
  };
}

function isLiteratureDraftData(parsed: unknown): parsed is Partial<LiteratureDraftData> {
  return typeof parsed === 'object' && parsed !== null && !Array.isArray(parsed);
}

export function loadLiteratureDraftForUser(
  userId: string | null | undefined,
  storage: StorageLike | null = resolveBrowserStorage(),
): LiteratureDraftData {
  const normalizedUserId = normalizeAuthenticatedUserId(userId);
  if (!normalizedUserId) {
    return createEmptyLiteratureDraft();
  }

  const parsed = readUserStorageJson<Partial<LiteratureDraftData>>(
    normalizedUserId,
    'literature_review_draft',
    {},
    isLiteratureDraftData,
    storage,
  );

  const topic = typeof parsed.topic === 'string' ? parsed.topic : '';
  const selectedPaperIds = Array.isArray(parsed.selectedPaperIds)
    ? parsed.selectedPaperIds.filter((id): id is string => typeof id === 'string')
    : [];
  const sections = Array.isArray(parsed.sections)
    ? parsed.sections.filter(
        (section): section is LiteratureReviewSection =>
          typeof section === 'object' &&
          section !== null &&
          typeof (section as { title?: unknown }).title === 'string' &&
          typeof (section as { content?: unknown }).content === 'string',
      )
    : [];

  return {
    topic,
    selectedPaperIds,
    sections,
  };
}

export function saveLiteratureDraftForUser(
  userId: string | null | undefined,
  draft: LiteratureDraftData,
  storage: StorageLike | null = resolveBrowserStorage(),
): boolean {
  const normalizedUserId = normalizeAuthenticatedUserId(userId);
  if (!normalizedUserId) {
    return false;
  }
  return writeUserStorageJson(
    normalizedUserId,
    'literature_review_draft',
    {
      topic: draft.topic,
      selectedPaperIds: draft.selectedPaperIds,
      sections: draft.sections,
    },
    storage,
  );
}

export interface LegacyMigrationResult {
  migrated: boolean;
  migratedWorkspaceId: string | null;
  reason?: 'unauthenticated' | 'already_migrated' | 'no_cloud_workspace' | 'nothing_to_migrate' | 'cloud_notes_present';
}

export async function migrateLegacyWorkspaceDataOnce(params: {
  userId: string | null | undefined;
  cloudWorkspaces: Array<{ id: string; notes?: string }>;
  saveWorkspaceNotes: (workspaceId: string, notes: string) => Promise<void>;
  storage?: StorageLike | null;
}): Promise<LegacyMigrationResult> {
  const storage = params.storage ?? resolveBrowserStorage();
  const normalizedUserId = normalizeAuthenticatedUserId(params.userId);
  if (!normalizedUserId) {
    return { migrated: false, migratedWorkspaceId: null, reason: 'unauthenticated' };
  }
  const marker = readUserStorageString(normalizedUserId, 'cloud_migration_v1', storage);
  if (marker === 'done') {
    return { migrated: false, migratedWorkspaceId: null, reason: 'already_migrated' };
  }
  if (!params.cloudWorkspaces.length) {
    return { migrated: false, migratedWorkspaceId: null, reason: 'no_cloud_workspace' };
  }

  const localScratchpad = readUserStorageString(normalizedUserId, 'scratchpad', storage);
  const trimmedLocal = localScratchpad?.trim() || '';
  if (!trimmedLocal || trimmedLocal === DEFAULT_SCRATCHPAD.trim()) {
    writeUserStorageString(normalizedUserId, 'cloud_migration_v1', 'done', storage);
    return { migrated: false, migratedWorkspaceId: null, reason: 'nothing_to_migrate' };
  }

  // Never copy a single legacy global scratchpad into every workspace:
  // attach only to the primary workspace if it has no cloud notes yet.
  const primaryWorkspace = params.cloudWorkspaces[0];
  if (primaryWorkspace.notes && primaryWorkspace.notes.trim().length > 0) {
    writeUserStorageString(normalizedUserId, 'cloud_migration_v1', 'done', storage);
    return { migrated: false, migratedWorkspaceId: null, reason: 'cloud_notes_present' };
  }

  await params.saveWorkspaceNotes(primaryWorkspace.id, localScratchpad!);
  writeUserStorageString(normalizedUserId, 'cloud_migration_v1', 'done', storage);
  return { migrated: true, migratedWorkspaceId: primaryWorkspace.id };
}

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export interface CloudOrganizerMergeInput {
  workspaceId: string;
  activeWorkspaceId: string;
  aborted?: boolean;
  cloudWorkspace: WorkspaceItem;
  folders: WorkspaceFolderItem[];
  paperIds: string[];
  paperFolders: Record<string, string>;
  paperReadingStatuses: Record<string, ReadingStatus>;
  paperNotesMap: Record<string, string>;
  tasks: ProjectTaskItem[];
}

export function applyCloudOrganizerBundle<T extends WorkspaceState>(
  prev: T,
  input: CloudOrganizerMergeInput,
): T {
  // Guard against aborted/stale responses overwriting newly selected workspace state
  if (input.aborted || input.activeWorkspaceId !== input.workspaceId) {
    return prev;
  }

  const nextWorkspaces = prev.workspaces.map((ws) => {
    if (ws.id !== input.workspaceId) return ws;
    const extraLocalIds = (ws.paperIds || []).filter(
      (pid) => !input.paperIds.includes(pid) && !UUID_PATTERN.test(pid),
    );
    const localOnlyPaperFolders: Record<string, string> = {};
    for (const [pid, fid] of Object.entries(ws.paperFolders || {})) {
      if (!UUID_PATTERN.test(pid) && extraLocalIds.includes(pid)) {
        localOnlyPaperFolders[pid] = fid;
      }
    }
    return {
      ...input.cloudWorkspace,
      paperIds: Array.from(new Set([...input.paperIds, ...extraLocalIds])),
      folders: input.folders.map((f) => f.name),
      folderItems: input.folders,
      paperFolders: { ...localOnlyPaperFolders, ...input.paperFolders },
      paperReadingStatuses: input.paperReadingStatuses,
      paperNotesMap: input.paperNotesMap,
      tasks: input.tasks,
    };
  });

  return {
    ...prev,
    workspaces: nextWorkspaces,
    paperReadingStatus: { ...prev.paperReadingStatus, ...input.paperReadingStatuses },
    paperNotes: { ...prev.paperNotes, ...input.paperNotesMap },
  };
}

export function resolveCloudReadFailure<T extends WorkspaceState>(
  prev: T,
  error: unknown,
  fallbackMessage: string,
): { state: T; errorMessage: string } {
  const errorMessage =
    error instanceof Error && error.message.trim().length > 0 ? error.message : fallbackMessage;
  return {
    state: prev,
    errorMessage,
  };
}

export type UploadLifecyclePhase =
  | 'idle'
  | 'selected'
  | 'validating'
  | 'uploading'
  | 'uploaded'
  | 'processing'
  | 'indexed'
  | 'failed';

export function resolveUploadLifecyclePhase(
  backendStatus: string | undefined | null,
  processingStatus?: string | undefined | null,
): UploadLifecyclePhase {
  if (processingStatus === 'indexed' || backendStatus === 'ready') {
    return 'indexed';
  }
  if (processingStatus === 'failed' || backendStatus === 'failed') {
    return 'failed';
  }
  if (
    processingStatus === 'processing' ||
    backendStatus === 'downloading' ||
    backendStatus === 'extracting' ||
    backendStatus === 'indexing' ||
    backendStatus === 'metadata_available'
  ) {
    return 'processing';
  }
  return 'uploaded';
}

export function buildPrivateUploadFormData(input: {
  file: Blob;
  fileName?: string;
  title?: string;
  authors?: string;
  publicationYear?: string;
  abstract?: string;
  externalId?: string;
  folderId?: string | null;
  titleConfirmed?: boolean;
  authorsConfirmed?: boolean;
  yearConfirmed?: boolean;
}): FormData {
  const formData = new FormData();
  const explicitName = input.fileName || (input.file as File).name || 'paper.pdf';
  formData.append('file', input.file, explicitName);
  if (input.title?.trim()) formData.append('title', input.title.trim());
  if (input.authors?.trim()) formData.append('authors', input.authors.trim());
  if (input.publicationYear?.trim()) formData.append('publication_year', input.publicationYear.trim());
  if (input.abstract?.trim()) formData.append('abstract', input.abstract.trim());
  if (input.externalId?.trim()) formData.append('external_id', input.externalId.trim());
  if (input.folderId?.trim()) formData.append('folder_id', input.folderId.trim());
  if (input.titleConfirmed) formData.append('title_confirmed', 'true');
  if (input.authorsConfirmed) formData.append('authors_confirmed', 'true');
  if (input.yearConfirmed) formData.append('year_confirmed', 'true');
  return formData;
}

export function buildAuthorizedPdfPath(
  paperId: string,
  options: { workspaceId?: string; disposition?: 'inline' | 'attachment' } = {},
): string {
  const disposition = options.disposition === 'attachment' ? 'attachment' : 'inline';
  if (options.workspaceId && options.workspaceId.trim()) {
    return `/api/workspaces/${encodeURIComponent(options.workspaceId.trim())}/papers/${encodeURIComponent(paperId)}/pdf?disposition=${disposition}`;
  }
  return `/api/papers/${encodeURIComponent(paperId)}/pdf?disposition=${disposition}`;
}
