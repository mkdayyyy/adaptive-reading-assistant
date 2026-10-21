import { mkdtempSync, existsSync, unlinkSync, rmdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createApp } from '../../backend/app.mjs';

// Keep the server in the test runner so teardown does not depend on Windows taskkill.
export default async function setup() {
  const directory = mkdtempSync(join(tmpdir(), 'nhom4-e2e-'));
  const databasePath = join(directory, 'app.sqlite');
  const app = createApp({ databasePath, apiMode: 'mock' });
  const cleanup = async () => {
    await app.close();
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
