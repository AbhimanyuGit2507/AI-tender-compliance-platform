// Single source for public contact and legal details. Fill the nulls when the details are confirmed;
// pages hide any field that is null instead of showing a placeholder.
export const SITE = {
  domain: 'bidbharo.com',
  url: 'https://bidbharo.com',
  supportEmail: 'support@bidbharo.com',
  supportHours: 'Monday to Saturday, 9:30 am to 7:00 pm IST',
  legal: {
    entityName: null, // e.g. registered company name
    cin: null,
    gstin: null,
    address: null,
    phone: null,
    grievanceOfficer: null, // { name, email }
    jurisdictionCity: null,
  },
};

// Welcome offer. The 25 welcome credits are granted only after email verification (docs/ROADMAP_STATUS.md).
export const WELCOME_COPY =
  'Free account: 25 welcome credits after you verify your email (enough for 1 eligibility check) + 1 free tender read a day';
