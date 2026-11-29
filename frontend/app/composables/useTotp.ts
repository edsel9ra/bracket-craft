import type { AccountSession, SecondFactorProof } from '~/utils/totp';

export function useTotp() {
  const { request } = useApi();
  return {
    challenge: () => request<{ step: 'verify' | 'setup' }>('/auth/totp/challenge', { retry: 0 }),
    verify: (proof: SecondFactorProof) => request<AccountSession & { return_destination: string | null }>(
      '/auth/totp/challenge/verify', { method: 'POST', body: { proof } },
    ),
    cancelChallenge: () => request('/auth/totp/challenge/cancel', { method: 'POST' }),
  };
}
