import {useCallback,useEffect,useRef,useState} from 'react';
import {getMeetingAvailability} from './api';
import type {CalendarData,MeetingAvailability} from './types';
import {activeReservation} from './reservationState';

/** One learner interaction only. No timer, polling or persistent storage. */
export function useMeetingAvailability(kind:string,id:string,data?:CalendarData,disabled=false,onContextChanged?:()=>Promise<void>){
 const [value,setValue]=useState<MeetingAvailability>();const [error,setError]=useState('');const [loading,setLoading]=useState(false);
 const current=useRef(value);const pending=useRef<Promise<MeetingAvailability>|undefined>(undefined);const sequence=useRef(0);
 const context=data?.contextKey;const enabled=data?.status==='ready'&&data.supportPeriod?.status!=='unavailable'&&!data.supportPeriod?.noMeetingsRequired&&data.availabilityMode==='on_demand'&&!activeReservation(data.reservation)&&!disabled;
 const refresh=useCallback(async(retry=false)=>{
  if(!enabled)return undefined;
  if(pending.current)return pending.current;
  const cached=current.current;
  if(!retry&&cached?.contextKey===context&&Date.parse(cached.expiresAt)>Date.now())return cached;
  const generation=sequence.current;setLoading(true);setError('');
  const operation=getMeetingAvailability(kind,id,context!,retry).then(result=>{
   if(generation!==sequence.current)throw new Error('The meeting schedule changed. Refresh availability.');
   if(result.contextKey!==context){
    // The response was built from current assignments. Refresh the base
    // calendar once; never bind its slots to an older ownership fingerprint.
    current.current=undefined;setValue(undefined);
    void onContextChanged?.();
    throw new Error('The staff assignments or schedule changed. Reload the schedule.');
   }
   current.current=result;setValue(result);return result;
  }).catch(reason=>{if(generation===sequence.current){
    if(reason?.status===409)void onContextChanged?.();
    setError(reason instanceof Error?reason.message:'Could not check staff availability.');
    const keep=current.current?.contextKey===context&&Date.parse(current.current.expiresAt)>Date.now()&&reason?.status!==409;
    if(!keep){current.current=undefined;setValue(undefined);}
   }throw reason;})
   .finally(()=>{if(generation===sequence.current){pending.current=undefined;setLoading(false);}});
  pending.current=operation;return operation;
 },[enabled,context,kind,id,onContextChanged]);
 useEffect(()=>{
  ++sequence.current;current.current=undefined;pending.current=undefined;setValue(undefined);setError('');setLoading(false);
  if(enabled)void refresh().catch(()=>{});
  return()=>{++sequence.current;pending.current=undefined;};
 },[refresh,enabled]);
 const interact=useCallback(()=>{if(enabled)void refresh().catch(()=>{});},[enabled,refresh]);
 const accept=useCallback((result:MeetingAvailability|undefined)=>{
  if(result?.contextKey===context&&Date.parse(result.expiresAt)>Date.now()){
   current.current=result;setValue(result);setError('');
  }
 },[context]);
 const matching=!!value&&value.contextKey===context;
 const fresh=matching&&Date.parse(value.expiresAt)>Date.now();
 const ready=fresh&&value.status==='ready';
 return {enabled,value:matching?value:undefined,loading,error,refresh,interact,accept,
  data:enabled&&data?{...data,recurringOptions:matching?value.recurringOptions:{coaching:[],progress:[]},appointmentOptions:matching?value.appointmentOptions:undefined,availabilityCheckedAt:fresh?value.checkedAt:undefined}:data,
  controls:enabled?{loading,error,ready,usable:fresh,issues:value?.issues??[],retry:()=>{void refresh(true).catch(()=>{});},interact}:undefined};
}
