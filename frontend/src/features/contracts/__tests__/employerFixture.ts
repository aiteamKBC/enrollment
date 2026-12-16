import { FixtureContractApi } from '../fixtureApi';
import type { ContractDraft } from '../types';
import type { FormSection } from '../formLayout';
import layout from './employerLayout.fixture.json';

export function employerFixture(options:{missingOrganisation?:boolean}={}) {
  const api=new FixtureContractApi('approved',layout as FormSection[]);
  // Synthetic fixture only; never imported by a production route or HttpContractApi.
  const draft=(api as unknown as {draft:ContractDraft}).draft;
  Object.assign(draft.answers.organisation,{agreement_expiry_rule:'full_programme'});
  Object.assign(draft.answers.programme,{level:4,standard_sequence_shared:false,accepted:false,
    schedule:{id:'fictional-cohort',name:'February 2027',modules:[
      {id:'fictional-a',title:'Marketing Principles',description:'Fictional module for interface verification.',weeks:12},
      {id:'fictional-b',title:'Marketing Practice',description:'Fictional module for interface verification.',weeks:12}]}});
  Object.assign(draft.answers.funding,{eligibility_confirmed:false});
  Object.assign(draft.answers.declarations,{accuracy:false,wage_compliance:false,marketing_consent:false});
  draft.legal.provider=[{label:'Provider',value:'Kent Business College'},{label:'Address',value:'Fictional test address'}];
  if(options.missingOrganisation) for(const key of ['size','levy_status']) {
    draft.answers.organisation[key]=null;delete draft.fields[`organisation.${key}`];
  }
  return api;
}
