export function useEmailVerification() {
  const { request } = useApi();

  async function getStatus(): Promise<boolean> {
    const { verified } = await request<{ verified: boolean }>('/auth/email-verification');
    return verified;
  }

  async function resend(): Promise<void> {
    await request('/auth/email-verification/resend', { method: 'POST' });
  }

  async function confirm(token: string): Promise<void> {
    await request('/auth/email-verification/confirm', { method: 'POST', body: { token } });
  }

  return { getStatus, resend, confirm };
}
