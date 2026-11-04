import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const projectRoot = fileURLToPath(new URL('../', import.meta.url));
const windowsPython = resolve(projectRoot, '.venv', 'Scripts', 'python.exe');
const unixPython = resolve(projectRoot, '.venv', 'bin', 'python');
const python = process.env.PYTHON ?? (existsSync(windowsPython) ? windowsPython
  : existsSync(unixPython) ? unixPython
    : process.platform === 'win32' ? 'python' : 'python3');
const result = spawnSync(python, ['-m', 'unittest', 'discover', '-s', 'tests/python', '-p', 'test_*.py'], {
  cwd: projectRoot,
  env: process.env,
  stdio: 'inherit',
  windowsHide: true,
});

if (result.error) {
  console.error(`Không chạy được bộ test Python bằng ${python}: ${result.error.message}`);
  process.exitCode = 1;
} else {
  process.exitCode = result.status ?? 1;
}
