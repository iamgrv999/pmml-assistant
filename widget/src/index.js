import { initI18n } from './i18n.js';
import { Widget } from './widget.js';

let widgetInstance = null;

async function init(config = {}) {
  if (widgetInstance) {
    console.warn('PMMLChatbot: already initialized');
    return widgetInstance;
  }
  
  if (!config.apiBaseUrl) {
    console.error('PMMLChatbot: apiBaseUrl is required');
    return null;
  }
  
  const finalConfig = {
    title: 'Ask PMML',
    welcomeMessage: 'Hello! How can I help you with PMML information today?',
    language: 'en',
    position: 'bottom-right',
    primaryColor: '#052356',
    accentColor: '#f37021',
    privacyUrl: 'https://pmml.gov.in/privacy-policy',
    supportCategories: [
      'Visitor Information', 'Tickets', 'Museum', 'Library and Archives',
      'Events', 'Website Support', 'Planetarium', 'Research', 'Other'
    ],
    ...config,
  };
  
  await initI18n(finalConfig.language);
  widgetInstance = new Widget(finalConfig);
  widgetInstance.mount();
  return widgetInstance;
}

function autoInit() {
  const script = document.currentScript || 
    document.querySelector('script[data-pmml-chatbot]');
  if (!script) return;
  if (!script.hasAttribute('data-pmml-chatbot')) return;
  
  const config = {};
  if (script.dataset.apiBaseUrl) config.apiBaseUrl = script.dataset.apiBaseUrl;
  if (script.dataset.title) config.title = script.dataset.title;
  if (script.dataset.language) config.language = script.dataset.language;
  if (script.dataset.position) config.position = script.dataset.position;
  
  init(config);
}

window.PMMLChatbot = { init };

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', autoInit);
} else {
  autoInit();
}
