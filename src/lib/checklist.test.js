import { describe, expect, it } from 'vitest';
import { checklist } from './checklist';

const names = (list) => list.map((r) => r.name);
const clause = (name, page) => ({ name, page, snippet: `words of ${name}`, clause: '1', citeStatus: 'verified', docId: 'd' });

describe('checklist', () => {
  it('shows a paper named in several clauses once, with a page', () => {
    const { papers } = checklist(
      [{ name: 'Certificate of Registration for GST and acknowledgement of up to date filed return of GST' }, { name: 'Acceptance to execute INTEGRITY PACT' }],
      [clause('GST Registration Mandatory', 6), clause('GST Registration', 7), clause('Integrity Pact Signature', 5), clause('Affidavit for Similar Works', 14)],
    );
    expect(names(papers)).toEqual(['Certificate of Registration for GST and acknowledgement of up to date filed return of GST', 'Acceptance to execute INTEGRITY PACT', 'Affidavit for Similar Works']);
    expect(papers.map((p) => p.page)).toEqual([6, 5, 14]);
    expect(papers[0].words).toBeUndefined();
  });

  it('keeps conditions that ask for no paper apart, and loses none', () => {
    const { papers, others } = checklist([], ['Contract Signing', 'Disqualification for breach of Integrity Pact', 'Undertaking of no blacklisting', 'Retired Government Officers'].map((n) => clause(n, 1)));
    expect(names(papers)).toEqual(['Undertaking of no blacklisting']);
    expect(names(others)).toEqual(['Contract Signing', 'Disqualification for breach of Integrity Pact', 'Retired Government Officers']);
  });

  it('does not merge different papers', () => {
    const { papers } = checklist([{ name: 'Annexure-II' }, { name: 'Form F' }, { name: 'Affidavit on Rs.10 stamp paper' }],
      [clause('Annexure-III', 50), clause('Form G', 51), clause('Affidavit on Rs.100 stamp paper', 52)]);
    expect(papers).toHaveLength(6);
  });

  it('gives no page when the clause could mean either of two papers', () => {
    const { papers } = checklist([{ name: 'Affidavit on Rs.10 stamp paper' }, { name: 'Affidavit on Rs.100 stamp paper' }], [clause('Affidavit requirement', 6)]);
    expect(papers.map((p) => p.page)).toEqual([undefined, undefined]);
  });

  it('keeps every name of the tender’s own list and names in other scripts', () => {
    const { papers, others } = checklist([{ name: 'GST' }, { name: 'GST registration' }, { name: 'Drawings' }], [clause('शपथ पत्र', 3)]);
    expect(names(papers)).toEqual(['GST', 'GST registration', 'Drawings', 'शपथ पत्र']);
    expect(others).toEqual([]);
  });
});
