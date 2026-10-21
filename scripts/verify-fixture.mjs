import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { boundingBox, extractPdf, findQuote, sha256 } from './build-fixture.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

export async function verifyFixture({
  pdfPath = path.join(ROOT, 'data/hci-reading-sample.pdf'),
  metadataPath = path.join(ROOT, 'data/source-metadata.json'),
} = {}) {
  const [bytes, rawMetadata] = await Promise.all([readFile(pdfPath), readFile(metadataPath, 'utf8')]);
  const metadata = JSON.parse(rawMetadata);
  assert.equal(metadata.schema_version, '1.0.0');
  assert.equal(metadata.document.id, 'hci-reading-sample');
  assert.equal(metadata.document.title, 'HCI Reading Notes');
  assert.equal(metadata.document.file_name, 'hci-reading-sample.pdf');
  assert.equal(metadata.document.pdf_url, '/files/hci-reading-sample.pdf');
  assert.equal(metadata.document.sha256, sha256(bytes), 'PDF SHA-256 mismatch: regenerate source metadata.');
  assert.equal(metadata.document.provenance.kind, 'self_authored');
  assert.equal(metadata.document.provenance.author, 'Nhom 4');
  assert.equal(metadata.document.provenance.license, 'CC0-1.0');
  assert.ok(metadata.document.provenance.description.length > 30, 'Missing honest fixture provenance.');

  // Always reopen the actual PDF. This also checks page count and dimensions;
  // stale JSON cannot pass by agreeing only with hard-coded fixture coordinates.
  const extracted = await extractPdf(bytes);
  assert.equal(extracted.pages.length, 2, 'Fixture must contain exactly two real PDF pages.');
  assert.equal(metadata.document.page_count, extracted.pages.length);
  assert.deepEqual(metadata.pages, extracted.pages, 'Page geometry differs from the actual PDF.');
  for (const page of extracted.pages) {
    assert.equal(page.width, 612);
    assert.equal(page.height, 792);
    assert.equal(page.rotation, 0);
  }

  assert.equal(metadata.sources.length, 4);
  assert.deepEqual(metadata.sources.map((source) => source.id), [
    's1-visibility', 's2-control', 's3-feedback', 's4-adaptation',
  ]);
  for (const source of metadata.sources) {
    assert.equal(source.document_id, metadata.document.id);
    assert.equal(source.coordinate_system, 'pdf_points_top_left');
    assert.ok(source.section.length > 0);
    assert.ok(Number.isInteger(source.page_number) && source.page_number >= 1 && source.page_number <= 2);
    assert.equal(source.page_number, source.id.startsWith('s1-') || source.id.startsWith('s2-') ? 1 : 2);
    assert.ok(typeof source.text === 'string' && source.text.length > 100, 'Expected a complete source paragraph.');
    const page = extracted.pages[source.page_number - 1];
    const matchingItems = findQuote(extracted.itemsByPage[source.page_number - 1], source.text);
    assert.deepEqual(source.bbox, boundingBox(matchingItems), `${source.id}: bounding box does not match PDF text.`);
    const { x, y, width, height } = source.bbox;
    assert.ok([x, y, width, height].every(Number.isFinite), `${source.id}: invalid coordinates.`);
    assert.ok(x >= 0 && y >= 0 && width > 0 && height > 0, `${source.id}: invalid bounds.`);
    assert.ok(x + width <= page.width && y + height <= page.height, `${source.id}: bounds exceed the page.`);
  }
  return { pages: extracted.pages.length, sources: metadata.sources.length, sha256: metadata.document.sha256 };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const result = await verifyFixture();
  console.log(`Fixture verified: ${result.pages} pages, ${result.sources} exact PDF quotations and bounding boxes.`);
  console.log(`SHA-256: ${result.sha256}`);
}
