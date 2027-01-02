import type { Paper } from '../types';
import type { IngestionStatus } from '../services/api';

export interface ResolvedPaperIndexStatus {
  vectorReady: boolean;
  graphReady: boolean;
  failed: boolean;
  processing: boolean;
  action: 'index' | 'retry' | 'none';
}

export const resolvePaperIndexStatus = (
  paper: Paper,
  runtime?: IngestionStatus,
): ResolvedPaperIndexStatus => {
  const status = runtime?.status ?? paper.ingestionStatus;
  const processingStatus = runtime?.processing_status ?? paper.processingStatus;
  const vectorReady = runtime
    ? Boolean(runtime.vector_ready)
    : Boolean(paper.vectorReady) && status !== 'failed' && status !== 'discovered';
  const graphReady = runtime
    ? Boolean(runtime.graph_ready)
    : Boolean(paper.graphReady) && status !== 'failed' && status !== 'discovered';
  const failed = status === 'failed' || processingStatus === 'failed';
  const processing = Boolean(runtime && ['metadata_available', 'downloading', 'extracting', 'indexing'].includes(runtime.status)) ||
    processingStatus === 'processing';
  return {
    vectorReady,
    graphReady,
    failed,
    processing,
    action: vectorReady ? 'none' : failed ? 'retry' : processing ? 'none' : 'index',
  };
};

export const paperStatusPatch = (status: IngestionStatus) => ({
  ingestionStatus: status.status,
  processingStatus: status.processing_status ?? (
    status.status === 'ready' ? 'indexed' : status.status === 'failed' ? 'failed' :
      ['metadata_available', 'downloading', 'extracting', 'indexing'].includes(status.status) ? 'processing' : undefined
  ),
  vectorReady: Boolean(status.vector_ready),
  graphReady: Boolean(status.graph_ready),
});

export const isCurrentPaperStatusResponse = (
  requestVersion: number,
  currentVersion: number,
  requestSequence: number,
  currentSequence: number,
  active: boolean,
): boolean => active && requestVersion === currentVersion && requestSequence === currentSequence;
