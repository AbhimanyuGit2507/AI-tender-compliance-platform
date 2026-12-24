import { useEffect, useRef, useState } from 'react';
import { Download, Table2 } from 'lucide-react';
import { Badge, Button, EmptyState, ErrorState, Field, Notice, SkeletonList, useToast } from '../../ui';
import { useBOQ } from '../../data/hooks';
import { useSavePricing, useSaveRates } from '../../data/bidpack';
import { cleanRate, pasteRates, rateAtPercent } from '../../lib/bidpack';
import { pluralize } from '../../lib/format';
import api from '../../services/api';
import { AddFilesButton } from './AddFilesButton';
import { Source } from './bidfile/Source';
import './bidfile/bidfile.css';

const num = (v, digits = 2) => (v == null || v === '' ? '—' : Number(v).toLocaleString('en-IN', { maximumFractionDigits: digits }));
const rs = (v) => `₹${Number(v).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const BASIS = { item: 'A rate for each item', percentage: 'A percentage above or below the estimate', lump_sum: 'One lump sum' };
const COSTS = [['material', 'Material (₹)'], ['labour', 'Labour (₹)'], ['machinery', 'Machinery (₹)'], ['other', 'Other site costs (₹)'], ['overhead_percent', 'Overhead (%)'], ['margin_percent', 'Profit you want (%)']];
const SAVE_AFTER = 900;

export function BoqTab({ t }) {
  const boq = useBOQ(t.id);
  if (boq.isLoading) return <SkeletonList rows={6} h={40} />;
  if (boq.isError) return <ErrorState error={boq.error} onRetry={boq.refetch} />;
  if (!boq.data?.items?.length) {
    return (
      <div className="stack">
        <EmptyState icon={Table2} title="No BOQ found"
          actions={<AddFilesButton tenderId={t.id} unlocked={t.unlocked} category="boq" accept=".xls,.xlsx,.pdf" label="Upload BOQ" variant="primary" />}>
          The bill of quantities wasn’t in the files you uploaded. Upload the BOQ file (.xls or .xlsx) from the portal. You can enter a percentage or lump sum without it.
        </EmptyState>
        {boq.data && <Pricing t={t} data={boq.data} />}
      </div>
    );
  }
  return (
    <div className="stack">
      <Pricing t={t} data={boq.data} />
      <Items t={t} data={boq.data} />
    </div>
  );
}

/** Saves shortly after the last change, and at once when the user leaves the tab. */
function useAutosave(save) {
  const timer = useRef(null);
  const pending = useRef(null);
  const run = useRef(save);
  useEffect(() => { run.current = save; });
  const flush = () => {
    clearTimeout(timer.current);
    const value = pending.current;
    pending.current = null;
    if (value) run.current(value);
  };
  useEffect(() => () => flush(), []);
  return (value) => {
    pending.current = value;
    clearTimeout(timer.current);
    timer.current = setTimeout(flush, SAVE_AFTER);
  };
}

function Pricing({ t, data }) {
  const { price } = data;
  const [form, setForm] = useState(data.pricing || {});
  const save = useSavePricing(t.id);
  const later = useAutosave((next) => save.mutate(next));
  const change = (patch) => {
    const next = { ...form, ...patch };
    setForm(next);
    later(next);
  };
  const setCost = (k, v) => change({ costs: { ...form.costs, [k]: v } });
  const basis = form.basis || price.basis;
  const gst = price.gst;
  const stated = gst.stated;
  const be = price.break_even;

  return (
    <section className="panel" aria-label="Your price">
      <div className="panel-head"><h2>Your price</h2><span className="xsmall muted" role="status">{save.isPending ? 'Saving…' : save.isError ? '' : 'Saves as you type'}</span></div>
      <div className="panel-body stack">
        <div className="price-form">
          <Field label="How you quote" className="grow">
            {(p) => (
              <select className="select" value={basis} onChange={(e) => change({ basis: e.target.value })} {...p}>
                {Object.entries(BASIS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
              </select>
            )}
          </Field>
          {basis === 'percentage' && (
            <>
              <Field label="Percentage">{(p) => <input className="input" inputMode="decimal" value={form.percent ?? ''} onChange={(e) => change({ percent: e.target.value, direction: form.direction || 'below' })} {...p} />}</Field>
              <Field label="Above or below">
                {(p) => (
                  <select className="select" value={form.direction || 'below'} onChange={(e) => change({ direction: e.target.value })} {...p}>
                    <option value="below">Below the estimate</option><option value="above">Above the estimate</option>
                  </select>
                )}
              </Field>
            </>
          )}
          {basis === 'lump_sum' && <Field label="Your total price (₹)">{(p) => <input className="input" inputMode="decimal" value={form.lump_sum ?? ''} onChange={(e) => change({ lump_sum: e.target.value.replace(/[₹,\s]/g, '') })} {...p} />}</Field>}
          {basis !== 'item' && price.estimate_from !== 'boq' && (
            <Field label="Estimated cost (₹)" hint={price.estimate_from === 'tender' ? `From the tender: ${rs(price.estimate)}` : undefined}>
              {(p) => <input className="input" inputMode="decimal" value={form.estimate ?? ''} onChange={(e) => change({ estimate: e.target.value.replace(/[₹,\s]/g, '') })} {...p} />}
            </Field>
          )}
          {!stated?.mode && (
            <Field label="GST" hint="The tender does not say. Check before you quote.">
              {(p) => (
                <select className="select" value={form.gst_mode || ''} onChange={(e) => change({ gst_mode: e.target.value })} {...p}>
                  <option value="">Not decided</option><option value="extra">Extra, over my price</option><option value="included">Included in my price</option>
                </select>
              )}
            </Field>
          )}
          {!stated?.percent && gst.mode && <Field label="GST rate (%)">{(p) => <input className="input" inputMode="decimal" value={form.gst_percent ?? ''} onChange={(e) => change({ gst_percent: e.target.value })} {...p} />}</Field>}
        </div>
        {save.isError && <Notice tone="fail">Not saved. {save.error.message}</Notice>}
        {price.basis_stated && basis !== price.basis_stated.value ? (
          <Notice tone="warn">The tender asks for {BASIS[price.basis_stated.value]?.toLowerCase()}, not this way of quoting. <Source cite={price.basis_stated} /></Notice>
        ) : price.basis_stated && <p className="small muted row">The tender asks for {BASIS[price.basis_stated.value]?.toLowerCase()} <Source cite={price.basis_stated} /></p>}

        <div className="price-total" aria-live="polite">
          <p className="small muted">{price.missing.length && price.quoted ? 'Total of the rates entered so far' : 'You quote'}</p>
          <p className="big">{price.quoted ? rs(price.quoted) : '—'}</p>
          {price.complete && <p className="small">{price.quoted_words}</p>}
        </div>
        <dl className="price-lines">
          {price.estimate && <><dt>Estimate {price.estimate_from === 'boq' ? 'in the BOQ' : price.estimate_from === 'yours' ? 'you entered' : 'in the tender'}</dt><dd>{rs(price.estimate)}</dd></>}
          {price.percent_text && <><dt>Your price against it</dt><dd>{price.percent_text}</dd></>}
          {gst.amount && <><dt>GST {num(gst.percent)}% {gst.mode === 'included' ? 'inside your price' : 'extra'}</dt><dd>{rs(gst.amount)}</dd></>}
          {gst.amount && gst.mode === 'extra' && <><dt>Total with GST</dt><dd className="strong">{rs(gst.total)}</dd></>}
        </dl>
        {stated?.mode && <p className="small muted row">GST is {stated.mode === 'included' ? 'included in the price' : 'extra'}, as the tender says <Source cite={stated} /></p>}
        {price.missing.length > 0 && <Notice tone="warn">{pluralize(price.missing.length, 'item')} without a rate. Portals treat a missing rate as zero or reject the bid.</Notice>}
        {price.zero.length > 0 && <Notice tone="warn">{pluralize(price.zero.length, 'item')} at zero. You would do that work free.</Notice>}
        {price.low_bid && <Notice tone="warn">{price.low_bid.message} <Source cite={price.low_bid.rule} /></Notice>}

        <details className="pack-costs">
          <summary className="small strong">Your own cost (only you see this)</summary>
          <div className="price-form mt-3">
            {COSTS.map(([k, label]) => <Field key={k} label={label}>{(p) => <input className="input" inputMode="decimal" value={form.costs?.[k] ?? ''} onChange={(e) => setCost(k, e.target.value.replace(/[₹,\s]/g, ''))} {...p} />}</Field>)}
          </div>
          {be && (
            <>
              <dl className="price-lines mt-4">
                <dt>Break-even price</dt><dd>{rs(be.break_even)}</dd>
                <dt>Price for the profit you want</dt><dd>{rs(be.target)}</dd>
                {be.profit != null && <><dt>Left over at your price</dt><dd className="strong">{rs(be.profit)}{be.profit_percent != null && ` (${be.profit_percent}%)`}</dd></>}
              </dl>
              {be.below_break_even && <Notice tone="fail" className="mt-3">Your price is below your own cost.</Notice>}
            </>
          )}
        </details>
      </div>
    </section>
  );
}

function Items({ t, data }) {
  const { items, price } = data;
  const byItem = price.basis === 'item';
  const [draft, setDraft] = useState({});
  const [bad, setBad] = useState({});
  const [percent, setPercent] = useState('');
  const [busy, setBusy] = useState(false);
  const save = useSaveRates(t.id);
  const { toast } = useToast();
  const rows = items.filter((i) => !i.is_heading);
  const ids = rows.map((i) => i.id);

  const later = useAutosave((rates) => save.mutate(Object.entries(rates).map(([item_id, r]) => ({ item_id, quoted_rate: r === '' ? null : r })), {
    // Drop only what was saved; anything typed meanwhile stays.
    onSuccess: () => setDraft((d) => Object.fromEntries(Object.entries(d).filter(([k, v]) => rates[k] !== v))),
    onError: (e) => toast(`Rates not saved. ${e.message}`, 'error'),
  }));
  const put = (patch) => {
    const next = { ...draft, ...patch };
    setDraft(next);
    later(next);
  };
  const type = (id, text) => {
    const rate = cleanRate(text);
    setBad((b) => ({ ...b, [id]: rate === null ? text : undefined }));
    if (rate !== null) put({ [id]: rate });
  };
  const shown = (i) => bad[i.id] ?? draft[i.id] ?? (i.quoted_rate == null ? '' : String(i.quoted_rate));
  const amount = (i) => {
    if (draft[i.id] === undefined) return i.quoted_amount;
    return draft[i.id] === '' || i.quantity == null ? null : Number(draft[i.id]) * Number(i.quantity);
  };
  const onKey = (e, n) => {
    if (!['Enter', 'ArrowDown', 'ArrowUp'].includes(e.key)) return;
    e.preventDefault();
    const inputs = e.currentTarget.closest('tbody').querySelectorAll('.rate-input');
    const next = inputs[n + (e.key === 'ArrowUp' ? -1 : 1)];
    next?.focus();
    next?.select();
  };
  const onPaste = (e, n) => {
    const text = e.clipboardData.getData('text');
    if (!/[\n\t]/.test(text.trim())) return;
    e.preventDefault();
    const rates = pasteRates(text, ids, n);
    setBad({});
    put(rates);
    toast(`${pluralize(Object.keys(rates).length, 'rate')} pasted`);
  };
  const fill = () => {
    const next = {};
    rows.forEach((i) => {
      const r = rateAtPercent(i.estimated_rate, percent);
      if (r) next[i.id] = r;
    });
    setBad({});
    put(next);
    toast(`${pluralize(Object.keys(next).length, 'rate')} filled`);
  };
  const download = async () => {
    setBusy(true);
    try {
      const res = await api.downloadBOQFile(t.id, `BOQ_${(t.refNo || t.title).slice(0, 40).replace(/[^\w-]+/g, '_')}.xlsx`);
      const kind = res?.headers?.get('X-Boq-File');
      toast(kind === 'original' ? 'This is your own BOQ file with your rates filled in.' : kind === 'converted'
        ? 'Your .xls was filled and saved as .xlsx. The portal may want the original file, so copy the rates into it.'
        : 'This is a price sheet for your use. Fill the same rates in the department’s own BOQ file.', kind === 'original' ? 'success' : 'info');
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setBusy(false);
    }
  };
  const canFill = byItem && rows.some((i) => i.estimated_rate > 0);

  return (
    <section className="panel" aria-label="BOQ items">
      <div className="panel-head rate-bar">
        <h2>{pluralize(rows.length, 'item')}</h2>
        <div className="row">
          <AddFilesButton tenderId={t.id} unlocked={t.unlocked} category="boq" accept=".xls,.xlsx,.pdf" label="Replace BOQ" variant="ghost" />
          <Button icon={Download} loading={busy} busyLabel="Making the sheet…" disabled={save.isPending || Object.keys(draft).length > 0} onClick={download}>Excel</Button>
        </div>
      </div>
      {byItem && (
        <div className="panel-body rate-bar">
          <p className="small muted">{save.isPending ? 'Saving…' : Object.keys(draft).length ? 'Not saved yet' : 'Rates save as you type. Press Enter for the next item, or paste a column from Excel.'}</p>
          {canFill && (
            <form className="rate-fill small" onSubmit={(e) => { e.preventDefault(); fill(); }}>
              <label htmlFor="rate-fill">Fill all from the estimate at</label>
              <input id="rate-fill" className="input" inputMode="decimal" placeholder="-5" value={percent} onChange={(e) => setPercent(e.target.value)} />%
              <Button type="submit" size="sm" disabled={percent.trim() === '' || !Number.isFinite(Number(percent))}>Fill</Button>
            </form>
          )}
        </div>
      )}
      <div className="table-wrap">
        <table className="table rate-table">
          <thead>
            <tr>
              <th scope="col">No.</th><th scope="col">Description</th><th scope="col" className="num right">Quantity</th>
              <th scope="col" className="num right">Estimate rate (₹)</th>
              {byItem ? <><th scope="col" className="num right">Your rate (₹)</th><th scope="col" className="num right">Amount (₹)</th></> : <th scope="col" className="num right">Estimate amount (₹)</th>}
            </tr>
          </thead>
          <tbody>
            {items.map((i) => {
              if (i.is_heading) return <tr key={i.id} className="is-heading"><td>{i.item_no}</td><td className="desc" colSpan={byItem ? 5 : 4}>{i.description}</td></tr>;
              const n = ids.indexOf(i.id);
              return (
                <tr key={i.id}>
                  <td>{i.item_no || '—'}</td>
                  <td className="desc">{i.description}{i.is_modified_by_corrigendum && <> <Badge tone="warn">Changed by corrigendum</Badge></>}</td>
                  <td className="num right" data-label="Quantity">{num(i.quantity, 3)} {i.unit}</td>
                  <td className="num right" data-label="Estimate rate (₹)">{num(i.estimated_rate)}</td>
                  {byItem ? (
                    <>
                      <td className="num right" data-label="Your rate (₹)">
                        <input className="input rate-input" inputMode="decimal" autoComplete="off" value={shown(i)} aria-invalid={bad[i.id] !== undefined || undefined}
                          aria-label={`Your rate for item ${i.item_no || i.description}`} onChange={(e) => type(i.id, e.target.value)} onKeyDown={(e) => onKey(e, n)} onPaste={(e) => onPaste(e, n)} />
                      </td>
                      <td className="num right strong" data-label="Amount (₹)">{num(amount(i))}</td>
                    </>
                  ) : <td className="num right" data-label="Estimate amount (₹)">{num(i.amount)}</td>}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
