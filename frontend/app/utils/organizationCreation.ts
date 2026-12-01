/**
 * Mensaje del alta de organización (RF-24, RF-25).
 *
 * El backend distingue el identificador ocupado con el código aditivo
 * `ORGANIZATION_SLUG_TAKEN`; el 409 de una cuenta que ya tiene organización no
 * lleva código. Esta función traduce ambos a una clave del catálogo y deja
 * cualquier otro fallo en el mensaje genérico.
 */

export type OrganizationCreationErrorKey =
  | 'organization.slugTaken'
  | 'organization.alreadyExists'
  | 'organization.additional.ineligible'
  | 'organization.additional.rateLimited'
  | 'organization.additional.unavailable'
  | 'organization.error';

export function organizationCreationErrorKey(
  code: unknown,
  status: unknown,
  additional = false,
): OrganizationCreationErrorKey {
  if (code === 'ORGANIZATION_SLUG_TAKEN') return 'organization.slugTaken';
  if (additional) {
    if (status === 403) return 'organization.additional.ineligible';
    if (status === 429) return 'organization.additional.rateLimited';
    if (status === 503) return 'organization.additional.unavailable';
  } else if (status === 409) return 'organization.alreadyExists';
  return 'organization.error';
}

export function normalizeOrganizationSlug(value: string, { trimTrailing = true } = {}): string {
  const draft = value
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9-]+/g, '-')
    .replace(/-+/g, '-')
    .replace(/^-+/, '')
    .slice(0, 100);
  return trimTrailing ? draft.replace(/-+$/, '') : draft;
}
