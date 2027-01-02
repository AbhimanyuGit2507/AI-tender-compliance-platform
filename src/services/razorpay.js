/**
 * BidKaro — Unified Razorpay Express Checkout Service
 *
 * Preloads checkout.js cleanly, prioritizes UPI QR / Intent (GPay, PhonePe, Paytm)
 * for instant single-tap Indian contractor payments, and enforces server-side order verification.
 */

import api from './api';
import { tx } from '../lib/i18n';

let sdkPromise = null;

/**
 * Singleton loader / preloader for Razorpay Checkout script.
 */
export function loadRazorpaySDK() {
  if (typeof window === 'undefined') return Promise.resolve(false);
  if (window.Razorpay) return Promise.resolve(true);

  if (!sdkPromise) {
    sdkPromise = new Promise((resolve) => {
      const existing = document.querySelector('script[src="https://checkout.razorpay.com/v1/checkout.js"]');
      if (existing) {
        existing.addEventListener('load', () => resolve(true));
        existing.addEventListener('error', () => {
          sdkPromise = null;
          resolve(false);
        });
        return;
      }
      const script = document.createElement('script');
      script.src = 'https://checkout.razorpay.com/v1/checkout.js';
      script.async = true;
      script.onload = () => resolve(true);
      script.onerror = () => {
        console.warn('[BidKaro Razorpay] Failed to load checkout.js from CDN');
        sdkPromise = null;
        resolve(false);
      };
      document.body.appendChild(script);
    });
  }

  return sdkPromise;
}

/**
 * Normalizes input plan identifier into canonical backend tier ID.
 */
export function normalizePlanId(rawId) {
  const id = String(rawId || '').toLowerCase().trim();
  if (id === 'single' || id === 'single_pack' || id === 'topup_100') return 'single_pack';
  if (id === 'active' || id === 'growth' || id === 'growth_pack' || id === 'topup_500') return 'growth_pack';
  if (id === 'enterprise' || id === 'pro' || id === 'pro_contractor' || id === 'topup_1500') return 'pro_contractor';
  return id || 'growth_pack';
}

/**
 * Main Express Modal Checkout Handler (UPI QR / Intent First + Cards + NetBanking).
 */
export async function startRazorpayCheckout({
  planId,
  planTitle,
  priceInr,
  credits,
  user = {},
  companyVault = {},
  onStart,
  onSuccess,
  onError,
  onDismiss,
}) {
  const canonicalPlanId = normalizePlanId(planId);

  try {
    if (typeof onStart === 'function') onStart();

    // Load SDK in parallel with server order creation for near-instant modal open
    const [order, isSdkReady] = await Promise.all([
      api.createRazorpayOrder(canonicalPlanId),
      loadRazorpaySDK(),
    ]);

    if (!order || !order.order_id) {
      throw new Error(tx('The payment couldn’t be started. Try again in a minute.'));
    }

    // Explicit demo simulation shortcut ONLY when server explicitly created a demo order
    if (order.is_test_mode && !order.is_live_gateway) {
      const demoPaymentId = `pay_demo_${Date.now()}_${Math.random().toString(36).substring(2, 7)}`;
      const verifyRes = await api.verifyRazorpayPayment({
        razorpay_order_id: order.order_id,
        razorpay_payment_id: demoPaymentId,
        razorpay_signature: 'demo_checkout_verified',
        plan_id: canonicalPlanId,
      });

      if (typeof onSuccess === 'function') {
        onSuccess({
          status: 'success',
          orderId: order.order_id,
          paymentId: demoPaymentId,
          invoiceNo: verifyRes.invoice_no,
          creditsAdded: verifyRes.credits_added || credits || order.credits,
          planTitle: verifyRes.plan_title || order.plan_title || planTitle,
          amountInr: verifyRes.amount_inr || order.amount_inr || priceInr,
          newBalance: verifyRes.new_balance,
          planTier: verifyRes.plan_tier || order.plan_id,
          paymentMethod: verifyRes.payment_method || 'demo',
          isDevMode: true,
        });
      }
      return;
    }

    if (!isSdkReady || !window.Razorpay) {
      throw new Error(
        tx('The payment window didn’t load. Turn off your ad blocker for this page and try again.')
      );
    }

    const customerName =
      order.prefill_name ||
      user.full_name ||
      user.name ||
      companyVault.signatoryName ||
      companyVault.companyName ||
      order.company_name ||
      'Contractor';

    const customerEmail = order.prefill_email || user.email || companyVault.officeEmail || '';
    const customerPhone = user.phone || companyVault.officePhone || '';

    const options = {
      key: order.key_id,
      amount: order.amount,
      currency: order.currency || 'INR',
      name: 'BidBharo — AI Tender Documentation',
      description: `${order.plan_title} (${order.credits} Credits)`,
      order_id: order.order_id,
      prefill: {
        name: customerName,
        email: customerEmail,
        contact: customerPhone,
      },
      config: {
        display: {
          blocks: {
            upi: {
              name: 'Instant Pay via UPI / QR (Fastest)',
              instruments: [{ method: 'upi' }],
            },
            other: {
              name: 'Cards, NetBanking & Wallets',
              instruments: [
                { method: 'card' },
                { method: 'netbanking' },
                { method: 'wallet' },
              ],
            },
          },
          sequence: ['block.upi', 'block.other'],
          preferences: {
            show_default_blocks: true,
          },
        },
      },
      retry: {
        enabled: true,
        max_count: 3,
      },
      timeout: 300,
      notes: {
        tenant_id: user.tenant_id || '',
        plan_id: canonicalPlanId,
        credits: String(order.credits),
        gstin: companyVault.gstin || '',
      },
      theme: {
        color: '#0362CE',
        backdrop_color: 'rgba(6, 11, 24, 0.85)',
      },
      handler: async (response) => {
        try {
          const verifyRes = await api.verifyRazorpayPayment({
            razorpay_order_id: response.razorpay_order_id,
            razorpay_payment_id: response.razorpay_payment_id,
            razorpay_signature: response.razorpay_signature,
            plan_id: canonicalPlanId,
          });

          if (typeof onSuccess === 'function') {
            onSuccess({
              status: 'success',
              orderId: response.razorpay_order_id,
              paymentId: response.razorpay_payment_id,
              signature: response.razorpay_signature,
              invoiceNo: verifyRes.invoice_no,
              creditsAdded: verifyRes.status === 'pending' ? 0 : verifyRes.credits_added || order.credits, // pending: the bank has not confirmed yet
              planTitle: verifyRes.plan_title || order.plan_title,
              amountInr: verifyRes.amount_inr || order.amount_inr,
              newBalance: verifyRes.new_balance,
              planTier: verifyRes.plan_tier || order.plan_id,
              paymentMethod: verifyRes.payment_method,
              isDevMode: false,
            });
          }
        } catch (verifyErr) {
          console.error('[BidKaro Razorpay] Gateway verification error:', verifyErr);
          if (typeof onError === 'function') {
            onError(verifyErr?.message || tx('Payment verification failed on server. Please contact support.'));
          }
        }
      },
      modal: {
        ondismiss: () => {
          if (typeof onDismiss === 'function') onDismiss();
        },
        confirm_close: true,
        animation: true,
      },
    };

    const rzp = new window.Razorpay(options);

    rzp.on('payment.failed', (failResp) => {
      console.error('[BidKaro Razorpay] Payment Failed:', failResp.error);
      if (typeof onError === 'function') {
        onError(failResp.error?.description || tx('Payment was declined or cancelled by the bank.'));
      }
    });

    rzp.open();
  } catch (err) {
    console.error('[BidKaro Razorpay] Checkout error:', err);
    if (typeof onError === 'function') {
      onError(err?.message || tx('Unable to open payment gateway.'), { opened: false });
    }
  }
}
