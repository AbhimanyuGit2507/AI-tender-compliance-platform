import React, { useState, useEffect } from 'react';
import { X, Zap, Check, ShieldCheck, AlertCircle, Smartphone } from 'lucide-react';
import { useBidKaroStore } from '../../context/BidKaroStoreContext';
import { useAuth } from '../../context/AuthContext';
import {
  startRazorpayCheckout,
  preloadRazorpaySDK,
  fetchNormalizedPacks,
  FALLBACK_PACKS,
} from '../../services/razorpay';
import api from '../../services/api';
import { PaymentSuccessModal } from './PaymentSuccessModal';

export function CreditTopUpModal({ isOpen, onClose }) {
  const { credits, purchaseCreditPack, companyVault } = useBidKaroStore();
  const { user } = useAuth();
  const [packs, setPacks] = useState(FALLBACK_PACKS);
  const [gatewayConfig, setGatewayConfig] = useState(null);
  const [purchasedPack, setPurchasedPack] = useState(null);
  const [isProcessing, setIsProcessing] = useState(false);
  const [paymentResult, setPaymentResult] = useState(null);
  const [successModalOpen, setSuccessModalOpen] = useState(false);
  const [errorMessage, setErrorMessage] = useState(null);

  useEffect(() => {
    if (!isOpen) return;
    preloadRazorpaySDK();
    let mounted = true;
    Promise.all([
      fetchNormalizedPacks(),
      api.getRazorpayConfig().catch(() => null),
    ]).then(([loadedPacks, cfg]) => {
      if (!mounted) return;
      if (loadedPacks?.length) setPacks(loadedPacks);
      if (cfg) setGatewayConfig(cfg);
    });
    return () => {
      mounted = false;
    };
  }, [isOpen]);

  if (!isOpen && !successModalOpen) return null;

  const handleBuy = async (pack) => {
    setIsProcessing(true);
    setErrorMessage(null);

    await startRazorpayCheckout({
      planId: pack.id,
      planTitle: pack.title,
      priceInr: pack.priceInr,
      credits: pack.credits,
      user: user || {},
      companyVault: companyVault || {},
      onStart: () => setIsProcessing(true),
      onSuccess: (res) => {
        setIsProcessing(false);
        purchaseCreditPack(
          res.planTitle || pack.title,
          res.creditsAdded || pack.credits,
          res.amountInr || pack.priceInr,
          res
        );
        setPurchasedPack(res.planTitle || pack.title);
        setPaymentResult({
          ...res,
          planTitle: res.planTitle || pack.title,
          amountInr: res.amountInr || pack.priceInr,
          creditsAdded: res.creditsAdded || pack.credits,
        });
        setSuccessModalOpen(true);
      },
      onError: (err) => {
        setIsProcessing(false);
        setErrorMessage(typeof err === 'string' ? err : 'Payment could not be completed. Please try again.');
      },
      onDismiss: () => {
        setIsProcessing(false);
      },
    });
  };

  return (
    <>
      {isOpen && (
        <div className="modal-backdrop" onClick={onClose}>
          <div
            className="modal-card animate-modal"
            style={{ maxWidth: 860, width: '100%' }}
            onClick={(e) => e.stopPropagation()}
          >
            {/* Header */}
            <div
              style={{
                padding: '20px 24px',
                borderBottom: '1px solid var(--border-subtle)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                background: 'var(--bg-elevated)',
              }}
            >
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      width: 28,
                      height: 28,
                      borderRadius: 'var(--radius-sm)',
                      background: 'var(--accent-subtle)',
                      color: 'var(--accent-primary)',
                    }}
                  >
                    <Zap size={16} />
                  </span>
                  <h2 style={{ fontSize: 18, fontWeight: 800, fontFamily: 'var(--font-display)', letterSpacing: '-0.02em', margin: 0 }}>
                    Top Up Tender Preparation Credits
                  </h2>
                </div>
                <p style={{ fontSize: 12.5, color: 'var(--text-secondary)', marginTop: 4 }}>
                  Current Balance: <strong style={{ color: 'var(--accent-primary)' }}>{credits} Credits</strong>. 100 Credits = 1 Complete Indian EPC Tender Lifecycle (Stage 1 → 2 → 3).
                </p>
              </div>
              <button
                onClick={onClose}
                className="btn btn-ghost"
                style={{ width: 32, height: 32, padding: 0, borderRadius: '50%' }}
              >
                <X size={18} />
              </button>
            </div>

            {/* Gateway Notice when unconfigured */}
            {gatewayConfig && gatewayConfig.mode === 'unconfigured' && (
              <div
                style={{
                  margin: '16px 24px 0 24px',
                  padding: '10px 14px',
                  borderRadius: 8,
                  background: 'rgba(245, 158, 11, 0.12)',
                  border: '1px solid rgba(245, 158, 11, 0.35)',
                  color: '#FBBF24',
                  fontSize: 12,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                }}
              >
                <AlertCircle size={15} style={{ flexShrink: 0 }} />
                <span>
                  Live Razorpay merchant keys are awaiting activation in backend settings. Ask workspace admin to configure <code>RAZORPAY_KEY_ID</code> &amp; <code>RAZORPAY_KEY_SECRET</code>.
                </span>
              </div>
            )}

            {/* Error Message if payment failed */}
            {errorMessage && (
              <div
                style={{
                  margin: '16px 24px 0 24px',
                  padding: '10px 14px',
                  borderRadius: 8,
                  background: 'rgba(239, 68, 68, 0.12)',
                  border: '1px solid rgba(239, 68, 68, 0.3)',
                  color: '#F87171',
                  fontSize: 12.5,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                }}
              >
                <AlertCircle size={15} style={{ flexShrink: 0 }} />
                <span>{errorMessage}</span>
              </div>
            )}

            {/* Content / Cards */}
            <div style={{ padding: 24, display: 'flex', flexDirection: 'column', gap: 20 }}>
              {purchasedPack && (
                <div
                  style={{
                    padding: '12px 18px',
                    borderRadius: 'var(--radius-sm)',
                    background: 'var(--status-pass-bg)',
                    border: '1px solid var(--status-pass-border)',
                    color: 'var(--status-pass-text)',
                    display: 'flex',
                    alignItems: 'center',
                    gap: 10,
                    fontWeight: 600,
                    fontSize: 13,
                  }}
                >
                  <Check size={16} /> Successfully added {purchasedPack} to your wallet!
                </div>
              )}

              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))',
                  gap: 16,
                }}
              >
                {packs.map((pack) => (
                  <div
                    key={pack.id}
                    className="surface-card"
                    style={{
                      padding: 20,
                      display: 'flex',
                      flexDirection: 'column',
                      position: 'relative',
                      borderColor: pack.popular ? 'var(--accent-primary)' : 'var(--border-subtle)',
                      background: 'var(--bg-surface)',
                      boxShadow: pack.popular ? 'var(--shadow-md)' : 'var(--shadow-xs)',
                    }}
                  >
                    {pack.badge && (
                      <div
                        style={{
                          position: 'absolute',
                          top: -10,
                          right: 14,
                          fontSize: 10.5,
                          fontWeight: 700,
                          padding: '2px 8px',
                          borderRadius: 999,
                          background: pack.popular ? 'var(--accent-primary)' : 'var(--bg-elevated)',
                          color: pack.popular ? '#FFFFFF' : 'var(--text-secondary)',
                          border: `1px solid ${pack.popular ? 'var(--accent-primary)' : 'var(--border-strong)'}`,
                          letterSpacing: '0.02em',
                        }}
                      >
                        {pack.badge}
                      </div>
                    )}

                    <div style={{ fontSize: 14, fontWeight: 700, color: 'var(--text-primary)', marginBottom: 4 }}>
                      {pack.title}
                    </div>
                    <div style={{ display: 'flex', alignItems: 'baseline', gap: 6, margin: '8px 0 2px' }}>
                      <span style={{ fontSize: 26, fontWeight: 800, fontFamily: 'var(--font-heading)' }}>
                        ₹{pack.priceInr}
                      </span>
                      <span style={{ fontSize: 12, color: 'var(--text-tertiary)' }}>one-time</span>
                    </div>
                    <div
                      style={{
                        fontSize: 11.5,
                        color: 'var(--accent-primary)',
                        fontWeight: 600,
                        marginBottom: 14,
                      }}
                    >
                      ⚡ {pack.credits} Credits ({pack.effective})
                    </div>

                    <div
                      style={{
                        flex: 1,
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 8,
                        paddingTop: 12,
                        borderTop: '1px solid var(--border-subtle)',
                        marginBottom: 16,
                      }}
                    >
                      {pack.features.map((feat, idx) => (
                        <div key={idx} style={{ display: 'flex', alignItems: 'flex-start', gap: 7, fontSize: 11.5, color: 'var(--text-secondary)' }}>
                          <Check size={13} style={{ color: 'var(--status-pass)', flexShrink: 0, marginTop: 2 }} />
                          <span>{feat}</span>
                        </div>
                      ))}
                    </div>

                    <button
                      onClick={() => handleBuy(pack)}
                      disabled={isProcessing}
                      className={`btn ${pack.popular ? 'btn-primary' : 'btn-secondary'}`}
                      style={{ width: '100%', fontWeight: 600 }}
                    >
                      {isProcessing ? 'Processing...' : `Purchase ${pack.credits} Credits`}
                    </button>
                  </div>
                ))}
              </div>

              {/* Guarantee / Express UPI + Delta explanation */}
              <div
                style={{
                  padding: '12px 16px',
                  borderRadius: 'var(--radius-sm)',
                  background: 'var(--bg-elevated)',
                  border: '1px solid var(--border-subtle)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  flexWrap: 'wrap',
                  gap: 10,
                  fontSize: 12,
                  color: 'var(--text-secondary)',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Smartphone size={15} color="var(--accent-primary)" />
                  <span>
                    <strong>Express UPI / QR · Cards · NetBanking:</strong> Incremental stage credits never double-charge.
                  </span>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <ShieldCheck size={15} color="var(--accent-teal)" />
                  <span className="signature-stamp">
                    ✓ Instant GST Invoice (SAC 998313)
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Success Modal */}
      <PaymentSuccessModal
        isOpen={successModalOpen}
        onClose={() => {
          setSuccessModalOpen(false);
          onClose();
        }}
        paymentResult={paymentResult}
      />
    </>
  );
}

export default CreditTopUpModal;
