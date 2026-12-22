export type AiPreference = { model: string | null; fallback: boolean };

export type AiHealth = {
  status: 'available' | 'rate_limited' | 'temporarily_unavailable' | 'retrying';
  model: string;
  fallback_used?: boolean;
  no_alternative?: boolean;
};

export const aiHealthLabel: Record<AiHealth['status'], string> = {
  available: 'Available',
  rate_limited: 'Rate limited',
  temporarily_unavailable: 'Temporarily unavailable',
  retrying: 'Retrying',
};

export function selectAiModel(models: readonly string[], value: string): string | null | undefined {
  if (value === '') return null;
  return models.includes(value) ? value : undefined;
}
