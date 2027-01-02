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
import { formatCredits, formatDate, formatStamp, formatINR } from '../lib/format';
import { useTitle } from '../lib/useTitle';
import { SITE } from '../lib/site';
import { ACTION_LABELS, parseResume } from '../lib/resume';
import { canManage } from '../data/platform';
import { MoveCredits } from './billing/MoveCredits';
import { WelcomeCredits } from './billing/WelcomeCredits';
import './billing/billing.css';

const SUPPORT = SITE.supportEmail;

const USES = [
  { key: 'read', label: 'Read a tender', what: 'Dates, money, scope and the documents you must submit, with page numbers.' },
  { key: 'eligibility', label: 'Check eligibility', what: 'Every rule checked against your company papers, with the clause it came from.' },
  { key: 'bid_file', label: 'Make bid file', what: 'Filled forms, cover letter and document checklist, ready to sign.' },
  { key: 'question', label: 'Ask a question', what: 'One answer about the tender, with page references.' },
];

const OPERATION_LABEL = {
  stage1_screening: 'Read a tender',
  language_read: 'Language support for a tender',
  refund_language_read: 'Refund: language support not used',
  documents_unlock: 'Downloaded tender documents',
  stage2_eligibility: 'Checked eligibility',
  stage3_compile: 'Made bid file',
  rag_query: 'Asked a question',
  audit_review: 'Checked bid file before submitting',
  boq_export: 'Downloaded BOQ',
  daily_free_screening: 'Free daily read',
  refund: 'Refund: document couldn’t be read',
  refund_stage1_screening: 'Refund: document couldn’t be read',
  refund_stage2_eligibility: 'Refund: eligibility check didn’t finish',
  refund_stage3_compile: 'Refund: bid file wasn’t made',
  refund_rag_query: 'Refund: question wasn’t answered',
  signup_bonus: 'Welcome credits',
  plan_purchase: 'Bought credits',
  razorpay_purchase: 'Bought credits',
  razorpay_webhook: 'Bought credits',
  admin_topup: 'Credits added by BidBharo',
  admin_grant: 'Credits added by BidBharo',
  admin_deduct: 'Credits removed by BidBharo',
  credit_expiry: 'Credits expired',
  ledger_repair: 'Balance corrected by BidBharo',
  payment_reversal: 'Payment refunded or disputed: credits taken back',
  payment_reversal_returned: 'Dispute settled: credits returned',
  credit_transfer_out: 'Moved to another of your companies',
  credit_transfer_in: 'Moved from another of your companies',
};

function operationLabel(op) {
  if (OPERATION_LABEL[op]) return OPERATION_LABEL[op];
  if (String(op).startsWith('refund')) return 'Refund';
  const t = String(op || 'Credits').replace(/_/g, ' ');
  return t.charAt(0).toUpperCase() + t.slice(1);
}

const per = (credits, cost) => (cost > 0 ? Math.floor(credits / cost) : 0);

/* ── Balance ─────────────────────────────────────────── */
function Balance({ credits }) {
  if (credits.isLoading) return <SkeletonList rows={1} h={120} />;
  if (credits.isError) return <ErrorState title="Your balance didn’t load." error={credits.error} onRetry={credits.refetch} />;
  const { balance, costs, dailyFreeAvailable, expiresAt, expiringCredits, annualPassUntil, creditsOwed } = credits.data;
  return (
    <div className="panel panel-pad bl-balance">
      <div className="stack-sm">
        <span className="small muted">Balance</span>
        <span className="bl-balance-num num">{formatCredits(balance)}</span>
        <span className="small muted">{balance < costs.read ? `Reading a tender takes ${costs.read} credits` : `≈ ${per(balance, costs.read)} ${per(balance, costs.read) === 1 ? 'tender' : 'tenders'} read at ${costs.read} credits each`}</span>
      </div>
      <div className="stack-sm bl-balance-side">
        {annualPassUntil && <Badge tone="navy">Annual pass until {formatDate(annualPassUntil)}</Badge>}
        {creditsOwed > 0 && <span className="small text-warn">{formatCredits(creditsOwed)} owed: a payment was returned after they were used</span>}
        {dailyFreeAvailable && <Badge tone="pass">Today’s free read is available</Badge>}
        {expiresAt && <span className="small muted">{expiringCredits ? formatCredits(expiringCredits) : 'Oldest credits'} expire on {formatDate(expiresAt)}</span>}
      </div>
    </div>
  );
}

/* ── What credits buy ────────────────────────────────── */
function CreditUses({ costs }) {
  return (
    <section className="panel" aria-labelledby="bl-uses">
      <div className="panel-head"><h2 id="bl-uses">What credits buy</h2></div>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th scope="col">Action</th>
              <th scope="col">What you get</th>
              <th scope="col" className="right">Credits</th>
            </tr>
          </thead>
          <tbody>
            {USES.map((u) => (
              <tr key={u.key}>
                <td className="strong nowrap">{u.label}</td>
                <td className="small muted">{u.what}</td>
                <td className="right num nowrap">{costs[u.key]}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="panel-body small muted bl-uses-note">
        Your first tender read each day is free. If we can’t read your document, the credits come back automatically.
      </p>
    </section>
  );
}

/* ── Packs ───────────────────────────────────────────── */
function Packs({ plans, languages = false, costs, payingId, onPay, canBuy }) {
  if (plans.isLoading) return <SkeletonList rows={1} h={200} />;
  if (plans.isError) return <ErrorState title="Credit packs didn’t load." error={plans.error} onRetry={plans.refetch} />;
  const list = (Array.isArray(plans.data) ? plans.data : []).filter((p) => Boolean(p.language_pack) === languages);
  if (!list.length) {
    return (
      <EmptyState
        icon={Wallet}
        title="No credit packs on sale right now"
        actions={<Button as="a" href={`mailto:${SUPPORT}?subject=Buy%20credits`}>Email {SUPPORT}</Button>}
      >
        Write to us and we’ll add credits to your account.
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
                {p.is_popular && <Badge tone="navy">Recommended</Badge>}
              </div>
              <div className="bl-price money">{formatINR(price)}</div>
              <span className="xsmall faint">Final price · No GST</span>
            </div>
            <ul className="bl-pack-facts">
              <li><span className="strong num">{formatCredits(credits)}</span></li>
              <li>≈ {per(credits, costs.read)} {per(credits, costs.read) === 1 ? 'tender' : 'tenders'} read</li>
              {fullRun > 0 && <li>or ≈ {per(credits, fullRun)} from read to bid file</li>}
              {p.alerts && <li>{p.alerts.a_day ? `Tender alerts: ${p.alerts.a_day} searches a day for a year` : `Tender alerts: ${p.alerts.searches} searches, to use within a year`}</li>}
              {p.validity_days ? <li>Valid for {p.validity_days} days</li> : null}
            </ul>
            {canBuy && <Button
              variant={p.is_popular ? 'primary' : 'secondary'}
              block
              loading={payingId === id}
              disabled={Boolean(payingId)}
              onClick={() => onPay(p, id, credits, price)}
            >
              Pay {formatINR(price)}
            </Button>}
          </article>
        );
      })}
    </div>
  );
}

/* ── Credit ledger ───────────────────────────────────── */
const STAGE_NAME = { read: 'Read', language: 'Language', eligibility: 'Eligibility', bid_file: 'Bid file', question: 'Question', documents: 'Documents' };
const KIND = {
  charge: { label: 'Charge' },
  free: { label: 'Free', tone: 'pass' },
  refund: { label: 'Refund', tone: 'navy' },
  topup: { label: 'Top-up', tone: 'pass' },
  bonus: { label: 'Bonus', tone: 'pass' },
  adjustment: { label: 'Adjustment', tone: 'warn' },
  reversal: { label: 'Reversal', tone: 'warn' },
  expiry: { label: 'Expired', tone: 'warn' },
  transfer: { label: 'Transfer', tone: 'navy' },
};
const REFUND_REASON = {
  invalid_document: 'The file wasn’t a readable tender',
  eligibility_failed: 'The check didn’t finish',
  compile_failed: 'The bid file wasn’t made',
  ai_unavailable: 'The AI service was down',
  rag_failed: 'The question wasn’t answered',
};
const refundReason = (r) => REFUND_REASON[String(r || '').split(':')[0]] || 'Returned automatically';
const PAGE_SIZE = 25;

function Ledger() {
  const [page, setPage] = useState(1);
  const ledger = useLedger(page);
  if (ledger.isLoading) return <SkeletonList rows={4} h={40} />;
  if (ledger.isError) return <ErrorState title="Your history didn’t load." error={ledger.error} onRetry={ledger.refetch} />;
  const { items = [], total = 0 } = ledger.data || {};
  if (!total) {
    return (
      <EmptyState icon={Receipt} title="No credits used yet" actions={<Button as={Link} to="/tenders">Go to my tenders</Button>}>
        Each time you read a tender, check eligibility or make a bid file, it shows here.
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
              <th scope="col">Date</th>
              <th scope="col">What</th>
              <th scope="col">Stage</th>
              <th scope="col">Type</th>
              <th scope="col" className="right">Credits</th>
              <th scope="col" className="right">Balance after</th>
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
                      <span>{r.kind === 'free' && r.stage === 'read' ? 'Free daily read' : operationLabel(r.operation_type)}</span>
                      {r.tender_id && (
                        <Link className="small" to={`/tenders/${r.tender_id}/overview`}>{r.tender_title || 'Open tender'}</Link>
                      )}
                      {r.kind === 'refund' && <span className="xsmall faint">{refundReason(r.reason)}</span>}
                    </span>
                  </td>
                  <td className="small">{STAGE_NAME[r.stage] || '—'}</td>
                  <td><Badge tone={kind.tone}>{kind.label}</Badge></td>
                  <td className={`right num nowrap ${d > 0 ? 'bl-plus' : ''}`}>{d > 0 ? `+${d}` : d < 0 ? `−${Math.abs(d)}` : '0'}</td>
                  <td className="right num nowrap">{formatCredits(r.balance_after)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {pages > 1 && (
        <div className="row-between bl-pager">
          <span className="small muted">Page {page} of {pages} · {total} entries</span>
          <div className="row">
            <Button size="sm" disabled={page <= 1 || ledger.isFetching} onClick={() => setPage((p) => p - 1)}>Newer</Button>
            <Button size="sm" disabled={page >= pages || ledger.isFetching} onClick={() => setPage((p) => p + 1)}>Older</Button>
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
      title={`Invoice ${invoiceNo}`}
      footer={(
        <>
          <Button variant="ghost" onClick={onClose}>Close</Button>
          <Button variant="primary" icon={Printer} onClick={() => window.print()} disabled={!inv}>Print invoice</Button>
        </>
      )}
    >
      {q.isLoading ? (
        <SkeletonList rows={4} h={32} />
      ) : q.isError ? (
        <ErrorState title="This invoice didn’t load." error={q.error} onRetry={q.refetch} />
      ) : (
        <div className="bl-invoice stack">
          <div className="bl-inv-parties">
            <div className="stack-sm">
              <span className="xsmall faint">From</span>
              <span className="strong">{inv.seller?.name || 'BidBharo'}</span>
              {inv.seller?.email && <span className="small">{inv.seller.email}</span>}
              {inv.seller?.address && <span className="small">{inv.seller.address}</span>}
            </div>
            <div className="stack-sm">
              <span className="xsmall faint">Billed to</span>
              <span className="strong">{inv.buyer?.name}</span>
              {inv.buyer?.email && <span className="small">{inv.buyer.email}</span>}
            </div>
          </div>
          <dl className="bl-inv-meta">
            <div><dt>Invoice no.</dt><dd>{inv.invoice_no}</dd></div>
            <div><dt>Date</dt><dd>{inv.invoice_date}</dd></div>
            {inv.payment_id && <div><dt>Payment reference</dt><dd className="bl-break">{inv.payment_id}</dd></div>}
            <div><dt>Status</dt><dd>{inv.payment_status === 'PAID' ? 'Paid' : inv.payment_status}</dd></div>
          </dl>
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Description</th>
                <th scope="col" className="right">Amount</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>
                  {inv.service_description}
                  {inv.credits_added ? <span className="small muted"> · {formatCredits(inv.credits_added)}</span> : null}
                </td>
                <td className="right money">{formatINR(fin.subtotal_amount ?? fin.total_invoice_amount)}</td>
              </tr>
              <tr className="bl-inv-total">
                <td className="strong">Total paid</td>
                <td className="right money strong">{formatINR(fin.total_invoice_amount)}</td>
              </tr>
            </tbody>
          </table>
          <p className="xsmall faint">{inv.note || 'No GST is charged on this invoice.'}</p>
        </div>
      )}
    </Dialog>
  );
}

function Invoices({ wallet, onView }) {
  if (wallet.isLoading) return <SkeletonList rows={2} h={40} />;
  if (wallet.isError) return <ErrorState title="Your invoices didn’t load." error={wallet.error} onRetry={wallet.refetch} />;
  const list = wallet.data?.invoices || [];
  if (!list.length) {
    return (
      <EmptyState icon={FileText} title="No invoices yet">
        An invoice appears here after each payment.
      </EmptyState>
    );
  }
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th scope="col">Date</th>
            <th scope="col">Pack</th>
            <th scope="col" className="right">Credits</th>
            <th scope="col" className="right">Paid</th>
            <th scope="col"><span className="visually-hidden">Invoice</span></th>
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
                  ? <Button size="sm" variant="ghost" onClick={() => onView(o.invoice_no)}>View invoice</Button>
                  : <span className="xsmall faint">Invoice pending</span>}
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
  useTitle('Billing');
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
  const resumeName = resumeTender.data?.title || 'tender';
  const resumeCost = resumeTender.data?.costs?.[resume?.action] ?? { ...costs, language: languageCosts.language }[resume?.action];
  const resumeLabel = resume && ACTION_LABELS[resume.action];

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
        toast('Payment received. Your credits are added.');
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
        toast(added ? `Paid. ${formatCredits(added)} added.` : 'Paid. Your balance is updating.');
        setResult({ tone: 'pass', added, invoiceNo: res?.invoiceNo || null });
      },
      onError: (msg, { opened = true } = {}) => {
        setPayingId(null);
        setResult({ tone: 'fail', message: msg, opened });
        if (opened) lookAgain(before);
      },
      onDismiss: () => {
        setPayingId(null);
        setResult({ tone: 'info', message: 'The payment window was closed. If money left your account, the credits come by themselves in a few minutes.' });
        lookAgain(before);
      },
    });
  };

  return (
    <div className="page bl-page">
      <div className="page-head">
        <div className="stack-sm grow">
          <p>Pay per tender with credits. See what you spent and download invoices.</p>
        </div>
      </div>

      <div className="stack">
        <Balance credits={credits} />
        <WelcomeCredits />
        {user?.workspace_role === 'owner' && <div className="row"><MoveCredits /></div>}

        {resume && result?.tone !== 'pass' && (
          <Notice>
            {typeof resumeCost === 'number'
              ? `You need ${resumeCost} credits to ${resumeLabel}.`
              : `Buy credits to ${resumeLabel}.`}{' '}
            After paying, you can go back to the tender and continue.
          </Notice>
        )}

        {result?.tone === 'pass' && (
          <Notice
            tone="pass"
            action={result.invoiceNo && <Button size="sm" onClick={() => setInvoiceNo(result.invoiceNo)}>View invoice</Button>}
          >
            Payment received. {result.added ? `${formatCredits(result.added)} added to your balance.` : 'Your balance is updating.'}
            {resume && (
              <>
                {' '}
                <Link to={`${resume.next}?run=${resume.action}`}>
                  Back to {resumeName}: {resumeLabel}
                </Link>
              </>
            )}
          </Notice>
        )}
        {result?.tone === 'fail' && (
          <Notice tone="fail">
            <strong>{result.opened ? 'Payment didn’t go through.' : 'The payment didn’t start.'}</strong> {result.message}{' '}
            {result.opened ? (
              <>
                If money left your account, the credits are added once the bank confirms the payment. If they don’t show within an
                hour, email <a href={`mailto:${SUPPORT}`}>{SUPPORT}</a> with your payment reference.
              </>
            ) : 'Nothing was charged.'}
          </Notice>
        )}
        {result?.tone === 'info' && <Notice>{result.message}</Notice>}

        <section className="stack" aria-labelledby="bl-buy">
          <div className="section-title"><h2 id="bl-buy">Buy credits</h2></div>
          <Packs plans={plans} costs={costs} payingId={payingId} onPay={onPay} canBuy={canManage(user)} />
          {!canManage(user) && <Notice>Only an owner or admin of your company can buy credits. Ask them to add some.</Notice>}
          <p className="xsmall faint">Tender alerts: an alert takes one search in each state every time it runs. Searching on Find tenders yourself does not use them.</p>
          <p className="xsmall faint">Pay with UPI, card or net banking through Razorpay. An invoice is made for every payment. All credits last one year, free ones too.</p>
        </section>

        {languagePacks && (
          <section className="stack" aria-labelledby="bl-languages">
            <div className="section-title"><h2 id="bl-languages">Packs for tenders in Indian languages</h2></div>
            <p className="small muted">
              Tenders in Hindi, Marathi, Gujarati and 8 more languages cost 20% more: {languageCosts.read} credits to read, {languageCosts.eligibility} to
              check eligibility and {languageCosts.bid_file} for the bid file. These packs cover the same number of such tenders as the packs above. Any credits work for any tender.
            </p>
            <Packs plans={plans} languages costs={languageCosts} payingId={payingId} onPay={onPay} canBuy={canManage(user)} />
          </section>
        )}

        <CreditUses costs={costs} />

        <section className="panel" aria-labelledby="bl-history">
          <div className="panel-head"><h2 id="bl-history">Credit history</h2></div>
          <Ledger />
        </section>

        <section className="panel" aria-labelledby="bl-invoices">
          <div className="panel-head"><h2 id="bl-invoices">Invoices</h2></div>
          <Invoices wallet={wallet} onView={setInvoiceNo} />
        </section>
      </div>

      {invoiceNo && <InvoiceDialog invoiceNo={invoiceNo} onClose={closeInvoice} />}
    </div>
  );
}
