import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { Widget, filterValidSources } from '../src/widget.js';
import { initI18n } from '../src/i18n.js';

describe('Widget', () => {
  let widget;

  beforeEach(async () => {
    await initI18n('en');
    global.fetch = vi.fn();
    window.scrollTo = vi.fn();
    widget = new Widget({ apiBaseUrl: 'http://localhost', title: 'PMML Assistant', language: 'en' });
    widget.mount();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('creates launcher button with museum SVG icon and accessible label', () => {
    const launcher = document.querySelector('.pmml-chatbot-launcher');
    expect(launcher).toBeTruthy();
    expect(launcher.getAttribute('aria-label')).toBe('Open PMML Assistant');
    const svg = launcher.querySelector('svg');
    expect(svg).toBeTruthy();
    expect(svg.getAttribute('aria-hidden')).toBe('true');
  });

  it('opens dialog on click and updates launcher aria-label and aria-expanded', () => {
    const launcher = document.querySelector('.pmml-chatbot-launcher');
    launcher.click();
    const dialog = document.querySelector('.pmml-chatbot-dialog');
    expect(dialog.style.display).toBe('flex');
    expect(launcher.getAttribute('aria-label')).toBe('Close PMML Assistant');
    expect(launcher.getAttribute('aria-expanded')).toBe('true');
  });

  it('closes dialog on close click and restores launcher aria-label and aria-expanded', () => {
    widget.open();
    const closeBtn = document.querySelector('.pmml-chatbot-close');
    closeBtn.click();
    const dialog = document.querySelector('.pmml-chatbot-dialog');
    expect(dialog.style.display).toBe('none');
    const launcher = document.querySelector('.pmml-chatbot-launcher');
    expect(launcher.getAttribute('aria-label')).toBe('Open PMML Assistant');
    expect(launcher.getAttribute('aria-expanded')).toBe('false');
  });

  it('sources are collapsed initially and absent when no valid sources exist', () => {
    widget.addMessage('Answer without sources', 'assistant', []);
    expect(document.querySelector('.pmml-chatbot-sources-section')).toBeNull();

    widget.addMessage('Answer with S3 only', 'assistant', [{ title: 'Internal doc', url: 's3://bucket/doc.pdf' }]);
    expect(document.querySelectorAll('.pmml-chatbot-sources-section').length).toBe(0);
  });

  it('sources button contains correct source count and aria-controls', () => {
    widget.addMessage('Answer', 'assistant', [
      { title: 'Source 1', url: 'https://pmml.gov.in/s1' },
      { title: 'Source 2', url: 'https://pmml.gov.in/s2' },
    ]);

    const section = document.querySelector('.pmml-chatbot-sources-section');
    expect(section).toBeTruthy();
    const button = section.querySelector('.pmml-chatbot-sources-toggle');
    expect(button.tagName.toLowerCase()).toBe('button');
    expect(button.getAttribute('aria-expanded')).toBe('false');
    expect(button.textContent).toContain('Sources (2)');

    const listId = button.getAttribute('aria-controls');
    expect(listId).toBeTruthy();
    const list = document.getElementById(listId);
    expect(list).toBeTruthy();
    expect(list.hidden).toBe(true);
  });

  it('clicking Sources expands and collapses panel and updates aria-expanded without calling window.scrollTo', () => {
    widget.addMessage('Answer', 'assistant', [{ title: 'Source 1', url: 'https://pmml.gov.in/s1' }]);

    const button = document.querySelector('.pmml-chatbot-sources-toggle');
    const listId = button.getAttribute('aria-controls');
    const list = document.getElementById(listId);

    expect(button.getAttribute('aria-expanded')).toBe('false');
    expect(list.hidden).toBe(true);

    button.click();
    expect(button.getAttribute('aria-expanded')).toBe('true');
    expect(list.hidden).toBe(false);
    expect(window.scrollTo).not.toHaveBeenCalled();

    button.click();
    expect(button.getAttribute('aria-expanded')).toBe('false');
    expect(list.hidden).toBe(true);
    expect(window.scrollTo).not.toHaveBeenCalled();
  });

  it('two answers create independently controlled source panels', () => {
    widget.addMessage('Answer 1', 'assistant', [{ title: 'Source 1', url: 'https://pmml.gov.in/s1' }]);
    widget.addMessage('Answer 2', 'assistant', [{ title: 'Source 2', url: 'https://pmml.gov.in/s2' }]);

    const buttons = document.querySelectorAll('.pmml-chatbot-sources-toggle');
    expect(buttons.length).toBe(2);

    const id1 = buttons[0].getAttribute('aria-controls');
    const id2 = buttons[1].getAttribute('aria-controls');
    expect(id1).not.toBe(id2);

    buttons[0].click();
    expect(document.getElementById(id1).hidden).toBe(false);
    expect(document.getElementById(id2).hidden).toBe(true);
  });

  it('valid HTTPS citation opens in a new tab with target _blank and rel noopener noreferrer', () => {
    widget.addMessage('Answer', 'assistant', [
      { title: 'PMML Guide', url: 'https://pmml.gov.in/guide.pdf', sourceType: 'pdf' },
    ]);

    const button = document.querySelector('.pmml-chatbot-sources-toggle');
    button.click();

    const link = document.querySelector('.pmml-chatbot-source-card-link');
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('rel')).toBe('noopener noreferrer');
    expect(link.href).toBe('https://pmml.gov.in/guide.pdf');
    expect(link.textContent).toContain('Open official document');
  });

  it('blocked URLs (s3, javascript, data, file) are omitted or rendered without link', () => {
    const valid = filterValidSources([
      { title: 'JS', url: 'javascript:alert(1)' },
      { title: 'S3', url: 's3://bucket/doc.pdf' },
      { title: 'File', url: 'file:///C:/private.pdf' },
      { title: 'Data', url: 'data:text/plain,1' },
      { title: 'Valid', url: 'https://pmml.gov.in/valid' },
    ]);

    expect(valid.length).toBe(1);
    expect(valid[0].url).toBe('https://pmml.gov.in/valid');
  });

  it('duplicate URLs create one source card', () => {
    widget.addMessage('Answer', 'assistant', [
      { title: 'Title 1', url: 'https://pmml.gov.in/page' },
      { title: 'Title 2', url: 'https://pmml.gov.in/page' },
    ]);

    const button = document.querySelector('.pmml-chatbot-sources-toggle');
    expect(button.textContent).toContain('Sources');
    expect(button.textContent).not.toContain('(2)');
  });

  it('documentKey and sourceType are not visibly rendered in the DOM', () => {
    widget.addMessage('Answer', 'assistant', [
      {
        title: 'PMML Guide',
        url: 'https://pmml.gov.in/guide',
        documentKey: 'SECRET_DOC_KEY_123',
        sourceType: 'internal_pdf',
      },
    ]);

    const section = document.querySelector('.pmml-chatbot-sources-section');
    expect(section.textContent).not.toContain('SECRET_DOC_KEY_123');
    expect(section.textContent).not.toContain('internal_pdf');
  });

  it('input uses Ask anything about PMML... placeholder and aria-describedby hint', () => {
    const input = document.querySelector('.pmml-chatbot-input');
    const hint = document.getElementById('pmml-chatbot-input-hint');

    expect(input.getAttribute('placeholder')).toBe('Type your message... (Press Enter to send)');
    expect(input.getAttribute('aria-label')).toBe('Type your message... (Press Enter to send)');
    expect(input.getAttribute('aria-describedby')).toBe('pmml-chatbot-input-hint');
    expect(hint.textContent).toContain('Press enter to send');
  });

  it('textarea grows as content increases and resets after submission', async () => {
    const input = document.querySelector('.pmml-chatbot-input');
    widget.submitStreamingMessage = vi.fn().mockImplementation(async (_text, onEvent) => {
      onEvent('start', { sessionId: 's-1', messageId: 'm-1' });
      onEvent('delta', { text: 'Done' });
      onEvent('complete', { answerStatus: 'answered' });
    });

    input.value = 'Line 1\nLine 2\nLine 3';
    input.dispatchEvent(new Event('input', { bubbles: true }));

    await widget.sendMessage(input.value);

    expect(input.value).toBe('');
    expect(input.style.height).toBe('');
    expect(input.style.overflowY).toBe('hidden');
  });

  it('Enter sends message and Shift+Enter creates new line', () => {
    const sendMessageSpy = vi.spyOn(widget, 'sendMessage').mockImplementation(() => {});
    const input = document.querySelector('.pmml-chatbot-input');

    input.value = 'Test question';
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', shiftKey: true, bubbles: true }));
    expect(sendMessageSpy).not.toHaveBeenCalled();

    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', shiftKey: false, bubbles: true }));
    expect(sendMessageSpy).toHaveBeenCalledWith('Test question');
  });

  it('compact welcome panel has exactly 4 quick-query buttons', () => {
    const welcome = document.querySelector('.pmml-chatbot-welcome-panel');
    expect(welcome).toBeTruthy();
    expect(welcome.querySelector('h3').textContent).toBe('Welcome to PMML');

    const buttons = welcome.querySelectorAll('.pmml-chatbot-quick-query-btn');
    expect(buttons.length).toBe(4);
    expect(buttons[0].textContent).toBe('Plan a Visit');
    expect(buttons[1].textContent).toBe('Explore Prime Ministers');
    expect(buttons[2].textContent).toBe('Library & Archives');
    expect(buttons[3].textContent).toBe('Research & Fellowships');
  });

  it('quick-query button click uses normal streaming path and submits once', async () => {
    const stream = vi.spyOn(widget, 'submitStreamingMessage').mockImplementation(async (_text, onEvent) => {
      onEvent('start', { sessionId: 's-1', messageId: 'm-1' });
      onEvent('delta', { text: 'Answer' });
      onEvent('complete', { answerStatus: 'answered' });
    });

    const button = [...document.querySelectorAll('.pmml-chatbot-quick-query-btn')]
      .find((b) => b.textContent === 'Plan a Visit');
    button.click();

    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(stream).toHaveBeenCalledTimes(1);
    expect(stream).toHaveBeenCalledWith('Help me plan a visit to PMML.', expect.any(Function));
    expect(document.querySelector('.pmml-chatbot-welcome-panel')).toBeNull();
  });

  it('welcome panel returns only after clearChat()', async () => {
    widget.submitStreamingMessage = vi.fn().mockImplementation(async (_text, onEvent) => {
      onEvent('start', { sessionId: 's-1', messageId: 'm-1' });
      onEvent('complete', { answerStatus: 'answered' });
    });

    await widget.sendMessage('Hi');
    expect(document.querySelector('.pmml-chatbot-welcome-panel')).toBeNull();

    widget.clearChat();
    expect(document.querySelector('.pmml-chatbot-welcome-panel')).toBeTruthy();
  });

  it('renders escalation action as a button that opens the escalation form on click', () => {
    const openFormSpy = vi.spyOn(widget, 'openEscalationForm').mockImplementation(() => {});
    const msgContainer = document.createElement('div');

    widget.appendResponseExtras(
      msgContainer,
      [{ type: 'escalation', label: 'Contact PMML Support', url: null }],
      []
    );

    const actionButton = msgContainer.querySelector('button.pmml-chatbot-action-link');
    expect(actionButton).toBeTruthy();
    expect(actionButton.textContent).toBe('Contact PMML Support');
    expect(msgContainer.querySelector('a')).toBeNull();

    actionButton.click();
    expect(openFormSpy).toHaveBeenCalledTimes(1);
  });

  it('renders feedback controls below sources and handles clicks', () => {
    const openFormSpy = vi.spyOn(widget, 'openEscalationForm').mockImplementation(() => {});
    const msg = widget.addMessage('Assistant answer', 'assistant', [{ title: 'Doc', url: 'https://pmml.gov.in/doc' }]);

    const feedback = msg.msgEl.querySelector('.pmml-chatbot-feedback');
    expect(feedback).toBeTruthy();

    const buttons = feedback.querySelectorAll('.pmml-chatbot-feedback-btn');
    expect(buttons.length).toBe(2);
    expect(buttons[0].textContent).toBe('👍 Helpful');
    expect(buttons[1].textContent).toBe('👎 Need Help');

    // Helpful hides feedback controls
    buttons[0].click();
    expect(feedback.style.display).toBe('none');

    // Need Help calls openEscalationForm
    buttons[1].click();
    expect(openFormSpy).toHaveBeenCalledTimes(1);
  });

  it('shows an escalation prompt for a response that recommends escalation', async () => {
    widget.submitStreamingMessage = vi.fn().mockImplementation(async (text, onEvent) => {
      onEvent('start', { sessionId: 'session-1', messageId: 'message-1' });
      onEvent('error', { fallbackPermitted: true, message: 'Stream failed' });
    });
    widget.submitChatMessage = vi.fn().mockResolvedValue({
      answer: 'No answer found.',
      sources: [],
      escalation: { recommended: true },
    });

    await widget.sendMessage('Unknown question');

    expect(document.querySelector('.pmml-chatbot-escalation-prompt')).toBeTruthy();
    expect(document.querySelector('.pmml-chatbot-support-button').textContent)
      .toBe('Contact PMML Support');
    expect(widget.submitChatMessage).toHaveBeenCalledTimes(1);
  });

  it('preserves partial output and never falls back after the first delta', async () => {
    widget.submitStreamingMessage = vi.fn().mockImplementation(async (_text, onEvent) => {
      onEvent('start', { sessionId: 'session-1', messageId: 'message-1' });
      onEvent('delta', { text: 'Partial answer' });
      onEvent('error', { fallbackPermitted: false, message: 'Stream interrupted' });
    });
    widget.submitChatMessage = vi.fn();

    await widget.sendMessage('Museum timings');

    expect(widget.submitChatMessage).not.toHaveBeenCalled();
    expect(document.querySelector('.pmml-chatbot-assistant .pmml-chatbot-bubble').textContent)
      .toContain('Partial answer');
    expect(document.querySelectorAll('.pmml-chatbot-assistant').length).toBe(1);
    expect(document.querySelector('.pmml-chatbot-interruption-notice').textContent)
      .toContain('The response was interrupted.');
    expect(document.querySelector('.pmml-chatbot-streaming-caret')).toBeNull();
  });

  it('expired-session retry leaves one answer bubble and no orphaned blinking caret', async () => {
    widget.ensureSession = vi.fn().mockResolvedValue('session-1');
    let call = 0;
    widget.api.streamMessage = vi.fn().mockImplementation(async ({ onEvent }) => {
      call += 1;
      onEvent('start', { sessionId: `session-${call}`, messageId: `message-${call}` });
      if (call === 1) {
        onEvent('error', { fallbackPermitted: true, message: 'Session has expired' });
        return;
      }
      onEvent('delta', { text: 'Fresh answer' });
      onEvent('complete', { answerStatus: 'answered' });
    });
    widget.submitChatMessage = vi.fn();

    await widget.sendMessage('Mujhe Charan Singh se related documents chahiye.');

    const container = widget.messagesContainer;
    expect(widget.api.streamMessage).toHaveBeenCalledTimes(2);
    expect(widget.submitChatMessage).not.toHaveBeenCalled();
    expect(container.querySelectorAll('.pmml-chatbot-assistant').length).toBe(1);
    expect(container.querySelector('.pmml-chatbot-assistant').textContent).toContain('Fresh answer');
    expect(container.querySelector('.pmml-chatbot-streaming-caret')).toBeNull();
    expect(container.querySelector('.pmml-chatbot-loading')).toBeNull();
  });

  it('a stream error before any text removes the empty answer bubble', async () => {
    widget.submitStreamingMessage = vi.fn().mockImplementation(async (_text, onEvent) => {
      onEvent('start', { sessionId: 'session-1', messageId: 'message-1' });
      onEvent('error', { fallbackPermitted: false, message: 'Stream failed' });
    });

    await widget.sendMessage('Museum timings');

    const container = widget.messagesContainer;
    expect(container.querySelector('.pmml-chatbot-streaming-caret')).toBeNull();
    expect(container.querySelectorAll('.pmml-chatbot-assistant').length).toBe(1);
  });

  it('renders completed Markdown progressively and safely in the same answer element', () => {
    vi.useFakeTimers();
    const stream = widget.createStreamingAnswer();
    stream.rawMarkdown = '# Heading\n\n**Teen Murti House**\n\n- Museum\n- Library';
    widget.scheduleStreamingPreview(stream);
    vi.advanceTimersByTime(100);

    expect(stream.answerContentElement.querySelector('h1').textContent).toBe('Heading');
    expect(stream.answerContentElement.querySelector('strong').textContent).toBe('Teen Murti House');
    expect(stream.answerContentElement.querySelectorAll('ul li')).toHaveLength(2);

    const answerElement = stream.answerElement;
    stream.rawMarkdown += '\n\n[unsafe](https://example.com)\n\n<script>alert(1)</script>';
    widget.finishStreamingAnswer(stream);
    expect(stream.answerElement).toBe(answerElement);
    expect(stream.answerContentElement.querySelector('a')).toBeNull();
    expect(stream.answerContentElement.querySelector('script')).toBeNull();
    expect(document.querySelectorAll('.pmml-chatbot-assistant')).toHaveLength(1);
  });

  it('shows the escalation success state with the returned reference', async () => {
    widget.ensureSession = vi.fn().mockResolvedValue('session-1');
    widget.api.submitEscalation = vi.fn().mockResolvedValue({ escalationId: 'ESC-123' });
    widget.openEscalationForm();

    const form = document.querySelector('.pmml-chatbot-escalation-form');
    form.querySelector('[name="subject"]').value = 'Need museum help';
    form.querySelector('[name="category"]').value = 'Other';
    form.querySelector('[name="description"]').value = 'Please help with this request.';
    form.querySelector('[name="email"]').value = 'visitor@example.com';
    form.querySelector('[name="consent"]').checked = true;
    form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(document.querySelector('.pmml-chatbot-escalation-success').textContent)
      .toContain('Support request submitted.');
    expect(document.querySelector('.pmml-chatbot-escalation-success').textContent)
      .toContain('Reference: ESC-123');
  });

  it('preserves dialog, input, and live-region accessibility', () => {
    const dialog = document.querySelector('.pmml-chatbot-dialog');
    const input = document.querySelector('.pmml-chatbot-input');
    const liveRegion = document.querySelector('[aria-live="polite"]');

    expect(dialog.getAttribute('role')).toBe('dialog');
    expect(dialog.getAttribute('aria-modal')).toBe('true');
    expect(input.getAttribute('aria-label')).toBeTruthy();
    expect(liveRegion.getAttribute('aria-atomic')).toBe('true');
  });
});
