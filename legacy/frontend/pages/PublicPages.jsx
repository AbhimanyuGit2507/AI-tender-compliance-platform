import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowRight,
  BookOpen,
  Calendar,
  CheckCircle2,
  Clock,
  FileText,
  Lock,
  Mail,
  MapPin,
  MessageSquare,
  PhoneCall,
  Send,
  ShieldCheck,
} from 'lucide-react';
import { PublicFooter, PublicHeader } from '../components/layout/PublicSiteChrome';
import { SolutionsWorkflowSection } from '../components/solutions/SolutionsWorkflowSection';
import { useTheme } from '../context/ThemeContext';
import { GlassBadge } from '../components/common/GlassBadge';

function PublicPageShell({ children }) {
  const { resolvedTheme } = useTheme();
  const isLight = resolvedTheme === 'light';

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: 'instant' });
  }, []);

  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        flexDirection: 'column',
        background: isLight ? '#eef3fa' : 'var(--bg-canvas)',
        color: 'var(--text-primary)',
      }}
    >
      <PublicHeader />
      <main style={{ flex: 1 }}>{children}</main>
      <PublicFooter />
    </div>
  );
}

export function SolutionsPage() {
  return (
    <PublicPageShell>
      <SolutionsWorkflowSection id="solutions-page" />
    </PublicPageShell>
  );
}

const BLOG_POSTS = [
  {
    id: 'tender-summary-before-eligibility',
    category: 'Tender Strategy',
    readTime: '4 min read',
    date: 'Updated 2026',
    title: 'Why Reviewing a Structured Tender Summary First Saves Hours Before Checking Eligibility',
    excerpt:
      'Before verifying financial turnover or past work orders, contractors need exact visibility into contract value, EMD, tender fee, deadline, and scope of work.',
    body: [
      'Government tender NIT packages often run 150 to 400+ pages across technical specifications, special conditions of contract (SCC), and annexures. Reading everything manually wastes valuable pre-bid preparation time.',
      'With BidBharo, uploading your tender document first generates a clear Tender Summary covering tender title, scope of work, estimated contract value, submission deadline, EMD value, and tender document fees.',
      'Once you confirm the commercial viability in the Tender Summary, you can proceed to the preliminary Eligibility Check and avoid spending time or credits on tenders outside your bid capacity.',
    ],
  },
  {
    id: 'required-company-documents-checklist',
    category: 'Compliance Vault',
    readTime: '5 min read',
    date: 'Updated 2026',
    title: 'Complete Checklist of Company Documents for Government Tender Eligibility in India',
    excerpt:
      'From Incorporation Certificate, PAN, GST, and MSME/Udyam to 3-year ITRs, Audited Balance Sheets, Completion Certificates, and Company Letterhead.',
    body: [
      'Most disqualifications happen due to missing or mismatched supporting documents rather than lack of capability. Keeping your Company Profile updated across all four categories streamlines every bid.',
      '1. Registration & Identity: Company Incorporation Certificate, PAN Card, GST Registration Certificate, MSME / Udyam Registration Certificate, and your Company Letterhead for annexures, declarations, and affidavits.',
      '2. Financial Documents: Income Tax Returns (Last 3 Years), Audited Balance Sheets, Turnover Certificate, and Bank Statements.',
      '3. Work Experience & Certifications: Purchase Orders / Work Orders, Client Completion Certificates, Reference Letters, ISO Certifications, Industry Licenses, and Quality Certificates.',
    ],
  },
  {
    id: 'ai-chatbot-pre-bid-clarification',
    category: 'AI Workflow',
    readTime: '3 min read',
    date: 'Updated 2026',
    title: 'Using Tender AI Chatbot to Spot Disqualifiers & Clarify Document Requirements',
    excerpt:
      'Ask direct questions against your uploaded tender documents before preparing final declarations, affidavits, and submission packages.',
    body: [
      'Even experienced estimators occasionally miss a hidden clause buried in Special Conditions or Corrigenda — such as a specific OEM authorization format, non-blacklisting declaration wording, or stamp paper requirement.',
      'Before generating your final submission documents, the BidBharo Tender AI Chatbot lets you query the exact tender text, clarify required annexures, and flag points that need attention prior to submission.',
    ],
  },
];

export function BlogPage() {
  const { resolvedTheme } = useTheme();
  const isLight = resolvedTheme === 'light';
  const [expandedId, setExpandedId] = useState(BLOG_POSTS[0].id);

  return (
    <PublicPageShell>
      <section style={{ maxWidth: 1080, margin: '0 auto', padding: '72px 24px' }}>
        <div style={{ textAlign: 'center', marginBottom: 48 }}>
          <GlassBadge variant="accent">BIDBHARO PROCUREMENT BLOG</GlassBadge>
          <h1
            style={{
              fontSize: 'clamp(30px, 4vw, 44px)',
              fontWeight: 800,
              margin: '14px 0 12px',
              fontFamily: 'var(--font-display)',
              letterSpacing: '-0.03em',
            }}
          >
            Tender Intelligence &amp; Bid Guides
          </h1>
          <p style={{ fontSize: 15.5, color: 'var(--text-secondary)', maxWidth: 640, margin: '0 auto', lineHeight: 1.65 }}>
            Practical guides for individuals, MSMEs, and private limited companies preparing compliant government tender submissions.
          </p>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 22 }}>
          {BLOG_POSTS.map((post) => {
            const isOpen = expandedId === post.id;
            return (
              <article
                key={post.id}
                style={{
                  background: isLight ? '#ffffff' : 'rgba(13, 21, 38, 0.78)',
                  border: isLight ? '1px solid rgba(1, 37, 92, 0.10)' : '1px solid rgba(255, 255, 255, 0.09)',
                  borderRadius: 18,
                  padding: '28px',
                  boxShadow: isLight ? '0 8px 26px rgba(1, 37, 92, 0.05)' : '0 12px 30px rgba(0, 0, 0, 0.3)',
                }}
              >
                <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 12, marginBottom: 12, fontSize: 12, color: 'var(--text-muted)' }}>
                  <span
                    style={{
                      padding: '4px 10px',
                      borderRadius: 999,
                      background: 'rgba(236, 79, 1, 0.12)',
                      color: '#EC4F01',
                      fontWeight: 700,
                    }}
                  >
                    {post.category}
                  </span>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                    <Calendar size={13} /> {post.date}
                  </span>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                    <Clock size={13} /> {post.readTime}
                  </span>
                </div>

                <h2 style={{ fontSize: 22, fontWeight: 800, margin: '0 0 10px', fontFamily: 'var(--font-display)' }}>
                  {post.title}
                </h2>
                <p style={{ fontSize: 14.5, color: 'var(--text-secondary)', lineHeight: 1.65, margin: '0 0 16px' }}>
                  {post.excerpt}
                </p>

                {isOpen && (
                  <div
                    style={{
                      paddingTop: 16,
                      marginTop: 16,
                      borderTop: '1px solid var(--border-subtle)',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 12,
                    }}
                  >
                    {post.body.map((p, idx) => (
                      <p key={idx} style={{ margin: 0, fontSize: 14.5, lineHeight: 1.7, color: 'var(--text-secondary)' }}>
                        {p}
                      </p>
                    ))}
                  </div>
                )}

                <div style={{ marginTop: 18, display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 12 }}>
                  <button
                    type="button"
                    onClick={() => setExpandedId(isOpen ? null : post.id)}
                    className="btn btn-secondary"
                    style={{ fontSize: 13, padding: '8px 16px' }}
                  >
                    <BookOpen size={14} />
                    <span>{isOpen ? 'Collapse Article' : 'Read Full Guide'}</span>
                  </button>
                  <Link
                    to="/solutions"
                    style={{ fontSize: 13, fontWeight: 700, color: 'var(--accent-cta)', textDecoration: 'none', display: 'inline-flex', alignItems: 'center', gap: 5 }}
                  >
                    <span>Explore 5-Step Solutions</span>
                    <ArrowRight size={14} />
                  </Link>
                </div>
              </article>
            );
          })}
        </div>
      </section>
    </PublicPageShell>
  );
}

export function ContactPage() {
  const { resolvedTheme } = useTheme();
  const isLight = resolvedTheme === 'light';
  const [form, setForm] = useState({ name: '', email: '', organization: '', message: '' });
  const [submitted, setSubmitted] = useState(false);

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!form.name.trim() || !form.email.trim() || !form.message.trim()) return;
    setSubmitted(true);
  };

  const fieldStyle = {
    width: '100%',
    padding: '11px 14px',
    borderRadius: 10,
    border: isLight ? '1px solid rgba(1, 37, 92, 0.16)' : '1px solid rgba(255, 255, 255, 0.14)',
    background: isLight ? '#f8fafc' : 'rgba(6, 11, 24, 0.85)',
    color: 'var(--text-primary)',
    fontSize: 14,
    outline: 'none',
    boxSizing: 'border-box',
  };

  return (
    <PublicPageShell>
      <section style={{ maxWidth: 1040, margin: '0 auto', padding: '72px 24px' }}>
        <div style={{ textAlign: 'center', marginBottom: 48 }}>
          <GlassBadge variant="accent">CONTACT BIDBHARO</GlassBadge>
          <h1
            style={{
              fontSize: 'clamp(30px, 4vw, 44px)',
              fontWeight: 800,
              margin: '14px 0 12px',
              fontFamily: 'var(--font-display)',
              letterSpacing: '-0.03em',
            }}
          >
            Contact Us
          </h1>
          <p style={{ fontSize: 15.5, color: 'var(--text-secondary)', maxWidth: 600, margin: '0 auto', lineHeight: 1.65 }}>
            Questions about tender documentation, enterprise onboarding, Company Vault setup, or billing? Reach our team directly.
          </p>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(290px, 1fr))', gap: 24 }}>
          {/* Contact Details */}
          <div
            style={{
              background: isLight ? '#ffffff' : 'rgba(13, 21, 38, 0.78)',
              border: isLight ? '1px solid rgba(1, 37, 92, 0.10)' : '1px solid rgba(255, 255, 255, 0.09)',
              borderRadius: 18,
              padding: 28,
              display: 'flex',
              flexDirection: 'column',
              gap: 20,
            }}
          >
            <h2 style={{ fontSize: 20, fontWeight: 800, margin: 0, fontFamily: 'var(--font-display)' }}>
              Support &amp; Enterprise Desk
            </h2>

            <div style={{ display: 'flex', gap: 12, alignItems: 'flex-start' }}>
              <Mail size={18} style={{ color: '#EC4F01', marginTop: 2, flexShrink: 0 }} />
              <div>
                <div style={{ fontWeight: 700, fontSize: 14 }}>Email Support</div>
                <div style={{ fontSize: 13.5, color: 'var(--text-secondary)' }}>support@bidbharo.in</div>
              </div>
            </div>

            <div style={{ display: 'flex', gap: 12, alignItems: 'flex-start' }}>
              <PhoneCall size={18} style={{ color: '#00A9F3', marginTop: 2, flexShrink: 0 }} />
              <div>
                <div style={{ fontWeight: 700, fontSize: 14 }}>Support Hours</div>
                <div style={{ fontSize: 13.5, color: 'var(--text-secondary)' }}>Mon – Sat, 9:30 AM – 7:00 PM IST</div>
              </div>
            </div>

            <div style={{ display: 'flex', gap: 12, alignItems: 'flex-start' }}>
              <MapPin size={18} style={{ color: '#56B405', marginTop: 2, flexShrink: 0 }} />
              <div>
                <div style={{ fontWeight: 700, fontSize: 14 }}>Coverage</div>
                <div style={{ fontSize: 13.5, color: 'var(--text-secondary)' }}>
                  CPPP, GeM, CPWD, NHAI, Railways &amp; State Public Procurement Portals across India
                </div>
              </div>
            </div>

            <div
              style={{
                marginTop: 'auto',
                padding: 16,
                borderRadius: 12,
                background: isLight ? '#f8fafc' : 'rgba(6, 11, 24, 0.65)',
                border: '1px solid var(--border-subtle)',
                fontSize: 13,
                color: 'var(--text-secondary)',
                lineHeight: 1.6,
              }}
            >
              Looking for quick answers on tender upload, credits, or eligibility checks? Visit our{' '}
              <Link to="/#faqs" style={{ color: 'var(--accent-cta)', fontWeight: 700, textDecoration: 'none' }}>
                FAQ section
              </Link>
              .
            </div>
          </div>

          {/* Contact Form */}
          <div
            style={{
              background: isLight ? '#ffffff' : 'rgba(13, 21, 38, 0.78)',
              border: isLight ? '1px solid rgba(1, 37, 92, 0.10)' : '1px solid rgba(255, 255, 255, 0.09)',
              borderRadius: 18,
              padding: 28,
            }}
          >
            {submitted ? (
              <div style={{ textAlign: 'center', padding: '28px 12px' }}>
                <CheckCircle2 size={42} style={{ color: '#56B405', marginBottom: 12 }} />
                <h3 style={{ fontSize: 20, fontWeight: 800, margin: '0 0 8px' }}>Inquiry Received</h3>
                <p style={{ fontSize: 14, color: 'var(--text-secondary)', lineHeight: 1.6, marginBottom: 20 }}>
                  Thank you, {form.name}. Our BidBharo team will respond to <strong>{form.email}</strong> shortly.
                </p>
                <button
                  type="button"
                  onClick={() => {
                    setSubmitted(false);
                    setForm({ name: '', email: '', organization: '', message: '' });
                  }}
                  className="btn btn-secondary"
                >
                  Send Another Message
                </button>
              </div>
            ) : (
              <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                <h2 style={{ fontSize: 20, fontWeight: 800, margin: '0 0 4px', fontFamily: 'var(--font-display)' }}>
                  Send Us a Message
                </h2>
                <div>
                  <label htmlFor="contact-name" style={{ display: 'block', fontSize: 12.5, fontWeight: 700, marginBottom: 6 }}>
                    Full Name *
                  </label>
                  <input
                    id="contact-name"
                    type="text"
                    required
                    value={form.name}
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                    placeholder="e.g. Rajesh Sharma"
                    style={fieldStyle}
                  />
                </div>
                <div>
                  <label htmlFor="contact-email" style={{ display: 'block', fontSize: 12.5, fontWeight: 700, marginBottom: 6 }}>
                    Work Email *
                  </label>
                  <input
                    id="contact-email"
                    type="email"
                    required
                    value={form.email}
                    onChange={(e) => setForm({ ...form, email: e.target.value })}
                    placeholder="you@company.com"
                    style={fieldStyle}
                  />
                </div>
                <div>
                  <label htmlFor="contact-org" style={{ display: 'block', fontSize: 12.5, fontWeight: 700, marginBottom: 6 }}>
                    Company / MSME / Individual Name
                  </label>
                  <input
                    id="contact-org"
                    type="text"
                    value={form.organization}
                    onChange={(e) => setForm({ ...form, organization: e.target.value })}
                    placeholder="Optional"
                    style={fieldStyle}
                  />
                </div>
                <div>
                  <label htmlFor="contact-msg" style={{ display: 'block', fontSize: 12.5, fontWeight: 700, marginBottom: 6 }}>
                    How can we help? *
                  </label>
                  <textarea
                    id="contact-msg"
                    rows={4}
                    required
                    value={form.message}
                    onChange={(e) => setForm({ ...form, message: e.target.value })}
                    placeholder="Tell us about your tender volume or support question..."
                    style={{ ...fieldStyle, resize: 'vertical' }}
                  />
                </div>
                <button
                  type="submit"
                  style={{
                    padding: '12px 20px',
                    borderRadius: 10,
                    background: 'var(--accent-cta)',
                    color: '#ffffff',
                    border: 'none',
                    fontWeight: 700,
                    fontSize: 14,
                    cursor: 'pointer',
                    display: 'inline-flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: 8,
                  }}
                >
                  <Send size={15} />
                  <span>Submit Message</span>
                </button>
              </form>
            )}
          </div>
        </div>
      </section>
    </PublicPageShell>
  );
}

function LegalDocumentPage({ badge, title, updated, icon: Icon, sections }) {
  const { resolvedTheme } = useTheme();
  const isLight = resolvedTheme === 'light';

  return (
    <PublicPageShell>
      <section style={{ maxWidth: 880, margin: '0 auto', padding: '72px 24px' }}>
        <div style={{ marginBottom: 32 }}>
          <GlassBadge variant="accent">{badge}</GlassBadge>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginTop: 14 }}>
            <Icon size={28} style={{ color: 'var(--accent-cta)' }} />
            <h1
              style={{
                fontSize: 'clamp(28px, 4vw, 40px)',
                fontWeight: 800,
                margin: 0,
                fontFamily: 'var(--font-display)',
                letterSpacing: '-0.03em',
              }}
            >
              {title}
            </h1>
          </div>
          <p style={{ fontSize: 13, color: 'var(--text-muted)', marginTop: 8 }}>{updated}</p>
        </div>

        <div
          style={{
            background: isLight ? '#ffffff' : 'rgba(13, 21, 38, 0.78)',
            border: isLight ? '1px solid rgba(1, 37, 92, 0.10)' : '1px solid rgba(255, 255, 255, 0.09)',
            borderRadius: 18,
            padding: '32px',
            display: 'flex',
            flexDirection: 'column',
            gap: 24,
          }}
        >
          {sections.map((sec) => (
            <div key={sec.heading}>
              <h2 style={{ fontSize: 18, fontWeight: 800, margin: '0 0 8px', color: 'var(--text-primary)' }}>
                {sec.heading}
              </h2>
              <p style={{ margin: 0, fontSize: 14.5, lineHeight: 1.75, color: 'var(--text-secondary)' }}>
                {sec.body}
              </p>
            </div>
          ))}
        </div>
      </section>
    </PublicPageShell>
  );
}

export function PrivacyPolicyPage() {
  return (
    <LegalDocumentPage
      badge="DATA SECURITY & PRIVACY"
      title="Privacy Policy"
      updated="Effective Date: 2026"
      icon={Lock}
      sections={[
        {
          heading: '1. Information You Provide',
          body: 'BidBharo collects account registration details, tender documents you upload, and company profile documents you choose to store in your Company Vault — including Registration & Identity documents, Financial Documents, Work Experience records, Certifications & Licenses, and Company Letterhead assets.',
        },
        {
          heading: '2. Confidentiality & Tenant Isolation',
          body: 'All uploaded tender PDFs, company certificates, financial statements, and generated bid packages are isolated to your organization workspace. Your private documents are never sold, published, or shared with competing bidders.',
        },
        {
          heading: '3. How Your Data Is Used',
          body: 'Uploaded files and company information are processed solely to generate structured Tender Summaries, perform AI-assisted preliminary eligibility assessments, power the Tender AI Chatbot for your workspace, and compile your requested submission documentation.',
        },
        {
          heading: '4. Payments & Billing',
          body: 'Credit purchases and plan payments are processed through PCI-compliant payment gateway partners (such as Razorpay). BidBharo does not store raw card numbers or UPI PINs on its servers.',
        },
        {
          heading: '5. Contact & Data Requests',
          body: 'For account deletion, data export, or privacy questions, contact us at support@bidbharo.in or via the Contact Us page.',
        },
      ]}
    />
  );
}

export function TermsPage() {
  return (
    <LegalDocumentPage
      badge="PLATFORM TERMS"
      title="Terms and Conditions"
      updated="Effective Date: 2026"
      icon={ShieldCheck}
      sections={[
        {
          heading: '1. Scope of Service',
          body: 'BidBharo provides AI-assisted tender document analysis, structured Tender Summaries, preliminary eligibility assessments, an interactive Tender AI Chatbot, and tender documentation preparation tools for individuals, MSMEs, and companies.',
        },
        {
          heading: '2. Preliminary Eligibility Disclaimer',
          body: 'The eligibility assessment provided by BidBharo is an AI-assisted preliminary assessment based on the uploaded tender documents and the information and supporting documents provided by you. Final eligibility and acceptance are strictly subject to the requirements and decision of the respective tendering authority.',
        },
        {
          heading: '3. User Review Before Final Submission',
          body: 'You are solely responsible for reviewing all prepared tender documents, declarations, annexures, financial figures, and company letterhead outputs, making any necessary edits, and verifying accuracy prior to submitting bids on any government or private procurement portal.',
        },
        {
          heading: '4. Credits & Acceptable Use',
          body: 'Account credits are consumed according to published feature pricing. You agree to upload only authentic company records and lawful tender documents that you are authorized to process.',
        },
        {
          heading: '5. Support & Governing Contact',
          body: 'For billing queries, technical support, or legal notices, please reach out through our Contact Us page or email support@bidbharo.in.',
        },
      ]}
    />
  );
}
