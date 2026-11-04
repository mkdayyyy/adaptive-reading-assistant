import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const projectRoot = fileURLToPath(new URL('../', import.meta.url));
const watch = process.argv.includes('--watch');
const quizApiUrl = new URL(process.env.QUIZ_API_URL ?? 'http://127.0.0.1:8000');
const quizPort = Number(quizApiUrl.port || 8000);
const windowsPython = resolve(projectRoot, '.venv', 'Scripts', 'python.exe');
const unixPython = resolve(projectRoot, '.venv', 'bin', 'python');
const python = process.env.PYTHON ?? (existsSync(windowsPython) ? windowsPython : existsSync(unixPython) ? unixPython : 'python');
const processes = [];
let stopping = false;

function stopChildren(signal = 'SIGTERM') {
  stopping = true;
  for (const child of processes) {
    if (child.exitCode === null && child.signalCode === null) child.kill(signal);
  }
}

function start(command, args) {
  const child = spawn(command, args, { cwd: projectRoot, env: process.env, stdio: 'inherit', windowsHide: true });
  processes.push(child);
  child.on('error', (error) => {
    console.error(`Không khởi động được tiến trình ${command}: ${error.message}`);
    process.exitCode = 1;
    stopChildren();
  });
  child.on('exit', (code) => {
    if (!stopping) {
      process.exitCode = code ?? 1;
      stopChildren();
    }
  });
  return child;
}

async function waitForQuizApi(child) {
  const healthUrl = new URL('/healthz', quizApiUrl);
  const deadline = Date.now() + 30_000;
  while (Date.now() < deadline) {
    if (child.exitCode !== null || child.signalCode !== null) {
      throw new Error('FastAPI đã dừng khi khởi động. Kiểm tra cài đặt bằng: python -m pip install -r requirements.txt');
    }
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 500);
    try {
      const response = await fetch(healthUrl, { signal: controller.signal });
      if (response.ok) return;
    } catch (error) {
      if (error.name !== 'AbortError' && !(error instanceof TypeError)) throw error;
    } finally {
      clearTimeout(timeout);
    }
    await new Promise((resolveWait) => setTimeout(resolveWait, 250));
  }
  throw new Error('FastAPI không sẵn sàng sau 30 giây. Kiểm tra Python và các gói trong requirements.txt.');
}

process.once('SIGINT', () => stopChildren('SIGINT'));
process.once('SIGTERM', () => stopChildren('SIGTERM'));

try {
  const quizApi = start(python, [
    '-m', 'uvicorn', 'backend.quiz_api:app',
    '--host', quizApiUrl.hostname,
    '--port', String(quizPort),
  ]);
  await waitForQuizApi(quizApi);
  start(process.execPath, watch
    ? ['--env-file-if-exists=.env', '--watch', 'backend/server.mjs']
    : ['--env-file-if-exists=.env', 'backend/server.mjs']);
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
  stopChildren();
}
