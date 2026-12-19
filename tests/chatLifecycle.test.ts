import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import {
  classifyChatFailure,
  createOptimisticExchange,
  getAssistantBadgeLabel,
  getPendingStatusText,
  markExchangeFailed,
  reconcileServerMessagesAfterFailure,
  reconcileSuccessExchange,
} from '../src/features/chat/chatLifecycle.ts';

const chatPageSource = readFileSync(new URL('../src/features/chat/ChatPage.tsx', import.meta.url), 'utf8');

const makeMsg = (overrides: Record<string, unknown> = {}) => ({
  id: 'msg-1',
  session_id: 'session-1',
  role: 'user' as const,
  content: 'Prior question',
  answer_type: null,
  citations: [],
  graph_evidence: [],
  related_concepts: [],
  scoped_paper_ids: [],
  created_at: '2026-12-19T10:00:00Z',
  ...overrides,
});

test('1 & 2. Optimistic exchange immediately adds user question and scope-aware searching indicator', () => {
  assert.equal(getPendingStatusText('workspace'), 'Searching your workspace...');
  assert.equal(getPendingStatusText('library'), 'Searching your research library...');
  assert.equal(getPendingStatusText('selected'), 'Searching the selected papers...');
  assert.equal(getPendingStatusText('general'), 'Preparing a general research answer...');

  const exchange = createOptimisticExchange('s1', 'How many papers are in my workspace?', 'workspace', {
    requestId: '1',
    nowIso: '2026-12-19T12:00:00Z',
  });
  assert.equal(exchange.tempUserMessage.role, 'user');
  assert.equal(exchange.tempUserMessage.content, 'How many papers are in my workspace?');
  assert.equal(exchange.tempAssistantMessage.role, 'assistant');
  assert.equal(exchange.tempAssistantMessage.pending, true);
  assert.equal(exchange.tempAssistantMessage.content, 'Searching your workspace...');
  assert.equal(getAssistantBadgeLabel(exchange.tempAssistantMessage), 'Searching');
});

test('3. Successful API response replaces temporary messages without duplicating older history', () => {
  const olderUser = makeMsg({ id: 'u0', role: 'user', content: 'Earlier question' });
  const olderAsst = makeMsg({ id: 'a0', role: 'assistant', content: 'Earlier answer', answer_type: 'grounded_generation' });
  const { tempUserId, tempAssistantId, tempUserMessage, tempAssistantMessage } = createOptimisticExchange(
    'session-1',
    'New question',
    'workspace',
    { requestId: '2' },
  );

  const serverUser = makeMsg({ id: 'u1', role: 'user', content: 'New question' });
  const serverAsst = makeMsg({ id: 'a1', role: 'assistant', content: 'New grounded answer', answer_type: 'grounded_generation' });

  const reconciled = reconcileSuccessExchange(
    [olderUser, olderAsst, tempUserMessage, tempAssistantMessage],
    tempUserId,
    tempAssistantId,
    serverUser,
    serverAsst,
  );
  assert.deepEqual(reconciled.map(m => m.id), ['u0', 'a0', 'u1', 'a1']);
  assert.equal(reconciled[2].content, 'New question');
  assert.equal(reconciled[3].content, 'New grounded answer');
  assert.equal(getAssistantBadgeLabel(reconciled[3]), 'Grounded answer');
});

test('4, 5 & 6. Failed API response preserves prior messages, user question, and adds Retry error bubble', () => {
  const olderUser = makeMsg({ id: 'u0', role: 'user', content: 'Earlier question' });
  const olderAsst = makeMsg({ id: 'a0', role: 'assistant', content: 'Earlier answer', answer_type: 'retrieval_only' });
  const { tempAssistantId, tempUserMessage, tempAssistantMessage } = createOptimisticExchange(
    'session-1',
    'Explain RAG vs GraphRAG',
    'workspace',
    { requestId: '3' },
  );

  const failedList = markExchangeFailed(
    [olderUser, olderAsst, tempUserMessage, tempAssistantMessage],
    tempAssistantId,
    'Explain RAG vs GraphRAG',
    new Error('Vector retrieval failed. Confirm Supabase PostgreSQL pgvector is available.'),
  );
  assert.equal(failedList.length, 4);
  assert.equal(failedList[0].id, 'u0');
  assert.equal(failedList[1].id, 'a0');
  assert.equal(failedList[2].content, 'Explain RAG vs GraphRAG');
  assert.equal(failedList[3].failed, true);
  assert.equal(failedList[3].answer_type, 'error');
  assert.equal(failedList[3].failureCategory, 'retrieval');
  assert.equal(failedList[3].retryQuestion, 'Explain RAG vs GraphRAG');
  assert.equal(getAssistantBadgeLabel(failedList[3]), 'Answer unavailable');
  assert.notEqual(getAssistantBadgeLabel(failedList[3]), 'Grounded answer');
});

test('Failure classification distinguishes auth, provider, retrieval, and network errors safely', () => {
  assert.equal(classifyChatFailure(new Error('HTTP 401 Unauthorized')).category, 'auth');
  assert.equal(classifyChatFailure(new Error('Gemini API quota exceeded (429)')).category, 'provider');
  assert.equal(classifyChatFailure(new Error('Failed to fetch')).category, 'network');
  assert.equal(classifyChatFailure(new Error('Supabase pgvector retrieval failed')).category, 'retrieval');
  assert.equal(classifyChatFailure(new Error('Unexpected internal error')).category, 'unknown');
});

test('7 & 10. Retry success and failure reconciliation avoid duplicate messages', () => {
  const { tempUserId, tempAssistantId, tempUserMessage, tempAssistantMessage } = createOptimisticExchange(
    'session-1',
    'Compare methods',
    'library',
    { requestId: '4' },
  );
  const localFailed = markExchangeFailed(
    [tempUserMessage, tempAssistantMessage],
    tempAssistantId,
    'Compare methods',
    new Error('Failed to fetch'),
  );
  const localFailureAssistant = localFailed[1];

  // Case A: Server persisted BOTH user message and assistant error message
  const serverPersistedUser = makeMsg({ id: 'srv-u1', role: 'user', content: 'Compare methods' });
  const serverPersistedErr = makeMsg({
    id: 'srv-a1',
    role: 'assistant',
    content: 'Your question has been saved, but retrieval failed.',
    answer_type: 'error',
  });
  const reconciledWithServerErr = reconcileServerMessagesAfterFailure(
    localFailed,
    [serverPersistedUser, serverPersistedErr],
    {
      tempUserId,
      tempAssistantId,
      question: 'Compare methods',
      localFailureAssistant,
      localUserMessage: tempUserMessage,
    },
  );
  assert.deepEqual(reconciledWithServerErr.map(m => m.id), ['srv-u1', 'srv-a1']);
  assert.equal(reconciledWithServerErr[1].retryQuestion, 'Compare methods');
  assert.equal(reconciledWithServerErr[1].failed, true);

  // Case B: Server only persisted user message (no assistant error row yet)
  const reconciledUserOnly = reconcileServerMessagesAfterFailure(
    localFailed,
    [serverPersistedUser],
    {
      tempUserId,
      tempAssistantId,
      question: 'Compare methods',
      localFailureAssistant,
      localUserMessage: tempUserMessage,
    },
  );
  assert.equal(reconciledUserOnly.length, 2);
  assert.equal(reconciledUserOnly[0].id, 'srv-u1');
  assert.equal(reconciledUserOnly[1].id, tempAssistantId);

  // Case C: Server returned empty (unreachable/outage) — preserve local exchange
  const reconciledOffline = reconcileServerMessagesAfterFailure(
    localFailed,
    [],
    {
      tempUserId,
      tempAssistantId,
      question: 'Compare methods',
      localFailureAssistant,
      localUserMessage: tempUserMessage,
    },
  );
  assert.equal(reconciledOffline.length, 2);
  assert.equal(reconciledOffline[0].content, 'Compare methods');
  assert.equal(reconciledOffline[1].failed, true);
});

test('8 & 9. Stop/cancel preserves submitted question and ChatPage guards against stale session responses', () => {
  const { tempAssistantId, tempUserMessage, tempAssistantMessage } = createOptimisticExchange(
    'session-1',
    'Long running query',
    'workspace',
    { requestId: '5' },
  );
  const cancelledList = markExchangeFailed(
    [tempUserMessage, tempAssistantMessage],
    tempAssistantId,
    'Long running query',
    null,
    { cancelled: true },
  );
  assert.equal(cancelledList[0].content, 'Long running query');
  assert.equal(cancelledList[1].failureCategory, 'cancelled');
  assert.equal(cancelledList[1].retryQuestion, 'Long running query');
  assert.match(cancelledList[1].content, /stopped/i);

  // Static contract checks on ChatPage.tsx
  assert.match(chatPageSource, /activeRequestIdRef/);
  assert.match(chatPageSource, /selectedIdRef\.current !== sessionId/);
  assert.match(chatPageSource, /reconcileSuccessExchange/);
  assert.match(chatPageSource, /reconcileServerMessagesAfterFailure/);
  assert.match(chatPageSource, /Retry/);
  assert.match(chatPageSource, /animate-bounce/);
  assert.match(chatPageSource, /getAssistantBadgeLabel/);
});
