import { t, changeLanguage } from './i18n.js';
import { ApiClient, ApiError } from './api-client.js';
import { getOrCreateVisitorId, getSessionId, setSessionId, clearSession } from './session.js';
import { trapFocus, createLiveRegion, manageFocusOnOpen } from './accessibility.js';
import { safeText, createSafeLink, renderMarkdown, validateUrl } from './sanitization.js';
import { createEscalationForm } from './escalation-form.js';
import './styles.css';

const PMML_ICON_SVG = `<svg class="pmml-chatbot-icon" viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 11.5a8.5 8.5 0 0 1-8.5 8.5c-1.6 0-3.1-.4-4.4-1.2L4 20l1.2-3.9A8.48 8.48 0 0 1 4 11.5 8.5 8.5 0 0 1 12.5 3a8.5 8.5 0 0 1 8.5 8.5z"/><path d="M7.5 9.5l5-3 5 3"/><path d="M8.5 10v4"/><path d="M12.5 10v4"/><path d="M16.5 10v4"/><path d="M7.5 14h10"/></svg>`;

function isExpiredSessionError(error) {
  if (!(error instanceof ApiError)) {
    return false;
  }

  const body = error.body;

  if (
    typeof body === "object" &&
    body &&
    typeof body.detail === "string" &&
    body.detail.toLowerCase().includes("session")
  ) {
    return true;
  }

  return error.status === 404 || error.status === 409;
}

export function filterValidSources(sources) {
  if (!Array.isArray(sources)) return [];
  const seen = new Set();
  const valid = [];

  sources.forEach((source) => {
    if (!source || typeof source !== 'object') return;
    const url = validateUrl(source.url);
    if (!url) return;

    const title = typeof source.title === 'string' && source.title.trim() ? source.title.trim() : 'Official PMML source';

    const normKey = url.toLowerCase().trim();
    if (seen.has(normKey)) return;
    seen.add(normKey);

    valid.push({
      title,
      url,
      excerpt: typeof source.excerpt === 'string' && source.excerpt.trim() ? source.excerpt.trim() : null,
      sourceType: source.sourceType || source.source_type || null,
    });
  });

  return valid.slice(0, 3);
}

export function renderSourcesSection(parentContainer, rawSources) {
  const sources = filterValidSources(rawSources);
  if (sources.length === 0) return;

  const sourcesSection = document.createElement('section');
  sourcesSection.className = 'pmml-chatbot-sources-section';

  const uniquePanelId = `pmml-chatbot-sources-${Date.now()}-${Math.random().toString(36).slice(2)}`;
  const countText = sources.length > 1 ? ` (${sources.length})` : '';

  const sourcesToggle = document.createElement('button');
  sourcesToggle.type = 'button';
  sourcesToggle.className = 'pmml-chatbot-sources-toggle';
  sourcesToggle.setAttribute('aria-expanded', 'false');
  sourcesToggle.setAttribute('aria-controls', uniquePanelId);

  const toggleLabel = document.createElement('span');
  toggleLabel.className = 'pmml-chatbot-sources-toggle-label';
  safeText(toggleLabel, `Sources${countText}`);
  sourcesToggle.appendChild(toggleLabel);

  const chevron = document.createElement('span');
  chevron.className = 'pmml-chatbot-sources-chevron';
  chevron.innerHTML = `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>`;
  sourcesToggle.appendChild(chevron);

  const sourcesList = document.createElement('ul');
  sourcesList.id = uniquePanelId;
  sourcesList.className = 'pmml-chatbot-sources-list';
  sourcesList.hidden = true;

  sources.forEach((source) => {
    const item = document.createElement('li');
    item.className = 'pmml-chatbot-source-card';

    const cardHeader = document.createElement('div');
    cardHeader.className = 'pmml-chatbot-source-card-header';

    const titleEl = document.createElement('span');
    titleEl.className = 'pmml-chatbot-source-title';
    safeText(titleEl, source.title);
    cardHeader.appendChild(titleEl);

    if (source.url) {
      const isDoc = (source.sourceType && /pdf|doc|docx|file/i.test(source.sourceType)) || source.url.toLowerCase().endsWith('.pdf');
      const actionLabelText = isDoc ? 'Open official document' : 'Open official page';

      const link = createSafeLink(`${actionLabelText} ↗`, source.url, {
        className: 'pmml-chatbot-source-card-link',
      });
      if (link) {
        link.setAttribute('target', '_blank');
        link.setAttribute('rel', 'noopener noreferrer');
        link.setAttribute('aria-label', `${actionLabelText}: ${source.title}`);
        cardHeader.appendChild(link);
      }
    }
    item.appendChild(cardHeader);

    if (source.excerpt) {
      const excerptEl = document.createElement('p');
      excerptEl.className = 'pmml-chatbot-source-excerpt';
      safeText(excerptEl, source.excerpt);
      item.appendChild(excerptEl);
    }

    sourcesList.appendChild(item);
  });

  sourcesToggle.addEventListener('click', (e) => {
    e.preventDefault();
    const isExpanded = sourcesToggle.getAttribute('aria-expanded') === 'true';
    sourcesToggle.setAttribute('aria-expanded', String(!isExpanded));
    sourcesList.hidden = isExpanded;
  });

  sourcesSection.appendChild(sourcesToggle);
  sourcesSection.appendChild(sourcesList);
  parentContainer.appendChild(sourcesSection);
}

export class Widget {
  constructor(config) {
    this.config = config;
    this.api = new ApiClient(config.apiBaseUrl);
    this.container = null;
    this.dialog = null;
    this.messagesContainer = null;
    this.welcomePanel = null;
    this.isOpen = false;
    this.isSending = false;
    this.shouldAutoScroll = true;
    this.debug = config.debug === true || config.PMML_CHATBOT_DEBUG === true || config.PMML_CHATBOT_DEBUG === 'true';
    this.streamRenderDelay = 100;
    this.cleanupFocus = null;
    this.announce = null;
    this.escalationPrompt = null;
    this.activeAbortController = null;
  }

  mount() {
    this.container = document.createElement('div');
    this.container.className = 'pmml-chatbot-container';
    this.container.style.setProperty('--primary-color', this.config.primaryColor || '#052356');
    this.container.style.setProperty('--accent-color', this.config.accentColor || '#f37021');

    this.createLauncher();
    this.announce = createLiveRegion(this.container);
    this.createDialog();
    document.body.appendChild(this.container);
  }

  createLauncher() {
    this.launcher = document.createElement('button');
    this.launcher.className = 'pmml-chatbot-launcher';
    this.launcher.setAttribute('aria-label', 'Open PMML Assistant');
    this.launcher.innerHTML = PMML_ICON_SVG;

    this.launcher.addEventListener('click', () => {
      this.isOpen ? this.close() : this.open();
    });

    this.container.appendChild(this.launcher);
  }

  createDialog() {
    this.dialog = document.createElement('div');
    this.dialog.className = 'pmml-chatbot-dialog';
    this.dialog.setAttribute('role', 'dialog');
    this.dialog.setAttribute('aria-modal', 'true');
    this.dialog.setAttribute('aria-label', this.config.title || 'PMML Assistant');
    this.dialog.style.display = 'none';

    // Header
    const header = document.createElement('div');
    header.className = 'pmml-chatbot-header';

    const headingGroup = document.createElement('div');
    const titleRow = document.createElement('div');
    titleRow.className = 'pmml-chatbot-header-title-row';

    const headerMark = document.createElement('span');
    headerMark.className = 'pmml-chatbot-header-mark';
    headerMark.innerHTML = `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 11.5a8.5 8.5 0 0 1-8.5 8.5c-1.6 0-3.1-.4-4.4-1.2L4 20l1.2-3.9A8.48 8.48 0 0 1 4 11.5 8.5 8.5 0 0 1 12.5 3a8.5 8.5 0 0 1 8.5 8.5z"/><path d="M7.5 9.5l5-3 5 3"/><path d="M8.5 10v4"/><path d="M12.5 10v4"/><path d="M16.5 10v4"/><path d="M7.5 14h10"/></svg>`;
    titleRow.appendChild(headerMark);

    const title = document.createElement('h2');
    safeText(title, t('widget.assistant'));
    titleRow.appendChild(title);
    headingGroup.appendChild(titleRow);

    const subtitle = document.createElement('p');
    safeText(subtitle, 'PMML');
    headingGroup.appendChild(subtitle);
    header.appendChild(headingGroup);

    const languageSelect = document.createElement('select');
    languageSelect.className = 'pmml-chatbot-language-select';

    languageSelect.innerHTML = `
      <option value="en">English</option>
      <option value="hi">हिन्दी</option>
    `;

    languageSelect.value = this.config.language || 'en';

    languageSelect.addEventListener('change', async () => {
      localStorage.setItem(
        'pmml-chatbot-language',
        languageSelect.value
      );

      this.config.language = languageSelect.value;

      await changeLanguage(languageSelect.value);
      clearSession();
      this.clearChat();
      // console.log("LANGUAGE NOW:", languageSelect.value);
      // console.log("TRANSLATED TITLE:", t('widget.welcomeTitle'));
      this.dialog.remove();

      this.createDialog();

      this.open();
    });

    header.appendChild(languageSelect);

    const closeBtn = document.createElement('button');
    closeBtn.className = 'pmml-chatbot-close';
    closeBtn.setAttribute('aria-label', t('widget.close'));
    closeBtn.innerHTML = '✕';
    closeBtn.addEventListener('click', () => this.close());
    header.appendChild(closeBtn);

    this.dialog.appendChild(header);

    // Messages area
    this.messagesContainer = document.createElement('div');
    this.messagesContainer.className = 'pmml-chatbot-messages';
    this.messagesContainer.addEventListener('scroll', () => {
      const distanceFromBottom = this.messagesContainer.scrollHeight - this.messagesContainer.scrollTop - this.messagesContainer.clientHeight;
      this.shouldAutoScroll = distanceFromBottom < 80;
    });
    this.dialog.appendChild(this.messagesContainer);

    // Input area
    this.inputArea = document.createElement('div');
    this.inputArea.className = 'pmml-chatbot-input-area';

    const inputWrapper = document.createElement('div');
    inputWrapper.className = 'pmml-chatbot-input-wrapper';

    const placeholderText = t('widget.placeholder');
    this.input = document.createElement('textarea');
    this.input.className = 'pmml-chatbot-input';
    this.input.setAttribute('placeholder', placeholderText);
    this.input.setAttribute('aria-label', placeholderText);
    this.input.setAttribute('aria-describedby', 'pmml-chatbot-input-hint');
    this.input.rows = 1;
    this.input.maxLength = 2000;

    const adjustInputHeight = () => {
      this.input.style.height = 'auto';
      const newHeight = Math.min(Math.max(this.input.scrollHeight, 44), 112);
      this.input.style.height = `${newHeight}px`;
      if (this.input.scrollHeight > 112) {
        this.input.style.overflowY = 'auto';
      } else {
        this.input.style.overflowY = 'hidden';
      }
    };

    this.input.addEventListener('input', adjustInputHeight);

    this.input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        this.sendMessage(this.input.value);
      }
    });

    const sendBtn = document.createElement('button');
    sendBtn.type = 'button';
    sendBtn.className = 'pmml-chatbot-send';
    sendBtn.setAttribute('aria-label', t('widget.send'));
    sendBtn.innerHTML = '➤';
    sendBtn.addEventListener('click', () => this.sendMessage(this.input.value));

    inputWrapper.appendChild(this.input);
    inputWrapper.appendChild(sendBtn);
    this.inputArea.appendChild(inputWrapper);

    const inputHint = document.createElement('span');
    inputHint.id = 'pmml-chatbot-input-hint';
    inputHint.className = 'pmml-chatbot-input-hint';
    safeText(inputHint, t('widget.inputHint'));
    this.inputArea.appendChild(inputHint);

    this.dialog.appendChild(this.inputArea);

    this.container.appendChild(this.dialog);

    this.createWelcomeCard();

    this.dialog.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') this.close();
    });
  }

  createWelcomeCard() {
    if (this.welcomePanel) {
      this.welcomePanel.remove();
      this.welcomePanel = null;
    }

    this.welcomePanel = document.createElement('section');
    this.welcomePanel.className = 'pmml-chatbot-welcome-panel';

    const title = document.createElement('h3');
    safeText(title, t('widget.welcomeTitle'));
    this.welcomePanel.appendChild(title);

    const desc = document.createElement('p');
    safeText(
      desc,
      t('widget.welcomeDescription')
    );
    this.welcomePanel.appendChild(desc);

    const grid = document.createElement('div');
    grid.className = 'pmml-chatbot-quick-queries';

    const quickQueries =
      this.config.language === 'hi'
        ? [
            {
              label: t('widget.planVisit'),
              query: 'PMML की यात्रा की योजना बनाने में मेरी सहायता करें।'
            },
            {
              label: t('widget.explorePrimeMinisters'),
              query: 'PMML में प्रदर्शित भारत के प्रधानमंत्रियों के बारे में बताइए।'
            },
            {
              label: t('widget.libraryArchives'),
              query: 'PMML के पुस्तकालय और अभिलेखागार में कौन-कौन से शोध संसाधन उपलब्ध हैं?'
            },
            {
              label: t('widget.researchFellowships'),
              query: 'PMML कौन-कौन से शोध एवं फेलोशिप अवसर प्रदान करता है?'
            }
          ]
        : [
            {
              label: t('widget.planVisit'),
              query: 'Help me plan a visit to PMML.'
            },
            {
              label: t('widget.explorePrimeMinisters'),
              query: 'Tell me about the Prime Ministers represented at PMML.'
            },
            {
              label: t('widget.libraryArchives'),
              query: 'What research resources are available in the PMML Library and Archives?'
            },
            {
              label: t('widget.researchFellowships'),
              query: 'What research and fellowship opportunities does PMML offer?'
            }
          ];

    quickQueries.forEach(({ label, query }) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'pmml-chatbot-quick-query-btn';
      safeText(btn, label);
      btn.addEventListener('click', (e) => {
        e.preventDefault();
        this.sendMessage(query);
      });
      grid.appendChild(btn);
    });

    this.welcomePanel.appendChild(grid);

    const footerText = document.createElement('p');
    footerText.className = 'pmml-chatbot-welcome-footer';
    safeText(footerText, t('widget.welcomeFooter'));
    this.welcomePanel.appendChild(footerText);

    this.messagesContainer.appendChild(this.welcomePanel);
  }

  open() {
    this.isOpen = true;
    this.dialog.style.display = 'flex';
    this.launcher.setAttribute('aria-expanded', 'true');
    this.launcher.setAttribute('aria-label', 'Close PMML Assistant');
    this.cleanupFocus = manageFocusOnOpen(this.dialog, this.launcher);
    const trapCleanup = trapFocus(this.dialog);
    this.focusTrapCleanup = trapCleanup;
  }

  close() {
    this.isOpen = false;
    this.dialog.style.display = 'none';
    this.launcher.setAttribute('aria-expanded', 'false');
    this.launcher.setAttribute('aria-label', 'Open PMML Assistant');
    if (this.cleanupFocus) this.cleanupFocus();
    if (this.focusTrapCleanup) this.focusTrapCleanup();
  }

  addMessage(text, role, sources = [], actions = []) {
    const msgEl = document.createElement('div');
    msgEl.className = `pmml-chatbot-message pmml-chatbot-${role}`;
    const textEl = document.createElement('div');
    textEl.className = 'pmml-chatbot-bubble';
    if (role === 'assistant') {
      renderMarkdown(textEl, text);
    } else {
      safeText(textEl, text);
    }
    msgEl.appendChild(textEl);

    if (role === 'assistant' && Array.isArray(actions) && actions.length > 0) {
      const actionsSection = document.createElement('div');
      actionsSection.className = 'pmml-chatbot-actions';
      actions.forEach((action) => {
        const actionUrl = validateUrl(action?.url);
        if (!actionUrl || typeof action?.label !== 'string') return;
        const actionLink = createSafeLink(`${action.label} ↗`, actionUrl, {
          className: 'pmml-chatbot-action-link',
        });
        actionLink.setAttribute('aria-label', `${action.label}, opens in a new tab`);
        actionsSection.appendChild(actionLink);
      });
      if (actionsSection.childElementCount > 0) msgEl.appendChild(actionsSection);
    }

    // if (role === 'assistant' && Array.isArray(sources) && sources.length > 0) {
    //   renderSourcesSection(msgEl, sources);
    // }

    if (role === 'assistant' && text) {
      this.renderFeedbackControls(msgEl);
    }

    this.messagesContainer.appendChild(msgEl);
    this.scrollToBottom();
    if (role === 'assistant') {
      if (text) this.announce(text);
    }
    return { msgEl, textEl };
  }

  setLoading(isLoading) {
    if (isLoading) {
      if (this.loadingEl) return;
      this.loadingEl = document.createElement('div');
      this.loadingEl.className = 'pmml-chatbot-message pmml-chatbot-assistant pmml-chatbot-loading';
      const loadingBubble = document.createElement('div');
      loadingBubble.className = 'pmml-chatbot-dots pmml-chatbot-loading-text';
      safeText(loadingBubble, 'PMML Assistant is typing');
      this.loadingEl.appendChild(loadingBubble);
      this.messagesContainer.appendChild(this.loadingEl);
      this.scrollToBottom();
    } else if (this.loadingEl) {
      this.loadingEl.remove();
      this.loadingEl = null;
    }
  }

  scrollToBottom() {
    if (this.shouldAutoScroll) {
      this.messagesContainer.scrollTop = this.messagesContainer.scrollHeight;
    }
  }

  createStreamingAnswer() {
    const answer = this.addMessage('', 'assistant');
    answer.msgEl.classList.add('pmml-chatbot-streaming');
    answer.textEl.classList.add('pmml-chatbot-answer-content');
    const caret = document.createElement('span');
    caret.className = 'pmml-chatbot-streaming-caret';
    caret.setAttribute('aria-hidden', 'true');
    answer.textEl.appendChild(caret);
    return {
      ...answer,
      answerElement: answer.msgEl,
      answerContentElement: answer.textEl,
      rawMarkdown: '',
      renderTimer: null,
      lastRendered: '',
      completed: false,
      caret,
    };
  }

  renderStreamingPreview(stream) {
    const wasFollowing = this.shouldAutoScroll;
    const scrollTop = this.messagesContainer.scrollTop;
    const scrollHeight = this.messagesContainer.scrollHeight;
    renderMarkdown(stream.answerContentElement, stream.rawMarkdown);
    stream.answerContentElement.appendChild(stream.caret);
    stream.lastRendered = stream.rawMarkdown;
    if (!wasFollowing) {
      this.messagesContainer.scrollTop = scrollTop;
    } else if (this.messagesContainer.scrollHeight !== scrollHeight) {
      this.scrollToBottom();
    }
  }

  scheduleStreamingPreview(stream) {
    if (stream.renderTimer !== null) return;
    stream.renderTimer = window.setTimeout(() => {
      stream.renderTimer = null;
      if (!stream.completed) this.renderStreamingPreview(stream);
    }, this.streamRenderDelay);
  }

  flushStreamingPreview(stream) {
    if (stream.renderTimer !== null) {
      window.clearTimeout(stream.renderTimer);
      stream.renderTimer = null;
    }
    this.renderStreamingPreview(stream);
  }

  finishStreamingAnswer(stream) {
    stream.completed = true;
    this.flushStreamingPreview(stream);
    stream.caret.remove();
    stream.answerElement.classList.remove('pmml-chatbot-streaming');
  }

  async ensureSession() {
    let sessionId = getSessionId();

    if (sessionId) {
      return sessionId;
    }

    const visitorId = getOrCreateVisitorId();

    const session = await this.api.createSession({
      visitorId,
      language: this.config.language,
      pageUrl: window.location.href,
      pageTitle: document.title,
    });

    if (!session?.sessionId) {
      throw new Error('Session creation returned an invalid response');
    }

    sessionId = session.sessionId;
    setSessionId(sessionId);

    return sessionId;
  }

  async submitChatMessage(text, allowSessionRetry = true) {
    const sessionId = await this.ensureSession();

    try {
      return await this.api.sendMessage({
        sessionId,
        message: text,
        language: this.config.language,
        pageContext: {
          url: window.location.href,
          title: document.title,
        },
      });
    } catch (error) {
      if (
        allowSessionRetry &&
        isExpiredSessionError(error)
      ) {
        clearSession();

        return this.submitChatMessage(text, false);
      }

      throw error;
    }
  }

  debugLog(message, details = {}) {
    if (!this.debug || typeof console === 'undefined') return;
    console.debug(`[PMML chatbot] ${message}`, details);
  }

  async submitStreamingMessage(text, onEvent, allowSessionRetry = true) {
    const sessionId = await this.ensureSession();
    this.debugLog('request path selected', { path: '/api/v1/chat/stream', attempt: allowSessionRetry ? 1 : 2 });
    try {
      return await this.api.streamMessage({
        sessionId,
        message: text,
        language: this.config.language,
        pageContext: { url: window.location.href, title: document.title },
        signal: this.activeAbortController.signal,
        onEvent,
      });
    } catch (error) {
      if (allowSessionRetry && isExpiredSessionError(error)) {
        clearSession();
        return this.submitStreamingMessage(text, onEvent, false);
      }
      throw error;
    }
  }

  async sendMessage(text) {
    if (!text.trim() || this.isSending) return;

    if (this.welcomePanel) {
      this.welcomePanel.remove();
      this.welcomePanel = null;
    }

    this.addMessage(text, 'user');
    this.input.value = '';
    this.input.style.height = '';
    this.input.style.overflowY = 'hidden';
    this.isSending = true;
    this.setLoading(true);
    this.activeAbortController = new AbortController();
    let partialOutput = false;
    let streamStarted = false;
    let completed = false;
    let assistantBubble = null;
    let streamedActions = [];
    let streamedSources = [];
    let fallbackPermitted = false;
    let fallbackUsed = false;
    this.shouldAutoScroll = true;

    // An answer bubble created on "start" but never filled (for example when the
    // backend reports an expired session and the request is retried) must not stay
    // on screen with a blinking caret next to the retried answer.
    const discardEmptyBubble = () => {
      if (assistantBubble && !partialOutput) {
        if (assistantBubble.renderTimer !== null) window.clearTimeout(assistantBubble.renderTimer);
        assistantBubble.msgEl.remove();
        assistantBubble = null;
        streamStarted = false;
      }
    };

    try {
      await this.submitStreamingMessage(text, (event, data) => {
        if (event === 'start') {
          streamStarted = true;
          this.setLoading(false);
          if (this.loadingEl) {
            this.loadingEl.remove();
            this.loadingEl = null;
          }
          if (!assistantBubble) assistantBubble = this.createStreamingAnswer();
        } else if (event === 'delta' && assistantBubble) {
          partialOutput = true;
          this.debugLog('first delta received', { received: true });
          if (this.loadingEl) {
              this.loadingEl.remove();
              this.loadingEl = null;
          }
          this.setLoading(false);
          assistantBubble.rawMarkdown += data.text || '';
          this.scheduleStreamingPreview(assistantBubble);
        } else if (event === 'actions') {
          streamedActions = Array.isArray(data.actions) ? data.actions : [];
        } else if (event === 'sources') {
          // streamedSources = Array.isArray(data.sources) ? data.sources : [];
        } else if (event === 'complete' && assistantBubble) {
          completed = true;
          this.finishStreamingAnswer(assistantBubble);
          this.appendResponseExtras(assistantBubble.msgEl, streamedActions, streamedSources);
          if (data.escalation?.recommended) this.showEscalationPrompt();
          this.announce(assistantBubble.rawMarkdown);
          this.debugLog('stream completed', { status: data.answerStatus || 'answered' });
        } else if (event === 'error') {
          // console.log("STREAM ERROR EVENT", data);
          fallbackPermitted = data.fallbackPermitted === true && !partialOutput;
          if (
            typeof data.message === "string" &&
            data.message.toLowerCase().includes("session")
        ) {
            // The request is retried with a new session: drop the empty bubble and
            // keep a single typing indicator visible while the retry runs.
            discardEmptyBubble();
            this.setLoading(true);
            throw new ApiError(
            data.message,
            409,
            { detail: data.message }
            );
            }
          throw new Error(data.message || 'Stream failed');
        }
      });
      if (!completed && !partialOutput && !streamStarted) throw new Error('Stream did not start');
    } catch (error) {
      if (!partialOutput && !completed && fallbackPermitted && !fallbackUsed) {
        this.setLoading(false);
        if (this.loadingEl) {
        this.loadingEl.remove();
        this.loadingEl = null;
        }

        if (assistantBubble?.msgEl) {
          assistantBubble.msgEl.remove();
          assistantBubble = null;
        }
        fallbackUsed = true;
        this.debugLog('non-streaming fallback selected', { path: '/api/v1/chat', attempt: 1 });
        // if (assistantBubble?.msgEl) assistantBubble.msgEl.remove();
        try {
          const response = await this.submitChatMessage(text, false);
          this.addMessage(response.answer, 'assistant', response.sources, response.actions);
          if (response.escalation?.recommended) this.showEscalationPrompt();
          this.debugLog('fallback completed', { status: response.status || 'answered' });
        } catch {
          this.addMessage(t('widget.error'), 'assistant');
        }
      } else if (!completed) {
        if (partialOutput && assistantBubble?.textEl) {
          this.finishStreamingAnswer(assistantBubble);
          // if (streamedSources.length > 0) {
          //   renderSourcesSection(assistantBubble.msgEl, streamedSources);
          // }
          const notice = document.createElement('p');
          notice.className = 'pmml-chatbot-interruption-notice';
          safeText(notice, 'The response was interrupted. Please try again if you need the complete answer.');
          assistantBubble.msgEl.appendChild(notice);
          this.announce('The response was interrupted. Please try again if you need the complete answer.');
        } else {
          discardEmptyBubble();
          this.addMessage(t('widget.error'), 'assistant');
        }
        this.debugLog('stream completed', { status: 'failed' });
      }
    } finally {
      this.setLoading(false);
      this.activeAbortController = null;
      this.isSending = false;
      this.input.focus();
    }
  }

  appendResponseExtras(messageElement, actions, sources) {
    if (actions.length > 0) {
      const actionsSection = document.createElement('div');
      actionsSection.className = 'pmml-chatbot-actions';
      actions.forEach((action) => {
        if (!action || typeof action?.label !== 'string') return;

        if (action.type === 'escalation') {
          const actionButton = document.createElement('button');
          actionButton.type = 'button';
          actionButton.className = 'pmml-chatbot-action-link';
          safeText(actionButton, action.label);
          actionButton.addEventListener('click', () => this.openEscalationForm());
          actionsSection.appendChild(actionButton);
        } else {
          const actionUrl = validateUrl(action?.url);
          if (!actionUrl) return;
          const actionLink = createSafeLink(`${action.label} ↗`, actionUrl, {
            className: 'pmml-chatbot-action-link',
          });
          actionLink.setAttribute('aria-label', `${action.label}, opens in a new tab`);
          actionsSection.appendChild(actionLink);
        }
      });
      if (actionsSection.childElementCount > 0) messageElement.appendChild(actionsSection);
    }

    // if (sources.length > 0) {
    //   renderSourcesSection(messageElement, sources);
    // }

    this.renderFeedbackControls(messageElement);

    this.scrollToBottom();
  }

  renderFeedbackControls(messageElement) {
    if (messageElement.querySelector('.pmml-chatbot-feedback')) return;

    const feedbackContainer = document.createElement('div');
    feedbackContainer.className = 'pmml-chatbot-feedback';

    const helpfulBtn = document.createElement('button');
    helpfulBtn.type = 'button';
    helpfulBtn.className = 'pmml-chatbot-feedback-btn';
    safeText(helpfulBtn, '👍 Helpful');
    helpfulBtn.addEventListener('click', () => {
      feedbackContainer.style.display = 'none';
    });

    const needHelpBtn = document.createElement('button');
    needHelpBtn.type = 'button';
    needHelpBtn.className = 'pmml-chatbot-feedback-btn';
    safeText(needHelpBtn, '👎 Need Help');
    needHelpBtn.addEventListener('click', () => {
      this.openEscalationForm();
    });

    feedbackContainer.appendChild(helpfulBtn);
    feedbackContainer.appendChild(needHelpBtn);
    messageElement.appendChild(feedbackContainer);
  }

  clearChat() {
    if (this.activeAbortController) this.activeAbortController.abort();
    clearSession();
    this.messagesContainer.innerHTML = '';
    this.createWelcomeCard();
  }

  showEscalationPrompt() {
    if (this.escalationPrompt) return;

    this.escalationPrompt = document.createElement('section');
    this.escalationPrompt.className = 'pmml-chatbot-escalation-prompt';
    this.escalationPrompt.setAttribute('aria-live', 'polite');

    const message = document.createElement('p');
    safeText(message, "Couldn't find the required information.");
    this.escalationPrompt.appendChild(message);

    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'pmml-chatbot-support-button';
    safeText(button, 'Contact PMML Support');
    button.addEventListener('click', () => this.openEscalationForm());
    this.escalationPrompt.appendChild(button);

    this.messagesContainer.appendChild(this.escalationPrompt);
    this.scrollToBottom();
  }

  openEscalationForm() {
    if (this.escalationPrompt) this.escalationPrompt.remove();
    this.escalationPrompt = null;

    const formContainer = document.createElement('div');
    formContainer.className = 'pmml-chatbot-escalation-container';
    this.messagesContainer.appendChild(formContainer);

    const form = createEscalationForm(formContainer, {
      onCancel: () => {
        formContainer.remove();
        this.showEscalationPrompt();
      },
      onSubmit: async (data) => {
        const response = await this.api.submitEscalation({
          sessionId: await this.ensureSession(),
          subject: data.subject,
          category: data.category,
          description: data.description,
          contactEmail: data.email || null,
          contactPhone: data.phone || null,
          includeTranscript: data.includeTranscript,
          privacyConsent: data.consent,
        });
        form.element.remove();
        const success = document.createElement('div');
        success.className = 'pmml-chatbot-escalation-success';
        success.setAttribute('role', 'status');
        const successText = document.createElement('p');
        safeText(successText, 'Support request submitted.');
        success.appendChild(successText);
        const reference = document.createElement('p');
        safeText(reference, `Reference: ${response.escalationId || 'Unavailable'}`);
        success.appendChild(reference);
        formContainer.appendChild(success);
        this.announce('Support request submitted.');
        this.scrollToBottom();
      },
    });
    formContainer._escalationForm = form;
    this.scrollToBottom();
  }

  destroy() {
    if (this.activeAbortController) this.activeAbortController.abort();
    if (this.container) {
      this.container.remove();
    }
  }
}
