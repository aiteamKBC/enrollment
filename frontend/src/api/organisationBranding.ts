import { createCachedResource } from './cachedRequest';

export interface OrganisationBranding {
  name: string;
  logoUrl: string;
}

const brandingUrl = '/learner_api/organisations/branding/';
export const organisationBrandingChanged = 'organisation-branding-changed';

const resource = createCachedResource('organisation-branding', async (url) => {
  const response = await fetch(url, { credentials: 'include' });
  if (!response.ok) throw new Error('Could not load organisation branding.');
  const data: { branding: OrganisationBranding | null } = await response.json();
  return data.branding;
});

export const peekOrganisationBranding = () => resource.peek(brandingUrl);
export const readOrganisationBranding = (revalidate = false) => resource.read(brandingUrl, { revalidate });

export function refreshOrganisationBranding() {
  resource.invalidate(brandingUrl);
  window.dispatchEvent(new Event(organisationBrandingChanged));
}
