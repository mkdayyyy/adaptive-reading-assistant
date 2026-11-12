// Syntax check without running anything: node --check for every JS module, py_compile for Python.
import { spawnSync } from 'node:child_process';
import { readdirSync } from 'node:fs';
import { join, relative } from 'node:path';
import { pythonCommand, projectRoot } from './python.mjs';

const walk = (directory) => readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
  const path = join(directory, entry.name);
  return entry.isDirectory() ? walk(path) : [path];
});
const roots = ['frontend', 'shared', 'scripts', 'tests'].map((name) => join(projectRoot, name));
const modules = roots.flatMap(walk).filter((file) => file.endsWith('.mjs'));
let failed = false;
for (const file of modules) {
  const result = spawnSync(process.execPath, ['--check', file], { encoding: 'utf8' });
  if (result.status !== 0) { failed = true; console.error(`${relative(projectRoot, file)}\n${result.stderr}`); }
}
const { command, prefix } = pythonCommand();
const python = ['backend', 'pdf_processing', 'scripts', 'tests'].flatMap((name) => walk(join(projectRoot, name))).filter((file) => file.endsWith('.py'));
const compiled = spawnSync(command, [...prefix, '-c', 'import py_compile, sys\nfor f in sys.argv[1:]: py_compile.compile(f, doraise=True, cfile=None)', ...python], { encoding: 'utf8', env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' } });
if (compiled.status !== 0) { failed = true; console.error(compiled.stderr); }
if (failed) process.exit(1);
console.log(`Syntax OK: ${modules.length} JS modules, ${python.length} Python files.`);
