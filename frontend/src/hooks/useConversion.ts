import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ApiError,
  cancelJob,
  createJob,
  deleteJob,
  getJob,
  getPreview,
  isTransientError,
  uploadDocument,
} from '../api/client';
import type { ConversionOptions, DocumentAnalysis, JobPreview, JobRecord } from '../types';

export interface ConversionError {
  code: string;
  message: string;
}

const POLL_INTERVAL_MS = 600;
// A restarting instance (free-tier sleep, OOM restart, redeploy) answers 502 for a
// while, and the job keeps running server-side — so keep polling with backoff
// instead of dropping the user out of the progress screen.
const MAX_TRANSIENT_FAILURES = 18;
const MAX_BACKOFF_MS = 6000;

const JOB_LOST_MESSAGE =
  'This conversion was interrupted — the server restarted or the job expired. Convert the document again.';

function toError(error: unknown): ConversionError {
  if (error instanceof ApiError) return { code: error.code, message: error.message };
  if (error instanceof Error) return { code: 'unexpected_error', message: error.message };
  return { code: 'unexpected_error', message: 'Something went wrong. Please try again.' };
}

/**
 * Owns the whole client-side lifecycle: upload → analyse → job → polling → preview.
 * Polling uses a self-scheduling timer so slow requests never overlap.
 */
export function useConversion() {
  const [document, setDocument] = useState<DocumentAnalysis | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [job, setJob] = useState<JobRecord | null>(null);
  const [preview, setPreview] = useState<JobPreview | null>(null);
  const [error, setError] = useState<ConversionError | null>(null);
  const [starting, setStarting] = useState(false);
  const [reconnecting, setReconnecting] = useState(false);
  const lastOptions = useRef<ConversionOptions | null>(null);
  const timer = useRef<number | null>(null);
  const mounted = useRef(true);
  const startRef = useRef<((options: ConversionOptions) => Promise<void>) | null>(null);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      if (timer.current) window.clearTimeout(timer.current);
    };
  }, []);

  const stopPolling = useCallback(() => {
    if (timer.current) {
      window.clearTimeout(timer.current);
      timer.current = null;
    }
  }, []);

  const poll = useCallback(
    (jobId: string) => {
      stopPolling();
      let failures = 0;
      const tick = async () => {
        try {
          const next = await getJob(jobId);
          if (!mounted.current) return;
          failures = 0;
          setReconnecting(false);
          setJob(next);
          if (next.status === 'completed') {
            try {
              const loadedPreview = await getPreview(jobId);
              if (mounted.current) setPreview(loadedPreview);
            } catch {
              /* preview is optional */
            }
            return;
          }
          if (next.status === 'failed') {
            setError({
              code: next.error?.code ?? 'processing_failed',
              message: next.error?.message ?? 'The conversion failed.',
            });
            return;
          }
          if (next.status === 'cancelled' || next.status === 'expired') return;
          timer.current = window.setTimeout(tick, POLL_INTERVAL_MS);
        } catch (pollError) {
          if (!mounted.current) return;
          const status = pollError instanceof ApiError ? pollError.status : 0;
          if (status === 404 || status === 410) {
            // the server forgot this job (restart with a fresh disk) or the TTL
            // expired: surface it as a failed job so the panel offers "Try again"
            setReconnecting(false);
            setJob((previous) =>
              previous
                ? {
                    ...previous,
                    status: 'failed',
                    stage: 'failed',
                    stage_label: 'Interrupted',
                    error: { code: 'job_lost', message: JOB_LOST_MESSAGE, details: {} },
                  }
                : previous,
            );
            return;
          }
          if (isTransientError(pollError) && failures < MAX_TRANSIENT_FAILURES) {
            failures += 1;
            setReconnecting(true);
            const delay = Math.min(MAX_BACKOFF_MS, POLL_INTERVAL_MS * 2 ** Math.min(failures, 4));
            timer.current = window.setTimeout(tick, delay);
            return;
          }
          setReconnecting(false);
          setError(toError(pollError));
        }
      };
      timer.current = window.setTimeout(tick, 200);
    },
    [stopPolling],
  );

  const upload = useCallback(async (file: File) => {
    setError(null);
    setUploading(true);
    setUploadProgress(0);
    setPreview(null);
    setJob(null);
    stopPolling();
    try {
      const analysis = await uploadDocument(file, (percent) => setUploadProgress(percent));
      if (!mounted.current) return;
      setDocument(analysis);
      setUploadProgress(100);
    } catch (uploadError) {
      if (mounted.current) {
        setDocument(null);
        setError(toError(uploadError));
      }
    } finally {
      if (mounted.current) setUploading(false);
    }
  }, [stopPolling]);

  const start = useCallback(
    async (options: ConversionOptions) => {
      if (!document) return;
      setError(null);
      setStarting(true);
      lastOptions.current = options;
      try {
        const created = await createJob(document.document_id, options);
        const initial = await getJob(created.job_id);
        if (!mounted.current) return;
        setJob(initial);
        poll(created.job_id);
      } catch (startError) {
        if (mounted.current) setError(toError(startError));
      } finally {
        if (mounted.current) setStarting(false);
      }
    },
    [document, poll],
  );

  startRef.current = start;

  const cancel = useCallback(async () => {
    if (!job) return;
    try {
      await cancelJob(job.job_id);
      const next = await getJob(job.job_id);
      setJob(next);
    } catch (cancelError) {
      setError(toError(cancelError));
    } finally {
      stopPolling();
    }
  }, [job, stopPolling]);

  /** Re-submit the same conversion after a lost job / server restart. */
  const retry = useCallback(async () => {
    const options = lastOptions.current;
    if (!options) return;
    setError(null);
    setReconnecting(false);
    await startRef.current?.(options);
  }, []);

  const reset = useCallback(async () => {
    stopPolling();
    const currentJob = job;
    setDocument(null);
    setJob(null);
    setPreview(null);
    setError(null);
    setUploadProgress(0);
    setReconnecting(false);
    if (currentJob && (currentJob.status === 'completed' || currentJob.status === 'failed')) {
      try {
        await deleteJob(currentJob.job_id);
      } catch {
        /* retention sweeper will clean it up */
      }
    }
  }, [job, stopPolling]);

  const reloadPreview = useCallback(async () => {
    if (!job) return;
    try {
      setPreview(await getPreview(job.job_id));
    } catch (previewError) {
      setError(toError(previewError));
    }
  }, [job]);

  return {
    document,
    uploading,
    uploadProgress,
    job,
    preview,
    error,
    starting,
    reconnecting,
    upload,
    start,
    cancel,
    retry,
    reset,
    reloadPreview,
    clearError: () => setError(null),
  };
}
