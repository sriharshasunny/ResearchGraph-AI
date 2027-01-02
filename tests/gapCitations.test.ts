import assert from 'node:assert/strict';
import test from 'node:test';
import { gapCitations } from '../src/features/gaps/gapCitations.ts';

const authorized_scope = { paper_ids: ['paper'] };
const first = { index: 3, paper_id: 'paper', title: 'Study', chunk_id: 'a', page: 2, supporting_passage: 'Exact\ntext.' };
const next = { ...first, index: 5, chunk_id: 'b', page: 7, supporting_passage: 'Second passage.' };

test('different passage numbers may belong to one paper without changing quotations', () => {
  const map = gapCitations({ authorized_scope, citations: [next, first] });
  assert.deepEqual(map.get('S3'), first);
  assert.deepEqual(map.get('S5'), next);
});

test('ambiguous, unauthorized and incomplete citations are not displayed', () => {
  const map = gapCitations({ authorized_scope, citations: [
    first, { ...next, index: 3 }, { ...next, paper_id: 'foreign' }, { ...first, index: 8, chunk_id: '' },
  ] });
  assert.equal(map.size, 0);
});

test('filters duplicate indices, out-of-scope papers, and incomplete citations while keeping valid ones', () => {
  const valid = { ...first, index: 1, chunk_id: 'valid-chunk', supporting_passage: 'Verified passage.' };
  const map = gapCitations({
    authorized_scope,
    citations: [
      valid,
      { ...next, index: 2, chunk_id: 'dup-a' },
      { ...next, index: 2, chunk_id: 'dup-b' },
      { ...first, index: 4, paper_id: 'out-of-scope' },
      { ...first, index: 6, chunk_id: '   ' },
      { ...first, index: 7, supporting_passage: '   ' },
      { ...first, index: 0, chunk_id: 'zero-index' },
    ],
  });
  assert.deepEqual(Array.from(map.keys()), ['S1']);
  assert.deepEqual(map.get('S1'), valid);
});
