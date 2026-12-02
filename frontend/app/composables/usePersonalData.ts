export type PrivacyPurpose = 'export' | 'erasure';
export type PrivacyProof = { confirmed: true; password?: string; totp_code?: string };
export type ErasurePreview = {
  organizations: { id: string; name: string; blocked: boolean }[];
  platform_blocked: boolean;
  confirmation: string;
};
export type PlayerPrivacyCase = {
  id: string;
  player_id: string;
  first_name: string;
  last_name: string;
  purpose: PrivacyPurpose;
  requester_kind: 'player' | 'representative';
  status: 'pending' | 'authorized' | 'completed' | 'rejected' | 'expired';
  expires_at: string;
};
export type PlayerPrivacyRequest = {
  player_id: string;
  purpose: PrivacyPurpose;
  requester_kind: PlayerPrivacyCase['requester_kind'];
  identity_accredited: boolean;
  mandate_accredited: boolean;
  recipient_email?: string;
};

export function usePersonalData() {
  const { request } = useApi();
  const account = '/privacy/account/requests';
  const player = '/privacy/player/requests';

  return {
    openAccount: (purpose: PrivacyPurpose) => request<{ id: string }>(account, { method: 'POST', body: { purpose } }),
    previewErasure: (id: string) => request<ErasurePreview>(`${account}/${id}/erasure-preview`),
    confirmExport: (id: string, body: PrivacyProof) => request<undefined>(`${account}/${id}/confirm-export`, { method: 'POST', body }),
    downloadAccount: (id: string) => request<Blob>(`${account}/${id}/download`, { responseType: 'blob', retry: 0 }),
    eraseAccount: (id: string, body: PrivacyProof & { confirmation: string }) =>
      request<undefined>(`${account}/${id}/erase`, { method: 'POST', body }),
    googleProof: (purpose: PrivacyPurpose | 'set_password') =>
      request<{ authorization_url: string }>('/auth/google/privacy/start', { method: 'POST', query: { purpose } }),
    setGooglePassword: (new_password: string, totp_code?: string) =>
      request<undefined>('/privacy/account/google/password', { method: 'POST', body: { confirmed: true, new_password, totp_code } }),
    unlinkGoogle: (body: PrivacyProof) =>
      request<undefined>('/privacy/account/google/unlink', { method: 'POST', body }),
    setMicrosoftPassword: (new_password: string, totp_code?: string) =>
      request<undefined>('/privacy/account/microsoft/password', { method: 'POST', body: { confirmed: true, new_password, totp_code } }),
    unlinkMicrosoft: (body: PrivacyProof) =>
      request<undefined>('/privacy/account/microsoft/unlink', { method: 'POST', body }),
    listPlayer: (offset: number) => request<PlayerPrivacyCase[]>(player, { query: { offset }, retry: 0 }),
    openPlayer: (body: PlayerPrivacyRequest) => request<{ id: string }>(player, { method: 'POST', body }),
    erasePlayer: (id: string) => request<undefined>(`${player}/${id}/erase`, { method: 'POST' }),
    revokePlayer: (id: string) => request<undefined>(`${player}/${id}/revoke`, { method: 'POST' }),
    redeemPlayer: (id: string, code: string) =>
      request<{ token: string }>(`${player}/${id}/delivery`, { method: 'POST', body: { code } }),
    downloadPlayer: (id: string, token: string) =>
      request<Blob>(`${player}/${id}/download`, {
        headers: { Authorization: `Privacy ${token}` }, responseType: 'blob', retry: 0, timeout: 60000,
      }),
  };
}
