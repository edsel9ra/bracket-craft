export function useEmailVerification() {
  const { request } = useApi();

  async function getStatus(): Promise<boolean> {
    const { verified } = await request<{ verified: boolean }>('/auth/email-verification');
    return verified;
  }

  async function resend(): Promise<void> {
    await request('/auth/email-verification/resend', { method: 'POST' });
  }

  return { getStatus, resend };
}
