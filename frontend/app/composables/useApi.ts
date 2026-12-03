import { normalizeOrganizationId, isSafeCsrfToken } from '~/utils/validation';

const SAFE_RETRY_STATUS_CODES = [408, 425, 429, ...Array.from({ length: 100 }, (_, index) => 500 + index)];

function readCookieValue(cookieHeader: string | undefined, name: string): string | null {
  if (!cookieHeader) return null;
  const encodedName = `${name}=`;
  const rawValue = cookieHeader.split(';').map((part) => part.trim()).find((part) => part.startsWith(encodedName));
  if (!rawValue) return null;
  try {
    const value = decodeURIComponent(rawValue.slice(encodedName.length));
    return isSafeCsrfToken(value) ? value : null;
  } catch {
    return null;
  }
}

function isCsrfRejection(error: unknown): boolean {
  const failure = error as { statusCode?: number; data?: { detail?: unknown } } | null;
  return failure?.statusCode === 403 && failure.data?.detail === 'Token CSRF inválido';
}

export function useApi() {
  const config = useRuntimeConfig();
  const cookieOptions = { sameSite: 'lax' as const, secure: !import.meta.dev, maxAge: 60 * 60 * 24 * 30 };
  const organizationId = useCookie<string | null>('bc_organization_id', cookieOptions);
  if (organizationId.value && !normalizeOrganizationId(organizationId.value)) organizationId.value = null;

  const csrfCookieName = String(config.public.csrfCookieName || 'bc_csrf_token');
  const csrfHeaderName = String(config.public.csrfHeaderName || 'X-CSRF-Token');
  const csrfResponseHeaderName = String(config.public.csrfResponseHeaderName || csrfHeaderName);

  async function bootstrapCsrf(baseURL: string, incomingCookie?: string): Promise<string | null> {
    const forwardedHeaders = new Headers();
    if (incomingCookie) forwardedHeaders.set('cookie', incomingCookie);
    try {
      const response = await $fetch.raw<{ csrf_token?: unknown }>('/auth/csrf', {
        baseURL,
        credentials: 'include',
        headers: forwardedHeaders,
        timeout: Number(config.public.apiTimeoutMs || 15000),
        retry: 0,
      });
      const token = response._data?.csrf_token;
      if (isSafeCsrfToken(token)) return token;
      const headerToken = response.headers.get(csrfResponseHeaderName);
      return isSafeCsrfToken(headerToken) ? headerToken : null;
    } catch {
      return null;
    }
  }

  function forwardCsrfCookie(headers: Headers, token: string) {
    if (!import.meta.server) return;
    const cookies = (headers.get('cookie') || '')
      .split(';')
      .map((part) => part.trim())
      .filter((part) => part && !part.startsWith(`${csrfCookieName}=`));
    cookies.push(`${csrfCookieName}=${encodeURIComponent(token)}`);
    headers.set('cookie', cookies.join('; '));
  }

  async function request<T>(path: string, options: Parameters<typeof $fetch<T>>[1] = {}) {
    const headers = new Headers(options.headers as HeadersInit | undefined);
    const baseURL = import.meta.server ? (config.apiInternalBase || config.public.apiBase) : config.public.apiBase;
    const validOrganizationId = normalizeOrganizationId(organizationId.value);
    if (validOrganizationId) {
      if (organizationId.value !== validOrganizationId) organizationId.value = validOrganizationId;
      headers.set('X-Organization-ID', validOrganizationId);
    }
    const incomingCookie = import.meta.server ? useRequestHeaders(['cookie']).cookie : undefined;
    if (incomingCookie) headers.set('cookie', incomingCookie);

    const method = String(options.method || 'GET').toUpperCase();
    const isSafeMethod = method === 'GET' || method === 'HEAD';
    function applyCsrf(token: string) {
      headers.set(csrfHeaderName, token);
      forwardCsrfCookie(headers, token);
    }
    if (!isSafeMethod) {
      const cookie = import.meta.server ? incomingCookie : document.cookie;
      const token = readCookieValue(cookie, csrfCookieName) || await bootstrapCsrf(baseURL, incomingCookie);
      if (token) applyCsrf(token);
    }

    const requestOptions = {
      ...options,
      baseURL,
      credentials: 'include',
      headers,
      timeout: options.timeout ?? Number(config.public.apiTimeoutMs || 15000),
      retry: isSafeMethod ? (options.retry ?? 2) : 0,
      retryStatusCodes: SAFE_RETRY_STATUS_CODES,
    } as Parameters<typeof $fetch<T>>[1];

    try {
      return await $fetch<T>(path, requestOptions);
    } catch (error) {
      if (isSafeMethod || !isCsrfRejection(error)) throw error;
      const token = await bootstrapCsrf(baseURL, incomingCookie);
      if (!token) throw error;
      applyCsrf(token);
      return await $fetch<T>(path, requestOptions);
    }
  }

  return { request, organizationId };
}
