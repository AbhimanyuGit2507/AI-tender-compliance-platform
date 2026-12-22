import { useState } from 'react';
import { Download, Save, Table2 } from 'lucide-react';
import { Badge, Button, EmptyState, ErrorState, SkeletonList, useToast } from '../../ui';
import { useBOQ } from '../../data/hooks';
import { formatINR } from '../../lib/format';
import api from '../../services/api';
import { AddFilesButton } from './AddFilesButton';

const num = (v) => (v == null ? '—' : Number(v).toLocaleString('en-IN', { maximumFractionDigits: 2 }));

export function BoqTab({ t }) {
  const boq = useBOQ(t.id);
  const { toast } = useToast();
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [draftRates, setDraftRates] = useState({});
  const [markupPct, setMarkupPct] = useState('0');

  if (boq.isLoading) return <SkeletonList rows={6} h={40} />;
  if (boq.isError) return <ErrorState error={boq.error} onRetry={boq.refetch} />;
  const items = boq.data?.items || [];

  const upload = <AddFilesButton tenderId={t.id} unlocked={t.unlocked} category="boq" accept=".xls,.xlsx,.pdf" label="Upload BOQ" variant="primary" />;

  if (!items.length) {
    return (
      <EmptyState icon={Table2} title="No BOQ found" actions={upload}>
        The bill of quantities wasn’t in the files you uploaded. Upload the BOQ file (.xls or .xlsx) from the portal.
      </EmptyState>
    );
  }

  const getRate = (item) => {
    if (draftRates[item.id] !== undefined) return draftRates[item.id];
    if (item.quoted_rate != null) return String(item.quoted_rate);
    return item.estimated_rate != null ? String(item.estimated_rate) : '';
  };

  const totalEst = Number(boq.data.total_estimated_amount || 0);
  const totalQuoted = items.reduce((acc, it) => {
    const r = Number(getRate(it));
    const q = Number(it.quantity || 0);
    if (!Number.isFinite(r)) return acc + Number(it.amount || 0);
    return acc + (q > 0 ? r * q : Number(it.amount || r));
  }, 0);
  const variancePct = totalEst > 0 ? ((totalQuoted - totalEst) / totalEst) * 100 : 0;

  const applyGlobalPct = () => {
    const pct = Number(markupPct);
    if (!Number.isFinite(pct)) return;
    const factor = 1 + pct / 100;
    const next = {};
    items.forEach((it) => {
      const base = Number(it.estimated_rate || 0);
      if (base > 0) next[it.id] = (base * factor).toFixed(2);
    });
    setDraftRates(next);
  };

  const saveRates = async () => {
    setSaving(true);
    try {
      const rates = items.map((it) => {
        const raw = getRate(it).trim();
        const parsed = raw === '' ? null : Number(raw);
        return { item_id: it.id, quoted_rate: Number.isFinite(parsed) && parsed >= 0 ? parsed : null };
      });
      await api.updateBOQRates(t.id, rates);
      setDraftRates({});
      await boq.refetch();
      toast('Quoted rates saved');
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setSaving(false);
    }
  };

  const download = async () => {
    setBusy(true);
    try {
      await api.downloadBOQFile(t.id, `BOQ-${(t.refNo || t.title).slice(0, 40).replace(/[^\w-]+/g, '_')}.xlsx`);
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setBusy(false);
    }
  };

  const dirty = Object.keys(draftRates).length > 0;

  return (
    <div className="stack">
      <div className="row-between" style={{ flexWrap: 'wrap', gap: 10 }}>
        <div>
          <p className="muted" style={{ margin: 0 }}>
            {items.length} items · Est. {formatINR(totalEst)} · <strong>Quoted {formatINR(totalQuoted)}</strong>{' '}
            <Badge tone={variancePct <= 0 ? 'pass' : 'warn'}>
              {variancePct >= 0 ? '+' : ''}{variancePct.toFixed(2)}% vs est.
            </Badge>
          </p>
        </div>
        <div className="row" style={{ flexWrap: 'wrap', gap: 8 }}>
          <label className="row xsmall muted" style={{ gap: 4 }}>
            <span>Apply %</span>
            <input
              type="number"
              className="input"
              style={{ width: 72, padding: '4px 8px' }}
              value={markupPct}
              onChange={(e) => setMarkupPct(e.target.value)}
              step="0.5"
            />
            <Button size="sm" variant="ghost" onClick={applyGlobalPct}>Set</Button>
          </label>
          <Button size="sm" icon={Save} variant="primary" loading={saving} disabled={!dirty} onClick={saveRates}>
            Save rates
          </Button>
          <AddFilesButton tenderId={t.id} unlocked={t.unlocked} category="boq" accept=".xls,.xlsx,.pdf" label="Replace BOQ" variant="ghost" />
          <Button size="sm" icon={Download} loading={busy} onClick={download}>Export Priced Excel</Button>
        </div>
      </div>
      <div className="panel table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th scope="col">No.</th>
              <th scope="col">Description</th>
              <th scope="col" className="num">Qty</th>
              <th scope="col">Unit</th>
              <th scope="col" className="num">Est. Rate (₹)</th>
              <th scope="col" className="num">Your Rate (₹)</th>
              <th scope="col" className="num">Quoted Amt (₹)</th>
            </tr>
          </thead>
          <tbody>
            {items.map((i) => {
              const r = Number(getRate(i));
              const q = Number(i.quantity || 0);
              const qAmt = Number.isFinite(r) && q > 0 ? r * q : Number(i.amount || 0);
              return (
                <tr key={i.id}>
                  <td className="num">{i.item_no || '—'}</td>
                  <td>
                    {i.description}
                    {i.is_modified_by_corrigendum && <> <Badge tone="warn">Changed by corrigendum</Badge></>}
                  </td>
                  <td className="num">{num(i.quantity)}</td>
                  <td>{i.unit || '—'}</td>
                  <td className="num">{num(i.estimated_rate)}</td>
                  <td className="num">
                    <input
                      type="number"
                      min="0"
                      step="0.01"
                      aria-label={`Quoted rate for item ${i.item_no || i.description}`}
                      className="input"
                      style={{ width: 110, textAlign: 'right', padding: '4px 8px' }}
                      value={getRate(i)}
                      onChange={(e) => setDraftRates((d) => ({ ...d, [i.id]: e.target.value }))}
                    />
                  </td>
                  <td className="num strong">{num(qAmt)}</td>
                </tr>
              );
            })}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row" colSpan={5}>Total</th>
              <td className="num muted">{num(totalEst)}</td>
              <td className="num strong">{num(totalQuoted)}</td>
            </tr>
          </tfoot>
        </table>
      </div>
    </div>
  );
}
