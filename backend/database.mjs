import { DatabaseSync } from 'node:sqlite';
import { mkdirSync, readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const migrationsDirectory = fileURLToPath(new URL('./migrations/', import.meta.url));

export function openDatabase(databasePath, metadata) {
  if (databasePath !== ':memory:') mkdirSync(dirname(databasePath), { recursive: true });
  const db = new DatabaseSync(databasePath);
  try {
    db.exec('PRAGMA foreign_keys = ON; PRAGMA busy_timeout = 5000;');
    if (databasePath !== ':memory:') db.exec('PRAGMA journal_mode = WAL;');
    db.exec('CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)');
    const migrations = readdirSync(migrationsDirectory).filter((file) => /^\d+.*\.sql$/.test(file)).sort();
    for (const migration of migrations) {
      if (db.prepare('SELECT version FROM schema_migrations WHERE version = ?').get(migration)) continue;
      db.exec('BEGIN');
      try {
        db.exec(readFileSync(join(migrationsDirectory, migration), 'utf8'));
        db.prepare('INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)').run(migration, new Date().toISOString());
        db.exec('COMMIT');
      } catch (error) {
        db.exec('ROLLBACK');
        throw error;
      }
    }
    seedDatabase(db, metadata);
    return db;
  } catch (error) {
    db.close();
    throw error;
  }
}

function seedDatabase(db, metadata) {
  db.exec('BEGIN');
  try {
    db.prepare(`INSERT INTO documents (id, metadata_json, seeded_at) VALUES (?, ?, ?)
      ON CONFLICT(id) DO UPDATE SET metadata_json = excluded.metadata_json`).run(
      metadata.document.id, JSON.stringify(metadata.document), new Date().toISOString(),
    );
    const upsertPage = db.prepare(`INSERT INTO pages (document_id, page_number, width, height, rotation) VALUES (?, ?, ?, ?, ?)
      ON CONFLICT(document_id, page_number) DO UPDATE SET width = excluded.width, height = excluded.height, rotation = excluded.rotation`);
    for (const page of metadata.pages) upsertPage.run(metadata.document.id, page.page_number, page.width, page.height, page.rotation);
    const upsertSource = db.prepare(`INSERT INTO sources (id, document_id, page_number, metadata_json) VALUES (?, ?, ?, ?)
      ON CONFLICT(id) DO UPDATE SET document_id = excluded.document_id, page_number = excluded.page_number, metadata_json = excluded.metadata_json`);
    for (const source of metadata.sources) upsertSource.run(source.id, source.document_id, source.page_number, JSON.stringify(source));
    db.exec('COMMIT');
  } catch (error) {
    db.exec('ROLLBACK');
    throw error;
  }
}

export function readMetadata(db, documentId, schemaVersion) {
  const document = db.prepare('SELECT metadata_json FROM documents WHERE id = ?').get(documentId);
  if (!document) return undefined;
  const pages = db.prepare('SELECT page_number, width, height, rotation FROM pages WHERE document_id = ? ORDER BY page_number').all(documentId);
  const sources = db.prepare('SELECT metadata_json FROM sources WHERE document_id = ? ORDER BY page_number, id').all(documentId);
  return { schema_version: schemaVersion, document: JSON.parse(document.metadata_json), pages: pages.map((page) => ({ ...page })), sources: sources.map((source) => JSON.parse(source.metadata_json)) };
}
