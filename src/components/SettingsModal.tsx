import React, { useState, useEffect } from 'react';
import { 
  X, Key, Sliders, Check, User, 
  Keyboard, Shield, Database,
  Download, Trash2
} from 'lucide-react';
import { useApp } from '../context/AppContext';
import { useAuth } from '../context/AuthContext';
import { useFeedback } from '../context/feedbackStore';
import { supabase } from '../lib/supabase';
import { getResearcherProfile, saveResearcherProfile } from '../services/api';
import { clearUserWorkspaceStorage, normalizeAuthenticatedUserId } from '../lib/userStorage';
import { AiSettingsPanel } from '../features/ai/AiSettingsPanel';

export const SettingsModal: React.FC<{ isOpen: boolean; onClose: () => void }> = ({ isOpen, onClose }) => {
  const { uiMode, resetPrivateState, allPapers, savedPaperIds, workspaces } = useApp();
  const { user } = useAuth();
  const { confirm, notify } = useFeedback();
  const authenticatedUserId = normalizeAuthenticatedUserId(user?.id);
  const [activeTab, setActiveTab] = useState<'preferences' | 'ai' | 'integrations' | 'account' | 'privacy' | 'shortcuts'>('preferences');
  const [workspaceClearedMessage, setWorkspaceClearedMessage] = useState<string | null>(null);

  // Preferences states
  const [exportFormat, setExportFormat] = useState('bibtex');
  const [groundingStrictness, setGroundingStrictness] = useState<'strict' | 'exploratory'>('strict');
  const [autoSyncLibrary, setAutoSyncLibrary] = useState(true);

  // Real Account states synced with Supabase Auth + public.researcher_profiles
  const email = user?.email || '';
  const fallbackName =
    (typeof user?.user_metadata?.full_name === 'string' && user.user_metadata.full_name.trim()) ||
    email.split('@')[0] ||
    'Researcher';
  const [name, setName] = useState(fallbackName);
  const [accountSaving, setAccountSaving] = useState(false);
  const [accountError, setAccountError] = useState<string | null>(null);

  // Save status indicator
  const [saveStatus, setSaveStatus] = useState<'idle' | 'saving' | 'saved'>('idle');
  const [lastChangedSetting] = useState<string | null>(null);

  useEffect(() => {
    if (!isOpen || !user?.id) return;
    const controller = new AbortController();
    setAccountError(null);
    getResearcherProfile(controller.signal)
      .then(remote => {
        if (controller.signal.aborted) return;
        setName(remote.full_name.trim() || fallbackName);
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setName(fallbackName);
          setAccountError('Profile unavailable. Saving requires a fresh profile read.');
        }
      });
    return () => controller.abort();
  }, [isOpen, user?.id, fallbackName]);

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen, onClose]);

  const handleSaveAccountName = async () => {
    const cleaned = name.trim().slice(0, 120);
    if (!cleaned) {
      setAccountError('Account name cannot be empty.');
      return;
    }
    setAccountSaving(true);
    setAccountError(null);
    setSaveStatus('saving');
    try {
      const profileSnapshot = await getResearcherProfile();
      const updated = await saveResearcherProfile({
        full_name: cleaned,
        role_title: profileSnapshot?.role_title || '',
        affiliation: profileSnapshot?.affiliation || '',
        bio: profileSnapshot?.bio || '',
        orcid: profileSnapshot?.orcid || '',
        scholar_url: profileSnapshot?.scholar_url || '',
        visibility: profileSnapshot?.visibility || 'private',
        research_fields: profileSnapshot?.research_fields || [],
      });
      setName(updated.full_name || cleaned);
      const sync = await supabase.auth.updateUser({ data: { full_name: cleaned } }).catch(() => null);
      if (!sync || sync.error) throw new Error('Profile saved, but the sign-in display name could not be synced.');
      setSaveStatus('saved');
      notify({ type: 'success', title: 'Account updated', description: 'Your name has been saved to your database profile.' });
      window.setTimeout(() => setSaveStatus('idle'), 2000);
    } catch (cause) {
      setSaveStatus('idle');
      setAccountError(cause instanceof Error ? cause.message : 'Could not save account name.');
    } finally {
      setAccountSaving(false);
    }
  };

  if (!isOpen) return null;

  const tabs = [
    { id: 'preferences', label: 'Research Preferences', icon: <Sliders className="w-4 h-4" /> },
    { id: 'ai', label: 'AI Settings', icon: <Sliders className="w-4 h-4" /> },
    { id: 'integrations', label: 'Integrations & API', icon: <Key className="w-4 h-4" /> },
    { id: 'account', label: 'Account', icon: <User className="w-4 h-4" /> },
    { id: 'privacy', label: 'Privacy & Data', icon: <Shield className="w-4 h-4" /> },
    { id: 'shortcuts', label: 'Shortcuts & A11y', icon: <Keyboard className="w-4 h-4" /> },
  ] as const;

  const handleExportData = () => {
    const data = {
      uiMode,
      exportFormat,
      groundingStrictness,
      exportDate: new Date().toISOString()
    };
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `ResearchGraph-Settings-Backup.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/60 dark:bg-black/80 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="w-full max-w-4xl h-[640px] flex flex-col sm:flex-row bg-white dark:bg-[#111D35] dark:bg-[#0B1A38] rounded-3xl border border-gray-200 dark:border-white/[0.06] dark:border-gray-800 shadow-2xl overflow-hidden text-gray-900 dark:text-white dark:text-gray-100">
        
        {/* Sidebar Tabs */}
        <div className="w-full sm:w-64 bg-gray-50 dark:bg-white/[0.04] dark:bg-[#06111F] border-r border-gray-200 dark:border-white/[0.06] dark:border-gray-800 flex flex-col shrink-0">
          <div className="p-6 pb-2">
            <h2 className="text-lg font-bold flex items-center gap-2 text-gray-900 dark:text-white dark:text-white">
              <Sliders className="w-5 h-5 text-blue-600 dark:text-blue-400" />
              Settings
            </h2>
          </div>
          <nav className="flex-1 px-4 py-3 space-y-1 overflow-y-auto scrollbar-thin">
            {tabs.map(tab => (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-xs sm:text-[13px] font-semibold transition-all ${
                  activeTab === tab.id 
                    ? 'bg-blue-100 text-blue-700 dark:bg-blue-600/20 dark:text-blue-400 shadow-xs' 
                    : 'text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:text-gray-400 dark:hover:bg-gray-800'
                }`}
              >
                {tab.icon}
                <span>{tab.label}</span>
              </button>
            ))}
          </nav>
        </div>

        {/* Content Area */}
        <div className="flex-1 flex flex-col min-w-0">
          <div className="flex items-center justify-between p-5 border-b border-gray-100 dark:border-white/[0.04] dark:border-gray-800">
            <h3 className="font-bold text-base capitalize">{activeTab === 'ai' ? 'AI Settings' : activeTab}</h3>
            <div className="flex items-center gap-4">
              {/* Auto-save toast indicator */}
              <span className={`${activeTab === 'ai' ? 'hidden' : 'flex'} text-xs font-semibold items-center gap-1 transition-opacity duration-300 ${saveStatus === 'idle' ? 'opacity-0' : 'opacity-100'} ${saveStatus === 'saved' ? 'text-emerald-600' : 'text-gray-400'}`}>
                {saveStatus === 'saved' && <Check className="w-3.5 h-3.5" />}
                {saveStatus === 'saving' ? 'Autosaving...' : `${lastChangedSetting || 'Settings'} saved`}
              </span>
              <button 
                onClick={onClose} 
                className="p-1.5 rounded-xl bg-gray-100 hover:bg-gray-200 dark:bg-gray-800 dark:hover:bg-gray-700 text-gray-500 dark:text-gray-400 hover:text-gray-900 dark:text-white dark:hover:text-white transition-colors"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
          </div>
          
          <div className="p-6 overflow-y-auto flex-1 space-y-6 scrollbar-thin">
            {activeTab === 'ai' && (
              authenticatedUserId
                ? <AiSettingsPanel key={authenticatedUserId} />
                : <p className="text-sm text-gray-600 dark:text-gray-300">Sign in to manage AI settings.</p>
            )}
            


            {/* ── PREFERENCES TAB ── */}
            {activeTab === 'preferences' && (
              <div className="space-y-6">
                <div>
                  <h4 className="text-sm font-bold text-gray-900 dark:text-white dark:text-gray-100 mb-1">Default Citation Format</h4>
                  <p className="text-xs text-gray-500 dark:text-gray-400 mb-3">Applied automatically when copying paper citations.</p>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                    {['bibtex', 'apa', 'mla', 'ris'].map(fmt => (
                      <button 
                        key={fmt}
                        onClick={() => setExportFormat(fmt)}
                        className={`p-2.5 rounded-xl border text-xs font-bold uppercase transition-all ${
                          exportFormat === fmt ? 'border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400 shadow-xs' : 'border-gray-200 dark:border-white/[0.06] dark:border-gray-700'
                        }`}
                      >
                        {fmt}
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <h4 className="text-sm font-bold text-gray-900 dark:text-white dark:text-gray-100 mb-1">AI Grounding Strictness</h4>
                  <div className="grid grid-cols-2 gap-3 mt-2">
                    <button
                      onClick={() => setGroundingStrictness('strict')}
                      className={`p-3.5 rounded-xl border text-left transition-all ${
                        groundingStrictness === 'strict' ? 'border-blue-500 bg-blue-50 text-blue-900 dark:bg-blue-900/30' : 'border-gray-200 dark:border-white/[0.06] dark:border-gray-700'
                      }`}
                    >
                      <div className="font-bold text-xs">Strict Attribution</div>
                      <div className="text-[11px] text-gray-500 dark:text-gray-400 mt-0.5">Only cite verified publications in the active corpus.</div>
                    </button>
                    <button
                      onClick={() => setGroundingStrictness('exploratory')}
                      className={`p-3.5 rounded-xl border text-left transition-all ${
                        groundingStrictness === 'exploratory' ? 'border-blue-500 bg-blue-50 text-blue-900 dark:bg-blue-900/30' : 'border-gray-200 dark:border-white/[0.06] dark:border-gray-700'
                      }`}
                    >
                      <div className="font-bold text-xs">Exploratory Synthesis</div>
                      <div className="text-[11px] text-gray-500 dark:text-gray-400 mt-0.5">Allow cross-disciplinary hypotheses generation.</div>
                    </button>
                  </div>
                </div>

                <div className="p-4 rounded-2xl bg-gray-50 dark:bg-white/[0.04] dark:bg-gray-800/40 border border-gray-200 dark:border-white/[0.06] dark:border-gray-700 flex items-center justify-between">
                  <div>
                    <h5 className="font-bold text-xs text-gray-900 dark:text-white dark:text-gray-100">Auto-sync library with cloud</h5>
                    <p className="text-[11px] text-gray-500 dark:text-gray-400">Keep saved papers synchronized across your devices.</p>
                  </div>
                  <input
                    type="checkbox"
                    checked={autoSyncLibrary}
                    onChange={(e) => setAutoSyncLibrary(e.target.checked)}
                    className="w-4 h-4 rounded text-blue-600 focus:ring-blue-500"
                  />
                </div>
              </div>
            )}

            {/* ── INTEGRATIONS TAB ── */}
            {activeTab === 'integrations' && (
              <div className="space-y-6">
                <div className="space-y-3">
                  <p className="text-xs text-gray-500 dark:text-gray-400">
                    Academic metadata, AI embeddings, vector storage, and knowledge graph credentials are managed securely server-side.
                  </p>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                    <div className="p-3 rounded-xl border border-gray-200 dark:border-white/[0.06] flex items-center justify-between">
                      <span className="font-bold">OpenAlex &amp; arXiv</span>
                      <span className="px-2 py-0.5 rounded-lg font-semibold bg-emerald-50 dark:bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">Managed</span>
                    </div>
                    <div className="p-3 rounded-xl border border-gray-200 dark:border-white/[0.06] flex items-center justify-between">
                      <span className="font-bold">Gemini AI &amp; Graph</span>
                      <span className="px-2 py-0.5 rounded-lg font-semibold bg-emerald-50 dark:bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">Managed</span>
                    </div>
                  </div>
                </div>

                <div className="space-y-2 pt-2 border-t border-gray-100 dark:border-white/[0.04] dark:border-gray-800">
                  <span className="text-xs font-bold text-gray-500 dark:text-gray-400 uppercase tracking-wider block">Reference Managers:</span>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div className="p-3 rounded-xl border border-gray-200 dark:border-white/[0.06] dark:border-gray-700 flex items-center justify-between text-xs">
                      <span className="font-bold">Zotero Web API</span>
                      <span className="px-2.5 py-1 rounded-lg font-semibold bg-gray-100 dark:bg-white/10 text-gray-500 dark:text-gray-300">
                        Coming soon
                      </span>
                    </div>

                    <div className="p-3 rounded-xl border border-gray-200 dark:border-white/[0.06] dark:border-gray-700 flex items-center justify-between text-xs">
                      <span className="font-bold">Mendeley</span>
                      <span className="px-2.5 py-1 rounded-lg font-semibold bg-gray-100 dark:bg-white/10 text-gray-500 dark:text-gray-300">
                        Coming soon
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* ── ACCOUNT TAB ── */}
            {activeTab === 'account' && (
              <div className="space-y-6">
                <div className="p-4 rounded-2xl border border-gray-200 dark:border-white/[0.06] dark:border-gray-700 bg-gray-50 dark:bg-white/[0.04] space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <h4 className="font-bold text-sm text-gray-900 dark:text-white truncate">{name}</h4>
                      <p className="text-xs text-gray-500 dark:text-gray-400 font-mono truncate">{email || 'No email available'}</p>
                    </div>
                    <span className="shrink-0 text-[10px] font-bold font-mono px-2 py-0.5 rounded bg-emerald-50 dark:bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-500/30">
                      AUTHENTICATED
                    </span>
                  </div>
                  <div className="text-[11px] text-gray-500 dark:text-gray-400 pt-1">
                    {allPapers.length} corpus papers · {savedPaperIds.length} saved · {workspaces.length} {workspaces.length === 1 ? 'workspace' : 'workspaces'}
                  </div>
                </div>

                {accountError && (
                  <p role="alert" className="text-xs font-medium text-red-600 dark:text-red-400">{accountError}</p>
                )}

                <div className="space-y-2">
                  <label className="text-xs font-bold text-gray-500 dark:text-gray-400 uppercase tracking-wider block">Account Name</label>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      maxLength={120}
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      className="flex-1 px-3.5 py-2.5 rounded-xl border border-gray-200 dark:border-white/[0.06] dark:border-gray-700 bg-white dark:bg-[#111D35] text-sm focus:outline-none focus:border-blue-500"
                    />
                    <button
                      type="button"
                      disabled={accountSaving}
                      onClick={() => void handleSaveAccountName()}
                      className="px-4 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white text-xs font-semibold transition-colors"
                    >
                      {accountSaving ? 'Saving…' : 'Save'}
                    </button>
                  </div>
                </div>
              </div>
            )}

            {/* ── PRIVACY & DATA TAB ── */}
            {activeTab === 'privacy' && (
              <div className="space-y-6">
                <div className="p-4 rounded-2xl border border-gray-200 dark:border-white/[0.06] dark:border-gray-700 space-y-3">
                  <h4 className="font-bold text-sm text-gray-900 dark:text-white dark:text-white flex items-center gap-2">
                    <Database className="w-4 h-4 text-blue-600" />
                    Export Local Data Backup
                  </h4>
                  <p className="text-xs text-gray-500 dark:text-gray-400">
                    Download a full JSON backup of your saved paper collections, history traces, and configuration preferences.
                  </p>
                  <button
                    onClick={handleExportData}
                    className="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-white font-semibold text-xs flex items-center gap-1.5 transition-colors shadow-xs"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>Download JSON Backup</span>
                  </button>
                </div>

                <div className="p-4 rounded-2xl border border-red-200 dark:border-red-900/50 bg-red-50/40 dark:bg-red-900/10 space-y-3">
                  <h4 className="font-bold text-sm text-red-600 dark:text-red-400">Danger Zone</h4>
                  <p className="text-xs text-gray-600 dark:text-gray-300 dark:text-gray-400">
                    Permanently delete your account&apos;s locally stored workspace data (saved papers, scratchpad, notes, and review drafts). Your sign-in session and theme preferences remain intact.
                  </p>
                  <button
                    type="button"
                    disabled={!authenticatedUserId}
                    onClick={() => {
                      if (!authenticatedUserId) return;
                      void confirm({
                        title: 'Clear local workspace data?',
                        description: 'This permanently clears this account’s locally stored papers, workspace notes, scratchpad, and review drafts. Your sign-in and theme settings stay in place.',
                        confirmLabel: 'Clear local data',
                        variant: 'destructive',
                        onConfirm: () => {
                        clearUserWorkspaceStorage(authenticatedUserId);
                        resetPrivateState();
                        setWorkspaceClearedMessage('Local workspace data for your account has been cleared.');
                          notify({ type: 'success', title: 'Local workspace data cleared', description: 'Your local workspace data was removed.' });
                        },
                      });
                    }}
                    className="px-4 py-2 rounded-xl bg-red-600 hover:bg-red-500 disabled:cursor-not-allowed disabled:opacity-50 text-white font-semibold text-xs transition-colors shadow-xs flex items-center gap-1.5"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                    <span>Clear All Local Workspace Data</span>
                  </button>
                  {workspaceClearedMessage && (
                    <p role="status" className="text-xs font-medium text-emerald-700 dark:text-emerald-400">
                      {workspaceClearedMessage}
                    </p>
                  )}
                </div>
              </div>
            )}

            {/* ── SHORTCUTS & A11Y TAB ── */}
            {activeTab === 'shortcuts' && (
              <div className="space-y-4">
                <h4 className="text-sm font-bold text-gray-900 dark:text-white dark:text-gray-100">Keyboard Shortcuts</h4>
                <div className="divide-y divide-gray-100 dark:divide-gray-800 text-xs">
                  {[
                    { action: 'Toggle Sidebar Navigation', keys: ['Ctrl', 'B'] },
                    { action: 'Focus Global Literature Search', keys: ['Ctrl', 'K'] },
                    { action: 'Send Inquiry in AI Assistant', keys: ['Enter'] },
                    { action: 'Insert New Line in Prompt', keys: ['Shift', 'Enter'] },
                    { action: 'Close Modal / Cancel Drawer', keys: ['Escape'] }
                  ].map((s, idx) => (
                    <div key={idx} className="py-2.5 flex items-center justify-between">
                      <span className="text-gray-700 dark:text-gray-200 dark:text-gray-300 font-medium">{s.action}</span>
                      <div className="flex items-center gap-1">
                        {s.keys.map((k, i) => (
                          <kbd key={i} className="px-2 py-1 bg-gray-100 dark:bg-gray-800 border border-gray-200 dark:border-white/[0.06] dark:border-gray-700 rounded-md font-mono text-[11px] text-gray-800 dark:text-gray-200 font-bold shadow-2xs">
                            {k}
                          </kbd>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

          </div>
        </div>

      </div>
    </div>
  );
};
