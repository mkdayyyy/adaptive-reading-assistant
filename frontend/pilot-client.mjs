const IDENTITY_KEY = 'reading-assistant.participant.v1';
const PREFIX = 'reading-assistant.pilot.v1:';

export function createPilotClient({ request, onState }) {
  let user = localStorage.getItem(IDENTITY_KEY);
  if (!user) {
    user = `participant-${crypto.randomUUID()}`;
    localStorage.setItem(IDENTITY_KEY, user);
  }
  let saved;
  try { saved = JSON.parse(localStorage.getItem(PREFIX + user) || '{}'); } catch { saved = {}; }
  saved.events ??= [];
  let session = null;
  let adaptation = null;
  let config = null;
  let chain = Promise.resolve();
  let flushing = null;

  function persist() {
    try { localStorage.setItem(PREFIX + user, JSON.stringify(saved)); }
    catch { throw new Error('Không lưu được mã phiên trên trình duyệt. Hãy cho phép lưu dữ liệu để khôi phục và gửi lại đúng thao tác.'); }
  }

  function envelope() {
    return { event_id: crypto.randomUUID(), occurred_at: new Date().toISOString(), versions: { contract: 't18.v1', app: 'HexPrism:0.1.0-rc1' } };
  }

  function call(path, options = {}) {
    return request(path, { ...options, headers: { ...options.headers, 'X-User-ID': user } });
  }

  async function refresh() {
    session = await call(`/sessions/${saved.session_id}`);
    adaptation = await call(`/sessions/${saved.session_id}/adaptation`);
    onState({ session, adaptation });
    return { session, adaptation };
  }

  async function flushPending() {
    if (!saved.session_id) return;
    while (saved.events.length) {
      const pending = saved.events[0];
      if (!pending.expected_revision) {
        await refresh();
        pending.expected_revision = adaptation.revision;
        persist();
      }
      const endpoint = pending.event.event_type.startsWith('adaptation.') ? 'adaptation' : 'events';
      try {
        await call(`/sessions/${saved.session_id}/${endpoint}`, { method: 'POST', body: JSON.stringify(pending) });
      } catch (error) {
        if ([400, 404, 409, 422].includes(error.httpStatus)) {
          saved.events.shift();
          persist();
          await refresh();
        }
        throw error;
      }
      saved.events.shift();
      persist();
      await refresh();
    }
  }

  function flush() {
    if (!flushing) flushing = flushPending().finally(() => { flushing = null; });
    return flushing;
  }

  function event(eventType, payload) {
    saved.events.push({ event: { ...envelope(), event_type: eventType, payload } });
    persist();
    chain = chain.catch(() => {}).then(flush);
    return chain;
  }

  async function init(documentId) {
    config = await call('/pilot/config');
    if (saved.session_id) {
      try {
        saved.restore ??= envelope();
        persist();
        await call(`/sessions/${saved.session_id}/restore`, { method: 'POST', body: JSON.stringify(saved.restore) });
        delete saved.restore;
        persist();
      } catch (error) {
        if (error.httpStatus !== 404) throw error;
        saved = { events: [] };
        persist();
      }
    }
    if (!saved.session_id) {
      saved.create ??= { ...envelope(), session_id: crypto.randomUUID(), document_id: documentId,
        current_level: 'M1', experimental_mode: 'adaptive' };
      persist();
      await call('/sessions', { method: 'POST', body: JSON.stringify(saved.create) });
      saved.session_id = saved.create.session_id;
      delete saved.create;
      persist();
    }
    await refresh();
    await flush();
    return { session, adaptation, config };
  }

  async function progress(documentId, pageNumber) {
    if (session?.document_id === documentId && session.page_number === pageNumber && !saved.events.length) return;
    return event('reading.progress', { document_id: documentId, page_number: pageNumber });
  }

  async function operation(kind, payload) {
    await chain.catch(() => {});
    await flush();
    if (saved.operation && (saved.operation.kind !== kind || JSON.stringify(saved.operation.payload) !== JSON.stringify(payload))) {
      throw new Error('Có lượt xử lý đang chờ khôi phục. Hãy tải lại trang để nhận kết quả của lượt đó.');
    }
    saved.operation ??= { operation_id: crypto.randomUUID(), kind, payload };
    persist();
    return resume();
  }

  async function resume() {
    if (!saved.operation) return null;
    const input = saved.operation;
    let response = await call(`/pilot/sessions/${saved.session_id}/operations`, { method: 'POST', body: JSON.stringify(input) });
    // Polling can be resumed after a timeout/reload without creating a new AI request.
    const deadline = Date.now() + (config.operation_timeout_seconds + 30) * 1000;
    while (response.status !== 'completed') {
      if (Date.now() > deadline) throw new Error('Kết quả đang được lưu. Tải lại trang để kiểm tra cùng mã thao tác.');
      await new Promise((resolve) => setTimeout(resolve, 700));
      response = await call(`/pilot/operations/${input.operation_id}`);
    }
    // A delayed HTTP response must not roll back a newer level/page decision.
    await refresh();
    if (adaptation.revision === response.adaptation.revision) adaptation = response.adaptation;
    delete saved.operation;
    try { persist(); } catch (error) { saved.operation = input; throw error; }
    onState({ session, adaptation });
    if (response.http_status >= 400) {
      const error = new Error(response.result.error?.message || 'Lượt xử lý chưa thành công.');
      error.code = response.result.error?.code;
      error.httpStatus = response.http_status;
      throw error;
    }
    return { kind: input.kind, result: response.result };
  }

  async function quizHistory(documentId) {
    await refresh();
    return { document_id: documentId, attempts: session.quizzes.map((item) => item.result)
      .filter((item) => item.document_id === documentId).reverse() };
  }

  async function downloadLogs(format) {
    const response = await fetch(`/api/v1/pilot/sessions/${saved.session_id}/logs?format=${format}`, { headers: { 'X-User-ID': user } });
    if (!response.ok) throw new Error('Chưa xuất được log của phiên.');
    const url = URL.createObjectURL(await response.blob());
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `pilot-${saved.session_id}.${format}`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  async function changeParticipant(value) {
    if (!/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(value)) throw new Error('Mã người tham gia dùng chữ, số và . _ : - (tối đa 128 ký tự).');
    await chain;
    if (saved.operation) throw new Error('Hãy nhận kết quả lượt xử lý hiện tại trước khi đổi người tham gia.');
    localStorage.setItem(IDENTITY_KEY, value);
    location.reload();
  }

  return { init, refresh, progress, event, operation, resume, quizHistory, downloadLogs, changeParticipant,
    user, get session() { return session; }, get adaptation() { return adaptation; },
    get ready() { return Boolean(session); }, get pending() { return Boolean(saved.operation); } };
}
