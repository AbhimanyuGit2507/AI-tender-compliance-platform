import { useState } from 'react';
import { Download, Table2 } from 'lucide-react';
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

  return (
    <div className="stack">
      <div className="row-between">
        <p className="muted">{items.length} items · total {formatINR(boq.data.total_estimated_amount)}</p>
        <div className="row">
          <AddFilesButton tenderId={t.id} unlocked={t.unlocked} category="boq" accept=".xls,.xlsx,.pdf" label="Replace BOQ" variant="ghost" />
          <Button icon={Download} loading={busy} onClick={download}>Download BOQ (Excel)</Button>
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
              <th scope="col" className="num">Rate (₹)</th>
              <th scope="col" className="num">Amount (₹)</th>
            </tr>
          </thead>
          <tbody>
            {items.map((i) => (
              <tr key={i.id}>
                <td className="num">{i.item_no || '—'}</td>
                <td>
                  {i.description}
                  {i.is_modified_by_corrigendum && <> <Badge tone="warn">Changed by corrigendum</Badge></>}
                </td>
                <td className="num">{num(i.quantity)}</td>
                <td>{i.unit || '—'}</td>
                <td className="num">{num(i.estimated_rate)}</td>
                <td className="num">{num(i.amount)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row" colSpan={5}>Total</th>
              <td className="num strong">{num(boq.data.total_estimated_amount)}</td>
            </tr>
          </tfoot>
        </table>
      </div>
    </div>
  );
}
