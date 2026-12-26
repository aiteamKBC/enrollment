import { LEARNER_STATUS_LABELS } from '@/lib/learnerStatusLabels';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useToast } from "@/hooks/useToast.helpers";
import { DatePickerField } from '@/components/feature/DatePickerField';
import { ModalContentSkeleton } from '@/components/feature/Skeletons';
import { SelectMenu } from '@/components/feature/SelectField';
import { reviewHandoverMessage } from '@/api/reviewHandover';
import { onCachedResourceScopeChange } from '@/api/cachedRequest';
import { fetchProgrammes, fetchCohorts, fetchGroups, peekProgrammes, peekCohorts, peekGroups } from '@/api/curriculum';
import { fetchCaseOwners, fetchCoachOptions, peekCaseOwners, peekCoachOptions, type CoachOption } from '@/api/staffUsers';
import {
  ATTENDANCE_TYPE_OPTIONS,
  createEnrolmentUser,
  fetchEnrolmentUserFields,
  updateEnrolmentUser,
  PROGRAMME_STATUS_OPTIONS,
  STATUS_OPTIONS,
  TYPE_OPTIONS,
} from '@/api/enrolmentUsers';
import {
  createOrganisationContact, fetchDefaultLearningProvider, fetchOrganisation,
  listLearningProviders, listOrganisationContacts, listOrganisations,
  peekDefaultLearningProvider, peekLearningProviders, peekOrganisations,
  type LearningProviderOption, type OrganisationContactRow, type OrganisationRow,
} from '@/api/employers';
import { COUNTRY_OPTIONS as ALL_COUNTRIES, DEFAULT_COUNTRY } from '@/lib/countries';
import type { UserListRow } from '../types';
import { Modal } from './Modal';
import { formatError } from "../wizard/steps/fields.helpers";
import { inputClass, btnPrimary, btnSecondary } from './ui';
import { CreateOrganisationModal } from './CreateOrganisationModal';
import styles from './CreateUserModal.module.css';

const deliverySelectClass = `${inputClass} ${styles.deliverySelect}`;
const deliveryActionClass = 'inline-flex min-h-6 items-center text-[12px] font-medium text-primary-700 hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-400 disabled:opacity-50';

// ============================================================================
// Create *and edit* a learner — the Aptem-shaped form opened from the Users list.
//
// One form for both, because it is one record: an edit that lived in its own
// component would drift from the create fields, and the two would disagree
// about what a learner is. `editing` switches the mode; everything else is
// shared. Three fields differ by mode and are marked `phase` below.
//
// The layout mirrors Aptem's own Add-user screen (label column on the left,
// field on the right, grouped into sections) so staff moving between the two
// systems see the same fields in the same order.
//
// Both learner kinds live in the SINGLE enrolment."Enrolment_Users" table. The
// learner type at the foot of the form is written to its "Learner_type" column,
// so there's one endpoint and one destination — no field is lost either way.
// ============================================================================

type LearnerKind = 'apprenticeship' | 'commercial';

type FieldType = 'text' | 'email' | 'tel' | 'date' | 'select' | 'radio' | 'checkbox' | 'textarea';

interface FieldDef {
  name: string;
  label: string;
  type: FieldType;
  required?: boolean;
  placeholder?: string;
  options?: { value: string; label: string }[];
  /** Shown under the field as muted helper text. */
  hint?: string;
  /** Restrict this field to one destination table (default: both). */
  only?: LearnerKind;
  /**
   * Restrict this field to creating or to editing (default: both).
   *
   * Three fields differ. Create asks for a first name and a surname and joins
   * them, because that is how the person is introduced; the column itself holds
   * one name, so editing shows that one name rather than guessing where to
   * split it. And the two statuses are stamped on create — asking would offer a
   * choice that is not really there — but are the whole point of editing.
   */
  phase?: 'create' | 'edit';
  /**
   * Options are loaded from the database rather than given in `options`.
   * The programme/cohort/group trio is a cascade — each level stays disabled
   * until its parent is chosen. `caseOwner` and `employer` are independent,
   * loaded once.
   */
  lookup?: 'programme' | 'cohort' | 'group' | 'caseOwner' | 'skillsCoach' | 'employer' | 'organisation' | 'learningProvider';
}

interface SectionDef {
  title: string;
  icon: string;
  fields: FieldDef[];
}

const opts = (values: string[]) => values.map((v) => ({ value: v, label: v }));

const GENDER_OPTIONS = opts(['Male', 'Female', 'Prefer not to say']);
// The full country list, shared with the employer and organisation forms. Still
// UK-first — see src/lib/countries.ts.
const COUNTRY_OPTIONS = opts(ALL_COUNTRIES);

// The form, section by section, in Aptem's order. There is no Invitation
// section: enrolling a learner always invites them, so the question was a way
// of creating somebody who could never sign in.
const SECTIONS: SectionDef[] = [
  {
    title: 'Personal Information',
    icon: 'ri-user-line',
    fields: [
      { name: 'firstName', label: 'First name', type: 'text', required: true, placeholder: 'firstname', phase: 'create' },
      { name: 'lastName', label: 'Surname', type: 'text', required: true, placeholder: 'lastname', phase: 'create' },
      { name: 'username', label: 'Name', type: 'text', required: true, placeholder: 'firstname lastname', phase: 'edit' },
      { name: 'preferredName', label: 'Preferred name', type: 'text', placeholder: 'e.g. Soph' },
      { name: 'title', label: 'Title', type: 'text', placeholder: 'title' },
      { name: 'gender', label: 'Gender', type: 'radio', options: GENDER_OPTIONS },
      { name: 'email', label: 'Email', type: 'email', required: true, placeholder: 'you@youremail.com' },
      { name: 'phone', label: 'Mobile', type: 'tel', placeholder: 'NNN NNNN NNNN or +NNN NNN NNN NNNN' },
      { name: 'dob', label: 'Date of birth', type: 'date' },
      { name: 'niNumber', label: 'National Insurance number', type: 'text', placeholder: 'AB123456A' },
    ],
  },
  {
    title: 'Address',
    icon: 'ri-map-pin-line',
    fields: [
      { name: 'addressLine1', label: 'Address 1', type: 'text' },
      { name: 'addressLine2', label: 'Address 2', type: 'text' },
      { name: 'townCity', label: 'Town/City', type: 'text' },
      { name: 'county', label: 'County', type: 'text' },
      { name: 'postcode', label: 'Postcode', type: 'text', placeholder: 'CT1 1AA' },
      { name: 'country', label: 'Country', type: 'select', options: COUNTRY_OPTIONS },
    ],
  },
  {
    title: 'Programme',
    icon: 'ri-book-open-line',
    // Programme -> Cohort -> Group is a live cascade off the `curriculum` schema
    // (programmes / cohorts / groups), so only real authored combinations can be
    // picked. Options are loaded at render time — see the `lookup` fields below.
    fields: [
      { name: 'programme', label: 'Programme', type: 'select', lookup: 'programme' },
      { name: 'cohort', label: 'Cohort', type: 'select', lookup: 'cohort' },
      { name: 'group', label: 'Group', type: 'select', lookup: 'group' },
      { name: 'attendanceType', label: 'Attendance type', type: 'select', options: opts(ATTENDANCE_TYPE_OPTIONS) },
    ],
  },
  {
    // All three are stamped on create (Type: User, Status: FullUser) and only
    // become a question afterwards. Programme status is also editable on the
    // learner's own board header — the same field and the same write, reached
    // from the record instead of the directory.
    title: 'Type & status',
    icon: 'ri-shield-check-line',
    fields: [
      {
        name: 'type',
        label: 'Type',
        type: 'select',
        phase: 'edit',
        options: opts(TYPE_OPTIONS),
        hint: 'What this person is to the college. A label on the record — it does not change what they can reach, which follows from being a learner.',
      },
      {
        name: 'status',
        label: LEARNER_STATUS_LABELS.subscription,
        type: 'select',
        phase: 'edit',
        options: opts(STATUS_OPTIONS),
        hint: 'FullUser is a verified subscription; every other value shows as unverified in the directory.',
      },
      {
        name: 'programmeStatus',
        label: LEARNER_STATUS_LABELS.programme,
        type: 'select',
        phase: 'edit',
        options: opts(PROGRAMME_STATUS_OPTIONS),
        hint: 'Where the learner sits in the enrolment-to-delivery flow.',
      },
    ],
  },
  {
    title: 'Delivery & employer',
    icon: 'ri-building-line',
    fields: [
      { name: 'organisationId', label: 'Organisation', type: 'select', lookup: 'organisation' },
      { name: 'learningProviderId', label: 'Learning Provider', type: 'select', lookup: 'learningProvider' },
      { name: 'representativeContactId', label: 'Employer representative', type: 'select', lookup: 'employer' },
      { name: 'lineManagerContactId', label: 'Line manager', type: 'select', lookup: 'employer', hint: 'Optional. Only contacts from the selected organisation appear.' },
      // Required: the first session below is booked with this person, and a
      // learner cannot be enrolled without someone to hold it.
      { name: 'caseOwner', label: 'Case owner', type: 'select', lookup: 'caseOwner', required: true,
        hint: 'Super Admin responsible for the learner’s case, administration and follow-up.' },
      { name: 'coachEmail', label: 'Skills coach', type: 'select', lookup: 'skillsCoach',
        hint: 'Staff with Coach or Tutor access who support this learner’s training and progress.' },
    ],
  },
];

// Type/Status aren't asked for here — they're stamped on submit.
const INITIAL: Record<string, string> = {
  country: DEFAULT_COUNTRY,
};

/** Whether a field belongs on the form as it is currently being used. */
function shows(field: FieldDef, kind: LearnerKind, phase: 'create' | 'edit'): boolean {
  if (field.only && field.only !== kind) return false;
  if (field.phase && field.phase !== phase) return false;
  return true;
}

/** Fields visible for the chosen destination table and mode. */
function visibleFields(kind: LearnerKind, phase: 'create' | 'edit'): FieldDef[] {
  return SECTIONS.flatMap((s) => s.fields).filter((f) => shows(f, kind, phase));
}

export function CreateUserModal({ onClose, onCreated, editing, onSaved }: {
  onClose: () => void;
  onCreated: (row: UserListRow) => void;
  /** The learner being edited. Omitted to create a new one. */
  editing?: UserListRow;
  /** Called with the edited row so the directory repaints without a refetch. */
  onSaved?: (row: UserListRow) => void;
}) {
  const { success, error, warning } = useToast();
  const phase: 'create' | 'edit' = editing ? 'edit' : 'create';
  const [formData, setFormData] = useState<Record<string, string>>(INITIAL);
  const [savedCoach, setSavedCoach] = useState({ name: '', email: '' });
  // Apprenticeship is the default kind on create. When editing, the record's own
  // kind replaces it once the fields load.
  const [kind, setKind] = useState<LearnerKind>('apprenticeship');
  const [submitting, setSubmitting] = useState(false);
  // Editing starts empty and fills in, so the form must say it is still loading
  // rather than presenting blank fields as though the learner had none.
  const [hydrating, setHydrating] = useState(Boolean(editing));
  const [hydrateError, setHydrateError] = useState<string | null>(null);

  // Live curriculum cascade: programmes load once, then cohorts follow the chosen
  // programme and groups follow the chosen cohort.
  const [programmes, setProgrammes] = useState<string[]>(() => peekProgrammes?.() || []);
  const [cohorts, setCohorts] = useState<string[]>([]);
  const [groups, setGroups] = useState<string[]>([]);
  const [groupsLoading, setGroupsLoading] = useState(false);
  const [groupLookupError, setGroupLookupError] = useState<string | null>(null);
  // Enrolment case owners and skills coaches are independent staff assignments.
  // Load their options once alongside programmes.
  const [caseOwners, setCaseOwners] = useState<string[]>(() => peekCaseOwners?.() || []);
  const [coaches, setCoaches] = useState<CoachOption[]>(() => peekCoachOptions?.() || []);
  const [coachesLoading, setCoachesLoading] = useState(() => !peekCoachOptions?.());
  const [coachError, setCoachError] = useState<string | null>(null);
  // Manager records are filtered by the selected organisation.
  const [contacts, setContacts] = useState<OrganisationContactRow[]>([]);
  const [contactsLoading, setContactsLoading] = useState(false);
  const [contactError, setContactError] = useState<string | null>(null);
  const [newContact, setNewContact] = useState<{ field: string; name: string; email: string; phone: string } | null>(null);
  const [savingContact, setSavingContact] = useState(false);
  const organisationId = formData.organisationId ?? '';
  const [organisations, setOrganisations] = useState<OrganisationRow[]>(() => peekOrganisations?.({ page: 1 })?.results || []);
  const [selectedOrganisation, setSelectedOrganisation] = useState<OrganisationRow | null>(null);
  const [organisationSearch, setOrganisationSearch] = useState('');
  const [appliedOrganisationSearch, setAppliedOrganisationSearch] = useState('');
  const [organisationPage, setOrganisationPage] = useState(1);
  const [organisationCount, setOrganisationCount] = useState(0);
  const [organisationLoading, setOrganisationLoading] = useState(false);
  const [savedLearningProvider, setSavedLearningProvider] = useState('');
  const [defaultLearningProvider, setDefaultLearningProvider] = useState<LearningProviderOption | null>(
    () => peekDefaultLearningProvider() ?? null,
  );
  const [defaultProviderLoading, setDefaultProviderLoading] = useState(!editing && !peekDefaultLearningProvider());
  const [defaultProviderError, setDefaultProviderError] = useState<string | null>(null);
  const [savedProvider, setSavedProvider] = useState<OrganisationRow | null>(null);
  const [savedProviderError, setSavedProviderError] = useState<string | null>(null);
  const [providerOptionsRequested, setProviderOptionsRequested] = useState(false);
  const [providerRows, setProviderRows] = useState<LearningProviderOption[]>([]);
  const [selectedProvider, setSelectedProvider] = useState<LearningProviderOption | null>(null);
  const [providerSearch, setProviderSearch] = useState('');
  const [appliedProviderSearch, setAppliedProviderSearch] = useState('');
  const [providerRowsSearch, setProviderRowsSearch] = useState('');
  const [providerPage, setProviderPage] = useState(1);
  const [providerCount, setProviderCount] = useState(0);
  const [providerLoading, setProviderLoading] = useState(false);
  const [providerError, setProviderError] = useState<string | null>(null);
  const scopeGeneration = useRef(0);
  const [scopeEpoch, setScopeEpoch] = useState(0);
  useEffect(() => onCachedResourceScopeChange(() => {
    scopeGeneration.current += 1;
    setScopeEpoch(epoch => epoch + 1);
    setDefaultLearningProvider(null);
    setDefaultProviderLoading(!editing);
    setDefaultProviderError(null);
    setSavedProvider(null);
    setSavedProviderError(null);
    setProviderRows([]);
    setSelectedProvider(null);
    setProviderOptionsRequested(false);
    setProviderError(null);
  }), [editing]);
  const [creatingOrganisation, setCreatingOrganisation] = useState(false);
  const organisationNameCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const org of organisations) {
      const name = org.name.trim().replace(/\s+/g, ' ').toLowerCase();
      counts.set(name, (counts.get(name) ?? 0) + 1);
    }
    return counts;
  }, [organisations]);
  const [lookupError, setLookupError] = useState<string | null>(null);
  const [staffError, setStaffError] = useState<string | null>(null);
  const [employerError, setEmployerError] = useState<string | null>(null);

  const programme = formData.programme ?? '';
  const cohort = formData.cohort ?? '';

  const setField = (name: string, value: string) =>
    setFormData((prev) => {
      const next = { ...prev, [name]: value };
      // Picking a new programme/cohort invalidates the levels below it.
      if (name === 'programme') { next.cohort = ''; next.group = ''; }
      if (name === 'cohort') { next.group = ''; }
      if (name === 'organisationId') {
        const picked = [selectedOrganisation, ...organisations].find((org) => org?.id === value);
        next.organization = picked?.name ?? '';
        next.representativeContactId = '';
        next.lineManagerContactId = '';
        next.employer = picked?.name ?? '';
        next.lineManager = '';
      }
      return next;
    });

  // Prefill from the record. Written straight into formData rather than through
  // setField, because setField's job is to clear a cohort when its programme
  // changes — running that over a hydration would wipe the placement we are
  // loading. Booleans arrive as real booleans and are stored as the 'true' /
  // 'false' strings the checkbox inputs read.
  useEffect(() => {
    if (!editing) return;
    let cancelled = false;
    setHydrating(true);
    setHydrateError(null);
    fetchEnrolmentUserFields(editing.id)
      .then((fields) => {
        if (cancelled) return;
        const next: Record<string, string> = {};
        for (const [key, value] of Object.entries(fields)) {
          if (value === null || value === undefined) continue;
          next[key] = typeof value === 'boolean' ? String(value) : String(value);
        }
        setFormData(next);
        setSavedLearningProvider(next.learningProviderId ?? '');
        setSavedCoach({ name: next.coachName ?? '', email: next.coachEmail ?? '' });
        setKind(fields.learnerType === 'apprenticeship' ? 'apprenticeship' : 'commercial');
      })
      .catch((e: Error) => { if (!cancelled) setHydrateError(e.message); })
      .finally(() => { if (!cancelled) setHydrating(false); });
    return () => { cancelled = true; };
  }, [editing, scopeEpoch]);

  useEffect(() => {
    let cancelled = false;
    fetchProgrammes()
      .then((rows) => { if (!cancelled) setProgrammes(rows); })
      .catch((e: Error) => { if (!cancelled) setLookupError(e.message); });
    // Failure here is reported separately from the programme cascade, whose error
    // renders under the Programme section.
    fetchCaseOwners()
      .then((rows) => { if (!cancelled) setCaseOwners(rows); })
      .catch((e: Error) => { if (!cancelled) setStaffError(e.message); });
    fetchCoachOptions()
      .then((rows) => { if (!cancelled) setCoaches(rows); })
      .catch((e: Error) => { if (!cancelled) setCoachError(e.message); })
      .finally(() => { if (!cancelled) setCoachesLoading(false); });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setAppliedOrganisationSearch(organisationSearch.trim());
      setOrganisationPage(1);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [organisationSearch]);

  useEffect(() => {
    let current = true;
    setOrganisationLoading(true);
    setEmployerError(null);
    listOrganisations({ search: appliedOrganisationSearch || undefined, page: organisationPage })
      .then((res) => {
        if (!current) return;
        setOrganisations(previous => organisationPage === 1 ? res.results : [
          ...previous, ...res.results.filter(row => !previous.some(old => old.id === row.id)),
        ]);
        setOrganisationCount(res.count);
      })
      .catch((reason: Error) => { if (current) setEmployerError(reason.message); })
      .finally(() => { if (current) setOrganisationLoading(false); });
    return () => { current = false; };
  }, [appliedOrganisationSearch, organisationPage]);

  useEffect(() => {
    if (!organisationId || selectedOrganisation?.id === organisationId || organisations.some(org => org.id === organisationId)) return;
    let current = true;
    fetchOrganisation(organisationId)
      .then(org => { if (current) setSelectedOrganisation(org); })
      .catch((reason: Error) => { if (current) setEmployerError(reason.message); });
    return () => { current = false; };
  }, [organisationId, organisations, selectedOrganisation]);

  useEffect(() => {
    if (editing) return;
    let current = true;
    const generation = scopeGeneration.current;
    setDefaultProviderLoading(true);
    fetchDefaultLearningProvider()
      .then(provider => { if (current && generation === scopeGeneration.current) setDefaultLearningProvider(provider); })
      .catch((reason: Error) => { if (current && generation === scopeGeneration.current) setDefaultProviderError(reason.message); })
      .finally(() => { if (current && generation === scopeGeneration.current) setDefaultProviderLoading(false); });
    return () => { current = false; };
  }, [editing, scopeEpoch]);

  useEffect(() => {
    if (!editing || !savedLearningProvider) return;
    let current = true;
    const generation = scopeGeneration.current;
    fetchOrganisation(savedLearningProvider)
      .then(provider => { if (current && generation === scopeGeneration.current) setSavedProvider(provider); })
      .catch((reason: Error) => { if (current && generation === scopeGeneration.current) setSavedProviderError(reason.message); });
    return () => { current = false; };
  }, [editing, savedLearningProvider, scopeEpoch]);

  useEffect(() => {
    if (!providerOptionsRequested) return;
    const timer = window.setTimeout(() => {
      setAppliedProviderSearch(providerSearch.trim());
      setProviderPage(1);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [providerOptionsRequested, providerSearch]);

  useEffect(() => {
    if (!providerOptionsRequested) return;
    let current = true;
    const generation = scopeGeneration.current;
    const warm = peekLearningProviders(appliedProviderSearch, providerPage);
    if (warm) {
      setProviderRows(previous => providerPage === 1 ? warm.results : [
        ...previous, ...warm.results.filter(row => !previous.some(old => old.id === row.id)),
      ]);
      setProviderCount(warm.count);
      setProviderRowsSearch(appliedProviderSearch);
    }
    setProviderLoading(!warm);
    setProviderError(null);
    listLearningProviders(appliedProviderSearch, providerPage)
      .then(result => {
        if (!current || generation !== scopeGeneration.current) return;
        setProviderRows(previous => providerPage === 1 ? result.results : [
          ...previous, ...result.results.filter(row => !previous.some(old => old.id === row.id)),
        ]);
        setProviderCount(result.count);
        setProviderRowsSearch(appliedProviderSearch);
      })
      .catch((reason: Error) => {
        if (current && generation === scopeGeneration.current) setProviderError(reason.message);
      })
      .finally(() => {
        if (current && generation === scopeGeneration.current) setProviderLoading(false);
      });
    return () => { current = false; };
  }, [providerOptionsRequested, appliedProviderSearch, providerPage]);

  useEffect(() => {
    let current = true;
    setContacts([]);
    setContactError(null);
    setNewContact(null);
    setContactsLoading(Boolean(organisationId));
    if (organisationId) {
      listOrganisationContacts(organisationId)
        .then(({ results }) => { if (current) setContacts(results); })
        .catch((reason: Error) => { if (current) setContactError(reason.message); })
        .finally(() => { if (current) setContactsLoading(false); });
    }
    return () => { current = false; };
  }, [organisationId]);

  const saveContact = async () => {
    if (!newContact || !organisationId) return;
    const { field, name, email, phone } = newContact;
    setSavingContact(true);
    setContactError(null);
    try {
      const contact = await createOrganisationContact(organisationId, {
        name, email, phone, type: field === 'lineManagerContactId' ? 'LINE_MANAGER' : 'EMPLOYER_REPRESENTATIVE',
      });
      setContacts((current) => [...current.filter((row) => row.id !== contact.id), contact]);
      setFormData((current) => current.organisationId === organisationId
        ? { ...current, [field]: contact.id } : current);
      setNewContact(null);
    } catch (reason) {
      setContactError(reason instanceof Error ? reason.message : 'Could not save the contact.');
    } finally {
      setSavingContact(false);
    }
  };

  // Changing a parent clears its descendants, so a stale cohort/group can never
  // be submitted alongside a newly chosen programme.
  useEffect(() => {
    let cancelled = false;
    setCohorts(programme ? peekCohorts?.(programme) || [] : []);
    setGroups([]);
    if (!programme) return;
    fetchCohorts(programme)
      .then((rows) => { if (!cancelled) setCohorts(rows); })
      .catch((e: Error) => { if (!cancelled) setLookupError(e.message); });
    return () => { cancelled = true; };
  }, [programme]);

  useEffect(() => {
    let cancelled = false;
    setGroups(programme && cohort ? peekGroups?.(programme, cohort) || [] : []);
    setGroupLookupError(null);
    setGroupsLoading(false);
    if (!programme || !cohort) return;
    setGroupsLoading(true);
    fetchGroups(programme, cohort)
      .then((rows) => { if (!cancelled) setGroups(rows); })
      .catch((e: Error) => { if (!cancelled) setGroupLookupError(e.message); })
      .finally(() => { if (!cancelled) setGroupsLoading(false); });
    return () => { cancelled = true; };
  }, [programme, cohort]);

  /** Options + disabled state for a database-backed programme/staff field. */
  const lookupState = (level: Exclude<NonNullable<FieldDef['lookup']>, 'employer' | 'organisation' | 'learningProvider' | 'skillsCoach'>) => {
    if (level === 'programme') return { values: programmes, disabled: false, waitingFor: '', empty: 'None available' };
    if (level === 'cohort') return { values: cohorts, disabled: !programme, waitingFor: 'programme', empty: 'None available' };
    if (level === 'group') return { values: groups, disabled: !cohort || groupsLoading, waitingFor: cohort ? '' : 'cohort', empty: groupsLoading ? 'Loading groups...' : groupLookupError ? 'Unable to load groups' : 'None available' };
    return {
      values: caseOwners,
      disabled: false,
      waitingFor: '',
      // Case owners are staff accounts, so an empty list means none exist yet
      // rather than a bad selection upstream.
      empty: 'No Super Admins available',
    };
  };

  const handleSubmit = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!editing && !formData.organisationId) {
      error('Missing organisation', 'Choose the employing organisation before creating the learner.');
      return;
    }
    const missing = visibleFields(kind, phase).filter((f) => f.required && !formData[f.name]?.trim());
    if (missing.length > 0) {
      error('Missing details', `Please complete: ${missing.map((f) => f.label).join(', ')}`);
      return;
    }
    // Typed fields must also be well-formed — `type="email"`/`type="tel"` don't
    // enforce anything on their own, so a single letter would otherwise be saved
    // as someone's email address.
    const malformed = visibleFields(kind, phase)
      .map((f) => {
        const msg = f.type === 'email' || f.type === 'tel'
          ? formatError(f.type, formData[f.name] ?? '')
          : '';
        return msg ? `${f.label} — ${msg}` : '';
      })
      .filter(Boolean);
    if (malformed.length > 0) {
      error('Check these details', malformed.join('; '));
      return;
    }
    // Create composes the name from the two fields it asked for; edit shows the
    // stored column itself, so there is nothing to join.
    const name = editing
      ? (formData.username ?? '').trim()
      : `${formData.firstName ?? ''} ${formData.lastName ?? ''}`.trim();

    // Every Aptem field the two endpoints share. Booleans are sent as real
    // booleans; the backend coerces and stores them in boolean columns.
    const shared = {
      username: name,
      email: formData.email ?? '',
      phone: formData.phone,
      dob: formData.dob,
      // Type and Status are no longer asked for on this form, so both are
      // stamped rather than left null: the directory reads Type for its
      // learner-vs-admin styling and the Learning-plan link, and Status for its
      // Subscription-status column and status filter.
      type: formData.type || 'User',
      // Stamped on create, where asking would offer a choice that isn't real.
      // On edit the form owns both, so the record's own values are sent back.
      status: editing ? (formData.status ?? '') : 'FullUser',
      ...(editing ? { programmeStatus: formData.programmeStatus ?? '' } : {}),
      // Programme / cohort / group come from the live curriculum cascade.
      programme: formData.programme,
      cohort: formData.cohort,
      group: formData.group,
      employer: formData.employer,
      representativeContactId: formData.representativeContactId ? Number(formData.representativeContactId) : null,
      lineManagerContactId: formData.lineManagerContactId ? Number(formData.lineManagerContactId) : null,
      organisationId: formData.organisationId ? Number(formData.organisationId) : null,
      ...(formData.learningProviderId && formData.learningProviderId !== savedLearningProvider
        ? { learningProviderId: Number(formData.learningProviderId) } : {}),
      organization: formData.organization,
      title: formData.title,
      preferredName: formData.preferredName,
      gender: formData.gender,
      niNumber: formData.niNumber,
      postcode: formData.postcode,
      addressLine1: formData.addressLine1,
      addressLine2: formData.addressLine2,
      townCity: formData.townCity,
      county: formData.county,
      country: formData.country,
      caseOwner: formData.caseOwner,
      // Only an explicit coach change revalidates/transfers the assignment.
      // Preserve legacy assignments when editing other profile fields.
      ...(!editing || (formData.coachName ?? '') !== savedCoach.name
        || (formData.coachEmail ?? '') !== savedCoach.email ? {
        coachName: formData.coachName ?? '',
        coachEmail: formData.coachEmail ?? '',
      } : {}),
      employerAddress: formData.employerAddress,
      // Optional: "Select…" is sent as null, which clears it on edit and leaves
      // it unset on create.
      attendanceType: formData.attendanceType || null,
    };

    setSubmitting(true);
    if (editing) {
      try {
        // learnerType is deliberately not sent: switching an apprenticeship
        // learner to commercial would drop their funded-ILR compliance trail,
        // which is not an edit to make from a details form.
        const updated = await updateEnrolmentUser(editing.id, shared);
        // The row repaints from what was just saved rather than from the board
        // the PATCH returns, which describes the programme rather than this
        // table's columns. The directory reloads behind the toast for anything
        // the server derived — Subscription verified follows Status, and
        // placing a learner re-stamps their delivery window.
        onSaved?.({
          ...editing,
          name,
          type: (shared.type || 'User') as UserListRow['type'],
          email: shared.email,
          group: shared.group ?? '',
          programme: shared.programme ?? '',
          cohort: shared.cohort ?? '',
          subscriptionStatus: shared.status ?? '',
          subscriptionVerified: (shared.status ?? '').toLowerCase() === 'fulluser',
          programmeStatus: (formData.programmeStatus ?? '') as UserListRow['programmeStatus'],
        });
        const handoverMessage = reviewHandoverMessage(updated.reviewHandover);
        if (handoverMessage) warning('Skills coach assignment saved, handover incomplete', handoverMessage);
        else success('Learner updated', `${name}'s record was saved.`);
        onClose();
      } catch (err) {
        error('Could not save changes', err instanceof Error ? err.message : 'Unexpected error');
      } finally {
        setSubmitting(false);
      }
      return;
    }
    try {
      // One table, one endpoint: the learner-type switch is just a field now, so
      // both kinds take the same path and the response already carries the row's
      // learnerType/source.
      // The first session is sent on create only: the server books it with the
      // case owner and sets the learner's start date from it. An existing
      // learner's session is changed from their calendar, not from this form.
      const row = await createEnrolmentUser({
        ...shared,
        learnerType: kind,
      });
      const label = kind === 'commercial' ? 'Commercial learner' : 'Apprenticeship learner';

      // Every learner is invited now, so the invitation's fate is always worth
      // reporting — and the three ways it can fail are not the same thing. "No
      // account" leaves somebody who cannot sign in at all; a mail failure
      // leaves a link that still exists and can be re-sent.
      const invite = row.invitation;
      const saved = `${row.name || name} was saved.`;
      if (!invite) {
        success(`${label} created`, saved);
      } else if (invite.forbidden) {
        success(`${label} created`, saved);
        error(
          'Not permitted to invite',
          invite.error || 'You do not have permission to invite this person.',
        );
      } else if (invite.awaitingInvitation) {
        // The account exists but nobody has been emailed. That is the intended
        // outcome of creating somebody: an administrator sends the invitation
        // from Accounts once the record has been checked.
        success(
          label,
          `${saved} Send their invitation from Accounts in the Super Admin workspace when you are ready.`,
        );
      } else if (!invite.invited) {
        success(`${label} created`, saved);
        error(
          'No account created',
          invite.error || 'The learner has no sign-in account yet, so they cannot log in.',
        );
      } else if (!invite.emailSent) {
        success(`${label} created`, saved);
        error(
          'Invitation email not sent',
          invite.error || 'The invitation exists and can be re-sent, but the email did not go out.',
        );
      } else {
        success(`${label} created and invited`, `${row.name || name} was emailed a link to set their password.`);
      }
      onCreated(row);
      onClose();
    } catch (err) {
      error('Could not create user', err instanceof Error ? err.message : 'Unexpected error');
    } finally {
      setSubmitting(false);
    }
  };

  const visibleProviderRows = providerRowsSearch === appliedProviderSearch
    && providerSearch.trim() === appliedProviderSearch ? providerRows : [];
  const providerChoices = [
    ...(savedLearningProvider ? [{
      id: savedLearningProvider,
      name: savedProvider?.name || 'Current provider',
      ukprn: savedProvider?.ukprn || '',
      isDefault: Boolean(savedProvider?.isDefault),
    }] : []),
    ...(selectedProvider ? [selectedProvider] : []),
    ...visibleProviderRows,
  ].filter((provider, index, all) => all.findIndex(other => other.id === provider.id) === index);

  /** One Aptem-style row: label on the left, control on the right. */
  const renderField = (field: FieldDef, index: number) => {
    if (!shows(field, kind, phase)) return null;
    const value = formData[field.name] ?? '';
    return (
      <div
        key={field.name}
        className={`grid grid-cols-1 sm:grid-cols-[minmax(160px,240px)_1fr] gap-1 sm:gap-4 px-4 py-2.5 items-start ${
          index % 2 === 1 ? 'bg-background-100/40' : ''
        }`}
      >
        <label htmlFor={`cu-${field.name}`} className="text-[12px] font-medium text-foreground-600 sm:py-2 leading-snug">
          {field.label}
          {field.required ? <span className="text-red-500 ml-0.5">*</span>
            : field.lookup !== 'learningProvider' && <span className="text-foreground-300 ml-1">(O)</span>}
        </label>
        <div className="min-w-0">
          {field.lookup === 'organisation' ? (
            <div className="space-y-2">
              <SelectMenu
                id={`cu-${field.name}`}
                ariaLabel={field.label}
                value={formData.organisationId ?? ''}
                onChange={(selected) => {
                  if (savingContact) return;
                  setSelectedOrganisation(organisations.find(org => org.id === selected) ?? null);
                  setField('organisationId', selected);
                }}
                onSearchChange={setOrganisationSearch}
                hasMore={appliedOrganisationSearch === organisationSearch.trim() && organisations.length < organisationCount}
                loadingMore={organisationLoading}
                onLoadMore={() => { if (!organisationLoading) setOrganisationPage(page => page + 1); }}
                options={(selectedOrganisation && !organisations.some(org => org.id === selectedOrganisation.id)
                  ? [selectedOrganisation, ...organisations] : organisations).map((org) => ({
                  value: org.id,
                  label: org.postCode && (organisationNameCounts.get(org.name.trim().replace(/\s+/g, ' ').toLowerCase()) ?? 0) > 1
                    ? `${org.name} — ${org.postCode}` : org.name,
                }))}
                placeholder={employerError ? 'Could not load organisations' : 'Select…'}
                searchable
                searchPlaceholder="Search organisations"
                emptyMessage="No organisations match your search"
                triggerClassName={deliverySelectClass}
              />
              <button type="button" className={deliveryActionClass} disabled={savingContact}
                onClick={() => setCreatingOrganisation(true)}>
                Create organisation
              </button>
            </div>
          ) : field.lookup === 'learningProvider' ? (
            editing ? (
              <div className="space-y-1">
                <SelectMenu
                  id={`cu-${field.name}`}
                  ariaLabel={field.label}
                  value={value}
                  onOpen={() => setProviderOptionsRequested(true)}
                  onSearchChange={setProviderSearch}
                  onLoadMore={() => { if (!providerLoading) setProviderPage(page => page + 1); }}
                  hasMore={providerOptionsRequested && !providerLoading
                    && providerRowsSearch === appliedProviderSearch && providerRows.length < providerCount}
                  loadingMore={providerLoading}
                  loadMoreLabel="Load more providers"
                  onChange={(id) => {
                    setSelectedProvider(providerChoices.find(provider => provider.id === id) ?? null);
                    setField(field.name, id);
                  }}
                  options={providerChoices.map(provider => ({
                    value: provider.id,
                    label: `${provider.name}${provider.ukprn ? ` · UKPRN ${provider.ukprn}` : ''}${
                      provider.id === savedLearningProvider && !visibleProviderRows.some(row => row.id === provider.id)
                        ? ' (assigned)' : ''}`,
                  }))}
                  placeholder={providerError ? 'Could not load providers' : 'Select…'}
                  searchable
                  searchPlaceholder="Search learning providers"
                  emptyMessage={providerLoading ? 'Loading providers…' : 'No eligible providers match your search'}
                  triggerClassName={deliverySelectClass}
                />
                {savedProviderError && <p role="alert" className="text-xs text-red-700">Could not load the assigned provider name. The assignment will be preserved.</p>}
                {providerError && <p role="alert" className="text-xs text-red-700">{providerError}</p>}
              </div>
            ) : (
              <select id={`cu-${field.name}`} className={inputClass}
                value={defaultLearningProvider?.id ?? ''} disabled>
                <option value="">{defaultProviderError ? 'Could not load the default Learning Provider'
                  : defaultProviderLoading ? 'Loading Learning Provider…' : 'No default Learning Provider'}</option>
                {defaultLearningProvider && <option value={defaultLearningProvider.id}>
                  {defaultLearningProvider.name}{defaultLearningProvider.ukprn
                    ? ` · UKPRN ${defaultLearningProvider.ukprn}` : ''}
                </option>}
              </select>
            )
          ) : field.lookup === 'employer' ? (
            <div className="space-y-2">
              <select
                id={`cu-${field.name}`}
                value={value}
                disabled={!organisationId || contactsLoading || savingContact}
                onChange={(event) => setField(field.name, event.target.value)}
                className={`${inputClass} cursor-pointer`}
              >
                <option value="">{!organisationId ? 'Select organisation first…' : contactsLoading ? 'Loading contacts…' : 'Select…'}</option>
                {contacts.filter((contact) => contact.organisationId === organisationId).map((contact) => (
                  <option key={contact.id} value={contact.id}>
                    {contact.email ? `${contact.name} — ${contact.email}` : contact.name}
                  </option>
                ))}
              </select>
              {organisationId && newContact?.field !== field.name && (
                <button type="button" className={deliveryActionClass}
                  disabled={savingContact || contactsLoading}
                  onClick={() => { setContactError(null); setNewContact({ field: field.name, name: '', email: '', phone: '' }); }}>
                  Add {field.name === 'lineManagerContactId' ? 'line manager' : 'representative'}
                </button>
              )}
              {newContact?.field === field.name && (
                <div className="grid gap-2 sm:grid-cols-3">
                  <input aria-label="Contact name" placeholder="Full name" value={newContact.name} className={inputClass}
                    onChange={(event) => setNewContact({ ...newContact, name: event.target.value })} />
                  <input aria-label="Contact email" placeholder="Email" inputMode="email" value={newContact.email} className={inputClass}
                    onChange={(event) => setNewContact({ ...newContact, email: event.target.value })} />
                  <input aria-label="Contact phone" placeholder="Phone (optional)" type="tel" value={newContact.phone} className={inputClass}
                    onChange={(event) => setNewContact({ ...newContact, phone: event.target.value })} />
                  <div className="flex gap-2 sm:col-span-3">
                    <button type="button" className={btnSecondary} disabled={savingContact} onClick={() => setNewContact(null)}>Cancel</button>
                    <button type="button" className={btnPrimary}
                      disabled={savingContact || !newContact.name.trim() || !newContact.email.trim()} onClick={saveContact}>
                      Save contact
                    </button>
                  </div>
                </div>
              )}
              {contactError && (newContact?.field ?? 'lineManagerContactId') === field.name && <p role="alert" className="text-sm text-red-700">{contactError}</p>}
            </div>
          ) : field.lookup === 'skillsCoach' ? (
            <select
              id={`cu-${field.name}`}
              value={value || (formData.coachName ? '__saved_coach__' : '')}
              aria-required={field.required}
              disabled={coachesLoading || Boolean(coachError)}
              onChange={(e) => {
                const selected = coaches.find((coach) => coach.email === e.target.value);
                setField('coachEmail', selected?.email ?? '');
                setField('coachName', selected?.name ?? '');
              }}
              className={`${inputClass} cursor-pointer`}
            >
              <option value="">{coachesLoading ? 'Loading skills coaches…' : 'Select…'}</option>
              {(value || formData.coachName) && !coaches.some((coach) => coach.email === value) && (
                <option value={value || '__saved_coach__'} disabled>
                  {formData.coachName || value} (current assignment)
                </option>
              )}
              {coaches.map((coach) => <option key={coach.email} value={coach.email}>{coach.name}</option>)}
            </select>
          ) : field.lookup ? (
            (() => {
              const { values, disabled, waitingFor, empty } = lookupState(field.lookup);
              return (
                <select
                  id={`cu-${field.name}`}
                  value={value}
                  disabled={disabled}
                  onChange={(e) => setField(field.name, e.target.value)}
                  className={`${inputClass} ${disabled ? 'cursor-not-allowed opacity-60' : 'cursor-pointer'}`}
                >
                  <option value="">
                    {disabled ? `Select a ${waitingFor} first…` : values.length === 0 ? empty : 'Select…'}
                  </option>
                  {field.lookup === 'caseOwner' && value && !values.includes(value) && (
                    <option value={value} disabled>{value} (current assignment)</option>
                  )}
                  {values.map((v) => <option key={v} value={v}>{v}</option>)}
                </select>
              );
            })()
          ) : field.type === 'select' ? (
            <select
              id={`cu-${field.name}`}
              value={value}
              onChange={(e) => setField(field.name, e.target.value)}
              className={`${inputClass} cursor-pointer`}
            >
              <option value="">Select…</option>
              {field.options?.map((opt) => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
          ) : field.type === 'radio' ? (
            <div className="flex flex-wrap items-center gap-4 sm:py-2">
              {field.options?.map((opt) => (
                <label key={opt.value} className="flex items-center gap-1.5 text-[13px] text-foreground-700 cursor-pointer">
                  <input
                    type="radio"
                    name={`cu-${field.name}`}
                    checked={value === opt.value}
                    onChange={() => setField(field.name, opt.value)}
                    className="accent-primary-500"
                  />
                  {opt.label}
                </label>
              ))}
            </div>
          ) : field.type === 'checkbox' ? (
            <div className="sm:py-2">
              <input
                id={`cu-${field.name}`}
                type="checkbox"
                checked={value === 'true'}
                onChange={(e) => setField(field.name, e.target.checked ? 'true' : 'false')}
                className="accent-primary-500 w-4 h-4 cursor-pointer"
              />
            </div>
          ) : field.type === 'textarea' ? (
            <textarea
              id={`cu-${field.name}`}
              value={value}
              rows={3}
              placeholder={field.placeholder}
              onChange={(e) => setField(field.name, e.target.value)}
              className={inputClass}
            />
          ) : field.type === 'date' ? (
            <DatePickerField label={field.label} hideLabel inputId={`cu-${field.name}`} value={value} onChange={next => setField(field.name, next)} required={field.required} />
          ) : (
            <input
              id={`cu-${field.name}`}
              type={field.type}
              value={value}
              placeholder={field.placeholder}
              onChange={(e) => setField(field.name, e.target.value)}
              className={inputClass}
            />
          )}
          {field.hint && <p className="text-[11px] text-foreground-400 mt-1">{field.hint}</p>}
        </div>
      </div>
    );
  };

  if (creatingOrganisation) {
    return <CreateOrganisationModal onClose={() => setCreatingOrganisation(false)} onSaved={(organisation) => {
      setSelectedOrganisation(organisation);
      setOrganisations((current) => [...current, organisation]);
      setProviderOptionsRequested(false);
      setProviderRows([]);
      setProviderSearch('');
      setAppliedProviderSearch('');
      setProviderPage(1);
      setFormData((current) => ({
        ...current, organisationId: organisation.id, organization: organisation.name,
        employer: organisation.name, lineManagerContactId: '', representativeContactId: '',
      }));
    }} />;
  }

  return (
    <Modal
      title={editing ? `Edit ${editing.name || 'user'}` : 'Add user'}
      size="max-w-3xl"
      onClose={onClose}
      footer={
        <>
          <button type="button" className={btnSecondary} onClick={onClose} disabled={submitting}>Close</button>
          {/* Saving is held back until the record has loaded: submitting a form
              that is still filling in would write the blanks over what is
              there. */}
          <button
            type="button"
            className={btnPrimary}
            onClick={() => handleSubmit()}
            disabled={submitting || hydrating || Boolean(hydrateError)}
          >
            {submitting
              ? <><AppIcon className="ri-loader-4-line animate-spin" />Saving…</>
              : editing
                ? <><AppIcon className="ri-save-line" />Save changes</>
                : <><AppIcon className="ri-user-add-line" />Create</>}
          </button>
        </>
      }
    >
      {hydrateError && (
        <div className="mb-4 rounded-xl border border-red-200/70 bg-red-50 px-4 py-3">
          <p className="text-[12px] text-red-700">
            <AppIcon className="ri-error-warning-line mr-1" />
            Could not load this learner&apos;s details: {hydrateError}
          </p>
          <p className="mt-1 text-[11px] text-red-600">
            Nothing is editable until they load, so a blank field cannot be saved over a real value.
          </p>
        </div>
      )}
      {hydrating && !hydrateError && <ModalContentSkeleton fields={8} />}
      {!hydrating && !hydrateError && <form onSubmit={handleSubmit} className="space-y-5">
        {SECTIONS.map((section) => {
          const fields = section.fields.filter((f) => shows(f, kind, phase));
          if (fields.length === 0) return null;
          return (
            <section key={section.title} className="rounded-xl border border-foreground-200/70 overflow-hidden">
              <header className="flex items-center gap-2 px-4 py-2.5 bg-background-100/70 border-b border-foreground-200/60">
                <AppIcon className={`${section.icon} text-primary-500`} />
                <h3 className="text-[12px] font-semibold uppercase tracking-wider text-foreground-600">{section.title}</h3>
              </header>
              <div className="divide-y divide-foreground-100">{fields.map(renderField)}</div>
              {section.title === 'Programme' && (lookupError || groupLookupError) && (
                <p className="px-4 py-2 text-[11px] text-red-600 border-t border-foreground-100">
                  <AppIcon className="ri-error-warning-line mr-1" />Could not load curriculum options: {groupLookupError || lookupError}
                </p>
              )}
              {section.title === 'Delivery & employer' && staffError && (
                <p className="px-4 py-2 text-[11px] text-red-600 border-t border-foreground-100">
                  <AppIcon className="ri-error-warning-line mr-1" />Could not load case owners: {staffError}
                </p>
              )}
              {section.title === 'Delivery & employer' && coachError && (
                <p className="px-4 py-2 text-[11px] text-red-600 border-t border-foreground-100">
                  Could not load skills coaches: {coachError}. The existing assignment will be preserved.
                </p>
              )}
              {section.title === 'Delivery & employer' && employerError && (
                <p className="px-4 py-2 text-[11px] text-red-600 border-t border-foreground-100">
                  <i className="ri-error-warning-line mr-1" />Could not load organisations: {employerError}. The
                  dropdown is empty because the lookup failed, not because no organisations exist — if the backend was
                  started before this feature was added, restart it.
                </p>
              )}
            </section>
          );
        })}

        {/* Destination table. Last in the form, as requested — this is the switch
            that decides which table the row is written to.

            Read-only once the record exists. Both kinds share the table, so the
            switch is one column — but an apprenticeship learner turned
            commercial loses their funded-ILR compliance trail, and a details
            form is not where that decision belongs. */}
        <section className="rounded-xl border-2 border-primary-200 overflow-hidden">
          <header className="flex items-center gap-2 px-4 py-2.5 bg-primary-50 border-b border-primary-200/60">
            <AppIcon className="ri-git-branch-line text-primary-500" />
            <h3 className="text-[12px] font-semibold uppercase tracking-wider text-primary-700">Learner type</h3>
          </header>
          <div className="p-4 space-y-2.5">
            <p className="text-[12px] text-foreground-500">
              {editing
                ? 'Set when the learner was created. Changing it would drop or invent a funded-ILR compliance trail, so it is not editable here.'
                : 'Both kinds are stored in the same learner table; this sets which kind the record is.'}
            </p>
            {([
              {
                value: 'apprenticeship' as LearnerKind,
                label: 'Apprenticeship learner',
                detail: 'Full ILR, compliance documents and the enrolment wizard.',
                disabled: Boolean(editing),
              },
              {
                value: 'commercial' as LearnerKind,
                label: 'Commercial learner',
                detail: 'Commercial delivery, no funded-ILR compliance trail.',
                disabled: Boolean(editing),
              },
            ]).map((opt) => (
              <label
                key={opt.value}
                className={`flex items-start gap-3 p-3 rounded-lg border transition-smooth ${
                  // The record's own kind stays highlighted while editing: it is
                  // fixed, not unavailable, and greying it out would read as
                  // though the learner had no kind at all.
                  kind === opt.value
                    ? `border-primary-400 bg-primary-50/60 ${opt.disabled ? 'cursor-not-allowed' : 'cursor-pointer'}`
                    : opt.disabled
                      ? 'border-foreground-200 bg-background-100/40 opacity-60 cursor-not-allowed'
                      : 'border-foreground-200 hover:bg-background-100/60 cursor-pointer'
                }`}
              >
                <input
                  type="radio"
                  name="cu-learner-kind"
                  checked={kind === opt.value}
                  disabled={opt.disabled}
                  onChange={() => setKind(opt.value)}
                  className="accent-primary-500 mt-0.5 disabled:cursor-not-allowed"
                />
                <span className="min-w-0">
                  <span className="block text-[13px] font-medium text-foreground-800">
                    {opt.label}
                    {opt.disabled && (
                      <span className="ml-2 align-middle rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide bg-foreground-200/70 text-foreground-500">
                        Unavailable
                      </span>
                    )}
                  </span>
                  <span className="block text-[11px] text-foreground-400 mt-0.5">{opt.detail}</span>
                </span>
              </label>
            ))}
          </div>
        </section>

        {/* Invitation — always sent on save. Stated rather than asked: a learner
            with no account is a record nobody can sign in as. */}
        <section className="rounded-xl border border-foreground-200/70 overflow-hidden">
          <header className="flex items-center gap-2 px-4 py-2.5 bg-background-100/70 border-b border-foreground-200/60">
            <AppIcon className="ri-mail-send-line text-primary-500" />
            <h3 className="text-[12px] font-semibold uppercase tracking-wider text-foreground-600">
              Invitation
            </h3>
          </header>
          <div className="p-4">
            <p className="text-[13px] font-medium text-foreground-800">
              They will get a platform account when you save.
            </p>
            <p className="text-[12px] text-foreground-500 mt-0.5">
              Send their invitation from Accounts in the Super Admin workspace when the record is ready — that emails a single-use link to set their own password. They cannot sign in until they do.
            </p>
          </div>
        </section>

        {/* allow Enter-to-submit without a visible duplicate button */}
        <button type="submit" className="hidden" aria-hidden="true" tabIndex={-1} />
      </form>}
    </Modal>
  );
}
