/** Product feature flags; the phase names remain aliases for isolated test scripts. */
export const contractUiEnabled = import.meta.env.VITE_CONTRACTS_ENABLED === '1'
  || import.meta.env.VITE_CONTRACT_PHASE7 === '1';

export const contractSigningUiEnabled = contractUiEnabled && (
  import.meta.env.VITE_CONTRACT_SIGNING_ENABLED === '1'
  || import.meta.env.VITE_CONTRACT_PHASE8 === '1'
);
