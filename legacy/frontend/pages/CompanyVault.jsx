import React, { useState, useEffect, useRef } from 'react';
import {
  Building2,
  ShieldCheck,
  Award,
  FileText,
  Upload,
  CheckCircle2,
  Plus,
  Trash2,
  Save,
  Sparkles,
  ChevronDown,
  ChevronUp,
  Image as ImageIcon,
  Type,
  X,
  AlertCircle,
  Loader2,
  FolderOpen,
} from 'lucide-react';
import api from '../services/api';
import { useBidKaroStore } from '../context/BidKaroStoreContext';

const DEFAULT_CHECKLIST = [
  {
    category: 'registration',
    title: 'Registration & Identity',
    items: [
      { doc_type: 'incorporation_certificate', label: 'Company Incorporation Certificate', description: 'Certificate of Incorporation from MCA / Registrar' },
      { doc_type: 'pan_card', label: 'PAN Card', description: 'Company Permanent Account Number issued by Income Tax Dept.' },
      { doc_type: 'gst_certificate', label: 'GST Registration Certificate', description: 'GSTIN registration certificate & active filing status' },
      { doc_type: 'msme_udyam', label: 'MSME / Udyam Registration Certificate', description: 'If registered as Micro/Small enterprise for EMD exemption' },
      { doc_type: 'company_letterhead', label: 'Company Letterhead', description: 'Required for annexures, declarations, affidavits & tender documents (also configurable in Letterhead Studio)' },
    ],
  },
  {
    category: 'financial',
    title: 'Financial Documents',
    items: [
      { doc_type: 'itr_3_years', label: 'Income Tax Returns (Last 3 Years)', description: 'ITR acknowledgements & computations for last 3 assessment years' },
      { doc_type: 'audited_balance_sheets', label: 'Audited Balance Sheets', description: 'Audited P&L and Balance Sheets for last 3 financial years' },
      { doc_type: 'ca_turnover_certificate', label: 'Turnover Certificate', description: 'Annual & 3-year average turnover certified with CA UDIN' },
      { doc_type: 'bank_statements', label: 'Bank Statements', description: 'Scheduled bank statements / solvency & working capital proof' },
    ],
  },
  {
    category: 'work_experience',
    title: 'Work Experience',
    items: [
      { doc_type: 'work_orders', label: 'Purchase Orders / Work Orders', description: 'Purchase orders, LoA & signed contract agreements for executed works' },
      { doc_type: 'completion_certificates', label: 'Client Completion Certificates', description: 'Client completion certificates showing executed project value' },
      { doc_type: 'reference_letters', label: 'Reference Letters', description: 'Client performance & reference letters from past projects' },
    ],
  },
  {
    category: 'certifications',
    title: 'Certifications & Licenses',
    items: [
      { doc_type: 'iso_certificate', label: 'ISO Certifications', description: 'ISO 9001, ISO 14001, OHSAS, or equivalent certifications' },
      { doc_type: 'contractor_license', label: 'Industry Licenses', description: 'CPWD / State PWD / Electrical / statutory industry registrations' },
      { doc_type: 'quality_certificates', label: 'Quality Certificates', description: 'BIS / product quality / safety & compliance certificates' },
    ],
  },
];

const CATEGORY_COLORS = {
  registration: 'var(--accent-primary)',
  financial: '#fd7702',
  work_experience: '#56b405',
  certifications: '#00a9f3',
};

export function CompanyVault() {
  const { companyVault, setCompanyVault, refreshCompanyVault } = useBidKaroStore();
  const [activeTab, setActiveTab] = useState('details'); // 'details' | 'letterhead'

  const [formData, setFormData] = useState({
    company_name: '',
    business_type: 'Civil & EPC Infrastructure Contractor',
    location: '',
    about_company: '',
    website: '',
    office_phone: '',
    office_email: '',
    office_fax: '',
    signatory_name: '',
    signatory_designation: '',
    gstin: '',
    pan: '',
    msme_reg_no: '',
    is_msme: false,
    is_startup: false,
    registration_year: '',
    turnover_3yr_avg_cr: '',
    max_turnover_a_cr: '',
    net_worth_cr: '',
    solvency_cr: '',
    active_commitments_b_cr: '',
    branch_offices: [],
    search_keywords: [],
  });

  const [keywordInput, setKeywordInput] = useState('');
  const [branchInput, setBranchInput] = useState('');
  const [savingVault, setSavingVault] = useState(false);
  const [vaultToast, setVaultToast] = useState(null);

  const [openCategories, setOpenCategories] = useState({
    registration: true,
    financial: true,
    work_experience: false,
    certifications: false,
  });

  const [uploadingDocType, setUploadingDocType] = useState(null);
  const docFileInputRef = useRef(null);
  const pendingUploadSlotRef = useRef({ category: 'registration', docType: 'incorporation_certificate' });

  const [newProject, setNewProject] = useState({ title: '', valueCr: '', year: '2025', authority: '' });
  const [addingProject, setAddingProject] = useState(false);

  const [letterhead, setLetterhead] = useState({
    enabled: true,
    apply_mode: 'all_except_stamp',
    source_type: 'custom',
    header_mode: 'text',
    header_text: '',
    header_image_data_url: null,
    footer_mode: 'text',
    footer_text: '',
    footer_image_data_url: null,
    google_doc_link: '',
  });
  const [savingLetterhead, setSavingLetterhead] = useState(false);
  const [uploadingPosition, setUploadingPosition] = useState(null);

  // Sync store vault into form inputs whenever hydrated
  useEffect(() => {
    if (!companyVault) return;
    setFormData((prev) => ({
      ...prev,
      company_name: companyVault.companyName || prev.company_name || '',
      business_type: companyVault.businessType || prev.business_type || 'Civil & EPC Infrastructure Contractor',
      location: companyVault.location || prev.location || '',
      about_company: companyVault.aboutCompany ?? prev.about_company ?? '',
      website: companyVault.website ?? prev.website ?? '',
      office_phone: companyVault.officePhone ?? prev.office_phone ?? '',
      office_email: companyVault.officeEmail ?? prev.office_email ?? '',
      office_fax: companyVault.officeFax ?? prev.office_fax ?? '',
      signatory_name: companyVault.signatoryName ?? prev.signatory_name ?? '',
      signatory_designation: companyVault.signatoryDesignation ?? prev.signatory_designation ?? '',
      gstin: companyVault.gstin ?? prev.gstin ?? '',
      pan: companyVault.pan ?? prev.pan ?? '',
      msme_reg_no: companyVault.udyamNo ?? prev.msme_reg_no ?? '',
      is_msme: Boolean(companyVault.isMsme),
      is_startup: Boolean(companyVault.isStartup),
      registration_year: companyVault.registrationYear ? String(companyVault.registrationYear) : prev.registration_year,
      turnover_3yr_avg_cr: companyVault.turnover3YrAvgCr ? String(companyVault.turnover3YrAvgCr) : prev.turnover_3yr_avg_cr,
      max_turnover_a_cr: companyVault.maxTurnoverACr ? String(companyVault.maxTurnoverACr) : prev.max_turnover_a_cr,
      net_worth_cr: companyVault.netWorthCr ? String(companyVault.netWorthCr) : prev.net_worth_cr,
      solvency_cr: companyVault.solvencyCr ? String(companyVault.solvencyCr) : prev.solvency_cr,
      active_commitments_b_cr: companyVault.existingCommitmentsBCr ? String(companyVault.existingCommitmentsBCr) : prev.active_commitments_b_cr,
      branch_offices: Array.isArray(companyVault.branchOffices) ? companyVault.branchOffices : prev.branch_offices,
      search_keywords: Array.isArray(companyVault.searchKeywords) ? companyVault.searchKeywords : prev.search_keywords,
    }));
    if (companyVault.letterhead) {
      setLetterhead((prev) => ({ ...prev, ...companyVault.letterhead }));
    }
  }, [companyVault]);

  const showToast = (msg, type = 'success') => {
    setVaultToast({ msg, type });
    setTimeout(() => setVaultToast(null), 4000);
  };

  const checklist = companyVault?.recommendedChecklist?.length
    ? companyVault.recommendedChecklist
    : DEFAULT_CHECKLIST;
  const uploadedDocs = Array.isArray(companyVault?.documents) ? companyVault.documents : [];
  const completenessPct = companyVault?.profileCompletenessPct || 0;

  // Map uploaded docs by doc_type for instant badge lookup
  const docsByType = {};
  for (const d of uploadedDocs) {
    docsByType[d.doc_type] = d;
  }

  const handleSaveVault = async (e) => {
    e?.preventDefault();
    setSavingVault(true);
    try {
      const avgTurn = parseFloat(formData.turnover_3yr_avg_cr) || 0;
      const payload = {
        company_name: formData.company_name.trim() || undefined,
        business_type: formData.business_type,
        location: formData.location.trim() || undefined,
        about_company: formData.about_company,
        website: formData.website,
        office_phone: formData.office_phone,
        office_email: formData.office_email,
        office_fax: formData.office_fax,
        signatory_name: formData.signatory_name,
        signatory_designation: formData.signatory_designation,
        gstin: formData.gstin.trim().toUpperCase(),
        pan: formData.pan.trim().toUpperCase(),
        msme_reg_no: formData.msme_reg_no.trim().toUpperCase(),
        is_msme: formData.is_msme,
        is_startup: formData.is_startup,
        registration_year: formData.registration_year ? parseInt(formData.registration_year, 10) : undefined,
        max_turnover_a: formData.max_turnover_a_cr ? parseFloat(formData.max_turnover_a_cr) * 1e7 : undefined,
        net_worth: formData.net_worth_cr ? parseFloat(formData.net_worth_cr) * 1e7 : undefined,
        solvency_inr: formData.solvency_cr ? parseFloat(formData.solvency_cr) * 1e7 : undefined,
        active_commitments_b: formData.active_commitments_b_cr ? parseFloat(formData.active_commitments_b_cr) * 1e7 : 0,
        branch_offices: formData.branch_offices,
        search_keywords: formData.search_keywords,
        turnovers:
          avgTurn > 0
            ? [
                { year: 2024, value_inr: avgTurn * 1e7, display: `FY 2023-24: ₹${avgTurn} Cr` },
                { year: 2025, value_inr: avgTurn * 1e7, display: `FY 2024-25: ₹${avgTurn} Cr` },
                { year: 2026, value_inr: avgTurn * 1e7, display: `FY 2025-26: ₹${avgTurn} Cr` },
              ]
            : undefined,
      };
      await api.updateCompanyVault(payload);
      if (refreshCompanyVault) await refreshCompanyVault();
      showToast('Company profile saved and synchronized for eligibility checks.');
    } catch (err) {
      showToast(err.message || 'Could not save company profile', 'error');
    } finally {
      setSavingVault(false);
    }
  };

  const handleAddKeyword = () => {
    const raw = keywordInput
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    if (!raw.length) return;
    setFormData((prev) => ({
      ...prev,
      search_keywords: Array.from(new Set([...(prev.search_keywords || []), ...raw])),
    }));
    setKeywordInput('');
  };

  const handleTriggerSlotUpload = (category, docType) => {
    pendingUploadSlotRef.current = { category, docType };
    if (docFileInputRef.current) {
      docFileInputRef.current.value = '';
      docFileInputRef.current.click();
    }
  };

  const handleDocFileSelected = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const { category, docType } = pendingUploadSlotRef.current;
    setUploadingDocType(docType);
    try {
      const uploaded = await api.uploadCompanyDocument(file, category, docType);
      if (refreshCompanyVault) await refreshCompanyVault();
      showToast(
        `AI analyzed "${file.name}": ${uploaded.analysis_summary || 'Extracted credentials added to Company Profile.'}`
      );
    } catch (err) {
      showToast(err.message || 'Document analysis failed', 'error');
    } finally {
      setUploadingDocType(null);
    }
  };

  const handleDeleteDoc = async (docId) => {
    try {
      await api.deleteCompanyDocument(docId);
      if (refreshCompanyVault) await refreshCompanyVault();
      showToast('Document removed from Company Vault.');
    } catch (err) {
      showToast(err.message || 'Failed to delete document', 'error');
    }
  };

  const handleAddProject = async (e) => {
    e.preventDefault();
    if (!newProject.title.trim() || !newProject.valueCr) return;
    setAddingProject(true);
    try {
      await api.addCompanyProject({
        name: newProject.title.trim(),
        client: newProject.authority.trim() || 'Government Authority',
        value_inr: parseFloat(newProject.valueCr) * 1e7,
        completion_year: parseInt(newProject.year, 10) || 2025,
      });
      if (refreshCompanyVault) await refreshCompanyVault();
      setNewProject({ title: '', valueCr: '', year: '2025', authority: '' });
      showToast('Completed project added — CPWD 3/2/1 experience score updated.');
    } catch (err) {
      showToast(err.message || 'Failed to add project', 'error');
    } finally {
      setAddingProject(false);
    }
  };

  const handleDeleteProject = async (factId) => {
    try {
      await api.deleteCompanyProject(factId);
      if (refreshCompanyVault) await refreshCompanyVault();
    } catch (err) {
      showToast(err.message || 'Could not remove project', 'error');
    }
  };

  const handleSaveLetterhead = async () => {
    setSavingLetterhead(true);
    try {
      const res = await api.updateCompanyLetterhead(letterhead);
      if (res?.letterhead) {
        setLetterhead(res.letterhead);
        setCompanyVault((prev) => ({ ...prev, letterhead: res.letterhead }));
      }
      showToast('Letterhead settings saved! Future .DOCX & PDF bid documents will use this layout.');
    } catch (err) {
      showToast(err.message || 'Failed to save letterhead config', 'error');
    } finally {
      setSavingLetterhead(false);
    }
  };

  const handleUploadLetterheadImage = async (file, position) => {
    if (!file) return;
    setUploadingPosition(position);
    try {
      const res = await api.uploadLetterheadImage(file, position);
      if (res?.letterhead) {
        setLetterhead(res.letterhead);
        setCompanyVault((prev) => ({ ...prev, letterhead: res.letterhead }));
      }
      showToast(`${position === 'header' ? 'Top Header' : 'Bottom Footer'} letterhead image uploaded.`);
    } catch (err) {
      showToast(err.message || `Failed to upload ${position} image`, 'error');
    } finally {
      setUploadingPosition(null);
    }
  };

  const availableBidCapacity = Math.max(
    0,
    2 * (parseFloat(formData.max_turnover_a_cr) || 0) * 1 - (parseFloat(formData.active_commitments_b_cr) || 0)
  ).toFixed(2);

  return (
    <div style={{ padding: '24px 28px', maxWidth: 1320, margin: '0 auto', display: 'flex', flexDirection: 'column', gap: 18 }}>
      {/* Hidden input shared by document checklist upload buttons */}
      <input
        ref={docFileInputRef}
        type="file"
        accept=".pdf,.docx,.png,.jpg,.jpeg,.webp"
        style={{ display: 'none' }}
        onChange={handleDocFileSelected}
      />

      {/* Toast Notification */}
      {vaultToast && (
        <div
          style={{
            position: 'fixed',
            bottom: 24,
            right: 24,
            zIndex: 1000,
            padding: '12px 18px',
            borderRadius: 10,
            background: vaultToast.type === 'error' ? '#7f1d1d' : '#065f46',
            color: '#fff',
            fontSize: 13,
            fontWeight: 600,
            boxShadow: '0 10px 30px rgba(0,0,0,0.28)',
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            maxWidth: 420,
          }}
        >
          {vaultToast.type === 'error' ? <AlertCircle size={16} /> : <CheckCircle2 size={16} />}
          <span>{vaultToast.msg}</span>
        </div>
      )}

      {/* Header & Completeness Strip */}
      <div
        className="glass-pod"
        style={{
          padding: '20px 24px',
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 16,
        }}
      >
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 4 }}>
            <Building2 size={22} color="var(--accent-primary)" />
            <h1 style={{ margin: 0, fontSize: 22, fontWeight: 800, color: 'var(--text-primary)' }}>
              Company Profile & Tendering Vault
            </h1>
            <span
              className={`badge-status ${completenessPct >= 75 ? 'pass' : completenessPct >= 40 ? 'warn' : 'fail'}`}
              style={{ fontSize: 11 }}
            >
              {completenessPct >= 75 ? 'Profile Complete' : `${completenessPct}% Complete`}
            </span>
          </div>
          <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>
            Upload registration, financial & experience documents for AI eligibility verification and configure your official Company Letterhead.
          </p>
        </div>

        {/* Sub-tab Switcher */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <div
            style={{
              display: 'flex',
              gap: 4,
              padding: 4,
              borderRadius: 10,
              background: 'var(--bg-surface)',
              border: '1px solid var(--border-subtle)',
            }}
          >
            <button
              onClick={() => setActiveTab('details')}
              style={{
                padding: '7px 14px',
                borderRadius: 7,
                border: 'none',
                fontSize: 12.5,
                fontWeight: activeTab === 'details' ? 750 : 600,
                cursor: 'pointer',
                background: activeTab === 'details' ? 'var(--accent-primary)' : 'transparent',
                color: activeTab === 'details' ? '#fff' : 'var(--text-secondary)',
              }}
            >
              Company Details & Docs ({uploadedDocs.length})
            </button>
            <button
              onClick={() => setActiveTab('letterhead')}
              style={{
                padding: '7px 14px',
                borderRadius: 7,
                border: 'none',
                fontSize: 12.5,
                fontWeight: activeTab === 'letterhead' ? 750 : 600,
                cursor: 'pointer',
                background: activeTab === 'letterhead' ? 'var(--accent-primary)' : 'transparent',
                color: activeTab === 'letterhead' ? '#fff' : 'var(--text-secondary)',
              }}
            >
              Letterhead Studio (Header & Footer)
            </button>
          </div>
        </div>
      </div>

      {/* TAB 1: COMPANY DETAILS + RECOMMENDED DOCUMENTS CHECKLIST */}
      {activeTab === 'details' && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(400px, 100%), 1fr))', gap: 18, alignItems: 'start' }}>
          {/* LEFT COLUMN: COMPANY DETAILS & FINANCIAL METRICS */}
          <form onSubmit={handleSaveVault} className="glass-pod" style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 16 }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <div>
                <h2 style={{ margin: 0, fontSize: 16, fontWeight: 800, color: 'var(--text-primary)' }}>
                  Edit Company Information
                </h2>
                <div style={{ fontSize: 12, color: 'var(--text-tertiary)' }}>
                  Used to auto-fill statutory Cover 1 bid forms & verify eligibility
                </div>
              </div>
              <button
                type="submit"
                disabled={savingVault}
                className="btn-agent btn-agent-primary"
                style={{ fontSize: 12, padding: '7px 14px', display: 'inline-flex', alignItems: 'center', gap: 6 }}
              >
                {savingVault ? <Loader2 size={14} className="spin" /> : <Save size={14} />}
                <span>{savingVault ? 'Saving...' : 'Save Details'}</span>
              </button>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
              <div>
                <label style={labelStyle}>Company Name</label>
                <input
                  type="text"
                  value={formData.company_name}
                  onChange={(e) => setFormData({ ...formData, company_name: e.target.value })}
                  placeholder="e.g. Apex Infra Buildcon Pvt Ltd"
                  style={inputStyle}
                />
              </div>
              <div>
                <label style={labelStyle}>Business Type</label>
                <select
                  value={formData.business_type}
                  onChange={(e) => setFormData({ ...formData, business_type: e.target.value })}
                  style={inputStyle}
                >
                  <option>Civil & EPC Infrastructure Contractor</option>
                  <option>Turnkey Highways & Bridges</option>
                  <option>MEP & Electrical Works</option>
                  <option>Supply, OEM & Trading</option>
                  <option>IT, Consultancy & Services</option>
                </select>
              </div>
            </div>

            <div>
              <label style={labelStyle}>Registered Office Address</label>
              <input
                type="text"
                value={formData.location}
                onChange={(e) => setFormData({ ...formData, location: e.target.value })}
                placeholder="Complete registered office address with City, State, PIN"
                style={inputStyle}
              />
            </div>

            {/* Branch Offices */}
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                <label style={{ ...labelStyle, marginBottom: 0 }}>Branch Offices ({formData.branch_offices.length})</label>
              </div>
              <div style={{ display: 'flex', gap: 8 }}>
                <input
                  type="text"
                  value={branchInput}
                  onChange={(e) => setBranchInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      if (branchInput.trim()) {
                        setFormData({ ...formData, branch_offices: [...formData.branch_offices, branchInput.trim()] });
                        setBranchInput('');
                      }
                    }
                  }}
                  placeholder="Branch Office address..."
                  style={{ ...inputStyle, flex: 1 }}
                />
                <button
                  type="button"
                  onClick={() => {
                    if (branchInput.trim()) {
                      setFormData({ ...formData, branch_offices: [...formData.branch_offices, branchInput.trim()] });
                      setBranchInput('');
                    }
                  }}
                  className="btn-agent btn-agent-secondary"
                  style={{ fontSize: 12, padding: '6px 12px' }}
                >
                  Add More
                </button>
              </div>
              {formData.branch_offices.length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 5, marginTop: 6 }}>
                  {formData.branch_offices.map((b, idx) => (
                    <div
                      key={idx}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        padding: '6px 10px',
                        borderRadius: 6,
                        background: 'var(--bg-surface)',
                        border: '1px solid var(--border-subtle)',
                        fontSize: 12,
                        color: 'var(--text-secondary)',
                      }}
                    >
                      <span>Branch #{idx + 1}: {b}</span>
                      <button
                        type="button"
                        onClick={() =>
                          setFormData({
                            ...formData,
                            branch_offices: formData.branch_offices.filter((_, i) => i !== idx),
                          })
                        }
                        style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-muted)' }}
                      >
                        <X size={13} />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div>
              <label style={labelStyle}>About Company</label>
              <textarea
                rows={2}
                value={formData.about_company}
                onChange={(e) => setFormData({ ...formData, about_company: e.target.value })}
                placeholder="Short profile summary, core capabilities, and key public sector clients..."
                style={{ ...inputStyle, resize: 'vertical' }}
              />
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
              <div>
                <label style={labelStyle}>Company Website</label>
                <input
                  type="text"
                  value={formData.website}
                  onChange={(e) => setFormData({ ...formData, website: e.target.value })}
                  placeholder="https://"
                  style={inputStyle}
                />
              </div>
              <div>
                <label style={labelStyle}>Office Phone Number</label>
                <input
                  type="text"
                  value={formData.office_phone}
                  onChange={(e) => setFormData({ ...formData, office_phone: e.target.value })}
                  placeholder="+91 98XXXXXXXX"
                  style={inputStyle}
                />
              </div>
              <div>
                <label style={labelStyle}>Office Email ID</label>
                <input
                  type="email"
                  value={formData.office_email}
                  onChange={(e) => setFormData({ ...formData, office_email: e.target.value })}
                  placeholder="tenders@company.in"
                  style={inputStyle}
                />
              </div>
              <div>
                <label style={labelStyle}>Office Fax</label>
                <input
                  type="text"
                  value={formData.office_fax}
                  onChange={(e) => setFormData({ ...formData, office_fax: e.target.value })}
                  placeholder="Optional"
                  style={inputStyle}
                />
              </div>
              <div>
                <label style={labelStyle}>Authorized Signatory Name</label>
                <input
                  type="text"
                  value={formData.signatory_name}
                  onChange={(e) => setFormData({ ...formData, signatory_name: e.target.value })}
                  placeholder="Full Name of Director / Partner"
                  style={inputStyle}
                />
              </div>
              <div>
                <label style={labelStyle}>Designation</label>
                <input
                  type="text"
                  value={formData.signatory_designation}
                  onChange={(e) => setFormData({ ...formData, signatory_designation: e.target.value })}
                  placeholder="Managing Director / Partner"
                  style={inputStyle}
                />
              </div>
            </div>

            {/* Statutory Registration IDs */}
            <div style={{ paddingTop: 10, borderTop: '1px solid var(--border-subtle)' }}>
              <div style={{ fontSize: 12.5, fontWeight: 750, color: 'var(--text-primary)', marginBottom: 10 }}>
                Statutory IDs & Registration
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                <div>
                  <label style={labelStyle}>GSTIN (15 Digits)</label>
                  <input
                    type="text"
                    value={formData.gstin}
                    onChange={(e) => setFormData({ ...formData, gstin: e.target.value.toUpperCase() })}
                    placeholder="07AAAAA0000A1Z5"
                    style={{ ...inputStyle, fontFamily: 'var(--font-mono)' }}
                  />
                </div>
                <div>
                  <label style={labelStyle}>Company PAN</label>
                  <input
                    type="text"
                    value={formData.pan}
                    onChange={(e) => setFormData({ ...formData, pan: e.target.value.toUpperCase() })}
                    placeholder="AAAAA0000A"
                    style={{ ...inputStyle, fontFamily: 'var(--font-mono)' }}
                  />
                </div>
                <div>
                  <label style={labelStyle}>MSME / Udyam Number</label>
                  <input
                    type="text"
                    value={formData.msme_reg_no}
                    onChange={(e) => setFormData({ ...formData, msme_reg_no: e.target.value.toUpperCase() })}
                    placeholder="UDYAM-DL-00-0000000"
                    style={{ ...inputStyle, fontFamily: 'var(--font-mono)' }}
                  />
                </div>
                <div>
                  <label style={labelStyle}>Year of Incorporation</label>
                  <input
                    type="number"
                    value={formData.registration_year}
                    onChange={(e) => setFormData({ ...formData, registration_year: e.target.value })}
                    placeholder="2014"
                    style={inputStyle}
                  />
                </div>
              </div>
              <div style={{ display: 'flex', gap: 18, marginTop: 10, fontSize: 12, color: 'var(--text-secondary)' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: 6, cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={formData.is_msme}
                    onChange={(e) => setFormData({ ...formData, is_msme: e.target.checked })}
                  />
                  <span>MSME Registered (GFR 170 Exemption)</span>
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: 6, cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={formData.is_startup}
                    onChange={(e) => setFormData({ ...formData, is_startup: e.target.checked })}
                  />
                  <span>DPIIT Recognized Startup</span>
                </label>
              </div>
            </div>

            {/* Company Tender Preferences (Search Keywords) */}
            <div style={{ paddingTop: 10, borderTop: '1px solid var(--border-subtle)' }}>
              <label style={labelStyle}>Company Tender Preferences (Search Keywords)</label>
              <div style={{ display: 'flex', gap: 8 }}>
                <input
                  type="text"
                  value={keywordInput}
                  onChange={(e) => setKeywordInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ',') {
                      e.preventDefault();
                      handleAddKeyword();
                    }
                  }}
                  placeholder="Type keywords separated by comma or press Enter..."
                  style={{ ...inputStyle, flex: 1 }}
                />
                <button
                  type="button"
                  onClick={handleAddKeyword}
                  className="btn-agent btn-agent-secondary"
                  style={{ padding: '6px 12px', fontSize: 13 }}
                >
                  <Plus size={15} />
                </button>
              </div>
              {formData.search_keywords.length > 0 && (
                <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 6, marginTop: 8 }}>
                  {formData.search_keywords.map((kw, i) => (
                    <span
                      key={i}
                      style={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: 5,
                        padding: '3px 9px',
                        borderRadius: 6,
                        fontSize: 11.5,
                        fontWeight: 600,
                        background: 'var(--bg-elevated)',
                        border: '1px solid var(--border-subtle)',
                        color: 'var(--text-primary)',
                      }}
                    >
                      {kw}
                      <button
                        type="button"
                        onClick={() =>
                          setFormData({
                            ...formData,
                            search_keywords: formData.search_keywords.filter((k) => k !== kw),
                          })
                        }
                        style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-muted)', padding: 0 }}
                      >
                        <X size={12} />
                      </button>
                    </span>
                  ))}
                  <button
                    type="button"
                    onClick={() => setFormData({ ...formData, search_keywords: [] })}
                    style={{
                      marginLeft: 'auto',
                      background: 'none',
                      border: '1px solid rgba(239, 68, 68, 0.3)',
                      color: '#ef4444',
                      borderRadius: 5,
                      padding: '2px 8px',
                      fontSize: 11,
                      cursor: 'pointer',
                    }}
                  >
                    Clear All
                  </button>
                </div>
              )}
            </div>

            {/* Financial Metrics (in Cr) */}
            <div style={{ paddingTop: 10, borderTop: '1px solid var(--border-subtle)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
                <span style={{ fontSize: 12.5, fontWeight: 750, color: 'var(--text-primary)' }}>
                  Financial Capacity Metrics (₹ Crores)
                </span>
                <span style={{ fontSize: 11.5, fontFamily: 'var(--font-mono)', color: '#10b981', fontWeight: 700 }}>
                  Assessed 1-Yr Capacity: ₹{availableBidCapacity} Cr
                </span>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                <div>
                  <label style={labelStyle}>3-Yr Avg Annual Turnover (₹ Cr)</label>
                  <input
                    type="number"
                    step="0.01"
                    value={formData.turnover_3yr_avg_cr}
                    onChange={(e) => setFormData({ ...formData, turnover_3yr_avg_cr: e.target.value })}
                    placeholder="e.g. 25.0"
                    style={inputStyle}
                  />
                </div>
                <div>
                  <label style={labelStyle}>Peak Annual Turnover A (₹ Cr)</label>
                  <input
                    type="number"
                    step="0.01"
                    value={formData.max_turnover_a_cr}
                    onChange={(e) => setFormData({ ...formData, max_turnover_a_cr: e.target.value })}
                    placeholder="e.g. 40.0"
                    style={inputStyle}
                  />
                </div>
                <div>
                  <label style={labelStyle}>Net Worth (₹ Cr)</label>
                  <input
                    type="number"
                    step="0.01"
                    value={formData.net_worth_cr}
                    onChange={(e) => setFormData({ ...formData, net_worth_cr: e.target.value })}
                    placeholder="e.g. 12.0"
                    style={inputStyle}
                  />
                </div>
                <div>
                  <label style={labelStyle}>Bank Solvency (₹ Cr)</label>
                  <input
                    type="number"
                    step="0.01"
                    value={formData.solvency_cr}
                    onChange={(e) => setFormData({ ...formData, solvency_cr: e.target.value })}
                    placeholder="e.g. 15.0"
                    style={inputStyle}
                  />
                </div>
                <div style={{ gridColumn: 'span 2' }}>
                  <label style={labelStyle}>Existing Active Commitments B (₹ Cr)</label>
                  <input
                    type="number"
                    step="0.01"
                    value={formData.active_commitments_b_cr}
                    onChange={(e) => setFormData({ ...formData, active_commitments_b_cr: e.target.value })}
                    placeholder="0"
                    style={inputStyle}
                  />
                </div>
              </div>
            </div>
          </form>

          {/* RIGHT COLUMN: RECOMMENDED DOCUMENTS CHECKLIST (AI ANALYZED) + WORK EXPERIENCE */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <div className="glass-pod" style={{ padding: 20 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 14, gap: 12 }}>
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <Sparkles size={17} color="var(--accent-primary)" />
                    <h2 style={{ margin: 0, fontSize: 16, fontWeight: 800, color: 'var(--text-primary)' }}>
                      Recommended Documents for Tendering Profile
                    </h2>
                  </div>
                  <p style={{ margin: '4px 0 0', fontSize: 12, color: 'var(--text-secondary)' }}>
                    Upload documents below. AI automatically extracts figures and verifies your eligibility across every tender.
                  </p>
                </div>
                <span
                  style={{
                    fontSize: 11,
                    fontWeight: 700,
                    padding: '4px 10px',
                    borderRadius: 99,
                    background: 'rgba(16, 185, 129, 0.12)',
                    color: '#10b981',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {uploadedDocs.length} / 14 Analyzed
                </span>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                {checklist.map((cat) => {
                  const catItems = cat.docs || cat.items || [];
                  const catTitle = cat.category_label || cat.title || cat.category;
                  const isOpen = openCategories[cat.category] !== false;
                  const catUploadedCount = catItems.filter((it) => Boolean(docsByType[it.doc_type])).length;
                  const accentColor = CATEGORY_COLORS[cat.category] || 'var(--accent-primary)';

                  return (
                    <div
                      key={cat.category}
                      style={{
                        border: '1px solid var(--border-subtle)',
                        borderRadius: 10,
                        background: 'var(--bg-surface)',
                        overflow: 'hidden',
                      }}
                    >
                      <button
                        type="button"
                        onClick={() =>
                          setOpenCategories((prev) => ({ ...prev, [cat.category]: !isOpen }))
                        }
                        style={{
                          width: '100%',
                          padding: '12px 14px',
                          background: 'var(--bg-elevated)',
                          border: 'none',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          cursor: 'pointer',
                          textAlign: 'left',
                        }}
                      >
                        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                          <div
                            style={{
                              width: 28,
                              height: 28,
                              borderRadius: 7,
                              background: `${accentColor}20`,
                              color: accentColor,
                              display: 'flex',
                              alignItems: 'center',
                              justifyContent: 'center',
                            }}
                          >
                            <FolderOpen size={15} />
                          </div>
                          <div>
                            <div style={{ fontSize: 13.5, fontWeight: 750, color: 'var(--text-primary)' }}>
                              {catTitle}
                            </div>
                            <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                              {catItems.length} document types · {catUploadedCount} uploaded
                            </div>
                          </div>
                        </div>
                        {isOpen ? (
                          <ChevronUp size={16} color="var(--text-muted)" />
                        ) : (
                          <ChevronDown size={16} color="var(--text-muted)" />
                        )}
                      </button>

                      {isOpen && (
                        <div style={{ padding: 10, display: 'flex', flexDirection: 'column', gap: 8 }}>
                          {catItems.map((item) => {
                            const existingDoc = docsByType[item.doc_type];
                            const isUploadingThis = uploadingDocType === item.doc_type;
                            const itemLabel = item.title || item.label || item.doc_type;
                            const itemDesc = item.subtitle || item.description || '';

                            return (
                              <div
                                key={item.doc_type}
                                style={{
                                  padding: '10px 12px',
                                  borderRadius: 8,
                                  border: existingDoc
                                    ? '1px solid rgba(16, 185, 129, 0.35)'
                                    : '1px solid var(--border-subtle)',
                                  background: existingDoc ? 'rgba(16, 185, 129, 0.04)' : 'var(--bg-canvas)',
                                  display: 'flex',
                                  flexDirection: 'column',
                                  gap: 6,
                                }}
                              >
                                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
                                  <div style={{ minWidth: 0 }}>
                                    <div style={{ display: 'flex', alignItems: 'center', gap: 7, flexWrap: 'wrap' }}>
                                      <FileText size={14} color={existingDoc ? '#10b981' : 'var(--text-muted)'} />
                                      <span style={{ fontSize: 12.5, fontWeight: 700, color: 'var(--text-primary)' }}>
                                        {itemLabel}
                                      </span>
                                      <span
                                        style={{
                                          fontSize: 10,
                                          fontWeight: 700,
                                          padding: '2px 7px',
                                          borderRadius: 5,
                                          background: existingDoc ? 'rgba(16, 185, 129, 0.15)' : 'rgba(245, 158, 11, 0.14)',
                                          color: existingDoc ? '#10b981' : '#f59e0b',
                                        }}
                                      >
                                        {existingDoc ? 'Analyzed ✓' : (item.priority || 'Recommended')}
                                      </span>
                                    </div>
                                    <div style={{ fontSize: 11, color: 'var(--text-tertiary)', marginTop: 2 }}>
                                      {itemDesc}
                                    </div>
                                    {item.impact && !existingDoc && (
                                      <div style={{ fontSize: 10.5, color: 'var(--accent-primary)', marginTop: 2 }}>
                                        {item.impact}
                                      </div>
                                    )}
                                  </div>

                                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0 }}>
                                    <button
                                      type="button"
                                      disabled={isUploadingThis}
                                      onClick={() => handleTriggerSlotUpload(cat.category, item.doc_type)}
                                      className="btn-agent btn-agent-secondary"
                                      style={{ fontSize: 11, padding: '5px 10px', display: 'inline-flex', alignItems: 'center', gap: 5 }}
                                    >
                                      {isUploadingThis ? (
                                        <>
                                          <Loader2 size={12} className="spin" />
                                          <span>Analyzing...</span>
                                        </>
                                      ) : (
                                        <>
                                          <Upload size={12} />
                                          <span>{existingDoc ? 'Replace' : 'Upload'}</span>
                                        </>
                                      )}
                                    </button>
                                    {existingDoc && (
                                      <button
                                        type="button"
                                        onClick={() => handleDeleteDoc(existingDoc.id)}
                                        style={{
                                          background: 'none',
                                          border: '1px solid rgba(239, 68, 68, 0.25)',
                                          borderRadius: 6,
                                          padding: 5,
                                          cursor: 'pointer',
                                          color: '#ef4444',
                                        }}
                                        title="Remove document"
                                      >
                                        <Trash2 size={12} />
                                      </button>
                                    )}
                                  </div>
                                </div>

                                {existingDoc && (
                                  <div style={{ fontSize: 11, color: '#10b981', background: 'rgba(16, 185, 129, 0.08)', padding: '5px 8px', borderRadius: 5 }}>
                                    <strong>{existingDoc.filename}:</strong> {existingDoc.analysis_summary || 'AI Verified'}
                                  </div>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Completed Works (CPWD 3/2/1 Experience Tracker) */}
            <div className="glass-pod" style={{ padding: 20 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 10 }}>
                <Award size={17} color="#10b981" />
                <h3 style={{ margin: 0, fontSize: 15, fontWeight: 800, color: 'var(--text-primary)' }}>
                  Completed Works (CPWD 3/2/1 Rule Qualification)
                </h3>
              </div>

              <form onSubmit={handleAddProject} style={{ display: 'grid', gridTemplateColumns: '1.4fr 0.7fr 0.6fr auto', gap: 8, marginBottom: 12 }}>
                <input
                  type="text"
                  value={newProject.title}
                  onChange={(e) => setNewProject({ ...newProject, title: e.target.value })}
                  placeholder="Project Name / Scope"
                  style={inputStyle}
                />
                <input
                  type="number"
                  step="0.01"
                  value={newProject.valueCr}
                  onChange={(e) => setNewProject({ ...newProject, valueCr: e.target.value })}
                  placeholder="Value (Cr)"
                  style={inputStyle}
                />
                <input
                  type="number"
                  value={newProject.year}
                  onChange={(e) => setNewProject({ ...newProject, year: e.target.value })}
                  placeholder="Year"
                  style={inputStyle}
                />
                <button
                  type="submit"
                  disabled={addingProject}
                  className="btn-agent btn-agent-primary"
                  style={{ padding: '6px 12px', fontSize: 12 }}
                >
                  {addingProject ? '...' : 'Add'}
                </button>
              </form>

              {(companyVault?.projects || []).length > 0 ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  {companyVault.projects.map((p, idx) => (
                    <div
                      key={p.id || idx}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        padding: '8px 10px',
                        borderRadius: 7,
                        background: 'var(--bg-surface)',
                        border: '1px solid var(--border-subtle)',
                        fontSize: 12,
                      }}
                    >
                      <div>
                        <strong style={{ color: 'var(--text-primary)' }}>{p.name || p.title}</strong>
                        <span style={{ color: 'var(--text-muted)', marginLeft: 8 }}>({p.year || 'Completed'})</span>
                      </div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                        <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, color: '#10b981' }}>
                          ₹{p.valueCr} Cr
                        </span>
                        {p.id && (
                          <button
                            type="button"
                            onClick={() => handleDeleteProject(p.id)}
                            style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#ef4444' }}
                          >
                            <Trash2 size={13} />
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                  No completed projects added yet. Upload Completion Certificates above or add them manually here.
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: LETTERHEAD STUDIO (TOP HEADER & BOTTOM FOOTER + LIVE A4 PREVIEW) */}
      {activeTab === 'letterhead' && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(400px, 1fr))', gap: 18, alignItems: 'start' }}>
          {/* LEFT: CONFIGURATION */}
          <div className="glass-pod" style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 16 }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <div>
                <h2 style={{ margin: 0, fontSize: 16, fontWeight: 800, color: 'var(--text-primary)' }}>
                  Letterhead Configuration
                </h2>
                <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                  Upload your Top Header and Bottom Footer so every generated bid document prints on your official letterhead.
                </div>
              </div>
              <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer', fontSize: 13, fontWeight: 700, color: 'var(--text-primary)' }}>
                <input
                  type="checkbox"
                  checked={letterhead.enabled !== false}
                  onChange={(e) => setLetterhead({ ...letterhead, enabled: e.target.checked })}
                />
                <span>{letterhead.enabled !== false ? 'On' : 'Off'}</span>
              </label>
            </div>

            {/* Apply Rule */}
            <div style={{ padding: 12, borderRadius: 8, background: 'var(--bg-surface)', border: '1px solid var(--border-subtle)' }}>
              <div style={{ fontSize: 12, fontWeight: 750, color: 'var(--text-primary)', marginBottom: 8 }}>
                Apply letterhead on
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 7, fontSize: 12.5, color: 'var(--text-secondary)' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer' }}>
                  <input
                    type="radio"
                    name="apply_mode"
                    checked={letterhead.apply_mode === 'all_except_stamp'}
                    onChange={() => setLetterhead({ ...letterhead, apply_mode: 'all_except_stamp' })}
                  />
                  <span>Apply on every generated document (except stamp papers)</span>
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer' }}>
                  <input
                    type="radio"
                    name="apply_mode"
                    checked={letterhead.apply_mode === 'rfp_only'}
                    onChange={() => setLetterhead({ ...letterhead, apply_mode: 'rfp_only' })}
                  />
                  <span>Only when the RFP asks for letterhead</span>
                </label>
              </div>
            </div>

            {/* TOP HEADER CONFIG */}
            <div style={{ padding: 14, borderRadius: 10, border: '1px solid var(--border-subtle)', background: 'var(--bg-surface)', display: 'flex', flexDirection: 'column', gap: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <span style={{ fontSize: 13, fontWeight: 750, color: 'var(--text-primary)' }}>
                  Top Header
                </span>
                <div style={{ display: 'flex', gap: 6 }}>
                  <button
                    type="button"
                    onClick={() => setLetterhead({ ...letterhead, header_mode: 'text' })}
                    className={`btn-agent ${letterhead.header_mode === 'text' ? 'btn-agent-primary' : 'btn-agent-secondary'}`}
                    style={{ fontSize: 11, padding: '4px 10px' }}
                  >
                    <Type size={12} /> Text
                  </button>
                  <button
                    type="button"
                    onClick={() => setLetterhead({ ...letterhead, header_mode: 'image' })}
                    className={`btn-agent ${letterhead.header_mode === 'image' ? 'btn-agent-primary' : 'btn-agent-secondary'}`}
                    style={{ fontSize: 11, padding: '4px 10px' }}
                  >
                    <ImageIcon size={12} /> Image
                  </button>
                </div>
              </div>

              {letterhead.header_mode === 'text' ? (
                <textarea
                  rows={2}
                  value={letterhead.header_text || ''}
                  onChange={(e) => setLetterhead({ ...letterhead, header_text: e.target.value })}
                  placeholder={formData.company_name || 'e.g. YOUR COMPANY NAME · CIN / GSTIN / Regd Office'}
                  style={inputStyle}
                />
              ) : (
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                  <label className="btn-agent btn-agent-secondary" style={{ fontSize: 12, padding: '7px 14px', cursor: 'pointer', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    {uploadingPosition === 'header' ? <Loader2 size={14} className="spin" /> : <Upload size={14} />}
                    <span>{uploadingPosition === 'header' ? 'Uploading...' : 'Upload Top Header (PNG/JPG/PDF)'}</span>
                    <input
                      type="file"
                      accept=".png,.jpg,.jpeg,.webp,.pdf"
                      style={{ display: 'none' }}
                      onChange={(e) => handleUploadLetterheadImage(e.target.files?.[0], 'header')}
                    />
                  </label>
                  {letterhead.header_image_data_url && (
                    <span style={{ fontSize: 11.5, color: '#10b981', fontWeight: 600 }}>✓ Top Header image loaded</span>
                  )}
                </div>
              )}
            </div>

            {/* BOTTOM FOOTER CONFIG */}
            <div style={{ padding: 14, borderRadius: 10, border: '1px solid var(--border-subtle)', background: 'var(--bg-surface)', display: 'flex', flexDirection: 'column', gap: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <span style={{ fontSize: 13, fontWeight: 750, color: 'var(--text-primary)' }}>
                  Bottom Footer
                </span>
                <div style={{ display: 'flex', gap: 6 }}>
                  <button
                    type="button"
                    onClick={() => setLetterhead({ ...letterhead, footer_mode: 'text' })}
                    className={`btn-agent ${letterhead.footer_mode === 'text' ? 'btn-agent-primary' : 'btn-agent-secondary'}`}
                    style={{ fontSize: 11, padding: '4px 10px' }}
                  >
                    <Type size={12} /> Text
                  </button>
                  <button
                    type="button"
                    onClick={() => setLetterhead({ ...letterhead, footer_mode: 'image' })}
                    className={`btn-agent ${letterhead.footer_mode === 'image' ? 'btn-agent-primary' : 'btn-agent-secondary'}`}
                    style={{ fontSize: 11, padding: '4px 10px' }}
                  >
                    <ImageIcon size={12} /> Image
                  </button>
                </div>
              </div>

              {letterhead.footer_mode === 'text' ? (
                <textarea
                  rows={2}
                  value={letterhead.footer_text || ''}
                  onChange={(e) => setLetterhead({ ...letterhead, footer_text: e.target.value })}
                  placeholder="Regd. Office Address · Website · Email · Phone · GSTIN"
                  style={inputStyle}
                />
              ) : (
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                  <label className="btn-agent btn-agent-secondary" style={{ fontSize: 12, padding: '7px 14px', cursor: 'pointer', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    {uploadingPosition === 'footer' ? <Loader2 size={14} className="spin" /> : <Upload size={14} />}
                    <span>{uploadingPosition === 'footer' ? 'Uploading...' : 'Upload Bottom Footer (PNG/JPG/PDF)'}</span>
                    <input
                      type="file"
                      accept=".png,.jpg,.jpeg,.webp,.pdf"
                      style={{ display: 'none' }}
                      onChange={(e) => handleUploadLetterheadImage(e.target.files?.[0], 'footer')}
                    />
                  </label>
                  {letterhead.footer_image_data_url && (
                    <span style={{ fontSize: 11.5, color: '#10b981', fontWeight: 600 }}>✓ Bottom Footer image loaded</span>
                  )}
                </div>
              )}
            </div>

            <button
              type="button"
              onClick={handleSaveLetterhead}
              disabled={savingLetterhead}
              className="btn-agent btn-agent-primary"
              style={{ width: '100%', justifyContent: 'center', padding: '10px 16px', fontSize: 13, fontWeight: 750 }}
            >
              {savingLetterhead ? 'Saving Letterhead...' : 'Save Letterhead Configuration'}
            </button>
          </div>

          {/* RIGHT: LIVE A4 DOCUMENT PREVIEW */}
          <div className="glass-pod" style={{ padding: 20 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
              <span style={{ fontSize: 13, fontWeight: 750, color: 'var(--text-primary)' }}>
                Live A4 Document Preview (.DOCX & PDF Output)
              </span>
              <span style={{ fontSize: 11, color: '#10b981', fontWeight: 600 }}>
                {letterhead.enabled !== false ? '● Active' : '○ Disabled'}
              </span>
            </div>

            <div
              style={{
                background: '#FFFFFF',
                color: '#0F172A',
                borderRadius: 8,
                padding: '28px 32px',
                minHeight: 460,
                boxShadow: '0 8px 28px rgba(0,0,0,0.18)',
                display: 'flex',
                flexDirection: 'column',
                justifyContent: 'space-between',
                fontFamily: 'serif',
              }}
            >
              <div>
                {/* Top Header Preview */}
                {letterhead.enabled !== false && (
                  <div style={{ borderBottom: '2px solid #0F172A', paddingBottom: 10, marginBottom: 18 }}>
                    {letterhead.header_mode === 'image' && letterhead.header_image_data_url ? (
                      <img
                        src={letterhead.header_image_data_url}
                        alt="Top Header Preview"
                        style={{ width: '100%', maxHeight: 95, objectFit: 'contain', display: 'block' }}
                      />
                    ) : (
                      <div style={{ textAlign: 'center', fontFamily: 'sans-serif' }}>
                        <div style={{ fontSize: 16, fontWeight: 800, color: '#0F172A' }}>
                          {letterhead.header_text || (formData.company_name || 'YOUR COMPANY NAME').toUpperCase()}
                        </div>
                        <div style={{ fontSize: 10.5, color: '#475569', marginTop: 2 }}>
                          {[formData.location, formData.office_phone, formData.office_email].filter(Boolean).join(' | ') || 'Regd. Office · Phone · Email'}
                        </div>
                      </div>
                    )}
                  </div>
                )}

                <div style={{ fontSize: 12.5, lineHeight: 1.65 }}>
                  <div style={{ fontWeight: 700, marginBottom: 8 }}>To, The Superintending Engineer / Tendering Authority</div>
                  <div style={{ fontWeight: 700, marginBottom: 10 }}>Subject: Submission of Technical Bid & Statutory Declarations</div>
                  <p style={{ margin: '0 0 10px', color: '#334155' }}>
                    Sir/Madam, having examined the Notice Inviting Tender and all Corrigenda, we{' '}
                    <strong>{formData.company_name || 'M/s Contractor'}</strong> hereby submit our unconditional Technical Bid...
                  </p>
                  <div style={{ marginTop: 28, fontSize: 12 }}>
                    <strong>For {formData.company_name || 'Authorized Bidder'}</strong>
                    <br />
                    {formData.signatory_name || 'Authorized Signatory'} ({formData.signatory_designation || 'Director'})
                  </div>
                </div>
              </div>

              {/* Bottom Footer Preview */}
              {letterhead.enabled !== false && (
                <div style={{ borderTop: '1px solid #CBD5E1', paddingTop: 8, marginTop: 24 }}>
                  {letterhead.footer_mode === 'image' && letterhead.footer_image_data_url ? (
                    <img
                      src={letterhead.footer_image_data_url}
                      alt="Bottom Footer Preview"
                      style={{ width: '100%', maxHeight: 75, objectFit: 'contain', display: 'block' }}
                    />
                  ) : (
                    <div style={{ textAlign: 'center', fontFamily: 'sans-serif', fontSize: 10, color: '#64748B' }}>
                      {letterhead.footer_text ||
                        `${formData.company_name || 'Company'} · ${formData.location || 'India'} · GSTIN: ${formData.gstin || '—'} · PAN: ${formData.pan || '—'}`}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

const labelStyle = {
  display: 'block',
  fontSize: 11.5,
  fontWeight: 700,
  color: 'var(--text-secondary)',
  marginBottom: 4,
};

const inputStyle = {
  width: '100%',
  boxSizing: 'border-box',
  padding: '8px 11px',
  borderRadius: 7,
  border: '1px solid var(--border-strong)',
  background: 'var(--bg-surface)',
  color: 'var(--text-primary)',
  fontSize: 12.5,
  outline: 'none',
};

export default CompanyVault;
