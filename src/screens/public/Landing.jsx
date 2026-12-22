import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  CheckCircle2, XCircle, Lock, Building2, Trash2,
  Banknote, HardHat, Gauge, Landmark, FileCheck, FilePenLine,
} from 'lucide-react';
import { Term, VerdictStamp } from '../../ui';
import { useTitle } from '../../lib/useTitle';
import { WELCOME_COPY } from '../../lib/site';
import { useAuth } from '../../context/AuthContext';
import { DEFAULT_COSTS, useCredits } from '../../data/hooks';
import api from '../../services/api';
import PublicLayout from './PublicLayout';
import HeroCarousel from './HeroCarousel';
import './landing.css';

/* ── Sample eligibility sheet (static product preview) ── */
const STATUS = {
  pass: { label: 'Meets', Icon: CheckCircle2 },
  fail: { label: 'Falls short', Icon: XCircle },
};

const SAMPLE_ROWS = [
  { status: 'pass', rule: 'Average annual turnover of ₹55 L in the last 3 years', yours: 'Yours: ₹1.12 Cr', page: 'p. 6 · cl. 4.1' },
  { status: 'pass', rule: 'Similar work: 1 of ₹1.47 Cr, 2 of ₹92 L or 3 of ₹73.6 L', yours: 'Yours: 2 works, ₹96 L and ₹1.02 Cr', page: 'p. 6 · cl. 4.2' },
  { status: 'fail', rule: 'Bid capacity (2AN − B) at least the estimated cost', yours: 'Yours: ₹1.61 Cr, short by ₹23 L', page: 'p. 7 · cl. 4.4' },
];

function SampleSheet() {
  const [tab, setTab] = useState('eligibility');
  return (
    <figure className="esheet lp-sheet" aria-labelledby="esheet-cap">
      <div className="row-between" style={{ marginBottom: 8, gap: 6, flexWrap: 'wrap' }}>
        <figcaption id="esheet-cap" className="esheet-cap" style={{ margin: 0 }}>See sample output</figcaption>
        <div role="tablist" aria-label="Sample output type" style={{ display: 'flex', gap: 6 }}>
          {[
            ['eligibility', 'Eligibility Sheet'],
            ['prebid', 'Pre-Bid Letter'],
            ['package', 'Bid Package'],
          ].map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={tab === id}
              className={`chip-toggle${tab === id ? ' is-on' : ''}`}
              onClick={() => setTab(id)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      {tab === 'eligibility' && (
        <>
          <div className="esheet-head">
            <p className="row-between xsmall faint">
              <span>Public Works Department · Building Division 2</span>
              <span className="badge">Illustration, not a live tender</span>
            </p>
            <p className="esheet-title">Construction of boundary wall and internal roads at Government ITI campus</p>
            <dl className="esheet-facts">
              <div><dt>Estimated cost</dt><dd className="money">₹1.84 Cr</dd></div>
              <div><dt>EMD</dt><dd className="money">₹3.68 L</dd></div>
              <div><dt>Closing</dt><dd className="countdown-soon">Closes in 3 days</dd></div>
            </dl>
          </div>
          <ul className="esheet-rows">
            {SAMPLE_ROWS.map((r) => {
              const s = STATUS[r.status];
              return (
                <li key={r.page} className={`esheet-row is-${r.status}`}>
                  <span className="esheet-status">
                    <s.Icon aria-hidden="true" />
                    {s.label}
                  </span>
                  <span className="esheet-rule">
                    {r.rule}
                    <span className="esheet-yours">{r.yours}</span>
                  </span>
                  <span className="esheet-page">{r.page}</span>
                </li>
              );
            })}
          </ul>
          <div className="esheet-foot">
            <div className="esheet-verdict">
              <VerdictStamp verdict="NOT_ELIGIBLE" land />
            </div>
            <p className="small">
              <strong>1 rule falls short.</strong>{' '}
              <span className="muted">Fix: bid capacity is ₹23 L short. Recheck after adding works in hand, or look at tenders up to ₹1.6 Cr.</span>
            </p>
          </div>
        </>
      )}
      {tab === 'prebid' && (
        <div className="esheet-head" style={{ display: 'grid', gap: 10 }}>
          <p className="xsmall faint">Auto-drafted on your Company Letterhead (.docx)</p>
          <p className="esheet-title">Subject: Request for Pre-Bid Clarifications — Clause 4.4 Bid Capacity</p>
          <p className="small muted">
            <strong>Clause 4.4 (p. 7):</strong> Existing formula requires 2AN − B ≥ ₹1.84 Cr.<br />
            <strong>Requested relaxation:</strong> Consider works completed within the last 7 financial years with CPWD cost-index escalation.<br />
            <strong>Justification:</strong> Enables qualified MSME contractors to participate competitively.
          </p>
          <p className="xsmall faint">Exported ready to sign with table of Clause | Provision | Request | Justification.</p>
        </div>
      )}
      {tab === 'package' && (
        <div className="esheet-head" style={{ display: 'grid', gap: 8 }}>
          <p className="xsmall faint">Cover 1 &amp; Cover 2 Letterhead Submission Bundle (.docx)</p>
          <ul className="small" style={{ margin: 0, paddingLeft: 18, display: 'grid', gap: 5 }}>
            <li><strong>Cover Letter</strong> — addressed to authority, on your letterhead</li>
            <li><strong>Non-Blacklisting Undertaking</strong> &amp; Bid Validity Declaration</li>
            <li><strong>Forms B–F</strong> — Turnover, Past Works, Machinery, Ongoing Commitments</li>
            <li><strong>Technical Methodology &amp; QC/HSE Plan</strong> tailored to the NIT scope</li>
            <li><strong>Final Audit Report</strong> checking missing dates, certs &amp; corrigenda</li>
          </ul>
        </div>
      )}
    </figure>
  );
}

/* ── Content ───────────────────────────────────────── */
const steps = (c) => [
  { title: 'Add a tender', text: 'Upload the NIT. Your first read each day is free.', cost: 'Free to add' },
  { title: 'Read the summary', text: 'Work, authority, value, EMD, key dates and the documents asked for, each with its page number.', cost: `${c.read} credits, first read each day free` },
  { title: 'Check eligibility', text: 'Each rule is checked against your company papers. You see what meets, what falls short and what is missing.', cost: `${c.eligibility} credits` },
  { title: 'Ask about any clause', text: 'Ask a question in plain words. The answer quotes the page it came from.', cost: `${c.question} credit per question` },
  { title: 'Download the bid file', text: 'Filled forms, cover letter and a document checklist for Cover 1 and Cover 2. Review and edit before you submit.', cost: `${c.bid_file} credits` },
];

const CHECKS = [
  { Icon: Banknote, term: 'turnover', title: 'Turnover', text: 'Your average annual turnover against the figure the NIT asks for, over the years it names.' },
  { Icon: HardHat, term: 'similarWork', title: 'Similar work', text: 'Your completed works against the 1 × 80%, 2 × 50% or 3 × 40% rule, or whatever split the NIT sets.' },
  { Icon: Gauge, term: 'bidCapacity', title: 'Bid capacity', text: 'Worked out with the 2AN − B formula from your turnover and works in hand.' },
  { Icon: Landmark, term: 'emd', title: 'EMD and MSE exemption', text: 'The EMD amount and form, and whether the NIT lets MSEs skip it. For works tenders this depends on the tender clause, so we show you the clause.' },
  { Icon: FileCheck, term: null, title: 'Required documents', text: 'Every certificate, affidavit and form the tender asks for, matched to the papers you have uploaded.' },
  { Icon: FilePenLine, term: 'corrigendum', title: 'Corrigenda', text: 'Changes to dates, values or rules after the NIT was published, shown next to the original clause.' },
];

const prices = (c) => [
  { what: 'Read a tender', n: c.read, note: 'First read each day is free' },
  { what: 'Check eligibility', n: c.eligibility, note: 'Against your company papers' },
  { what: 'Make the bid file', n: c.bid_file, note: 'Forms, cover letter and checklist' },
  { what: 'Ask a question', n: c.question, note: 'The answer quotes the page' },
];

const DOCS_TO_KEEP = [
  'PAN, GST registration and MSE (Udyam) certificate',
  'Contractor registration or enlistment certificate',
  'Income tax returns and audited balance sheets for the last 3 years',
  'Work orders and completion certificates for past works',
  'Solvency certificate from your bank',
  'Your letterhead, for forms and declarations',
];

const faqItems = (costs) => [
  {
    q: 'Is the eligibility result final?',
    a: (
      <p>
        No. It is a preliminary check based on the tender and the papers you give us. The tendering authority decides. That is why every rule shows the page and clause it came from, so you can check it yourself before you bid.
      </p>
    ),
  },
  {
    q: 'Which papers should I keep ready?',
    a: (
      <>
        <p>You can read a tender with no papers at all. To check eligibility, keep these as PDFs:</p>
        <ul>{DOCS_TO_KEEP.map((d) => <li key={d}>{d}</li>)}</ul>
      </>
    ),
  },
  {
    q: 'Which tenders can BidBharo read?',
    a: (
      <p>
        Any NIT downloaded as a PDF from CPPP, GeM, IREPS or a state e-procurement portal. The PDF needs readable text. A scanned copy often has none: if that happens, download the text PDF from the portal.
      </p>
    ),
  },
  {
    q: 'How do credits work?',
    a: (
      <p>
        You pay per tender, not per month. Reading a tender costs {costs.read} credits, checking eligibility {costs.eligibility} and making the bid file {costs.bid_file}. Each button shows its price before you click. Your first read every day is free. If we can’t read your document, the credits come back automatically. <Link to="/pricing">See pricing</Link>.
      </p>
    ),
  },
  {
    q: 'Does the MSE exemption from EMD apply to my tender?',
    a: (
      <p>
        Under the Public Procurement Policy, registered MSEs are exempt from EMD for goods and services. For works tenders it depends on what the tender says. BidBharo shows you the EMD clause of your tender, so you can see whether the exemption is allowed.
      </p>
    ),
  },
  {
    q: 'Who can see my documents?',
    a: (
      <p>
        Only people in your company’s account. Documents are stored encrypted, used only to read your tenders and prepare your forms, and you can delete them any time. Details are in our <Link to="/privacy">privacy policy</Link>.
      </p>
    ),
  },
];

const PHOTO_CREDIT = (
  <>
    Site photographs on this page are from Unsplash and used under the{' '}
    <a href="https://unsplash.com/license" target="_blank" rel="noopener noreferrer">Unsplash License</a>{' '}
    (free to use, no permission needed). They show construction work in general and are not BidBharo customers or projects.
  </>
);

export default function Landing() {
  useTitle(null);
  const { isAuthenticated } = useAuth();
  const credits = useCredits({ enabled: Boolean(isAuthenticated) });
  const costs = credits.data?.costs || DEFAULT_COSTS;
  const FAQ = faqItems(costs);
  const primary = isAuthenticated
    ? { to: '/today', label: 'Go to Today' }
    : { to: '/try', label: 'Read a tender free' };
  const [blogPosts, setBlogPosts] = useState([]);

  useEffect(() => {
    let active = true;
    api.listBlogPosts({ limit: 3 })
      .then((res) => { if (active && Array.isArray(res?.posts)) setBlogPosts(res.posts); })
      .catch(() => { /* optional section; keep landing clean if offline */ });
    return () => { active = false; };
  }, []);

  return (
    <PublicLayout footerNote={PHOTO_CREDIT}>
      <div className="lp-stage">
      <section className="lp-hero" aria-labelledby="hero-title">
        <HeroCarousel />
        <div className="pub-wrap lp-hero-grid">
          <div className="lp-hero-copy">
            <h1 id="hero-title">Know in 2 minutes if a tender is worth bidding.</h1>
            <p className="lp-lead">
              Upload the NIT or pick an open tender. BidBharo checks every eligibility clause against your company papers, shows the page each rule came from, and prepares the forms you submit.
            </p>
            <div className="row">
              <Link to={primary.to} className="btn btn-lg lp-btn-cta">{primary.label}</Link>
              {!isAuthenticated && <Link to="/login" className="btn btn-lg lp-btn-ghost">Sign in</Link>}
            </div>
            <ul className="lp-trust small">
              <li>Reads NITs from CPPP, GeM, IREPS and state NIC portals.</li>
              <li><Lock aria-hidden="true" />Your papers stay private to your company.</li>
              {!isAuthenticated && <li>First tender free, no account. PDF up to 20 MB.</li>}
            </ul>
          </div>
        </div>
      </section>
      <div className="lp-sheet-slot">
        <div className="pub-wrap"><SampleSheet /></div>
      </div>
      </div>

      <section id="how-it-works" className="lp-band lp-band-mist lp-blueprint" aria-labelledby="how-title">
        <div className="pub-wrap">
          <div className="pub-section-head">
            <h2 id="how-title">How it works</h2>
            <p className="muted">Five steps from NIT to bid file. You pay only for the steps you use.</p>
          </div>
          <ol className="lp-steps">
            {steps(costs).map((s) => (
              <li key={s.title}>
                <h3>{s.title}</h3>
                <p className="muted small">{s.text}</p>
                <p className="lp-cost small">{s.cost}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section className="lp-band" aria-labelledby="checks-title">
        <div className="pub-wrap">
          <div className="pub-section-head">
            <h2 id="checks-title">What it checks</h2>
            <p className="muted">The rules that most often get a works bid rejected at technical evaluation.</p>
          </div>
          <dl className="lp-checks">
            {CHECKS.map((c) => (
              <div key={c.title}>
                <c.Icon aria-hidden="true" />
                <dt>{c.term ? <Term k={c.term}>{c.title}</Term> : c.title}</dt>
                <dd className="muted small">{c.text}</dd>
              </div>
            ))}
          </dl>
        </div>
      </section>

      <section className="lp-band lp-band-mist" aria-labelledby="price-title">
        <div className="pub-wrap">
          <div className="pub-section-head">
            <h2 id="price-title">Pay per tender. No subscription.</h2>
            <p className="muted">Prices are in credits and shown on every button before you click.</p>
          </div>
          <ul className="lp-prices">
            {prices(costs).map((p) => (
              <li key={p.what}>
                <span className="lp-price-n">{p.n}</span>
                <span className="lp-price-unit">{p.n === 1 ? 'credit' : 'credits'}</span>
                <strong>{p.what}</strong>
                <span className="muted small">{p.note}</span>
              </li>
            ))}
          </ul>
          <ul className="pub-ticks small lp-price-notes">
            <li>If we can’t read your document, the credits come back automatically.</li>
            <li>{WELCOME_COPY}.</li>
          </ul>
          <p><Link to="/pricing">See credit packs and prices</Link></p>
        </div>
      </section>

      <section className="lp-band lp-band-night lp-blueprint" aria-labelledby="docs-title">
        <div className="pub-wrap lp-docs">
          <div>
            <h2 id="docs-title">Your documents stay yours</h2>
            <p className="lp-night-muted">Turnover figures and work orders are private. We treat them that way.</p>
            <ul className="lp-promises">
              <li><Lock aria-hidden="true" /><span><strong>Stored encrypted.</strong> In transit and at rest.</span></li>
              <li><Building2 aria-hidden="true" /><span><strong>Visible only to your company.</strong> Not to other bidders, not to buyers.</span></li>
              <li><Trash2 aria-hidden="true" /><span><strong>Delete any time.</strong> Remove any document yourself. Email us to delete your account.</span></li>
            </ul>
            <p><Link to="/privacy" className="lp-night-link">Read the privacy policy</Link></p>
          </div>
          <div className="lp-sources">
            <h3>Where tenders come from</h3>
            <p>
              Upload a NIT you downloaded from CPPP, GeM, IREPS or your state’s NIC e-procurement portal. After you sign in, you can also pick from a list of open tenders, filtered by state and type of work.
            </p>
            <p className="lp-night-muted small">BidBharo is not part of any government portal. You still submit your bid on the portal yourself, with your DSC.</p>
          </div>
        </div>
      </section>

      {blogPosts.length > 0 && (
        <section className="lp-band" aria-labelledby="blog-title">
          <div className="pub-wrap">
            <div className="pub-blog-home-head">
              <h2 id="blog-title">Guides and updates</h2>
              <Link to="/blog" className="small strong">See all articles</Link>
            </div>
            <ul className="pub-blog-grid">
              {blogPosts.map((post) => (
                <li key={post.id} className="panel pub-blog-card">
                  {post.cover_image_url && (
                    <Link to={`/blog/${post.slug}`} className="pub-blog-cover-link">
                      <img src={post.cover_image_url} alt="" className="pub-blog-cover" loading="lazy" />
                    </Link>
                  )}
                  <div className="pub-blog-card-body">
                    <div className="pub-blog-meta xsmall muted">
                      <span className="pub-blog-cat">{post.category}</span>
                      <span>{post.read_time_minutes || 3} min read</span>
                    </div>
                    <h3><Link to={`/blog/${post.slug}`}>{post.title}</Link></h3>
                    {post.excerpt && <p className="muted small">{post.excerpt}</p>}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </section>
      )}

      <section id="faq" className="lp-band" aria-labelledby="faq-title">
        <div className="pub-wrap lp-faq-wrap">
          <h2 id="faq-title">Questions and answers</h2>
          <div className="pub-faq">
            {FAQ.map((f) => (
              <details key={f.q}>
                <summary>{f.q}</summary>
                <div className="pub-faq-a">{f.a}</div>
              </details>
            ))}
          </div>
        </div>
      </section>

      {!isAuthenticated && (
        <section className="lp-closing" aria-labelledby="cta-title">
          <HeroCarousel still />
          <div className="pub-wrap lp-closing-row">
            <h2 id="cta-title">Have an NIT open? Check it before you pay the tender fee.</h2>
            <Link to="/try" className="btn btn-lg lp-btn-cta">Read a tender free</Link>
          </div>
        </section>
      )}
    </PublicLayout>
  );
}
