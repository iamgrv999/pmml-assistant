import i18next from 'i18next';
import en from './locales/en.json';
import hi from './locales/hi.json';

export async function initI18n(language = 'en') {
  await i18next.init({
    lng: language,
    fallbackLng: 'en',
    resources: {
      en: { translation: en },
      hi: { translation: hi },
    },
    interpolation: { escapeValue: false },
  });
  return i18next;
}

export function t(key, options) {
  return i18next.t(key, options);
}

export function changeLanguage(lang) {
  return i18next.changeLanguage(lang);
}
