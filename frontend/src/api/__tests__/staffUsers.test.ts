import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { fetchCaseOwners, fetchCoachOptions, fetchStaffUsers, createStaffUser, updateStaffUser } from '../staffUsers';
import { accountAction } from '../platformAdmin';
import { notifyStaffDirectoryChanged, staffDirectoryVersion } from '../staffDirectoryEvents';
import { clearAllCachedResources, createCachedResource } from '../cachedRequest';

beforeEach(() => clearAllCachedResources());
afterEach(() => { clearAllCachedResources(); vi.unstubAllGlobals(); });

it('shares one compact assignment response while keeping the full staff resource separate', async () => {
  const rows = [
    { id: '1', name: 'Case owner', email: 'owner@example.invalid', access: 'super-admin', accesses: ['super-admin'] },
    { id: '2', name: 'Coach', email: 'coach@example.invalid', access: 'coach', accesses: ['coach'] },
  ];
  const fetcher = vi.fn(async (url: string) => new Response(JSON.stringify(
    url.includes('staff-assignment-options')
      ? { caseOwners: ['Case owner'], coaches: [{ name: 'Coach', email: 'coach@example.invalid' }] }
      : { count: rows.length, results: rows },
  ), { status: 200 }));
  vi.stubGlobal('fetch', fetcher);
  const [all, owners, coaches] = await Promise.all([fetchStaffUsers(), fetchCaseOwners(), fetchCoachOptions()]);
  expect(all).toHaveLength(2);
  expect(owners).toEqual(['Case owner']);
  expect(coaches).toEqual([{ name: 'Coach', email: 'coach@example.invalid' }]);
  expect(fetcher).toHaveBeenCalledTimes(2);
  await fetchStaffUsers();
  await fetchCaseOwners();
  expect(fetcher).toHaveBeenCalledTimes(2);
  notifyStaffDirectoryChanged();
  await Promise.all([fetchStaffUsers(), fetchCaseOwners(), fetchCoachOptions()]);
  expect(fetcher).toHaveBeenCalledTimes(4);
});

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

it('reads compact coach options from the protected assignment endpoint', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ caseOwners: [], coaches: [
    { name: 'Primary Coach', email: 'primary@example.test' },
    { name: 'Primary Tutor', email: 'tutor@example.test' },
    { name: 'Additional Tutor', email: 'additional@example.test' },
    { name: 'Additional Coach', email: 'extra.coach@example.test' },
  ] }), {
    status: 200, headers: { 'Content-Type': 'application/json' },
  })));

  await expect(fetchCoachOptions()).resolves.toEqual([
    { name: 'Primary Coach', email: 'primary@example.test' },
    { name: 'Primary Tutor', email: 'tutor@example.test' },
    { name: 'Additional Tutor', email: 'additional@example.test' },
    { name: 'Additional Coach', email: 'extra.coach@example.test' },
  ]);
});

it('reads compact case-owner choices from the protected assignment endpoint', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ caseOwners: [
    'Super Admin', 'Additional Admin', 'Primary Admin',
  ], coaches: [] }), {
    status: 200, headers: { 'Content-Type': 'application/json' },
  })));
  await expect(fetchCaseOwners()).resolves.toEqual(['Super Admin', 'Additional Admin', 'Primary Admin']);
});
