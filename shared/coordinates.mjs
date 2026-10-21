/** Convert top-left, unrotated PDF points to CSS pixels using a PDF.js viewport.
 * CSS canvas size must equal viewport.width/height; devicePixelRatio is render-only.
 */
export function bboxToViewportRect(bbox, pageHeight, viewport) {
  const { x, y, width, height } = bbox;
  if (![x, y, width, height, pageHeight].every(Number.isFinite) || x < 0 || y < 0 || width <= 0 || height <= 0) {
    throw new RangeError('Invalid PDF bounding box');
  }
  const rect = viewport.convertToViewportRectangle([x, pageHeight - y - height, x + width, pageHeight - y]);
  return { left: Math.min(rect[0], rect[2]), top: Math.min(rect[1], rect[3]), width: Math.abs(rect[2] - rect[0]), height: Math.abs(rect[3] - rect[1]) };
}
