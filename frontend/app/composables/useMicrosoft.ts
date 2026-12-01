import type { ManagementAction } from '~/utils/totp';

type MailPurpose = 'login' | 'link';
type PrivacyPurpose = 'export' | 'erasure' | 'set_password';
type StartProof =
  | { flow: 'totp_reauth'; purpose: ManagementAction }
  | { flow: 'privacy_reauth'; purpose: PrivacyPurpose };

export function useMicrosoft() {
  const { request } = useApi();
  const prefix = '/auth/microsoft';
  const post = <T>(path: string, body: object) => request<T>(prefix + path, { method: 'POST', body });
  return {
    status: async () => {
      try { return (await request<{ enabled: boolean }>(prefix + '/status')).enabled; }
      catch { return false; }
    },
    linked: async () => (await request<{ linked: boolean }>(prefix + '/link')).linked,
    start: async (flow: MailPurpose | StartProof, redirect?: string) =>
      (await post<{ authorization_url: string }>('/start', {
        ...(typeof flow === 'string' ? { flow } : flow), ...(redirect ? { redirect } : {}),
      })).authorization_url,
    requestMail: (operation: string, email?: string) => post('/email/request', { operation, email }),
    confirmMail: (token: string, purpose: MailPurpose) =>
      post<{ next: string }>('/email/confirm', { token, purpose, confirmed: true }),
  };
}
