/** Product feature flags; the phase names remain aliases for isolated test scripts. */
function enabledInThisEnvironment(primary: string | undefined, legacy: string | undefined): boolean {
  if (primary !== undefined) return primary === '1';
  if (legacy !== undefined) return legacy === '1';
  return import.meta.env.DEV;
}

export const contractUiEnabled = enabledInThisEnvironment(
  import.meta.env.VITE_CONTRACTS_ENABLED,
  import.meta.env.VITE_CONTRACT_PHASE7,
);

export const contractSigningUiEnabled = contractUiEnabled && enabledInThisEnvironment(
  import.meta.env.VITE_CONTRACT_SIGNING_ENABLED,
  import.meta.env.VITE_CONTRACT_PHASE8,
);
