import { useContext, useEffect, useId, useRef, useState, type ChangeEvent, type FormEvent } from 'react';
import { AuthContext } from '@/hooks/useAuth.helpers';
import { useToast } from "@/hooks/useToast.helpers";
import { AppIcon } from '@/components/feature/AppIcon';
import {
  createOrganisation,
  fetchEmployerOptions,
  updateOrganisation,
  type EmployerOptions,
  type OrganisationInput,
  type OrganisationRow,
} from '@/api/employers';
import { COUNTRY_OPTIONS } from '@/lib/countries';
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

type FieldType = 'text' | 'email' | 'tel' | 'url' | 'number' | 'select' | 'checkbox-group' | 'textarea';

interface FieldDef {
  name: keyof FormState | 'category';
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
  ukprn: string;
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
      { name: 'category', label: 'Category', type: 'checkbox-group', lookup: 'category' },
      { name: 'status', label: 'Status', type: 'select', lookup: 'status' },
      {
        name: 'edrsErnNumber',
        label: 'EDRS/ERN number',
        type: 'text',
        hint: 'Enter the 9-digit Employer Identifier. New organisations default to 999999999 if left blank. For ILR reporting, use this value only if the employer is absent from the Employer Data Service.',
      },
      { name: 'ukprn', label: 'UKPRN', type: 'text', hint: 'Up to 8 digits.' },
      { name: 'referenceNumber', label: 'Reference number', type: 'text' },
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
    title: 'Employer representative',
    icon: 'ri-user-star-line',
    fields: [
      { name: 'contactName', label: 'Contact name', type: 'text', placeholder: 'unique contact name' },
      { name: 'contactEmail', label: 'Contact email', type: 'email', placeholder: 'you@youremail.com' },
      { name: 'contactTelephone', label: 'Contact phone', type: 'tel', placeholder: 'NNN NNNN NNNN or +NNN NNN NNN NNNN' },
      { name: 'contactRole', label: 'Job title', type: 'text', placeholder: 'e.g. Director' },
      { name: 'website', label: 'Website', type: 'url' },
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
  status: '', name: '', type: '',
  edrsErnNumber: '', apprenticeshipAgreementId: '', postCode: '', address1: '', address2: '',
  cityTown: '', county: '', country: '', contactName: '', contactEmail: '',
  contactTelephone: '', contactRole: '', website: '', referenceNumber: '', ukprn: '',
  levyStatus: '', approxNoOfEmployees: '',
};

const FORM_FIELDS = Object.keys(EMPTY) as (keyof FormState)[];
const fieldLabelClass = 'text-[12px] font-medium text-foreground-600 leading-snug';
const LOGO_TYPES = ['image/png', 'image/jpeg', 'image/webp'];
const MAX_LOGO_BYTES = 2 * 1024 * 1024;

function readLogo(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error('The logo could not be read. Choose the file again.'));
    reader.readAsDataURL(file);
  });
}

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
  const canChangeDefault = useContext(AuthContext)?.auth.account?.role === 'admin';
  const formId = useId();
  const categoryDropdown = useRef<HTMLDetailsElement>(null);
  const logoInput = useRef<HTMLInputElement>(null);
  const [initial] = useState(() => {
    const values = { ...EMPTY };
    if (organisation) {
      for (const field of FORM_FIELDS) values[field] = String(organisation[field] ?? '');
    }
    return values;
  });
  const [form, setForm] = useState(initial);
  const [initialCategories] = useState(() => organisation?.categories ?? []);
  const [categories, setCategories] = useState(initialCategories);
  const [options, setOptions] = useState<EmployerOptions | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [logoChange, setLogoChange] = useState<File | null>();
  const [logoPreview, setLogoPreview] = useState('');
  const [logoError, setLogoError] = useState('');
  const [makeDefault, setMakeDefault] = useState(false);
  const supportsUkprnAndLogo = ['Training Provider', 'Our Organisation'].includes(form.type);
  const canSelectDefault = Boolean(organisation && canChangeDefault && supportsUkprnAndLogo
    && form.status === 'Confirmed' && !organisation.isDefault);
  const defaultProviderDisabled = submitting || !canSelectDefault;
  const willChangeDefault = canSelectDefault && makeDefault;
  const logoSource = logoChange === undefined ? organisation?.logoImageUrl : logoPreview;

  // The option lists come from the same choices the API validates.
  useEffect(() => {
    let live = true;
    fetchEmployerOptions()
      .then((o) => { if (live) setOptions(o); })
      .catch(() => { /* selects fall back to their current value only */ });
    return () => { live = false; };
  }, []);

  useEffect(() => {
    const closeOnOutsidePress = (event: PointerEvent) => {
      const dropdown = categoryDropdown.current;
      if (dropdown?.open && event.target instanceof Node && !dropdown.contains(event.target)) {
        dropdown.open = false;
      }
    };
    document.addEventListener('pointerdown', closeOnOutsidePress);
    return () => document.removeEventListener('pointerdown', closeOnOutsidePress);
  }, []);

  useEffect(() => {
    const url = logoChange ? URL.createObjectURL(logoChange) : '';
    setLogoPreview(url);
    return () => { if (url) URL.revokeObjectURL(url); };
  }, [logoChange]);

  const set = (name: keyof FormState, value: string) => setForm((f) => ({ ...f, [name]: value }));

  const chooseLogo = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = '';
    if (!file) return;
    if (!LOGO_TYPES.includes(file.type)) {
      setLogoError('Choose a PNG, JPEG or WebP image.');
      return;
    }
    if (file.size > MAX_LOGO_BYTES) {
      setLogoError('The logo must be 2 MB or smaller.');
      return;
    }
    setLogoError('');
    setLogoChange(file);
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting) return;
    if (!form.name.trim() && (!organisation || form.name !== initial.name)) {
      error('Missing details', 'Please enter the organisation name.');
      return;
    }
    const payload: OrganisationInput = {};
    for (const field of FORM_FIELDS) {
      if (field === 'ukprn' && !supportsUkprnAndLogo) continue;
      const value = form[field];
      // An older saved value can be invalid under current rules. Validate and
      // submit only the fields edited, so it cannot block unrelated changes.
      if (organisation && value === initial[field]) continue;
      if (organisation) {
        const input = event.currentTarget.elements.namedItem(field);
        if ((input instanceof HTMLInputElement || input instanceof HTMLSelectElement) && !input.reportValidity()) return;
      }
      if (field === 'approxNoOfEmployees') {
        payload[field] = value.trim() ? Number(value) : null;
      } else {
        payload[field] = value;
      }
    }
    if (!organisation || categories.length !== initialCategories.length
      || categories.some((choice) => !initialCategories.includes(choice))) {
      payload.categories = categories;
    }
    const logoChanged = supportsUkprnAndLogo && logoChange !== undefined;
    if (willChangeDefault) {
      const confirmed = window.confirm(
        `Make ${form.name.trim()} the default for new users? Existing users will keep their assigned Learning Provider.`,
      );
      if (!confirmed) return;
      payload.isDefault = true;
      payload.confirmDefaultChange = true;
    }
    if (organisation && !Object.keys(payload).length && !logoChanged) {
      onClose();
      return;
    }
    setSubmitting(true);
    try {
      if (logoChanged) payload.logoUpload = logoChange ? await readLogo(logoChange) : null;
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
    const name = field.name;
    if (name === 'ukprn' && !supportsUkprnAndLogo) return null;
    const isCategory = name === 'category';
    const value = isCategory ? '' : form[name];
    const list = field.lookup ? options?.[field.lookup] ?? [] : field.options ?? [];
    const original = isCategory ? '' : initial[name];
    const digitLimit = name === 'edrsErnNumber' ? 9 : name === 'ukprn' ? 8 : undefined;
    const fieldId = `co-${name}`;
    const labelClass = `${fieldLabelClass} sm:py-2`;
    const label = <>{field.label}{field.required
      ? <span className="text-red-500 ml-0.5">*</span>
      : <span className="text-foreground-300 ml-1">(O)</span>}</>;
    return (
      <div
        key={field.name}
        className={`grid grid-cols-1 sm:grid-cols-[minmax(160px,240px)_1fr] gap-1 sm:gap-4 px-4 py-2.5 items-start ${
          index % 2 === 1 ? 'bg-background-100/40' : ''
        }`}
      >
        {isCategory
          ? <span id={fieldId} className={labelClass}>{label}</span>
          : <label htmlFor={fieldId} className={labelClass}>{label}</label>}
        <div className="min-w-0">
          {isCategory ? (
            <details ref={categoryDropdown} className="group min-w-0">
              <summary tabIndex={0} aria-labelledby={`${fieldId} ${fieldId}-selection`}
                className={`${inputClass} flex min-h-9 cursor-pointer list-none items-center justify-between gap-2 [&::-webkit-details-marker]:hidden`}>
                <span id={`${fieldId}-selection`} className="min-w-0 break-words">
                  {categories.length ? categories.join(', ') : '--Select--'}
                </span>
                <AppIcon className="ri-arrow-down-s-line shrink-0 group-open:rotate-180" aria-hidden="true" />
              </summary>
              <div role="group" aria-labelledby={fieldId}
                className="mt-1 max-h-52 space-y-1 overflow-y-auto rounded-lg border border-foreground-200 bg-background-50 p-2">
                {list.map((choice) => (
                  <label key={choice} className="flex min-h-10 cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-[13px] text-foreground-900 hover:bg-background-100">
                    <input type="checkbox" name="categories" value={choice} checked={categories.includes(choice)}
                      className="h-4 w-4 shrink-0 accent-primary-600"
                      onChange={(event) => {
                        const checked = event.currentTarget.checked;
                        setCategories((current) => list.filter((item) => item === choice ? checked : current.includes(item)));
                      }} />
                    {choice}
                  </label>
                ))}
              </div>
            </details>
          ) : field.type === 'select' ? (
            <select
              id={fieldId}
              name={field.name}
              required={field.required}
              value={value}
              onChange={(e) => set(name, e.target.value)}
              className={`${inputClass} cursor-pointer`}
            >
              <option value="" disabled={field.required}>--Select--</option>
              {original && !list.includes(original) && <option value={original}>{original}</option>}
              {list.map((opt) => <option key={opt} value={opt}>{opt}</option>)}
            </select>
          ) : (
            <input
              id={fieldId}
              name={field.name}
              type={field.type}
              inputMode={digitLimit ? 'numeric' : undefined}
              maxLength={digitLimit}
              pattern={name === 'ukprn' ? '[0-9]{1,8}' : digitLimit ? '[0-9]{9}' : undefined}
              value={value}
              placeholder={field.placeholder}
              onChange={(e) => {
                const value = e.target.value;
                set(name, digitLimit ? value.replace(/[^0-9]/g, '').slice(0, digitLimit) : value);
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
              {section.title === 'Organisation' && supportsUkprnAndLogo && (
                <div className="grid grid-cols-1 sm:grid-cols-[minmax(160px,240px)_1fr] gap-1 sm:gap-4 px-4 py-2.5">
                  <span className="text-[12px] font-medium leading-snug text-foreground-600 sm:py-2">
                    Logo <span className="text-foreground-300">(O)</span>
                  </span>
                  <div className="min-w-0 space-y-2">
                    {logoSource && (
                      <div className="flex aspect-[11/5] w-55 max-w-full items-center justify-center rounded-lg bg-[#3e194c] p-2">
                        <img src={logoSource} alt="Organisation logo preview" className="max-h-full max-w-full object-contain" />
                      </div>
                    )}
                    <input ref={logoInput} id={`${formId}-logo`} type="file" accept={LOGO_TYPES.join(',')} disabled={submitting}
                      aria-describedby={`${formId}-logo-hint`} onChange={chooseLogo}
                      className="sr-only" tabIndex={-1} aria-hidden="true" />
                    <div className="flex min-w-0 flex-wrap items-center gap-3">
                      <button type="button" className={btnSecondary} disabled={submitting}
                        aria-controls={`${formId}-logo`} onClick={() => logoInput.current?.click()}>
                        <i className="ri-upload-2-line" aria-hidden="true" />
                        {logoChange ? 'Choose a different logo' : 'Choose logo'}
                      </button>
                      <span className="min-w-0 truncate text-[13px] text-foreground-600" aria-live="polite">
                        {logoChange?.name ?? (organisation?.logoImageUrl ? 'Current logo' : 'No logo selected')}
                      </span>
                    </div>
                    <p id={`${formId}-logo-hint`} className="text-[11px] text-foreground-600">
                      PNG, JPEG or WebP, up to 2 MB. A wide logo around 2.2:1 fits best.
                    </p>
                    {logoError && <p role="alert" className="text-xs text-red-700">{logoError}</p>}
                    {logoSource && (
                      <button type="button" className={btnSecondary} disabled={submitting}
                        onClick={() => { setLogoChange(null); setLogoError(''); }}>
                        Remove logo
                      </button>
                    )}
                  </div>
                </div>
              )}
            </div>
          </section>
        ))}
        {organisation && supportsUkprnAndLogo && (
          <div className="px-4">
            <label className={`${fieldLabelClass} inline-flex items-center gap-2 py-2 ${defaultProviderDisabled
              ? 'cursor-not-allowed opacity-50' : 'cursor-pointer'}`}>
              <input type="checkbox" checked={Boolean(organisation.isDefault || willChangeDefault)}
                disabled={defaultProviderDisabled}
                className="cursor-pointer disabled:cursor-not-allowed"
                onChange={(event) => setMakeDefault(event.target.checked)} />
              Default Learning Provider
            </label>
            {willChangeDefault && (
              <p className="text-xs text-amber-700">
                Saving will ask you to confirm this change for new users.
              </p>
            )}
          </div>
        )}
      </form>
    </Modal>
  );
}
