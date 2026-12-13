import { afterEach, expect, it, vi } from 'vitest';
import { fetchCaseOwners, fetchCoachOptions, createStaffUser, updateStaffUser } from '../staffUsers';
import { accountAction } from '../platformAdmin';
import { staffDirectoryVersion } from '../staffDirectoryEvents';
import { createCachedResource } from '../cachedRequest';

afterEach(() => vi.unstubAllGlobals());

it('invalidates staff options only after successful create, role/name updates and account suspension', async () => {
  const start=staffDirectoryVersion();
  const cache=createCachedResource('programme-assignment-staff',async()=>[]);
  cache.prime('coach',[]);cache.prime('tutor',[]);
  vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify({id:'staff-id'}),{status:200,headers:{'Content-Type':'application/json'}})));
  await createStaffUser({username:'New Admin',email:'new@example.test',position:'Admin'});
  expect(staffDirectoryVersion()).toBe(start+1);
  expect(cache.peek('coach')).toBeUndefined();expect(cache.peek('tutor')).toBeUndefined();
  await updateStaffUser('staff-id',{username:'Renamed Tutor',access:'tutor'});
  expect(staffDirectoryVersion()).toBe(start+2);
  await accountAction(42,'suspend');expect(staffDirectoryVersion()).toBe(start+3);
  vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify({error:'Permission denied'}),{status:403,headers:{'Content-Type':'application/json'}})));
  await expect(updateStaffUser('staff-id',{access:'coach'})).rejects.toThrow('Permission denied');
  expect(staffDirectoryVersion()).toBe(start+3);
});

it('offers only staff with Coach or Tutor access and both contact fields', async () => {
  const rows = [
    { id: '1', name: 'Case Owner Only', email: 'owner@example.test', position: 'Caseowner', access: 'enrolment', accesses: ['enrolment'] },
    { id: '2', name: 'Primary Coach', email: 'primary@example.test', position: 'Admin', access: 'coach', accesses: ['coach'] },
    { id: '3', name: 'Primary Tutor', email: 'tutor@example.test', position: 'Tutor', access: 'tutor' },
    { id: '4', name: 'Additional Tutor', email: 'additional@example.test', position: 'Admin', access: 'enrolment', accesses: ['enrolment', 'tutor'] },
    { id: '5', name: 'Additional Coach', email: 'extra.coach@example.test', position: 'Admin', access: 'enrolment', accesses: ['enrolment', 'coach'] },
    { id: '6', name: 'Tutor Title Only', email: 'title@example.test', position: 'Tutor', access: 'curriculum', accesses: ['curriculum'] },
    { id: '7', name: 'Admin Only', email: 'admin@example.test', position: 'Admin', access: 'super-admin', accesses: ['super-admin'] },
    { id: '8', name: 'Tutor Without Email', email: '', position: 'Tutor', access: 'tutor', accesses: ['tutor'] },
  ];
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ count: rows.length, results: rows }), {
    status: 200, headers: { 'Content-Type': 'application/json' },
  })));

  await expect(fetchCoachOptions()).resolves.toEqual([
    { name: 'Primary Coach', email: 'primary@example.test' },
    { name: 'Primary Tutor', email: 'tutor@example.test' },
    { name: 'Additional Tutor', email: 'additional@example.test' },
    { name: 'Additional Coach', email: 'extra.coach@example.test' },
  ]);
});

it('offers only Super Admins as case owners independently of job title', async () => {
  const rows = [
    { name: 'Enrolment Owner', position: 'Enrolment', access: 'enrolment' },
    { name: 'Shared Owner', position: 'Tutor', access: 'coach', accesses: ['coach', 'enrolment'] },
    { name: 'Super Admin', position: 'Admin', access: 'super-admin', accesses: ['super-admin'] },
    { name: 'Additional Admin', position: 'Tutor', access: 'tutor', accesses: ['super-admin'] },
    { name: 'Primary Admin', position: 'Caseowner', access: 'super-admin' },
    { name: 'Coach Only', position: 'Admin', access: 'coach', accesses: ['coach'] },
    { name: 'No Access', position: 'Caseowner', access: '', accesses: [] },
    { name: '', position: 'Admin', access: 'enrolment' },
  ];
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ count: rows.length, results: rows }), {
    status: 200, headers: { 'Content-Type': 'application/json' },
  })));
  await expect(fetchCaseOwners()).resolves.toEqual(['Super Admin', 'Additional Admin', 'Primary Admin']);
});
