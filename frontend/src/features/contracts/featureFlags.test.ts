import { afterEach, describe, expect, it, vi } from 'vitest';

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

async function flags(dev: boolean, overrides: Record<string, string> = {}) {
  vi.unstubAllEnvs();
  vi.resetModules();
  vi.stubEnv('DEV', dev);
  for (const [name, value] of Object.entries(overrides)) vi.stubEnv(name, value);
  return import('./featureFlags');
}

describe('Contracts feature flags', () => {
  it('enables Contracts and signing by default in local development', async () => {
    const result = await flags(true);
    expect(result.contractUiEnabled).toBe(true);
    expect(result.contractSigningUiEnabled).toBe(true);
  });

  it('keeps production defaults off', async () => {
    const result = await flags(false);
    expect(result.contractUiEnabled).toBe(false);
    expect(result.contractSigningUiEnabled).toBe(false);
  });

  it('honours explicit disable values in development', async () => {
    const disabled = await flags(true, { VITE_CONTRACTS_ENABLED: '0' });
    expect(disabled.contractUiEnabled).toBe(false);
    expect(disabled.contractSigningUiEnabled).toBe(false);

    const signingDisabled = await flags(true, { VITE_CONTRACT_SIGNING_ENABLED: '0' });
    expect(signingDisabled.contractUiEnabled).toBe(true);
    expect(signingDisabled.contractSigningUiEnabled).toBe(false);
  });

  it('allows explicit production rollout flags', async () => {
    const result = await flags(false, {
      VITE_CONTRACTS_ENABLED: '1',
      VITE_CONTRACT_SIGNING_ENABLED: '1',
    });
    expect(result.contractUiEnabled).toBe(true);
    expect(result.contractSigningUiEnabled).toBe(true);
  });

  it('shows the Contracts entry only in the admin navigation when development defaults apply', async () => {
    await flags(true);
    const navigation = await import('@/mocks/navigation');
    expect(navigation.adminNavItems.some(item => item.id === 'admin-contracts')).toBe(true);
    expect(navigation.enrolmentNavItems.some(item => item.id === 'admin-contracts')).toBe(false);
  });
});
