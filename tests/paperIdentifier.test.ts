import assert from 'node:assert/strict';
import test from 'node:test';
import { exactPaperIdentifier } from '../src/services/paperIdentifier.ts';

test('direct paper discovery preserves arXiv versions and DOI suffixes', () => {
  for (const id of ['arXiv:1706.03762v7', '1706.03762v7', 'https://arxiv.org/pdf/1706.03762v7.pdf']) {
    assert.equal(exactPaperIdentifier(id), 'arxiv:1706.03762v7');
  }
  assert.equal(exactPaperIdentifier(' doi:10.1234/A.B/1 '), 'https://doi.org/10.1234/A.B/1');
});

test('ordinary search phrases and unrelated URLs stay on the OpenAlex search path', () => {
  for (const query of ['study of 1706.03762', 'https://example.org/abs/1706.03762', '10.1234/', 'climate models']) {
    assert.equal(exactPaperIdentifier(query), null);
  }
});
