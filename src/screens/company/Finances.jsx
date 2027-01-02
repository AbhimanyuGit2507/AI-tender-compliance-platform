import { useMemo, useState } from 'react';
import { Plus, Trash2 } from 'lucide-react';
import { Button, Field, IconButton, Notice, Term, useToast } from '../../ui';
import { useUpdateVault } from '../../data/hooks';
import { formatINRShort, parseINR } from '../../lib/format';
import { tx } from '../../lib/i18n';
import {
  amountError, amountPreview, amountText, currentFyEnd, followServer, fyLabel, same, useServerForm, useUnsavedWarning,
} from './shared';
import { ForEditors } from '../shared/ForEditors';
import { MoneyField } from './MoneyField';

const MIN_ROWS = 3;
const MONEY = ['net_worth', 'solvency_inr', 'active_commitments_b', 'working_capital'];
// "Not given" and "nil" are different answers: a typed 0 stays 0.
const statedText = (v) => (v === 0 ? '0' : amountText(v));

function toForm(v) {
  const lastDone = currentFyEnd() - 1;
  const saved = (v.turnovers || [])
    .filter((t) => Number(t.value_inr) > 0 && Number(t.year))
    .sort((a, b) => b.year - a.year)
    .map((t) => ({ year: Number(t.year), amount: amountText(t.value_inr) }));
  const result = Object.fromEntries((v.profits || []).map((p) => [p.year, p.result]));
  const rows = [...saved];
  // Start with the last three completed financial years, so nobody has to guess the format.
  for (let y = lastDone; rows.length < MIN_ROWS; y -= 1) {
    if (!rows.some((r) => r.year === y)) rows.push({ year: y, amount: '' });
  }
  rows.sort((a, b) => b.year - a.year);
  return {
    rows: rows.map((r) => ({ ...r, result: result[r.year] || '' })),
    net_worth: amountText(v.net_worth),
    solvency_inr: amountText(v.solvency_inr),
    solvency_issued_on: v.solvency_issued_on || '',
    active_commitments_b: statedText(v.active_commitments_b),
    working_capital: amountText(v.working_capital),
    savedResults: Object.keys(result).map(Number),
    savedYears: saved.map((r) => r.year),
  };
}

/** Years are matched by their year, so a turnover confirmed above appears in a form that is being edited. */
export function mergeFinances(form, base, server) {
  const byYear = (f) => new Map(f.rows.map((r) => [r.year, r]));
  const [was, now] = [byYear(base), byYear(server)];
  const rows = form.rows.map((r) => (now.has(r.year) && (same(r, was.get(r.year)) || (!was.has(r.year) && !r.amount)) ? now.get(r.year) : r));
  const extra = server.rows.filter((r) => r.amount && !was.get(r.year)?.amount && !rows.some((x) => x.year === r.year));
  return { ...followServer(form, base, server), rows: [...rows, ...extra] };
}

function validate(f) {
  const e = { rows: {} };
  const seen = new Set();
  f.rows.forEach((r, i) => {
    const err = amountError(r.amount);
    if (err) e.rows[i] = err;
    else if (seen.has(r.year)) e.rows[i] = tx('{year} is listed twice. Choose a different year.', { year: fyLabel(r.year) });
    seen.add(r.year);
  });
  for (const k of MONEY) {
    const err = amountError(f[k]);
    if (err) e[k] = err;
  }
  const count = Object.keys(e.rows).length + Object.keys(e).length - 1;
  return { e, ok: count === 0 };
}

function toPayload(f) {
  const turnovers = f.rows
    .map((r) => ({ year: r.year, value_inr: parseINR(r.amount) }))
    .filter((t) => t.value_inr !== null);
  // A saved year the user removed or cleared is sent as 0, which removes it.
  for (const y of f.savedYears) {
    if (!turnovers.some((t) => t.year === y)) turnovers.push({ year: y, value_inr: 0 });
  }
  const values = turnovers.map((t) => t.value_inr).filter((v) => v > 0);
  const results = f.rows.map((r) => ({ year: r.year, result: r.result || null }));
  for (const y of f.savedResults) if (!results.some((r) => r.year === y)) results.push({ year: y, result: null });
  return {
    turnovers,
    // An empty box is sent as null, which the API removes. It is never saved as zero.
    max_turnover_a: values.length ? Math.max(...values) : null,
    net_worth: parseINR(f.net_worth) || null,
    solvency_inr: parseINR(f.solvency_inr) || null,
    solvency_issued_on: f.solvency_issued_on || null,
    active_commitments_b: parseINR(f.active_commitments_b),
    working_capital: parseINR(f.working_capital) || null,
    profits: results,
  };
}

export default function Finances({ vault }) {
  const server = useMemo(() => toForm(vault), [vault]);
  const { form, setForm, dirty, reset } = useServerForm(server, mergeFinances);
  const [tried, setTried] = useState(false);
  const [saveError, setSaveError] = useState(null);
  const save = useUpdateVault();
  const { toast } = useToast();
  useUnsavedWarning(dirty);

  const fyEnd = currentFyEnd();
  const years = Array.from({ length: 13 }, (_, i) => fyEnd - i);
  const { e: errors, ok } = validate(form);
  const showRow = (i) => (tried || form.rows[i].amount ? errors.rows[i] : undefined);
  const show = (k) => (tried || form[k] ? errors[k] : undefined);

  const filled = form.rows
    .map((r) => ({ year: r.year, value: parseINR(r.amount) }))
    .filter((r) => r.value !== null && r.value > 0);
  const best = filled.reduce((m, r) => (!m || r.value > m.value ? r : m), null);
  const latest3 = [...filled].sort((a, b) => b.year - a.year).slice(0, 3);
  const avg3 = latest3.length === 3 ? latest3.reduce((s, r) => s + r.value, 0) / 3 : null;

  const setRow = (i, patch) => setForm((f) => ({ ...f, rows: f.rows.map((r, j) => (j === i ? { ...r, ...patch } : r)) }));
  const addRow = () => setForm((f) => {
    const used = new Set(f.rows.map((r) => r.year));
    const next = years.find((y) => y < fyEnd && !used.has(y)) ?? years.find((y) => !used.has(y)) ?? fyEnd - 1;
    return { ...f, rows: [...f.rows, { year: next, amount: '', result: '' }] };
  });
  const removeRow = (i) => setForm((f) => ({ ...f, rows: f.rows.filter((_, j) => j !== i) }));
  const setField = (k) => (v) => setForm((f) => ({ ...f, [k]: v }));

  const onSubmit = async (e) => {
    e.preventDefault();
    setTried(true);
    setSaveError(null);
    if (!ok) return;
    try {
      await save.mutateAsync(toPayload(form));
      setTried(false);
      toast(tx('Saved'));
    } catch (err) {
      setSaveError(err?.message || tx('The server didn’t respond.'));
    }
  };

  return (
    <form className="stack" onSubmit={onSubmit} noValidate><ForEditors>
      <div className="panel">
        <div className="panel-head">
          <h2>{tx('{turnover} by financial year', { turnover: <Term k="turnover">{tx('Turnover')}</Term> })}</h2>
        </div>
        <div className="panel-body stack">
          <p className="small muted">
            {tx('Enter each year as shown in your audited accounts or CA certificate. Type “4.85 cr”, “48.5 lakh” or the full amount.')}
          </p>
          <div className="co-fy-list">
            <div className="co-fy-row co-fy-headrow" aria-hidden="true">
              <span>{tx('Financial year')}</span>
              <span>{tx('Turnover (₹)')}</span>
              <span>{tx('Profit or loss')}</span>
              <span />
            </div>
            {form.rows.map((r, i) => {
              const err = showRow(i);
              const preview = amountPreview(r.amount);
              const usedElsewhere = new Set(form.rows.filter((_, j) => j !== i).map((x) => x.year));
              const errId = `fy-err-${i}`;
              const prevId = `fy-prev-${i}`;
              return (
                <div className="co-fy-row" key={i}>
                  <select
                    className="select"
                    aria-label={tx('Financial year, row {n}', { n: i + 1 })}
                    value={r.year}
                    onChange={(e) => setRow(i, { year: Number(e.target.value) })}
                  >
                    {years.map((y) => (
                      <option key={y} value={y} disabled={usedElsewhere.has(y)}>
                        {fyLabel(y)}{y === fyEnd ? ` ${tx('(current)')}` : ''}
                      </option>
                    ))}
                  </select>
                  <div className="stack-sm">
                    <input
                      className="input num"
                      inputMode="decimal"
                      autoComplete="off"
                      placeholder={tx('e.g. {example}', { example: '4.85 cr' })}
                      aria-label={tx('Turnover for {year}', { year: fyLabel(r.year) })}
                      aria-invalid={err ? true : undefined}
                      aria-describedby={err ? errId : preview ? prevId : undefined}
                      value={r.amount}
                      onChange={(e) => setRow(i, { amount: e.target.value })}
                    />
                    {err
                      ? <span id={errId} className="field-error" role="alert">{err}</span>
                      : preview && <span id={prevId} className="field-hint">= {preview}</span>}
                  </div>
                  <select
                    className="select co-fy-result"
                    aria-label={tx('Profit or loss in {year}', { year: fyLabel(r.year) })}
                    value={r.result}
                    onChange={(e) => setRow(i, { result: e.target.value })}
                  >
                    <option value="">{tx('Profit or loss?')}</option>
                    <option value="profit">{tx('Profit')}</option>
                    <option value="loss">{tx('Loss')}</option>
                  </select>
                  <IconButton
                    label={tx('Remove {name}', { name: fyLabel(r.year) })}
                    icon={Trash2}
                    onClick={() => removeRow(i)}
                    disabled={form.rows.length <= MIN_ROWS}
                  />
                </div>
              );
            })}
          </div>
          <div className="row-between">
            <Button icon={Plus} size="sm" onClick={addRow} disabled={form.rows.length >= years.length}>{tx('Add a year')}</Button>
            <span className="xsmall faint">{tx('At least {min} years. Most tenders ask for the last 3.', { min: MIN_ROWS })}</span>
          </div>
          <dl className="co-derived">
            <div>
              <dt>{tx('Best yearly turnover')}</dt>
              <dd className="money">{best ? `${formatINRShort(best.value)} (${fyLabel(best.year)})` : tx('Add a year above')}</dd>
            </div>
            <div>
              <dt>{tx('Average of the last 3 years entered')}</dt>
              <dd className="money">{avg3 !== null ? formatINRShort(avg3) : tx('Needs 3 years')}</dd>
            </div>
          </dl>
        </div>
      </div>

      <div className="panel">
        <div className="panel-head"><h2>{tx('Financial strength')}</h2></div>
        <div className="panel-body co-grid">
          <MoneyField
            label={tx('Net worth')}
            term="netWorth"
            value={form.net_worth}
            onChange={setField('net_worth')}
            error={show('net_worth')}
            hint={tx('From your latest audited balance sheet or CA certificate.')}
          />
          <MoneyField
            label={tx('Solvency certificate amount')}
            term="solvency"
            value={form.solvency_inr}
            onChange={setField('solvency_inr')}
            error={show('solvency_inr')}
            hint={tx('The amount written on your bank’s solvency certificate.')}
          />
          <Field label={tx('Solvency certificate date')} hint={tx('Tenders usually want one issued in the last 6 to 12 months.')}>
            {(p) => (
              <input
                type="date"
                className="input"
                value={form.solvency_issued_on}
                onChange={(e) => setField('solvency_issued_on')(e.target.value)}
                {...p}
              />
            )}
          </Field>
          <MoneyField
            label={tx('Works in hand')}
            term="worksInHand"
            value={form.active_commitments_b}
            onChange={setField('active_commitments_b')}
            error={show('active_commitments_b')}
            hint={tx('Value of work you still have to finish on current contracts. Type 0 if you have none.')}
          />
          <MoneyField
            label={tx('Working capital')}
            value={form.working_capital}
            onChange={setField('working_capital')}
            error={show('working_capital')}
            hint={tx('Current assets less current liabilities, from the audited balance sheet.')}
          />
        </div>
        <div className="panel-body co-note">
          <p className="xsmall faint">
            {tx('{capacity} is worked out per tender from your best turnover, the tender’s period and works in hand.', { capacity: <Term k="bidCapacity">{tx('Bid capacity')}</Term> })}
          </p>
        </div>
      </div>

      {saveError && (
        <Notice tone="fail">{tx('Your finances weren’t saved: {reason} Your changes are still here. Try again.', { reason: saveError })}</Notice>
      )}
      {tried && !ok && <Notice tone="fail">{tx('Fix the highlighted amounts, then save.')}</Notice>}

      <div className="co-savebar row">
        <Button type="submit" variant="primary" disabled={!dirty} loading={save.isPending}>{tx('Save finances')}</Button>
        {dirty && <Button variant="ghost" onClick={() => { reset(); setTried(false); }}>{tx('Discard changes')}</Button>}
        <span className="small faint">{dirty ? tx('You have unsaved changes.') : tx('All changes saved.')}</span>
      </div>
    </ForEditors></form>
  );
}
