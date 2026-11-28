// Запросы к Python-серверу (code/app.py). Все расчёты — раскрой, цены, экспорт — остаются на сервере.
async function call(url, body) {
  const opt = body
    ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
    : {};
  const r = await fetch(url, opt);
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || `Ошибка сервера ${r.status}`);
  return j;
}

export const getState = () => call('/api/state');
export const getOrder = (id, part) =>
  call(`/api/order?id=${encodeURIComponent(id)}${part ? '&part=' + encodeURIComponent(part) : ''}`);
export const compare = (part, A, B, seed, timeLimit) =>
  call('/api/compare', { part, A, B, seed, ...(timeLimit ? { time_limit: +timeLimit } : {}) });
export const reserve = (part, remnant, plan_csv, version) => call('/api/reserve', { part, remnant, plan_csv, version });
export const useRemnant = part => call('/api/use', { part });
export const unreserve = part => call('/api/unreserve', { part });
export const managers = () => call('/api/managers');
export const saleCards = () => call('/api/sale_cards');
export const addRemnant = f => call('/api/remnant', f);
export const upload = (kind, content) => call('/api/upload', { kind, content });
export const reset = () => call('/api/reset', {});
export const quickFind = f => call('/api/quick', f);
export const quickConfirm = f => call('/api/quick/confirm', f);
export const ask = (q, order, part) => call('/api/ask', { q, order, part });
export const secondLife = part => call(`/api/second_life?part=${encodeURIComponent(part)}`);
export const data = () => call('/api/data');
export const uploadFiles = files => call('/api/upload_files', { files });
export const restore = id => call('/api/restore', id ? { id } : {});
export const queue = () => call('/api/queue');
export const queueDone = id => call('/api/queue/done', { id });
export const cancelCompares = keep => call('/api/compare/cancel', { keep }).catch(() => null);
