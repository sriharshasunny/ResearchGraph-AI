import assert from 'node:assert/strict';
import test from 'node:test';
import { selectAiModel } from '../src/features/ai/modelSettings.ts';

test('selectAiModel allows empty string for Auto and configured models only', () => {
  const models = ['gemini-2.5-flash', 'gemini-2.5-pro'] as const;
  assert.equal(selectAiModel(models, ''), null);
  assert.equal(selectAiModel(models, 'gemini-2.5-pro'), 'gemini-2.5-pro');
  assert.equal(selectAiModel(models, 'unknown-model'), undefined);
});
