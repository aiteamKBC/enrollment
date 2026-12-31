import { useContext, type ReactNode } from 'react';
import { useWizard } from "../WizardContext.helpers";
import { COUNTRY_OPTIONS, NATIONALITY_OPTIONS } from '@/lib/countries';
import { YES_NO_SELECT } from '@/mocks/enrolment-console';
import { YesNoRadio, inputClass } from '../../components/ui';
import IlrEligibilityEvidence from './IlrEligibilityEvidence';
import { useEmployerDetailsPrefill } from './useEmployerDetailsPrefill';
import { LabeledInput, LabeledSelect, LabeledTextarea, StepHeading } from './fields';
import { IlrText } from './ilrAdditionalText';
import { FieldError, invalidClass } from '../stepErrors';
import { EXTENDED_ILR_RESIDENCY_STATUSES, LEGACY_VISA_STATUS, type ExtendedIlrResidencyStatus } from '../residencyStatus';
import { requiredMessage, useMissingCheck } from "../stepErrors.helpers";
import { StepItems, type ItemRenderer } from '../layout/StepItems';
import { useLayout, useStepTitle } from '../layout/useLayout';
import { useText } from '../layout/textsContext';
import { RichText } from '../layout/RichText';
import { useLearnerStepPresentation } from '@/features/learner-enrolment/stepPresentation';
import { AuthContext } from '@/hooks/useAuth.helpers';
import styles from './extendedIlrLayout.module.css';

function Fieldset({ legend, intro, children }: { legend: string; intro?: string; children: ReactNode }) {
  const learnerPresentation = useLearnerStepPresentation();
  return (
    <fieldset className={`${learnerPresentation ? styles.section : ''} border border-foreground-100 rounded-xl p-4 mb-4`}>
      <legend className="text-[13px] font-heading font-semibold text-foreground-800 px-1">{legend}</legend>
      {intro && <p className="text-[12px] text-foreground-500 mb-3 leading-relaxed">{intro}</p>}
      {children}
    </fieldset>
  );
}

const EVIDENCE_KEY = 'Proof of identification and residency';
const visaEvidence = (visa: string) => `Upload your passport or birth certificate for identification and evidence of your current ${visa} or Home Office status. Include evidence that UK residency began at least 3 years before enrolment.`;

const RESIDENCY_EVIDENCE: Record<ExtendedIlrResidencyStatus | typeof LEGACY_VISA_STATUS, string> = {
  'UK Citizen': 'Upload a valid passport or birth certificate as proof of identity and UK residency.',
  'Settled Status': 'Upload proof of your settled status under the EU Settlement Scheme, together with a passport or birth certificate for identification.',
  'Pre-settled Status': 'Upload proof of your pre-settled status under the EU Settlement Scheme, together with a passport or birth certificate for identification.',
  'Skilled Worker Visa': visaEvidence('Skilled Worker visa'),
  'Student Visa': visaEvidence('Student visa'),
  'Graduate Visa': visaEvidence('Graduate visa'),
  [LEGACY_VISA_STATUS]: visaEvidence('Study or Graduate visa'),
  'Other': 'Upload a passport or birth certificate for identification and evidence of your current UK residency or immigration status, such as a Home Office letter or Application Registration Card. Where applicable, include evidence that UK residency began at least 3 years before enrolment.',
};

export default function Ilr() {
  const { board, draft, setSection, isCommercial, readOnly, eligibilityAnswers } = useWizard();
  const auth = useContext(AuthContext);
  const isAdmin = auth ? auth.isAdmin : Boolean(readOnly);
  const imported = eligibilityAnswers;
  const sourceAt = (path: string): unknown => path.split('.').reduce<unknown>((value, part) =>
    value && typeof value === 'object' ? (value as Record<string, unknown>)[part] : undefined, imported);
  const locked = (path: string, mandatory = false) => !isCommercial && !isAdmin &&
    (mandatory || sourceAt(path) !== undefined && sourceAt(path) !== null && sourceAt(path) !== '');
  const layout = useLayout();
  const ilr = draft.ilr;
  const residencyStatus = ilr.eligibility.residencyStatus ?? '';
  const residencyOptions = residencyStatus === LEGACY_VISA_STATUS
    ? [...EXTENDED_ILR_RESIDENCY_STATUSES, LEGACY_VISA_STATUS]
    : [...EXTENDED_ILR_RESIDENCY_STATUSES];
  const residencyEvidence = RESIDENCY_EVIDENCE[residencyStatus as keyof typeof RESIDENCY_EVIDENCE];
  const set = (patch: Partial<typeof ilr>) => setSection('ilr', { ...ilr, ...patch });
  const title = useStepTitle('ilr', 'Extended ILR');
  const t = useText();
  const evidenceInstructions = t('xilr.evidence.instructions');
  // Older published layouts may carry the former all-status guidance verbatim.
  // Keep their upload instructions, then show only the selected status's evidence.
  const evidenceIntro = evidenceInstructions.includes('For UK nationals: valid proof of identification and residency')
    ? evidenceInstructions.split('\n\nFor UK nationals:')[0] : evidenceInstructions;
  const learnerPresentation = useLearnerStepPresentation();
  // Empty Employer Details are filled from the learner's employer and organisation.
  useEmployerDetailsPrefill();
  // Red Yes/No rows once Next is pressed with them unanswered.
  const missing = useMissingCheck();
  const yn = (key: string) => (missing(key) ? requiredMessage('', 'choose') : undefined);
  const evidenceMissing = Boolean(missing(EVIDENCE_KEY));

  const ai = ilr.additionalInformation;
  const setAi = (patch: Partial<typeof ai>) => set({ additionalInformation: { ...ai, ...patch } });

  // The learning and provider declarations (and their signature blocks) are no
  // longer on this step, so the Personal details signature is no longer copied
  // into the ILR either: it would sign a declaration the learner never saw.

  // One renderer per item in layout/registry.ts; the layout decides order,
  // which are shown and which are required.
  const renderers: Record<string, ItemRenderer> = {
    'xilr.h.contact': ({ children }) => <Fieldset legend={t('xilr.h.contact.title')} intro={t('xilr.h.contact.intro')}>{children}</Fieldset>,
    'xilr.contactPost': ({ required }) => <YesNoRadio required={required} legend={t('xilr.contactPost.label')} name="c-post" error={yn('Contact by post')} value={ilr.contact.byPost} onChange={(v) => set({ contact: { ...ilr.contact, byPost: v } })} />,
    'xilr.contactPhone': ({ required }) => <YesNoRadio required={required} legend={t('xilr.contactPhone.label')} name="c-phone" error={yn('Contact by phone')} value={ilr.contact.byPhone} onChange={(v) => set({ contact: { ...ilr.contact, byPhone: v } })} />,
    'xilr.contactEmail': ({ required }) => <YesNoRadio required={required} legend={t('xilr.contactEmail.label')} name="c-email" error={yn('Contact by e-mail')} value={ilr.contact.byEmail} onChange={(v) => set({ contact: { ...ilr.contact, byEmail: v } })} />,
    'xilr.contactWhatsApp': ({ required }) => <YesNoRadio required={required} legend={t('xilr.contactWhatsApp.label')} name="c-whatsapp"
      error={yn('Contact by WhatsApp')} value={ilr.contact.byWhatsApp ?? null} onChange={(v) => set({ contact: { ...ilr.contact, byWhatsApp: v } })} />,

    'xilr.h.nextOfKin': ({ children }) => <Fieldset legend={t('xilr.h.nextOfKin.title')}>{children}</Fieldset>,
    'xilr.nokName': ({ required }) => <LabeledInput required={required} label={t('xilr.nokName.label')} missingKey="Next of kin — full name" value={ilr.nextOfKin.fullName} onChange={(v) => set({ nextOfKin: { ...ilr.nextOfKin, fullName: v } })} />,
    'xilr.nokRelationship': ({ required }) => <LabeledInput required={required} label={t('xilr.nokRelationship.label')} missingKey="Next of kin — relationship" value={ilr.nextOfKin.relationship} onChange={(v) => set({ nextOfKin: { ...ilr.nextOfKin, relationship: v } })} />,
    'xilr.nokEmail': ({ required }) => <>
      <LabeledInput required={required} layout="wide" label={t('xilr.nokEmail.label')} type="email" missingKey="Next of kin — email" value={ilr.nextOfKin.email} onChange={(v) => set({ nextOfKin: { ...ilr.nextOfKin, email: v } })} />
      {ilr.nextOfKin.email?.trim() && draft.personalDetails?.email?.trim()
        && ilr.nextOfKin.email.trim().toLowerCase() === draft.personalDetails.email.trim().toLowerCase()
        && <FieldError message="Emergency contact email must differ from your email address." />}
    </>,
    'xilr.nokPhone': ({ required }) => <LabeledInput required={required} label={t('xilr.nokPhone.label')} type="tel" missingKey="Next of kin — phone" value={ilr.nextOfKin.phone} onChange={(v) => set({ nextOfKin: { ...ilr.nextOfKin, phone: v } })} />,
    'xilr.nokSameAddress': ({ required }) => (
      <>
        {/* Answering Yes clears the contact's own address, so a hidden answer is never saved or printed. */}
        <YesNoRadio required={required} legend={t('xilr.nokSameAddress.label')} name="nok-same" error={yn('Next of kin — same address')} value={ilr.nextOfKin.sameAddressAsLearner} onChange={(v) => set({ nextOfKin: { ...ilr.nextOfKin, sameAddressAsLearner: v, ...(v ? { postcode: '', address: '' } : {}) } })} />
        {ilr.nextOfKin.sameAddressAsLearner === false && (
          <>
            <LabeledInput required={required} layout="short" label={t('xilr.nokSameAddress.postcode')} placeholder="Post Code" missingKey="Next of kin — postcode" value={ilr.nextOfKin.postcode ?? ''} onChange={(v) => set({ nextOfKin: { ...ilr.nextOfKin, postcode: v } })} />
            <LabeledInput required={required} layout="wide" label={t('xilr.nokSameAddress.address')} missingKey="Next of kin — address" value={ilr.nextOfKin.address ?? ''} onChange={(v) => set({ nextOfKin: { ...ilr.nextOfKin, address: v } })} />
          </>
        )}
      </>
    ),

    'xilr.h.eligibility': ({ children }) => <Fieldset legend={t('xilr.h.eligibility.title')}>{children}</Fieldset>,
    'xilr.employedInEngland': ({ required }) => <YesNoRadio required={required} legend={t('xilr.employedInEngland.label')} name="e-eng" error={yn('Employed in England')} value={ilr.eligibility.employedInEngland} onChange={(v) => set({ eligibility: { ...ilr.eligibility, employedInEngland: v } })} />,
    'xilr.countryOfResidence': ({ required }) => <LabeledSelect required={required} readOnly={locked('eligibility.countryOfResidence')} label={t('xilr.countryOfResidence.label')} missingKey="Country of residence" value={ilr.eligibility.countryOfResidence} options={COUNTRY_OPTIONS} onChange={(v) => set({ eligibility: { ...ilr.eligibility, countryOfResidence: v } })} />,
    'xilr.ukEeaNational': ({ required }) => <YesNoRadio required={required} readOnly={locked('eligibility.ukEeaNational')} legend={t('xilr.ukEeaNational.label')} name="e-ukeea" error={yn('UK / EEA national')} value={ilr.eligibility.ukEeaNational} onChange={(v) => set({ eligibility: { ...ilr.eligibility, ukEeaNational: v } })} />,
    'xilr.nationality': ({ required }) => <LabeledSelect required={required} readOnly={locked('eligibility.nationality')} label={t('xilr.nationality.label')} missingKey="Nationality" value={ilr.eligibility.nationality} options={NATIONALITY_OPTIONS} onChange={(v) => set({ eligibility: { ...ilr.eligibility, nationality: v } })} />,
    'xilr.resident3Years': ({ required }) => <YesNoRadio required={required} readOnly={locked('eligibility.residentPrev3Years', true)} legend={IlrText.residentPrev3Years} name="e-res3" error={yn('Ordinary residence in the UK and Islands for 3 years')} value={ilr.eligibility.residentPrev3Years} onChange={(v) => set({ eligibility: { ...ilr.eligibility, residentPrev3Years: v } })} />,
    'xilr.yearsInUk': ({ required }) => ilr.eligibility.residentPrev3Years === false && <LabeledInput required={required} readOnly={locked('eligibility.yearsInUk')} layout="short" label={t('xilr.yearsInUk.label')} type="number" missingKey="Years in the UK" value={ilr.eligibility.yearsInUk != null ? String(ilr.eligibility.yearsInUk) : ''} onChange={(v) => set({ eligibility: { ...ilr.eligibility, yearsInUk: v ? Number(v) : undefined } })} />,
    'xilr.workPermit': ({ required }) => ilr.eligibility.ukEeaNational === false && <YesNoRadio required={required} legend={t('xilr.workPermit.label')} name="e-wp" error={yn('Requires a work permit')} value={ilr.eligibility.requiresWorkPermit} onChange={(v) => set({ eligibility: { ...ilr.eligibility, requiresWorkPermit: v } })} />,
    'xilr.residencyStatus': ({ required }) => <LabeledSelect required={required} readOnly={locked('eligibility.residencyStatus')} label={t('xilr.residencyStatus.label')} missingKey="Residency status" value={residencyStatus} options={residencyOptions} placeholder="Please select" onChange={(v) => set({ eligibility: { ...ilr.eligibility, residencyStatus: v } })} />,
    'xilr.evidence': ({ required }) => (
      <div className="pt-3">
        <RichText
          source={evidenceIntro}
          classes={{ container: 'mb-2 space-y-2 text-[12px] leading-relaxed text-foreground-500' }}
        />
        {residencyEvidence && (
          <p className="mb-2 text-[12px] leading-relaxed text-foreground-600" role="status">
            {residencyEvidence}
          </p>
        )}
        <label className="block text-[12px] text-foreground-700">Evidence description{required && <span className="text-red-500"> *</span>}
        <textarea
          required={required}
          aria-label="Evidence description"
          rows={2}
          value={ilr.eligibility.evidenceDescription}
          onChange={(e) => set({ eligibility: { ...ilr.eligibility, evidenceDescription: e.target.value } })}
          placeholder={t('xilr.evidence.placeholder')}
          aria-invalid={evidenceMissing || undefined}
          className={`${inputClass} mb-2${evidenceMissing ? invalidClass : ''}`}
        />
        </label>
        {evidenceMissing && <div className="mb-2"><FieldError message="Please describe the evidence provided." /></div>}
        {/* Stored in Azure with its blob path on the Extended_ILR row, not in the answers. */}
        <IlrEligibilityEvidence />
      </div>
    ),

    'xilr.h.employer': ({ children }) => <Fieldset legend={t('xilr.h.employer.title')} intro={!isCommercial && layout.texts?.['xilr.h.employer.intro'] == null ? "Please provide your employer's company address:" : t('xilr.h.employer.intro')}>
      {board?.contact?.eligibilityRepresentative && <p className="mb-3 text-[12px] text-foreground-600">
        Employer representative recorded in your Eligibility Application: {board.contact.eligibilityRepresentative.name} {board.contact.eligibilityRepresentative.email}.
        Please enter your line manager separately below.
      </p>}{children}</Fieldset>,
    'xilr.employerName': ({ required }) => <LabeledInput required={required} readOnly={locked('employer.organisationName')} layout="wide" label={t('xilr.employerName.label')} missingKey="Employer — organisation name" value={ilr.employer.organisationName} onChange={(v) => set({ employer: { ...ilr.employer, organisationName: v } })} />,
    'xilr.employerPostcode': ({ required }) => <LabeledInput required={required} readOnly={locked('employer.postcode')} layout="short" label={t('xilr.employerPostcode.label')} missingKey="Employer — postcode" value={ilr.employer.postcode} onChange={(v) => set({ employer: { ...ilr.employer, postcode: v } })} />,
    'xilr.employerAddress': ({ required }) => <LabeledInput required={required} readOnly={locked('employer.address')} layout="wide" label={t('xilr.employerAddress.label')} missingKey="Employer — address" value={ilr.employer.address} onChange={(v) => set({ employer: { ...ilr.employer, address: v } })} />,
    'xilr.employerCity': ({ required }) => <LabeledInput required={required} readOnly={locked('employer.city')} label={t('xilr.employerCity.label')} missingKey="Employer — city" value={ilr.employer.city} onChange={(v) => set({ employer: { ...ilr.employer, city: v } })} />,
    'xilr.lineManagerName': ({ required }) => <LabeledInput required={required} label={t('xilr.lineManagerName.label')} missingKey="Line manager — name" value={ilr.employer.lineManagerName} onChange={(v) => set({ employer: { ...ilr.employer, lineManagerName: v } })} />,
    'xilr.lineManagerEmail': ({ required }) => <LabeledInput required={required} layout="wide" label={t('xilr.lineManagerEmail.label')} type="email" missingKey="Line manager — email" value={ilr.employer.lineManagerEmail} onChange={(v) => set({ employer: { ...ilr.employer, lineManagerEmail: v } })} />,
    'xilr.lineManagerPhone': ({ required }) => <LabeledInput required={required} label={t('xilr.lineManagerPhone.label')} type="tel" missingKey="Line manager — phone" value={ilr.employer.lineManagerPhone} onChange={(v) => set({ employer: { ...ilr.employer, lineManagerPhone: v } })} />,

    'xilr.h.otherTraining': ({ children }) => <Fieldset legend={t('xilr.h.otherTraining.title')}>{children}</Fieldset>,
    'xilr.otherTraining': ({ required }) => (
      <>
        <YesNoRadio required={required} readOnly={locked('otherTraining.attended12m')} legend={t('xilr.otherTraining.label')} name="ot-gov" error={yn('Other training in the last 12 months')} value={ilr.otherTraining.attended12m} onChange={(v) => set({ otherTraining: { ...ilr.otherTraining, attended12m: v } })} />
        {ilr.otherTraining.attended12m && (
          <LabeledInput required={required} readOnly={locked('otherTraining.completedWhen')} label={t('xilr.otherTraining.when')} type="date" missingKey="Other training — when completed" value={ilr.otherTraining.completedWhen} onChange={(v) => set({ otherTraining: { ...ilr.otherTraining, completedWhen: v } })} />
        )}
      </>
    ),

    'xilr.h.circumstances': ({ children }) => <Fieldset legend={t('xilr.h.circumstances.title')}>{children}</Fieldset>,
    'xilr.caring': ({ required }) => <LabeledTextarea required={required} layout="long" label={t('xilr.caring.label')} missingKey="Caring responsibilities" value={ilr.circumstances.caringResponsibilities} onChange={(v) => set({ circumstances: { ...ilr.circumstances, caringResponsibilities: v } })} />,
    'xilr.otherCircumstances': ({ required }) => <LabeledTextarea required={required} layout="long" label={t('xilr.otherCircumstances.label')} missingKey="Other personal circumstances" value={ilr.circumstances.other} onChange={(v) => set({ circumstances: { ...ilr.circumstances, other: v } })} />,
    'xilr.careLeaver': ({ required }) => <YesNoRadio required={required} legend={t('xilr.careLeaver.label')} name="pc-care" error={yn('Care leaver')} value={ilr.circumstances.careLeaver} onChange={(v) => set({ circumstances: { ...ilr.circumstances, careLeaver: v } })} />,


    // Replaced the age questions, media consent, the learning declaration and
    // the provider declaration. Wording shared with the PDF (ilrAdditionalText).
    'xilr.h.additional': ({ children }) => <Fieldset legend={t('xilr.h.additional.title')}>{children}</Fieldset>,
    'xilr.residenceForEducation': ({ required }) => <>
      <YesNoRadio required={required} readOnly={locked('additionalInformation.residenceForFullTimeEducation', true)} optionLabels={{ Yes: 'Yes — I have lived in the UK mainly or solely for full-time education', No: 'No — I have not lived in the UK mainly or solely for full-time education' }} legend={IlrText.residenceForFullTimeEducation} name="e-education-residence" error={yn('Residence for full-time education')} value={ai.residenceForFullTimeEducation ?? null} onChange={(v) => setAi({ residenceForFullTimeEducation: v })} />
      {ai.residenceForFullTimeEducation == null && !isCommercial && <p className="text-[12px] text-amber-700">Eligibility answer missing. Ask an authorised administrator to confirm it.</p>}
    </>,
    'xilr.ehcp': ({ required }) => (
      <>
        <h4 className="text-[13px] font-heading font-semibold text-foreground-800 pt-4 pb-1">{t('xilr.ehcp.heading')}</h4>
        <p className="text-[12px] text-foreground-500 pb-2 leading-relaxed">{t('xilr.ehcp.sharing')}</p>
        <LabeledSelect required={required} label={t('xilr.ehcp.label')} missingKey="EHCP" value={ai.ehcp} options={YES_NO_SELECT} onChange={(v) => setAi({ ehcp: v })} />
        <p className="text-[12px] text-foreground-500 py-2 leading-relaxed">{t('xilr.ehcp.use')}</p>
      </>
    ),
    'xilr.atLeast50Percent': ({ required }) => <YesNoRadio required={required} readOnly={locked('declarations.atLeast50PercentEngland', true)} legend={IlrText.atLeast50PercentEngland} name="d-50pc" error={yn('At least 50% of working hours in England')} value={ilr.declarations.atLeast50PercentEngland ?? null} onChange={(v) => set({ declarations: { ...ilr.declarations, atLeast50PercentEngland: v } })} />,
    'xilr.wageRate': ({ required }) => (
      <>
        <LabeledSelect required={required} label={t('xilr.wageRate.label')} missingKey="Wage rate band" value={ilr.declarations.wageRateBand} options={[...IlrText.wageRateOptions]} onChange={(v) => set({ declarations: { ...ilr.declarations, wageRateBand: v } })} />
        <p className="text-[12px] text-foreground-500 py-2 leading-relaxed">
          {t('xilr.wageRate.linkIntro')}{' '}
          <a href={IlrText.wageRateLink} target="_blank" rel="noreferrer" className="text-primary-600 hover:underline">
            {IlrText.wageRateLink}
          </a>
        </p>
      </>
    ),
    'xilr.knownByOtherName': ({ required }) => (
      <>
        {/* Answering No clears the listed names, so a hidden answer is never saved or printed. */}
        <YesNoRadio required={required} legend={t('xilr.knownByOtherName.label')} name="d-othername" error={yn('Known by another name')} value={ilr.declarations.knownByOtherName} onChange={(v) => set({ declarations: { ...ilr.declarations, knownByOtherName: v }, ...(v ? {} : { additionalInformation: { ...ai, otherNames: '' } }) })} />
        {ilr.declarations.knownByOtherName === true && (
          <LabeledTextarea required={required} layout="long" label={t('xilr.knownByOtherName.otherNames')} value={ai.otherNames} onChange={(v) => setAi({ otherNames: v })} />
        )}
      </>
    ),
    'xilr.plrAccessAware': ({ required }) => (
      <>
        <p className="text-[12px] text-foreground-600 font-medium pt-3 pb-2 leading-relaxed">{t('xilr.plrAccessAware.record')}</p>
        <p className="text-[12px] text-foreground-500 pb-2 leading-relaxed">{t('xilr.plrAccessAware.sharing')}</p>
        <YesNoRadio required={required} legend={t('xilr.plrAccessAware.label')} name="d-plraccess" error={yn('Aware provider will access PLR')} value={ilr.declarations.plrAccessAware} onChange={(v) => set({ declarations: { ...ilr.declarations, plrAccessAware: v } })} />
      </>
    ),

  };

  return (
    <div className={learnerPresentation ? styles.form : undefined} data-extended-ilr={learnerPresentation ? '' : undefined}>
      <StepHeading title={title} subtitle={t('step.ilr.subtitle')} />
      <div className={learnerPresentation ? '' : 'max-w-3xl'}>
        <StepItems slug="ilr" renderers={renderers} />
      </div>
    </div>
  );
}
