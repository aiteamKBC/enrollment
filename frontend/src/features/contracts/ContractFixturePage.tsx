import { ContractFormPage } from './ContractPreviewPage';
import { FixtureContractApi } from './fixtureApi';

/** Loaded only by the development-only preview route. */
export default function ContractFixturePage() {
  const scenario = new URLSearchParams(window.location.search).get('scenario') || 'incomplete';
  return <ContractFormPage live={false} scenario={scenario}
    createApi={() => new FixtureContractApi(scenario)} />;
}
