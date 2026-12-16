import { definitions, labels, pathOf } from './fields';

const messages:Record<string,string>={
  approved_template_missing:'The enrolment team needs to check the approved agreement terms.',
  pending_corrections:'The enrolment team must resolve the requested corrections before you can sign.',
  pending_sensitive_corrections:'The enrolment team must resolve the requested identity corrections before you can sign.',
  representative_email_verification:'Verify the Employer Representative email again using your existing invitation.',
  representative_authority:'Confirm that you are authorised to sign for the employer in Terms, Privacy & Declarations.',
  declarations_and_terms:'Complete the employer declaration and accept the Terms and Conditions.',
  employer_commitments_missing:'Confirm the accuracy and wage-compliance declarations in the agreement.',
  verified_terms_acceptance_missing:'Return to Terms, Privacy & Declarations and accept the agreement terms.',
  verified_part_acceptance_missing:'Read and accept all five Terms and Conditions parts.',
  accepted_terms_version_mismatch:'Return to Terms, Privacy & Declarations and accept the terms shown in this agreement.',
  existing_line_manager_change_requires_review:'The enrolment team must review the proposed Line Manager change.',
  source_identity_conflict_requires_review:'The enrolment team must resolve the conflicting employer or learner identity details.',
  programme_source_mismatch_requires_review:'The enrolment team must check the programme and modules against the learner record.',
  legal_employer_replacement_required:'The enrolment team must complete the approved legal-employer correction.',
  provider_signature_rule_mismatch:'The enrolment team must check the agreement signing requirements.',
  multiple_programme_contract_needs_business_design:'A multiple-programme agreement needs enrolment-team review.',
  agreement_type_invalid:'Choose an available agreement type in Agreement & Parties.',
  agreement_expiry_rule_invalid:'Choose an agreement expiry rule in Agreement & Parties.',
  employee_count_must_be_positive:'Enter a whole number greater than zero for Number of employees.',
  funding_arrangement_missing:'Choose the Funding & Payment arrangement.',
  funding_route_conflicts_with_levy_status:'Check the funding arrangement against the employer Levy status.',
  levy_status_required:'Complete the employer Levy status in Agreement & Parties.',
  levy_status_invalid:'Choose Levy or Non levy in Agreement & Parties.',
  levy_transfer_details_missing:'Complete the sending employer and subsidy details for the levy transfer.',
  funding_eligibility_confirmation_missing:'Confirm funding eligibility in Funding Arrangement & Eligibility.',
  line_manager_identity:'Complete the nominated Line Manager name, email and phone.',
  line_manager_confirmation:'Confirm the Line Manager nomination.',
  functional_skills_choice:'Choose Yes or No for additional Functional Skills.',
  functional_skills_subject:'Choose English or Maths for additional Functional Skills.',
  learner_cannot_be_employer_signatory:'The Employer Representative must be someone other than the learner.',
  learner_cannot_be_line_manager:'Nominate a Line Manager who is not the learner.',
  programme_modules_missing:'Ask the enrolment team to check the assigned programme modules.',
  programme_acceptance_missing:'Confirm acceptance of the programme and modules in Apprenticeship Programme & Modules.',
  programme_delivery_model:'Ask the enrolment team to complete the programme delivery details.',
};

export function explainSigningBlocker(code:string):string {
  if(messages[code])return messages[code];
  if(code.endsWith('_section_confirmation')) {
    const section=code.replace('_section_confirmation','');
    const name=({agreement:'party and agreement',employer:'employer',learner:'learner',programme:'programme and module'} as Record<string,string>)[section];
    if(name)return `Confirm the displayed ${name} information in its section.`;
  }
  const missing=code.replace(/_missing$/,'');
  const field=definitions.find(item=>pathOf(item)===missing || `${item.section}_${item.key}`===missing || item.key===missing);
  if(field)return `Complete ${field.label || labels[pathOf(field)] || field.key.replaceAll('_',' ')} in the agreement.`;
  return 'The enrolment team needs to check an outstanding agreement requirement before you can sign.';
}

export function explainIssuanceError(message:string):string {
  const match=message.match(/^([a-z_]+\.[a-z_0-9]+):\s*(.+)$/);
  if(match){const field=definitions.find(item=>pathOf(item)===match[1]);return `${field?.label || labels[match[1]] || 'Agreement details'}: ${match[2]}`;}
  if(message==='A complete, approved and unchanged legal template is required before issue.')return messages.approved_template_missing;
  if(message==='Contract signing is unavailable.')return 'Online signing is currently disabled. Contact the enrolment team.';
  return message;
}
