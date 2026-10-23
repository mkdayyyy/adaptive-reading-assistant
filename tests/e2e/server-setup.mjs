import { spawn } from 'node:child_process';
import { mkdtempSync, existsSync, unlinkSync, rmdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pythonCommand, projectRoot } from '../../scripts/python.mjs';

// Launch the real FastAPI server against a temporary DB, never the user's DB.
export default async function setup() {
  const { command, prefix } = pythonCommand();
  const directory = mkdtempSync(join(tmpdir(), 'nhom4-e2e-'));
  const databasePath = join(directory, 'app.sqlite');
  const child = spawn(command, [...prefix, 'scripts/e2e-server.py'], {
    cwd: projectRoot,
    env: { ...process.env, HOST: '127.0.0.1', PORT: '4173', DATABASE_PATH: databasePath, API_MODE: 'mock', PYTHONIOENCODING: 'utf-8' },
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
  const cleanup = async () => {
    if (child.exitCode === null && child.signalCode === null) child.stdin.end('\n');
    await closed;
    for (const suffix of ['', '-wal', '-shm']) {
      const file = databasePath + suffix;
      if (existsSync(file)) unlinkSync(file);
    }
    rmdirSync(directory);
  };
  try {
    const deadline = Date.now() + 30_000;
    let ready = false;
    while (Date.now() < deadline) {
      if (failure) throw failure;
      if (started) {
        try {
          const response = await fetch('http://127.0.0.1:4173/api/v1/health', { signal: AbortSignal.timeout(1000) });
          if (response.ok) { ready = true; break; }
        } catch { /* Keep waiting until Uvicorn is listening. */ }
      }
      await new Promise((resolveWait) => setTimeout(resolveWait, 100));
    }
    if (!ready) throw new Error(`FastAPI did not become ready.\n${output}`);
    return cleanup;
  } catch (error) {
    await cleanup();
    throw error;
  }
}
