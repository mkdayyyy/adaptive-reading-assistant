import { spawn, spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const projectRoot = fileURLToPath(new URL('../', import.meta.url));

export function pythonCommand() {
  const virtualPython = join(projectRoot, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
  const candidates = process.env.PYTHON_EXECUTABLE
    ? [[process.env.PYTHON_EXECUTABLE, []]]
    : [
        ...(existsSync(virtualPython) ? [[virtualPython, []]] : []),
        ...[process.platform === 'win32' ? ['python', []] : ['python3', []], ['python', []], ['py', ['-3']]],
      ];
  for (const [command, prefix] of candidates) {
    const result = spawnSync(command, [...prefix, '-c', 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'], {
      cwd: projectRoot, stdio: 'ignore', windowsHide: true, timeout: 5000,
    });
    if (!result.error && result.status === 0) return { command, prefix };
  }
  throw new Error('Cần Python 3.10+. Tạo .venv và cài requirements.txt; hoặc đặt PYTHON_EXECUTABLE tới Python của bạn.');
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const { command, prefix } = pythonCommand();
    const child = spawn(command, [...prefix, ...process.argv.slice(2)], {
      cwd: projectRoot, stdio: 'inherit', windowsHide: true,
    });
    child.once('error', (error) => { console.error(error.message); process.exitCode = 1; });
    child.once('exit', (code, signal) => { process.exitCode = code ?? (signal ? 1 : 0); });
    for (const signal of ['SIGINT', 'SIGTERM']) {
      process.once(signal, () => child.kill(signal));
    }
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
