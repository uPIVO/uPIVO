import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, apiRequest, isAbortError } from '../client';

describe('apiRequest abort handling', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('rethrows DOMException AbortError without wrapping it in ApiError', async () => {
    const abortError = new DOMException('The operation was aborted.', 'AbortError');
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockRejectedValueOnce(abortError);

    const controller = new AbortController();
    controller.abort();

    const caught = await apiRequest('/api/feed', {
      signal: controller.signal,
    }).catch((err: unknown) => err);

    expect(fetchSpy).toHaveBeenCalledWith(
      '/api/feed',
      expect.objectContaining({ signal: controller.signal }),
    );
    expect(caught).toBe(abortError);
    expect(caught).not.toBeInstanceOf(ApiError);
    expect(isAbortError(caught)).toBe(true);
  });

  it('wraps non-abort network errors into ApiError(0)', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValueOnce(
      new TypeError('Failed to fetch'),
    );

    const caught = await apiRequest('/api/feed').catch((err: unknown) => err);

    expect(caught).toBeInstanceOf(ApiError);
    expect((caught as ApiError).status).toBe(0);
    expect(isAbortError(caught)).toBe(false);
  });
});
