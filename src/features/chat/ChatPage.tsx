import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { BookOpen, FileText, MessageSquare, Pin, Plus, Search, Send, Trash2 } from 'lucide-react';
import { useApp } from '../../context/AppContext';
import { useFeedback } from '../../context/feedbackStore';
import { askResearchSession, createResearchSession, deleteResearchSession, listResearchMessages, listResearchSessions, updateResearchSession, type ResearchChatMessage, type ResearchChatSession } from '../../services/api';

type Scope = ResearchChatSession['scope_mode'];
const scopeLabel: Record<Scope, string> = { workspace: 'Workspace', library: 'All My Library', selected: 'Selected Papers', general: 'General Knowledge' };

export const ChatPage: React.FC = () => {
  const { allPapers, workspaces, setSelectedPaperId, setActivePage } = useApp();
  const { confirm, notify } = useFeedback();
  const [sessions, setSessions] = useState<ResearchChatSession[]>([]);
  const [selected, setSelected] = useState<ResearchChatSession | null>(null);
  const [messages, setMessages] = useState<ResearchChatMessage[]>([]);
  const [papersInScope, setPapersInScope] = useState<string[]>([]);
  const [filter, setFilter] = useState('');
  const [question, setQuestion] = useState('');
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const [tab, setTab] = useState<'sessions' | 'chat' | 'evidence'>('chat');
  const [activeMessage, setActiveMessage] = useState<string | null>(null);
  const controller = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const selectedIdRef = useRef<string | null>(null);
  useEffect(() => { selectedIdRef.current = selected?.id || null; }, [selected?.id]);

  const loadSessions = useCallback(async (signal?: AbortSignal) => {
    setLoading(true); setError('');
    try {
      const result = await listResearchSessions(signal); setSessions(result.sessions);
      const resumeId = sessionStorage.getItem('researchgraph.resumeSessionId');
      const resumed = resumeId ? result.sessions.find(item => item.id === resumeId) : undefined;
      if (resumed) sessionStorage.removeItem('researchgraph.resumeSessionId');
      setSelected(current => resumed || (current && result.sessions.some(item => item.id === current.id) ? result.sessions.find(item => item.id === current.id)! : null));
    } catch (cause) { if (!signal?.aborted) setError(cause instanceof Error ? cause.message : 'Could not load sessions.'); }
    finally { if (!signal?.aborted) setLoading(false); }
  }, []);
  useEffect(() => { const abort = new AbortController(); void loadSessions(abort.signal); return () => { abort.abort(); controller.current?.abort(); }; }, [loadSessions]);
  const selectedSessionId = selected?.id;
  useEffect(() => {
    if (!selectedSessionId) { setMessages([]); return; }
    const abort = new AbortController(); controller.current?.abort(); setMessages([]); setActiveMessage(null); setError('');
    void listResearchMessages(selectedSessionId, abort.signal).then(result => { setMessages(result.messages); setActiveMessage([...result.messages].reverse().find(m => m.role === 'assistant')?.id || null); }).catch(cause => { if (!abort.signal.aborted) setError(cause instanceof Error ? cause.message : 'Could not load this conversation.'); });
    return () => abort.abort();
  }, [selectedSessionId]);
  useEffect(() => { bottom.current?.scrollIntoView({ behavior: 'smooth' }); }, [messages.length]);

  const activeEvidence = useMemo(() => messages.find(message => message.id === activeMessage) || null, [messages, activeMessage]);
  const workspaceName = workspaces.find(item => item.id === selected?.workspace_id)?.name;
  const createSession = async () => {
    setError('');
    try {
      const created = await createResearchSession({ title: 'New Research Session', scope_mode: 'library', scoped_paper_ids: [], pinned: false });
      setSessions(list => [created, ...list]); setSelected(created); setTab('chat');
      notify({ type: 'success', title: 'Research session created', description: 'Your new conversation is ready.' });
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not create a session.'); }
  };
  const changeScope = async (scope_mode: Scope) => {
    if (!selected) return;
    const patch: Partial<ResearchChatSession> = { scope_mode, workspace_id: null, scoped_paper_ids: [] };
    if (scope_mode === 'workspace') patch.workspace_id = workspaces[0]?.id || null;
    if (scope_mode === 'selected') patch.scoped_paper_ids = papersInScope;
    try { const next = await updateResearchSession(selected.id, patch); setSelected(next); setSessions(list => list.map(item => item.id === next.id ? next : item)); setPapersInScope(next.scoped_paper_ids || []); notify({ type: 'success', title: 'Session scope updated', description: 'The sources for this conversation were updated.' }); }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not update session scope.'); }
  };
  const submit = async (event?: React.FormEvent) => {
    event?.preventDefault(); const text = question.trim(); if (!text || !selected || sending) return;
    setSending(true); setError(''); const abort = new AbortController(); controller.current = abort;
    try {
      setQuestion('');
      const result = await askResearchSession(selected.id, text, abort.signal);
      if (abort.signal.aborted || selected?.id !== result.session.id) return;
      setMessages(list => [...list, result.user_message, result.assistant_message]); setActiveMessage(result.assistant_message.id);
      setSelected(result.session); setSessions(list => list.map(item => item.id === result.session.id ? result.session : item));
    } catch (cause) { if (!abort.signal.aborted) setError(cause instanceof Error ? cause.message : 'The answer could not be saved. Your question remains in this session if it was accepted.'); }
    finally {
      if (controller.current === abort) controller.current = null;
      if (abort.signal.aborted && selectedIdRef.current === selected.id) {
        void listResearchMessages(selected.id).then(result => setMessages(result.messages)).catch(() => undefined);
      }
      setSending(false);
    }
  };
  const rename = async (session: ResearchChatSession) => { const title = window.prompt('Session title', session.title)?.trim(); if (!title || title === session.title) return;
    try { const next = await updateResearchSession(session.id, { title }); setSessions(list => list.map(item => item.id === next.id ? next : item)); if (selected?.id === next.id) setSelected(next); notify({ type: 'success', title: 'Session renamed', description: `This conversation is now “${next.title}”.` }); }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not rename session.'); }
  };
  const togglePin = async (session: ResearchChatSession) => { try { const next = await updateResearchSession(session.id, { pinned: !session.pinned }); setSessions(list => [...list.map(item => item.id === next.id ? next : item)].sort((a,b) => Number(b.pinned)-Number(a.pinned) || b.updated_at.localeCompare(a.updated_at))); notify({ type: 'success', title: next.pinned ? 'Session pinned' : 'Session unpinned' }); }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not update pin.'); } };
  const remove = async (session: ResearchChatSession) => {
    await confirm({
      title: 'Delete this research session?',
      description: `“${session.title}” and its conversation will be permanently removed. This cannot be undone.`,
      confirmLabel: 'Delete session',
      variant: 'destructive',
      onConfirm: async () => {
        await deleteResearchSession(session.id);
        const next = sessions.filter(item => item.id !== session.id);
        setSessions(next);
        if (selected?.id === session.id) setSelected(next[0] || null);
        notify({ type: 'success', title: 'Research session deleted', description: 'The conversation was removed.' });
      },
    });
  };
  const filteredSessions = sessions.filter(item => item.title.toLowerCase().includes(filter.toLowerCase()));
  const scopeDescription = selected?.scope_mode === 'workspace' ? `Only papers in ${workspaceName || 'this workspace'} are searched.` : selected?.scope_mode === 'library' ? 'Searches your complete authorized research library.' : selected?.scope_mode === 'selected' ? 'Only the selected papers are searched.' : 'General response without indexed-library evidence.';
  const panel = (name: 'sessions' | 'chat' | 'evidence') => tab === name ? 'flex' : 'hidden xl:flex';

  return <div className="h-[calc(100vh-64px)] min-h-[560px] w-full overflow-hidden p-3 sm:p-4">
    <div className="mx-auto grid h-full max-w-[1700px] min-h-0 grid-cols-1 gap-3 xl:grid-cols-[230px_minmax(0,1fr)_320px]">
      <aside className={`${panel('sessions')} min-h-0 flex-col rounded-2xl border border-gray-200/80 bg-white/70 dark:border-white/10 dark:bg-[#0d1728]/80`}>
        <div className="border-b border-gray-200/70 p-4 dark:border-white/10"><div className="flex items-center justify-between"><h2 className="text-sm font-bold text-gray-900 dark:text-white">Research Sessions</h2><button onClick={() => void createSession()} className="rounded-lg p-2 text-blue-600 hover:bg-blue-50 dark:hover:bg-blue-500/10" title="New session"><Plus className="h-4 w-4" /></button></div><label className="relative mt-3 block"><Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-400" /><input value={filter} onChange={e => setFilter(e.target.value)} placeholder="Find sessions" className="w-full rounded-lg border border-gray-200 bg-white/80 py-2 pl-8 pr-2 text-xs dark:border-white/10 dark:bg-white/5" /></label></div>
        <div className="min-h-0 flex-1 overflow-y-auto p-2">{loading && !sessions.length ? <p className="p-3 text-xs text-gray-500">Loading sessions…</p> : filteredSessions.length ? filteredSessions.map(session => <div key={session.id} className={`group mb-1 rounded-xl p-2.5 ${selected?.id === session.id ? 'bg-blue-50 dark:bg-blue-500/10' : 'hover:bg-gray-100/70 dark:hover:bg-white/5'}`}><button onClick={() => { setSelected(session); setTab('chat'); }} className="w-full text-left"><span className="block truncate text-xs font-semibold text-gray-800 dark:text-gray-100">{session.title}</span><span className="mt-1 block text-[10px] text-gray-500">{scopeLabel[session.scope_mode]} · {new Date(session.updated_at).toLocaleDateString()}</span></button><div className="mt-1 flex gap-1 opacity-60 group-hover:opacity-100"><button onClick={() => void togglePin(session)} className="rounded p-1 hover:bg-white dark:hover:bg-white/10" title={session.pinned ? 'Unpin' : 'Pin'}><Pin className="h-3 w-3" /></button><button onClick={() => void rename(session)} className="rounded px-1 text-[10px] hover:bg-white dark:hover:bg-white/10">Rename</button><button onClick={() => void remove(session)} className="rounded p-1 text-gray-400 hover:text-red-600"><Trash2 className="h-3 w-3" /></button></div></div>) : <div className="p-4 text-center"><MessageSquare className="mx-auto h-6 w-6 text-gray-400" /><p className="mt-2 text-xs text-gray-500">No research sessions yet.</p><button onClick={() => void createSession()} className="mt-3 text-xs font-semibold text-blue-600">Create a session</button></div>}</div>
      </aside>

      <section className={`${panel('chat')} min-h-0 flex-col overflow-hidden rounded-2xl border border-gray-200/80 bg-white/75 dark:border-white/10 dark:bg-[#0d1728]/80`}>
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-gray-200/70 p-3 sm:p-4 dark:border-white/10"><div className="min-w-0"><div className="flex items-center gap-2"><BookOpen className="h-4 w-4 text-blue-600" /><h1 className="truncate text-sm font-bold text-gray-900 dark:text-white">{selected?.title || 'AI Research Assistant'}</h1></div><p className="mt-1 text-[11px] text-gray-500">{scopeDescription}</p></div><div className="flex items-center gap-2"><select aria-label="Research scope" disabled={!selected} value={selected?.scope_mode || 'library'} onChange={e => void changeScope(e.target.value as Scope)} className="max-w-[170px] rounded-lg border border-gray-200 bg-white px-2 py-1.5 text-xs dark:border-white/10 dark:bg-[#14233b]"><option value="workspace">Workspace</option><option value="library">All My Library</option><option value="selected">Selected Papers</option><option value="general">General Knowledge</option></select><button onClick={() => setTab('evidence')} className="rounded-lg border px-2 py-1.5 text-xs md:hidden">Evidence</button></div></header>
        {selected?.scope_mode === 'workspace' && <div className="flex items-center gap-2 border-b border-gray-200/70 px-4 py-2 dark:border-white/10"><span className="text-xs text-gray-500">Workspace</span><select aria-label="Workspace" value={selected.workspace_id || ''} onChange={e => void updateResearchSession(selected.id, { workspace_id: e.target.value }).then(next => { setSelected(next); setSessions(list => list.map(s => s.id === next.id ? next : s)); notify({ type: 'success', title: 'Session scope updated', description: 'This conversation now uses the selected workspace.' }); }).catch(cause => setError(cause instanceof Error ? cause.message : 'Could not update session scope.'))} className="rounded-md border bg-transparent px-2 py-1 text-xs dark:border-white/10">{workspaces.map(ws => <option key={ws.id} value={ws.id}>{ws.name}</option>)}</select></div>}
        {selected?.scope_mode === 'selected' && <div className="flex flex-wrap items-center gap-2 border-b border-gray-200/70 px-4 py-2 dark:border-white/10"><span className="text-xs text-gray-500">Papers</span><select aria-label="Add a paper to selected scope" value="" onChange={e => { const id = e.target.value; if (!id || !selected) return; const ids = [...new Set([...selected.scoped_paper_ids, id])]; void updateResearchSession(selected.id, { scoped_paper_ids: ids }).then(next => { setSelected(next); setSessions(list => list.map(s => s.id === next.id ? next : s)); setPapersInScope(next.scoped_paper_ids || []); notify({ type: 'success', title: 'Session scope updated', description: 'The selected papers are now included in this conversation.' }); }).catch(cause => setError(cause instanceof Error ? cause.message : 'Could not update session scope.')); }} className="rounded-md border bg-transparent px-2 py-1 text-xs dark:border-white/10"><option value="">Add paper…</option>{allPapers.map(p => <option key={p.id} value={p.id}>{p.title}</option>)}</select>{selected.scoped_paper_ids.map(id => <button key={id} onClick={() => { const ids = selected.scoped_paper_ids.filter(p => p !== id); void updateResearchSession(selected.id, { scoped_paper_ids: ids }).then(next => { setSelected(next); setSessions(list => list.map(s => s.id === next.id ? next : s)); setPapersInScope(next.scoped_paper_ids || []); notify({ type: 'success', title: 'Session scope updated', description: 'The selected paper was removed from this conversation.' }); }).catch(cause => setError(cause instanceof Error ? cause.message : 'Could not update session scope.')); }} className="rounded-full bg-blue-50 px-2 py-1 text-[10px] text-blue-700 dark:bg-blue-500/10 dark:text-blue-200">{allPapers.find(p => p.id === id)?.title || 'Paper'} ×</button>)}</div>}
        <div className="min-h-0 flex-1 overflow-y-auto p-4 sm:p-6">{error && <div role="alert" className="mb-3 rounded-lg bg-red-50 p-3 text-xs text-red-700">{error}</div>}{!selected ? <div className="flex h-full flex-col items-center justify-center text-center"><MessageSquare className="h-10 w-10 text-blue-500/70" /><h2 className="mt-4 text-lg font-semibold text-gray-900 dark:text-white">Start a research conversation</h2><p className="mt-2 max-w-sm text-sm text-gray-500">Create a session to ask grounded questions about your library or start a general knowledge chat.</p><button onClick={() => void createSession()} className="mt-5 inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white"><Plus className="h-4 w-4" />New session</button></div> : messages.length === 0 && !sending ? <div className="flex h-full items-center justify-center text-center"><div><BookOpen className="mx-auto h-9 w-9 text-blue-500/70" /><h2 className="mt-3 font-semibold text-gray-900 dark:text-white">{selected.scope_mode === 'workspace' ? 'Ask about papers in this workspace.' : selected.scope_mode === 'library' ? 'Search your complete research library.' : selected.scope_mode === 'selected' ? 'Ask about the selected papers.' : 'Ask a general research or technical question.'}</h2><p className="mt-2 text-xs text-gray-500">Your conversation is saved to this session.</p></div></div> : <div className="mx-auto max-w-3xl space-y-5">{messages.map(message => <article key={message.id} onClick={() => message.role === 'assistant' && setActiveMessage(message.id)} className={`rounded-2xl p-4 ${message.role === 'user' ? 'ml-8 bg-blue-50 dark:bg-blue-500/10' : `mr-4 border ${activeMessage === message.id ? 'border-blue-400/70 bg-white/70 dark:bg-white/5' : 'border-gray-200/70 dark:border-white/10'}`}`}><div className="mb-2 flex items-center justify-between"><span className="text-[11px] font-bold uppercase tracking-wide text-gray-500">{message.role === 'user' ? 'You' : message.answer_type === 'general_knowledge' ? 'General Knowledge · Not grounded' : message.answer_type === 'retrieval_only' ? 'Retrieval only' : message.answer_type === 'insufficient_context' ? 'Insufficient evidence' : 'Grounded answer'}</span>{message.role === 'assistant' && <button onClick={e => { e.stopPropagation(); setActiveMessage(message.id); setTab('evidence'); }} className="text-[11px] text-blue-600">Evidence</button>}</div><div className="whitespace-pre-wrap text-sm leading-7 text-gray-800 dark:text-gray-100">{message.content}</div></article>)}{sending && <p className="text-xs text-gray-500">Preparing an answer…</p>}<div ref={bottom} /></div>}</div>
        <form onSubmit={e => void submit(e)} className="border-t border-gray-200/70 p-3 sm:p-4 dark:border-white/10"><div className="mx-auto flex max-w-3xl items-end gap-2 rounded-2xl border border-gray-200 bg-white p-2 dark:border-white/10 dark:bg-white/5"><textarea value={question} onChange={e => setQuestion(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); void submit(); } }} disabled={!selected || sending} rows={2} placeholder={selected ? 'Ask a research question… (Shift+Enter for a new line)' : 'Create a session to begin'} className="max-h-36 min-h-[46px] flex-1 resize-y bg-transparent p-2 text-sm outline-none disabled:opacity-60" /><button type={sending ? 'button' : 'submit'} onClick={sending ? () => controller.current?.abort() : undefined} disabled={!sending && (!selected || !question.trim())} className="rounded-xl bg-blue-600 p-3 text-white disabled:opacity-40" aria-label={sending ? 'Stop' : 'Send'}>{sending ? <span className="block h-4 w-4 rounded-sm bg-white" /> : <Send className="h-4 w-4" />}</button></div><div className="mx-auto mt-2 flex max-w-3xl justify-between text-[10px] text-gray-500"><span>{selected ? `${scopeLabel[selected.scope_mode]} · ${selected.scope_mode === 'general' ? 'No indexed sources consulted' : 'Owner-authorized sources'}` : 'Choose a scope after creating a session'}</span>{selected?.scope_mode === 'general' && <span>General responses include no corpus citations.</span>}</div></form>
      </section>

      <aside className={`${panel('evidence')} min-h-0 flex-col overflow-hidden rounded-2xl border border-gray-200/80 bg-white/70 dark:border-white/10 dark:bg-[#0d1728]/80`}>
        <header className="border-b border-gray-200/70 p-4 dark:border-white/10"><div className="flex items-center justify-between"><h2 className="text-sm font-bold text-gray-900 dark:text-white">Research Context</h2><button onClick={() => setTab('chat')} className="text-xs text-blue-600 md:hidden">Back to chat</button></div><p className="mt-1 text-xs text-gray-500">{selected ? scopeLabel[selected.scope_mode] : 'No active session'}{workspaceName ? ` · ${workspaceName}` : ''}</p></header>
        <div className="min-h-0 flex-1 overflow-y-auto p-4"><section><h3 className="text-xs font-bold uppercase tracking-wide text-gray-500">Sources & grounding</h3>{!activeEvidence || (!activeEvidence.citations?.length && !activeEvidence.graph_evidence?.length) ? <p className="mt-3 rounded-xl bg-gray-50 p-3 text-xs leading-5 text-gray-500 dark:bg-white/5">No passages or graph connections were returned for this answer.</p> : <div className="mt-3 space-y-3">{activeEvidence.citations.map((citation, index) => <div key={`${citation.paper_id}-${citation.chunk_id}`} className="rounded-xl border border-gray-200/70 p-3 dark:border-white/10"><div className="flex items-start gap-2"><FileText className="mt-0.5 h-4 w-4 shrink-0 text-blue-600" /><div><button onClick={() => { setSelectedPaperId(citation.paper_id); setActivePage('details'); }} className="text-left text-xs font-semibold text-blue-700 dark:text-blue-300">[S{citation.index || index + 1}] {citation.title}</button><p className="mt-1 text-[10px] text-gray-500">{citation.page ? `Page ${citation.page}` : ''}{citation.section ? ` · ${citation.section}` : ''}</p></div></div><p className="mt-2 text-xs leading-5 text-gray-600 dark:text-gray-300">{citation.supporting_passage}</p></div>)}</div>}</section>
          <section className="mt-6"><h3 className="text-xs font-bold uppercase tracking-wide text-gray-500">Knowledge graph connections</h3>{activeEvidence?.graph_evidence?.length ? <div className="mt-3 space-y-2">{activeEvidence.graph_evidence.map((item, index) => <div key={index} className="rounded-xl border border-gray-200/70 p-3 text-xs dark:border-white/10"><p className="font-semibold text-gray-800 dark:text-gray-100">{String(item.entity || 'Entity')} <span className="text-violet-600">{String(item.relation || 'related to')}</span> {String(item.connected_entity || item.entity_type || 'connection')}</p><p className="mt-1 text-gray-500">{String(item.paper_title || '')}{item.evidence ? ` · ${String(item.evidence)}` : ''}</p></div>)}</div> : <p className="mt-3 rounded-xl bg-gray-50 p-3 text-xs text-gray-500 dark:bg-white/5">No graph connections were returned for this answer.</p>}</section>
          <section className="mt-6"><h3 className="text-xs font-bold uppercase tracking-wide text-gray-500">Available papers</h3><p className="mt-2 text-xs text-gray-500">{selected?.scope_mode === 'workspace' ? 'Workspace papers are retrieved securely by the server.' : selected?.scope_mode === 'library' ? 'Your full library is resolved by the server.' : selected?.scope_mode === 'selected' ? `${selected.scoped_paper_ids.length} selected` : 'Not used in general knowledge mode.'}</p></section>
        </div>
      </aside>
    </div>
    <nav className="fixed bottom-2 left-1/2 z-20 flex -translate-x-1/2 gap-1 rounded-xl border border-gray-200 bg-white/95 p-1 shadow-lg dark:border-white/10 dark:bg-[#101d32]/95 md:hidden">{(['sessions','chat','evidence'] as const).map(item => <button key={item} onClick={() => setTab(item)} className={`rounded-lg px-4 py-2 text-xs font-semibold capitalize ${tab === item ? 'bg-blue-600 text-white' : 'text-gray-600 dark:text-gray-300'}`}>{item}</button>)}</nav>
  </div>;
};
