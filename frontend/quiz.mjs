import {
  buildAnswers, buildAttemptRequest, pageLabel, sourcesForTopic, topicLabel, unavailableMessage,
} from '/quiz-model.mjs';

// Quiz panel for the document that is open in the reader. Every request carries that document's ID,
// and a response that arrives after the reader switched documents is dropped.
export function createQuiz({ $, makeElement, api, openSource }) {
  const quiz = { token: 0, document: null, catalog: null, questions: [], scope: null, busy: false };

  function setStatus(message, isError = false) {
    $('quiz-status').textContent = message;
    $('quiz-status').classList.toggle('error', isError);
  }

  function clearQuestions() {
    quiz.questions = [];
    quiz.scope = null;
    $('quiz-form').hidden = true;
    $('quiz-list').replaceChildren();
    $('quiz-result').hidden = true;
    $('quiz-result').replaceChildren();
  }

  function reset() {
    quiz.token += 1;
    quiz.document = null;
    quiz.catalog = null;
    quiz.busy = false;
    clearQuestions();
    $('quiz-controls').hidden = true;
    $('quiz-history').hidden = true;
    $('quiz-history-list').replaceChildren();
    $('quiz-document-label').textContent = '';
    setStatus('Đang kiểm tra quiz của tài liệu…');
  }

  function fillSources() {
    const topicId = $('quiz-topic').value;
    const select = $('quiz-source');
    select.replaceChildren(new Option('Tất cả đoạn nguồn', ''));
    for (const source of sourcesForTopic(quiz.catalog, topicId)) {
      const section = source.section.length > 48 ? `${source.section.slice(0, 47)}…` : source.section;
      select.add(new Option(`${pageLabel(source)} · ${section}`, source.source_id));
    }
  }

  function renderHistory(attempts) {
    const container = $('quiz-history-list');
    container.replaceChildren();
    $('quiz-history').hidden = attempts.length === 0;
    for (const attempt of attempts.slice(0, 8)) {
      const date = new Date(attempt.created_at).toLocaleString('vi-VN');
      const { correct, total, percentage } = attempt.score;
      const item = makeElement('p', 'quiz-history-item');
      item.dataset.testid = 'quiz-history-item';
      item.append(
        makeElement('strong', '', `${correct}/${total} · ${percentage}%`),
        makeElement('span', '', ` · ${topicLabel(attempt.topic_id)} · ${date}`),
      );
      container.append(item);
    }
  }

  async function loadHistory(documentId, token) {
    try {
      const response = await api(`/quiz-attempts?document_id=${encodeURIComponent(documentId)}`);
      if (token === quiz.token) renderHistory(response.attempts);
    } catch (error) {
      if (token !== quiz.token) return;
      $('quiz-history').hidden = true;
      setStatus(`Chưa tải được kết quả quiz đã lưu: ${error.message}`, true);
    }
  }

  async function load(document) {
    reset();
    const token = quiz.token;
    quiz.document = document;
    $('quiz-document-label').textContent = document.title;
    try {
      const catalog = await api(`/quizzes/catalog?document_id=${encodeURIComponent(document.id)}`);
      if (token !== quiz.token) return;
      quiz.catalog = catalog;
      if (!catalog.has_quiz) {
        setStatus(unavailableMessage(catalog));
        return;
      }
      const topics = $('quiz-topic');
      topics.replaceChildren(new Option(`Tất cả chủ đề (${catalog.question_count} câu)`, ''));
      for (const topic of catalog.topics) {
        topics.add(new Option(`${topicLabel(topic.topic_id)} (${topic.question_count})`, topic.topic_id));
      }
      fillSources();
      $('quiz-controls').hidden = false;
      const skipped = catalog.unresolved_count
        ? ` ${catalog.unresolved_count} câu chưa đối chiếu được với đoạn nguồn nên đã được bỏ qua.` : '';
      setStatus(`${catalog.question_count} câu hỏi ${catalog.subject} khớp đúng PDF này. Chọn chủ đề rồi bấm “Tải quiz”.${skipped}`);
      await loadHistory(document.id, token);
    } catch (error) {
      if (token === quiz.token) setStatus(`Chưa tải được quiz: ${error.message} Đọc và hỏi đáp vẫn hoạt động bình thường.`, true);
    }
  }

  function sourceButton(source, prefix = 'Mở nguồn') {
    const button = makeElement('button', 'quiz-source-link', `${prefix}: ${pageLabel(source)}`);
    button.type = 'button';
    button.dataset.testid = 'quiz-open-source';
    button.dataset.sourceId = source.source_id;
    button.dataset.pageNumber = String(source.page_number);
    button.setAttribute('aria-label', `${prefix} trong PDF: ${pageLabel(source)}, ${source.section}`);
    button.addEventListener('click', () => {
      if (!openSource(source)) setStatus('Không mở được nguồn: đoạn này không thuộc tài liệu đang mở.', true);
    });
    return button;
  }

  function renderQuestions(questions) {
    const container = $('quiz-list');
    container.replaceChildren();
    for (const [index, question] of questions.entries()) {
      const card = makeElement('fieldset', 'quiz-question');
      card.dataset.questionId = question.id;
      card.append(makeElement('legend', '', `${index + 1}. ${question.stem}`));
      const meta = makeElement('div', 'quiz-question-meta');
      meta.append(makeElement('span', '', question.difficulty), sourceButton(question.source));
      card.append(meta);
      for (const option of question.options) {
        const label = makeElement('label', 'quiz-option');
        const input = document.createElement('input');
        input.type = 'radio';
        input.name = `answer-${question.id}`;
        input.value = option.id;
        input.required = true;
        input.dataset.questionId = question.id;
        label.append(input, makeElement('span', 'quiz-option-id', option.id), makeElement('span', '', option.text));
        card.append(label);
      }
      container.append(card);
    }
  }

  async function loadQuestions() {
    if (!quiz.catalog?.has_quiz || quiz.busy) return;
    const token = quiz.token;
    const documentId = quiz.document.id;
    clearQuestions();
    $('quiz-load').disabled = true;
    setStatus('Đang tải quiz theo chủ đề và đoạn nguồn đã chọn…');
    const scope = { topicId: $('quiz-topic').value, sourceId: $('quiz-source').value };
    const query = new URLSearchParams({ document_id: documentId });
    if (scope.topicId) query.set('topic_id', scope.topicId);
    if (scope.sourceId) query.set('source_id', scope.sourceId);
    try {
      const response = await api(`/quizzes?${query}`);
      if (token !== quiz.token) return;
      quiz.questions = response.questions;
      quiz.scope = scope;
      renderQuestions(response.questions);
      $('quiz-form').hidden = false;
      setStatus(`${response.questions.length} câu hỏi đúng tài liệu “${quiz.document.title}”. Bấm “Mở nguồn” để xem đoạn được tô sáng trong PDF.`);
    } catch (error) {
      if (token === quiz.token) setStatus(`Chưa tải được quiz: ${error.message}`, true);
    } finally {
      if (token === quiz.token) $('quiz-load').disabled = false;
    }
  }

  function renderResult(attempt, questions) {
    const result = $('quiz-result');
    result.replaceChildren();
    result.hidden = false;
    const { correct, total, percentage } = attempt.score;
    const heading = makeElement('h3', '', `Kết quả: ${correct}/${total} câu đúng · ${percentage}%`);
    heading.dataset.testid = 'quiz-score';
    result.append(heading);
    const byId = new Map(questions.map((question) => [question.id, question]));
    for (const answer of attempt.answers) {
      const question = byId.get(answer.question_id);
      const optionText = (id) => question?.options.find((option) => option.id === id)?.text ?? '';
      const item = makeElement('article', `quiz-answer-result ${answer.is_correct ? 'correct' : 'incorrect'}`);
      item.append(
        makeElement('strong', '', `${answer.is_correct ? 'Đúng' : 'Chưa đúng'} · ${question?.stem ?? answer.question_id}`),
        makeElement('p', '', `Bạn chọn ${answer.selected_option}. ${optionText(answer.selected_option)}`),
        makeElement('p', '', `Đáp án đúng ${answer.correct_option}. ${optionText(answer.correct_option)}`),
        makeElement('p', 'quiz-explanation', answer.explanation),
        sourceButton(answer.source, 'Xem căn cứ'),
      );
      result.append(item);
    }
    const retry = makeElement('button', 'quiz-secondary-button', 'Làm lại quiz này');
    retry.type = 'button';
    // Re-render the questions already in hand: a retake is the same set, and it
    // stays synchronous so the form is never empty between a click and a reload.
    retry.addEventListener('click', () => {
      if (!quiz.questions.length) return loadQuestions();
      const repeated = quiz.questions;
      $('quiz-result').hidden = true;
      $('quiz-result').replaceChildren();
      $('quiz-list').replaceChildren();
      renderQuestions(repeated);
      $('quiz-form').hidden = false;
      setStatus(`${repeated.length} câu hỏi đúng tài liệu “${quiz.document.title}”. Bấm “Mở nguồn” để xem đoạn được tô sáng trong PDF.`);
    });
    result.append(retry);
  }

  async function submit(event) {
    event.preventDefault();
    if (quiz.busy || !quiz.questions.length) return;
    const selected = new Map([...$('quiz-form').querySelectorAll('input[type="radio"]:checked')]
      .map((input) => [input.dataset.questionId, input.value]));
    const answers = buildAnswers(quiz.questions, selected);
    if (!answers) {
      setStatus('Hãy chọn một đáp án cho mỗi câu trước khi nộp.', true);
      $('quiz-form').querySelector('input[type="radio"]:not(:checked)')?.focus();
      return;
    }
    const token = quiz.token;
    const documentId = quiz.document.id;
    const submitted = quiz.questions;
    quiz.busy = true;
    $('quiz-submit').disabled = true;
    $('quiz-load').disabled = true;
    setStatus('Đang chấm và lưu kết quả…');
    try {
      const attempt = await api('/quiz-attempts', {
        method: 'POST',
        body: JSON.stringify(buildAttemptRequest(documentId, quiz.scope.topicId, quiz.scope.sourceId, answers)),
      });
      if (token !== quiz.token) return;
      renderResult(attempt, submitted);
      setStatus('Đã chấm điểm và lưu kết quả vào SQLite; kết quả vẫn còn sau khi khởi động lại server.');
      await loadHistory(documentId, token);
    } catch (error) {
      if (token === quiz.token) setStatus(`Chưa nộp được quiz: ${error.message}`, true);
    } finally {
      if (token === quiz.token) {
        quiz.busy = false;
        $('quiz-submit').disabled = false;
        $('quiz-load').disabled = false;
      }
    }
  }

  $('quiz-topic').addEventListener('change', () => { fillSources(); clearQuestions(); });
  $('quiz-source').addEventListener('change', clearQuestions);
  $('quiz-load').addEventListener('click', loadQuestions);
  $('quiz-form').addEventListener('submit', submit);
  // Adaptation uses this only to explain its reasoning; quiz-less documents still adapt from feedback.
  const hasQuiz = () => quiz.catalog?.has_quiz === true;
  return { load, reset, setStatus, hasQuiz };
}
