import { useEffect, useState } from 'react';
import type { JobRecord } from '../types';
import { formatDuration } from '../lib/format';
import { Alert, Badge, Button, Card, ProgressBar, Spinner } from './ui';

const stageIcons = {
  pending: (
    <span className="grid size-5 place-items-center rounded-full border border-slate-300 text-slate-300">
      <span className="size-1.5 rounded-full bg-current" />
    </span>
  ),
  running: <Spinner className="size-5 text-blue-600" />,
  done: (
    <span className="grid size-5 place-items-center rounded-full bg-blue-600 text-white">
      <svg viewBox="0 0 20 20" className="size-3" fill="none" stroke="currentColor" strokeWidth="2.6">
        <path d="M4.5 10.5l3.5 3.5 7.5-8" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </span>
  ),
  skipped: (
    <span className="grid size-5 place-items-center rounded-full border border-dashed border-slate-300 text-slate-300">
      <svg viewBox="0 0 20 20" className="size-3" fill="none" stroke="currentColor" strokeWidth="2">
        <path d="M4 10h12" strokeLinecap="round" />
      </svg>
    </span>
  ),
  failed: (
    <span className="grid size-5 place-items-center rounded-full bg-red-500 text-white">
      <svg viewBox="0 0 20 20" className="size-3" fill="none" stroke="currentColor" strokeWidth="2.4">
        <path d="M6 6l8 8M14 6l-8 8" strokeLinecap="round" />
      </svg>
    </span>
  ),
} as const;

export function ProgressPanel({
  job,
  reconnecting = false,
  onCancel,
  onRetry,
  onReset,
}: {
  job: JobRecord;
  reconnecting?: boolean;
  onCancel: () => void;
  onRetry?: () => void;
  onReset: () => void;
}) {
  const running = job.status === 'queued' || job.status === 'running';
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    if (!running || !job.started_at) return;
    const startedAt = new Date(job.started_at).getTime();
    const update = () => setElapsed(Date.now() - startedAt);
    update();
    const timer = window.setInterval(update, 500);
    return () => window.clearInterval(timer);
  }, [running, job.started_at]);

  const failed = job.status === 'failed';
  const cancelled = job.status === 'cancelled';

  return (
    <Card className="overflow-hidden">
      <div className="border-b border-slate-200 px-5 py-4">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-900">
            {running ? 'Converting' : failed ? 'Conversion failed' : cancelled ? 'Cancelled' : 'Conversion status'}
          </h2>
          <Badge tone={running ? 'brand' : failed ? 'bad' : cancelled ? 'warn' : 'good'}>
            {running ? `${job.progress}%` : job.status}
          </Badge>
        </div>
        <p className="hint mt-1 truncate" title={job.stage_label}>
          {job.stage_label}
        </p>
        {running && (
          <div className="mt-3">
            <ProgressBar value={job.progress} />
          </div>
        )}
        {running && reconnecting && (
          <p className="mt-2 flex items-center gap-2 text-[13px] font-medium text-amber-700">
            <Spinner className="size-3.5" />
            Lost contact with the server — reconnecting. The conversion keeps running on the server.
          </p>
        )}
      </div>

      <ol className="space-y-3 px-5 py-4">
        {job.stages.map((stage) => (
          <li key={stage.key} className="flex items-start gap-3">
            {stageIcons[stage.status]}
            <div className="min-w-0 flex-1">
              <p
                className={`text-[13px] ${
                  stage.status === 'done'
                    ? 'font-medium text-slate-900'
                    : stage.status === 'running'
                      ? 'font-medium text-blue-700'
                      : 'text-slate-500'
                }`}
              >
                {stage.label}
              </p>
              {stage.status === 'running' && stage.key === 'ocr' && job.total_pages > 0 && (
                <p className="hint">
                  Page {Math.max(1, job.current_page)} of {job.total_pages}
                </p>
              )}
            </div>
            {stage.duration_ms ? <span className="text-[11px] text-slate-400">{formatDuration(stage.duration_ms)}</span> : null}
          </li>
        ))}
      </ol>

      {failed && job.error && (
        <div className="px-5 pb-4">
          <Alert tone="bad" title={job.error.message}>
            {typeof job.error.details?.hint === 'string' ? job.error.details.hint : null}
          </Alert>
        </div>
      )}

      <div className="flex items-center justify-between gap-3 border-t border-slate-200 bg-slate-50/60 px-5 py-3">
        <span className="hint">
          {running && job.started_at ? `Elapsed ${formatDuration(elapsed)}` : `${job.total_pages} page job`}
        </span>
        {running ? (
          <Button variant="danger" size="sm" onClick={onCancel}>
            Cancel
          </Button>
        ) : (
          <div className="flex items-center gap-2">
            {failed && onRetry && (
              <Button variant="secondary" size="sm" onClick={onRetry}>
                Try again
              </Button>
            )}
            <Button variant="secondary" size="sm" onClick={onReset}>
              Start over
            </Button>
          </div>
        )}
      </div>
    </Card>
  );
}
