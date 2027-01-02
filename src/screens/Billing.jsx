import { useCallback, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { FileText, Printer, Receipt, Wallet } from 'lucide-react';
import { Badge, Button, Dialog, EmptyState, ErrorState, Notice, SkeletonList, useToast } from '../ui';
import { DEFAULT_COSTS, invalidateBilling, useCredits, useLedger, usePlans, useTender, useVault, useWallet } from '../data/hooks';
import { useInvoice } from '../data/company';
import api from '../services/api';
import { useAuth } from '../context/AuthContext';
import { startRazorpayCheckout } from '../services/razorpay';
import { LANGUAGE_COSTS } from '../data/tender';
import { formatDate, formatStamp, formatINR } from '../lib/format';
import { msg, tx, txCount, txCredits } from '../lib/i18n';
import { useTitle } from '../lib/useTitle';
import { SITE } from '../lib/site';
import { ACTION_LABELS, parseResume } from '../lib/resume';
import { canManage } from '../data/platform';
import { MoveCredits } from './billing/MoveCredits';
import { WelcomeCredits } from './billing/WelcomeCredits';
import './billing/billing.css';

const SUPPORT = SITE.supportEmail;

const USES = [
  { key: 'read', label: msg('Read a tender'), what: msg('Dates, money, scope and the documents you must submit, with page numbers.') },
  { key: 'eligibility', label: msg('Check eligibility'), what: msg('Every rule checked against your company papers, with the clause it came from.') },
  { key: 'bid_file', label: msg('Make bid file'), what: msg('Filled forms, cover letter and document checklist, ready to sign.') },
  { key: 'question', label: msg('Ask a question'), what: msg('One answer about the tender, with page references.') },
];

const OPERATION_LABEL = {
  stage1_screening: msg('Read a tender'),
  language_read: msg('Language support for a tender'),
  refund_language_read: msg('Refund: language support not used'),
  documents_unlock: msg('Downloaded tender documents'),
  stage2_eligibility: msg('Checked eligibility'),
  stage3_compile: msg('Made bid file'),
  rag_query: msg('Asked a question'),
  audit_review: msg('Checked bid file before submitting'),
  boq_export: msg('Downloaded BOQ'),
  daily_free_screening: msg('Free daily read'),
  refund: msg('Refund: document couldn’t be read'),
  refund_stage1_screening: msg('Refund: document couldn’t be read'),
  refund_stage2_eligibility: msg('Refund: eligibility check didn’t finish'),
  refund_stage3_compile: msg('Refund: bid file wasn’t made'),
  refund_rag_query: msg('Refund: question wasn’t answered'),
  signup_bonus: msg('Welcome credits'),
  plan_purchase: msg('Bought credits'),
  razorpay_purchase: msg('Bought credits'),
  razorpay_webhook: msg('Bought credits'),
  admin_topup: msg('Credits added by BidBharo'),
  admin_grant: msg('Credits added by BidBharo'),
  admin_deduct: msg('Credits removed by BidBharo'),
  credit_expiry: msg('Credits expired'),
  ledger_repair: msg('Balance corrected by BidBharo'),
  payment_reversal: msg('Payment refunded or disputed: credits taken back'),
  payment_reversal_returned: msg('Dispute settled: credits returned'),
  credit_transfer_out: msg('Moved to another of your companies'),
  credit_transfer_in: msg('Moved from another of your companies'),
};

function operationLabel(op) {
  if (OPERATION_LABEL[op]) return tx(OPERATION_LABEL[op]);
  if (String(op).startsWith('refund')) return tx('Refund');
  const t = String(op || 'Credits').replace(/_/g, ' ');
  return t.charAt(0).toUpperCase() + t.slice(1);
}

const per = (credits, cost) => (cost > 0 ? Math.floor(credits / cost) : 0);

/* ── Balance ─────────────────────────────────────────── */
function Balance({ credits }) {
  if (credits.isLoading) return <SkeletonList rows={1} h={120} />;
  if (credits.isError) return <ErrorState title={tx('Your balance didn’t load.')} error={credits.error} onRetry={credits.refetch} />;
  const { balance, costs, dailyFreeAvailable, expiresAt, expiringCredits, annualPassUntil, creditsOwed } = credits.data;
  return (
    <div className="panel panel-pad bl-balance">
      <div className="stack-sm">
        <span className="small muted">{tx('Balance')}</span>
        <span className="bl-balance-num num">{txCredits(balance)}</span>
        <span className="small muted">{balance < costs.read ? tx('Reading a tender takes {credits} credits', { credits: costs.read }) : tx('≈ {count} read at {credits} credits each', { count: txCount(per(balance, costs.read), 'tender'), credits: costs.read })}</span>
      </div>
      <div className="stack-sm bl-balance-side">
        {annualPassUntil && <Badge tone="navy">{tx('Annual pass until {date}', { date: formatDate(annualPassUntil) })}</Badge>}
        {creditsOwed > 0 && <span className="small text-warn">{tx('{credits} owed: a payment was returned after they were used', { credits: txCredits(creditsOwed) })}</span>}
        {dailyFreeAvailable && <Badge tone="pass">{tx('Today’s free read is available')}</Badge>}
        {expiresAt && <span className="small muted">{expiringCredits ? tx('{credits} expire on {date}', { credits: txCredits(expiringCredits), date: formatDate(expiresAt) }) : tx('Oldest credits expire on {date}', { date: formatDate(expiresAt) })}</span>}
      </div>
    </div>
  );
}

/* ── What credits buy ────────────────────────────────── */
function CreditUses({ costs }) {
  return (
    <section className="panel" aria-labelledby="bl-uses">
      <div className="panel-head"><h2 id="bl-uses">{tx('What credits buy')}</h2></div>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th scope="col">{tx('Action')}</th>
              <th scope="col">{tx('What you get')}</th>
              <th scope="col" className="right">{tx('Credits')}</th>
            </tr>
          </thead>
          <tbody>
            {USES.map((u) => (
              <tr key={u.key}>
                <td className="strong nowrap">{tx(u.label)}</td>
                <td className="small muted">{tx(u.what)}</td>
                <td className="right num nowrap">{costs[u.key]}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="panel-body small muted bl-uses-note">
        {tx('Your first tender read each day is free. If we can’t read your document, the credits come back automatically.')}
      </p>
    </section>
  );
}

/* ── Packs ───────────────────────────────────────────── */
function Packs({ plans, languages = false, costs, payingId, onPay, canBuy }) {
  if (plans.isLoading) return <SkeletonList rows={1} h={200} />;
  if (plans.isError) return <ErrorState title={tx('Credit packs didn’t load.')} error={plans.error} onRetry={plans.refetch} />;
  const list = (Array.isArray(plans.data) ? plans.data : []).filter((p) => Boolean(p.language_pack) === languages);
  if (!list.length) {
    return (
      <EmptyState
        icon={Wallet}
        title={tx('No credit packs on sale right now')}
        actions={<Button as="a" href={`mailto:${SUPPORT}?subject=Buy%20credits`}>{tx('Email {address}', { address: SUPPORT })}</Button>}
      >
        {tx('Write to us and we’ll add credits to your account.')}
      </EmptyState>
    );
  }
  const fullRun = (costs.read || 0) + (costs.eligibility || 0) + (costs.bid_file || 0);
  return (
    <div className="bl-packs">
      {list.map((p) => {
        const credits = Number(p.credits) || (Number(p.tender_credits) || 0) * 100;
        const price = Number(p.price_inr) || 0;
        const id = p.tier_id || p.id;
        return (
          <article key={id} className={`panel bl-pack${p.is_popular ? ' bl-pack-popular' : ''}`} aria-labelledby={`pack-${id}`}>
            <div className="stack-sm">
              <div className="row-between">
                <h3 id={`pack-${id}`} className="bl-pack-name">{p.name}</h3>
                {p.is_popular && <Badge tone="navy">{tx('Recommended')}</Badge>}
              </div>
              <div className="bl-price money">{formatINR(price)}</div>
              <span className="xsmall faint">{tx('Final price · No GST')}</span>
            </div>
            <ul className="bl-pack-facts">
              <li><span className="strong num">{txCredits(credits)}</span></li>
              <li>{tx('≈ {count} read', { count: txCount(per(credits, costs.read), 'tender') })}</li>
              {fullRun > 0 && <li>{tx('or ≈ {n} from read to bid file', { n: per(credits, fullRun) })}</li>}
              {p.alerts && <li>{p.alerts.a_day ? tx('Tender alerts: {n} searches a day for a year', { n: p.alerts.a_day }) : tx('Tender alerts: {n} searches, to use within a year', { n: p.alerts.searches })}</li>}
              {p.validity_days ? <li>{tx('Valid for {n} days', { n: p.validity_days })}</li> : null}
            </ul>
            {canBuy && <Button
              variant={p.is_popular ? 'primary' : 'secondary'}
              block
              loading={payingId === id}
              disabled={Boolean(payingId)}
              onClick={() => onPay(p, id, credits, price)}
            >
              {tx('Pay {amount}', { amount: formatINR(price) })}
            </Button>}
          </article>
        );
      })}
    </div>
  );
}

/* ── Credit ledger ───────────────────────────────────── */
const STAGE_NAME = { read: msg('Read'), language: msg('Language'), eligibility: msg('Eligibility'), bid_file: msg('Bid file'), question: msg('Question'), documents: msg('Documents') };
const KIND = {
  charge: { label: msg('Charge') },
  free: { label: msg('Free'), tone: 'pass' },
  refund: { label: msg('Refund'), tone: 'navy' },
  topup: { label: msg('Top-up'), tone: 'pass' },
  bonus: { label: msg('Bonus'), tone: 'pass' },
  adjustment: { label: msg('Adjustment'), tone: 'warn' },
  reversal: { label: msg('Reversal'), tone: 'warn' },
  expiry: { label: msg('Expired'), tone: 'warn' },
  transfer: { label: msg('Transfer'), tone: 'navy' },
};
const REFUND_REASON = {
  invalid_document: msg('The file wasn’t a readable tender'),
  eligibility_failed: msg('The check didn’t finish'),
  compile_failed: msg('The bid file wasn’t made'),
  ai_unavailable: msg('The AI service was down'),
  rag_failed: msg('The question wasn’t answered'),
};
const refundReason = (r) => REFUND_REASON[String(r || '').split(':')[0]] || msg('Returned automatically');
const PAGE_SIZE = 25;

function Ledger() {
  const [page, setPage] = useState(1);
  const ledger = useLedger(page);
  if (ledger.isLoading) return <SkeletonList rows={4} h={40} />;
  if (ledger.isError) return <ErrorState title={tx('Your history didn’t load.')} error={ledger.error} onRetry={ledger.refetch} />;
  const { items = [], total = 0 } = ledger.data || {};
  if (!total) {
    return (
      <EmptyState icon={Receipt} title={tx('No credits used yet')} actions={<Button as={Link} to="/tenders">{tx('Go to my tenders')}</Button>}>
        {tx('Each time you read a tender, check eligibility or make a bid file, it shows here.')}
      </EmptyState>
    );
  }
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  return (
    <>
      <div className="table-wrap">
        <table className="table bl-ledger">
          <thead>
            <tr>
              <th scope="col">{tx('Date')}</th>
              <th scope="col">{tx('What')}</th>
              <th scope="col">{tx('Stage')}</th>
              <th scope="col">{tx('Type')}</th>
              <th scope="col" className="right">{tx('Credits')}</th>
              <th scope="col" className="right">{tx('Balance after')}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((r) => {
              const d = Number(r.delta) || 0;
              const kind = KIND[r.kind] || KIND.charge;
              return (
                <tr key={r.id}>
                  <td className="nowrap small">{formatStamp(r.created_at)}</td>
                  <td>
                    <span className="bl-what">
                      <span>{r.kind === 'free' && r.stage === 'read' ? tx('Free daily read') : operationLabel(r.operation_type)}</span>
                      {r.tender_id && (
                        <Link className="small" to={`/tenders/${r.tender_id}/overview`}>{r.tender_title || tx('Open tender')}</Link>
                      )}
                      {r.kind === 'refund' && <span className="xsmall faint">{tx(refundReason(r.reason))}</span>}
                    </span>
                  </td>
                  <td className="small">{STAGE_NAME[r.stage] ? tx(STAGE_NAME[r.stage]) : '—'}</td>
                  <td><Badge tone={kind.tone}>{tx(kind.label)}</Badge></td>
                  <td className={`right num nowrap ${d > 0 ? 'bl-plus' : ''}`}>{d > 0 ? `+${d}` : d < 0 ? `−${Math.abs(d)}` : '0'}</td>
                  <td className="right num nowrap">{txCredits(r.balance_after)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {pages > 1 && (
        <div className="row-between bl-pager">
          <span className="small muted">{tx('Page {page} of {pages} · {total} entries', { page, pages, total })}</span>
          <div className="row">
            <Button size="sm" disabled={page <= 1 || ledger.isFetching} onClick={() => setPage((p) => p - 1)}>{tx('Newer')}</Button>
            <Button size="sm" disabled={page >= pages || ledger.isFetching} onClick={() => setPage((p) => p + 1)}>{tx('Older')}</Button>
          </div>
        </div>
      )}
    </>
  );
}

/* ── Invoices ────────────────────────────────────────── */
function InvoiceDialog({ invoiceNo, onClose }) {
  const q = useInvoice(invoiceNo);
  const inv = q.data;
  const fin = inv?.financials || {};
  return (
    <Dialog
      open
      wide
      onClose={onClose}
      title={tx('Invoice {no}', { no: invoiceNo })}
      footer={(
        <>
          <Button variant="ghost" onClick={onClose}>{tx('Close')}</Button>
          <Button variant="primary" icon={Printer} onClick={() => window.print()} disabled={!inv}>{tx('Print invoice')}</Button>
        </>
      )}
    >
      {q.isLoading ? (
        <SkeletonList rows={4} h={32} />
      ) : q.isError ? (
        <ErrorState title={tx('This invoice didn’t load.')} error={q.error} onRetry={q.refetch} />
      ) : (
        <div className="bl-invoice stack">
          <div className="bl-inv-parties">
            <div className="stack-sm">
              <span className="xsmall faint">{tx('From')}</span>
              <span className="strong">{inv.seller?.name || 'BidBharo'}</span>
              {inv.seller?.email && <span className="small">{inv.seller.email}</span>}
              {inv.seller?.address && <span className="small">{inv.seller.address}</span>}
            </div>
            <div className="stack-sm">
              <span className="xsmall faint">{tx('Billed to')}</span>
              <span className="strong">{inv.buyer?.name}</span>
              {inv.buyer?.email && <span className="small">{inv.buyer.email}</span>}
            </div>
          </div>
          <dl className="bl-inv-meta">
            <div><dt>{tx('Invoice no.')}</dt><dd>{inv.invoice_no}</dd></div>
            <div><dt>{tx('Date')}</dt><dd>{inv.invoice_date}</dd></div>
            {inv.payment_id && <div><dt>{tx('Payment reference')}</dt><dd className="bl-break">{inv.payment_id}</dd></div>}
            <div><dt>{tx('Status')}</dt><dd>{inv.payment_status === 'PAID' ? tx('Paid') : inv.payment_status}</dd></div>
          </dl>
          <table className="table">
            <thead>
              <tr>
                <th scope="col">{tx('Description')}</th>
                <th scope="col" className="right">{tx('Amount')}</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>
                  {inv.service_description}
                  {inv.credits_added ? <span className="small muted"> · {txCredits(inv.credits_added)}</span> : null}
                </td>
                <td className="right money">{formatINR(fin.subtotal_amount ?? fin.total_invoice_amount)}</td>
              </tr>
              <tr className="bl-inv-total">
                <td className="strong">{tx('Total paid')}</td>
                <td className="right money strong">{formatINR(fin.total_invoice_amount)}</td>
              </tr>
            </tbody>
          </table>
          <p className="xsmall faint">{tx(inv.note || 'No GST is charged on this invoice.')}</p>
        </div>
      )}
    </Dialog>
  );
}

function Invoices({ wallet, onView }) {
  if (wallet.isLoading) return <SkeletonList rows={2} h={40} />;
  if (wallet.isError) return <ErrorState title={tx('Your invoices didn’t load.')} error={wallet.error} onRetry={wallet.refetch} />;
  const list = wallet.data?.invoices || [];
  if (!list.length) {
    return (
      <EmptyState icon={FileText} title={tx('No invoices yet')}>
        {tx('An invoice appears here after each payment.')}
      </EmptyState>
    );
  }
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th scope="col">{tx('Date')}</th>
            <th scope="col">{tx('Pack')}</th>
            <th scope="col" className="right">{tx('Credits')}</th>
            <th scope="col" className="right">{tx('Paid')}</th>
            <th scope="col"><span className="visually-hidden">{tx('Invoice')}</span></th>
          </tr>
        </thead>
        <tbody>
          {list.map((o) => (
            <tr key={o.invoice_no || o.order_id}>
              <td className="nowrap small">{formatDate(o.paid_at)}</td>
              <td>{o.plan_name}</td>
              <td className="right num">{o.credits_added ?? '—'}</td>
              <td className="right money nowrap">{formatINR(o.amount_inr)}</td>
              <td className="right">
                {o.invoice_no
                  ? <Button size="sm" variant="ghost" onClick={() => onView(o.invoice_no)}>{tx('View invoice')}</Button>
                  : <span className="xsmall faint">{tx('Invoice pending')}</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* ── Page ────────────────────────────────────────────── */
export default function Billing() {
  useTitle(tx('Billing'));
  const credits = useCredits();
  const plans = usePlans({ languages: true });
  const wallet = useWallet();
  const vault = useVault();
  const { user, refreshUser } = useAuth();
  const qc = useQueryClient();
  const { toast } = useToast();
  const [payingId, setPayingId] = useState(null);
  const [result, setResult] = useState(null);
  const [invoiceNo, setInvoiceNo] = useState(null);
  const closeInvoice = useCallback(() => setInvoiceNo(null), []);
  const costs = credits.data?.costs || DEFAULT_COSTS;
  const languageCosts = credits.data?.languageCosts || LANGUAGE_COSTS;
  const languagePacks = Array.isArray(plans.data) && plans.data.some((p) => p.language_pack);
  // Came here from a 402: say what the credits are for, then offer the way back. Never re-run the action here.
  const resume = parseResume(useLocation().search);
  const resumeTender = useTender(resume?.next.split('/')[2]);
  const resumeName = resumeTender.data?.title || tx('tender');
  const resumeCost = resumeTender.data?.costs?.[resume?.action] ?? { ...costs, language: languageCosts.language }[resume?.action];
  const resumeLabel = resume && tx(ACTION_LABELS[resume.action]);

  // The bank can confirm after the window is closed. We ask a few times now; the server keeps asking after that.
  // The bank's own message may have added the credits first, so a higher balance counts as well as a payment we found.
  const looking = useRef(0);
  const lookAgain = async (before) => {
    looking.current += 1;
    const mine = looking.current;
    for (const wait of [3, 10, 25, 50]) {
      await new Promise((r) => { setTimeout(r, wait * 1000); });
      if (looking.current !== mine) return;
      const r = await api.checkOpenOrders().catch(() => null);
      if (looking.current !== mine) return;
      invalidateBilling(qc);
      if (r?.credited || (before != null && r?.credit_balance > before)) {
        refreshUser?.();
        toast(tx('Payment received. Your credits are added.'));
        setResult({ tone: 'pass', added: 0, invoiceNo: null });
        return;
      }
    }
  };

  const onPay = (plan, id, packCredits, price) => {
    const v = vault.data || {};
    const before = credits.data?.balance;
    setResult(null);
    startRazorpayCheckout({
      planId: id,
      planTitle: plan.name,
      priceInr: price,
      credits: packCredits,
      user: user || {},
      companyVault: { gstin: v.gstin, officeEmail: v.office_email, officePhone: v.office_phone, companyName: v.company_name },
      onStart: () => setPayingId(id),
      onSuccess: (res) => {
        setPayingId(null);
        invalidateBilling(qc);
        refreshUser?.();
        const added = Number(res?.creditsAdded) || 0;
        looking.current += 1;
        if (!added) lookAgain(before);
        toast(added ? tx('Paid. {credits} added.', { credits: txCredits(added) }) : tx('Paid. Your balance is updating.'));
        setResult({ tone: 'pass', added, invoiceNo: res?.invoiceNo || null });
      },
      onError: (message, { opened = true } = {}) => {
        setPayingId(null);
        setResult({ tone: 'fail', message, opened });
        if (opened) lookAgain(before);
      },
      onDismiss: () => {
        setPayingId(null);
        setResult({ tone: 'info', message: tx('The payment window was closed. If money left your account, the credits come by themselves in a few minutes.') });
        lookAgain(before);
      },
    });
  };

  return (
    <div className="page bl-page">
      <div className="page-head">
        <div className="stack-sm grow">
          <p>{tx('Pay per tender with credits. See what you spent and download invoices.')}</p>
        </div>
      </div>

      <div className="stack">
        <Balance credits={credits} />
        <WelcomeCredits />
        {user?.workspace_role === 'owner' && <div className="row"><MoveCredits /></div>}

        {resume && result?.tone !== 'pass' && (
          <Notice>
            {typeof resumeCost === 'number'
              ? tx('You need {n} credits to {action}.', { n: resumeCost, action: resumeLabel })
              : tx('Buy credits to {action}.', { action: resumeLabel })}{' '}
            {tx('After paying, you can go back to the tender and continue.')}
          </Notice>
        )}

        {result?.tone === 'pass' && (
          <Notice
            tone="pass"
            action={result.invoiceNo && <Button size="sm" onClick={() => setInvoiceNo(result.invoiceNo)}>{tx('View invoice')}</Button>}
          >
            {tx('Payment received.')} {result.added ? tx('{credits} added to your balance.', { credits: txCredits(result.added) }) : tx('Your balance is updating.')}
            {resume && (
              <>
                {' '}
                <Link to={`${resume.next}?run=${resume.action}`}>
                  {tx('Back to {tender}: {action}', { tender: resumeName, action: resumeLabel })}
                </Link>
              </>
            )}
          </Notice>
        )}
        {result?.tone === 'fail' && (
          <Notice tone="fail">
            <strong>{result.opened ? tx('Payment didn’t go through.') : tx('The payment didn’t start.')}</strong> {result.message}{' '}
            {result.opened
              ? tx('If money left your account, the credits are added once the bank confirms the payment. If they don’t show within an hour, email {address} with your payment reference.', { address: <a href={`mailto:${SUPPORT}`}>{SUPPORT}</a> })
              : tx('Nothing was charged.')}
          </Notice>
        )}
        {result?.tone === 'info' && <Notice>{result.message}</Notice>}

        <section className="stack" aria-labelledby="bl-buy">
          <div className="section-title"><h2 id="bl-buy">{tx('Buy credits')}</h2></div>
          <Packs plans={plans} costs={costs} payingId={payingId} onPay={onPay} canBuy={canManage(user)} />
          {!canManage(user) && <Notice>{tx('Only an owner or admin of your company can buy credits. Ask them to add some.')}</Notice>}
          <p className="xsmall faint">{tx('Tender alerts: an alert takes one search in each state every time it runs. Searching on Find tenders yourself does not use them.')}</p>
          <p className="xsmall faint">{tx('Pay with UPI, card or net banking through Razorpay. An invoice is made for every payment. All credits last one year, free ones too.')}</p>
        </section>

        {languagePacks && (
          <section className="stack" aria-labelledby="bl-languages">
            <div className="section-title"><h2 id="bl-languages">{tx('Packs for tenders in Indian languages')}</h2></div>
            <p className="small muted">
              {tx('Tenders in Hindi, Marathi, Gujarati and 8 more languages cost 20% more: {read} credits to read, {eligibility} to check eligibility and {bidFile} for the bid file. These packs cover the same number of such tenders as the packs above. Any credits work for any tender.', { read: languageCosts.read, eligibility: languageCosts.eligibility, bidFile: languageCosts.bid_file })}
            </p>
            <Packs plans={plans} languages costs={languageCosts} payingId={payingId} onPay={onPay} canBuy={canManage(user)} />
          </section>
        )}

        <CreditUses costs={costs} />

        <section className="panel" aria-labelledby="bl-history">
          <div className="panel-head"><h2 id="bl-history">{tx('Credit history')}</h2></div>
          <Ledger />
        </section>

        <section className="panel" aria-labelledby="bl-invoices">
          <div className="panel-head"><h2 id="bl-invoices">{tx('Invoices')}</h2></div>
          <Invoices wallet={wallet} onView={setInvoiceNo} />
        </section>
      </div>

      {invoiceNo && <InvoiceDialog invoiceNo={invoiceNo} onClose={closeInvoice} />}
    </div>
  );
}
