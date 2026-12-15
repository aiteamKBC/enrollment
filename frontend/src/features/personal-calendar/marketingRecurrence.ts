import type {RecurringOption, Requirement} from './types';
import {parseDate} from './dates';

export function weekdayReference(key:string) {
  const match=/^weekday:([0-6]):(\d{4}-\d{2}-\d{2})$/.exec(key);
  return match?{weekday:Number(match[1]),date:match[2]}:undefined;
}

/** Display prediction only; the server validates the reference and all slots. */
export function proposedMonthlyDate(item:Requirement,key:string) {
  const reference=weekdayReference(key);
  if(reference) {
    if(reference.date.slice(0,7)===item.month)return item.dates.includes(reference.date)?reference.date:'';
    return item.dates.find(day=>(parseDate(day).getUTCDay()+6)%7===reference.weekday)??'';
  }
  const legacy=item.month?`${item.month}-${key.padStart(2,'0')}`:'';
  return item.dates.includes(legacy)?legacy:'';
}

export function recurringChoice(choices:RecurringOption[],key='') {
  const exact=choices.find(choice=>choice.key===key);
  if(exact)return exact;
  const saved=weekdayReference(key);
  // A saved weekday keeps its original anchor. Once that month is protected or
  // past, display its first occurrence in the new reference month without
  // rewriting the saved key or any individual appointment override.
  return saved?choices.find(choice=>choice.weekday===saved.weekday&&
    choice.referenceDate?.slice(0,7)!==saved.date.slice(0,7)):undefined;
}
