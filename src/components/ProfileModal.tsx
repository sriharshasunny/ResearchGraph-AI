import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  BookOpen,
  Bookmark,
  Check,
  Edit2,
  Eye,
  Globe,
  Link2,
  LoaderCircle,
  Mail,
  Plus,
  Shield,
  User,
  X,
} from 'lucide-react';
import { useApp } from '../context/AppContext';
import { useAuth } from '../context/AuthContext';
import { supabase } from '../lib/supabase';
import { getResearcherProfile, saveResearcherProfile } from '../services/api';

interface ProfileDraft {
  full_name: string;
  role_title: string;
  affiliation: string;
  bio: string;
  orcid: string;
  scholar_url: string;
  visibility: 'public' | 'private';
  research_fields: string[];
}

export const ProfileModal: React.FC<{ isOpen: boolean; onClose: () => void }> = ({ isOpen, onClose }) => {
  const { savedPaperIds, allPapers } = useApp();
  const { user } = useAuth();

  const accountEmail = user?.email || '';
  const authFullName =
    (typeof user?.user_metadata?.full_name === 'string' && user.user_metadata.full_name.trim()) ||
    accountEmail.split('@')[0] ||
    'Researcher';

  const makeEmptyDraft = (): ProfileDraft => ({
    full_name: authFullName,
    role_title: '',
    affiliation: '',
    bio: '',
    orcid: '',
    scholar_url: '',
    visibility: 'private',
    research_fields: [],
  });

  const [savedProfile, setSavedProfile] = useState<ProfileDraft>(makeEmptyDraft);
  const [draft, setDraft] = useState<ProfileDraft>(makeEmptyDraft);
  const [fieldInput, setFieldInput] = useState('');
  const [isEditing, setIsEditing] = useState(false);
  const [loadedOwner, setLoadedOwner] = useState<string | null>(null);
  const profileLoaded = Boolean(user?.id && user.id === loadedOwner);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saveToast, setSaveToast] = useState(false);
  const [persisted, setPersisted] = useState(false);

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !saving) onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen, saving, onClose]);

  useEffect(() => {
    if (!isOpen || !user?.id) return;
    const controller = new AbortController();
    setLoadedOwner(null);
    setLoading(true);
    setError(null);
    setSaveToast(false);

    getResearcherProfile(controller.signal)
      .then(remote => {
        if (controller.signal.aborted || remote.owner_id !== user.id) return;
        setLoadedOwner(user.id);
        const next: ProfileDraft = {
          full_name: remote.full_name.trim() || authFullName,
          role_title: remote.role_title || '',
          affiliation: remote.affiliation || '',
          bio: remote.bio || '',
          orcid: remote.orcid || '',
          scholar_url: remote.scholar_url || '',
          visibility: remote.visibility === 'public' ? 'public' : 'private',
          research_fields: Array.isArray(remote.research_fields) ? remote.research_fields : [],
        };
        setSavedProfile(next);
        setDraft(next);
        setPersisted(Boolean(remote.persisted));
      })
      .catch(cause => {
        if (controller.signal.aborted) return;
        const fallback = makeEmptyDraft();
        setSavedProfile(fallback);
        setDraft(fallback);
        setPersisted(false);
        setError(cause instanceof Error ? cause.message : 'Could not load profile from database.');
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen, user?.id, authFullName]);

  if (!isOpen) return null;

  const display = isEditing ? draft : savedProfile;
  const initials =
    display.full_name
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map(part => part[0]?.toUpperCase() || '')
      .join('') || 'RG';

  const persistProfile = async (nextDraft: ProfileDraft) => {
    if (!profileLoaded || loading || saving) return;
    setSaving(true);
    setError(null);
    setSaveToast(false);
    try {
      const updated = await saveResearcherProfile(nextDraft);
      const synced: ProfileDraft = {
        full_name: updated.full_name.trim() || authFullName,
        role_title: updated.role_title || '',
        affiliation: updated.affiliation || '',
        bio: updated.bio || '',
        orcid: updated.orcid || '',
        scholar_url: updated.scholar_url || '',
        visibility: updated.visibility === 'public' ? 'public' : 'private',
        research_fields: Array.isArray(updated.research_fields) ? updated.research_fields : [],
      };
      setSavedProfile(synced);
      setDraft(synced);
      setPersisted(true);
      setIsEditing(false);
      setFieldInput('');

      // Keep Supabase Auth display name synced so Navbar avatar & menu update immediately.
      if (synced.full_name && synced.full_name !== user?.user_metadata?.full_name) {
        const sync = await supabase.auth.updateUser({ data: { full_name: synced.full_name } }).catch(() => null);
        if (!sync || sync.error) throw new Error('Profile saved, but the sign-in display name could not be synced.');
      }

      setSaveToast(true);
      window.setTimeout(() => setSaveToast(false), 2600);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not save profile changes.');
    } finally {
      setSaving(false);
    }
  };

  const handleSave = () => {
    void persistProfile(draft);
  };

  const handleCancelEdit = () => {
    setDraft(savedProfile);
    setFieldInput('');
    setError(null);
    setIsEditing(false);
  };

  const handleVisibilityChange = (visibility: 'public' | 'private') => {
    const nextDraft = { ...draft, visibility };
    setDraft(nextDraft);
    if (!isEditing) {
      void persistProfile({ ...savedProfile, visibility });
    }
  };

  const handleAddField = () => {
    const cleaned = fieldInput.trim().replace(/\s+/g, ' ').slice(0, 48);
    if (!cleaned || draft.research_fields.length >= 12) return;
    if (draft.research_fields.some(tag => tag.toLowerCase() === cleaned.toLowerCase())) {
      setFieldInput('');
      return;
    }
    setDraft(prev => ({ ...prev, research_fields: [...prev.research_fields, cleaned] }));
    setFieldInput('');
  };

  const handleRemoveField = (tagToRemove: string) => {
    setDraft(prev => ({
      ...prev,
      research_fields: prev.research_fields.filter(tag => tag !== tagToRemove),
    }));
  };

  return (
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm dark:bg-black/75"
      onMouseDown={event => {
        if (event.target === event.currentTarget && !saving) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Researcher Profile"
        className="scrollbar-thin max-h-[90vh] w-full max-w-lg space-y-5 overflow-y-auto rounded-3xl border border-slate-200/80 bg-white p-6 text-slate-900 shadow-2xl sm:p-7 dark:border-white/10 dark:bg-[#0d182d] dark:text-white"
      >
        <div className="flex items-center justify-between border-b border-slate-200/70 pb-3.5 dark:border-white/10">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold tracking-tight">
              <User className="h-5 w-5 text-blue-600 dark:text-sky-400" />
              Researcher Profile
            </h2>
            <p className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
              {loading ? 'Syncing with database…' : persisted ? 'Synced with your account database' : 'New profile — click Edit to save details'}
            </p>
          </div>
          <div className="flex items-center gap-2">
            {isEditing ? (
              <>
                <button
                  type="button"
                  disabled={saving || !profileLoaded}
                  onClick={handleCancelEdit}
                  className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-600 transition hover:bg-slate-100 disabled:opacity-50 dark:border-white/10 dark:text-slate-300 dark:hover:bg-white/10"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={saving || !profileLoaded}
                  onClick={handleSave}
                  className="flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white shadow-xs transition hover:bg-emerald-500 disabled:opacity-60"
                >
                  {saving ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
                  <span>{saving ? 'Saving…' : 'Save'}</span>
                </button>
              </>
            ) : (
              <button
                type="button"
                disabled={loading || !profileLoaded}
                onClick={() => {
                  setDraft(savedProfile);
                  setError(null);
                  setIsEditing(true);
                }}
                className="flex items-center gap-1.5 rounded-xl bg-slate-100 px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-200 disabled:opacity-50 dark:bg-white/10 dark:text-slate-200 dark:hover:bg-white/15"
              >
                <Edit2 className="h-3.5 w-3.5" />
                <span>Edit</span>
              </button>
            )}
            <button
              type="button"
              disabled={saving || !profileLoaded}
              onClick={onClose}
              aria-label="Close profile dialog"
              className="rounded-xl p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-900 dark:hover:bg-white/10 dark:hover:text-white"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {error && (
          <div role="alert" className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2.5 text-xs font-medium text-red-700 dark:border-red-500/30 dark:bg-red-500/10 dark:text-red-300">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* Account Identity Card */}
        <div className="flex items-start gap-4 rounded-2xl border border-blue-100 bg-blue-50/60 p-4 dark:border-sky-400/20 dark:bg-sky-500/10">
          <div className="flex h-16 w-16 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-blue-600 via-indigo-600 to-violet-700 text-xl font-black text-white shadow-md">
            {initials}
          </div>
          <div className="min-w-0 flex-1 space-y-2">
            {isEditing ? (
              <div className="space-y-2">
                <input
                  value={draft.full_name}
                  maxLength={120}
                  onChange={e => setDraft(prev => ({ ...prev, full_name: e.target.value }))}
                  className="w-full rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-sm font-bold focus:border-blue-500 focus:outline-none dark:border-white/15 dark:bg-slate-900"
                  placeholder="Full name"
                />
                <input
                  value={draft.role_title}
                  maxLength={160}
                  onChange={e => setDraft(prev => ({ ...prev, role_title: e.target.value }))}
                  className="w-full rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs focus:border-blue-500 focus:outline-none dark:border-white/15 dark:bg-slate-900"
                  placeholder="Title / Academic Role (e.g. PhD Student, Researcher)"
                />
                <input
                  value={draft.affiliation}
                  maxLength={200}
                  onChange={e => setDraft(prev => ({ ...prev, affiliation: e.target.value }))}
                  className="w-full rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs focus:border-blue-500 focus:outline-none dark:border-white/15 dark:bg-slate-900"
                  placeholder="Institution / Lab affiliation"
                />
              </div>
            ) : (
              <div>
                <h3 className="truncate text-base font-bold text-slate-900 dark:text-white">{savedProfile.full_name}</h3>
                {accountEmail && (
                  <p className="mt-0.5 flex items-center gap-1.5 truncate text-[11px] text-slate-500 dark:text-slate-400">
                    <Mail className="h-3 w-3 shrink-0" />
                    <span className="truncate">{accountEmail}</span>
                  </p>
                )}
                {savedProfile.role_title ? (
                  <p className="mt-1 text-xs font-medium text-slate-600 dark:text-slate-300">{savedProfile.role_title}</p>
                ) : (
                  <p className="mt-1 text-xs italic text-slate-400">No role added yet</p>
                )}
                {savedProfile.affiliation && (
                  <p className="mt-0.5 text-[11px] font-semibold text-blue-600 dark:text-sky-400">{savedProfile.affiliation}</p>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Bio */}
        <div className="space-y-1.5">
          <span className="block text-[11px] font-bold uppercase tracking-wider text-slate-400">Bio &amp; Research Focus</span>
          {isEditing ? (
            <textarea
              value={draft.bio}
              maxLength={1000}
              onChange={e => setDraft(prev => ({ ...prev, bio: e.target.value }))}
              placeholder="Briefly describe your research focus, methods, or interests..."
              className="h-20 w-full resize-none rounded-xl border border-slate-200 bg-slate-50 p-2.5 text-xs focus:border-blue-500 focus:bg-white focus:outline-none dark:border-white/15 dark:bg-white/5 dark:focus:bg-slate-900"
            />
          ) : savedProfile.bio ? (
            <p className="text-xs leading-relaxed text-slate-700 dark:text-slate-300">{savedProfile.bio}</p>
          ) : (
            <p className="text-xs italic text-slate-400">No bio added yet. Click Edit to add your research focus.</p>
          )}
        </div>

        {/* ORCID & Scholar Identifiers */}
        <div className="space-y-2">
          <span className="block text-[11px] font-bold uppercase tracking-wider text-slate-400">Academic Identifiers</span>
          <div className="grid grid-cols-1 gap-2 text-xs sm:grid-cols-2">
            <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 p-2.5 dark:border-white/10 dark:bg-white/[0.04]">
              <Globe className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
              <div className="min-w-0 flex-1">
                <span className="block text-[10px] font-bold uppercase text-slate-400">ORCID</span>
                {isEditing ? (
                  <input
                    value={draft.orcid}
                    onChange={e => setDraft(prev => ({ ...prev, orcid: e.target.value }))}
                    placeholder="0000-0000-0000-0000"
                    className="mt-0.5 w-full rounded border border-slate-200 bg-white px-1.5 py-0.5 text-xs focus:border-blue-500 focus:outline-none dark:border-white/15 dark:bg-slate-900"
                  />
                ) : savedProfile.orcid ? (
                  <span className="block truncate font-mono text-slate-800 dark:text-slate-200">{savedProfile.orcid}</span>
                ) : (
                  <span className="block text-slate-400">Not linked</span>
                )}
              </div>
            </div>

            <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 p-2.5 dark:border-white/10 dark:bg-white/[0.04]">
              <Link2 className="h-4 w-4 shrink-0 text-blue-600 dark:text-sky-400" />
              <div className="min-w-0 flex-1">
                <span className="block text-[10px] font-bold uppercase text-slate-400">Scholar</span>
                {isEditing ? (
                  <input
                    value={draft.scholar_url}
                    onChange={e => setDraft(prev => ({ ...prev, scholar_url: e.target.value }))}
                    placeholder="https://scholar.google.com/..."
                    className="mt-0.5 w-full rounded border border-slate-200 bg-white px-1.5 py-0.5 text-xs focus:border-blue-500 focus:outline-none dark:border-white/15 dark:bg-slate-900"
                  />
                ) : savedProfile.scholar_url ? (
                  <a
                    href={savedProfile.scholar_url}
                    target="_blank"
                    rel="noreferrer"
                    className="block truncate font-mono text-blue-600 hover:underline dark:text-sky-400"
                  >
                    {savedProfile.scholar_url.replace(/^https:\/\//i, '')}
                  </a>
                ) : (
                  <span className="block text-slate-400">Not linked</span>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* Visibility Setting */}
        <div className="space-y-2">
          <span className="block text-[11px] font-bold uppercase tracking-wider text-slate-400">Profile Visibility</span>
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              disabled={saving || loading || !profileLoaded}
              onClick={() => handleVisibilityChange('public')}
              className={`rounded-xl border p-2.5 text-left transition ${
                display.visibility === 'public'
                  ? 'border-blue-400 bg-blue-50 text-blue-900 dark:border-sky-400/50 dark:bg-sky-500/15 dark:text-sky-200'
                  : 'border-slate-200 text-slate-600 hover:bg-slate-50 dark:border-white/10 dark:text-slate-300 dark:hover:bg-white/5'
              }`}
            >
              <div className="flex items-center gap-1.5 text-xs font-bold">
                <Eye className="h-3.5 w-3.5 text-blue-600 dark:text-sky-400" />
                <span>Public Profile</span>
              </div>
              <div className="mt-0.5 text-[10px] text-slate-500 dark:text-slate-400">Discoverable by collaborators</div>
            </button>

            <button
              type="button"
              disabled={saving || loading || !profileLoaded}
              onClick={() => handleVisibilityChange('private')}
              className={`rounded-xl border p-2.5 text-left transition ${
                display.visibility === 'private'
                  ? 'border-blue-400 bg-blue-50 text-blue-900 dark:border-sky-400/50 dark:bg-sky-500/15 dark:text-sky-200'
                  : 'border-slate-200 text-slate-600 hover:bg-slate-50 dark:border-white/10 dark:text-slate-300 dark:hover:bg-white/5'
              }`}
            >
              <div className="flex items-center gap-1.5 text-xs font-bold">
                <Shield className="h-3.5 w-3.5 text-purple-600 dark:text-purple-400" />
                <span>Workspace Only</span>
              </div>
              <div className="mt-0.5 text-[10px] text-slate-500 dark:text-slate-400">Private to your account</div>
            </button>
          </div>
        </div>

        {/* Research Metrics */}
        <div className="grid grid-cols-2 gap-3 text-center">
          <div className="rounded-2xl border border-slate-100 bg-slate-50 p-3 dark:border-white/10 dark:bg-white/[0.04]">
            <span className="block text-xl font-black tabular-nums">{savedPaperIds.length}</span>
            <span className="mt-0.5 flex items-center justify-center gap-1 text-[11px] font-medium text-slate-500 dark:text-slate-400">
              <Bookmark className="h-3 w-3 text-emerald-600 dark:text-emerald-400" /> Saved in Library
            </span>
          </div>

          <div className="rounded-2xl border border-slate-100 bg-slate-50 p-3 dark:border-white/10 dark:bg-white/[0.04]">
            <span className="block text-xl font-black tabular-nums">{allPapers.length}</span>
            <span className="mt-0.5 flex items-center justify-center gap-1 text-[11px] font-medium text-slate-500 dark:text-slate-400">
              <BookOpen className="h-3 w-3 text-blue-600 dark:text-sky-400" /> Corpus Papers
            </span>
          </div>
        </div>

        {/* Research Fields */}
        <div className="space-y-2">
          <span className="block text-[11px] font-bold uppercase tracking-wider text-slate-400">Primary Research Fields</span>
          {isEditing && (
            <div className="flex gap-1.5">
              <input
                value={fieldInput}
                maxLength={48}
                onChange={e => setFieldInput(e.target.value)}
                onKeyDown={e => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    handleAddField();
                  }
                }}
                placeholder="Add field (e.g. Graph RAG)"
                className="flex-1 rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs focus:border-blue-500 focus:bg-white focus:outline-none dark:border-white/15 dark:bg-white/5 dark:focus:bg-slate-900"
              />
              <button
                type="button"
                disabled={!fieldInput.trim() || draft.research_fields.length >= 12}
                onClick={handleAddField}
                className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-slate-100 px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-200 disabled:opacity-45 dark:border-white/10 dark:bg-white/10 dark:text-slate-200"
              >
                <Plus className="h-3.5 w-3.5" /> Add
              </button>
            </div>
          )}
          {display.research_fields.length > 0 ? (
            <div className="flex flex-wrap gap-1.5">
              {display.research_fields.map(tag => (
                <span
                  key={tag}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-100 px-2.5 py-1 text-[11px] font-semibold dark:border-white/10 dark:bg-white/[0.06]"
                >
                  <span>{tag}</span>
                  {isEditing && (
                    <button
                      type="button"
                      onClick={() => handleRemoveField(tag)}
                      aria-label={`Remove ${tag}`}
                      className="text-slate-400 hover:text-red-500"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  )}
                </span>
              ))}
            </div>
          ) : (
            <p className="text-xs italic text-slate-400">No research fields added yet.</p>
          )}
        </div>

        {saveToast && (
          <div className="flex items-center justify-center gap-1.5 rounded-xl border border-emerald-200 bg-emerald-50 p-2.5 text-xs font-semibold text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300">
            <Check className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
            <span>Profile saved to your account database.</span>
          </div>
        )}
      </div>
    </div>
  );
};
