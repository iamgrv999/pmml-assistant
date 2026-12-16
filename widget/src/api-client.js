const MAX_RETRIES = 2;
const RETRY_DELAY_MS = 1000;



export class ApiError extends Error {
  constructor(message, status, body = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.body = body;
  }
}

export class ApiClient {
  constructor(baseUrl) {
    this.baseUrl = baseUrl.replace(/\/$/, '');
  }

  async _fetch(path, options = {}) {
    let retries = 0;
    while (true) {
      try {
        const response = await fetch(`${this.baseUrl}${path}`, {
          ...options,
          headers: {
            'Content-Type': 'application/json',
            ...(options.headers || {})
          }
        });
        
        if (!response.ok) {
          let errorBody = null;

          try {
            errorBody = await response.json();
          } catch {
            errorBody = await response.text();
          }

          throw new ApiError(
            `API request failed with status ${response.status}`,
            response.status,
            errorBody,
          );
        }
        
        return await response.json();
      } catch (error) {
        if (error instanceof ApiError) {
          throw error;
        }

        if (retries >= MAX_RETRIES) {
          throw new Error(
            `Network error after ${MAX_RETRIES} retries: ${error.message}`
          );
        }

        retries += 1;

        await new Promise((resolve) => {
          setTimeout(resolve, RETRY_DELAY_MS);
        });
      }
    }
  }

  async createSession({ visitorId, language, pageUrl, pageTitle }) {
    return this._fetch('/api/v1/sessions', {
      method: 'POST',
      body: JSON.stringify({ visitorId, language, pageUrl, pageTitle })
    });
  }

  async sendMessage({ sessionId, message, language, pageContext }) {
    return this._fetch('/api/v1/chat', {
      method: 'POST',
      body: JSON.stringify({
        sessionId,
        message,
        language,
        pageContext
      })
    });
  }

  async streamMessage({ sessionId, message, language, pageContext, signal, onEvent }) {
    const response = await fetch(`${this.baseUrl}/api/v1/chat/stream`, {
      method: 'POST',
      signal,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sessionId, message, language, pageContext }),
    });
    if (!response.ok) {
      let body = null;
      try { body = await response.json(); } catch { body = await response.text(); }
      throw new ApiError(`API request failed with status ${response.status}`, response.status, body);
    }
    if (!response.body) throw new Error('Streaming response is unavailable');

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    const dispatch = (block) => {
      const eventLine = block.split('\n').find((line) => line.startsWith('event:'));
      const dataLines = block.split('\n').filter((line) => line.startsWith('data:'));
      if (!eventLine || dataLines.length === 0) return;
      const event = eventLine.slice(6).trim();
      const data = JSON.parse(dataLines.map((line) => line.slice(5).trim()).join('\n'));
      onEvent(event, data);
    };

    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
      const blocks = buffer.split(/\r?\n\r?\n/);
      buffer = blocks.pop() || '';
      blocks.forEach(dispatch);
      if (done) break;
    }
    if (buffer.trim()) dispatch(buffer);
  }

  async submitEscalation(payload) {
    return this._fetch('/api/v1/escalations', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  }

  async submitFeedback(payload) {
    return this._fetch('/api/v1/feedback', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  }

  async deleteSession(sessionId) {
    return this._fetch(`/api/v1/sessions/${sessionId}`, {
      method: 'DELETE'
    });
  }
}
