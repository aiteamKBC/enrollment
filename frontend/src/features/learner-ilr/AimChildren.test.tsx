import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AimChildren } from './AimChildren';
import type { LearnerAim, LearnerEpisode } from './api';

describe('aim child record history', () => {
  it('keeps reported records visible and separates them from draft and template defaults', () => {
    const aim = {
      aim_type: '1', financial_records: [
        { id: 'reported', type: 'TNP', code: '1', date: '2026-09-10', amount: 1000, state: 'reported', source: 'staff_entry', evidence: '', revision: 1 },
        { id: 'confirmed', type: 'PMR', code: '1', date: '2026-10-10', amount: 50, state: 'confirmed', source: 'staff_entry', evidence: '', revision: 1 },
        { id: 'draft', type: 'TNP', code: '2', date: '2026-09-10', amount: 200, state: 'draft', source: 'staff_entry', evidence: '', revision: 1 },
      ],
      hours_records: [], provider_monitoring_records: [],
      fam_records: [{ id: 'act', type: 'ACT', code: '1', date_from: '2026-09-10', state: 'proposed', source: 'published_template', evidence: '', revision: 1 }],
      previously_reported: false, reported_at: null,
    } as LearnerAim;
    const episode = { status: 'draft', collection_year: '2026-27' } as LearnerEpisode;
    render(<AimChildren aim={aim} episode={episode} learnerId="123" onSaved={async () => {}} />);
    fireEvent.click(within(screen.getByLabelText('Apprenticeship financial records')).getByText(/Apprenticeship financial records/));
    expect(screen.getByText('Reported records')).toBeInTheDocument();
    expect(screen.getByText('Confirmed records')).toBeInTheDocument();
    expect(screen.getByText('Draft records')).toBeInTheDocument();
    const reportedRow = screen.getAllByText('TNP 1')[0].closest('tr');
    expect(reportedRow).not.toBeNull();
    expect(within(reportedRow!).queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument();
    expect(screen.getAllByText('£1,000').length).toBeGreaterThan(0);
    expect(screen.getByText(/Latest entered TNP1 \+ TNP2/)).toHaveTextContent('£1,200');
    fireEvent.click(within(screen.getByLabelText('Apprenticeship contract type')).getByText(/Apprenticeship contract type/));
    expect(screen.getByText('Proposed template defaults')).toBeInTheDocument();
  });

  it('shows historical child rows even when a new row is not applicable to the component', () => {
    const aim = {
      aim_type: '3', english_maths_component: false,
      financial_records: [{ id: 'historical', type: 'TNP', code: '1', date: '2025-09-10', amount: 1000,
        state: 'reported', source: 'historical_return', evidence: '', revision: 1 }],
      fam_records: [{ id: 'historical-act', type: 'ACT', code: '2', date_from: '2025-09-10',
        state: 'reported', source: 'historical_return', evidence: '', revision: 1 }],
      hours_records: [], provider_monitoring_records: [], previously_reported: true, reported_at: '2025-09-10',
    } as LearnerAim;
    render(<AimChildren aim={aim} episode={{ status: 'draft', collection_year: '2026-27' } as LearnerEpisode}
      learnerId="123" onSaved={async () => {}} />);
    const financial = screen.getByLabelText('Apprenticeship financial records');
    fireEvent.click(within(financial).getByText(/Apprenticeship financial records/));
    expect(within(financial).getAllByText('TNP 1').length).toBeGreaterThan(0);
    expect(within(financial).getAllByText('£1,000').length).toBeGreaterThan(0);
    expect(within(financial).getByRole('button', { name: 'Add record' })).toBeDisabled();
    const act = screen.getByLabelText('Apprenticeship contract type');
    fireEvent.click(within(act).getByText(/Apprenticeship contract type/));
    expect(within(act).getAllByText('ACT 2').length).toBeGreaterThan(0);
    expect(within(act).getByRole('button', { name: 'Add record' })).toBeDisabled();
  });
});
