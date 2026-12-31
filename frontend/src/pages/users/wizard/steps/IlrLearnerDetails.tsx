import { useEffect, useLayoutEffect, useState, type ReactNode } from 'react';
import { ageFromDob, useWizard, WizardContext } from "../WizardContext.helpers";
import { onCachedResourceScopeChange } from '@/api/cachedRequest';
import { fetchExtendedIlr, type ExtendedIlrResponse } from '@/api/extendedIlr';
import type { IlrFieldPolicy, IlrLearnerRecord } from '@/api/ilrLearnerRecord';
import { ilrRecordSnapshot } from '../stepSnapshots';
import { FieldRow, YesNoRadio, inputClass } from '../../components/ui';
import { LabeledInput, LabeledSelect, SignatureField, StepHeading } from './fields';
import { ILR_SIGNATURE_LABEL, ilrDetailsMissing } from '../validation';
import { FieldError, invalidClass } from '../stepErrors';
import { fieldMessage, requiredMessage, useMissing, useMissingCheck } from "../stepErrors.helpers";
import { NI_RE } from '../layout/registry';
import { COUNTRY_OPTIONS } from '@/lib/countries';
import { StepItems, type ItemRenderer } from '../layout/StepItems';
import { useStepTitle } from '../layout/useLayout';
import { useText } from '../layout/textsContext';
import { useAuth } from '@/hooks/useAuth.helpers';
import { RichText } from '../layout/RichText';
import type { IlrLearnerDetails as IlrLearnerDetailsState } from '../../types';
import EnrolmentSignature from './EnrolmentSignature';
import { SEX_OPTIONS } from '@/mocks/enrolment-console';
import { LEARNER_TITLE_OPTIONS } from '@/lib/learnerTitles';
import { ADHD_HEALTH_OPTION, HEALTH_CONDITIONS, NONDISCLOSURE_CODES, healthLabel } from '../ilrHealthOptions';
import {
  BENEFIT_CLAIM_BASIS_OPTIONS,
  EMPLOYMENT_STATUS_OPTIONS,
  ETHNICITY_OPTIONS,
  IN_PAID_EMPLOYMENT,
  LEGAL_SEX_OPTIONS,
  LENGTH_OF_UNEMPLOYMENT_OPTIONS,
  NOT_IN_PAID_EMPLOYMENT,
  NO_BENEFITS,
  PRIOR_ATTAINMENT_OPTIONS,
  STATE_BENEFIT_OPTIONS,
  employmentStatusOptionText,
  labels,
} from '../ilrLearnerDetailsOptions';

/**
 * ILR Learner Details — the Individualised Learner Record's learner details,
 * health, education and employment questions, and its privacy declaration.
 *
 * Separate from the Extended ILR step and stored separately
 * (enrolment."Wizard_Ilr_Learner_Details"). Current identity/contact fields
 * belong to the learner record. Server-owned field provenance protects supplied
 * values while permitting first-time answers until learner finalisation.
 */

function Section({ title, children, paired = false }: { title: string; children: ReactNode; paired?: boolean }) {
  return (
    <section className="mb-6" data-enrolment-field-layout={paired ? 'paired' : undefined}>
      <h3 className="mb-2 border-b-2 border-primary-100 pb-1.5 font-heading text-[14px] font-semibold text-foreground-900">
        <span className="border-b-2 border-primary-500 pb-1.5">{title}</span>
      </h3>
      {children}
    </section>
  );
}

/** A Yes/No with the wizard's required star (when required), red while unanswered after Next. */
function RequiredYesNo({ missingKey, required = true, readOnly = false, ...props }: { legend: string; name: string; value: boolean | null; onChange: (v: boolean) => void; missingKey: string; required?: boolean; readOnly?: boolean }) {
  const missing = useMissing(missingKey);
  return <fieldset disabled={readOnly} className="min-w-0 border-0 p-0"><YesNoRadio {...props} legend={required ? `${props.legend} *` : props.legend} error={missing ? fieldMessage(missing, missingKey, requiredMessage(props.legend, 'choose')) : undefined} /></fieldset>;
}

function withProtectedAnswers<T extends object>(draft: T, current: Partial<T> | undefined, section: string, policy: IlrFieldPolicy): T {
  const corrections = Object.entries(current ?? {}).filter(([key]) => policy.fields[`${section}.${key}`]?.readOnly);
  return corrections.length ? { ...draft, ...Object.fromEntries(corrections) } : draft;
}

export default function IlrLearnerDetails() {
  const { auth, isAdmin } = useAuth();
  const wizard = useWizard();
  const { userId, isCommercial, draft: wizardDraft, setSection, board, layout, ilrFinalisedAt, ilrLegacyReadOnly,
    ilrCorrectionToken, ilrCorrectionError, ilrSavedAt, hydrated, readOnly, applyLearnerRecord, ilrFieldPolicy } = wizard;
  const kind = isCommercial ? 'commercial' : 'apprenticeship';
  const isStaff = auth.account?.role === 'staff' || auth.account?.role === 'admin';
  const learnerView = !isCommercial && !isStaff;
  const needsVerification = learnerView && !ilrFinalisedAt && !ilrLegacyReadOnly;
  const recordKey = JSON.stringify([ilrCorrectionToken, ilrFinalisedAt, ilrSavedAt]);
  const [sessionVersion, setSessionVersion] = useState(0);
  const requestKey = JSON.stringify([kind, userId, recordKey, sessionVersion]);
  const [recordResult, setRecordResult] = useState<{ key: string; record?: IlrLearnerRecord; error?: string }>();
  const [verification, setVerification] = useState<{ key: string; result?: ExtendedIlrResponse; error?: string }>();
  const freshRecord = recordResult?.key === requestKey ? recordResult.record : undefined;
  const record = freshRecord ?? ilrRecordSnapshot.peek(kind, userId, recordKey);
  const verifiedIlr = verification?.key === requestKey ? verification.result : undefined;
  const authority = verifiedIlr?.meta;
  const recordError = (recordResult?.key === requestKey && recordResult.error) ||
    (verification?.key === requestKey && verification.error);
  const currentPolicy = authority?.ilrFieldPolicy ?? ilrFieldPolicy;
  const verifiedDraft = verifiedIlr?.draft;
  const verifiedPolicy = authority?.ilrFieldPolicy;
  const draft = verifiedDraft && verifiedPolicy ? {
    ...wizardDraft,
    personalDetails: freshRecord?.ilrFieldPolicy ? wizardDraft.personalDetails :
      withProtectedAnswers(wizardDraft.personalDetails, verifiedDraft.personalDetails, 'personalDetails', verifiedPolicy),
    ilrDetails: withProtectedAnswers(wizardDraft.ilrDetails, verifiedDraft.ilrDetails, 'ilrDetails', verifiedPolicy),
    custom: withProtectedAnswers(wizardDraft.custom ?? {}, verifiedDraft.custom, 'custom', verifiedPolicy),
  } : wizardDraft;
  const waitingForPolicy = needsVerification && !authority?.ilrFieldPolicy;
  const locked = Boolean((ilrFinalisedAt || ilrLegacyReadOnly) && !isCommercial && !readOnly);
  const completedReadOnly = !isCommercial && !isAdmin && Boolean(
    ilrFinalisedAt || ilrLegacyReadOnly || authority?.ilrFinalisedAt || authority?.ilrLegacyReadOnly);
  const title = useStepTitle('ilr-details', 'ILR');
  const t = useText();
  const missing = useMissingCheck();
  const d = draft.ilrDetails;
  const shows = (key: string) => layout?.steps.find(step => step.slug === 'ilr-details')?.items
    .some(item => item.key === key && !item.hidden);
  const fieldReadOnly = (path: string) => !isCommercial && !isAdmin &&
    (completedReadOnly || isStaff || waitingForPolicy || !currentPolicy || currentPolicy.fields[path]?.readOnly === true ||
      freshRecord?.ilrFieldPolicy?.fields[path]?.readOnly === true);
  const set = (patch: Partial<IlrLearnerDetailsState>) => {
    const permitted = Object.fromEntries(Object.entries(patch).filter(([key]) => !fieldReadOnly(`ilrDetails.${key}`)));
    if (Object.keys(permitted).length) setSection('ilrDetails', { ...d, ...permitted });
  };
  const setPersonal = (key: string, value: string) => {
    if (!fieldReadOnly(`personalDetails.${key}`)) setSection('personalDetails', {
      ...draft.personalDetails, [key]: value, ...(key === 'dob' ? { age: ageFromDob(value) } : {}),
    });
  };

  const identity = { ...(record ? { firstName: record.givenNames, lastName: record.familyName,
    email: record.email, phone: record.telephone, dob: record.dateOfBirth,
    country: record.country, currentPostcode: record.currentPostcode,
    addressLine1: record.addressLine1, addressLine2: record.addressLine2,
    addressLine3: record.addressLine3, addressLine4: record.addressLine4 } : {}), ...draft.personalDetails };
  const [healthSearch, setHealthSearch] = useState('');
  useLayoutEffect(() => {
    if (learnerView && hydrated === false) return;
    let active = true;
    const unsubscribe = onCachedResourceScopeChange(() => {
      active = false;
      setSessionVersion(version => version + 1);
    });
    void ilrRecordSnapshot.read(kind, userId, recordKey, true).then(fresh => {
      if (!active) return;
      if (learnerView && fresh.ilrFieldPolicy) applyLearnerRecord?.(fresh);
      setRecordResult({ key: requestKey, record: fresh });
    }).catch((error: Error) => {
      if (active) setRecordResult({ key: requestKey, error: error.message });
    });
    // The learner-record endpoint has no signing status or current corrected custom answers.
    if (learnerView) void fetchExtendedIlr(kind, userId, { force: true }).then(result => {
      if (!active) return;
      setVerification({ key: requestKey, result, error: result.meta.ilrFieldPolicy ? undefined :
        'We could not verify which fields you can edit. Refresh and try again.' });
    }).catch(() => {
      if (active) setVerification({ key: requestKey, error: 'We could not verify your ILR. Refresh and try again.' });
    });
    return () => { active = false; unsubscribe(); };
  }, [kind, userId, requestKey, recordKey, learnerView, hydrated, applyLearnerRecord]);

  useEffect(() => {
    if (!isCommercial || !freshRecord?.dateOfBirth || locked || draft.personalDetails.dob === freshRecord.dateOfBirth) return;
    setSection('personalDetails', {
      ...draft.personalDetails, dob: freshRecord.dateOfBirth, age: ageFromDob(freshRecord.dateOfBirth),
    });
  }, [freshRecord?.dateOfBirth, draft.personalDetails, isCommercial, locked, setSection]);

  // "Since birth" means the years at this address are the learner's age, from
  // the date of birth on their record (or their Personal details as a fallback).
  const ageYears = ageFromDob(draft.personalDetails.dob || freshRecord?.dateOfBirth || '') ?? null;

  // Everything this step fills in by itself, as ONE update: separate updates in
  // the same render would each start from the same stale section and the later
  // one would undo the earlier. An answer the learner already gave is kept.
  //  * the prior postcode starts as the current one (most learners have not
  //    moved since enrolling), and the NI number as the one staff verified;
  //  * "Since birth" keeps the years in step with the learner's age.
  // The certification signature is deliberately NOT filled in: the learner
  // signs it themselves, by clicking to sign.
  useEffect(() => {
    const fill: Partial<IlrLearnerDetailsState> = {};
    if (freshRecord?.nationalInsuranceNumber && !d.niNumber && d.niApplied !== true) fill.niNumber = freshRecord.nationalInsuranceNumber;
    if (d.sinceBirth === true && ageYears !== null && d.yearsAtAddress !== ageYears) fill.yearsAtAddress = ageYears;
    const permittedDefaults = isCommercial ? fill : 'yearsAtAddress' in fill ? { yearsAtAddress: fill.yearsAtAddress } : {};
    if (!locked && Object.keys(permittedDefaults).length) set(permittedDefaults);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [freshRecord, waitingForPolicy, ageYears, d.sinceBirth]);

  const niError = !d.niNumber.trim() && missing('National Insurance number')
    ? 'Enter your National Insurance number.'
    : d.niNumber.trim() && !NI_RE.test(d.niNumber.trim())
      ? 'Enter a valid National Insurance number' : '';
  const legalSexMissing = Boolean(missing('Legal Sex'));
  const yearsMissing = Boolean(missing('How long have you been at this address (years)?'));
  const benefitsMissing = Boolean(missing('State benefits'));
  const healthMissing = Boolean(missing('Health conditions'));
  const primaryHealthMissing = Boolean(missing('Primary health condition'));
  const hoursMissing = Boolean(missing('Working hours per week'));
  const supportMissing = Boolean(missing('Additional support details'));
  const signatoryName = record ? [record.givenNames, record.familyName].filter(Boolean).join(' ') : '';
  // The certification comes last: clicking to sign while a required question
  // is unanswered lists what is missing instead. Same rule as the step's
  // completeness check, so the two cannot disagree.
  const missingBeforeSign = ilrDetailsMissing(draft, layout).filter((label) => ![ILR_SIGNATURE_LABEL, 'Your signature'].includes(label));
  const noop = () => {};

  // Follow-up questions depend on earlier answers. Changing an answer clears the
  // follow-ups it no longer asks, so a hidden question never keeps a stale value.
  const inPaidEmployment = d.employmentStatus === IN_PAID_EMPLOYMENT;
  const notInPaidEmployment = NOT_IN_PAID_EMPLOYMENT.includes(d.employmentStatus);
  const claimsBenefit = Boolean(d.stateBenefits) && d.stateBenefits !== NO_BENEFITS;
  const selectedHealthCodes = d.healthConditionCodes ?? [];
  const reportableHealthCodes = selectedHealthCodes.filter(code => code !== ADHD_HEALTH_OPTION);
  const adhdNeedsCategory = selectedHealthCodes.includes(ADHD_HEALTH_OPTION) && !reportableHealthCodes.length;
  const nondisclosure = selectedHealthCodes.some(code => NONDISCLOSURE_CODES.has(code));
  const needsSupportDetail = !nondisclosure;
  const toggleHealthCode = (code: string) => {
    const selected = selectedHealthCodes.includes(code);
    const next = selected ? selectedHealthCodes.filter(value => value !== code)
      : NONDISCLOSURE_CODES.has(code) ? [code]
      : [...selectedHealthCodes.filter(value => !NONDISCLOSURE_CODES.has(value)), code];
    set({
      healthConditionCodes: next,
      primaryHealthConditionCode: next.includes(d.primaryHealthConditionCode ?? '') ? d.primaryHealthConditionCode : '',
      additionalSupportDetails: !next.some(value => NONDISCLOSURE_CODES.has(value)) ? d.additionalSupportDetails ?? '' : '',
    });
  };
  const changeEmploymentStatus = (status: string) => set({
    employmentStatus: status,
    ...(status === IN_PAID_EMPLOYMENT ? {} : { employmentStartDate: '', jobTitle: '', selfEmployed: null, workingHoursPerWeek: '' }),
    ...(NOT_IN_PAID_EMPLOYMENT.includes(status)
      ? { lengthOfUnemployment: d.lengthOfUnemployment || '' }
      : { lengthOfUnemployment: '', volunteers: null }),
  });

  // One renderer per item in layout/registry.ts; the layout decides order,
  // which are shown and which are required.
  const renderers: Record<string, ItemRenderer> = {
    // Kept as a layout/validation key for published layouts. The visible
    // control is rendered inside ild.record so it sits after learner names.
    'ild.title': () => null,
    'pd.signature': () => <EnrolmentSignature />,
    'pd.firstName': () => isCommercial && !shows('ild.record') ? <LabeledInput label={t('pd.firstName.label')}
      missingKey="First Name" value={identity.firstName ?? ''} onChange={v => setPersonal('firstName', v)} readOnly={!isStaff} /> : null,
    'pd.lastName': () => isCommercial && !shows('ild.record') ? <LabeledInput label={t('pd.lastName.label')}
      missingKey="Last Name" value={identity.lastName ?? ''} onChange={v => setPersonal('lastName', v)} readOnly={!isStaff} /> : null,
    'pd.email': () => isCommercial && !shows('ild.email') ? <LabeledInput label={t('pd.email.label')}
      type="email" missingKey="Email" value={identity.email ?? ''} onChange={v => setPersonal('email', v)} readOnly={!isStaff} /> : null,
    'pd.phone': () => isCommercial && !shows('ild.telephone') ? <LabeledInput label={t('pd.phone.label')}
      type="tel" missingKey="Phone" value={identity.phone ?? ''} onChange={v => setPersonal('phone', v)} readOnly={!isStaff} /> : null,
    'pd.dob': () => isCommercial && !shows('ild.dob') ? <><LabeledInput label={t('pd.dob.label')}
      type="date" missingKey="Date of Birth" value={identity.dob ?? ''} onChange={v => setPersonal('dob', v)} readOnly={!isStaff} />
      <LabeledInput label={t('pd.dob.ageLabel')} type="number" value={draft.personalDetails.age == null ? '' : String(draft.personalDetails.age)}
        readOnly onChange={() => {}} /></> : null,
    'pd.address': () => <LabeledInput label={t('pd.address.label')} missingKey="Address" value={identity.address ?? ''}
      onChange={v => setPersonal('address', v)} readOnly={!isStaff} />,
    'pd.sex': () => <LabeledSelect label={t('pd.sex.label')} missingKey="Sex" value={identity.sex ?? ''}
      options={SEX_OPTIONS} onChange={v => setPersonal('sex', v)} readOnly={!isStaff} />,
    'ild.h.learner': ({ children }) => (
      <Section title={t('ild.h.learner.title')} paired>
        {recordError && (
          <p className="mb-2 text-[12px] text-red-600"><i className="ri-error-warning-line mr-1" />{recordError}</p>
        )}
        <p className="mb-2 text-[12px] text-foreground-500">{t('ild.h.learner.intro')}</p>
        {children}
      </Section>
    ),
    'ild.record': () => (
      <>
        <LabeledInput label={t('ild.record.familyName')} missingKey="Family name" required value={identity.lastName ?? record?.familyName ?? ''} onChange={v => setPersonal('lastName', v)} readOnly={isCommercial || fieldReadOnly('personalDetails.lastName')} />
        <LabeledInput label={t('ild.record.givenNames')} missingKey="Given names" required value={identity.firstName ?? record?.givenNames ?? ''} onChange={v => setPersonal('firstName', v)} readOnly={isCommercial || fieldReadOnly('personalDetails.firstName')} />
        {!isCommercial && <LabeledSelect
          label={t('ild.title.label')}
          ariaLabel={t('ild.title.label')}
          value={identity.title ?? ''}
          readOnly={fieldReadOnly('personalDetails.title')}
          options={draft.personalDetails.title && !LEARNER_TITLE_OPTIONS.includes(draft.personalDetails.title)
            ? [draft.personalDetails.title, ...LEARNER_TITLE_OPTIONS] : LEARNER_TITLE_OPTIONS}
          required
          missingKey="Title"
          onChange={value => setPersonal('title', value)}
        />}
        {!isCommercial && <>
          <LabeledSelect label="Country of residence" missingKey="Country of residence" required value={identity.country ?? ''} readOnly={fieldReadOnly('personalDetails.country')}
            options={draft.personalDetails.country && !COUNTRY_OPTIONS.includes(draft.personalDetails.country)
              ? [draft.personalDetails.country, ...COUNTRY_OPTIONS] : COUNTRY_OPTIONS}
            onChange={(value) => setPersonal('country', value)} />
          <LabeledInput label={t('ild.record.address1')} missingKey="Address line 1" required placeholder="Street Address" value={identity.addressLine1 ?? ''} readOnly={fieldReadOnly('personalDetails.addressLine1')}
            onChange={(value) => setPersonal('addressLine1', value)} />
          <LabeledInput label={t('ild.record.address2')} placeholder="Address Line 2" value={identity.addressLine2 ?? ''} readOnly={fieldReadOnly('personalDetails.addressLine2')}
            onChange={(value) => setPersonal('addressLine2', value)} />
          <LabeledInput label={t('ild.record.address3')} missingKey="Address line 3" required placeholder="Town or City" value={identity.addressLine3 ?? ''} readOnly={fieldReadOnly('personalDetails.addressLine3')}
            onChange={(value) => setPersonal('addressLine3', value)} />
          <LabeledInput label={t('ild.record.address4')} placeholder="County" value={identity.addressLine4 ?? ''} readOnly={fieldReadOnly('personalDetails.addressLine4')}
            onChange={(value) => setPersonal('addressLine4', value)} />
        </>}
      </>
    ),
    'ild.dob': () => <LabeledInput label={t('ild.record.dateOfBirth')} missingKey="Date of birth" type="date" required
      value={identity.dob ?? record?.dateOfBirth ?? ''}
      readOnly={isCommercial ? !freshRecord || Boolean(freshRecord.dateOfBirth) || !isStaff : fieldReadOnly('personalDetails.dob')}
      onChange={value => setPersonal('dob', value)} />,
    'ild.currentPostcode': () => (
      <LabeledInput label={t('ild.record.currentPostcode')} missingKey="Current postcode" required
        value={identity.currentPostcode ?? ''}
        readOnly={fieldReadOnly('personalDetails.currentPostcode')}
        onChange={value => setPersonal('currentPostcode', value.toUpperCase())}
      />
    ),
    'ild.yearsAtAddress': ({ required }) => (
      <FieldRow label={t('ild.yearsAtAddress.label')} required={required}>
        <div className="flex flex-wrap items-center gap-4">
          <input
            type="number"
            min={0}
            max={120}
            aria-label="Years at this address"
            aria-invalid={yearsMissing || undefined}
            value={d.sinceBirth ? ageYears ?? '' : d.yearsAtAddress ?? ''}
            disabled={d.sinceBirth === true || fieldReadOnly('ilrDetails.yearsAtAddress')}
            title={d.sinceBirth ? 'Worked out from your date of birth' : undefined}
            onChange={(e) => {
              const n = e.target.value === '' ? null : Math.max(0, Math.min(120, Math.floor(Number(e.target.value))));
              set({ yearsAtAddress: Number.isNaN(n) ? null : n });
            }}
            // Grey when worked out from the date of birth, like the other
            // values this step fills in itself.
            className={`${inputClass} !w-28 disabled:!bg-background-200 disabled:!border-foreground-200 disabled:!text-foreground-600 disabled:cursor-default${yearsMissing ? invalidClass : ''}`}
          />
          <label className="inline-flex cursor-pointer items-center gap-1.5 text-[12px] text-foreground-700">
            <input
              type="checkbox"
              checked={d.sinceBirth === true}
              disabled={fieldReadOnly('ilrDetails.sinceBirth')}
              // Ticking fills the years with the learner's age; unticking
              // clears it for them to type how long they have lived there.
              onChange={(e) => set({ sinceBirth: e.target.checked, yearsAtAddress: e.target.checked ? ageYears : null })}
              className="accent-primary-500"
            />
            {t('ild.yearsAtAddress.sinceBirth')}
          </label>
        </div>
        {yearsMissing && <FieldError message="Enter the number of years at this address, or select Since birth." />}
      </FieldRow>
    ),
    'ild.telephone': () => <LabeledInput label={t('ild.telephone.label')} missingKey="Telephone number" required
      value={identity.phone ?? ''}
      onChange={value => setPersonal('phone', value)}
      readOnly={isCommercial ? !isStaff || !freshRecord || Boolean(freshRecord.telephone) : fieldReadOnly('personalDetails.phone')} />,
    'ild.ni': ({ required }) => (
      <>
        <FieldRow label={t('ild.ni.label')} required={required || !isCommercial}>
          <input
            value={d.niNumber}
            readOnly={fieldReadOnly('ilrDetails.niNumber')}
            onChange={(e) => set({ niNumber: e.target.value.toUpperCase() })}
            placeholder="AB 12 34 56 C"
            aria-invalid={niError ? true : undefined}
            className={`${inputClass}${niError ? invalidClass : ''}`}
          />
          {niError && <FieldError message={niError} />}
        </FieldRow>
        {!isCommercial && !d.niNumber.trim() && <div className="mb-4 rounded-lg border border-foreground-100 bg-background-50 px-4 py-3 text-[12px] leading-relaxed text-foreground-700">
          <p>{t('ild.ni.help')}</p>
        </div>}
      </>
    ),
    'ild.email': () => <LabeledInput label={t('ild.email.label')} type="email" missingKey="Email" required={!isCommercial} value={identity.email ?? record?.email ?? ''} onChange={v => setPersonal('email', v)} readOnly={isCommercial || fieldReadOnly('personalDetails.email')} />,
    'ild.legalSex': ({ required }) => (
      <FieldRow label={t('ild.legalSex.label')} required={required}>
        <div role="radiogroup" aria-label={t('ild.legalSex.label')} className={`inline-flex items-center gap-5${legalSexMissing ? ' rounded-lg border border-red-500 px-2.5 py-1' : ''}`}>
          {LEGAL_SEX_OPTIONS.map((option) => (
            <label key={option} className="flex cursor-pointer items-center gap-1.5 text-[12px] text-foreground-700">
              <input
                type="radio"
                name="ilr-legal-sex"
                checked={d.legalSex === option}
                disabled={fieldReadOnly('ilrDetails.legalSex')}
                onChange={() => set({ legalSex: option })}
                aria-invalid={legalSexMissing || undefined}
                className="accent-primary-500"
              />
              {option}
            </label>
          ))}
        </div>
        {legalSexMissing && <div><FieldError message="Please select your legal sex." /></div>}
      </FieldRow>
    ),
    'ild.pronouns': ({ required }) => (
      <LabeledInput label={t('ild.pronouns.label')} missingKey="What pronouns do you use?" required={required} value={d.pronouns} readOnly={fieldReadOnly('ilrDetails.pronouns')} onChange={(v) => set({ pronouns: v })} />
    ),
    'ild.ethnicity': ({ required }) => (
      <LabeledSelect label={t('ild.ethnicity.label')} missingKey="Ethnicity" required={required} value={d.ethnicity} readOnly={fieldReadOnly('ilrDetails.ethnicity')} options={labels(ETHNICITY_OPTIONS)} onChange={(v) => set({ ethnicity: v })} />
    ),
    'ild.h.health': ({ children }) => <Section title={t('ild.h.health.title')}>{children}</Section>,
    'ild.disability': ({ required }) => (
      <RequiredYesNo
        legend={t('ild.disability.label')}
        name="ilr-disability"
        missingKey="Long-term disability, health problem or learning difficulty"
        required={required}
        value={d.longTermDisability}
        readOnly={fieldReadOnly('ilrDetails.longTermDisability')}
        onChange={(v) => set({ longTermDisability: v, ...(v ? {} : {
          healthConditionCodes: [], primaryHealthConditionCode: '', additionalSupportDetails: '',
        }) })}
      />
    ),
    'ild.healthConditions': () => d.longTermDisability === true && !isCommercial && (
      <FieldRow label={t('ild.healthConditions.label')} required>
        <div className={`rounded-lg border bg-background-50 p-3 ${healthMissing ? 'border-red-500' : 'border-foreground-200'}`}>
          {selectedHealthCodes.length > 0 && <div className="mb-3 flex flex-wrap gap-2" aria-label="Selected health conditions">
            {selectedHealthCodes.map(code => <span key={code} className="inline-flex max-w-full items-center gap-1.5 rounded-full bg-primary-100 px-2.5 py-1 text-[12px] text-foreground-900">
              <span className="truncate">{healthLabel(code)}</span>
              <button type="button" disabled={fieldReadOnly('ilrDetails.healthConditionCodes')} onClick={() => toggleHealthCode(code)} aria-label={`Remove ${healthLabel(code)}`}
                className="rounded-full px-1 font-semibold hover:bg-primary-200 focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-500">×</button>
            </span>)}
          </div>}
          {selectedHealthCodes.includes('15') && <p className="mb-2 text-[12px] text-foreground-700">
            Asperger’s syndrome has a historical ILR code that expired on 31 July 2025. The enrolment team will review how it is reported.
          </p>}
          {adhdNeedsCategory && <p className="mb-2 text-[12px] text-foreground-700">
            ADHD is recorded for learner support. Also select the ILR category that best describes how it affects your learning.
          </p>}
          <label className="block text-[12px] font-medium text-foreground-700" htmlFor="ilr-health-search">Search health conditions</label>
          <input id="ilr-health-search" type="search" value={healthSearch} onChange={event => setHealthSearch(event.target.value)}
            aria-invalid={healthMissing || undefined} placeholder="Type to filter the list" className={`${inputClass} mt-1 w-full${healthMissing ? invalidClass : ''}`} />
          <div role="group" className="mt-2 max-h-48 space-y-0.5 overflow-y-auto" aria-label="Health condition options">
            {HEALTH_CONDITIONS.filter(option => option.label.toLowerCase().includes(healthSearch.trim().toLowerCase())).map(option => (
              <label key={option.code} className="flex cursor-pointer items-start gap-2 rounded-md px-2 py-1.5 text-[12px] text-foreground-800 hover:bg-primary-50">
                <input type="checkbox" disabled={fieldReadOnly('ilrDetails.healthConditionCodes')} checked={selectedHealthCodes.includes(option.code)} onChange={() => toggleHealthCode(option.code)}
                  className="mt-0.5 accent-primary-500" />
                <span>{option.label}{'expired' in option && <span className="ml-1 text-foreground-500">(historical ILR code)</span>}</span>
              </label>
            ))}
            {!HEALTH_CONDITIONS.some(option => option.label.toLowerCase().includes(healthSearch.trim().toLowerCase())) &&
              <p className="px-2 py-2 text-[12px] text-foreground-600">No matching conditions.</p>}
          </div>
        </div>
        {healthMissing && <FieldError message={adhdNeedsCategory
          ? 'Select an ILR category alongside ADHD before signing.'
          : 'Select at least one health condition or a nondisclosure option.'} />}
      </FieldRow>
    ),
    'ild.primaryHealth': () => d.longTermDisability === true && !isCommercial && !nondisclosure && reportableHealthCodes.length > 0 && (
      <FieldRow label={t('ild.primaryHealth.label')} required>
        <select value={d.primaryHealthConditionCode ?? ''} disabled={fieldReadOnly('ilrDetails.primaryHealthConditionCode')} onChange={event => set({ primaryHealthConditionCode: event.target.value })}
          aria-label={t('ild.primaryHealth.label')}
          aria-invalid={primaryHealthMissing || undefined} className={`${inputClass} cursor-pointer${primaryHealthMissing ? invalidClass : ''}`}>
          <option value="">Select primary condition</option>
          {reportableHealthCodes.map(code => <option key={code} value={code}>{healthLabel(code)}</option>)}
        </select>
        {primaryHealthMissing && <FieldError message="Choose one of your selected health conditions." />}
      </FieldRow>
    ),
    'ild.additionalSupport': ({ required }) => d.longTermDisability === true && !isCommercial && needsSupportDetail && (
      <FieldRow label="If you require any additional support in order for you to successfully complete your apprenticeship, please specify the details below." required={required}>
        <textarea value={d.additionalSupportDetails ?? ''} readOnly={fieldReadOnly('ilrDetails.additionalSupportDetails')} onChange={event => set({ additionalSupportDetails: event.target.value })}
          aria-label="If you require any additional support in order for you to successfully complete your apprenticeship, please specify the details below."
          aria-invalid={supportMissing || undefined} maxLength={4000} rows={4} className={`${inputClass} min-h-24 w-full${supportMissing ? invalidClass : ''}`} />
        {supportMissing && <FieldError message="Describe the additional support you may need." />}
        <p className="mt-1 text-[12px] text-foreground-600">Describe what would help us support your learning.</p>
      </FieldRow>
    ),
    'ild.h.education': ({ children }) => <Section title={t('ild.h.education.title')}>{children}</Section>,
    'ild.highestQualification': ({ required }) => (
      <><LabeledSelect
        label={t('ild.highestQualification.label')}
        missingKey="Highest qualification achieved"
        required={required}
        value={d.highestQualification}
        readOnly={fieldReadOnly('ilrDetails.highestQualification')}
        options={d.highestQualification && !labels(PRIOR_ATTAINMENT_OPTIONS).includes(d.highestQualification)
          ? [d.highestQualification, ...labels(PRIOR_ATTAINMENT_OPTIONS)] : labels(PRIOR_ATTAINMENT_OPTIONS)}
        onChange={(v) => set({ highestQualification: v })}
      />
      {isAdmin && <LabeledInput label="Date Level Applies From" type="date"
        value={d.dateLevelAppliesFrom ?? ''}
        onChange={(value) => set({ dateLevelAppliesFrom: value })} />}
      </>
    ),
    'ild.h.employment': ({ children }) => <Section title={t('ild.h.employment.title')}>{children}</Section>,
    'ild.employmentStatus': ({ required }) => (
      <>
        <LabeledSelect label={t('ild.employmentStatus.label')} ariaLabel={t('ild.employmentStatus.label')} missingKey="Employment status" required={required} readOnly={fieldReadOnly('ilrDetails.employmentStatus')} value={d.employmentStatus}
          options={d.employmentStatus && !EMPLOYMENT_STATUS_OPTIONS.some(option => option.label === d.employmentStatus)
            ? [d.employmentStatus, ...labels(EMPLOYMENT_STATUS_OPTIONS)] : labels(EMPLOYMENT_STATUS_OPTIONS)}
          displayOption={employmentStatusOptionText} onChange={changeEmploymentStatus} />
        {isAdmin && !inPaidEmployment && <LabeledInput
          label="Date Status Applies"
          type="date"
          value={d.dateStatusApplies ?? ''}
          onChange={(value) => set({ dateStatusApplies: value })}
        />}
        {inPaidEmployment && (
          <>
            <LabeledInput
              label={t('ild.employmentStatus.startDate')}
              missingKey="Start date with employer"
              type="date"
              required={required}
              value={d.employmentStartDate ?? ''} readOnly={fieldReadOnly('ilrDetails.employmentStartDate')}
              onChange={(v) => set({ employmentStartDate: v })}
            />
            {isAdmin && <LabeledInput label="Date Status Applies" type="date"
              value={d.dateStatusApplies ?? ''}
              onChange={(value) => set({ dateStatusApplies: value })} />}
            <LabeledInput label={t('ild.employmentStatus.jobTitle')} missingKey="Job title" required={required} value={d.jobTitle ?? ''} readOnly={fieldReadOnly('ilrDetails.jobTitle')} onChange={(v) => set({ jobTitle: v })} />
            <RequiredYesNo legend={t('ild.employmentStatus.selfEmployed')} missingKey="Are you self employed?" required={required} readOnly={fieldReadOnly('ilrDetails.selfEmployed')} name="ilr-self-employed" value={d.selfEmployed ?? null} onChange={(v) => set({ selfEmployed: v })} />
            {isStaff && <>
              <LabeledInput
                label="Agreement Identifier"
                value={d.agreementIdentifier ?? ''}
                onChange={(value) => set({ agreementIdentifier: value.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 7) })}
              />
              <LabeledInput label="EDRS/ERN number (from organisation)" value={d.edrsErn ?? ''} onChange={noop} readOnly />
              <p className="mb-4 text-[12px] text-foreground-600">These official ILR values are staff-managed. If Agreement Identifier is blank, the valid value on the linked organisation is used. A new effective date creates a new history record; earlier records are not overwritten.</p>
            </>}
          </>
        )}
      </>
    ),
    'ild.fullTimeEducation': ({ required }) => (
      <>
        <RequiredYesNo
          legend={t('ild.fullTimeEducation.label')}
          name="ilr-fulltime"
          missingKey="Full-time education or training"
          required={required}
          value={d.fullTimeEducation} readOnly={fieldReadOnly('ilrDetails.fullTimeEducation')}
          onChange={(v) => set({ fullTimeEducation: v, expectedLeavingDate: v ? d.expectedLeavingDate : '' })}
        />
        {d.fullTimeEducation === true && (
          <LabeledInput
            label={t('ild.fullTimeEducation.leavingDate')}
            missingKey="Expected leaving date"
            required={required}
            type="date"
            value={d.expectedLeavingDate ?? ''} readOnly={fieldReadOnly('ilrDetails.expectedLeavingDate')}
            onChange={(v) => set({ expectedLeavingDate: v })}
          />
        )}
        {/* Asked of learners not in paid employment. Kept with this item, as
            before, so the questions read in their original order. */}
        {notInPaidEmployment && (
          <>
            <LabeledSelect
              label={t('ild.fullTimeEducation.unemployment')}
              missingKey="Length of unemployment"
              required={required}
              value={d.lengthOfUnemployment ?? ''} readOnly={fieldReadOnly('ilrDetails.lengthOfUnemployment')}
              options={labels(LENGTH_OF_UNEMPLOYMENT_OPTIONS)}
              onChange={(v) => set({ lengthOfUnemployment: v })}
            />
            <RequiredYesNo legend={t('ild.fullTimeEducation.volunteer')} missingKey="Do you volunteer?" readOnly={fieldReadOnly('ilrDetails.volunteers')} required={required} name="ilr-volunteer" value={d.volunteers ?? null} onChange={(v) => set({ volunteers: v })} />
          </>
        )}
      </>
    ),
    'ild.workingHours': () => !isCommercial && inPaidEmployment && (
      <FieldRow label={t('ild.workingHours.label')} required>
        <input type="number" min="0.01" max="168" step="0.01" inputMode="decimal"
          value={d.workingHoursPerWeek ?? ''} onChange={event => set({ workingHoursPerWeek: event.target.value })}
          readOnly={fieldReadOnly('ilrDetails.workingHoursPerWeek')}
          aria-label={t('ild.workingHours.label')} aria-invalid={hoursMissing || undefined}
          className={`${inputClass} !w-32${hoursMissing ? invalidClass : ''}`} />
        {hoursMissing && <FieldError message="Enter weekly working hours greater than 0 and no more than 168 (up to two decimal places)." />}
      </FieldRow>
    ),
    'ild.stateBenefits': ({ required }) => (
      <>
        <FieldRow label={t('ild.stateBenefits.label')} required={required}>
          <select
            disabled={fieldReadOnly('ilrDetails.stateBenefits')} value={d.stateBenefits}
            onChange={(e) => set({ stateBenefits: e.target.value, benefitClaimBasis: e.target.value === NO_BENEFITS ? '' : d.benefitClaimBasis })}
            aria-invalid={benefitsMissing || undefined}
            className={`${inputClass} cursor-pointer${benefitsMissing ? invalidClass : ''}`}
          >
            <option value="">Select...</option>
            {STATE_BENEFIT_OPTIONS.map((o) => <option key={o.label} value={o.label}>{o.label}</option>)}
          </select>
          {benefitsMissing && <FieldError message={fieldMessage(missing('State benefits'), 'State benefits', 'Please select your state benefits.')} />}
        </FieldRow>
        {claimsBenefit && (
          <LabeledSelect
            label={t('ild.stateBenefits.claimBasis')}
            missingKey="Benefit claim basis"
            required={required}
            value={d.benefitClaimBasis ?? ''} readOnly={fieldReadOnly('ilrDetails.benefitClaimBasis')}
            options={BENEFIT_CLAIM_BASIS_OPTIONS}
            onChange={(v) => set({ benefitClaimBasis: v })}
            placeholder=""
          />
        )}
      </>
    ),
    'ild.h.declaration': ({ children }) => <Section title={t('ild.h.declaration.title')}>{children}</Section>,
    'ild.declaration': () => (
      <>
        <RichText
          source={t('ild.declaration.privacy')}
          classes={{
            container: 'max-h-80 space-y-3 overflow-y-auto rounded-lg border border-foreground-100 bg-background-50 p-4 text-[12px] leading-relaxed text-foreground-700',
            list: 'mt-1 list-disc space-y-0.5 pl-5',
            link: 'text-primary-600 underline break-all',
          }}
        />
        <RichText
          source={t('ild.declaration.college')}
          classes={{
            container: 'mt-4 space-y-1 rounded-lg border border-foreground-100 p-4 text-[12px] leading-relaxed text-foreground-700',
            link: 'text-primary-600 underline',
          }}
        />
      </>
    ),
    'ild.signature': ({ required }) => (
      <>
        <p className="mt-4 text-[13px] font-medium text-foreground-800">
          {t('ild.signature.certify')} {required && <span className="text-red-500">*</span>}
        </p>
        {isCommercial && <SignatureField
          label={t('ild.signature.label')}
          signatoryName={signatoryName}
          // The learner's saved signature — from Personal details, or the one
          // they gave at first sign-in. Applied only when they click to sign.
          savedValue={draft.personalDetails.signature || board.contact.savedSignature}
          missingBeforeSign={missingBeforeSign}
          missingKey={ILR_SIGNATURE_LABEL}
          value={d.signature ?? undefined}
          onChange={(v) => set({
            signature: v || null,
            signatureDate: v && !d.signatureDate ? new Date().toISOString().slice(0, 10) : v ? d.signatureDate : '',
          })}
        />}
      </>
    ),
  };

  const singleFields: Record<string, string> = {
    'ild.legalSex': 'legalSex', 'ild.pronouns': 'pronouns', 'ild.ethnicity': 'ethnicity',
    'ild.disability': 'longTermDisability', 'ild.healthConditions': 'healthConditionCodes',
    'ild.primaryHealth': 'primaryHealthConditionCode', 'ild.additionalSupport': 'additionalSupportDetails',
    'ild.highestQualification': 'highestQualification', 'ild.workingHours': 'workingHoursPerWeek',
  };
  const protectedRenderers = Object.fromEntries(Object.entries(renderers).map(([key, render]) => [key,
    singleFields[key] ? (ctx: Parameters<ItemRenderer>[0]) => <fieldset className="min-w-0 border-0 p-0"
      disabled={fieldReadOnly(`ilrDetails.${singleFields[key]}`)}>{render(ctx)}</fieldset> : render]));
  return (
    <div>
      <StepHeading title={title} subtitle={t('step.ilr-details.subtitle')} />
      {!isStaff && <p className="mb-3 text-[13px] text-foreground-700">
        Complete the missing answers below. Information already supplied by Eligibility or your enrolment team is protected.
      </p>}
      <p className="mb-4 text-[13px] text-foreground-700" role="status">
        {completedReadOnly ? 'Your ILR has been signed and saved. You can review your information, but you can no longer make changes.'
          : 'Complete all required answers, sign your ILR and select Next to save and continue.'}
      </p>
      {ilrCorrectionError && <p role="alert" className="mb-4 text-sm text-red-600">{ilrCorrectionError}</p>}
      <fieldset disabled={completedReadOnly || waitingForPolicy} className="min-w-0 border-0 p-0">
        <WizardContext.Provider value={{ ...wizard, draft, ilrFieldPolicy: currentPolicy,
          ilrFinalisedAt: ilrFinalisedAt || authority?.ilrFinalisedAt,
          ilrLegacyReadOnly: ilrLegacyReadOnly || authority?.ilrLegacyReadOnly }}>
          <StepItems slug="ilr-details" renderers={protectedRenderers} />
        </WizardContext.Provider>
      </fieldset>
    </div>
  );
}
