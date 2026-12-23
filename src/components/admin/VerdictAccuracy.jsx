import { useVerdictAccuracy } from '../../data/platform';

/** Customers' answers to "was our verdict right?", worst clause type first. */
export function VerdictAccuracy() {
  const q = useVerdictAccuracy();
  const d = q.data;
  return (
    <div className="surface-card" style={{ padding: 20 }}>
      <h3 style={{ margin: '0 0 4px', fontSize: 16, fontWeight: 700 }}>Eligibility verdicts: how often we were right</h3>
      <p style={{ margin: '0 0 12px', fontSize: 12.5, color: 'var(--text-secondary)' }}>From customers who told us after a tender was won or lost.</p>
      {q.isLoading && <p>Loading…</p>}
      {q.isError && <p>{q.error.message} <button type="button" className="btn btn-secondary" onClick={() => q.refetch()}>Retry</button></p>}
      {d && d.answers === 0 && <p style={{ fontSize: 13 }}>No answers yet.</p>}
      {d && d.answers > 0 && (
        <>
          <p style={{ fontSize: 14 }}>
            <strong>{d.accuracy_pct}%</strong> right ({d.right} of {d.answers} answers).
            {d.wrong_without_clause > 0 && ` ${d.wrong_without_clause} wrong without naming a clause, so not in the table.`}
          </p>
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th scope="col">Clause type</th><th scope="col" className="num">Judged</th><th scope="col" className="num">Wrong</th><th scope="col" className="num">Right</th></tr></thead>
              <tbody>
                {d.by_clause_type.map((r) => (
                  <tr key={r.category}><td>{r.category}</td><td className="num">{r.judged}</td><td className="num">{r.wrong}</td><td className="num">{r.accuracy_pct}%</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          {d.recent_wrong.length > 0 && (
            <ul style={{ fontSize: 13, margin: '12px 0 0', paddingLeft: 18 }}>
              {d.recent_wrong.map((r) => <li key={`${r.at}${r.tender_title}`}>{r.tender_title}{r.clauses.length > 0 && ` (${r.clauses.join(', ')})`}{r.reason && `: ${r.reason}`}</li>)}
            </ul>
          )}
        </>
      )}
    </div>
  );
}
