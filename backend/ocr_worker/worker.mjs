#!/usr/bin/env node
/**
 * Courdule OCR sidecar.
 *
 * A long-lived Node process that exposes Tesseract (compiled to WebAssembly) over
 * a newline-delimited JSON protocol on stdin/stdout. The Python backend
 * (app/pipeline/ocr/tesseract_wasm.py) supervises it, so no system packages are
 * required to run real Bengali + English OCR.
 *
 * Request  : {"id": 1, "cmd": "recognize", "image": "/abs/page.png",
 *             "languages": ["ben", "eng"], "psm": 3}
 * Response : {"id": 1, "ok": true, "lines": [...], "confidence": 87.5, ...}
 *            {"id": 1, "ok": false, "error": {"code": "...", "message": "..."}}
 */
import { createWorker } from 'tesseract.js';
import { createRequire } from 'node:module';
import { readFileSync, existsSync, mkdirSync, copyFileSync } from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const __dirname = path.dirname(fileURLToPath(import.meta.url));

// Never pollute stdout: it carries the protocol.
console.log = (...args) => console.error(...args);
console.info = (...args) => console.error(...args);

const LANG_DIR = path.join(__dirname, '.langdata');
const CACHE_DIR = path.join(__dirname, '.cache');
const MAX_CACHED_WORKERS = 2;

let workerPool = new Map(); // key: sorted langs joined -> { worker, langs }
let shuttingDown = false;

function pkgVersion() {
  try {
    return require('tesseract.js/package.json').version;
  } catch {
    return 'unknown';
  }
}

function availableLanguages() {
  const langs = {};
  for (const code of ['ben', 'eng']) {
    try {
      require.resolve(`@tesseract.js-data/${code}/package.json`);
      langs[code] = true;
    } catch {
      langs[code] = false;
    }
  }
  return langs;
}

/**
 * Stage the traineddata files from the @tesseract.js-data packages into one
 * directory so tesseract.js can load any language combination from a single
 * langPath.
 */
function stageLanguages(codes) {
  mkdirSync(LANG_DIR, { recursive: true });
  mkdirSync(CACHE_DIR, { recursive: true });
  for (const code of codes) {
    const target = path.join(LANG_DIR, `${code}.traineddata.gz`);
    if (existsSync(target)) continue;
    const pkg = require(`@tesseract.js-data/${code}`);
    const source = path.join(pkg.langPath, `${code}.traineddata.gz`);
    if (!existsSync(source)) {
      throw Object.assign(new Error(`traineddata for '${code}' not found in package`), {
        code: 'missing_language_data',
      });
    }
    copyFileSync(source, target);
  }
  return LANG_DIR;
}

async function getWorker(languages) {
  const langs = [...new Set(languages)].sort();
  const key = langs.join('+');
  const cached = workerPool.get(key);
  if (cached) {
    // refresh LRU position
    workerPool.delete(key);
    workerPool.set(key, cached);
    return cached;
  }

  for (const code of langs) {
    let pkg;
    try {
      pkg = require(`@tesseract.js-data/${code}`);
    } catch {
      throw Object.assign(new Error(`language pack '@tesseract.js-data/${code}' is not installed`), {
        code: 'missing_language_pack',
      });
    }
    if (!pkg) throw new Error(`empty language pack for ${code}`);
  }

  const langPath = stageLanguages(langs);
  const worker = await createWorker(langs, 1, {
    langPath,
    cachePath: CACHE_DIR,
    gzip: true,
    logger: () => {},
    errorHandler: (err) => console.error('[tesseract]', err?.message ?? err),
  });

  const entry = { worker, langs };
  workerPool.set(key, entry);

  if (workerPool.size > MAX_CACHED_WORKERS) {
    const [oldestKey, oldest] = workerPool.entries().next().value;
    workerPool.delete(oldestKey);
    try {
      await oldest.worker.terminate();
    } catch {
      /* ignore */
    }
  }
  return entry;
}

function serializeBlocks(blocks) {
  const lines = [];
  for (const block of blocks || []) {
    for (const paragraph of block.paragraphs || []) {
      for (const line of paragraph.lines || []) {
        const text = (line.text || '').replace(/\s+$/u, '');
        if (!text.trim()) continue;
        lines.push({
          text,
          bbox: [line.bbox.x0, line.bbox.y0, line.bbox.x1, line.bbox.y1],
          confidence: typeof line.confidence === 'number' ? line.confidence : 0,
          words: (line.words || [])
            .filter((word) => (word.text || '').trim().length > 0)
            .map((word) => ({
              text: word.text,
              bbox: [word.bbox.x0, word.bbox.y0, word.bbox.x1, word.bbox.y1],
              confidence: typeof word.confidence === 'number' ? word.confidence : 0,
            })),
        });
      }
    }
  }
  return lines;
}

async function handleRecognize(msg) {
  const languages = Array.isArray(msg.languages) && msg.languages.length ? msg.languages : ['eng'];
  const psm = String(msg.psm ?? 3);
  const startedAt = Date.now();

  if (!msg.image || !existsSync(msg.image)) {
    throw Object.assign(new Error(`image not found: ${msg.image}`), { code: 'image_not_found' });
  }

  const { worker, langs } = await getWorker(languages);
  await worker.setParameters({
    tessedit_pageseg_mode: psm,
    preserve_interword_spaces: '1',
  });

  const { data } = await worker.recognize(msg.image, {}, { blocks: true, text: true });
  const lines = serializeBlocks(data.blocks);

  return {
    id: msg.id,
    ok: true,
    engine: `tesseract.js ${pkgVersion()}`,
    languages: langs,
    lines,
    confidence: typeof data.confidence === 'number' ? data.confidence : 0,
    rotateRadians: data.rotateRadians ?? 0,
    durationMs: Date.now() - startedAt,
  };
}

async function handleMessage(msg) {
  switch (msg.cmd) {
    case 'ping':
      return {
        id: msg.id,
        ok: true,
        version: `tesseract.js ${pkgVersion()}`,
        node: process.version,
        languages: availableLanguages(),
        workerDir: __dirname,
      };
    case 'recognize':
      return await handleRecognize(msg);
    case 'shutdown':
      shuttingDown = true;
      return { id: msg.id, ok: true, shutdown: true };
    default:
      throw Object.assign(new Error(`unknown command: ${msg.cmd}`), { code: 'bad_request' });
  }
}

async function shutdown(code = 0) {
  for (const { worker } of workerPool.values()) {
    try {
      await worker.terminate();
    } catch {
      /* ignore */
    }
  }
  workerPool = new Map();
  process.exit(code);
}

async function main() {
  // Fail fast (and informatively) when the npm dependencies are missing.
  try {
    require.resolve('tesseract.js');
  } catch {
    process.stderr.write(
      'tesseract.js is not installed. Run `npm ci` inside backend/ocr_worker.\n',
    );
    process.exit(78);
  }

  const rl = readline.createInterface({ input: process.stdin });
  const queue = [];
  let busy = false;

  const pump = async () => {
    if (busy) return;
    busy = true;
    while (queue.length) {
      const line = queue.shift();
      if (!line.trim()) continue;
      let msg;
      try {
        msg = JSON.parse(line);
      } catch {
        process.stdout.write(JSON.stringify({ id: null, ok: false, error: { code: 'bad_json', message: 'invalid JSON line' } }) + '\n');
        continue;
      }
      try {
        const response = await handleMessage(msg);
        process.stdout.write(JSON.stringify(response) + '\n');
        if (response.shutdown) {
          await shutdown(0);
        }
      } catch (error) {
        process.stdout.write(
          JSON.stringify({
            id: msg?.id ?? null,
            ok: false,
            error: {
              code: error?.code || 'ocr_failed',
              message: String(error?.message || error),
            },
          }) + '\n',
        );
      }
    }
    busy = false;
  };

  rl.on('line', (line) => {
    queue.push(line);
    void pump();
  });
  rl.on('close', () => {
    // Batch mode: stdin closed, but queued work must still finish before exit.
    void (async () => {
      while (busy || queue.length) await new Promise((resolve) => setTimeout(resolve, 25));
      if (!shuttingDown) await shutdown(0);
    })();
  });
  process.on('SIGTERM', () => void shutdown(0));
  process.on('SIGINT', () => void shutdown(0));
}

void main();
