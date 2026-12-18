import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { performConfirmedAction } from '../src/lib/feedbackBehavior.ts';

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const readSource = (relativePath: string) => fs.readFileSync(path.join(REPO_ROOT, relativePath), 'utf8');

test('confirmation action executes once and resolves only after the async operation succeeds', async () => {
  const guard = { current: false };
  let calls = 0;
  const result = await performConfirmedAction(guard, async () => { calls += 1; }, () => assert.fail('Unexpected failure'));
  assert.equal(result, true);
  assert.equal(calls, 1);
  assert.equal(guard.current, false);
});

test('confirmation action blocks duplicate submissions while a request is pending', async () => {
  const guard = { current: false };
  let finish!: () => void;
  let calls = 0;
  const first = performConfirmedAction(guard, () => new Promise<void>(resolve => { calls += 1; finish = resolve; }), () => undefined);
  const second = await performConfirmedAction(guard, async () => { calls += 1; }, () => undefined);
  assert.equal(second, false);
  assert.equal(calls, 1);
  finish();
  assert.equal(await first, true);
  assert.equal(guard.current, false);
});

test('failed confirmation action reports failure and does not run post-success mutation code', async () => {
  const guard = { current: false };
  let changedState = false;
  let reported: unknown;
  const result = await performConfirmedAction(guard, async () => { throw new Error('Delete failed'); }, error => { reported = error; });
  if (result) changedState = true;
  assert.equal(result, false);
  assert.equal(changedState, false);
  assert.equal((reported as Error).message, 'Delete failed');
  assert.equal(guard.current, false);
});

test('application confirmations replace browser confirm and include dialog accessibility and keyboard behavior', () => {
  const sourceFiles = ['src/features/chat/ChatPage.tsx', 'src/features/history/HistoryPage.tsx', 'src/components/SettingsModal.tsx', 'src/features/workspace/WorkspacesPage.tsx'];
  for (const file of sourceFiles) {
    const source = readSource(file);
    assert.doesNotMatch(source, /window\.confirm\s*\(/, `${file} still uses a native confirmation`);
  }
  const feedback = readSource('src/context/FeedbackContext.tsx');
  assert.match(feedback, /role="alertdialog"/);
  assert.match(feedback, /aria-modal="true"/);
  assert.match(feedback, /event\.key === 'Escape'/);
  assert.match(feedback, /focusable\[0\]/);
  assert.match(feedback, /opener\.current/);
  assert.match(feedback, /disabled=\{confirming\}/);
  assert.match(feedback, /useReducedMotion\(\)/);
  assert.match(feedback, /setConfirmRequest\(request\)/);
  assert.match(feedback, /onCancel=\{onCancel\}/);
  assert.match(feedback, /const closeConfirm = useCallback\(\(confirmed: boolean\)/);
  const closeBody = feedback.slice(feedback.indexOf('const closeConfirm'), feedback.indexOf('const confirm ='));
  assert.doesNotMatch(closeBody, /request\.onConfirm/);
});

test('session deletion waits for API success before changing the list or announcing success', () => {
  const chatPage = readSource('src/features/chat/ChatPage.tsx');
  const deletion = chatPage.slice(chatPage.indexOf('const remove = async'), chatPage.indexOf('const filteredSessions'));
  assert.ok(deletion.indexOf('await deleteResearchSession(session.id)') < deletion.indexOf('setSessions(next)'));
  assert.ok(deletion.indexOf('await deleteResearchSession(session.id)') < deletion.indexOf("title: 'Research session deleted'"));
  assert.match(deletion, /onConfirm: async/);
});

test('notification viewport supports type, icon, identifier, duration, dismissal, pause, and reduced motion', () => {
  const feedback = readSource('src/context/FeedbackContext.tsx');
  const store = readSource('src/context/feedbackStore.ts');
  assert.match(store, /'success' \| 'error' \| 'info' \| 'warning'/);
  assert.match(store, /icon\?: ReactNode/);
  assert.match(store, /duration\?: number/);
  assert.match(store, /id: string/);
  assert.match(feedback, /dismissNotification/);
  assert.match(feedback, /window\.setTimeout\(\(\) => dismiss\(notification\.id\)/);
  assert.match(feedback, /aria-label="Dismiss notification"/);
  assert.match(feedback, /onMouseEnter=\{\(\) => setPaused\(true\)\}/);
  assert.match(feedback, /onFocusCapture=\{\(\) => setPaused\(true\)\}/);
  assert.match(feedback, /animationPlayState: paused \? 'paused' : 'running'/);
  assert.match(readSource('src/index.css'), /@media \(prefers-reduced-motion: reduce\)[\s\S]*?\.rg-notification-progress/);
});

test('the app mounts one feedback viewport in the authenticated layout and shares its provider above AppContext', () => {
  const app = readSource('src/App.tsx');
  const main = readSource('src/main.tsx');
  assert.equal((app.match(/<FeedbackViewport \/>/g) || []).length, 1);
  assert.ok(app.indexOf('<FeedbackViewport />') < app.indexOf('export const App ='));
  assert.ok(main.indexOf('<FeedbackProvider>') < main.indexOf('<AppProvider>'));
});

test('workspace and paper success notifications are emitted only after their server mutations resolve', () => {
  const appContext = readSource('src/context/AppContext.tsx');
  const createWorkspace = appContext.slice(appContext.indexOf('const createUserWorkspace'), appContext.indexOf('const updateWorkspaceMeta'));
  assert.ok(createWorkspace.indexOf('await apiCreateWorkspace(') < createWorkspace.indexOf("title: 'Workspace created'"));
  const addPaper = appContext.slice(appContext.indexOf('const addPaperToWorkspaceState'), appContext.indexOf('const removePaperFromWorkspaceState'));
  assert.ok(addPaper.indexOf('await apiAddPaperToWorkspace(') < addPaper.indexOf("title: 'Paper added to workspace'"));
  const removePaper = appContext.slice(appContext.indexOf('const removePaperFromWorkspaceState'), appContext.indexOf('const setChatScope'));
  assert.ok(removePaper.indexOf('await apiRemovePaperFromWorkspace(') < removePaper.indexOf("title: 'Paper removed'"));
});
