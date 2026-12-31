/**
 * The eligibility form's editable layout -- what the "Edit eligibility form"
 * builder publishes and /apprenticeship_application renders from.
 *
 * Built-in questions (the ones the form has always asked) are addressed by
 * their answer key from the registry; the layout only says which section each
 * sits in, whether it is shown and required, and for the choice questions
 * their answer list. Custom questions carry their own definition, and the
 * server assigns each one a column in enrolment.eligibility_form (see
 * enrolment_api/eligibility_layout.py) -- the client never chooses storage.
 */

import type { InformationTheme } from '../informationThemes';

export type EligibilityQuestionType = 'text' | 'number' | 'date' | 'yesno' | 'dropdown' | 'heading' | 'description' | 'information';

export const isContentType = (type?: EligibilityQuestionType): type is 'heading' | 'description' | 'information' =>
  type === 'heading' || type === 'description' || type === 'information';

export const QUESTION_TYPES: { value: EligibilityQuestionType; label: string }[] = [
  { value: 'text', label: 'Text' },
  { value: 'number', label: 'Number' },
  { value: 'date', label: 'Date' },
  { value: 'yesno', label: 'Yes / No' },
  { value: 'dropdown', label: 'Dropdown' },
  { value: 'heading', label: 'Heading' },
  { value: 'description', label: 'Description' },
  { value: 'information', label: 'Information' },
];

/** Original published condition shape ("Yes"/"No" for a yes/no question). */
export interface LegacyEligibilityCondition {
  field: string;
  values: string[];
}

export type EligibilityConditionRule = { field: string } & (
  | { operator: 'is' | 'is_not' | 'greater_than' | 'less_than'; value: string }
  | { operator: 'is_one_of'; values: string[] }
);

/** Legacy conditions remain readable in already published layouts. */
export type EligibilityCondition = LegacyEligibilityCondition | {
  mode: 'all' | 'any';
  rules: EligibilityConditionRule[];
};

/** For a required choice question, all answers outside this list fail screening. */
export interface EligibilityScreeningRule {
  eligibleAnswers: string[];
}

export interface EligibilityItem {
  key: string;
  builtin: boolean;
  /** Removed from the form. Kept in the layout so its column and answers survive. */
  hidden: boolean;
  /** Undefined on a built-in question = its registry default. */
  required?: boolean;
  /** A built-in choice question's answer list (undefined = the standard list), or a custom dropdown's options. */
  options?: string[];
  /** Display wording for a custom Yes / No question; stored answers remain boolean. */
  optionLabels?: { Yes: string; No: string };
  // ── custom questions only ──
  label?: string;
  type?: EligibilityQuestionType;
  helpText?: string;
  /** Rich text and theme for an information card. The label is its title. */
  body?: string;
  theme?: InformationTheme;
  condition?: EligibilityCondition | null;
  screeningRule?: EligibilityScreeningRule | null;
  /** Server-assigned column; read-only on the client. */
  column?: string;
}

export interface EligibilitySection {
  slug: string;
  title: string;
  /** Undefined on a built-in section = its standard description. */
  description?: string;
  builtin: boolean;
  hidden: boolean;
  items: EligibilityItem[];
}

export interface EligibilityLayout {
  /** Runtime capability supplied by Django, never enabled by a saved layout. */
  workplaceEnabled?: boolean;
  sections: EligibilitySection[];
  /** Edited wording, by text slot (see registry.ts). A slot not listed here shows its standard wording. */
  texts?: Record<string, string>;
  /** Staff-only HTML for the eligible applicant's activation email introduction. */
  activationEmailHtml?: string;
  /** Staff draft metadata; removed when the layout is published. */
  copiedFromVersion?: number;
}

/** What the layout endpoints return. `layout` is null until one is published; the public one carries no names. */
export interface EligibilityLayoutResponse {
  workplaceEnabled?: boolean;
  layout: EligibilityLayout | null;
  version: number | null;
  updatedAt?: string;
  updatedBy?: string;
  draft?: { id: number; layout: EligibilityLayout; updatedAt: string; updatedBy: string } | null;
  versions?: EligibilityPublishedVersion[];
}

export interface EligibilityPublishedVersion {
  version: number;
  status: 'published' | 'archived';
  publishedAt: string;
  publishedBy: string;
}
