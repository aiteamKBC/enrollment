/** Wording of the CV/Job Description step. */

export const UPLOADED_GCSE_CERTIFICATES = 'I have uploaded my GCSE certificates';

export const CvJobText = {
  intro:
    'It is important that we match your previous experience and current job role and responsibilities to ensure this apprenticeship is the most appropriate route for you.',
  cvUpload: 'Please upload an up to date CV which includes your current job role:',
  experience:
    'Describe your previous experience, current job role and responsibilities. If you uploaded a CV, you can leave this blank or enter N/A.',
  highestQualification: 'Please specify the highest-level qualification you have achieved to date:',
  highestQualificationField: 'In which field have you achieved this highest-level qualification?',
  transcript: 'Please upload the transcript of this degree (To consider any prior learning)',
  gcseNote:
    'We accept GCSE grades 4 to 9 or A* to C for this funding check. Upload evidence in each subject’s field. If one certificate shows both subjects, upload it in both fields. A PLR qualification alone does not replace the required upload.',
  gcseEnglish: 'Do you have a GCSE in English that meets the required grade?',
  gcseEnglishUpload: 'Please upload your English GCSE evidence:',
  gcseMaths: 'Do you have a GCSE in Maths that meets the required grade?',
  gcseMathsUpload: 'Please upload your Maths GCSE evidence:',
  functionalSkillsNote:
    'Functional Skills are English and maths qualifications that support everyday life and work. If you are 16 to 18 and do not already hold GCSE English and/or maths at grade 4/C or above, you will normally be required to complete them. If you are 19 or over, you may usually choose to opt in or opt out. If you already hold the required GCSEs, you will normally be exempt.',
  functionalSkills:
    'If you do not have GCSEs available, or if you do not meet the required grades in English and Maths, would you like to enrol in a funded Functional Skills course in these subjects?',
  functionalSkillsOptions: [
    'Yes, I would like to enrol in the funded English and Maths Functional Skills courses',
    'I would like to enrol in Maths functional skills course only',
    'I would like to enrol in English functional skills course only',
    'No, I would prefer to opt out',
    UPLOADED_GCSE_CERTIFICATES,
  ],
} as const;

/**
 * The subject area the "field" questions ask about, from the learner's
 * programme: marketing, project controls or project management. Null for any
 * other (or no) programme, which gets neutral wording instead.
 */
export function programmeField(programme?: string | null): string | null {
  const p = (programme ?? '').toLowerCase();
  if (p.includes('marketing')) return 'marketing';
  if (p.includes('project controls')) return 'project controls';
  if (p.includes('project manage')) return 'project management';
  return null;
}

export function fieldQualificationLabels(programme?: string | null) {
  const field = programmeField(programme);
  return field
    ? {
        hasFieldQualification: `Do you have any ${field} qualifications?`,
        highestFieldQualification: `Please specify your highest qualification in the field of ${field}`,
      }
    : {
        hasFieldQualification: 'Do you have any qualifications in the field of your programme?',
        highestFieldQualification: 'Please specify your highest qualification in the field of your programme',
      };
}
