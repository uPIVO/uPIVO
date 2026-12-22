import { apiRequest } from './client';

export type ManualRunStatus =
  | 'queued'
  | 'running'
  | 'completed'
  | 'completed_with_warnings'
  | 'failed';

export type ManualRunReasonCode =
  | 'waiting_for_lock'
  | 'partial_source_failure'
  | 'partial_ai_failure'
  | 'partial_enrichment_failure'
  | 'no_active_sources'
  | 'all_sources_failed'
  | 'ai_provider_failed'
  | 'lock_busy_exhausted'
  | 'lock_lost'
  | 'stalled_timeout'
  | 'dispatch_failed'
  | 'internal_error';

export type ManualRunBlockReason =
  | 'active_run'
  | 'no_active_sources'
  | 'daily_limit'
  | 'cooldown';

export type ManualRunActiveSource = 'manual' | 'onboarding';

export interface ManualRunSummary {
  id: number;
  status: ManualRunStatus;
  is_active: boolean;
  has_updates: boolean;
  sources_total: number;
  sources_processed: number;
  sources_failed: number;
  items_collected: number;
  items_analyzed: number;
  items_reused: number;
  scores_updated: number;
  reason_code: ManualRunReasonCode | null;
  message: string;
  queued_at: string;
  started_at: string | null;
  completed_at: string | null;
  updated_at: string;
}

export interface ManualRunStatusResponse {
  can_run: boolean;
  block_reason: ManualRunBlockReason | null;
  active_run_source: ManualRunActiveSource | null;
  cooldown_seconds: number;
  cooldown_until: string | null;
  cooldown_remaining_seconds: number;
  daily_runs_used: number;
  daily_runs_limit: number;
  daily_runs_remaining: number;
  daily_quota_resets_at: string | null;
  last_run: ManualRunSummary | null;
}

export function fetchManualRunStatus(
  signal?: AbortSignal,
): Promise<ManualRunStatusResponse> {
  return apiRequest<ManualRunStatusResponse>('/api/pipeline/manual-run', {
    method: 'GET',
    signal,
  });
}

export function triggerManualRun(
  signal?: AbortSignal,
): Promise<ManualRunStatusResponse> {
  return apiRequest<ManualRunStatusResponse>('/api/pipeline/manual-run', {
    method: 'POST',
    signal,
  });
}
