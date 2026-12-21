import test from 'node:test';
import assert from 'node:assert/strict';
import { selectAiModel } from '../src/features/ai/modelSettings.ts';

test('AI model choices accept Auto and only server-provided models', () => {
  const configured = ['verified-primary', 'verified-alternative'];
  assert.equal(selectAiModel(configured, ''), null);
  assert.equal(selectAiModel(configured, 'verified-alternative'), 'verified-alternative');
  assert.equal(selectAiModel(configured, 'arbitrary'), undefined);
  assert.equal(selectAiModel([], 'verified-primary'), undefined);
});
