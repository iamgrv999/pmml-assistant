const VISITOR_KEY = 'pmml-chatbot-visitor-id';
const SESSION_KEY = 'pmml-chatbot-session-id';
const LANGUAGE_KEY = 'pmml-chatbot-language';


export function getLanguage() {
  return localStorage.getItem(LANGUAGE_KEY) || "en";
}

export function setLanguage(language) {
  localStorage.setItem(LANGUAGE_KEY, language);
}

export function getOrCreateVisitorId() {
  let visitorId = localStorage.getItem(VISITOR_KEY);
  if (!visitorId) {
    const chars = '0123456789abcdef';
    let hex = '';
    for (let i = 0; i < 8; i++) {
      hex += chars[Math.floor(Math.random() * chars.length)];
    }
    visitorId = `anonymous-${hex}`;
    localStorage.setItem(VISITOR_KEY, visitorId);
  }
  return visitorId;
}

export function getSessionId() {
  const sessionId = sessionStorage.getItem(SESSION_KEY);

  if (
    !sessionId ||
    sessionId === 'undefined' ||
    sessionId === 'null' ||
    !sessionId.startsWith('PMML-')
  ) {
    sessionStorage.removeItem(SESSION_KEY);
    return null;
  }

  return sessionId;
}

export function setSessionId(id) {
  if (
    typeof id !== 'string' ||
    !id.startsWith('PMML-')
  ) {
    throw new Error('Invalid chatbot session ID');
  }

  sessionStorage.setItem(SESSION_KEY, id);
}

export function clearSession() {
  sessionStorage.removeItem(SESSION_KEY);
}
