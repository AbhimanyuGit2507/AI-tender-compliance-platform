// Server-sent events over fetch, so the token travels in the Authorization header and never in the URL.
import api, { ApiError } from './api';

/** Split a text buffer into complete SSE events. Returns the events and the unfinished remainder. */
export function parseSSE(buffer) {
  const events = [];
  let rest = buffer.replace(/\r\n/g, '\n');
  let i;
  while ((i = rest.indexOf('\n\n')) >= 0) {
    const lines = rest.slice(0, i).split('\n');
    rest = rest.slice(i + 2);
    const type = lines.find((l) => l.startsWith('event:'))?.slice(6).trim() || 'message';
    const data = lines.filter((l) => l.startsWith('data:')).map((l) => l.slice(5).trimStart()).join('\n');
    if (!data) continue;
    try {
      events.push({ type, data: JSON.parse(data) });
    } catch { /* a broken event is skipped, the stream goes on */ }
  }
  return { events, rest };
}

/** POST and read the reply as events. Rejects with ApiError for failures that happen before the stream starts. */
export async function postSSE(endpoint, body, { signal, onEvent }) {
  const res = await api.request(endpoint, {
    method: 'POST',
    headers: { Accept: 'text/event-stream' },
    body: JSON.stringify(body),
    signal,
  });
  if (!(res instanceof Response) || !res.body) throw new ApiError(0, 'no_stream', 'The answer could not be loaded. Try again.', null);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = '';
  for (;;) {
    const { value, done } = await reader.read();
    buf += done ? decoder.decode() : decoder.decode(value, { stream: true });
    const out = parseSSE(buf);
    buf = out.rest;
    out.events.forEach(onEvent);
    if (done) return;
  }
}
