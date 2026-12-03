import { ref, shallowRef, type Ref } from 'vue';
import type { AccountPreferences } from './accountPreferences.ts';
import { isThemePreference } from './theme.ts';

export type PreferencePatch = Partial<{ [K in keyof AccountPreferences]: NonNullable<AccountPreferences[K]> }>;
export type PreferenceSaveError = 'failed' | 'context' | 'session';
const path = '/account/preferences';

type Transport = {
  request: (path: string, options?: { method: 'PATCH'; body: PreferencePatch & { expected_user_id: string } }) => Promise<unknown>;
  now: () => number;
  schedule: (run: () => void, delay: number) => () => void;
};

function readResponse(value: unknown): (AccountPreferences & { user_id: string; session_remaining_ms: number }) | null {
  if (!value || typeof value !== 'object') return null;
  const { user_id, theme, locale, session_remaining_ms } = value as Record<string, unknown>;
  if (typeof user_id !== 'string' || (theme !== null && !isThemePreference(theme))
      || (locale !== null && locale !== 'es' && locale !== 'en')
      || typeof session_remaining_ms !== 'number' || !Number.isSafeInteger(session_remaining_ms) || session_remaining_ms < 0) return null;
  return { user_id, theme, locale, session_remaining_ms };
}

function failureStatus(cause: unknown): number | undefined {
  if (!cause || typeof cause !== 'object') return undefined;
  const { status, statusCode } = cause as { status?: number; statusCode?: number };
  return statusCode ?? status;
}

export function createPreferencesSession(transport: Transport, saved: Ref<AccountPreferences | null> = shallowRef(null)) {
  const owner = ref<string | null>(null);
  const loading = ref(false);
  const saving = ref(false);
  const readError = ref(false);
  const saveError = ref<PreferenceSaveError | null>(null);
  let user: string | null = null;
  let generation = -1;
  let publicView = true;
  let invalid = false;
  let attempted = false;
  let revision = 0;
  let cancelExpiry: (() => void) | undefined;
  let expiresAt = 0;
  const queue: {
    patch: PreferencePatch;
    expected: string;
    resolve: (saved: boolean) => void;
    onError?: (error: PreferenceSaveError) => void;
  }[] = [];

  function discardQueue() {
    for (const { resolve } of queue.splice(0)) resolve(false);
  }

  function abortPending() {
    revision++;
    discardQueue();
    loading.value = false;
    saving.value = false;
  }

  function clear() {
    abortPending();
    cancelExpiry?.();
    cancelExpiry = undefined;
    owner.value = null;
    saved.value = null;
  }

  function invalidate(error?: PreferenceSaveError) {
    invalid = true;
    clear();
    saveError.value = error ?? null;
  }

  function confirm(raw: unknown, expected: string, started: number) {
    const response = readResponse(raw);
    if (!response || response.user_id !== expected) return false;
    const remaining = response.session_remaining_ms - Math.max(0, transport.now() - started);
    if (remaining <= 0) {
      invalidate();
      return false;
    }
    cancelExpiry?.();
    expiresAt = started + response.session_remaining_ms;
    cancelExpiry = transport.schedule(() => invalidate(), remaining);
    saved.value = { theme: response.theme, locale: response.locale };
    owner.value = expected;
    return true;
  }

  async function load() {
    if (!user || publicView || invalid || loading.value || owner.value) return;
    const expected = user;
    const requestRevision = revision;
    loading.value = true;
    readError.value = false;
    const started = transport.now();
    try {
      const response = await transport.request(path);
      if (requestRevision === revision && !confirm(response, expected, started) && !invalid) readError.value = true;
    } catch (cause) {
      if (requestRevision !== revision) return;
      if (failureStatus(cause) === 401) invalidate();
      else readError.value = true;
    } finally {
      if (requestRevision === revision) {
        loading.value = false;
        attempted = true;
      }
    }
  }

  function setContext(nextUser: string | null, nextGeneration: number, nextPublic: boolean) {
    if (user !== nextUser || generation !== nextGeneration) {
      user = nextUser;
      generation = nextGeneration;
      clear();
      invalid = false;
      attempted = false;
      readError.value = false;
      saveError.value = null;
    }
    if (nextPublic && loading.value) abortPending();
    publicView = nextPublic;
    if (publicView) discardQueue();
    if (!publicView && owner.value && transport.now() >= expiresAt) invalidate();
    void Promise.resolve().then(() => { if (!attempted) return load(); });
  }

  async function saveNext() {
    const entry = queue.shift();
    if (!entry) {
      saving.value = false;
      return;
    }
    const { patch, expected, resolve, onError } = entry;
    if (transport.now() >= expiresAt) {
      invalidate('session');
      onError?.('session');
      resolve(false);
      return;
    }
    const requestRevision = revision;
    saving.value = true;
    saveError.value = null;
    const started = transport.now();
    let confirmed = false;
    try {
      const response = await transport.request(path, { method: 'PATCH', body: { ...patch, expected_user_id: expected } });
      if (requestRevision !== revision) return;
      confirmed = confirm(response, expected, started);
      if (!confirmed && !invalid) {
        invalidate('context');
        onError?.('context');
      }
    } catch (cause) {
      if (requestRevision !== revision) return;
      const status = failureStatus(cause);
      const error = status === 401 ? 'session' : status === 409 ? 'context' : 'failed';
      if (error === 'failed') saveError.value = error;
      else invalidate(error);
      onError?.(error);
    } finally {
      resolve(confirmed);
      if (requestRevision === revision) void saveNext();
    }
  }

  async function save(patch: PreferencePatch, expected = owner.value, onError?: (error: PreferenceSaveError) => void) {
    if (!expected || expected !== owner.value || publicView || invalid || !Object.keys(patch).length) return false;
    return new Promise<boolean>(resolve => {
      queue.push({ patch: { ...patch }, expected, resolve, onError });
      if (!saving.value) void saveNext();
    });
  }

  return { owner, saved, loading, saving, readError, saveError, setContext, load, save };
}
