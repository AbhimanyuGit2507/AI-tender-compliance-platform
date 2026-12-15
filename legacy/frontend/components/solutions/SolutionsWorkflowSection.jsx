import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  ArrowRight,
  Award,
  Briefcase,
  Building2,
  CheckCircle2,
  FileCheck2,
  FileSpreadsheet,
  FileText,
  Landmark,
  MessageSquareText,
  ShieldCheck,
  UploadCloud,
} from 'lucide-react';
import { useTheme } from '../../context/ThemeContext';
import { GlassBadge } from '../common/GlassBadge';

export const REQUIRED_COMPANY_DOC_CATEGORIES = [
  {
    id: 'registration',
    title: 'Registration & Identity',
    icon: Building2,
    accent: '#00A9F3',
    items: [
      'Company Incorporation Certificate',
      'PAN Card',
      'GST Registration Certificate',
      'MSME / Udyam Registration Certificate',
      'Company Letterhead, where required for annexures, declarations, affidavits, or other tender documents',
    ],
  },
  {
    id: 'financial',
    title: 'Financial Documents',
    icon: Landmark,
    accent: '#56B405',
    items: [
      'Income Tax Returns (Last 3 Years)',
      'Audited Balance Sheets',
      'Turnover Certificate',
      'Bank Statements',
    ],
  },
  {
    id: 'experience',
    title: 'Work Experience',
    icon: Briefcase,
    accent: '#EC4F01',
    items: [
      'Purchase Orders / Work Orders',
      'Client Completion Certificates',
      'Reference Letters',
    ],
  },
  {
    id: 'certifications',
    title: 'Certifications & Licenses',
    icon: Award,
    accent: '#013D8D',
    items: [
      'ISO Certifications',
      'Industry Licenses',
      'Quality Certificates',
    ],
  },
];

export const SOLUTIONS_STEPS = [
  {
    number: '01',
    shortLabel: 'Upload',
    title: '1. Upload Your Tender Documents',
    icon: UploadCloud,
    accent: '#EC4F01',
    badge: 'Individual · MSME · Pvt Ltd',
    paragraphs: [
      'Participating in government tenders can involve reviewing large volumes of documents, requirements, forms, declarations, and supporting documents.',
      'Whether you are an individual, MSME, or private limited company participating in government tenders, simply upload your tender documents to BidBharo.',
      'Our AI-powered tender documentation system analyzes your uploaded tender documents and helps prepare the required tender submission documentation based on the tender requirements.',
    ],
  },
  {
    number: '02',
    shortLabel: 'Analyze',
    title: '2. Tender Summary',
    icon: FileSpreadsheet,
    accent: '#00A9F3',
    badge: 'Shown Before Eligibility',
    paragraphs: [
      'Once you upload your tender documents, BidBharo AI analyzes the tender and provides a clear and structured Tender Summary.',
      'The summary helps you quickly understand the key requirements of the tender, including important information and submission requirements, without having to manually review the entire tender document.',
    ],
  },
  {
    number: '03',
    shortLabel: 'Check',
    title: '3. Eligibility Check',
    icon: ShieldCheck,
    accent: '#56B405',
    badge: 'Preliminary AI Assessment',
    paragraphs: [
      'After generating the Tender Summary, BidBharo AI performs a preliminary eligibility assessment based on the requirements identified in the tender documents and the information provided by you.',
      'Before performing the eligibility assessment, you will need to provide your company information and upload the required supporting documents.',
      'Based on the tender requirements and the documents you provide, BidBharo AI helps identify whether your company appears to meet the specified eligibility criteria and highlights any missing or potentially required documents.',
    ],
    hasRequiredDocs: true,
    note: 'Note: The eligibility assessment provided by BidBharo is an AI-assisted preliminary assessment. Final eligibility and acceptance are subject to the requirements and decision of the respective tendering authority.',
  },
  {
    number: '04',
    shortLabel: 'Clarify',
    title: '4. Tender AI Chatbot',
    icon: MessageSquareText,
    accent: '#013D8D',
    badge: 'Interactive Document Q&A',
    paragraphs: [
      'Have questions about the tender or its requirements?',
      'Before preparing your final submission documents, use the BidBharo Tender AI Chatbot to interact with your tender documents and get AI-assisted answers and guidance.',
      'You can use the chatbot to better understand tender requirements, clarify document requirements, and identify important points that may need your attention before submission.',
    ],
  },
  {
    number: '05',
    shortLabel: 'Prepare',
    title: '5. Final Tender Documents',
    icon: FileCheck2,
    accent: '#EC4F01',
    badge: 'Review & Download',
    paragraphs: [
      'Once the tender requirements have been analyzed and the required information and supporting documents have been provided, BidBharo AI helps prepare the required tender submission documents.',
      'Review your prepared documents, make any necessary changes, and download your tender-ready documentation package through BidBharo.',
    ],
  },
];

export function SolutionsWorkflowSection({ id = 'solutions' }) {
  const navigate = useNavigate();
  const { resolvedTheme } = useTheme();
  const isLight = resolvedTheme === 'light';
  const [activeStep, setActiveStep] = useState(0);

  const cardSurface = {
    background: isLight ? 'rgba(255, 255, 255, 0.92)' : 'rgba(13, 21, 38, 0.78)',
    border: isLight ? '1px solid rgba(1, 37, 92, 0.10)' : '1px solid rgba(255, 255, 255, 0.09)',
    borderRadius: 18,
    boxShadow: isLight
      ? '0 10px 30px rgba(1, 37, 92, 0.06)'
      : '0 14px 36px rgba(0, 0, 0, 0.35)',
  };

  return (
    <section
      id={id}
      style={{
        maxWidth: 1180,
        margin: '0 auto',
        padding: '84px 24px',
      }}
    >
      {/* Header */}
      <div style={{ textAlign: 'center', marginBottom: 44 }}>
        <GlassBadge variant="accent">END-TO-END BIDBHARO SOLUTIONS</GlassBadge>
        <h2
          style={{
            fontSize: 'clamp(28px, 4vw, 42px)',
            fontWeight: 800,
            margin: '14px 0 12px',
            fontFamily: 'var(--font-display)',
            letterSpacing: '-0.03em',
          }}
        >
          From Tender Upload to Submission
        </h2>
        <p
          style={{
            fontSize: 15.5,
            color: 'var(--text-secondary)',
            maxWidth: 680,
            margin: '0 auto',
            lineHeight: 1.65,
          }}
        >
          BidBharo guides individuals, MSMEs, and private limited companies through five structured stages — from raw tender upload to submission-ready bid packages.
        </p>
      </div>

      {/* Interactive 5-Step Journey Bar */}
      <div
        role="tablist"
        aria-label="BidBharo 5-step tender workflow"
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(175px, 1fr))',
          gap: 12,
          marginBottom: 28,
        }}
      >
        {SOLUTIONS_STEPS.map((step, idx) => {
          const Icon = step.icon;
          const isSelected = activeStep === idx;
          return (
            <button
              key={step.number}
              type="button"
              role="tab"
              aria-selected={isSelected}
              onClick={() => setActiveStep(idx)}
              style={{
                textAlign: 'left',
                padding: '14px 16px',
                borderRadius: 14,
                cursor: 'pointer',
                border: isSelected
                  ? `1.5px solid ${step.accent}`
                  : isLight
                  ? '1px solid rgba(1, 37, 92, 0.12)'
                  : '1px solid rgba(255, 255, 255, 0.10)',
                background: isSelected
                  ? isLight
                    ? 'rgba(1, 61, 141, 0.06)'
                    : 'rgba(0, 169, 243, 0.10)'
                  : isLight
                  ? 'rgba(255, 255, 255, 0.78)'
                  : 'rgba(15, 23, 42, 0.55)',
                transition: 'all 150ms ease',
                display: 'flex',
                alignItems: 'center',
                gap: 12,
              }}
            >
              <div
                style={{
                  width: 36,
                  height: 36,
                  borderRadius: 10,
                  background: isSelected ? step.accent : 'rgba(148, 163, 184, 0.16)',
                  color: isSelected ? '#ffffff' : 'var(--text-primary)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  flexShrink: 0,
                  fontFamily: 'var(--font-mono)',
                  fontWeight: 700,
                  fontSize: 13,
                }}
              >
                <Icon size={17} />
              </div>
              <div style={{ minWidth: 0 }}>
                <div
                  style={{
                    fontSize: 11,
                    fontWeight: 700,
                    fontFamily: 'var(--font-mono)',
                    color: step.accent,
                  }}
                >
                  STEP {step.number}
                </div>
                <div
                  style={{
                    fontSize: 13,
                    fontWeight: 700,
                    color: 'var(--text-primary)',
                    whiteSpace: 'nowrap',
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                  }}
                >
                  {step.shortLabel}
                </div>
              </div>
            </button>
          );
        })}
      </div>

      {/* Full 5-Step Solutions Stack (all 5 steps always visible & scannable) */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 22 }}>
        {SOLUTIONS_STEPS.map((step, idx) => {
          const Icon = step.icon;
          const isHighlighted = activeStep === idx;
          return (
            <article
              key={step.number}
              onClick={() => setActiveStep(idx)}
              style={{
                ...cardSurface,
                padding: '28px 28px',
                borderColor: isHighlighted ? step.accent : cardSurface.border,
                transition: 'border-color 180ms ease, transform 180ms ease',
              }}
            >
              <div
                style={{
                  display: 'flex',
                  alignItems: 'flex-start',
                  justifyContent: 'space-between',
                  flexWrap: 'wrap',
                  gap: 14,
                  marginBottom: 14,
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
                  <div
                    style={{
                      width: 44,
                      height: 44,
                      borderRadius: 12,
                      background: isLight ? `${step.accent}18` : `${step.accent}26`,
                      color: step.accent,
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      flexShrink: 0,
                    }}
                  >
                    <Icon size={22} />
                  </div>
                  <div>
                    <h3
                      style={{
                        fontSize: 'clamp(18px, 2.2vw, 22px)',
                        fontWeight: 800,
                        margin: 0,
                        color: 'var(--text-primary)',
                        fontFamily: 'var(--font-display)',
                      }}
                    >
                      {step.title}
                    </h3>
                  </div>
                </div>

                <span
                  style={{
                    fontSize: 11.5,
                    fontWeight: 700,
                    padding: '5px 12px',
                    borderRadius: 999,
                    background: isLight ? `${step.accent}15` : `${step.accent}24`,
                    color: step.accent,
                    border: `1px solid ${step.accent}40`,
                  }}
                >
                  {step.badge}
                </span>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                {step.paragraphs.slice(0, step.hasRequiredDocs ? 2 : step.paragraphs.length).map((para, pIdx) => (
                  <p
                    key={pIdx}
                    style={{
                      margin: 0,
                      fontSize: 14.5,
                      lineHeight: 1.7,
                      color: 'var(--text-secondary)',
                    }}
                  >
                    {para}
                  </p>
                ))}
              </div>

              {/* Required Company Documents Matrix (Step 3: Eligibility Check) */}
              {step.hasRequiredDocs && (
                <div style={{ marginTop: 22 }}>
                  <div
                    style={{
                      fontSize: 14,
                      fontWeight: 800,
                      color: 'var(--text-primary)',
                      marginBottom: 14,
                      display: 'flex',
                      alignItems: 'center',
                      gap: 8,
                    }}
                  >
                    <FileText size={16} style={{ color: '#56B405' }} />
                    <span>Required Company Documents</span>
                  </div>

                  <div
                    style={{
                      display: 'grid',
                      gridTemplateColumns: 'repeat(auto-fit, minmax(230px, 1fr))',
                      gap: 14,
                      marginBottom: 18,
                    }}
                  >
                    {REQUIRED_COMPANY_DOC_CATEGORIES.map((cat) => {
                      const CatIcon = cat.icon;
                      return (
                        <div
                          key={cat.id}
                          style={{
                            padding: '16px 18px',
                            borderRadius: 14,
                            background: isLight ? '#f8fafc' : 'rgba(6, 11, 24, 0.7)',
                            border: isLight
                              ? '1px solid rgba(1, 37, 92, 0.09)'
                              : '1px solid rgba(255, 255, 255, 0.08)',
                          }}
                        >
                          <div
                            style={{
                              display: 'flex',
                              alignItems: 'center',
                              gap: 8,
                              fontWeight: 700,
                              fontSize: 13.5,
                              color: 'var(--text-primary)',
                              marginBottom: 10,
                            }}
                          >
                            <CatIcon size={16} style={{ color: cat.accent, flexShrink: 0 }} />
                            <span>{cat.title}</span>
                          </div>
                          <ul
                            style={{
                              listStyle: 'none',
                              margin: 0,
                              padding: 0,
                              display: 'flex',
                              flexDirection: 'column',
                              gap: 7,
                            }}
                          >
                            {cat.items.map((doc) => (
                              <li
                                key={doc}
                                style={{
                                  display: 'flex',
                                  alignItems: 'flex-start',
                                  gap: 7,
                                  fontSize: 12.5,
                                  lineHeight: 1.5,
                                  color: 'var(--text-secondary)',
                                }}
                              >
                                <CheckCircle2
                                  size={14}
                                  style={{ color: cat.accent, marginTop: 3, flexShrink: 0 }}
                                />
                                <span>{doc}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      );
                    })}
                  </div>

                  <p
                    style={{
                      margin: '0 0 14px',
                      fontSize: 14.5,
                      lineHeight: 1.7,
                      color: 'var(--text-secondary)',
                    }}
                  >
                    {step.paragraphs[2]}
                  </p>

                  {/* Mandatory Preliminary Eligibility Assessment Note */}
                  <div
                    role="note"
                    style={{
                      padding: '14px 16px',
                      borderRadius: 12,
                      background: isLight ? 'rgba(236, 79, 1, 0.07)' : 'rgba(236, 79, 1, 0.12)',
                      border: isLight
                        ? '1px solid rgba(236, 79, 1, 0.28)'
                        : '1px solid rgba(236, 79, 1, 0.35)',
                      display: 'flex',
                      alignItems: 'flex-start',
                      gap: 10,
                      fontSize: 13,
                      lineHeight: 1.6,
                      color: 'var(--text-primary)',
                    }}
                  >
                    <AlertCircle size={17} style={{ color: '#EC4F01', marginTop: 2, flexShrink: 0 }} />
                    <span>{step.note}</span>
                  </div>
                </div>
              )}
            </article>
          );
        })}
      </div>

      {/* Closing Tagline Banner */}
      <div
        style={{
          ...cardSurface,
          marginTop: 28,
          padding: '28px 28px',
          textAlign: 'center',
          background: isLight
            ? 'linear-gradient(135deg, rgba(1, 61, 141, 0.06), rgba(236, 79, 1, 0.06))'
            : 'linear-gradient(135deg, rgba(1, 61, 141, 0.25), rgba(236, 79, 1, 0.14))',
        }}
      >
        <div
          style={{
            fontSize: 'clamp(18px, 2.6vw, 24px)',
            fontWeight: 800,
            color: 'var(--text-primary)',
            fontFamily: 'var(--font-display)',
            marginBottom: 8,
          }}
        >
          From Tender Upload to Submission — BidBharo Helps You Prepare.
        </div>
        <div
          style={{
            fontSize: 14.5,
            fontWeight: 700,
            letterSpacing: '0.04em',
            color: 'var(--accent-cta)',
            marginBottom: 20,
          }}
        >
          Upload. Analyze. Check. Prepare. Review. Submit.
        </div>
        <div style={{ display: 'flex', justifyContent: 'center', gap: 12, flexWrap: 'wrap' }}>
          <button
            type="button"
            onClick={() => navigate('/try')}
            style={{
              padding: '12px 24px',
              fontSize: 14,
              fontWeight: 700,
              background: 'var(--accent-cta)',
              color: '#ffffff',
              border: 'none',
              borderRadius: 10,
              cursor: 'pointer',
              display: 'inline-flex',
              alignItems: 'center',
              gap: 8,
              boxShadow: '0 6px 20px rgba(236, 79, 1, 0.35)',
            }}
          >
            <span>Upload Tender Free Now</span>
            <ArrowRight size={15} />
          </button>
          <button
            type="button"
            onClick={() => navigate('/signup')}
            className="btn btn-secondary"
            style={{ padding: '12px 22px', fontSize: 14 }}
          >
            <span>Set Up Company Profile</span>
          </button>
        </div>
      </div>
    </section>
  );
}
