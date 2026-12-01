import type { LegalTemplate } from './types';

export const fictionalSections: LegalTemplate['sections'] = [
  { number: 1, heading: 'Fictional example: definitions and duration', body: 'FICTIONAL UI PREVIEW ONLY. This sample shows how the first part of a complete agreement would be displayed. It contains no approved legal clauses.' },
  { number: 2, heading: 'Fictional example: responsibilities', body: 'FICTIONAL UI PREVIEW ONLY. This sample shows a second part with paragraphs and readable line breaks.\n\nThe real provider and employer obligations must be supplied and approved by authorised staff.' },
  { number: 3, heading: 'Fictional example: programme and payments', body: 'FICTIONAL UI PREVIEW ONLY. This sample illustrates the layout of a third part. It does not set fees, funding rules, payment dates or dispute terms.' },
  { number: 4, heading: 'Fictional example: other provisions', body: 'FICTIONAL UI PREVIEW ONLY. This sample is a visual placeholder and does not describe actual contractual rights or duties.' },
  { number: 5, heading: 'Fictional example: final provisions', body: 'FICTIONAL UI PREVIEW ONLY. The supplied reference is missing the full fifth part. This placeholder must never be used for real acceptance or issue.' },
];

export const fictionalDeclarations: NonNullable<LegalTemplate['declarations']> = [
  { key: 'authority', text: 'FICTIONAL PREVIEW: I confirm that I am authorised to act for this example employer.', required: true },
  { key: 'employer', text: 'FICTIONAL PREVIEW: I have reviewed the example employer details and understand this demonstration declaration creates no contractual obligation.', required: true },
  { key: 'terms', text: 'FICTIONAL PREVIEW: I have reviewed the five example parts shown above. This demonstration acceptance has no legal effect.', required: true },
  { key: 'logo', text: 'FICTIONAL PREVIEW: I separately permit use of the example company logo for marketing.', required: false },
];

export const fictionalTemplateContent = {
  termsVersion: 'FICTIONAL-PREVIEW-1',
  termsParts: fictionalSections,
  completeParts: [1, 2, 3, 4, 5],
  contractDeclarations: fictionalDeclarations,
  signatureRequirements: { employerRepresentative: true, provider: true },
};
