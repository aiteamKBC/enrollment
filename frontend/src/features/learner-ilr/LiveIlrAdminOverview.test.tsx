import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { LiveIlrAdminOverview } from './LiveIlrAdminOverview';
import type { LearnerAdminPreview, LearnerEpisode } from './api';

afterEach(cleanup);

const preview: LearnerAdminPreview = {
  collection_year: '2026-27',
  identity: { reference: null, programme: 'Programme A', cohort: null,
    learner_start_date: null, learner_end_date: null, cohort_start_date: null, cohort_end_date: null },
  learner_fields: { uln: null, postcode_prior: null, ethnicity: null,
    highest_qualification: null, employment_status: null, health_condition_codes: null },
  placement: null, template: null, reporting: null,
  missing: ['Confirm the learner programme before creating an ILR episode'],
};

it('shows incomplete learner information without creating or concealing Admin content', () => {
  render(<LiveIlrAdminOverview preview={preview} episodes={[]} onboardingStatus="In progress" onOpenIlr={vi.fn()}
    onOpenExtended={vi.fn()} onRefresh={vi.fn()} loading={false} />);
  expect(screen.getByRole('status').textContent).toContain('Onboarding: In progress');
  expect(screen.getByText('Current ILR administration information')).toBeTruthy();
  expect(screen.getByText('Programme and Learning Delivery Aims')).toBeTruthy();
  expect(screen.getByText('Confirm the learner programme before creating an ILR episode')).toBeTruthy();
  expect(screen.getAllByText('Not recorded').length).toBeGreaterThan(0);
});

it('does not show the onboarding notice once onboarding is completed', () => {
  render(<LiveIlrAdminOverview preview={preview} episodes={[]} onboardingStatus="Completed" onOpenIlr={vi.fn()}
    onOpenExtended={vi.fn()} onRefresh={vi.fn()} loading={false} />);
  expect(screen.queryByText(/Onboarding:/)).toBeNull();
  expect(screen.getByText('Programme and Learning Delivery Aims')).toBeTruthy();
});

it('shows a date discrepancy as a review warning without changing recorded ILR aims', () => {
  render(<LiveIlrAdminOverview preview={{ ...preview, missing: [],
    warnings: ['The recorded ILR learning start differs from the programme Start Date.'] }}
    episodes={[]} onOpenIlr={vi.fn()} onOpenExtended={vi.fn()} onRefresh={vi.fn()} loading={false} />);
  expect(screen.getByText('Programme and ILR reconciliation')).toBeVisible();
  expect(screen.getByText(/recorded ILR learning start differs/)).toBeVisible();
});

it('shows provisional Programme Aims during incomplete onboarding without claiming learner-specific dates', () => {
  render(<LiveIlrAdminOverview preview={{ ...preview, placement: {
    programme_id: 'p', programme: 'Programme A', cohort: 'Cohort A', confirmed: false },
    template: { version: 3, effective_from: '2026-08-01', effective_to: null,
      preview_date: '2026-10-01', snapshot: { funding_model: '36', programme_type: '25',
        standard_code: '123', source_of_funding: '105', programme_aim: { learn_aim_ref: 'ZPROG' },
        component_aims: [{ learn_aim_ref: 'ZCOMP', english_maths_component: false }] } }, missing: [],
  }} episodes={[]} onboardingStatus="In progress" onOpenIlr={vi.fn()} onOpenExtended={vi.fn()} onRefresh={vi.fn()} loading={false} />);
  expect(screen.getByText(/Programme Aim · ZPROG/)).toBeTruthy();
  expect(screen.getByText(/Learning Delivery Aim · ZCOMP/)).toBeTruthy();
  expect(screen.getAllByText('Published template · proposed')).toHaveLength(2);
  expect(screen.getByText(/Programme placement is provisional/)).toBeTruthy();
  expect(screen.getByText(/Learner-specific dates and outcomes remain unconfirmed/)).toBeTruthy();
});

it('shows recorded base aims ahead of an applicable template', () => {
  const episode = { id: 'e', collection_year: '2026-27', aims: [{ id: 'a', aim_type: '1', learn_aim_ref: 'SAVED',
    funding_model: '36', programme_type: '25', standard_code: '123', source_of_funding: '105',
    start_date: '2026-09-01', planned_end_date: null, actual_end_date: null,
    completion_status: '1', outcome: '', delivery_postcode: '', assessment_organisation: '',
    achievement_date: null, fam_records: [], financial_records: [], hours_records: [],
    provider_monitoring_records: [] }] } as unknown as LearnerEpisode;
  render(<LiveIlrAdminOverview preview={{ ...preview, template: { version: 1,
    effective_from: '2026-08-01', effective_to: null, preview_date: '2026-09-01',
    snapshot: { funding_model: '36', programme_type: '25', standard_code: '123',
      source_of_funding: '105', programme_aim: { learn_aim_ref: 'TEMPLATE' }, component_aims: [] },
  } }} episodes={[episode]} onOpenIlr={vi.fn()} onOpenExtended={vi.fn()} onRefresh={vi.fn()} loading={false} />);
  expect(screen.getByText(/Programme Aim · SAVED/)).toBeTruthy();
  expect(screen.queryByText(/Programme Aim · TEMPLATE/)).toBeNull();
});

it('shows an official generic aim as proposed while leaving undefined delivery aims unrecorded', () => {
  render(<LiveIlrAdminOverview preview={{ ...preview,
    placement: { programme_id: 'p', programme: 'Programme A', cohort: 'Cohort A',
      confirmed: false, catalogue_standard: 'Descriptive standard' },
    proposed_aims: { source: 'lars_v12', preview_date: '2027-01-15',
      programme_aim: { aim_type: '1', learn_aim_ref: 'ZPROG001', title: 'Generic programme aim' },
      component_aims: [] },
  }} episodes={[]} onboardingStatus="Not started" onOpenIlr={vi.fn()}
    onOpenExtended={vi.fn()} onRefresh={vi.fn()} loading={false} />);
  expect(screen.getByText(/Programme Aim · ZPROG001/)).toBeTruthy();
  expect(screen.getByText('Pinned LARS · proposed')).toBeTruthy();
  expect(screen.getByText('Descriptive standard')).toBeTruthy();
  expect(screen.getByText(/Learning Delivery Aims:/)).toBeTruthy();
  expect(screen.queryByText(/Learning Delivery Aim ·/)).toBeNull();
});

it('does not present a historical episode aim as the current collection-year aim', () => {
  const historic = { id: 'old', collection_year: '2025-26', aims: [{ id: 'old-aim',
    aim_type: '1', learn_aim_ref: 'HISTORIC' }] } as unknown as LearnerEpisode;
  render(<LiveIlrAdminOverview preview={{ ...preview, proposed_aims: {
    source: 'lars_v12', preview_date: '2026-12-01',
    programme_aim: { aim_type: '1', learn_aim_ref: 'ZPROG001', title: 'Generic programme aim' },
    component_aims: [],
  } }} episodes={[historic]} onOpenIlr={vi.fn()} onOpenExtended={vi.fn()} onRefresh={vi.fn()} loading={false} />);
  expect(screen.getByText(/Programme Aim · ZPROG001/)).toBeTruthy();
  expect(screen.queryByText(/Programme Aim · HISTORIC/)).toBeNull();
});
