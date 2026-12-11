import * as pdfjs from '/vendor/pdfjs/pdf.mjs';
import { bboxToViewportRect } from '/shared/coordinates.mjs';
import { createQuiz } from '/quiz.mjs';
import { findReaderSource } from '/quiz-model.mjs';
import { createPilotClient } from '/pilot-client.mjs';
import {
  LEVEL_DESCRIPTIONS, PREFS_KEY, isCurrentAnswer, isLevel, levelMismatchNote, parsePrefs,
} from '/adaptation-model.mjs';

pdfjs.GlobalWorkerOptions.workerSrc = '/vendor/pdfjs/pdf.worker.mjs';

const $ = (id) => document.getElementById(id);
const state = {
  documents: [],
  mode: "mock",
  document: null,
  metadata: null,
  pdf: null,
  page: 1,
  zoom: 1,
  focusSource: null,
  selectedSource: null,
  // Free-text selection drawn by the user directly on the PDF text layer.
  // Shape: { text, page_number, document_id } or null.
  textSelection: null,
  answer: null,
  history: [],
  recommendation: null,
  prefs: loadPrefs(),
  ready: false,
  asking: false,
  feedbackBusy: new Set(),
};
let renderVersion = 0;
let renderTask = null;
let textLayerTask = null;
let renderQueue = Promise.resolve();
let resizeTimer;
let selectionDebounce;
let lastStageWidth = 0;
let retryAction = initialize;

function loadPrefs() {
  try { return parsePrefs(localStorage.getItem(PREFS_KEY)); } catch { return parsePrefs(null); }
}

function savePrefs() {
  try { localStorage.setItem(PREFS_KEY, JSON.stringify(state.prefs)); } catch { /* Private mode: keep the choice for this session only. */ }
}

async function rawApi(path, options = {}) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 180000);
  try {
    const response = await fetch(`/api/v1${path}`, {
      ...options,
      headers: { ...(options.body && !(options.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}), ...options.headers },
      signal: controller.signal,
    });
    const body = await response.json();
    if (!response.ok) {
      const error = new Error(body.error?.message || `Yêu cầu không thành công (${response.status}).`);
      error.code = body.error?.code;
      error.httpStatus = response.status;
      throw error;
    }
    return body;
  } catch (error) {
    if (error.name === 'AbortError') throw new Error('Kết nối mất quá nhiều thời gian. Hãy thử lại.');
    if (error instanceof TypeError) throw new Error('Không kết nối được API. Kiểm tra backend rồi thử lại.');
    throw error;
  } finally {
    clearTimeout(timeout);
  }
}

const pilot = createPilotClient({ request: rawApi, onState: applySessionState });

async function api(path, options = {}) {
  if (pilot.ready && options.method === 'POST') {
    const payload = options.body instanceof FormData ? null : JSON.parse(options.body || '{}');
    let kind;
    if (path === '/questions') kind = 'question';
    else if (path === '/quiz-attempts') kind = 'quiz';
    else if (/^\/questions\/[^/]+\/feedback$/.test(path)) {
      kind = 'feedback';
      payload.query_id = decodeURIComponent(path.split('/')[2]);
    }
    if (kind) {
      await pilot.progress(state.document.id, state.page);
      return (await pilot.operation(kind, payload)).result;
    }
  }
  if (pilot.ready && path.startsWith('/questions?')) {
    await pilot.refresh();
    const documentId = new URLSearchParams(path.split('?')[1]).get('document_id');
    return { questions: pilot.session.queries.map((item) => item.response)
      .filter((item) => item && (item.document_id === documentId || item.scope === 'collection')).reverse() };
  }
  if (pilot.ready && path.startsWith('/quiz-attempts?')) {
    return pilot.quizHistory(new URLSearchParams(path.split('?')[1]).get('document_id'));
  }
  return rawApi(path, options);
}

function applySessionState({ session, adaptation }) {
  state.prefs.locked = adaptation.keep_level;
  state.prefs.level = adaptation.effective_level;
  $('experiment-mode').value = adaptation.experimental_mode === 'baseline_m1' ? 'baseline_m1' : 'adaptive';
  $('level').disabled = adaptation.experimental_mode === 'baseline_m1';
  for (const option of $('level').options) option.disabled = adaptation.experimental_mode === 'baseline_m1' && option.value !== 'M1';
  setLevel(adaptation.effective_level);
  renderLock();
  if (adaptation.pending_proposal) {
    const proposal = adaptation.pending_proposal;
    renderRecommendation({ kind: 'propose', to: proposal.to_level, selectedLevel: adaptation.current_level,
      reason: `${proposal.reason}${quiz.hasQuiz() ? '' : ' PDF này chưa có quiz; đề nghị dựa trên phản hồi của bạn.'}`, proposal_id: proposal.proposal_id });
  } else {
    hideRecommendation();
    if (adaptation.evaluation) $('feedback-status').textContent = adaptation.evaluation.reason;
    if (adaptation.keep_level) $('feedback-status').textContent = `Bạn đang giữ mức ${adaptation.current_level}. Hệ thống không đề nghị thêm.`;
  }
  $('session-status').textContent = `Phiên ${session.session_id.slice(0, 8)} · Trang ${session.page_number}`;
}

function scheduleProgress() {
  if (!state.ready || !pilot.ready) return;
  // progress() persists the event before its first await, including on an immediate reload.
  pilot.progress(state.document.id, state.page)
    .catch((error) => setStatus(error.message, true, () => pilot.progress(state.document.id, state.page)));
}

function setStatus(message = '', isError = false, retry = null) {
  $('global-status').hidden = !message;
  $('global-status').classList.toggle('error', isError);
  $('global-status-text').textContent = message;
  $('retry-button').hidden = !retry;
  if (retry) retryAction = retry;
}

function makeElement(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function sourceName(source) {
  const section = (source.section || '').replace(/\s+/g, ' ').trim();
  if (section && section.length <= 64) return section;
  const text = (source.text || source.quote || '').replace(/\s+/g, ' ').trim();
  if (text) return text.length > 72 ? `${text.slice(0, 71)}…` : text;
  return section || `Đoạn nguồn ${source.id}`;
}

function sourceQuote(source, maxLength = 90) {
  const text = (source.quote || source.text || '').replace(/\s+/g, ' ').trim();
  return text.length > maxLength ? `${text.slice(0, maxLength - 1)}…` : text;
}

// Provenance comes as structured data; show the fields people can read instead of
// dumping the raw JSON into the rail.
function formatProvenance(provenance) {
  if (!provenance || typeof provenance !== 'object') return 'Chưa có thông tin xuất xứ.';
  const parts = [];
  if (provenance.author) parts.push(provenance.author);
  if (provenance.license) parts.push(`Giấy phép: ${provenance.license}`);
  if (provenance.description) parts.push(provenance.description);
  return parts.join(' · ') || 'Chưa có thông tin xuất xứ.';
}

// A source may carry per-line boxes (bounding_boxes) extracted in T04, letting a
// multi-line passage highlight each wrapped line precisely. Older/mock sources
// provide only a single bbox; both shapes resolve to a non-empty box array here.
function sourceBoxes(source) {
  if (Array.isArray(source.bounding_boxes) && source.bounding_boxes.length) return source.bounding_boxes;
  return source.bbox ? [source.bbox] : [];
}

function refreshSourceList() {
  const container = $('source-list');
  container.replaceChildren();
  for (const source of state.metadata.sources) {
    const button = makeElement('button', 'source-link');
    button.type = 'button';
    button.dataset.sourceId = source.id;
    button.classList.toggle('active', state.focusSource?.id === source.id);
    button.setAttribute('aria-pressed', String(state.selectedSource?.id === source.id));
    const copy = makeElement('span', 'source-copy');
    copy.append(makeElement('strong', '', sourceName(source)), makeElement('small', '', `Trang ${source.page_number} · Đoạn có dẫn nguồn`));
    button.append(makeElement('span', 'source-page', String(source.page_number).padStart(2, '0')), copy);
    button.addEventListener('click', () => activateSource(source, true));
    container.append(button);
  }
  $('source-count').textContent = String(state.metadata.sources.length).padStart(2, '0');
}

function refreshSelection() {
  const source = state.selectedSource;
  const textSel = state.textSelection;
  const hasSelection = Boolean(source || textSel);
  $('selected-passage').hidden = !hasSelection;
  $('question-context').hidden = !hasSelection;
  if (source && !textSel) {
    $('passage-location').textContent = `NGUỒN ĐÃ CHỌN · TRANG ${source.page_number}`;
    $('passage-text').textContent = source.text;
    $('question-context-text').textContent = `Đang hỏi về: ${sourceName(source)}`;
  } else if (textSel) {
    $('passage-location').textContent = `ĐOẠN BÔI ĐEN · TRANG ${textSel.page_number}`;
    $('passage-text').textContent = textSel.text;
    const preview = textSel.text.length > 60 ? `${textSel.text.slice(0, 57)}…` : textSel.text;
    $('question-context-text').textContent = `Đang hỏi về đoạn đã bôi đen: “${preview}”`;
  }
  refreshSourceList();
}

async function activateSource(source, selectForQuestion = false) {
  if (source.document_id && state.document && source.document_id !== state.document.id) {
    await initialize(source.document_id, { keepAnswer: true });
    if (!state.ready || state.document.id !== source.document_id) return;
  }
  state.metadata.sources = state.metadata.sources.map((item) => item.id === source.id ? { ...item, ...source } : item);
  state.focusSource = source;
  if (selectForQuestion) {
    state.selectedSource = source;
    state.textSelection = null;
    refreshSelection();
  } else {
    refreshSourceList();
  }
  if (state.page !== source.page_number) {
    state.page = source.page_number;
    queueRender(true);
    scheduleProgress();
  } else {
    drawOverlays();
    scrollToSource(source);
  }
}

function scrollToSource(source) {
  const overlays = [...$('source-overlays').children].filter((element) => element.dataset.sourceId === source.id);
  if (!overlays.length) return;
  const stage = $('pdf-stage');
  const stageRect = stage.getBoundingClientRect();
  // Center on the union of the source's line boxes so a multi-line passage is
  // framed as one block rather than snapping to its first line.
  const top = Math.min(...overlays.map((element) => element.getBoundingClientRect().top));
  const bottom = Math.max(...overlays.map((element) => element.getBoundingClientRect().bottom));
  const targetTop = stage.scrollTop + (top - stageRect.top) - (stage.clientHeight - (bottom - top)) / 2;
  const reduceMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  stage.scrollTo({ top: Math.max(0, targetTop), behavior: reduceMotion ? 'auto' : 'smooth' });
}

let currentViewport = null;
let currentPageHeight = null;

function drawOverlays() {
  const layer = $('source-overlays');
  layer.replaceChildren();
  if (!currentViewport || !state.metadata) return;
  for (const source of state.metadata.sources.filter((item) => item.page_number === state.page)) {
    const boxes = sourceBoxes(source);
    const isActive = state.focusSource?.id === source.id;
    const isSelected = state.selectedSource?.id === source.id;
    boxes.forEach((box, lineIndex) => {
      let rect;
      try {
        rect = bboxToViewportRect(box, currentPageHeight, currentViewport);
      } catch {
        // Skip a malformed line box rather than dropping the whole highlight.
        return;
      }
      const button = makeElement('button', 'source-highlight');
      button.type = 'button';
      button.dataset.testid = 'source-highlight';
      button.dataset.sourceId = source.id;
      button.dataset.pageNumber = String(source.page_number);
      button.dataset.lineIndex = String(lineIndex);
      button.classList.toggle('active', isActive);
      button.setAttribute('aria-label', `Chọn nguồn: ${sourceName(source)}, trang ${source.page_number}`);
      button.setAttribute('aria-pressed', String(isSelected));
      // Only the first line box carries the accessible label/title; extra line
      // boxes are decorative companions of the same source to avoid repetition.
      if (lineIndex > 0) button.setAttribute('aria-hidden', 'true');
      button.title = `${sourceName(source)} · Bấm để hỏi về đoạn này`;
      Object.assign(button.style, { left: `${rect.left}px`, top: `${rect.top}px`, width: `${rect.width}px`, height: `${rect.height}px` });
      button.addEventListener('click', () => activateSource(source, true));
      layer.append(button);
    });
  }
}

function updateReaderControls() {
  $('page-number').textContent = String(state.page);
  $('previous-page').disabled = !state.pdf || state.page <= 1;
  $('next-page').disabled = !state.pdf || state.page >= state.pdf.numPages;
  $('zoom-out').disabled = !state.pdf || state.zoom <= 0.75;
  $('zoom-in').disabled = !state.pdf || state.zoom >= 2;
  $('zoom-value').textContent = `${Math.round(state.zoom * 100)}%`;
  $('pdf-canvas').setAttribute('aria-label', `Trang ${state.page} của tài liệu ${state.document?.title || 'PDF'}`);
}

function queueRender(scrollToFocusedSource = false, { opening = false } = {}) {
  if (!state.pdf) return Promise.resolve();
  const version = ++renderVersion;
  renderTask?.cancel();
  textLayerTask?.cancel();
  updateReaderControls();
  renderQueue = renderQueue.catch(() => {}).then(async () => {
    if (version !== renderVersion) return;
    $('pdf-loading').hidden = false;
    $('paper-shell').hidden = true;
    currentViewport = null;
    $('source-overlays').replaceChildren();
    clearTextLayer();
    try {
      const page = await state.pdf.getPage(state.page);
      if (version !== renderVersion) return;
      const stage = $('pdf-stage');
      const stageStyle = getComputedStyle(stage);
      const availableWidth = stage.clientWidth - parseFloat(stageStyle.paddingLeft) - parseFloat(stageStyle.paddingRight);
      const originalViewport = page.getViewport({ scale: 1 });
      const scale = (Math.max(150, availableWidth) / originalViewport.width) * state.zoom;
      const viewport = page.getViewport({ scale });
      const outputScale = Math.min(window.devicePixelRatio || 1, 2);
      const canvas = $('pdf-canvas');
      canvas.width = Math.floor(viewport.width * outputScale);
      canvas.height = Math.floor(viewport.height * outputScale);
      canvas.style.width = `${viewport.width}px`;
      canvas.style.height = `${viewport.height}px`;
      $('paper-shell').style.width = `${viewport.width}px`;
      $('paper-shell').style.height = `${viewport.height}px`;
      const context = canvas.getContext('2d', { alpha: false });
      renderTask = page.render({
        canvasContext: context,
        viewport,
        transform: outputScale === 1 ? null : [outputScale, 0, 0, outputScale, 0, 0],
        background: '#ffffff',
      });
      await renderTask.promise;
      if (version !== renderVersion) return;
      currentViewport = viewport;
      const pageMetadata = state.metadata.pages.find((item) => item.page_number === state.page);
      currentPageHeight = pageMetadata.height;
      drawOverlays();
      $('page-size').textContent = `${Math.round(pageMetadata.width)} × ${Math.round(pageMetadata.height)} pt`;
      $('pdf-loading').hidden = true;
      $('paper-shell').hidden = false;
      if (scrollToFocusedSource && state.focusSource?.page_number === state.page) scrollToSource(state.focusSource);
      // Render the selectable text layer without blocking page readiness. The
      // canvas, overlays and ask-button must be usable even if the text layer
      // is slow or fails; selection is an enhancement layered on top.
      renderTextLayer(page, viewport, version);
    } catch (error) {
      if (error.name !== 'RenderingCancelledException' && version === renderVersion) {
        $('pdf-loading').hidden = true;
        if (opening) throw error;
        setStatus(`Không hiển thị được trang PDF: ${error.message}`, true, () => queueRender());
      }
    } finally {
      renderTask = null;
    }
  });
  return renderQueue;
}

function clearTextLayer() {
  const layer = $('text-layer');
  layer.replaceChildren();
  layer.removeAttribute('data-page-number');
}

async function renderTextLayer(page, viewport, version) {
  const layer = $('text-layer');
  clearTextLayer();
  // Size and position the HTML text layer so every glyph lines up 1:1 with the
  // canvas bitmap below it. pdf.js sizes text divs from --total-scale-factor,
  // so it must equal viewport.scale (user_unit is 1 for this fixture).
  layer.style.setProperty('--scale-factor', String(viewport.scale));
  layer.style.setProperty('--total-scale-factor', String(viewport.scale));
  layer.style.width = `${viewport.width}px`;
  layer.style.height = `${viewport.height}px`;
  if (typeof pdfjs.TextLayer !== 'function') return;
  try {
    const textContent = await page.getTextContent();
    if (version !== renderVersion) return;
    const task = new pdfjs.TextLayer({ textContentSource: textContent, container: layer, viewport });
    textLayerTask = task;
    await task.render();
    if (version !== renderVersion || textLayerTask !== task) {
      task.cancel?.();
      clearTextLayer();
      return;
    }
    layer.dataset.pageNumber = String(state.page);
  } catch (error) {
    if (error?.name !== 'AbortException' && error?.name !== 'RenderingCancelledException' && version === renderVersion) {
      // A failed text layer must not break page rendering; selection simply stays off for this page.
      clearTextLayer();
    }
  } finally {
    if (version === renderVersion) textLayerTask = null;
  }
}

function normalizeSelectedText(raw) {
  // PDF text layers insert line-break elements; collapse runs of whitespace so
  // the passage reads naturally and survives schema length checks.
  return raw.replace(/\s+/g, ' ').trim();
}

function captureTextSelection() {
  const layer = $('text-layer');
  if (layer.hidden || layer.offsetParent === null) return;
  const selection = window.getSelection();
  if (!selection || selection.isCollapsed || selection.rangeCount === 0) return;
  // Only accept selections that start and end inside the current page text layer.
  const range = selection.getRangeAt(0);
  if (!layer.contains(range.commonAncestorContainer)) return;
  const text = normalizeSelectedText(selection.toString());
  if (text.length < 3) return;
  state.textSelection = {
    text,
    page_number: state.page,
    document_id: state.document?.id ?? null,
  };
  // A free-text selection replaces any previously chosen predefined source.
  state.selectedSource = state.metadata.sources.find((source) => source.page_number === state.page && normalizeSelectedText(source.text).includes(text)) || null;
  state.focusSource = null;
  refreshSelection();
  drawOverlays();
  // Make the quoted passage immediately actionable: prefill a question so the
  // user can press "Giải thích giúp tôi" right away for what they highlighted.
  const questionBox = $('question');
  if (state.ready && questionBox.value.trim().length === 0) {
    const preview = text.length > 120 ? `${text.slice(0, 117)}…` : text;
    questionBox.value = `Giải thích giúp tôi đoạn: “${preview}”`;
  }
  if (state.ready) $('ask-button').disabled = false;
}

function clearSelectionContext() {
  state.selectedSource = null;
  state.focusSource = null;
  state.textSelection = null;
  const selection = window.getSelection();
  if (selection) selection.removeAllRanges();
  refreshSelection();
  drawOverlays();
}

function renderHistory() {
  $('history-section').hidden = !state.history.length;
  $('history-count').textContent = `${state.history.length}`;
  const container = $('history-list');
  container.replaceChildren();
  for (const answer of state.history.slice(0, 5)) {
    const button = makeElement('button', 'history-item');
    button.type = 'button';
    button.title = answer.question;
    button.append(makeElement('span', '', '↶'), makeElement('span', '', answer.question), makeElement('small', '', answer.level));
    button.addEventListener('click', () => {
      showAnswer(answer);
      if (answer.citations.length) activateSource(answer.citations[0]);
    });
    container.append(button);
  }
}

// The badge and note always describe the level the answer was generated with, never the dropdown.
function refreshAnswerLevel() {
  if (!state.answer) return;
  $('answer-level').textContent = state.answer.level;
  const note = levelMismatchNote(state.answer.level, $('level').value);
  $('answer-level-note').textContent = note;
  $('answer-level-note').hidden = !note;
}

function hideRecommendation() {
  state.recommendation = null;
  $('adaptation-prompt').hidden = true;
}

function showAnswer(answer) {
  state.answer = answer;
  hideRecommendation();
  const clarification = answer.status === 'needs_clarification';
  const ungrounded = answer.status !== 'answered';
  $('answer-empty').hidden = true;
  $('answer-card').hidden = false;
  refreshAnswerLevel();
  $('answer-question').textContent = answer.question;
  $('answer-text').textContent = answer.answer;
  $('answer-text').classList.toggle('insufficient', ungrounded);
  $('feedback-status').textContent = '';
  $('feedback-status').classList.remove('note');
  $('feedback-area').hidden = answer.status !== 'answered';
  const feedback = pilot.session?.feedback.filter((item) => item.query_id === answer.id).at(-1);
  for (const id of ['understood', 'not-understood']) {
    $(id).setAttribute('aria-pressed', String(Boolean(feedback && feedback.understood === (id === 'understood'))));
    $(id).disabled = state.feedbackBusy.has(answer.id);
  }
  const container = $('citations');
  container.replaceChildren();
  if (ungrounded) {
    // No fabricated citations: say plainly there is not enough evidence and
    // clear any lingering highlight from a previous answer.
    container.append(makeElement('p', 'citations-empty', clarification
      ? 'Cần làm rõ câu hỏi. Bạn có thể trả lời ở ô đặt câu hỏi.'
      : 'Chưa đủ căn cứ trong tài liệu để dẫn nguồn cho câu hỏi này.'));
    state.focusSource = null;
    drawOverlays();
    return;
  }
  container.append(makeElement('p', '', 'KIỂM CHỨNG TRONG TÀI LIỆU'));
  answer.citations.forEach((source, index) => {
    const button = makeElement('button', 'citation-button');
    button.type = 'button';
    button.dataset.testid = 'citation-button';
    button.dataset.sourceId = source.id;
    button.setAttribute('aria-label', `Xem nguồn ${index + 1}: ${sourceName(source)}, trang ${source.page_number}`);
    const copy = makeElement('span', 'citation-copy');
    copy.append(
      makeElement('strong', '', `${source.file_name || state.document.file_name} · ${sourceName(source)}`),
      makeElement('small', 'citation-location', `Trang ${source.page_number} · Xem đoạn được tô sáng`),
      makeElement('small', 'citation-quote', `“${sourceQuote(source)}”`),
    );
    button.append(makeElement('span', 'citation-index', `[${index + 1}]`), copy, makeElement('span', '', '↗'));
    button.addEventListener('click', () => activateSource(source));
    container.append(button);
  });
}

async function askQuestion(event) {
  event.preventDefault();
  if (!state.ready || state.asking) return;
  const question = $('question').value.trim();
  if (question.length < 3) {
    setStatus('Hãy nhập câu hỏi có ít nhất 3 ký tự.', true);
    $('question').focus();
    return;
  }
  state.asking = true;
  $('document-select').disabled = true;
  $('upload-button').disabled = true;
  $('ask-button').disabled = true;
  $('ask-form').setAttribute('aria-busy', 'true');
  $('ask-button-text').textContent = 'Đang đọc lại tài liệu…';
  setStatus();
  try {
    const request = { document_id: state.document.id, question, level: $('level').value, scope: $('query-scope').value };
    if (state.textSelection && !state.selectedSource) throw new Error('Đoạn chọn đi qua nhiều nguồn. Hãy chọn phần nằm trong một đoạn tô màu hoặc bỏ chọn để hỏi toàn tài liệu.');
    if (state.selectedSource && request.scope === 'document') {
      request.source_id = state.selectedSource.id;
      if (state.textSelection) request.selected_text = state.textSelection.text;
    }
    const answer = await api('/questions', { method: 'POST', body: JSON.stringify(request) });
    showAnswer(answer);
    state.history = [answer, ...state.history.filter((item) => item.id !== answer.id)];
    renderHistory();
    if (answer.citations.length) activateSource(answer.citations[0]);
  } catch (error) {
    setStatus(error.message, true, () => askQuestion({ preventDefault() {} }));
  } finally {
    state.asking = false;
    $('document-select').disabled = false;
    $('upload-button').disabled = false;
    $('ask-button').disabled = !state.ready;
    $('ask-form').setAttribute('aria-busy', 'false');
    $('ask-button-text').textContent = 'Giải thích giúp tôi';
  }
}

function renderRecommendation(recommendation) {
  state.recommendation = recommendation;
  const status = $('feedback-status');
  status.classList.remove('note');
  $('adaptation-prompt').hidden = true;
  if (recommendation.kind === 'propose') {
    $('adaptation-text').textContent = `Hệ thống đề nghị chuyển từ ${recommendation.selectedLevel} sang ${recommendation.to} cho các câu hỏi tiếp theo. Mức đang chọn vẫn là ${recommendation.selectedLevel} cho đến khi bạn đồng ý.`;
    $('adaptation-reason').textContent = recommendation.reason;
    $('confirm-level').textContent = `Đồng ý chuyển sang ${recommendation.to}`;
    $('adaptation-prompt').hidden = false;
    status.textContent = 'Đã ghi nhận phản hồi. Bạn quyết định có đổi mức hay không.';
  } else if (recommendation.kind === 'locked') {
    status.textContent = `Đã ghi nhận phản hồi. Bạn đang giữ mức ${recommendation.selectedLevel} nên đề nghị ${recommendation.to} không được áp dụng. ${recommendation.reason} Bỏ giữ mức nếu muốn xem đề nghị.`;
    status.classList.add('note');
  } else {
    status.textContent = `Đã ghi nhận phản hồi. ${recommendation.reason}`;
  }
}

async function sendFeedback(understood) {
  const answer = state.answer;
  if (!answer || state.feedbackBusy.has(answer.id)) return;
  const answerId = answer.id;
  state.feedbackBusy.add(answerId);
  for (const id of ['understood', 'not-understood']) $(id).disabled = true;
  hideRecommendation();
  $('feedback-status').classList.remove('note');
  $('feedback-status').textContent = 'Đang lưu phản hồi…';
  try {
    const response = await api(`/questions/${encodeURIComponent(answerId)}/feedback`, {
      method: 'POST', body: JSON.stringify({ understood }),
    });
    // The user may have opened another answer while this request was in flight: drop the result.
    if (!isCurrentAnswer(state.answer?.id, answerId)) return;
    $('understood').setAttribute('aria-pressed', String(understood));
    $('not-understood').setAttribute('aria-pressed', String(!understood));
    applySessionState({ session: pilot.session, adaptation: pilot.adaptation });
  } catch (error) {
    if (isCurrentAnswer(state.answer?.id, answerId)) $('feedback-status').textContent = `Chưa lưu được phản hồi: ${error.message}`;
  } finally {
    state.feedbackBusy.delete(answerId);
    if (isCurrentAnswer(state.answer?.id, answerId)) for (const id of ['understood', 'not-understood']) $(id).disabled = false;
  }
}

// Quiz sources open through the reader's own metadata: same document, same passage ID and same
// physical page, then the usual highlight. A page number alone is never enough.
function openQuizSource(quizSource) {
  if (!state.ready) {
    // The new PDF is still loading; navigating now would address the previous document's pages.
    quiz.setStatus('Tài liệu đang được mở. Hãy thử lại sau giây lát.', true);
    return true;
  }
  const source = findReaderSource(state.metadata, state.document?.id, quizSource);
  if (!source) return false;
  activateSource(source);
  const reduceMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  $('pdf-stage').scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'center' });
  return true;
}

const quiz = createQuiz({ $, makeElement, api, openSource: openQuizSource });

function updateLevelDescription() {
  $('level-description').textContent = LEVEL_DESCRIPTIONS[$('level').value];
}

function renderLock() {
  const locked = state.prefs.locked;
  $('level-lock').setAttribute('aria-pressed', String(locked));
  $('level-lock-text').textContent = locked ? `Đang giữ mức ${$('level').value} · Bỏ giữ` : 'Giữ mức này';
  $('level-lock-hint').textContent = locked
    ? 'Hệ thống sẽ không đề nghị đổi mức cho đến khi bạn bỏ giữ.'
    : 'Giữ mức để không nhận đề nghị đổi mức sau khi phản hồi.';
}

// The only places the selected level changes: the dropdown, or accepting a recommendation.
function setLevel(level, { persist = true } = {}) {
  if (!isLevel(level) || $('level').querySelector(`option[value="${level}"]`)?.disabled) return;
  $('level').value = level;
  updateLevelDescription();
  if (persist) { state.prefs.level = level; savePrefs(); }
  renderLock();
  refreshAnswerLevel();
  // A proposal for the level the user just picked themselves is moot.
  if (state.recommendation?.kind === 'propose' && state.recommendation.to === level) hideRecommendation();
}

async function initialize(preferredId = null, { keepAnswer = false, requirePreferred = false, onReady } = {}) {
  state.ready = false;
  quiz.reset();
  $('ask-button').disabled = true;
  $('document-select').disabled = true;
  setStatus();
  $('connection-text').textContent = 'Đang kết nối';
  $('connection').classList.remove('error', 'connected');
  try {
    const [health, documentResponse] = await Promise.all([api('/health'), api('/documents')]);
    state.mode = health.mode;
    state.documents = documentResponse.documents;
    if (!state.documents.length) throw new Error('Chưa có tài liệu sẵn sàng.');
    if (!pilot.ready) await pilot.init(state.documents[0].id);
    const targetId = preferredId || pilot.session.document_id;
    const sourceDocument = state.documents.find((d) => d.id === targetId) || (requirePreferred ? null : state.documents[0]);
    if (!sourceDocument) throw new Error('Chưa có tài liệu sẵn sàng.');
    const [metadata, history] = await Promise.all([
      api(`/documents/${encodeURIComponent(sourceDocument.id)}/sources`),
      api(`/questions?document_id=${encodeURIComponent(sourceDocument.id)}`),
    ]);
    renderVersion += 1;
    renderTask?.cancel();
    textLayerTask?.cancel?.();
    await renderQueue.catch(() => {});
    if (state.pdf) await state.pdf.destroy();
    state.document = sourceDocument;
    state.metadata = metadata;
    state.history = history.questions;
    state.selectedSource = null;
    state.textSelection = null;
    state.focusSource = null;
    state.page = preferredId ? 1 : Math.min(pilot.session.page_number, sourceDocument.page_count);
    if (!keepAnswer) {
      state.answer = null;
      $('answer-card').hidden = true;
      $('answer-empty').hidden = false;
    }
    $('document-select').replaceChildren(...state.documents.map((doc) => {
      const option = makeElement('option', '', `${doc.file_name} · ${doc.page_count} trang`);
      option.value = doc.id;
      option.selected = doc.id === sourceDocument.id;
      return option;
    }));
    $('document-count').textContent = String(state.documents.length).padStart(2, '0');
    $('api-mode').textContent = health.mode === 'rag' ? 'RAG · M1/M2/M3' : 'Chế độ mô phỏng';
    $('api-mode').title = health.mode === 'rag' ? 'Gọi retrieval và Gemini thật' : 'Câu trả lời mẫu';
    applySessionState({ session: pilot.session, adaptation: pilot.adaptation });
    $('query-scope').disabled = health.mode !== 'rag';
    $('upload-form').hidden = health.mode !== 'rag';
    $('suggested-questions').hidden = health.mode === 'rag';
    $('document-title').textContent = sourceDocument.title;
    $('document-description').textContent = `${sourceDocument.file_name} · ${sourceDocument.page_count} trang`;
    $('document-hash').textContent = sourceDocument.sha256;
    $('provenance-text').textContent = formatProvenance(sourceDocument.provenance);
    $('open-pdf').href = sourceDocument.pdf_url;
    refreshSelection();
    renderHistory();
    void quiz.load(sourceDocument);
    // Load bounded local PDFs in one request; download-manager hooks can intercept ranges.
    state.pdf = await pdfjs.getDocument({ url: `/api/v1/documents/${encodeURIComponent(sourceDocument.id)}/content`,
      disableRange: true, disableStream: true, standardFontDataUrl: '/vendor/pdfjs/standard_fonts/' }).promise;
    $('page-total').textContent = String(state.pdf.numPages);
    await queueRender(false, { opening: true });
    await pilot.progress(sourceDocument.id, state.page);
    state.ready = true;
    $('ask-button').disabled = false;
    $('document-select').disabled = false;
    $('connection-text').textContent = health.mode === 'rag' ? 'RAG sẵn sàng' : 'Mock sẵn sàng';
    $('connection').classList.add('connected');
    updateReaderControls();
    const latest = state.history[0];
    if (!keepAnswer && latest) showAnswer(latest);
    applySessionState({ session: pilot.session, adaptation: pilot.adaptation });
    if (pilot.pending) {
      setStatus('Đang khôi phục kết quả lượt xử lý trước…');
      const recovered = await pilot.resume();
      if (recovered?.kind === 'question') {
        showAnswer(recovered.result);
        state.history = [recovered.result, ...state.history.filter((item) => item.id !== recovered.result.id)];
        renderHistory();
      }
      else if (recovered?.kind === 'quiz') await quiz.load(state.document);
      applySessionState({ session: pilot.session, adaptation: pilot.adaptation });
      setStatus('Đã khôi phục kết quả của lượt xử lý trước.');
    }
    onReady?.();
  } catch (error) {
    $('connection-text').textContent = 'Chưa kết nối';
    $('connection').classList.add('error');
    $('pdf-loading').hidden = true;
    quiz.setStatus('Chưa mở được tài liệu nên chưa tải quiz.', true);
    setStatus(error.message, true, () => initialize(preferredId, { keepAnswer, requirePreferred, onReady }));
  }
}

$('document-select').addEventListener('change', (event) => initialize(event.target.value));
$('query-scope').addEventListener('change', () => { if (state.metadata) clearSelectionContext(); });
$('upload-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const file = $('upload-file').files[0];
  if (!file) return;
  const form = new FormData();
  form.append('file', file);
  form.append('subject', $('upload-subject').value.trim());
  $('upload-button').disabled = true;
  setStatus('Đang tải và lập chỉ mục PDF. Vui lòng chờ…');
  try {
    const response = await api('/documents/upload', { method: 'POST', body: form });
    $('upload-form').reset();
    const openDocument = () => initialize(response.document_id, {
      requirePreferred: true,
      onReady: () => setStatus(response.duplicate ? 'Đã mở tài liệu có sẵn trong thư viện.' : `Đã thêm ${file.name}. PDF sẵn sàng để hỏi đáp.`),
    });
    if (response.status === 'processing') {
      setStatus('Tài liệu đang được lập chỉ mục. Bấm Thử lại để mở sau khi xử lý xong.', false, openDocument);
    } else {
      await openDocument();
    }
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    $('upload-button').disabled = false;
  }
});

$('ask-form').addEventListener('submit', askQuestion);
$('retry-button').addEventListener('click', () => retryAction());
$('level').addEventListener('change', (event) => {
  pilot.event('level.changed', { level: event.target.value }).catch((error) => setStatus(error.message, true));
});
$('level-lock').addEventListener('click', () => {
  pilot.event('adaptation.settings_changed', { keep_level: !pilot.adaptation.keep_level })
    .catch((error) => setStatus(error.message, true));
});
$('clear-source').addEventListener('click', () => {
  clearSelectionContext();
});
// Capture free-text selections drawn directly on the PDF text layer.
$('text-layer').addEventListener('mouseup', () => {
  // Defer to let the browser finalize the selection range after mouseup.
  setTimeout(captureTextSelection, 0);
});
// Keyboard/touch selections that end outside mouseup still fire selectionchange.
document.addEventListener('selectionchange', () => {
  clearTimeout(selectionDebounce);
  selectionDebounce = setTimeout(captureTextSelection, 180);
});
$('previous-page').addEventListener('click', () => {
  if (state.page > 1) { state.page -= 1; $('pdf-stage').scrollTop = 0; queueRender(); scheduleProgress(); }
});
$('next-page').addEventListener('click', () => {
  if (state.pdf && state.page < state.pdf.numPages) { state.page += 1; $('pdf-stage').scrollTop = 0; queueRender(); scheduleProgress(); }
});
$('zoom-in').addEventListener('click', () => { state.zoom = Math.min(2, Math.round((state.zoom + 0.25) * 100) / 100); queueRender(); });
$('zoom-out').addEventListener('click', () => { state.zoom = Math.max(0.75, Math.round((state.zoom - 0.25) * 100) / 100); queueRender(); });
$('fit-page').addEventListener('click', () => { state.zoom = 1; queueRender(); });
$('understood').addEventListener('click', () => sendFeedback(true));
$('not-understood').addEventListener('click', () => sendFeedback(false));
$('confirm-level').addEventListener('click', async () => {
  const recommendation = state.recommendation;
  if (recommendation?.kind !== 'propose') return;
  try {
    await pilot.event('adaptation.decided', { proposal_id: recommendation.proposal_id, decision: 'accept' });
    $('feedback-status').textContent = `Đã chuyển sang ${pilot.adaptation.current_level} cho câu hỏi tiếp theo.`;
  } catch (error) { setStatus(error.message, true); }
});
$('dismiss-level').addEventListener('click', async () => {
  if (!state.recommendation?.proposal_id) return;
  try {
    await pilot.event('adaptation.decided', { proposal_id: state.recommendation.proposal_id, decision: 'reject' });
    $('feedback-status').textContent = `Đã giữ nguyên mức ${pilot.adaptation.current_level}.`;
  } catch (error) { setStatus(error.message, true); }
});
$('experiment-mode').addEventListener('change', (event) => {
  pilot.event('adaptation.settings_changed', { mode: event.target.value }).catch((error) => setStatus(error.message, true));
});
$('participant-id').value = pilot.user;
$('participant-form').addEventListener('submit', (event) => {
  event.preventDefault();
  pilot.changeParticipant($('participant-id').value.trim()).catch((error) => setStatus(error.message, true));
});
for (const format of ['csv', 'jsonl']) {
  $(`export-${format}`).addEventListener('click', () => pilot.downloadLogs(format).catch((error) => setStatus(error.message, true)));
}
$('ask-form').after($('adaptation-prompt'));
renderLock();
setLevel(state.prefs.level, { persist: false });for (const button of document.querySelectorAll('[data-question]')) {
  button.addEventListener('click', () => {
    $('question').value = button.dataset.question;
    const source = state.metadata?.sources.find((item) => item.id.includes(button.dataset.concept));
    if (source) activateSource(source, true);
    $('question').focus();
  });
}
new ResizeObserver((entries) => {
  const width = Math.round(entries[0].contentRect.width);
  if (width === lastStageWidth) return;
  lastStageWidth = width;
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => queueRender(), 100);
}).observe($('pdf-stage'));

initialize();
