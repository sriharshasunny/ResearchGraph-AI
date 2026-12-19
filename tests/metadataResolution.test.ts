import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

import { buildPrivateUploadFormData } from '../src/context/workspaceIsolation.ts';

test('buildPrivateUploadFormData omits blank year and sends confirmation flags only when true', () => {
  const blob = new Blob(['%PDF-1.4\n'], { type: 'application/pdf' });

  const unconfirmed = buildPrivateUploadFormData({
    file: blob,
    fileName: 'paper.pdf',
    title: 'Sample Title',
    publicationYear: '',
    externalId: '10.1109/ACCESS.2021.3069646',
  });
  assert.equal(unconfirmed.get('publication_year'), null);
  assert.equal(unconfirmed.get('title_confirmed'), null);
  assert.equal(unconfirmed.get('authors_confirmed'), null);
  assert.equal(unconfirmed.get('year_confirmed'), null);
  assert.equal(unconfirmed.get('external_id'), '10.1109/ACCESS.2021.3069646');

  const confirmed = buildPrivateUploadFormData({
    file: blob,
    fileName: 'paper.pdf',
    title: 'User Confirmed Title',
    authors: 'Lili Li, Shujuan Zhang',
    publicationYear: '2021',
    titleConfirmed: true,
    authorsConfirmed: true,
    yearConfirmed: true,
  });
  assert.equal(confirmed.get('publication_year'), '2021');
  assert.equal(confirmed.get('title_confirmed'), 'true');
  assert.equal(confirmed.get('authors_confirmed'), 'true');
  assert.equal(confirmed.get('year_confirmed'), 'true');
});

test('WorkspacesPage no longer defaults upload year to current year or trusts raw PDF /Title /Author regexes', () => {
  const src = fs.readFileSync(path.resolve('src/features/workspace/WorkspacesPage.tsx'), 'utf8');

  assert.equal(src.includes('useState(String(new Date().getFullYear()))'), false);
  assert.equal(src.includes('setUploadYear(String(new Date().getFullYear()))'), false);
  assert.equal(src.includes('decoded.match(/\\/Title\\s*\\('), false);
  assert.equal(src.includes('decoded.match(/\\/Author\\s*\\('), false);
  assert.equal(src.includes('Number.isFinite(Number(uploadYear))'), false);
  assert.equal(src.includes('titleConfirmed: uploadTitleConfirmed'), true);
  assert.equal(src.includes('yearConfirmed: uploadYearConfirmed'), true);
});

test('PaperCard renders metadata status badges and safe fallback title', () => {
  const src = fs.readFileSync(path.resolve('src/components/PaperCard.tsx'), 'utf8');

  assert.equal(src.includes('Verified metadata'), true);
  assert.equal(src.includes('Extracted from PDF'), true);
  assert.equal(src.includes('Needs review'), true);
  assert.equal(src.includes('Title unavailable — metadata needs review'), true);
});

test('WorkspacesPage includes individual and batch metadata repair preview modals and confirmation controls', () => {
  const src = fs.readFileSync(path.resolve('src/features/workspace/WorkspacesPage.tsx'), 'utf8');

  assert.equal(src.includes('repairWorkspacePaperMetadata'), true);
  assert.equal(src.includes('repairWorkspaceMetadataBatch'), true);
  assert.equal(src.includes('Review Metadata'), true);
  assert.equal(src.includes('Repair Metadata'), true);
  assert.equal(src.includes('Metadata Repair Preview'), true);
  assert.equal(src.includes('Confirm &amp; Apply Repair'), true);
  assert.equal(src.includes('Apply All Repairs'), true);
  assert.equal(src.includes('Manual review recommended'), true);
  assert.equal(src.includes('dryRun: true'), true);
  assert.equal(src.includes('dryRun: false'), true);
});
