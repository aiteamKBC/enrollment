import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { clearAllCachedResources, setCachedResourceScope } from '../cachedRequest';
import { fetchContractOnboarding, contractInvitationAction, peekContractOnboarding } from '../contractOnboarding';
const transport=vi.hoisted(()=>vi.fn());
vi.mock('@/features/contracts/httpClient',()=>({contractRequest:transport}));
beforeEach(()=>{clearAllCachedResources();transport.mockReset();});
afterEach(() => { setCachedResourceScope(''); vi.useRealTimers(); });
describe('fresh shared contract status reads',()=>{
  it('joins simultaneous context/step reads, but never reuses a completed status',async()=>{
    let finish!: (value: object)=>void;
    transport.mockReturnValueOnce(new Promise(resolve=>{finish=resolve;}));
    const context=fetchContractOnboarding('fictional-41'),step=fetchContractOnboarding('fictional-41');
    expect(transport).toHaveBeenCalledTimes(1);
    finish({required:true,complete:false});await Promise.all([context,step]);
    transport.mockResolvedValue({required:true,complete:true});
    expect((await fetchContractOnboarding('fictional-41')).complete).toBe(true);
    expect(transport).toHaveBeenCalledTimes(2);
  });
  it('keeps learner identities separate and honours existing auth cache clearing',async()=>{
    transport.mockImplementation(()=>new Promise(()=>undefined));
    fetchContractOnboarding('fictional-41');fetchContractOnboarding('fictional-42');
    expect(transport).toHaveBeenCalledTimes(2);
    clearAllCachedResources();fetchContractOnboarding('fictional-41');
    expect(transport).toHaveBeenCalledTimes(3);
  });
  it('invalidates older pending reads on explicit actions without adding a refetch or caching a secret link',async()=>{
    transport.mockResolvedValue({required:true,complete:false,shareLink:'fictional-secret'});
    expect(await contractInvitationAction('fictional-41','copy')).toHaveProperty('shareLink', 'fictional-secret');
    expect(peekContractOnboarding('fictional-41')).toBeUndefined();
    expect(transport).toHaveBeenCalledTimes(1);
    expect(transport).toHaveBeenLastCalledWith('/learner/apprenticeship/fictional-41/invitation/',
      {method:'POST',body:JSON.stringify({action:'copy'})});
    transport.mockResolvedValue({required:true,complete:false});
    expect(await fetchContractOnboarding('fictional-41')).not.toHaveProperty('shareLink');
    expect(transport).toHaveBeenCalledTimes(2);
  });

  it('retains a bounded display summary per learner and session with no secure link', async () => {
    vi.useFakeTimers();
    setCachedResourceScope('account-one');
    transport.mockResolvedValue({ complete: true, shareLink: 'fictional-secret' });
    await fetchContractOnboarding('fictional-41');
    expect(peekContractOnboarding('fictional-41')).toEqual({ complete: true });
    expect(peekContractOnboarding('fictional-42')).toBeUndefined();
    vi.advanceTimersByTime(5 * 60_000);
    expect(peekContractOnboarding('fictional-41')).toBeUndefined();
    await fetchContractOnboarding('fictional-41');
    setCachedResourceScope('account-two');
    expect(peekContractOnboarding('fictional-41')).toBeUndefined();
  });

  it('delivers the authoritative write result to readers waiting when an invitation is resent', async () => {
    let finishRead!: (status: object) => void;
    let finishWrite!: (status: object) => void;
    transport.mockReturnValueOnce(new Promise(resolve => { finishRead = resolve; }))
      .mockReturnValueOnce(new Promise(resolve => { finishWrite = resolve; }));
    const beforeWrite = fetchContractOnboarding('fictional-41');
    const write = contractInvitationAction('fictional-41', 'resend');
    const duringWrite = fetchContractOnboarding('fictional-41');
    finishRead({ invitationId: 'old-invitation' });
    await Promise.resolve();
    finishWrite({ invitationId: 'new-invitation', shareLink: 'fictional-secret' });
    expect(await beforeWrite).toEqual({ invitationId: 'new-invitation' });
    expect(await duringWrite).toEqual({ invitationId: 'new-invitation' });
    expect(await write).toHaveProperty('shareLink', 'fictional-secret');
    expect(peekContractOnboarding('fictional-41')).toBeUndefined();
    expect(transport).toHaveBeenCalledTimes(2);
  });

  it('clears status around a failed invitation action and refreshes waiting readers', async () => {
    transport.mockResolvedValueOnce({ canInvite: true });
    await fetchContractOnboarding('fictional-41');
    const failure = new Error('Fictional transport failure');
    transport.mockRejectedValueOnce(failure).mockResolvedValueOnce({ canInvite: false });
    const write = contractInvitationAction('fictional-41', 'send');
    expect(peekContractOnboarding('fictional-41')).toBeUndefined();
    const duringWrite = fetchContractOnboarding('fictional-41');
    await expect(write).rejects.toBe(failure);
    expect(await duringWrite).toEqual({ canInvite: false });
    expect(peekContractOnboarding('fictional-41')).toEqual({ canInvite: false });
    expect(transport).toHaveBeenCalledTimes(3);
  });

  it('ignores a previous session’s delayed invitation response without evicting the new session', async () => {
    setCachedResourceScope('account-one');
    let finish!: (status: object) => void;
    transport.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
    const oldWrite = contractInvitationAction('fictional-41', 'copy');
    setCachedResourceScope('account-two');
    transport.mockResolvedValue({ invitationId: 'current-invitation' });
    await fetchContractOnboarding('fictional-41');
    finish({ invitationId: 'old-invitation', shareLink: 'fictional-secret' });
    await expect(oldWrite).rejects.toThrow('The contract session changed');
    expect(peekContractOnboarding('fictional-41')).toEqual({ invitationId: 'current-invitation' });
  });
});
