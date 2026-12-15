import { useEffect, useRef, useState } from 'react';
import { fetchIlrLearnerRecord } from '@/api/ilrLearnerRecord';
import { ageFromDob, useWizard } from "../WizardContext.helpers";
import { SEX_OPTIONS } from '@/mocks/enrolment-console';
import { LabeledInput, LabeledSelect, StepHeading } from './fields';
import EnrolmentSignature from './EnrolmentSignature';
import { StepItems, type ItemRenderer } from '../layout/StepItems';
import { useStepTitle } from '../layout/useLayout';
import { useText } from '../layout/textsContext';

export default function PersonalDetails() {
  const { draft, setSection, userId, isCommercial, applyLearnerRecord, identityReadOnly = true } = useWizard();
  const recordLocked = identityReadOnly;
  const [identityError, setIdentityError] = useState('');
  const identityRead = useRef<{ key: string; promise: ReturnType<typeof fetchIlrLearnerRecord> } | null>(null);
  useEffect(() => {
    if (!recordLocked || !applyLearnerRecord) return;
    let current = true;
    const key = `${isCommercial}:${userId}`;
    if (identityRead.current?.key !== key) {
      setIdentityError('');
      identityRead.current = { key, promise: fetchIlrLearnerRecord(isCommercial ? 'commercial' : 'apprenticeship', userId) };
    }
    identityRead.current.promise.then(record => { if (current) applyLearnerRecord(record); })
      .catch(() => { if (current) setIdentityError('Your latest personal details could not be loaded. Refresh the page before continuing.'); });
    return () => { current = false; };
  }, [recordLocked, applyLearnerRecord, isCommercial, userId]);
  const pd = draft.personalDetails;
  const set = (patch: Partial<typeof pd>) => setSection('personalDetails', { ...pd, ...patch });
  const title = useStepTitle('personal-details', 'Personal Details');
  const t = useText();

  // One renderer per item in layout/registry.ts; the layout decides order and
  // which are shown.
  const renderers: Record<string, ItemRenderer> = {
    'pd.firstName': () => <LabeledInput readOnly={recordLocked} label={t('pd.firstName.label')} missingKey="First Name" value={pd.firstName} onChange={(v) => set({ firstName: v })} />,
    'pd.lastName': () => <LabeledInput readOnly={recordLocked} label={t('pd.lastName.label')} missingKey="Last Name" value={pd.lastName} onChange={(v) => set({ lastName: v })} />,
    'pd.email': () => <LabeledInput readOnly={recordLocked} label={t('pd.email.label')} missingKey="Email" type="email" value={pd.email} onChange={(v) => set({ email: v })} />,
    'pd.phone': () => <LabeledInput readOnly={recordLocked} label={t('pd.phone.label')} missingKey="Phone" type="tel" value={pd.phone} onChange={(v) => set({ phone: v })} />,
    'pd.address': () => <LabeledInput readOnly={recordLocked} label={t('pd.address.label')} missingKey="Address" value={pd.address} onChange={(v) => set({ address: v })} />,
    // Age is derived from the date of birth, never typed — the two can't
    // disagree, and there is nothing to keep in step by hand.
    'pd.dob': () => (
      <>
        <LabeledInput readOnly={recordLocked} label={t('pd.dob.label')} missingKey="Date of Birth" type="date" value={pd.dob} onChange={(v) => set({ dob: v, age: ageFromDob(v) })} />
        <LabeledInput
          label={t('pd.dob.ageLabel')}
          type="number"
          readOnly
          value={pd.age != null ? String(pd.age) : ''}
          onChange={() => {}}
          placeholder="—"
          helper={t('pd.dob.ageHelp')}
        />
      </>
    ),
    'pd.sex': () => <LabeledSelect readOnly={recordLocked} label={t('pd.sex.label')} missingKey="Sex" value={pd.sex} options={SEX_OPTIONS} onChange={(v) => set({ sex: v })} />,
    // Signature — the learner's own name in a script face; stored on
    // the retained wizard draft; completed ILR snapshots remain historical.
    'pd.signature': () => <EnrolmentSignature />,
  };

  return (
    <div>
      <StepHeading title={title} />
      {recordLocked && <p className="mb-4 text-sm text-foreground-600">Personal details are maintained by the enrolment team. Contact them to complete or correct any missing information.</p>}
      {identityError && <p role="alert" className="text-sm text-red-600">{identityError}</p>}
      <div className="max-w-3xl">
        <StepItems slug="personal-details" renderers={renderers} />
      </div>
    </div>
  );
}
