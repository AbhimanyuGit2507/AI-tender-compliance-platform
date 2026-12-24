import { msg, tx } from './i18n';

// Languages a tender notice can be read in; the same list as backend/app/services/languages.py.
export const TENDER_LANGUAGES = [
  { code: 'hi', name: msg('Hindi'), native: 'हिन्दी' },
  { code: 'mr', name: msg('Marathi'), native: 'मराठी' },
  { code: 'gu', name: msg('Gujarati'), native: 'ગુજરાતી' },
  { code: 'ta', name: msg('Tamil'), native: 'தமிழ்' },
  { code: 'te', name: msg('Telugu'), native: 'తెలుగు' },
  { code: 'kn', name: msg('Kannada'), native: 'ಕನ್ನಡ' },
  { code: 'ml', name: msg('Malayalam'), native: 'മലയാളം' },
  { code: 'bn', name: msg('Bengali'), native: 'বাংলা' },
  { code: 'pa', name: msg('Punjabi'), native: 'ਪੰਜਾਬੀ' },
  { code: 'or', name: msg('Odia'), native: 'ଓଡ଼ିଆ' },
  { code: 'as', name: msg('Assamese'), native: 'অসমীয়া' },
];

// What results and answers can be shown in; the same list as the server's.
export const SHOWN_IN = [
  { code: 'en', name: msg('English'), native: 'English' },
  TENDER_LANGUAGES[0],
  { code: 'hinglish', name: 'Hinglish', native: 'Hinglish' },
  ...TENDER_LANGUAGES.slice(1),
];

/** The code a browser knows for speaking and listening. Hinglish is spoken Hindi. */
export const speechCode = (code) => `${code === 'hinglish' ? 'hi' : code}-IN`;

// Languages our own letters in a bid file are written in; the same list as the server's.
export const LETTER_LANGUAGES = [SHOWN_IN[0], ...['hi', 'mr', 'gu'].map((code) => TENDER_LANGUAGES.find((l) => l.code === code))];

/** "Gujarati (ગુજરાતી)", with the first name in the language of the app. */
export const languageLabel = (l) => (l.native && l.native !== tx(l.name) ? `${tx(l.name)} (${l.native})` : tx(l.name));
