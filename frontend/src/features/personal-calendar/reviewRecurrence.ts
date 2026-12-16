import type {Preference,Requirement} from './types';
import {parseDate} from './dates';

export function reviewPattern(key='') {
 const match=/^week:([12]):([0-6])$/.exec(key);
 return match?{week:Number(match[1]),weekday:Number(match[2])}:undefined;
}
export function reviewDate(item:Requirement,key:string) {
 const pattern=reviewPattern(key);
 return item.dates.find(date=>(parseDate(date).getUTCDay()+6)%7===(pattern?.weekday??Number(key))&&
  (!pattern||(Number(date.slice(-2))<=7?1:2)===pattern.week))??'';
}
export function availableAppointmentTimes(item:Requirement,options:Record<string,string[]>,others:Record<string,Preference>) {
 const minutesAt=(value:string)=>Number(value.slice(0,2))*60+Number(value.slice(3,5));
 return Object.fromEntries(Object.entries(options).map(([date,times])=>[date,times.filter(time=>
  !Object.entries(others).some(([key,other])=>key!==item.id&&other.date===date&&other.time&&
   !['superseded','cancelled','needs_rescheduling'].includes(other.status??'')&&
   minutesAt(time)<minutesAt(other.time)+(other.start&&other.end?(Date.parse(other.end)-Date.parse(other.start))/60000:item.minutes)&&
   minutesAt(other.time)<minutesAt(time)+item.minutes))]).filter(([,times])=>times.length)) as Record<string,string[]>;
}
