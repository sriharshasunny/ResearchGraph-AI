import assert from 'node:assert/strict';
import test from 'node:test';
import type { Session, User } from '@supabase/supabase-js';
import type { Paper } from '../src/types/index.ts';
import {
  clearUserWorkspaceStorage,
  getUserStorageKey,
  getUserStoragePrefix,
  normalizeAuthenticatedUserId,
  readUserStorageJson,
  readUserStorageString,
  writeUserStorageJson,
  writeUserStorageString,
  type StorageLike,
} from '../src/lib/userStorage.ts';
import {
  DEFAULT_SCRATCHPAD,
  applyCloudOrganizerBundle,
  buildAuthorizedPdfPath,
  buildPrivateUploadFormData,
  createEmptyLiteratureDraft,
  createEmptyWorkspaceState,
  loadLiteratureDraftForUser,
  loadWorkspaceStateForUser,
  migrateLegacyWorkspaceDataOnce,
  resolveCloudReadFailure,
  resolveUploadLifecyclePhase,
  saveLiteratureDraftForUser,
  saveWorkspacePaperNotes,
  saveWorkspaceReadingStatus,
  saveWorkspaceSavedPapers,
  saveWorkspaceScratchpad,
} from '../src/context/workspaceIsolation.ts';
import {
  executeLogout,
  resolveProtectedRouteAccess,
} from '../src/features/auth/routeGuard.ts';

const USER_A = '00000000-0000-4000-8000-000000000001';
const USER_B = '00000000-0000-4000-8000-000000000002';

const makeUser = (id: string, email: string): User =>
  ({
    id,
    email,
    app_metadata: {},
    user_metadata: {},
    aud: 'authenticated',
    created_at: '2026-11-26T00:00:00Z',
  }) as User;

const makeSession = (user: User): Session =>
  ({
    access_token: 'synthetic.jwt.access',
    refresh_token: 'synthetic-refresh-token',
    expires_in: 3600,
    token_type: 'bearer',
    user,
  }) as Session;

const makePaper = (id: string, title: string): Paper => ({
  id,
  title,
  authors: ['A. Researcher'],
  year: 2025,
  citations: 42,
  abstract: `Abstract for ${title}`,
});

function createMemoryStorage(initialEntries: Record<string, string> = {}): StorageLike & {
  snapshot: () => Record<string, string>;
} {
  const store = new Map<string, string>(Object.entries(initialEntries));
  return {
    get length() {
      return store.size;
    },
    key(index: number): string | null {
      const keys = Array.from(store.keys());
      return index >= 0 && index < keys.length ? keys[index] : null;
    },
    getItem(key: string): string | null {
      return store.has(key) ? store.get(key)! : null;
    },
    setItem(key: string, value: string): void {
      store.set(key, value);
    },
    removeItem(key: string): void {
      store.delete(key);
    },
    snapshot(): Record<string, string> {
      return Object.fromEntries(store.entries());
    },
  };
}

test('route protection blocks unauthenticated requests, waits while loading, and permits valid sessions', () => {
  assert.equal(
    resolveProtectedRouteAccess({ loading: true, session: null, user: null }),
    'loading',
  );
  assert.equal(
    resolveProtectedRouteAccess({ loading: false, session: null, user: null }),
    'unauthenticated',
  );
  const userA = makeUser(USER_A, 'a@research.edu');
  const sessionA = makeSession(userA);
  assert.equal(
    resolveProtectedRouteAccess({ loading: false, session: sessionA, user: null }),
    'unauthenticated',
  );
  assert.equal(
    resolveProtectedRouteAccess({ loading: false, session: null, user: userA }),
    'unauthenticated',
  );
  assert.equal(
    resolveProtectedRouteAccess({ loading: false, session: sessionA, user: userA }),
    'authenticated',
  );
});

test('logout flow clears state and redirects only after signOut succeeds, and preserves state on failure', async () => {
  const calls: string[] = [];
  const successResult = await executeLogout({
    signOut: async () => {
      calls.push('signOut');
    },
    resetPrivateState: () => {
      calls.push('resetPrivateState');
    },
    navigateToAuth: () => {
      calls.push('navigateToAuth');
    },
  });
  assert.deepEqual(successResult, { ok: true });
  assert.deepEqual(calls, ['signOut', 'resetPrivateState', 'navigateToAuth']);

  const failedCalls: string[] = [];
  const failureResult = await executeLogout({
    signOut: async () => {
      failedCalls.push('signOut');
      throw new Error('Network unavailable');
    },
    resetPrivateState: () => {
      failedCalls.push('resetPrivateState');
    },
    navigateToAuth: () => {
      failedCalls.push('navigateToAuth');
    },
  });
  assert.deepEqual(failureResult, { ok: false, error: 'Network unavailable' });
  assert.deepEqual(failedCalls, ['signOut']);
});

test('userStorage validates UUID identity and produces deterministic namespaced keys', () => {
  assert.equal(normalizeAuthenticatedUserId(USER_A), USER_A);
  assert.equal(normalizeAuthenticatedUserId(` ${USER_A} `), USER_A);
  assert.equal(normalizeAuthenticatedUserId(null), null);
  assert.equal(normalizeAuthenticatedUserId(undefined), null);
  assert.equal(normalizeAuthenticatedUserId(''), null);
  assert.equal(normalizeAuthenticatedUserId('jane.doe@research.edu'), null);
  assert.equal(normalizeAuthenticatedUserId('not-a-uuid'), null);

  assert.equal(getUserStoragePrefix(USER_A), `researchgraph:${USER_A}:`);
  assert.equal(
    getUserStorageKey(USER_A, 'saved_papers'),
    `researchgraph:${USER_A}:saved_papers`,
  );
  assert.equal(getUserStorageKey('not-a-uuid', 'saved_papers'), null);
});

test('saved papers are isolated per authenticated user without leaking across accounts', () => {
  const storage = createMemoryStorage();
  const paperA = makePaper('paper-a1', 'User A Quantum Graph Paper');
  const paperB = makePaper('paper-b1', 'User B Protein Folding Paper');

  assert.equal(saveWorkspaceSavedPapers(USER_A, [paperA], ['paper-a1'], storage), true);
  assert.equal(saveWorkspaceSavedPapers(USER_B, [paperB], ['paper-b1'], storage), true);

  const loadedA = loadWorkspaceStateForUser(USER_A, storage);
  const loadedB = loadWorkspaceStateForUser(USER_B, storage);

  assert.deepEqual(loadedA.allPapers.map((p) => p.id), ['paper-a1']);
  assert.deepEqual(loadedA.savedPaperIds, ['paper-a1']);
  assert.deepEqual(loadedB.allPapers.map((p) => p.id), ['paper-b1']);
  assert.deepEqual(loadedB.savedPaperIds, ['paper-b1']);

  // Unauthenticated state never reads either user's saved papers
  const guest = loadWorkspaceStateForUser(null, storage);
  assert.deepEqual(guest.allPapers, []);
  assert.deepEqual(guest.savedPaperIds, []);
});

test('scratchpad, reading status, and paper notes are isolated per user and reset on logout', () => {
  const storage = createMemoryStorage();

  assert.equal(saveWorkspaceScratchpad(USER_A, 'User A private hypothesis', storage), true);
  assert.equal(saveWorkspaceReadingStatus(USER_A, { 'paper-a1': 'completed' }, storage), true);
  assert.equal(saveWorkspacePaperNotes(USER_A, { 'paper-a1': 'User A private annotation' }, storage), true);

  const loadedA = loadWorkspaceStateForUser(USER_A, storage);
  assert.equal(loadedA.scratchpad, 'User A private hypothesis');
  assert.deepEqual(loadedA.paperReadingStatus, { 'paper-a1': 'completed' });
  assert.deepEqual(loadedA.paperNotes, { 'paper-a1': 'User A private annotation' });

  const loadedB = loadWorkspaceStateForUser(USER_B, storage);
  assert.equal(loadedB.scratchpad, DEFAULT_SCRATCHPAD);
  assert.deepEqual(loadedB.paperReadingStatus, {});
  assert.deepEqual(loadedB.paperNotes, {});

  const resetState = createEmptyWorkspaceState(null);
  assert.equal(resetState.ownerUserId, null);
  assert.equal(resetState.scratchpad, DEFAULT_SCRATCHPAD);
  assert.deepEqual(resetState.paperNotes, {});
  assert.deepEqual(resetState.paperReadingStatus, {});
  assert.deepEqual(resetState.comparisonPaperIds, []);
  assert.deepEqual(resetState.recentlyViewed, []);
  assert.equal(resetState.selectedPaperId, null);
});

test('literature review draft is isolated per user and returns clean defaults when missing', () => {
  const storage = createMemoryStorage();

  const savedA = saveLiteratureDraftForUser(
    USER_A,
    {
      topic: 'User A Graph RAG Synthesis',
      selectedPaperIds: ['paper-a1'],
      sections: [{ title: '1. Overview', content: 'Private User A synthesis text' }],
    },
    storage,
  );
  assert.equal(savedA, true);

  const draftA = loadLiteratureDraftForUser(USER_A, storage);
  assert.equal(draftA.topic, 'User A Graph RAG Synthesis');
  assert.deepEqual(draftA.selectedPaperIds, ['paper-a1']);
  assert.equal(draftA.sections.length, 1);

  const draftB = loadLiteratureDraftForUser(USER_B, storage);
  assert.deepEqual(draftB, createEmptyLiteratureDraft());

  // Unauthenticated draft write is a safe no-op
  assert.equal(saveLiteratureDraftForUser(null, draftA, storage), false);
});

test('legacy unscoped keys are never read, adopted, modified, or deleted by user operations', () => {
  const legacySaved = JSON.stringify([makePaper('legacy-1', 'Legacy Unscoped Paper')]);
  const legacyDraft = JSON.stringify({
    topic: 'Legacy Topic',
    selectedPaperIds: ['legacy-1'],
    sections: [{ title: 'Legacy', content: 'Do not adopt' }],
  });

  const storage = createMemoryStorage({
    researchgraph_saved_papers: legacySaved,
    researchgraph_scratchpad: 'Legacy scratchpad note',
    rg_lit_review_draft: legacyDraft,
    rg_theme: 'dark',
    rg_uiMode: 'expert',
    'sb-project-auth-token': '{"access_token":"secret"}',
  });

  const userAState = loadWorkspaceStateForUser(USER_A, storage);
  assert.deepEqual(userAState.allPapers, []);
  assert.equal(userAState.scratchpad, DEFAULT_SCRATCHPAD);

  const userADraft = loadLiteratureDraftForUser(USER_A, storage);
  assert.deepEqual(userADraft, createEmptyLiteratureDraft());

  // User A edits their own storage and then clears their workspace
  saveWorkspaceSavedPapers(USER_A, [makePaper('paper-a1', 'User A Paper')], ['paper-a1'], storage);
  saveWorkspaceScratchpad(USER_A, 'User A scratchpad', storage);
  saveLiteratureDraftForUser(USER_A, { topic: 'A', selectedPaperIds: [], sections: [] }, storage);

  const removed = clearUserWorkspaceStorage(USER_A, storage);
  assert.deepEqual(removed.sort(), [
    `researchgraph:${USER_A}:literature_review_draft`,
    `researchgraph:${USER_A}:saved_papers`,
    `researchgraph:${USER_A}:scratchpad`,
  ]);

  // Verify legacy keys, global preferences, and Supabase auth token remain untouched
  assert.equal(storage.getItem('researchgraph_saved_papers'), legacySaved);
  assert.equal(storage.getItem('researchgraph_scratchpad'), 'Legacy scratchpad note');
  assert.equal(storage.getItem('rg_lit_review_draft'), legacyDraft);
  assert.equal(storage.getItem('rg_theme'), 'dark');
  assert.equal(storage.getItem('rg_uiMode'), 'expert');
  assert.equal(storage.getItem('sb-project-auth-token'), '{"access_token":"secret"}');
});

test('clearUserWorkspaceStorage deletes only the target user namespace and preserves other users', () => {
  const storage = createMemoryStorage({
    [`researchgraph:${USER_A}:saved_papers`]: JSON.stringify([makePaper('a1', 'Paper A')]),
    [`researchgraph:${USER_A}:scratchpad`]: 'Scratch A',
    [`researchgraph:${USER_B}:saved_papers`]: JSON.stringify([makePaper('b1', 'Paper B')]),
    [`researchgraph:${USER_B}:scratchpad`]: 'Scratch B',
    rg_theme: 'light',
    rg_uiMode: 'simple',
    'sb-demo-auth-token': 'supabase-session',
  });

  clearUserWorkspaceStorage(USER_A, storage);

  assert.equal(storage.getItem(`researchgraph:${USER_A}:saved_papers`), null);
  assert.equal(storage.getItem(`researchgraph:${USER_A}:scratchpad`), null);
  assert.ok(storage.getItem(`researchgraph:${USER_B}:saved_papers`) !== null);
  assert.equal(storage.getItem(`researchgraph:${USER_B}:scratchpad`), 'Scratch B');
  assert.equal(storage.getItem('rg_theme'), 'light');
  assert.equal(storage.getItem('rg_uiMode'), 'simple');
  assert.equal(storage.getItem('sb-demo-auth-token'), 'supabase-session');
});

test('corrupt JSON and unavailable storage fail safely without throwing', () => {
  const corruptStorage = createMemoryStorage({
    [`researchgraph:${USER_A}:saved_papers`]: '{corrupt-json',
    [`researchgraph:${USER_A}:literature_review_draft`]: 'not json [',
    [`researchgraph:${USER_A}:reading_status`]: '{"p1":"invalid_status"}',
    [`researchgraph:${USER_A}:paper_notes`]: '["not-a-record"]',
  });

  const loaded = loadWorkspaceStateForUser(USER_A, corruptStorage);
  assert.deepEqual(loaded.allPapers, []);
  assert.deepEqual(loaded.paperReadingStatus, {});
  assert.deepEqual(loaded.paperNotes, {});
  assert.deepEqual(loadLiteratureDraftForUser(USER_A, corruptStorage), createEmptyLiteratureDraft());

  const throwingStorage: StorageLike = {
    get length() {
      return 1;
    },
    key() {
      throw new Error('SecurityError');
    },
    getItem() {
      throw new Error('SecurityError');
    },
    setItem() {
      throw new Error('QuotaExceededError');
    },
    removeItem() {
      throw new Error('SecurityError');
    },
  };

  assert.equal(readUserStorageString(USER_A, 'scratchpad', throwingStorage), null);
  assert.equal(writeUserStorageString(USER_A, 'scratchpad', 'note', throwingStorage), false);
  assert.deepEqual(readUserStorageJson(USER_A, 'saved_papers', [], undefined, throwingStorage), []);
  assert.equal(writeUserStorageJson(USER_A, 'saved_papers', [], throwingStorage), false);
  assert.deepEqual(clearUserWorkspaceStorage(USER_A, throwingStorage), []);
});

test('workspace organizer switching ignores stale/aborted responses and clears removed folder assignments', () => {
  const ws1 = '11111111-1111-4111-8111-111111111111';
  const ws2 = '22222222-2222-4222-8222-222222222222';
  const paper1 = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';
  const deletedFolder = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb';

  const baseState = {
    ...createEmptyWorkspaceState(USER_A),
    activeWorkspaceId: ws2,
    workspaces: [
      {
        id: ws1,
        name: 'Workspace One',
        description: 'First',
        color: 'blue' as const,
        pinned: false,
        folders: ['Core Literature', 'Old Folder'],
        folderItems: [
          { id: 'f1', workspaceId: ws1, name: 'Core Literature', isDefault: true, sortOrder: 0 },
          { id: deletedFolder, workspaceId: ws1, name: 'Old Folder', isDefault: false, sortOrder: 1 },
        ],
        paperFolders: { [paper1]: deletedFolder },
        paperReadingStatuses: { [paper1]: 'to_read' as const },
        paperNotesMap: {},
        paperIds: [paper1],
        tasks: [],
        notes: 'WS1 note',
        preferences: {},
        createdAt: '2026-12-05T00:00:00Z',
        isBackendSynced: true,
      },
      {
        id: ws2,
        name: 'Workspace Two',
        description: 'Second',
        color: 'purple' as const,
        pinned: true,
        folders: ['Core Literature'],
        folderItems: [{ id: 'f2', workspaceId: ws2, name: 'Core Literature', isDefault: true, sortOrder: 0 }],
        paperFolders: {},
        paperReadingStatuses: {},
        paperNotesMap: {},
        paperIds: [],
        tasks: [],
        notes: 'WS2 note',
        preferences: {},
        createdAt: '2026-12-05T00:00:00Z',
        isBackendSynced: true,
      },
    ],
  };

  // Stale response arriving for ws1 while user switched to ws2 must be ignored
  const afterStaleWs1 = applyCloudOrganizerBundle(baseState, {
    workspaceId: ws1,
    activeWorkspaceId: ws2,
    aborted: false,
    cloudWorkspace: baseState.workspaces[0],
    folders: [],
    paperIds: [],
    paperFolders: {},
    paperReadingStatuses: { [paper1]: 'completed' },
    paperNotesMap: { [paper1]: 'Stale leak' },
    tasks: [],
  });
  assert.equal(afterStaleWs1, baseState);

  // Active response for ws1 updates authoritative folder assignments (deleted folder is cleared -> Unfiled)
  const afterFreshWs1 = applyCloudOrganizerBundle(
    { ...baseState, activeWorkspaceId: ws1 },
    {
      workspaceId: ws1,
      activeWorkspaceId: ws1,
      cloudWorkspace: { ...baseState.workspaces[0], notes: 'Updated WS1 note' },
      folders: [{ id: 'f1', workspaceId: ws1, name: 'Core Literature', isDefault: true, sortOrder: 0 }],
      paperIds: [paper1],
      paperFolders: {},
      paperReadingStatuses: { [paper1]: 'reading' },
      paperNotesMap: { [paper1]: 'Authoritative note' },
      tasks: [{ id: 'ms-1', title: 'Read survey', completed: false }],
    },
  );
  const updatedWs1 = afterFreshWs1.workspaces.find((w) => w.id === ws1)!;
  assert.equal(updatedWs1.notes, 'Updated WS1 note');
  assert.deepEqual(updatedWs1.paperFolders, {});
  assert.equal(updatedWs1.paperReadingStatuses?.[paper1], 'reading');
  assert.equal(updatedWs1.tasks.length, 1);
  // WS2 remains completely isolated
  assert.equal(afterFreshWs1.workspaces.find((w) => w.id === ws2)!.notes, 'WS2 note');
});

test('failed cloud read preserves existing workspace organizer state and returns explicit error', () => {
  const existing = {
    ...createEmptyWorkspaceState(USER_A),
    workspaces: [
      {
        id: 'ws-existing',
        name: 'Important Workspace',
        description: 'Keep intact on failure',
        color: 'emerald' as const,
        pinned: true,
        folders: ['Core Literature'],
        paperFolders: { 'p-1': 'Core Literature' },
        paperIds: ['p-1'],
        tasks: [{ id: 't-1', title: 'Milestone 1', completed: false }],
        notes: 'Crucial local cache',
        createdAt: '2026-12-05T00:00:00Z',
      },
    ],
  };

  const result = resolveCloudReadFailure(
    existing,
    new Error('503 Cloud database unreachable'),
    'Fallback message',
  );
  assert.equal(result.state, existing);
  assert.equal(result.state.workspaces.length, 1);
  assert.equal(result.state.workspaces[0].notes, 'Crucial local cache');
  assert.equal(result.errorMessage, '503 Cloud database unreachable');
});

test('legacy scratchpad migration is idempotent, user-scoped, and never copies into multiple workspaces', async () => {
  const storage = createMemoryStorage({
    [`researchgraph:${USER_A}:scratchpad`]: 'User A private synthesis note',
    [`researchgraph:${USER_B}:scratchpad`]: 'User B separate note',
    researchgraph_scratchpad: 'Unscoped global note must be ignored',
  });

  const savedCalls: Array<{ wsId: string; notes: string }> = [];
  const res1 = await migrateLegacyWorkspaceDataOnce({
    userId: USER_A,
    cloudWorkspaces: [
      { id: 'ws-a1', notes: '' },
      { id: 'ws-a2', notes: '' },
    ],
    saveWorkspaceNotes: async (wsId, notes) => {
      savedCalls.push({ wsId, notes });
    },
    storage,
  });

  assert.equal(res1.migrated, true);
  assert.equal(res1.migratedWorkspaceId, 'ws-a1');
  // Copied ONLY into primary workspace, never duplicated into ws-a2
  assert.deepEqual(savedCalls, [{ wsId: 'ws-a1', notes: 'User A private synthesis note' }]);

  // Repeat call on next login/refresh is idempotent
  const res2 = await migrateLegacyWorkspaceDataOnce({
    userId: USER_A,
    cloudWorkspaces: [
      { id: 'ws-a1', notes: 'User A private synthesis note' },
      { id: 'ws-a2', notes: '' },
    ],
    saveWorkspaceNotes: async (wsId, notes) => {
      savedCalls.push({ wsId, notes });
    },
    storage,
  });
  assert.equal(res2.migrated, false);
  assert.equal(res2.reason, 'already_migrated');
  assert.equal(savedCalls.length, 1);

  // User B gets only User B's scratchpad, never User A's, and won't overwrite existing cloud notes
  const bCalls: Array<{ wsId: string; notes: string }> = [];
  const resB = await migrateLegacyWorkspaceDataOnce({
    userId: USER_B,
    cloudWorkspaces: [{ id: 'ws-b1', notes: 'Existing cloud B note' }],
    saveWorkspaceNotes: async (wsId, notes) => {
      bCalls.push({ wsId, notes });
    },
    storage,
  });
  assert.equal(resB.migrated, false);
  assert.equal(resB.reason, 'cloud_notes_present');
  assert.equal(bCalls.length, 0);
});

test('private PDF upload FormData builder, status lifecycle, and authenticated preview paths', () => {
  const blob = new Blob([new Uint8Array([37, 80, 68, 70, 45])], { type: 'application/pdf' });
  const form = buildPrivateUploadFormData({
    file: blob,
    fileName: 'private_paper.pdf',
    title: 'Private Study',
    authors: 'Ada Lovelace',
    publicationYear: '2026',
    externalId: '10.1000/test-doi',
    folderId: '33333333-3333-4333-8333-333333333333',
  });

  // Never includes client-supplied owner_id or storage_path
  assert.equal(form.has('file'), true);
  assert.equal(form.get('title'), 'Private Study');
  assert.equal(form.get('authors'), 'Ada Lovelace');
  assert.equal(form.get('publication_year'), '2026');
  assert.equal(form.get('external_id'), '10.1000/test-doi');
  assert.equal(form.get('folder_id'), '33333333-3333-4333-8333-333333333333');
  assert.equal(form.has('owner_id'), false);
  assert.equal(form.has('storage_path'), false);

  // Never claims 'indexed' until backend confirms ready/indexed
  assert.equal(resolveUploadLifecyclePhase(undefined, 'uploaded'), 'uploaded');
  assert.equal(resolveUploadLifecyclePhase('downloading', undefined), 'processing');
  assert.equal(resolveUploadLifecyclePhase('extracting', undefined), 'processing');
  assert.equal(resolveUploadLifecyclePhase('indexing', undefined), 'processing');
  assert.equal(resolveUploadLifecyclePhase('ready', undefined), 'indexed');
  assert.equal(resolveUploadLifecyclePhase('failed', undefined), 'failed');

  // PDF preview & download routes use authenticated backend endpoints without storage paths
  assert.equal(
    buildAuthorizedPdfPath('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', {
      workspaceId: '11111111-1111-4111-8111-111111111111',
      disposition: 'inline',
    }),
    '/api/workspaces/11111111-1111-4111-8111-111111111111/papers/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa/pdf?disposition=inline',
  );
  assert.equal(
    buildAuthorizedPdfPath('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', { disposition: 'attachment' }),
    '/api/papers/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa/pdf?disposition=attachment',
  );
});
