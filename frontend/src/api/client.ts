/**
 * Typed API client. All requests are same-origin (`/api/...`), so the same build
 * works behind the FastAPI server and behind the Vite dev proxy.
 */

import type {
  ApiErrorBody,
  ConversionOptions,
  DocumentAnalysis,
  FontCatalog,
  HealthResponse,
  JobPreview,
  JobRecord,
  JobSummary,
} from '../types';

export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly details: Record<string, unknown>;

  constructor(message: string, code = 'request_failed', status = 0, details: Record<string, unknown> = {}) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

const BASE = '/api';

async function parseError(response: Response): Promise<ApiError> {
  let message = `Request failed (${response.status})`;
  let code = 'request_failed';
  let details: Record<string, unknown> = {};
  try {
    const body = (await response.json()) as ApiErrorBody;
    if (body?.error) {
      message = body.error.message || message;
      code = body.error.code || code;
      details = body.error.details ?? {};
    }
  } catch {
    /* non-JSON error body */
  }
  return new ApiError(message, code, response.status, details);
}

const DEFAULT_TIMEOUT_MS = 25_000;

/**
 * GET/POST JSON with a hard timeout. A hung socket (gateway under load, sleeping
 * instance) must never leave a poller waiting forever — the caller can then retry.
 */
async function getJson<T>(path: string, init?: RequestInit, timeoutMs = DEFAULT_TIMEOUT_MS): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${BASE}${path}`, {
      ...init,
      signal: init?.signal ?? controller.signal,
      headers: { Accept: 'application/json', ...(init?.headers ?? {}) },
    });
    if (!response.ok) throw await parseError(response);
    return (await response.json()) as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new ApiError('The server did not respond in time.', 'timeout', 0);
    }
    throw new ApiError('Could not reach the conversion server.', 'network_error', 0);
  } finally {
    clearTimeout(timer);
  }
}

/** True for failures that are worth retrying (a restart or a cold start). */
export function isTransientError(error: unknown): boolean {
  if (!(error instanceof ApiError)) return true;
  if (error.status === 0 || error.status === 429) return true;
  return error.status >= 500;
}

export function getHealth(): Promise<HealthResponse> {
  return getJson<HealthResponse>('/health');
}

export function getFonts(): Promise<FontCatalog> {
  return getJson<FontCatalog>('/fonts');
}

/** Uploads the PDF with real progress reporting (XHR: fetch has no upload progress). */
export function uploadDocument(
  file: File,
  onProgress: (percent: number) => void,
  signal?: AbortSignal,
): Promise<DocumentAnalysis> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open('POST', `${BASE}/documents`);
    request.responseType = 'json';
    request.timeout = 180_000;

    request.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100));
    };
    request.onerror = () => reject(new ApiError('Could not reach the conversion server.', 'network_error'));
    request.ontimeout = () => reject(new ApiError('The upload timed out. Please try a smaller file.', 'timeout'));
    request.onabort = () => reject(new ApiError('Upload cancelled.', 'aborted'));
    request.onload = () => {
      const body = request.response as DocumentAnalysis | ApiErrorBody | null;
      if (request.status >= 200 && request.status < 300 && body && 'document_id' in body) {
        resolve(body);
        return;
      }
      const errorBody = body as ApiErrorBody | null;
      reject(
        new ApiError(
          errorBody?.error?.message ?? `Upload failed (${request.status}).`,
          errorBody?.error?.code ?? 'upload_failed',
          request.status,
          errorBody?.error?.details ?? {},
        ),
      );
    };

    const form = new FormData();
    form.append('file', file);
    if (signal) {
      signal.addEventListener('abort', () => request.abort(), { once: true });
    }
    request.send(form);
  });
}

export function documentThumbnailUrl(documentId: string, page: number, width = 360): string {
  return `${BASE}/documents/${documentId}/thumbnail?page=${page}&width=${width}`;
}

export function createJob(documentId: string, options: ConversionOptions): Promise<{
  job_id: string;
  status: string;
  created_at: string;
}> {
  return getJson('/jobs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ document_id: documentId, options }),
  });
}

export function getJob(jobId: string): Promise<JobRecord> {
  return getJson<JobRecord>(`/jobs/${jobId}`);
}

export function getPreview(jobId: string): Promise<JobPreview> {
  return getJson<JobPreview>(`/jobs/${jobId}/preview`);
}

export function cancelJob(jobId: string): Promise<{ job_id: string; status: string }> {
  return getJson(`/jobs/${jobId}/cancel`, { method: 'POST' });
}

export async function deleteJob(jobId: string): Promise<void> {
  const response = await fetch(`${BASE}/jobs/${jobId}`, { method: 'DELETE' });
  if (!response.ok && response.status !== 404) throw await parseError(response);
}

export function downloadUrl(jobId: string): string {
  return `${BASE}/jobs/${jobId}/download`;
}

/** Trigger a browser download without leaking the file into the SPA state. */
export async function downloadDocx(jobId: string, fallbackName: string): Promise<void> {
  const response = await fetch(downloadUrl(jobId));
  if (!response.ok) throw await parseError(response);
  const blob = await response.blob();
  const disposition = response.headers.get('Content-Disposition') ?? '';
  const match = /filename\*=UTF-8''([^;]+)/i.exec(disposition) ?? /filename="?([^";]+)"?/i.exec(disposition);
  const name = match ? decodeURIComponent(match[1]) : fallbackName;
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = name;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

export type { JobSummary };
