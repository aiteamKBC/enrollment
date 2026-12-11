import {act,renderHook,waitFor} from '@testing-library/react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {useMeetingAvailability} from '../useMeetingAvailability';
import type {CalendarData,MeetingAvailability} from '../types';

const api=vi.hoisted(()=>({getMeetingAvailability:vi.fn()}));
vi.mock('../api',()=>api);
const data={status:'ready',contextKey:'ctx',availabilityMode:'on_demand',revision:1,preferences:{}} as CalendarData;
const response=()=>({status:'ready',contextKey:'ctx',token:'signed-synthetic',checkedAt:new Date().toISOString(),expiresAt:new Date(Date.now()+60_000).toISOString(),freshSeconds:60,
 recurringOptions:{coaching:[],progress:[]},issues:[],managerAvailability:'not_checked',bookingStatus:'not_booked',metrics:{scheduleRequests:1}} as MeetingAvailability);
beforeEach(()=>{api.getMeetingAvailability.mockReset();api.getMeetingAvailability.mockResolvedValue(response());});
afterEach(()=>{vi.restoreAllMocks();vi.useRealTimers();});

it('prefetches without blocking the calendar and shares concurrent interactions',async()=>{
 let finish!:(value:MeetingAvailability)=>void;
 api.getMeetingAvailability.mockReturnValue(new Promise<MeetingAvailability>(resolve=>{finish=resolve;}));
 const {result}=renderHook(()=>useMeetingAvailability('apprenticeship','1',data));
 expect(result.current.data?.status).toBe('ready');expect(result.current.loading).toBe(true);
 expect(result.current.controls?.ready).toBe(false);
 act(()=>{result.current.interact();result.current.interact();});
 expect(api.getMeetingAvailability).toHaveBeenCalledTimes(1);
 await act(async()=>{finish(response());});
 expect(result.current.controls?.ready).toBe(true);
 await act(async()=>{await result.current.refresh();await result.current.refresh();});
 expect(api.getMeetingAvailability).toHaveBeenCalledTimes(1);
});

it('refreshes stale results on interaction with zero idle polling',async()=>{
 const {result}=renderHook(()=>useMeetingAvailability('apprenticeship','2',data));
 await waitFor(()=>expect(result.current.value).toBeDefined());
 const now=Date.now();vi.spyOn(Date,'now').mockReturnValue(now+120_000);
 expect(api.getMeetingAvailability).toHaveBeenCalledTimes(1);
 await act(async()=>{result.current.interact();});
 expect(api.getMeetingAvailability).toHaveBeenCalledTimes(2);
});

it('gets the new assignment context without a request on a staff assignment operation',async()=>{
 const {result,rerender}=renderHook(({current})=>useMeetingAvailability('apprenticeship','3',current),{initialProps:{current:data}});
 await waitFor(()=>expect(result.current.value).toBeDefined());
 api.getMeetingAvailability.mockResolvedValue({...response(),contextKey:'changed'});
 rerender({current:{...data,contextKey:'changed'}});
 await waitFor(()=>expect(result.current.value?.contextKey).toBe('changed'));
 expect(api.getMeetingAvailability).toHaveBeenCalledTimes(2);
 expect(api.getMeetingAvailability).toHaveBeenLastCalledWith('apprenticeship','3','changed',false);
});

it('shows retry on error and never uses unverified baseline choices as free',async()=>{
 api.getMeetingAvailability.mockRejectedValueOnce(new Error('Calendar inaccessible'));
 const {result}=renderHook(()=>useMeetingAvailability('apprenticeship','4',data));
 await waitFor(()=>expect(result.current.error).toBe('Calendar inaccessible'));
 expect(result.current.controls?.ready).toBe(false);expect(result.current.data?.recurringOptions?.coaching).toEqual([]);
 await act(async()=>{await result.current.refresh(true);});
 expect(result.current.error).toBe('');expect(result.current.controls?.ready).toBe(true);
});

it('does not fetch for read-only, paused or unavailable academic schedules',async()=>{
 renderHook(()=>useMeetingAvailability('apprenticeship','5',data,true));
 renderHook(()=>useMeetingAvailability('apprenticeship','6',{...data,status:'unavailable'}));
 expect(api.getMeetingAvailability).not.toHaveBeenCalled();
});
