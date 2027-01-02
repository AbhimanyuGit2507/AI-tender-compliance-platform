import { msg } from '../../lib/i18n';

/** Saved as they are written here; only the shown name is translated. */
export const MSME_CATEGORY = [msg('Micro'), msg('Small'), msg('Medium')];
export const MSME_ACTIVITY = [['manufacturing', msg('Manufacturing')], ['services', msg('Services')], ['trading', msg('Trading')]];

// Fixed names that come from elsewhere, listed so that they have a translation where tx(name) shows them.

// What a detail read from a paper is called: the server's company_facts.py.
msg('Udyam registration'); msg('Authorised signatory'); msg('Registered address'); msg('Business type'); msg('Net worth');
msg('Solvency certificate'); msg('Best yearly turnover'); msg('Completed work'); msg('Certificate'); msg('Company detail');
msg('Turnover, year not found');

// What is missing in it: lib/verdict.js.
msg('financial year'); msg('name'); msg('client'); msg('amount'); msg('completion date'); msg('expiry date'); msg('date of issue');
msg('category'); msg('main activity'); msg('number');

// The papers worth keeping: RECOMMENDED_DOCUMENTS in the server's company.py, titles as sentence() in Documents.jsx writes them.
msg('Company incorporation certificate'); msg('Certificate of Incorporation from MCA / Partnership Deed');
msg('PAN card'); msg('Company / Proprietor PAN issued by Income Tax Dept.');
msg('GST registration certificate'); msg('GSTIN registration certificate (Form REG-06)');
msg('MSME / udyam certificate'); msg('Udyam Registration if registered as Micro/Small Enterprise');
msg('Audited balance sheets & ITR (3 years)'); msg('Audited P&L and Balance Sheets for last 3 FYs');
msg('CA turnover certificate (with UDIN)'); msg('Statutory Auditor turnover certificate (CPWD Form B base)');
msg('Net worth certificate'); msg('Positive Net Worth certificate issued by Practicing CA');
msg('Bank solvency certificate'); msg('Scheduled Bank Solvency Certificate (< 6 months old)');
msg('Work orders / letter of award (loa)'); msg('Official award letters for past executed contracts');
msg('Completion / performance certificates'); msg('Client-certified Completion Certificates (CPWD Form C)');
msg('Ongoing commitments & experience schedule'); msg('Statement of works in hand (Bid Capacity Factor B)');
msg('ISO certifications (9001 / 14001 / 45001)'); msg('Valid quality, environment & HSE management certificates');
msg('Contractor enlistment / class license'); msg('CPWD / PWD / MES / Electrical Contractor Class License');
msg('EPF / ESIC / labour registration'); msg('Employees Provident Fund & ESIC statutory registrations');
