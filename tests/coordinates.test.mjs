import test from 'node:test';
import assert from 'node:assert/strict';
import { getDocument } from 'pdfjs-dist/legacy/build/pdf.mjs';
import { readFileSync } from 'node:fs';
import { bboxToViewportRect } from '../shared/coordinates.mjs';

test('PDF source rectangles survive zoom, rotation and inverse viewport mapping', async () => {
  const metadata = JSON.parse(readFileSync(new URL('../data/source-metadata.json', import.meta.url), 'utf8'));
  const pdf = await getDocument({ data: new Uint8Array(readFileSync(new URL('../data/hci-reading-sample.pdf', import.meta.url))), useSystemFonts: true }).promise;
  try {
    for (const source of metadata.sources) {
      const page = await pdf.getPage(source.page_number);
      for (const rotation of [0, 90, 180, 270]) {
        for (const scale of [0.5, 1, 1.75, 2]) {
          const viewport = page.getViewport({ scale, rotation });
          const rect = bboxToViewportRect(source.bbox, page.view[3], viewport);
          assert.ok(rect.left >= 0 && rect.top >= 0);
          assert.ok(rect.left + rect.width <= viewport.width);
          assert.ok(rect.top + rect.height <= viewport.height);
          const center = viewport.convertToPdfPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
          assert.ok(Math.abs(center[0] - source.bbox.x - source.bbox.width / 2) < 1e-7);
          assert.ok(Math.abs(center[1] - (page.view[3] - source.bbox.y - source.bbox.height / 2)) < 1e-7);
        }
      }
    }
  } finally { await pdf.destroy(); }
});

test('invalid geometry fails instead of silently placing highlights', () => {
  for (const bbox of [ { x: -1, y: 0, width: 1, height: 1 }, { x: 0, y: 0, width: NaN, height: 1 }, { x: 0, y: 0, width: 1, height: 0 } ]) {
    assert.throws(() => bboxToViewportRect(bbox, 792, {}), RangeError);
  }
});
