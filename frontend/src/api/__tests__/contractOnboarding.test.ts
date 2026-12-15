import { beforeEach, describe, expect, it, vi } from 'vitest';
import { clearAllCachedResources } from '../cachedRequest';
import { fetchContractOnboarding, contractInvitationAction } from '../contractOnboarding';
const transport=vi.hoisted(()=>vi.fn());
vi.mock('@/features/contracts/httpClient',()=>({contractRequest:transport}));
beforeEach(()=>{clearAllCachedResources();transport.mockReset();});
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
    await contractInvitationAction('fictional-41','copy');
    expect(transport).toHaveBeenCalledTimes(1);
    expect(transport).toHaveBeenLastCalledWith('/learner/apprenticeship/fictional-41/invitation/',
      {method:'POST',body:JSON.stringify({action:'copy'})});
    transport.mockResolvedValue({required:true,complete:false});
    expect(await fetchContractOnboarding('fictional-41')).not.toHaveProperty('shareLink');
    expect(transport).toHaveBeenCalledTimes(2);
  });
});
