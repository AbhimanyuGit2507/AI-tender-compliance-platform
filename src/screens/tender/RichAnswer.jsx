import { Fragment } from 'react';

// Renders the small markdown subset Ask answers use. Text only ever becomes React text nodes, never HTML.
const INLINE = /(\*\*[^*]+\*\*|(?:\[\d{1,2}\])[.,;:]?)/g;
const BULLET = /^\s*[-*•]\s+/;
const NUMBER = /^\s*\d{1,3}[.)]\s+/;
const isTableRow = (l) => /^\s*\|.*\|\s*$/.test(l);
const cells = (l) => l.trim().slice(1, -1).split('|').map((c) => c.trim());

/** Group lines into paragraphs, lists, headings and tables. */
export function toBlocks(text) {
  const blocks = [];
  let last = null;
  for (const line of String(text || '').split('\n')) {
    if (!line.trim()) { last = null; continue; }
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    if (heading) { blocks.push({ type: 'heading', text: heading[1] }); last = null; continue; }
    const type = isTableRow(line) ? 'table' : BULLET.test(line) ? 'ul' : NUMBER.test(line) ? 'ol' : 'p';
    if (type === 'table' && /^[\s|:-]+$/.test(line)) { if (last?.type === 'table') last.head = true; continue; }
    const value = type === 'table' ? cells(line) : line.replace(type === 'ul' ? BULLET : type === 'ol' ? NUMBER : /^\s+/, '');
    if (last?.type === type) last.items.push(value);
    else {
      last = { type, items: [value], start: type === 'ol' ? parseInt(line, 10) : undefined };
      blocks.push(last);
    }
  }
  return blocks;
}

function Inline({ text, onCite, count }) {
  return text.split(INLINE).map((part, i) => {
    if (/^\*\*.+\*\*$/.test(part)) return <strong key={i}>{part.slice(2, -2)}</strong>;
    const ref = part.match(/^\[(\d{1,2})\]([.,;:]?)$/);
    if (ref) {
      const n = Number(ref[1]);
      if (count === null) return ref[2]; // sources arrive with the finished answer
      if (n < 1 || n > count) return ref[2];
      return <span key={i} className="nowrap"><button type="button" className="cite-num" aria-label={`Show source ${n}`} onClick={() => onCite(n - 1)}>{n}</button>{ref[2]}</span>;
    }
    return <Fragment key={i}>{part}</Fragment>;
  });
}

/** @param {{ text: string, count: number|null, onCite: (index: number) => void }} props count is null while streaming */
export function RichAnswer({ text, count = 0, onCite }) {
  const inline = (t) => <Inline text={t} onCite={onCite} count={count} />;
  return (
    <div className="answer">
      {toBlocks(text).map((b, i) => {
        if (b.type === 'heading') return <p key={i} className="strong">{inline(b.text)}</p>;
        if (b.type === 'ul') return <ul key={i}>{b.items.map((t, j) => <li key={j}>{inline(t)}</li>)}</ul>;
        if (b.type === 'ol') return <ol key={i} start={b.start}>{b.items.map((t, j) => <li key={j}>{inline(t)}</li>)}</ol>;
        if (b.type === 'table') {
          const [first, ...rest] = b.items;
          const body = b.head ? rest : b.items;
          return (
            <div key={i} className="table-wrap">
              <table className="table">
                {b.head && <thead><tr>{first.map((c, j) => <th key={j} scope="col">{inline(c)}</th>)}</tr></thead>}
                <tbody>{body.map((r, j) => <tr key={j}>{r.map((c, k) => <td key={k}>{inline(c)}</td>)}</tr>)}</tbody>
              </table>
            </div>
          );
        }
        return <p key={i}>{b.items.map((t, j) => <Fragment key={j}>{j > 0 && <br />}{inline(t)}</Fragment>)}</p>;
      })}
    </div>
  );
}
