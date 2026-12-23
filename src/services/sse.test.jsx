import { describe, expect, it } from 'vitest';
import { parseSSE } from './sse';

describe('parseSSE', () => {
  it('returns complete events and keeps the unfinished tail', () => {
    const { events, rest } = parseSSE('event: status\ndata: {"stage":"searching"}\n\nevent: delta\ndata: {"text":"EM');
    expect(events).toEqual([{ type: 'status', data: { stage: 'searching' } }]);
    expect(rest).toBe('event: delta\ndata: {"text":"EM');
  });
  it('handles CRLF, comments and a broken event without losing the next one', () => {
    const { events } = parseSSE(': ping\r\n\r\nevent: delta\r\ndata: {bad\r\n\r\nevent: delta\r\ndata: {"text":"लाख"}\r\n\r\n');
    expect(events).toEqual([{ type: 'delta', data: { text: 'लाख' } }]);
  });
});
