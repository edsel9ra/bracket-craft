import type { AccountSession, FirstFactorProof, RecoveryCodes, SecondFactorProof, SetupMaterial, TotpStatus } from '~/utils/totp';

export function useTotp() {
  const { request } = useApi();
  const post = <T>(path: string, body?: object) => request<T>(`/auth/totp${path}`, { method: 'POST', body });
  return {
    challenge: () => request<{ step: 'verify' | 'setup' }>('/auth/totp/challenge', { retry: 0 }),
    verify: (proof: SecondFactorProof) => request<AccountSession & { return_destination: string | null }>(
      '/auth/totp/challenge/verify', { method: 'POST', body: { proof } },
    ),
    cancelChallenge: () => request('/auth/totp/challenge/cancel', { method: 'POST' }),
    lostDevice: (code: string) => request<SetupMaterial>('/auth/totp/challenge/replacement', {
      method: 'POST', body: { recovery_code: code },
    }),
    status: () => request<TotpStatus>('/auth/totp/status'),
    hasPassword: async () => (await request<{ has_password: boolean }>('/auth/password')).has_password,
    startGoogle: async (redirect?: string) => (await request<{ authorization_url: string }>(
      '/auth/totp/reauth/google/start', { method: 'POST', query: redirect ? { redirect } : undefined },
    )).authorization_url,
    setup: (first: FirstFactorProof) => post<SetupMaterial>('/setup', { first }),
    replacement: (first: FirstFactorProof, proof: SecondFactorProof) => post<SetupMaterial>('/replacement', { first, proof }),
    confirmSetup: (code: string) => post<RecoveryCodes>('/setup/confirm', { code }),
    cancelSetup: () => post('/setup/cancel'),
    regenerate: (first: FirstFactorProof, proof: SecondFactorProof) => post<RecoveryCodes>('/recovery-codes/regenerate', { first, proof }),
    disable: (first: FirstFactorProof, proof: SecondFactorProof) => post('/disable', { first, proof }),
  };
}
