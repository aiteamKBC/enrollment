import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, useLocation, useNavigate } from 'react-router-dom';
import { expect, it, vi } from 'vitest';
import { useUnsavedAssessment } from '../useUnsavedAssessment';

it('warns before internal navigation and retains the current route when cancelled', () => {
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
  function Probe() {
    useUnsavedAssessment(true);
    const location = useLocation(), navigate = useNavigate();
    return <><p>{location.pathname}</p><button onClick={() => navigate('/next')}>Leave</button></>;
  }
  const page = render(<MemoryRouter initialEntries={['/assessment']}><Probe /></MemoryRouter>);
  fireEvent.click(screen.getByText('Leave'));
  expect(screen.getByText('/assessment')).toBeInTheDocument();
  confirm.mockReturnValue(true);
  fireEvent.click(screen.getByText('Leave'));
  expect(screen.getByText('/next')).toBeInTheDocument();
  expect(confirm).toHaveBeenCalledTimes(2);
  page.unmount(); confirm.mockRestore();
});
