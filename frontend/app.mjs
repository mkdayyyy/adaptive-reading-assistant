import * as pdfjs from '/vendor/pdfjs/pdf.mjs';
import { bboxToViewportRect } from '/shared/coordinates.mjs';

pdfjs.GlobalWorkerOptions.workerSrc = '/vendor/pdfjs/pdf.worker.mjs';

const $ = (id) => document.getElementById(id);
const libraryDocuments = {
  'hci-reading-sample': {
    title: 'HCI Reading Notes',
    file_name: 'hci-reading-sample.pdf',
    pdf_url: '/files/hci-reading-sample.pdf',
    supportsQuestions: true,
  },
  'hci-the-human': {
    title: 'HCI · The Human',
    file_name: 'the-human.pdf',
    pdf_url: '/files/documents/hci-the-human.pdf',
    supportsQuestions: false,
  },
  'dsa-elementary-sorts': {
    title: 'DSA · Elementary Sorts',
    file_name: 'dsa-elementary-sorts.pdf',
    pdf_url: '/files/documents/dsa-elementary-sorts.pdf',
    supportsQuestions: false,
  },
};
const state = {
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
  suggestion: null,
  quizCatalog: null,
  quizQuestions: [],
  quizBusy: false,
  ready: false,
  asking: false,
  feedbackBusy: false,
};
let renderVersion = 0;
let renderTask = null;
let textLayerTask = null;
let renderQueue = Promise.resolve();
let resizeTimer;
let selectionDebounce;
let lastStageWidth = 0;
let retryAction = initialize;
let documentLoadVersion = 0;

async function api(path, options = {}) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 20000);
  try {
    const response = await fetch(`/api/v1${path}`, {
      ...options,
      headers: { ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...options.headers },
      signal: controller.signal,
    });
    const body = await response.json();
    if (!response.ok) throw new Error(body.error?.message || `Yêu cầu không thành công (${response.status}).`);
    return body;
  } catch (error) {
    if (error.name === 'AbortError') throw new Error('Kết nối mất quá nhiều thời gian. Hãy thử lại.');
    if (error instanceof TypeError) throw new Error('Không kết nối được API. Kiểm tra backend rồi thử lại.');
    throw error;
  } finally {
    clearTimeout(timeout);
  }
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
  return source.section || `Đoạn nguồn ${source.id}`;
}

function sourceQuote(source, maxLength = 90) {
  const text = (source.text || '').replace(/\s+/g, ' ').trim();
  return text.length > maxLength ? `${text.slice(0, maxLength - 1)}…` : text;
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
  if (!state.metadata.sources.length) {
    container.append(makeElement('p', 'muted', 'Chưa có metadata đoạn nguồn cho tài liệu này.'));
  }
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
  if (source) {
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

function activateSource(source, selectForQuestion = false) {
  // Prepare for multi-document reading: a citation may point at a different
  // document than the one on screen. Until that navigation exists, surface it
  // rather than silently highlighting the wrong page.
  if (source.document_id && state.document && source.document_id !== state.document.id) {
    console.warn(`Dẫn nguồn thuộc tài liệu khác (${source.document_id}); chưa hỗ trợ mở đa tài liệu.`);
  }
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

function queueRender(scrollToFocusedSource = false) {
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
      const pageMetadata = state.metadata.pages.find((item) => item.page_number === state.page) ?? {
        width: originalViewport.width,
        height: originalViewport.height,
      };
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
  state.selectedSource = null;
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

function showAnswer(answer) {
  state.answer = answer;
  state.suggestion = null;
  const insufficient = answer.status === 'insufficient_evidence';
  $('answer-empty').hidden = true;
  $('answer-card').hidden = false;
  $('answer-level').textContent = answer.level;
  $('answer-question').textContent = answer.question;
  $('answer-text').textContent = answer.answer;
  $('answer-text').classList.toggle('insufficient', insufficient);
  $('adaptation-prompt').hidden = true;
  $('feedback-status').textContent = '';
  $('feedback-area').hidden = answer.status !== 'answered';
  for (const id of ['understood', 'not-understood']) {
    $(id).setAttribute('aria-pressed', 'false');
    $(id).disabled = false;
  }
  const container = $('citations');
  container.replaceChildren();
  if (insufficient) {
    // No fabricated citations: say plainly there is not enough evidence and
    // clear any lingering highlight from a previous answer.
    container.append(makeElement('p', 'citations-empty', 'Chưa đủ căn cứ trong tài liệu để dẫn nguồn cho câu hỏi này.'));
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
      makeElement('strong', '', sourceName(source)),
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
  $('ask-button').disabled = true;
  $('ask-form').setAttribute('aria-busy', 'true');
  $('ask-button-text').textContent = 'Đang đọc lại tài liệu…';
  setStatus();
  try {
    const request = { document_id: state.document.id, question, level: $('level').value };
    if (state.selectedSource) request.source_id = state.selectedSource.id;
    const answer = await api('/questions', { method: 'POST', body: JSON.stringify(request) });
    showAnswer(answer);
    state.history = [answer, ...state.history.filter((item) => item.id !== answer.id)];
    renderHistory();
    if (answer.citations.length) activateSource(answer.citations[0]);
  } catch (error) {
    setStatus(error.message, true, () => askQuestion({ preventDefault() {} }));
  } finally {
    state.asking = false;
    $('ask-button').disabled = !state.ready;
    $('ask-form').setAttribute('aria-busy', 'false');
    $('ask-button-text').textContent = 'Giải thích giúp tôi';
  }
}

async function sendFeedback(understood) {
  if (!state.answer || state.feedbackBusy) return;
  const answerId = state.answer.id;
  state.feedbackBusy = true;
  for (const id of ['understood', 'not-understood']) $(id).disabled = true;
  $('feedback-status').textContent = 'Đang lưu phản hồi…';
  try {
    const response = await api(`/questions/${encodeURIComponent(answerId)}/feedback`, {
      method: 'POST', body: JSON.stringify({ understood }),
    });
    if (state.answer?.id !== answerId) return;
    $('understood').setAttribute('aria-pressed', String(understood));
    $('not-understood').setAttribute('aria-pressed', String(!understood));
    $('feedback-status').textContent = understood ? 'Đã ghi nhận. Cảm ơn bạn đã chia sẻ!' : 'Đã ghi nhận. Bạn có thể thử một cách giải thích rõ hơn.';
    state.suggestion = response.suggested_level;
    $('adaptation-prompt').hidden = !response.suggested_level || response.suggested_level === $('level').value;
    if (!$('adaptation-prompt').hidden) {
      $('adaptation-text').textContent = `Gợi ý chuyển từ ${response.current_level} sang ${response.suggested_level} cho câu hỏi tiếp theo. Bạn quyết định mức phù hợp với mình.`;
      $('confirm-level').textContent = `Chuyển sang ${response.suggested_level}`;
    }
  } catch (error) {
    if (state.answer?.id === answerId) $('feedback-status').textContent = `Chưa lưu được phản hồi: ${error.message}`;
  } finally {
    state.feedbackBusy = false;
    if (state.answer?.id === answerId) for (const id of ['understood', 'not-understood']) $(id).disabled = false;
  }
}

function setQuizStatus(message, isError = false) {
  $('quiz-status').textContent = message;
  $('quiz-status').classList.toggle('error', isError);
}

function quizDocumentLabel(documentId) {
  return {
    'hci-reading-sample': `${state.document?.title ?? 'HCI Reading Notes'} · đang đọc`,
    'hci-the-human': 'HCI · The Human',
    'dsa-elementary-sorts': 'DSA · Elementary Sorts',
  }[documentId] ?? documentId;
}

function clearQuizResults() {
  state.quizQuestions = [];
  $('quiz-form').hidden = true;
  $('quiz-list').replaceChildren();
  $('quiz-result').hidden = true;
  $('quiz-result').replaceChildren();
}

function updateQuizTopics() {
  const documentId = $('quiz-document').value;
  const topics = state.quizCatalog.topics.filter((item) => item.document_id === documentId);
  const topicSelect = $('quiz-topic');
  topicSelect.replaceChildren(new Option('Chọn chủ đề', ''));
  for (const topic of topics) {
    const label = `${topic.subject} · ${topic.topic_id.split('.').slice(1).join(' ').replaceAll('-', ' ')}`;
    topicSelect.add(new Option(label, topic.topic_id));
  }
  topicSelect.disabled = topics.length === 0;
  const sourceSelect = $('quiz-source');
  sourceSelect.replaceChildren(new Option('Tất cả nguồn trong chủ đề', ''));
  sourceSelect.disabled = true;
  $('quiz-load').disabled = true;
  clearQuizResults();
  if (!topics.length) {
    setQuizStatus(`Chưa có quiz phù hợp với tài liệu “${quizDocumentLabel(documentId)}”. Bạn vẫn có thể đặt câu hỏi và chọn mức giải thích bên dưới.`);
    return;
  }
  setQuizStatus('Chọn chủ đề đang học để chỉ xem quiz tương ứng.');
}

function updateQuizSources() {
  const documentId = $('quiz-document').value;
  const topicId = $('quiz-topic').value;
  const sources = state.quizCatalog.sources.filter((item) => item.document_id === documentId && item.topic_id === topicId);
  const sourceSelect = $('quiz-source');
  sourceSelect.replaceChildren(new Option('Tất cả nguồn trong chủ đề', ''));
  for (const source of sources) {
    const label = `${source.source_id} · trang ${source.page_number}`;
    sourceSelect.add(new Option(label, source.source_id));
  }
  sourceSelect.disabled = !topicId || sources.length === 0;
  $('quiz-load').disabled = !topicId;
  clearQuizResults();
  if (topicId) setQuizStatus('Bấm “Tải quiz phù hợp” để xem câu hỏi theo chủ đề và nguồn đã chọn.');
  else setQuizStatus('Chọn chủ đề đang học để chỉ xem quiz tương ứng.');
}

function quizSourceLink(source) {
  const link = makeElement('a', 'quiz-source-link', `Nguồn ${source.source_id} · trang ${source.page_number}`);
  link.href = `/files/documents/${encodeURIComponent(source.document_id)}.pdf#page=${source.page_number}`;
  link.target = '_blank';
  link.rel = 'noopener';
  return link;
}

function renderQuizQuestions(questions) {
  const container = $('quiz-list');
  container.replaceChildren();
  for (const [index, question] of questions.entries()) {
    const card = makeElement('fieldset', 'quiz-question');
    const legend = makeElement('legend', '', `${index + 1}. ${question.stem}`);
    const meta = makeElement('div', 'quiz-question-meta');
    meta.append(makeElement('span', '', question.difficulty), quizSourceLink(question.source));
    card.append(legend, meta);
    for (const option of question.options) {
      const optionId = `quiz-${question.id}-${option.id}`;
      const label = makeElement('label', 'quiz-option');
      const input = document.createElement('input');
      input.type = 'radio';
      input.name = `answer-${question.id}`;
      input.value = option.id;
      input.required = true;
      input.dataset.questionId = question.id;
      input.id = optionId;
      label.htmlFor = optionId;
      label.append(input, makeElement('span', 'quiz-option-id', option.id), makeElement('span', '', option.text));
      card.append(label);
    }
    container.append(card);
  }
}

async function loadQuizzes() {
  const documentId = $('quiz-document').value;
  const topicId = $('quiz-topic').value;
  if (!documentId || !topicId) {
    updateQuizTopics();
    return;
  }
  clearQuizResults();
  $('quiz-load').disabled = true;
  setQuizStatus('Đang tải quiz theo chủ đề và nguồn đã chọn…');
  const query = new URLSearchParams({ document_id: documentId, topic_id: topicId });
  if ($('quiz-source').value) query.set('source_id', $('quiz-source').value);
  try {
    const response = await api(`/quizzes?${query}`);
    state.quizQuestions = response.questions;
    if (!response.questions.length) {
      $('quiz-form').hidden = true;
      setQuizStatus('Không có quiz phù hợp với chủ đề và nguồn đang chọn. Bạn vẫn có thể tiếp tục hỏi đáp và chọn mức hỗ trợ.');
      return;
    }
    renderQuizQuestions(response.questions);
    $('quiz-form').hidden = false;
    setQuizStatus(`${response.questions.length} câu hỏi phù hợp với chủ đề và nguồn đang học.`);
  } catch (error) {
    setQuizStatus(`Chưa tải được quiz: ${error.message} Hỏi đáp vẫn hoạt động bình thường.`, true);
  } finally {
    $('quiz-load').disabled = !topicId;
  }
}

function renderQuizAttempt(attempt, questions = state.quizQuestions) {
  const result = $('quiz-result');
  result.replaceChildren();
  result.hidden = false;
  const { correct, total, percentage } = attempt.score;
  result.append(makeElement('h4', '', `Kết quả: ${correct}/${total} câu đúng · ${percentage}%`));
  const stems = new Map(questions.map((question) => [question.id, question.stem]));
  for (const answer of attempt.answers) {
    const item = makeElement('article', `quiz-answer-result ${answer.is_correct ? 'correct' : 'incorrect'}`);
    item.append(
      makeElement('strong', '', `${answer.is_correct ? 'Đúng' : 'Chưa đúng'} · ${stems.get(answer.question_id) ?? answer.question_id}`),
      makeElement('p', '', `Đáp án của bạn: ${answer.selected_option} · Đáp án đúng: ${answer.correct_option}`),
      makeElement('p', 'quiz-explanation', answer.explanation),
      quizSourceLink(answer.source),
    );
    result.append(item);
  }
}

async function loadQuizHistory(documentId) {
  try {
    const response = await api(`/quiz-attempts?document_id=${encodeURIComponent(documentId)}`);
    const container = $('quiz-history-list');
    container.replaceChildren();
    $('quiz-history').hidden = response.attempts.length === 0;
    for (const attempt of response.attempts.slice(0, 5)) {
      const date = new Date(attempt.created_at).toLocaleString('vi-VN');
      const item = makeElement('p', 'quiz-history-item', `${attempt.topic_id} · ${attempt.score.correct}/${attempt.score.total} (${attempt.score.percentage}%) · ${date}`);
      container.append(item);
    }
  } catch (error) {
    $('quiz-history').hidden = true;
    setQuizStatus(`Chưa tải được kết quả quiz đã lưu: ${error.message} Hỏi đáp vẫn hoạt động bình thường.`, true);
  }
}

async function submitQuiz(event) {
  event.preventDefault();
  if (state.quizBusy || !state.quizQuestions.length) return;
  const selected = new Map([...$('quiz-form').querySelectorAll('input[type="radio"]:checked')]
    .map((input) => [input.dataset.questionId, input.value]));
  if (selected.size !== state.quizQuestions.length) {
    setQuizStatus('Hãy chọn một đáp án cho mỗi câu trước khi nộp.', true);
    $('quiz-form').querySelector('input[type="radio"]:not(:checked)')?.focus();
    return;
  }
  const request = {
    document_id: $('quiz-document').value,
    topic_id: $('quiz-topic').value,
    answers: state.quizQuestions.map((question) => ({ question_id: question.id, selected_option: selected.get(question.id) })),
  };
  const submittedQuestions = [...state.quizQuestions];
  if ($('quiz-source').value) request.source_id = $('quiz-source').value;
  state.quizBusy = true;
  $('quiz-submit').disabled = true;
  for (const id of ['quiz-document', 'quiz-topic', 'quiz-source', 'quiz-load']) $(id).disabled = true;
  setQuizStatus('Đang chấm và lưu kết quả…');
  try {
    const attempt = await api('/quiz-attempts', { method: 'POST', body: JSON.stringify(request) });
    renderQuizAttempt(attempt, submittedQuestions);
    setQuizStatus('Đã chấm điểm và lưu kết quả vào SQLite.');
    await loadQuizHistory(request.document_id);
  } catch (error) {
    setQuizStatus(`Chưa nộp được quiz: ${error.message}`, true);
  } finally {
    state.quizBusy = false;
    $('quiz-submit').disabled = false;
    $('quiz-document').disabled = false;
    $('quiz-topic').disabled = $('quiz-topic').options.length <= 1;
    $('quiz-source').disabled = $('quiz-source').options.length <= 1;
    $('quiz-load').disabled = !$('quiz-topic').value;
  }
}

async function initializeQuiz() {
  try {
    state.quizCatalog = await api('/quizzes/catalog');
    const documentSelect = $('quiz-document');
    documentSelect.replaceChildren();
    const documents = [
      { document_id: state.document.id },
      ...state.quizCatalog.documents.filter((item) => item.document_id !== state.document.id),
    ];
    for (const document of documents) {
      documentSelect.add(new Option(quizDocumentLabel(document.document_id), document.document_id));
    }
    documentSelect.value = state.document.id;
    documentSelect.disabled = false;
    updateQuizTopics();
    await loadQuizHistory(state.document.id);
  } catch (error) {
    setQuizStatus(`Không kết nối được dịch vụ quiz: ${error.message} Hỏi đáp và chọn mức hỗ trợ vẫn hoạt động bình thường.`, true);
  }
}

function updateLevelDescription() {
  $('level-description').textContent = {
    M1: 'Ngắn gọn, vào ý chính', M2: 'Có diễn giải và ví dụ', M3: 'Chia nhỏ theo từng bước',
  }[$('level').value];
}

async function initialize() {
  await openDocument('hci-reading-sample');
}

function updateLibrarySelection(documentId) {
  for (const button of document.querySelectorAll('.library-item[data-document-id]')) {
    const active = button.dataset.documentId === documentId;
    if (active) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
    button.querySelector('.library-open').textContent = active ? '●' : '↗';
  }
}

async function openDocument(documentId) {
  const documentConfig = libraryDocuments[documentId];
  if (!documentConfig) {
    setStatus('Không tìm thấy tài liệu đã chọn.', true);
    return;
  }
  if (state.document?.id === documentId) return;
  const version = ++documentLoadVersion;
  state.ready = false;
  $('ask-button').disabled = true;
  $('question').disabled = true;
  $('connection-text').textContent = 'Đang mở tài liệu';
  $('connection').classList.remove('error', 'connected');
  $('pdf-loading').hidden = false;
  $('paper-shell').hidden = true;
  setStatus();
  renderTask?.cancel();
  textLayerTask?.cancel();
  try {
    let sourceDocument;
    let metadata;
    let history;
    const setupRequests = documentId === 'hci-reading-sample'
      ? Promise.all([
        api('/documents'),
        api(`/documents/${encodeURIComponent(documentId)}/sources`),
        api(`/questions?document_id=${encodeURIComponent(documentId)}`),
      ])
      : Promise.resolve(null);
    const [setup, pdf] = await Promise.all([
      setupRequests,
      pdfjs.getDocument({ url: documentConfig.pdf_url, standardFontDataUrl: '/vendor/pdfjs/standard_fonts/' }).promise,
    ]);
    const [documentResponse, sourceMetadata, questionHistory] = setup ?? [null, null, null];
    if (version !== documentLoadVersion) {
      await pdf.destroy();
      return;
    }
    sourceDocument = documentResponse?.documents.find((item) => item.id === documentId) ?? {
      id: documentId,
      ...documentConfig,
      page_count: pdf.numPages,
    };
    metadata = sourceMetadata ?? {
      schema_version: '1.0.0',
      document: sourceDocument,
      pages: [],
      sources: [],
    };
    history = questionHistory?.questions ?? [];
    if (state.pdf) await state.pdf.destroy();
    state.document = sourceDocument;
    state.metadata = metadata;
    state.history = history;
    state.pdf = pdf;
    state.page = 1;
    state.zoom = 1;
    state.focusSource = null;
    state.selectedSource = null;
    state.textSelection = null;
    state.answer = null;
    state.suggestion = null;
    $('question').value = '';
    $('question').disabled = !documentConfig.supportsQuestions;
    $('answer-empty').hidden = false;
    $('answer-card').hidden = true;
    $('selected-passage').hidden = true;
    $('question-context').hidden = true;
    $('document-title').textContent = sourceDocument.title;
    $('document-description').textContent = `${sourceDocument.file_name} · ${pdf.numPages} trang`;
    $('document-hash').textContent = sourceDocument.sha256 ?? 'Chưa có metadata SHA-256.';
    $('provenance-text').textContent = sourceDocument.provenance
      ? (typeof sourceDocument.provenance === 'string' ? sourceDocument.provenance : JSON.stringify(sourceDocument.provenance))
      : 'Tài liệu tham khảo được cung cấp trong bộ tài liệu học tập.';
    $('open-pdf').href = sourceDocument.pdf_url;
    $('page-total').textContent = String(pdf.numPages);
    $('document-support').hidden = documentConfig.supportsQuestions;
    $('suggested-questions').hidden = !documentConfig.supportsQuestions;
    $('ask-button').disabled = true;
    $('document-support').textContent = documentConfig.supportsQuestions
      ? ''
      : 'Đang đọc PDF. Hỏi đáp hiện được bật cho HCI Reading Notes; bạn vẫn có thể làm quiz theo tài liệu này.';
    updateLibrarySelection(documentId);
    refreshSourceList();
    renderHistory();
    $('source-count').textContent = String(metadata.sources.length).padStart(2, '0');
    if (state.quizCatalog) {
      $('quiz-document').value = documentId;
      updateQuizTopics();
      void loadQuizHistory(documentId);
    }
    await queueRender();
    state.ready = true;
    $('question').disabled = !documentConfig.supportsQuestions;
    $('ask-button').disabled = !documentConfig.supportsQuestions;
    $('connection-text').textContent = 'API & DB sẵn sàng';
    $('connection').classList.add('connected');
    updateReaderControls();
    if (!state.quizCatalog) void initializeQuiz();
  } catch (error) {
    if (version !== documentLoadVersion) return;
    $('connection-text').textContent = 'Chưa kết nối';
    $('connection').classList.add('error');
    $('pdf-loading').hidden = true;
    setStatus(error.message, true, () => openDocument(documentId));
  }
}

$('library-list')?.addEventListener('click', (event) => {
  const button = event.target.closest('.library-item[data-document-id]');
  if (!button) return;
  void openDocument(button.dataset.documentId);
});
$('ask-form').addEventListener('submit', askQuestion);
$('quiz-document').addEventListener('change', () => {
  updateQuizTopics();
  if (state.quizCatalog) void loadQuizHistory($('quiz-document').value);
});
$('quiz-topic').addEventListener('change', updateQuizSources);
$('quiz-load').addEventListener('click', loadQuizzes);
$('quiz-form').addEventListener('submit', submitQuiz);
$('retry-button').addEventListener('click', () => retryAction());
$('level').addEventListener('change', updateLevelDescription);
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
  if (state.page > 1) { state.page -= 1; $('pdf-stage').scrollTop = 0; queueRender(); }
});
$('next-page').addEventListener('click', () => {
  if (state.pdf && state.page < state.pdf.numPages) { state.page += 1; $('pdf-stage').scrollTop = 0; queueRender(); }
});
$('zoom-in').addEventListener('click', () => { state.zoom = Math.min(2, Math.round((state.zoom + 0.25) * 100) / 100); queueRender(); });
$('zoom-out').addEventListener('click', () => { state.zoom = Math.max(0.75, Math.round((state.zoom - 0.25) * 100) / 100); queueRender(); });
$('fit-page').addEventListener('click', () => { state.zoom = 1; queueRender(); });
$('understood').addEventListener('click', () => sendFeedback(true));
$('not-understood').addEventListener('click', () => sendFeedback(false));
$('confirm-level').addEventListener('click', () => {
  if (!state.suggestion) return;
  $('level').value = state.suggestion;
  updateLevelDescription();
  $('adaptation-prompt').hidden = true;
  $('feedback-status').textContent = `Đã chuyển sang ${state.suggestion} cho câu hỏi tiếp theo.`;
  state.suggestion = null;
});
$('dismiss-level').addEventListener('click', () => { state.suggestion = null; $('adaptation-prompt').hidden = true; });
for (const button of document.querySelectorAll('[data-question]')) {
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
