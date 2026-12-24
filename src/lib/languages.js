// Languages a tender notice can be read in; the same list as backend/app/services/languages.py.
export const TENDER_LANGUAGES = [
  { code: 'hi', name: 'Hindi', native: 'हिन्दी' },
  { code: 'mr', name: 'Marathi', native: 'मराठी' },
  { code: 'gu', name: 'Gujarati', native: 'ગુજરાતી' },
  { code: 'ta', name: 'Tamil', native: 'தமிழ்' },
  { code: 'te', name: 'Telugu', native: 'తెలుగు' },
  { code: 'kn', name: 'Kannada', native: 'ಕನ್ನಡ' },
  { code: 'ml', name: 'Malayalam', native: 'മലയാളം' },
  { code: 'bn', name: 'Bengali', native: 'বাংলা' },
  { code: 'pa', name: 'Punjabi', native: 'ਪੰਜਾਬੀ' },
  { code: 'or', name: 'Odia', native: 'ଓଡ଼ିଆ' },
  { code: 'as', name: 'Assamese', native: 'অসমীয়া' },
];

// What results and answers can be shown in; the same list as the server's.
export const SHOWN_IN = [
  { code: 'en', name: 'English', native: 'English' },
  TENDER_LANGUAGES[0],
  { code: 'hinglish', name: 'Hinglish', native: 'Hinglish' },
  ...TENDER_LANGUAGES.slice(1),
];

/** The code a browser knows for speaking and listening. Hinglish is spoken Hindi. */
export const speechCode = (code) => `${code === 'hinglish' ? 'hi' : code}-IN`;

// Languages our own letters in a bid file are written in; the same list as the server's.
export const LETTER_LANGUAGES = [SHOWN_IN[0], ...['hi', 'mr', 'gu'].map((code) => TENDER_LANGUAGES.find((l) => l.code === code))];
