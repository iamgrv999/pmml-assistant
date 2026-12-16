import { marked } from 'marked';
import createDOMPurify from 'dompurify';

const purifier = createDOMPurify(window);

export function safeText(container, text) {
  container.textContent = text;
}

marked.setOptions({
  breaks: true,
  gfm: true,
  headerIds: false,
  mangle: false,
});

const markdownRenderer = new marked.Renderer();
markdownRenderer.html = () => '';
markdownRenderer.link = ({ text }) => text;

export function renderMarkdown(container, text) {
  let html;
  try {
    html = marked.parse(String(text || ''), {
      renderer: markdownRenderer,
      headerIds: false,
      mangle: false,
    });
  } catch {
    safeText(container, text || '');
    return;
  }
  container.innerHTML = purifier.sanitize(html, {
    ALLOWED_TAGS: [
      'p', 'strong', 'em', 'h1', 'h2', 'h3', 'h4', 'ul', 'ol', 'li',
      'table', 'thead', 'tbody', 'tr', 'th', 'td', 'code', 'br', 'blockquote', 'hr',
    ],
    ALLOWED_ATTR: [],
  });
  container.querySelectorAll('table').forEach((table) => {
    table.setAttribute('role', 'table');
    const wrapper = document.createElement('div');
    wrapper.className = 'pmml-chatbot-table-wrap';
    table.parentNode.insertBefore(wrapper, table);
    wrapper.appendChild(table);
  });
}

export function validateUrl(url) {
  if (!url || typeof url !== 'string') return null;
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null;
    return url;
  } catch {
    return null;
  }
}

export function createSafeLink(text, url, options = {}) {
  const safeUrl = validateUrl(url);
  if (!safeUrl) return null;
  const a = document.createElement('a');
  a.href = safeUrl;
  a.textContent = text;
  a.target = '_blank';
  a.rel = 'noopener noreferrer';
  if (options.className) a.className = options.className;
  return a;
}
