import { describe, it, expect, vi, beforeEach } from 'vitest';
import { ApiClient } from '../src/api-client.js';

describe('ApiClient', () => {
  let api;

  beforeEach(() => {
    global.fetch = vi.fn();
    api = new ApiClient('http://localhost');
  });

  it('sends createSession payload', async () => {
    global.fetch.mockResolvedValueOnce({ ok: true, json: () => Promise.resolve({ id: '123' }) });
    const res = await api.createSession({ visitorId: 'v1', language: 'en', pageUrl: 'url', pageTitle: 'title' });
    expect(res.id).toBe('123');
    expect(fetch).toHaveBeenCalledWith('http://localhost/api/v1/sessions', expect.any(Object));
  });

  it('retries on network error', async () => {
    global.fetch.mockRejectedValueOnce(new TypeError('Network Error'))
      .mockResolvedValueOnce({ ok: true, json: () => Promise.resolve({ success: true }) });
    const res = await api.deleteSession('123');
    expect(res.success).toBe(true);
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it('does not retry on 4xx error', async () => {
    global.fetch.mockResolvedValueOnce({ ok: false, status: 400, text: () => Promise.resolve('Bad Request') });
    await expect(api.deleteSession('123')).rejects.toThrow(/API request failed with status 400/);
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});
