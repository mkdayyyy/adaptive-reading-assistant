import { spawn } from 'node:child_process';
import { existsSync, unlinkSync } from 'node:fs';
import { pythonCommand, projectRoot } from '../../scripts/python.mjs';

// Run the real FastAPI app against a database path chosen by the caller, never the user's DB.
// stop() closes stdin, which makes scripts/e2e-server.py shut Uvicorn down so Windows releases SQLite.
export async function startServer({ port, databasePath, mode = process.env.T25_E2E_MODE || 'mock' }) {
  const { command, prefix } = pythonCommand();
  const child = spawn(command, [...prefix, 'scripts/e2e-server.py'], {
    cwd: projectRoot,
    env: { ...process.env, HOST: '127.0.0.1', PORT: String(port), DATABASE_PATH: databasePath, API_MODE: mode, PYTHONIOENCODING: 'utf-8' },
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
