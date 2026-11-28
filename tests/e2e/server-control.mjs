import { spawn } from 'node:child_process';
import { existsSync, unlinkSync, rmSync } from 'node:fs';
import { basename, dirname, join, resolve } from 'node:path';
import { tmpdir } from 'node:os';
import { pythonCommand, projectRoot } from '../../scripts/python.mjs';

// Run the real FastAPI app against a database path chosen by the caller, never the user's DB.
// stop() closes stdin, which makes scripts/e2e-server.py shut Uvicorn down so Windows releases SQLite.
export async function startServer({ port, databasePath, mode = process.env.T25_E2E_MODE || 'mock' }) {
  const { command, prefix } = pythonCommand();
  const child = spawn(command, [...prefix, 'scripts/e2e-server.py'], {
    cwd: projectRoot,
    env: { ...process.env, HOST: '127.0.0.1', PORT: String(port), DATABASE_PATH: databasePath, API_MODE: mode, PYTHONIOENCODING: 'utf-8',
      UPLOAD_DIRECTORY: join(dirname(databasePath), 'uploads'),
      RAG_RUNTIME_DIR: process.env.T30_E2E_RUNTIME || join(dirname(databasePath), 'rag-runtime'),
      RESEARCH_DATASET: 'rehearsal', RESEARCH_RUN_ID: 'browser-retest', RESEARCH_RELEASE_ID: process.env.RESEARCH_RELEASE_ID || 'candidate' },
    stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true,
  });
  let output = '';
  let failure;
  let started = false;
  child.stdout.on('data', (data) => { output = (output + data).slice(-8000); });
  child.stderr.on('data', (data) => {
    output = (output + data).slice(-8000);
    if (output.includes('Uvicorn running on')) started = true;
  });
  const closed = new Promise((resolveClose) => child.once('close', resolveClose));
  child.stdin.on('error', () => { /* The server may have exited during startup. */ });
  child.once('error', (error) => { failure = error; });
  child.once('exit', (code) => { failure = new Error(`FastAPI exited (${code}).\n${output}`); });
  const stop = async () => {
    if (child.exitCode === null && child.signalCode === null) child.stdin.end('\n');
    await closed;
  };
  try {
    const deadline = Date.now() + 30_000;
    while (Date.now() < deadline) {
      if (failure) throw failure;
      if (started) {
        try {
          const response = await fetch(`http://127.0.0.1:${port}/api/v1/health`, { signal: AbortSignal.timeout(1000) });
          if (response.ok) return { stop, url: `http://127.0.0.1:${port}` };
        } catch { /* Keep waiting until Uvicorn is listening. */ }
      }
      await new Promise((resolveWait) => setTimeout(resolveWait, 100));
    }
    throw new Error(`FastAPI did not become ready.\n${output}`);
  } catch (error) {
    await stop();
    throw error;
  }
}

export function removeDatabase(databasePath) {
  for (const suffix of ['', '-wal', '-shm']) {
    if (existsSync(databasePath + suffix)) unlinkSync(databasePath + suffix);
  }
}

export function removeTestDirectory(directory) {
  const target = resolve(directory);
  if (dirname(target) !== resolve(tmpdir()) || !/^nhom4-(e2e|restart)-/.test(basename(target))) {
    throw new Error('Refusing to remove a directory outside the named test temp directories.');
  }
  rmSync(target, { recursive: true });
}
