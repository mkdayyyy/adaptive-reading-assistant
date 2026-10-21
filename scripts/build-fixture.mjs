import { createHash } from 'node:crypto';
import { mkdir, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { getDocument, Util } from 'pdfjs-dist/legacy/build/pdf.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const WIDTH = 612;
const HEIGHT = 792;

// Original, self-authored course notes. These are real text objects in the PDF;
// the metadata below is extracted from that PDF rather than invented positions.
const LESSONS = [
  {
    label: '01 / Interaction foundations',
    sources: [
      {
        id: 's1-visibility',
        section: 'Visibility of system status',
        lines: [
          'A system should keep learners informed about what is happening.',
          'When a document loads, show a visible progress indicator and current state.',
          'After the operation finishes, confirm success or explain the next action.',
          'Visible status reduces uncertainty while students wait for a response.',
        ],
      },
      {
        id: 's2-control',
        section: 'User control and freedom',
        lines: [
          'Learners need a clear way to undo actions and leave an unwanted state.',
          'Provide controls to cancel a request, clear a selection, and return to a source.',
          'Ask for consent before changing the explanation level or replacing an answer.',
          'Keep the previous explanation available so the learner can compare versions.',
        ],
      },
    ],
  },
  {
    label: '02 / Supporting comprehension',
    sources: [
      {
        id: 's3-feedback',
        section: 'Meaningful feedback',
        lines: [
          'Feedback should connect an action with a clear, useful result.',
          'After a learner asks a question, show an answer with a page reference.',
          'Highlight the supporting passage so the learner can check the evidence.',
          'If the source is insufficient, state that limitation and ask for more context.',
        ],
      },
      {
        id: 's4-adaptation',
        section: 'Adaptive help',
        lines: [
          'Adaptive help offers different levels of detail for the same learning goal.',
          'Start with a short explanation and offer examples or step-by-step guidance.',
          'Use learner feedback and quiz results to suggest a different level of help.',
          'Change the level only after the learner accepts the suggestion.',
        ],
      },
    ],
  },
];

function escapePdf(value) {
  if (/[^\x20-\x7e]/u.test(value)) throw new Error('Fixture text must use ASCII.');
  return value.replaceAll('\\', '\\\\').replaceAll('(', '\\(').replaceAll(')', '\\)');
}

function textAt(text, x, y, size, font = 'F1', color = '0.13 0.18 0.25') {
  return `BT /${font} ${size} Tf ${color} rg 1 0 0 1 ${x} ${y} Tm (${escapePdf(text)}) Tj ET\n`;
}

function pageStream(lesson, index) {
  let stream = '0.97 0.98 0.98 rg 0 0 612 792 re f\n';
  stream += '0.04 0.42 0.43 rg 48 714 36 4 re f\n';
  stream += textAt('HCI Reading Notes', 48, 675, 29, 'F2');
  stream += textAt(lesson.label, 48, 647, 12, 'F1', '0.24 0.36 0.40');
  stream += '0.80 0.85 0.86 RG 0.7 w 48 623 m 564 623 l S\n';
  for (let i = 0; i < lesson.sources.length; i += 1) {
    const source = lesson.sources[i];
    const headingY = 574 - i * 202;
    stream += textAt(`0${index * 2 + i + 1}`, 48, headingY, 11, 'F2', '0.04 0.42 0.43');
    stream += textAt(source.section, 78, headingY - 1, 17, 'F2');
    source.lines.forEach((line, j) => {
      stream += textAt(line, 48, headingY - 37 - j * 20, 11.5);
    });
  }
  stream += '0.80 0.85 0.86 RG 0.7 w 48 90 m 564 90 l S\n';
  stream += textAt('Nhom 4 | Self-authored course fixture | CC0-1.0', 48, 65, 9, 'F1', '0.30 0.40 0.43');
  stream += textAt(`${index + 1} / 2`, 541, 65, 9, 'F1', '0.30 0.40 0.43');
  return stream;
}

function createPdf() {
  const streams = LESSONS.map(pageStream);
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> /Contents 7 0 R >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> /Contents 8 0 R >>',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>',
    ...streams.map((stream) => `<< /Length ${Buffer.byteLength(stream, 'ascii')} >>\nstream\n${stream}endstream`),
    '<< /Title (HCI Reading Notes) /Author (Nhom 4) /Subject (Self-authored HCI reading fixture; CC0-1.0) >>',
  ];
  // Deliberately no timestamps or random document IDs: rebuilding is byte stable.
  let pdf = '%PDF-1.4\n';
  const offsets = [0];
  objects.forEach((object, i) => {
    offsets.push(Buffer.byteLength(pdf, 'ascii'));
    pdf += `${i + 1} 0 obj\n${object}\nendobj\n`;
  });
  const xrefOffset = Buffer.byteLength(pdf, 'ascii');
  pdf += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  pdf += offsets.slice(1).map((offset) => `${String(offset).padStart(10, '0')} 00000 n \n`).join('');
  pdf += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R /Info 9 0 R >>\nstartxref\n${xrefOffset}\n%%EOF\n`;
  return Buffer.from(pdf, 'ascii');
}

export function sha256(bytes) {
  return createHash('sha256').update(bytes).digest('hex');
}

export function round(value) {
  return Math.round(value * 1000) / 1000;
}

export async function extractPdf(bytes) {
  const pdf = await getDocument({
    data: Uint8Array.from(bytes),
    standardFontDataUrl: `${path.join(ROOT, 'node_modules/pdfjs-dist/standard_fonts').replaceAll('\\', '/')}/`,
    useSystemFonts: false,
  }).promise;
  try {
    const pages = [];
    const itemsByPage = [];
    for (let pageNumber = 1; pageNumber <= pdf.numPages; pageNumber += 1) {
      const page = await pdf.getPage(pageNumber);
      const viewport = page.getViewport({ scale: 1 });
      const content = await page.getTextContent();
      pages.push({ page_number: pageNumber, width: viewport.width, height: viewport.height, rotation: page.rotate });
      itemsByPage.push(content.items.filter((item) => 'str' in item && item.str.trim()).map((item) => {
        const transformed = Util.transform(viewport.transform, item.transform);
        const fontHeight = Math.hypot(transformed[2], transformed[3]);
        const style = content.styles[item.fontName];
        const ascent = style.ascent ?? 0.8;
        const descent = style.descent ?? -0.2;
        return {
          text: item.str,
          x: transformed[4],
          y: transformed[5] - fontHeight * ascent,
          width: item.width,
          height: fontHeight * (ascent - descent),
        };
      }));
      page.cleanup();
    }
    return { pages, itemsByPage };
  } finally {
    await pdf.destroy();
  }
}

// The union includes each line's font ascent/descent envelope. Coordinates have
// a top-left origin, +x right, +y down, measured in PDF points (1/72 inch).
export function boundingBox(items) {
  const x = Math.min(...items.map((item) => item.x));
  const y = Math.min(...items.map((item) => item.y));
  return {
    x: round(x),
    y: round(y),
    width: round(Math.max(...items.map((item) => item.x + item.width)) - x),
    height: round(Math.max(...items.map((item) => item.y + item.height)) - y),
  };
}

export function findQuote(items, quote) {
  for (let start = 0; start < items.length; start += 1) {
    const selected = [];
    for (let end = start; end < items.length; end += 1) {
      selected.push(items[end]);
      const candidate = selected.map((item) => item.text).join(' ');
      if (candidate === quote) return selected;
      if (!quote.startsWith(candidate)) break;
    }
  }
  throw new Error(`Quote does not match PDF text: ${quote.slice(0, 70)}`);
}

export async function buildFixture() {
  const bytes = createPdf();
  const extracted = await extractPdf(bytes);
  const metadata = {
    schema_version: '1.0.0',
    document: {
      id: 'hci-reading-sample',
      title: 'HCI Reading Notes',
      file_name: 'hci-reading-sample.pdf',
      page_count: 2,
      pdf_url: '/files/hci-reading-sample.pdf',
      sha256: sha256(bytes),
      provenance: {
        kind: 'self_authored',
        author: 'Nhom 4',
        license: 'CC0-1.0',
        description: 'Original English HCI reading notes authored for this project fixture. The two-page PDF is generated deterministically by scripts/build-fixture.mjs; it is not an excerpt from a published textbook or the one-page group proposal.',
      },
    },
    pages: extracted.pages,
    sources: LESSONS.flatMap((lesson, i) => lesson.sources.map((source) => {
      const quote = source.lines.join(' ');
      const items = findQuote(extracted.itemsByPage[i], quote);
      return {
        id: source.id,
        document_id: 'hci-reading-sample',
        page_number: i + 1,
        bbox: boundingBox(items),
        coordinate_system: 'pdf_points_top_left',
        text: items.map((item) => item.text).join(' '),
        section: source.section,
      };
    })),
  };
  await mkdir(path.join(ROOT, 'data'), { recursive: true });
  await writeFile(path.join(ROOT, 'data/hci-reading-sample.pdf'), bytes);
  await writeFile(path.join(ROOT, 'data/source-metadata.json'), `${JSON.stringify(metadata, null, 2)}\n`);
  console.log(`Built ${metadata.document.file_name}: 2 pages, ${metadata.sources.length} extracted source regions.`);
  console.log(`SHA-256: ${metadata.document.sha256}`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  await buildFixture();
}
