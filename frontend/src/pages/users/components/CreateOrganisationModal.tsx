import { useEffect, useId, useState, type FormEvent } from 'react';
import { useToast } from "@/hooks/useToast.helpers";
import {
  createOrganisation,
  fetchEmployerOptions,
  updateOrganisation,
  type EmployerOptions,
  type OrganisationInput,
  type OrganisationRow,
} from '@/api/employers';
import { COUNTRY_OPTIONS, DEFAULT_COUNTRY } from '@/lib/countries';
import { Modal } from './Modal';
import { inputClass, btnPrimary, btnSecondary } from './ui';

// ============================================================================
// Create or edit an employing organisation profile.
//
// Aptem-shaped: label column on the left, control on the right, grouped into
// sections, in the same order as the source screens. Writes to
// enrolment."Organisations" — the table the employer form's "Employer Group"
// picker reads, so an organisation created here is immediately selectable there.
// ============================================================================

type FieldType = 'text' | 'email' | 'tel' | 'url' | 'number' | 'select' | 'textarea';

interface FieldDef {
  name: keyof FormState;
  label: string;
  type: FieldType;
  required?: boolean;
  placeholder?: string;
  options?: string[];
  /** Options loaded from the API rather than hard-coded. */
  lookup?: keyof EmployerOptions;
  /** Muted helper text under the control. */
  hint?: string;
}

interface SectionDef {
  title: string;
  icon: string;
  fields: FieldDef[];
}

interface FormState {
  status: string;
  name: string;
  type: string;
  edrsErnNumber: string;
  apprenticeshipAgreementId: string;
  postCode: string;
  address1: string;
  address2: string;
  cityTown: string;
  county: string;
  country: string;
  contactName: string;
  contactEmail: string;
  contactTelephone: string;
  contactRole: string;
  website: string;
  referenceNumber: string;
  levyStatus: string;
  approxNoOfEmployees: string;
}

const SECTIONS: SectionDef[] = [
  {
    title: 'Organisation',
    icon: 'ri-building-line',
    fields: [
      { name: 'name', label: 'Name', type: 'text', required: true, placeholder: 'organisation name' },
      { name: 'type', label: 'Type', type: 'select', lookup: 'type', required: true },
      { name: 'status', label: 'Status', type: 'select', lookup: 'status' },
      {
        name: 'edrsErnNumber',
        label: 'EDRS/ERN number',
        type: 'text',
        hint: 'Enter the 9-digit Employer Identifier. New organisations default to 999999999 if left blank. For ILR reporting, use this value only if the employer is absent from the Employer Data Service.',
      },
      { name: 'apprenticeshipAgreementId', label: 'Apprenticeship agreement id', type: 'text', hint: 'Official AgreemId default for this employer relationship: 1-7 alphanumeric characters.' },
    ],
  },
  {
    title: 'Address',
    icon: 'ri-map-pin-line',
    fields: [
      { name: 'address1', label: 'Address 1', type: 'text' },
      { name: 'address2', label: 'Address 2', type: 'text' },
      { name: 'cityTown', label: 'Town/City', type: 'text' },
      { name: 'county', label: 'County', type: 'text' },
      { name: 'postCode', label: 'Postcode', type: 'text' },
      { name: 'country', label: 'Country', type: 'select', options: COUNTRY_OPTIONS },
    ],
  },
  {
    title: 'Contact',
    icon: 'ri-user-star-line',
    fields: [
      { name: 'contactName', label: 'Contact name', type: 'text', placeholder: 'unique contact name' },
      { name: 'contactEmail', label: 'Contact email', type: 'email', placeholder: 'you@youremail.com' },
      { name: 'contactTelephone', label: 'Contact phone', type: 'tel', placeholder: 'NNN NNNN NNNN or +NNN NNN NNN NNNN' },
      { name: 'contactRole', label: 'Contact role', type: 'text', placeholder: 'e.g. Director' },
      { name: 'website', label: 'Website', type: 'url' },
      { name: 'referenceNumber', label: 'Reference number', type: 'text' },
    ],
  },
  {
    title: 'Funding & compliance',
    icon: 'ri-shield-check-line',
    fields: [
      { name: 'levyStatus', label: 'Levy status', type: 'select', lookup: 'levyStatus' },
      { name: 'approxNoOfEmployees', label: 'Approx. no of employees', type: 'number', placeholder: 'integer value' },
    ],
  },
];

const EMPTY: FormState = {
  status: 'Confirmed', name: '', type: 'Employer',
  edrsErnNumber: '', apprenticeshipAgreementId: '', postCode: '', address1: '', address2: '',
  cityTown: '', county: '', country: DEFAULT_COUNTRY, contactName: '', contactEmail: '',
  contactTelephone: '', contactRole: '', website: '', referenceNumber: '',
  levyStatus: '', approxNoOfEmployees: '',
};

const FORM_FIELDS = Object.keys(EMPTY) as (keyof FormState)[];

export function CreateOrganisationModal({
  organisation,
  onClose,
  onSaved,
}: {
  organisation?: OrganisationRow;
  onClose: () => void;
  onSaved: (organisation: OrganisationRow) => void;
}) {
  const { success, error } = useToast();
  const formId = useId();
  const [initial] = useState(() => {
    const values = { ...EMPTY };
    if (organisation) {
      for (const field of FORM_FIELDS) values[field] = String(organisation[field] ?? '');
    }
    return values;
  });
  const [form, setForm] = useState(initial);
  const [options, setOptions] = useState<EmployerOptions | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // The option lists come from the same choices the API validates.
  useEffect(() => {
    let live = true;
    fetchEmployerOptions()
      .then((o) => { if (live) setOptions(o); })
      .catch(() => { /* selects fall back to their current value only */ });
    return () => { live = false; };
  }, []);

  const set = (name: keyof FormState, value: string) => setForm((f) => ({ ...f, [name]: value }));

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting) return;
    if (!form.name.trim() && (!organisation || form.name !== initial.name)) {
      error('Missing details', 'Please enter the organisation name.');
      return;
    }
    const payload: OrganisationInput = {};
    for (const field of FORM_FIELDS) {
      const value = form[field];
      // An older saved value can be invalid under current rules. Validate and
      // submit only the fields edited, so it cannot block unrelated changes.
      if (organisation && value === initial[field]) continue;
      if (organisation) {
        const input = event.currentTarget.elements.namedItem(field);
        if (input instanceof HTMLInputElement && !input.reportValidity()) return;
      }
      if (field === 'approxNoOfEmployees') {
        payload[field] = value.trim() ? Number(value) : null;
      } else {
        payload[field] = value;
      }
    }
    if (organisation && !Object.keys(payload).length) {
      onClose();
      return;
    }
    setSubmitting(true);
    try {
      const row = organisation
        ? await updateOrganisation(organisation.id, payload)
        : await createOrganisation(payload);
      success(organisation ? 'Organisation updated' : 'Organisation created', `${row.name} was saved.`);
      onSaved(row);
      onClose();
    } catch (err) {
      error(organisation ? 'Could not update organisation' : 'Could not create organisation', err instanceof Error ? err.message : 'Unexpected error');
    } finally {
      setSubmitting(false);
    }
  };

  /** One Aptem-style row: label on the left, control on the right. */
  const renderField = (field: FieldDef, index: number) => {
    const value = String(form[field.name] ?? '');
    const list = field.lookup ? options?.[field.lookup] ?? [] : field.options ?? [];
    const original = initial[field.name];
    const isLevyStatus = field.name === 'levyStatus';
    const isOrganisationType = field.name === 'type';
    const isEmployerIdentifier = field.name === 'edrsErnNumber';
    return (
      <div
        key={field.name}
        className={`grid grid-cols-1 sm:grid-cols-[minmax(160px,240px)_1fr] gap-1 sm:gap-4 px-4 py-2.5 items-start ${
          index % 2 === 1 ? 'bg-background-100/40' : ''
        }`}
      >
        <label htmlFor={`co-${field.name}`} className="text-[12px] font-medium text-foreground-600 sm:py-2 leading-snug">
          {field.label}
          {field.required ? <span className="text-red-500 ml-0.5">*</span> : <span className="text-foreground-300 ml-1">(O)</span>}
        </label>
        <div className="min-w-0">
          {field.type === 'select' ? (
            <select
              id={`co-${field.name}`}
              name={field.name}
              value={value}
              onChange={(e) => set(field.name, e.target.value)}
              className={`${inputClass} cursor-pointer`}
            >
              {!isOrganisationType && (
                <option value="" disabled={isLevyStatus} hidden={isLevyStatus}>{isLevyStatus ? 'Choose levy status' : '--Select--'}</option>
              )}
              {!isLevyStatus && original && !list.includes(original) && <option value={original}>{original}</option>}
              {list.map((opt) => <option key={opt} value={opt}>{opt}</option>)}
            </select>
          ) : (
            <input
              id={`co-${field.name}`}
              name={field.name}
              type={field.type}
              inputMode={isEmployerIdentifier ? 'numeric' : undefined}
              maxLength={isEmployerIdentifier ? 9 : undefined}
              pattern={isEmployerIdentifier ? '[0-9]{9}' : undefined}
              value={value}
              placeholder={field.placeholder}
              onChange={(e) => {
                const value = e.target.value;
                set(field.name, isEmployerIdentifier ? value.replace(/[^0-9]/g, '').slice(0, 9) : value);
              }}
              className={inputClass}
            />
          )}
          {field.hint && <p className="text-[11px] text-amber-700 mt-1 leading-snug">{field.hint}</p>}
        </div>
      </div>
    );
  };

  return (
    <Modal
      title={organisation ? 'Edit organisation' : 'Add organisation'}
      size="max-w-3xl"
      onClose={onClose}
      dismissible={!submitting}
      footer={
        <>
          <button type="button" className={btnSecondary} onClick={onClose} disabled={submitting}>Close</button>
          <button type="submit" form={formId} className={btnPrimary} disabled={submitting}>
            {submitting ? <><i className="ri-loader-4-line animate-spin" />Saving…</> : organisation ? 'Save changes' : <><i className="ri-building-line" />Create</>}
          </button>
        </>
      }
    >
      <form id={formId} onSubmit={handleSubmit} noValidate={Boolean(organisation)} className="space-y-5">
        {SECTIONS.map((section) => (
          <section key={section.title} className="rounded-xl border border-foreground-200/70 overflow-hidden">
            <header className="flex items-center gap-2 px-4 py-2.5 bg-background-100/70 border-b border-foreground-200/60">
              <i className={`${section.icon} text-primary-500`} />
              <h3 className="text-[12px] font-semibold uppercase tracking-wider text-foreground-600">{section.title}</h3>
            </header>
            <div className="divide-y divide-foreground-100">
              {section.fields.map(renderField)}
            </div>
          </section>
        ))}
      </form>
    </Modal>
  );
}
