# BidBharo unit economics (2026-12-16)

Reproduce the numbers: every figure below comes from one script (kept in the session scratchpad); the inputs are listed here.

## Inputs
- Exchange rate assumed: Rs 90 per USD. Every AI line scales with it.
- Prices (verified 2026-12-16): Groq gpt-oss-120b $0.33 in / $0.71 out per 1M tokens; Groq qwen3.8-27b (vision OCR) $0.80 / $4.00; Vercel Pro $20/mo; Brevo Starter $9/mo (free tier 300 emails/day); Razorpay 2% + 18% GST on the fee (0% promo for 90 days ignored); Render web from $7/mo and Postgres from $6/mo (secondary sources, not read from Render).
- India Tenders Register (ITR): Rs 0.50 per successful call; top-ups add 18% GST, so Rs 0.59 per call unless input tax credit is claimed.
- Tokens measured on a real scanned Hindi NIT (T00CE4019C91F): read stage = 2 calls, 13,785 in / 10,196 out; bid-file compile = 3 calls, 5,743 in / 8,500 out; eligibility = 0 tokens (rules engine); OCR = 1,822 in / 824 out per page.
- Pack prices include 18% GST: Rs 199 / 100 credits, Rs 499 / 500, Rs 999 / 1,500. One full tender = 100 credits (read 15, eligibility 25, bid file 60).

## Variable cost per full tender (Rs)
| Line | Cost |
|---|---|
| AI, read stage | 1.06 |
| AI, eligibility | 0.00 |
| AI, bid-file compile | 0.71 |
| AI, OCR per scanned page (own OCR) | 0.43 |
| ITR, imported tender (detail + 2.5 docs + 6 browse calls, with GST) | 5.60 |
| ITR, imported scanned tender (+1 OCR-text call) | 6.19 |
| Razorpay | 2.36% of the gross pack price |
| Guest /try read (AI only) | 0.20 |

## Profit per full tender (native PDF imported from ITR)
| Plan | Gross per tender | Net of GST | Razorpay | AI | ITR | Profit | % of net |
|---|---|---|---|---|---|---|---|
| Single pass Rs 199 | 199.0 | 168.6 | 4.70 | 1.77 | 5.60 | 156.6 | 92.8% |
| Active 5-pack Rs 499 | 99.8 | 84.6 | 2.36 | 1.77 | 5.60 | 74.8 | 88.5% |
| Growth 15-pack Rs 999 | 66.6 | 56.4 | 1.57 | 1.77 | 5.60 | 47.5 | 84.1% |

Self-uploaded native PDF (no ITR cost): 162.2 / 80.4 / 53.1. Scanned self-upload, 9 pages of our own OCR: 158.3 / 76.6 / 49.2.

## Fixed monthly cost
Render web Rs 630 + Render Postgres Rs 540 + Vercel Pro Rs 1,800 + domain Rs 67 = Rs 3,037 (Rs 3,847 with Brevo Starter).
Break-even: 19 tenders/month on single passes, 41 on 5-packs, 64 on 15-packs (25 / 51 / 81 with Brevo).
At a 50 / 30 / 20 plan mix: 50 tenders/month nets Rs 1,665 (28%); 200 nets Rs 18,200 (75%); 1,000 nets Rs 106,388 (88%).

## Exposures
- A free account reading one imported tender a day costs about Rs 6.67 a day (Rs 200 a month). Unpaid tenants are capped at 15 billed ITR calls a day (Rs 8.85); paid tenants at 60 (Rs 35.40).
- A saved search with a daily email digest costs Rs 17.70 a month in ITR calls, per search.
- Groq's free tier allows 8,000 tokens a minute per model: one tender read takes about a minute, so the current key cannot serve real traffic. Move to the pay-as-you-go tier.
- Prod STORAGE_BACKEND=local on Render: uploaded files are lost on every restart or deploy.
- The Render free Postgres expires 2026-12-19.
