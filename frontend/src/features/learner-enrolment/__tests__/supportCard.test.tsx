import { afterEach, expect, it } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { EnrolmentSupportCard } from '../EnrolmentSupportCard';

afterEach(cleanup);

it('offers the enrolment contact routes and an accessible compact toggle', () => {
  render(<EnrolmentSupportCard />);

  expect(screen.getByRole('complementary', { name: 'Enrolment support' })).toBeInTheDocument();
  expect(screen.getByRole('heading', { name: 'Need help?' })).toBeInTheDocument();
  expect(screen.getByText("Having difficulty completing your enrolment? We're here to help.")).toBeInTheDocument();
  expect(screen.getByText('Email our team')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'office@kentbusinesscollege.org' })).toHaveAttribute('href', 'mailto:office@kentbusinesscollege.org');
  const booking = screen.getByRole('link', { name: 'Book an enrolment meeting' });
  expect(booking).toHaveAttribute('href', 'https://bookings.cloud.microsoft/book/ComplianceMeetingwithJennifer@kentbusinesscollege.com/s/fphMdsyG20aBBX-07Lqghw2?ismsaljsauthenabled');
  expect(booking).toHaveAttribute('target', '_blank');
  expect(booking).toHaveAttribute('rel', 'noopener noreferrer');

  const toggle = screen.getByRole('button', { name: 'Need help?' });
  expect(toggle).toHaveAttribute('aria-expanded', 'false');
  expect(toggle).toHaveAttribute('aria-controls', 'enrolment-support-details');
  fireEvent.click(toggle);
  expect(toggle).toHaveAttribute('aria-expanded', 'true');
  fireEvent.click(toggle);
  expect(toggle).toHaveAttribute('aria-expanded', 'false');
});
