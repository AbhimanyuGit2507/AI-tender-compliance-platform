// Bring the user back to the action a 402 interrupted, after they buy credits.
// The return trip only offers a confirm button; it never re-runs a paid action on its own.

import { msg } from './i18n';

export const RESUME_ACTIONS = ['read', 'eligibility', 'bid_file', 'question', 'language'];

export const ACTION_LABELS = {
  read: msg('read the tender'),
  eligibility: msg('check eligibility'),
  bid_file: msg('make the bid file'),
  question: msg('ask a question'),
  language: msg('read the tender in its language'),
};

// Server stage keys (backend/app/services/credits.py PRODUCT_STAGES) to product actions.
const STAGE_KEYS = {
  stage1_screening: 'read',
  stage2_eligibility: 'eligibility',
  stage3_compile: 'bid_file',
  rag_query: 'question',
  language_read: 'language',
};

/** Product action for a 402 `stage`, which is either a server stage key or already a product name. */
export function stageToAction(stage) {
  if (RESUME_ACTIONS.includes(stage)) return stage;
  return STAGE_KEYS[stage] || null;
}

/** '/billing?next=<pathname>&action=<stage>' */
export function buildResumeUrl(pathname, stage) {
  return '/billing?next=' + encodeURIComponent(pathname) + '&action=' + stage;
}

/** `{ next, action }` from a Billing query string, or null unless next is a tender path on this site. */
export function parseResume(search) {
  const q = new URLSearchParams(search || '');
  const next = q.get('next');
  const action = q.get('action');
  if (!next || !next.startsWith('/tenders/') || next.includes('//') || next.includes('\\')) return null;
  if (!RESUME_ACTIONS.includes(action)) return null;
  return { next, action };
}
