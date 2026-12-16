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

it('keeps independently verified choices from a fresh partial horizon',async()=>{
 const partial=response();partial.status='attention_required';
 partial.recurringOptions.coaching=[{key:'weekday:1:2027-02-23',label:'Tuesday',disabled:false,reason:'',times:[{time:'11:00',coverage:1,total:1}]}];
 api.getMeetingAvailability.mockResolvedValue(partial);
 const {result}=renderHook(()=>useMeetingAvailability('apprenticeship','partial',data));
 await waitFor(()=>expect(result.current.value).toBeDefined());
 expect(result.current.controls?.ready).toBe(false);expect(result.current.controls?.usable).toBe(true);
 expect(result.current.data?.recurringOptions?.coaching).toHaveLength(1);
});

it('keeps fresh verified options usable through a failed background refresh, bounded by their original expiry',async()=>{
 const fresh=response();api.getMeetingAvailability.mockResolvedValue(fresh);
 const {result}=renderHook(()=>useMeetingAvailability('apprenticeship','background',data));
 await waitFor(()=>expect(result.current.value).toBeDefined());
 let reject!:(reason:Error)=>void;
 api.getMeetingAvailability.mockReturnValue(new Promise((_resolve,no)=>{reject=no;}));
 let pending!:Promise<unknown>;
 act(()=>{pending=result.current.refresh(true).catch(()=>{});});
 expect(result.current.loading).toBe(true);expect(result.current.controls?.ready).toBe(true);
 await act(async()=>{reject(new Error('Temporary transport failure'));await pending;});
 expect(result.current.value).toEqual(fresh);expect(result.current.controls?.usable).toBe(true);
 vi.spyOn(Date,'now').mockReturnValue(Date.parse(fresh.expiresAt)+1);
 api.getMeetingAvailability.mockRejectedValue(new Error('Still unavailable'));
 await act(async()=>{await result.current.refresh(true).catch(()=>{});});
 expect(result.current.controls?.usable).toBe(false);
});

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

it('never reloads general availability for an existing pending or verified reservation, including on dropdown interaction',()=>{
 const {result}=renderHook(()=>useMeetingAvailability('apprenticeship','reserved',{...data,reservation:{enabled:true,id:'lease',status:'temporarily_reserved',version:1,expiresAt:'2027-01-01T00:00:00Z',rebookingRequired:false}}));
 act(()=>result.current.interact());expect(result.current.enabled).toBe(false);expect(api.getMeetingAvailability).not.toHaveBeenCalled();
});

it('fails closed on attention_required rather than treating a signed response as availability',async()=>{
 api.getMeetingAvailability.mockResolvedValue({...response(),status:'attention_required',issues:[{requirementId:'mcm',code:'group_unresolved',message:'Staff diagnostics'}]});
 const {result}=renderHook(()=>useMeetingAvailability('apprenticeship','7',data));
 await waitFor(()=>expect(result.current.value?.status).toBe('attention_required'));
 expect(result.current.controls?.ready).toBe(false);
 expect(result.current.data?.recurringOptions).toEqual({coaching:[],progress:[]});
});

it('refreshes the base ownership once on a changed context and never binds old-context slots',async()=>{
 const refreshBase=vi.fn().mockResolvedValue(undefined);
 api.getMeetingAvailability.mockResolvedValue({...response(),contextKey:'new-staff'});
 const {result,rerender}=renderHook(({current})=>useMeetingAvailability('apprenticeship','8',current,false,refreshBase),{initialProps:{current:data}});
 await waitFor(()=>expect(refreshBase).toHaveBeenCalledTimes(1));
 expect(result.current.controls?.ready).toBe(false);
 rerender({current:{...data,contextKey:'new-staff'}});
 await waitFor(()=>expect(result.current.value?.contextKey).toBe('new-staff'));
 expect(api.getMeetingAvailability).toHaveBeenCalledTimes(2);
 expect(result.current.controls?.ready).toBe(true);
});

it('reloads stale assignment context on a pre-Graph 409 without a refetch loop',async()=>{
 const refreshBase=vi.fn().mockResolvedValue(undefined);
 api.getMeetingAvailability.mockRejectedValue(Object.assign(new Error('Schedule changed'),{status:409}));
 const {result}=renderHook(()=>useMeetingAvailability('apprenticeship','9',data,false,refreshBase));
 await waitFor(()=>expect(refreshBase).toHaveBeenCalledTimes(1));
 expect(result.current.controls?.ready).toBe(false);
 expect(api.getMeetingAvailability).toHaveBeenCalledTimes(1);
});
