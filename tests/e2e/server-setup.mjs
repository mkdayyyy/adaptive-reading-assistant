import { mkdtempSync, rmdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { removeDatabase, startServer } from './server-control.mjs';

// Launch the real FastAPI server against a temporary DB, never the user's DB.
export default async function setup() {
  const directory = mkdtempSync(join(tmpdir(), 'nhom4-e2e-'));
  const databasePath = join(directory, 'app.sqlite');
  const server = await startServer({ port: 4173, databasePath });
  return async () => {
    await server.stop();
    removeDatabase(databasePath);
    rmdirSync(directory);
  };
}
