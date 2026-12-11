import { StrictMode } from 'react';
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { clearAllCachedResources } from '@/api/cachedRequest';
import { notifyStaffDirectoryChanged } from '@/api/staffDirectoryEvents';
import { STAFF_OPTIONS_TTL_MS, useAssignmentStaff } from './useAssignmentStaff';
const request = vi.hoisted(() => vi.fn());
vi.mock('./catalogApi', () => ({ catalogRequest: request }));
function Row({ label = 'row', kind = 'coach' }: {label?: string; kind?: 'coach' | 'tutor'}) {
  const directory = useAssignmentStaff(kind);
  return <section aria-label={label}><span>{directory.people?.map(p => p.name).join(',') ?? 'Loading'}</span>
    <button onClick={() => void directory.refresh()}>Open {label}</button><p role="status">{directory.error}</p></section>;
}
afterEach(() => { cleanup(); notifyStaffDirectoryChanged(); request.mockReset(); clearAllCachedResources(); vi.useRealTimers(); vi.restoreAllMocks(); });

it('deduplicates twenty StrictMode rows per kind, reuses fresh data on open/focus/remount and never polls', async () => {
  vi.useFakeTimers();request.mockResolvedValue({staff:[{id:'uuid',name:'Shared person'}]});
  const rows=<StrictMode>{Array.from({length:20},(_,i)=><Row key={i} label={'tutor'+i} kind="tutor"/>)}<Row label="coach"/></StrictMode>;
  const first=render(rows);await act(async()=>{});
  expect(request).toHaveBeenCalledTimes(2);
  await act(async()=>{screen.getByText('Open tutor0').click();screen.getByText('Open tutor1').click();window.dispatchEvent(new Event('focus'));});
  expect(request).toHaveBeenCalledTimes(2);
  first.unmount();render(rows);await act(async()=>{});expect(request).toHaveBeenCalledTimes(2);
  await act(async()=>{vi.advanceTimersByTime(10*60_000);});
  expect(request).toHaveBeenCalledTimes(2);
  expect(vi.getTimerCount()).toBe(0);
});
it('refreshes only stale kinds on focus and deduplicates stale dropdown opens', async () => {
  let name='Original name';request.mockImplementation(async()=>({staff:[{id:'uuid',name}]}));
  let now=Date.now();vi.spyOn(Date,'now').mockImplementation(()=>now);
  render(<><Row label="one"/><Row label="two"/></>);
  await screen.findAllByText('Original name');expect(request).toHaveBeenCalledTimes(1);
  now+=STAFF_OPTIONS_TTL_MS-1;
  await act(async()=>{window.dispatchEvent(new Event('focus'));screen.getByText('Open one').click();});
  expect(request).toHaveBeenCalledTimes(1);
  name='Renamed person';now+=2;
  await act(async()=>{screen.getByText('Open one').click();screen.getByText('Open two').click();window.dispatchEvent(new Event('focus'));});
  expect(request).toHaveBeenCalledTimes(2);expect(screen.getAllByText(name)).toHaveLength(2);
  now+=STAFF_OPTIONS_TTL_MS+1;name='Changed by another administrator';
  await act(async()=>{window.dispatchEvent(new Event('focus'));});
  expect(request).toHaveBeenCalledTimes(3);expect(screen.getAllByText(name)).toHaveLength(2);
});
it('invalidates fresh data on staff mutations, including changes while the page is closed', async () => {
  let name='Before mutation';request.mockImplementation(async()=>({staff:[{id:'uuid',name}]}));
  const first=render(<Row/>);await screen.findByText(name);
  name='After mutation';await act(async()=>{notifyStaffDirectoryChanged();});
  expect(screen.getByText(name)).toBeVisible();expect(request).toHaveBeenCalledTimes(2);
  first.unmount();name='Changed while closed';notifyStaffDirectoryChanged();
  render(<Row/>);await screen.findByText(name);expect(request).toHaveBeenCalledTimes(3);
});
it('handles empty data and retries a failed initial read on focus without polling', async () => {
  request.mockRejectedValueOnce(new Error('Staff service unavailable')).mockResolvedValue({staff:[]});
  render(<Row/>);await screen.findByText('Staff service unavailable');
  await act(async()=>{window.dispatchEvent(new Event('focus'));});
  await waitFor(()=>expect(screen.getByRole('status')).toBeEmptyDOMElement());expect(request).toHaveBeenCalledTimes(2);
});
it('keeps cached people on a failed revalidation and discards responses superseded by a mutation', async () => {
  request.mockResolvedValueOnce({staff:[{id:'uuid',name:'Cached person'}]});
  let now=Date.now();vi.spyOn(Date,'now').mockImplementation(()=>now);
  render(<Row/>);await screen.findByText('Cached person');
  request.mockRejectedValueOnce(new Error('Temporary failure'));now+=STAFF_OPTIONS_TTL_MS+1;
  await act(async()=>{window.dispatchEvent(new Event('focus'));});
  expect(screen.getByText('Cached person')).toBeVisible();expect(screen.getByRole('status')).toHaveTextContent('Temporary failure');
  let finish:(value:unknown)=>void=()=>{};
  request.mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve;}));
  await act(async()=>{screen.getByText('Open row').click();});
  request.mockResolvedValueOnce({staff:[{id:'uuid',name:'Newest person'}]});
  await act(async()=>{notifyStaffDirectoryChanged();});
  await act(async()=>{finish({staff:[{id:'uuid',name:'Obsolete person'}]});});
  expect(screen.getByText('Newest person')).toBeVisible();expect(screen.queryByText('Obsolete person')).toBeNull();
});
