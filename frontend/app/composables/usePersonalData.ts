export type PrivacyPurpose = 'export' | 'erasure';
export type PrivacyProof = { confirmed: true; password?: string; totp_code?: string };
export type ErasurePreview = {
  organizations: { id: string; name: string; blocked: boolean }[];
  platform_blocked: boolean;
  confirmation: string;
};

export function usePersonalData() {
  const { request } = useApi();
  const account = '/privacy/account/requests';

  return {
    openAccount: (purpose: PrivacyPurpose) => request<{ id: string }>(account, { method: 'POST', body: { purpose } }),
    previewErasure: (id: string) => request<ErasurePreview>(`${account}/${id}/erasure-preview`),
    confirmExport: (id: string, body: PrivacyProof) => request<void>(`${account}/${id}/confirm-export`, { method: 'POST', body }),
    downloadAccount: (id: string) => request<Blob>(`${account}/${id}/download`, { responseType: 'blob', retry: 0 }),
    eraseAccount: (id: string, body: PrivacyProof & { confirmation: string }) =>
      request<void>(`${account}/${id}/erase`, { method: 'POST', body }),
    googleProof: (purpose: PrivacyPurpose | 'set_password') =>
      request<{ authorization_url: string }>('/auth/google/privacy/start', { method: 'POST', query: { purpose } }),
    setGooglePassword: (new_password: string, totp_code?: string) =>
      request<void>('/privacy/account/google/password', { method: 'POST', body: { confirmed: true, new_password, totp_code } }),
    unlinkGoogle: (body: PrivacyProof) =>
      request<void>('/privacy/account/google/unlink', { method: 'POST', body }),
  };
}
