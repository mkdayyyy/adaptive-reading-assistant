import { spawn } from 'node:child_process';
import { existsSync, unlinkSync, rmdirSync, mkdtempSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createApp } from '../../backend/app.mjs';

const projectRoot = fileURLToPath(new URL('../../', import.meta.url));

async function availablePort() {
  const server = createServer();
  await new Promise((resolveListen, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolveListen);
  });
  const { port } = server.address();
  await new Promise((resolveClose, reject) => server.close((error) => error ? reject(error) : resolveClose()));
  return port;
}

async function startQuizApi(databasePath) {
  const port = await availablePort();
  const localPython = resolve(projectRoot, '.venv', 'Scripts', 'python.exe');
  const unixPython = resolve(projectRoot, '.venv', 'bin', 'python');
  const python = process.env.PYTHON ?? (existsSync(localPython) ? localPython
    : existsSync(unixPython) ? unixPython
      : process.platform === 'win32' ? 'python' : 'python3');
  const child = spawn(python, [
    '-m', 'uvicorn', 'backend.quiz_api:app', '--host', '127.0.0.1', '--port', String(port),
  ], {
    cwd: projectRoot,
    env: { ...process.env, DATABASE_PATH: databasePath },
    stdio: 'ignore',
    windowsHide: true,
  });
  child.on('error', (error) => { child.spawnError = error; });
  const deadline = Date.now() + 20_000;
  while (Date.now() < deadline) {
    if (child.spawnError || child.exitCode !== null) {
      child.kill();
      throw new Error(`FastAPI E2E server failed to start: ${child.spawnError?.message ?? child.exitCode}`);
    }
    try {
      const response = await fetch(`http://127.0.0.1:${port}/healthz`);
      if (response.ok) return { child, url: `http://127.0.0.1:${port}` };
    } catch (error) {
      if (!(error instanceof TypeError)) throw error;
    }
    await new Promise((resolveWait) => setTimeout(resolveWait, 200));
  }
  child.kill();
  throw new Error('FastAPI E2E server did not become ready.');
}

async function stopChild(child) {
  if (child.exitCode !== null || child.signalCode !== null) return;
  await new Promise((resolveExit) => {
    child.once('exit', resolveExit);
    child.kill('SIGTERM');
    setTimeout(() => {
      if (child.exitCode === null && child.signalCode === null) child.kill('SIGKILL');
    }, 3_000).unref();
  });
}

export default async function setup() {
  const directory = mkdtempSync(join(tmpdir(), 'nhom4-e2e-'));
  const databasePath = join(directory, 'app.sqlite');
  const quizService = await startQuizApi(databasePath);
  const app = createApp({ databasePath, apiMode: 'mock', quizApiUrl: quizService.url });
  const cleanup = async () => {
    await app.close();
    await stopChild(quizService.child);
    for (const suffix of ['', '-wal', '-shm']) {
      const file = databasePath + suffix;
      if (existsSync(file)) unlinkSync(file);
    }
    rmdirSync(directory);
  };
  try {
    await new Promise((resolve, reject) => {
      app.server.once('error', reject);
      app.server.listen(4173, '127.0.0.1', resolve);
    });
    return cleanup;
  } catch (error) {
    await cleanup();
    throw error;
  }
}
