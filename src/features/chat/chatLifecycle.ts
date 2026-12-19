import type { ResearchChatMessage, ResearchChatSession } from '../../services/api';

export type ChatFailureCategory = 'retrieval' | 'auth' | 'provider' | 'network' | 'cancelled' | 'unknown';

export type ChatMessageItem = ResearchChatMessage & {
  pending?: boolean;
  failed?: boolean;
  retryQuestion?: string;
  failureCategory?: ChatFailureCategory;
  isOptimistic?: boolean;
};

type ScopeMode = ResearchChatSession['scope_mode'];

export const getPendingStatusText = (scopeMode: ScopeMode, isRetry = false): string => {
  if (isRetry) {
    switch (scopeMode) {
      case 'workspace':
        return 'Retrying search in your workspace...';
      case 'library':
        return 'Retrying search in your research library...';
      case 'selected':
        return 'Retrying search in the selected papers...';
      case 'general':
        return 'Retrying your general research answer...';
      default:
        return 'Retrying your research answer...';
    }
  }
  switch (scopeMode) {
    case 'workspace':
      return 'Searching your workspace...';
    case 'library':
      return 'Searching your research library...';
    case 'selected':
      return 'Searching the selected papers...';
    case 'general':
      return 'Preparing a general research answer...';
    default:
      return 'Searching your research sources...';
  }
};

export const getAssistantBadgeLabel = (message: ChatMessageItem): string => {
  if (message.role === 'user') return 'You';
  if (message.pending) return 'Searching';
  if (message.failed || message.answer_type === 'error') return 'Answer unavailable';
  if (message.answer_type === 'general_knowledge') return 'General Knowledge · Not grounded';
  if (message.answer_type === 'retrieval_only') return 'Retrieval only';
  if (message.answer_type === 'insufficient_context') return 'Insufficient evidence';
  return 'Grounded answer';
};

export const createOptimisticExchange = (
  sessionId: string,
  question: string,
  scopeMode: ScopeMode,
  options: {
    requestId: string;
    isRetry?: boolean;
    scopedPaperIds?: string[];
    nowIso?: string;
  },
): {
  tempUserId: string;
  tempAssistantId: string;
  tempUserMessage: ChatMessageItem;
  tempAssistantMessage: ChatMessageItem;
} => {
  const createdAt = options.nowIso || new Date().toISOString();
  const tempUserId = `temp-user-${options.requestId}`;
  const tempAssistantId = `temp-assistant-${options.requestId}`;
  const scopedPaperIds = options.scopedPaperIds || [];

  const tempUserMessage: ChatMessageItem = {
    id: tempUserId,
    session_id: sessionId,
    role: 'user',
    content: question,
    answer_type: null,
    citations: [],
    graph_evidence: [],
    related_concepts: [],
    scoped_paper_ids: scopedPaperIds,
    created_at: createdAt,
    isOptimistic: true,
  };

  const tempAssistantMessage: ChatMessageItem = {
    id: tempAssistantId,
    session_id: sessionId,
    role: 'assistant',
    content: getPendingStatusText(scopeMode, Boolean(options.isRetry)),
    answer_type: 'pending',
    citations: [],
    graph_evidence: [],
    related_concepts: [],
    scoped_paper_ids: scopedPaperIds,
    created_at: createdAt,
    pending: true,
    isOptimistic: true,
  };

  return { tempUserId, tempAssistantId, tempUserMessage, tempAssistantMessage };
};

export const reconcileSuccessExchange = (
  messages: ChatMessageItem[],
  tempUserId: string,
  tempAssistantId: string,
  serverUserMessage: ResearchChatMessage,
  serverAssistantMessage: ResearchChatMessage,
): ChatMessageItem[] => {
  const serverIds = new Set([serverUserMessage.id, serverAssistantMessage.id]);
  let replacedUser = false;
  let replacedAssistant = false;
  const next: ChatMessageItem[] = [];

  for (const item of messages) {
    if (item.id === tempUserId) {
      if (!replacedUser) {
        next.push(serverUserMessage);
        replacedUser = true;
      }
      continue;
    }
    if (item.id === tempAssistantId) {
      if (!replacedAssistant) {
        next.push(serverAssistantMessage);
        replacedAssistant = true;
      }
      continue;
    }
    if (serverIds.has(item.id)) continue;
    next.push(item);
  }

  if (!replacedUser) next.push(serverUserMessage);
  if (!replacedAssistant) next.push(serverAssistantMessage);
  return next;
};

export const classifyChatFailure = (error: unknown): {
  category: ChatFailureCategory;
  message: string;
  recoverable: boolean;
} => {
  const raw = error instanceof Error ? error.message : String(error || '');
  const lower = raw.toLowerCase();

  if (
    /\b(401|403)\b|unauthorized|forbidden|sign in|session expired|invalid token|not authenticated|authentication/.test(lower)
  ) {
    return {
      category: 'auth',
      message: 'Your question could not be answered because your session or access authorization could not be verified. Please sign in again and retry.',
      recoverable: true,
    };
  }

  if (
    /gemini|ai provider|llm|api key|quota|rate limit|\b429\b|temporarily unavailable|overloaded/.test(lower)
  ) {
    return {
      category: 'provider',
      message: 'Your question has been saved, but the AI answer provider is temporarily unavailable. Your conversation is preserved. Please try again.',
      recoverable: true,
    };
  }

  if (
    /failed to fetch|networkerror|network error|offline|timed out|timeout|econnrefused|unable to reach|fetch/.test(lower)
  ) {
    return {
      category: 'network',
      message: "I couldn't reach the research server. Your question is still shown here and your conversation is preserved. Please check your connection and try again.",
      recoverable: true,
    };
  }

  if (
    /vector|pgvector|supabase|neo4j|chromadb|knowledge graph|retrieval|indexed|evidence|database/.test(lower)
  ) {
    return {
      category: 'retrieval',
      message: "Your question has been saved, but I couldn't retrieve the required research evidence. Your conversation is preserved. Please try again.",
      recoverable: true,
    };
  }

  return {
    category: 'unknown',
    message: "Your question has been saved, but I couldn't complete this response. Your conversation is preserved. Please try again.",
    recoverable: true,
  };
};

export const markExchangeFailed = (
  messages: ChatMessageItem[],
  tempAssistantId: string,
  question: string,
  error: unknown,
  options: { cancelled?: boolean } = {},
): ChatMessageItem[] => {
  const info = options.cancelled
    ? {
        category: 'cancelled' as ChatFailureCategory,
        message: 'Response generation was stopped. Your question is preserved in this conversation.',
        recoverable: true,
      }
    : classifyChatFailure(error);

  return messages.map(item => {
    if (item.id !== tempAssistantId) return item;
    return {
      ...item,
      content: info.message,
      answer_type: 'error',
      pending: false,
      failed: true,
      failureCategory: info.category,
      retryQuestion: info.recoverable ? question : undefined,
    };
  });
};

export const reconcileServerMessagesAfterFailure = (
  localMessages: ChatMessageItem[],
  serverMessages: ResearchChatMessage[],
  options: {
    tempUserId: string;
    tempAssistantId: string;
    question: string;
    localFailureAssistant: ChatMessageItem;
    localUserMessage: ChatMessageItem;
  },
): ChatMessageItem[] => {
  const serverIds = new Set(serverMessages.map(m => m.id));
  const merged: ChatMessageItem[] = serverMessages.map(msg => ({ ...msg }));

  // Ensure server-persisted error assistant messages carry retryQuestion when matching the latest question.
  const latestUserIdx = [...merged].reverse().findIndex(m => m.role === 'user' && m.content.trim() === options.question.trim());
  const actualUserIdx = latestUserIdx === -1 ? -1 : merged.length - 1 - latestUserIdx;

  const hasMatchingServerUser = actualUserIdx !== -1;
  const serverErrorAfterUser = hasMatchingServerUser
    ? merged.slice(actualUserIdx + 1).find(m => m.role === 'assistant' && m.answer_type === 'error')
    : undefined;

  if (serverErrorAfterUser) {
    return merged.map(item =>
      item.id === serverErrorAfterUser.id
        ? {
            ...item,
            failed: true,
            pending: false,
            failureCategory: options.localFailureAssistant.failureCategory,
            retryQuestion: options.question,
          }
        : item,
    );
  }

  // Keep local optimistic entries that haven't appeared on the server (e.g., network/DB outage)
  // without duplicating already-persisted messages.
  for (const localItem of localMessages) {
    if (localItem.id === options.tempUserId) continue;
    if (localItem.id === options.tempAssistantId) continue;
    if (!localItem.isOptimistic) continue;
    if (!serverIds.has(localItem.id)) {
      merged.push(localItem);
    }
  }

  if (!hasMatchingServerUser) {
    merged.push(options.localUserMessage);
  }
  merged.push(options.localFailureAssistant);
  return merged;
};
