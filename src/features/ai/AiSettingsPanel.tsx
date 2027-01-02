import { useEffect, useState } from 'react';
import { getAiSettings, patchAiSettings, type AiSettings } from '../../services/api';
import { aiHealthLabel, selectAiModel, type AiPreference } from './modelSettings';

export function AiSettingsPanel() {
  const [data, setData] = useState<AiSettings | null>(null);
  const [draft, setDraft] = useState<AiPreference | null>(null);
  const [message, setMessage] = useState('');
  const [saving, setSaving] = useState(false);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = () => {
      void getAiSettings(controller.signal)
        .then(result => {
          if (controller.signal.aborted) return;
          setData(result);
          timer = setTimeout(poll, 4000);
        })
        .catch(() => {
          if (!controller.signal.aborted) timer = setTimeout(poll, 10000);
        });
    };
    void getAiSettings(controller.signal)
      .then(result => {
        if (controller.signal.aborted) return;
        setData(result);
        setDraft(result.preference);
        timer = setTimeout(poll, 4000);
      })
      .catch(() => {
        if (!controller.signal.aborted) setMessage('Could not load AI settings. Try again.');
      });
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [reload]);

  if (!data || !draft) {
    return message ? (
      <div role="alert" className="space-y-3 text-sm">
        <p>{message}</p>
        <button
          type="button"
          className="text-blue-600 underline"
          onClick={() => {
            setMessage('');
            setReload(n => n + 1);
          }}
        >
          Retry
        </button>
      </div>
    ) : (
      <p role="status" className="text-sm text-gray-600 dark:text-gray-300">
        Loading AI settings…
      </p>
    );
  }

  const health = data.health;
  const changed = draft.model !== data.preference.model || draft.fallback !== data.preference.fallback;
  return (
    <div className="space-y-5">
      <section className="rounded-2xl border border-blue-100 bg-blue-50/50 p-4 dark:border-blue-400/20 dark:bg-blue-500/10">
        <h4 className="font-semibold text-gray-900 dark:text-white">Gemini status</h4>
        <div role="status" className="mt-2 space-y-1 text-sm text-gray-700 dark:text-gray-200">
          <p className="font-medium">
            {health ? aiHealthLabel[health.status] : data.configured ? 'Waiting for a request' : 'Provider not configured'}
          </p>
          {health && (
            <p>
              {health.status === 'available' ? 'Last model used' : 'Model'} · {health.model}
            </p>
          )}
          {health?.fallback_used && <p>A configured alternative answered the last request.</p>}
          {health?.no_alternative && <p>No configured alternative available.</p>}
        </div>
      </section>
      <div className="space-y-2">
        <label className="block text-sm font-semibold text-gray-900 dark:text-white" htmlFor="gemini-text-model">
          Text generation model
        </label>
        <select
          id="gemini-text-model"
          className="w-full rounded-xl border border-gray-300 bg-white p-3 text-sm text-gray-900 dark:border-white/15 dark:bg-[#111D35] dark:text-white"
          disabled={saving}
          value={draft.model ?? ''}
          onChange={event => {
            const model = selectAiModel(data.models, event.target.value);
            if (model !== undefined) {
              setDraft({ ...draft, model });
              setMessage('');
            }
          }}
        >
          <option value="">Auto (Recommended)</option>
          {data.models.map(model => (
            <option key={model} value={model}>
              {model}
            </option>
          ))}
        </select>
        <p className="text-xs text-gray-600 dark:text-gray-300">
          Saved in your account preferences when operator-configured Gemini text models are enabled.
        </p>
      </div>
      <label className="flex items-start justify-between gap-4 rounded-xl border border-gray-200 p-3 dark:border-white/10">
        <span>
          <span className="block text-sm font-semibold text-gray-900 dark:text-white">Automatic fallback</span>
          <span className="block text-xs text-gray-600 dark:text-gray-300">
            Allow fallback to a configured alternative model when multiple models are enabled.
          </span>
        </span>
        <input
          type="checkbox"
          className="mt-1 size-4"
          disabled={saving || data.models.length < 2}
          checked={draft.fallback}
          onChange={event => {
            setDraft({ ...draft, fallback: event.target.checked });
            setMessage('');
          }}
        />
      </label>
      {data.models.length < 2 && (
        <p className="text-xs text-gray-600 dark:text-gray-300">No configured alternative available.</p>
      )}
      <button
        type="button"
        disabled={saving || !changed}
        className="rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
        onClick={async () => {
          setSaving(true);
          setMessage('');
          try {
            const saved = await patchAiSettings(draft);
            setData(saved);
            setDraft(saved.preference);
            setMessage('AI settings saved.');
          } catch {
            setMessage('Could not save AI settings. Try again.');
          } finally {
            setSaving(false);
          }
        }}
      >
        {saving ? 'Saving…' : 'Save AI settings'}
      </button>
      {message && (
        <p role="status" className="text-sm text-gray-700 dark:text-gray-200">
          {message}
        </p>
      )}
    </div>
  );
}
