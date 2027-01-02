import {StrictMode} from 'react';
import {act,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {beforeEach,afterEach,describe,it,expect,vi} from 'vitest';
import {ContractFormPage} from './ContractPreviewPage';
import {employerFixture} from './__tests__/employerFixture';
import type {ContractDraft} from './types';
import {ContractAccessError} from './types';
import {explainSigningBlocker} from './signingReadiness';

const signatureInk=vi.hoisted(()=>({empty:true,end:()=>{}}));
vi.mock('signature_pad',()=>({default:class {
  addEventListener(_name:string,callback:()=>void){signatureInk.end=callback;}
  removeEventListener(){} on(){} off(){} clear(){signatureInk.empty=true;}
  isEmpty(){return signatureInk.empty;} toData(){return [];} fromData(){}
  toDataURL(){return 'data:image/png;base64,fictional-mark';}
}}));
beforeEach(()=>{window.history.replaceState(null,'','/contract-invitation/preview-invitation#t=preview-token');window.scrollTo=vi.fn();signatureInk.empty=true;
  vi.spyOn(HTMLCanvasElement.prototype,'getContext').mockReturnValue({scale:vi.fn()} as unknown as CanvasRenderingContext2D);
});
afterEach(()=>{vi.unstubAllGlobals();vi.restoreAllMocks();});

function readyApi(){
  const api=employerFixture(),draft=(api as unknown as {draft:ContractDraft}).draft;
  for(const section of draft.legal.formLayout!)for(const field of section.fields)
    if(field.required && field.kind==='bool' && field.path!=='functional_skills.opt_in'){
      const [group,key]=field.path.split('.');(draft.answers[group] ||= {})[key]=true;
    }
  draft.answers.declarations.terms_version=draft.legal.version;
  draft.sectionConfirmations={agreement:true,programme:true};
  draft.progress={lastSection:6,maxReached:6};draft.outstanding=[];
  const document={issueId:'synthetic-issue',sha256:'a'.repeat(64),issuedAt:'2026-12-15T10:00:00Z',termsVersion:draft.legal.version!};
  const prepareForSigning=vi.fn(async(_revision:number)=>{
    draft.document=document;draft.status='awaiting_employer_signature';return structuredClone(draft);
  });
  const openIssuedPdf=vi.fn(async()=>({...document,url:'blob:synthetic-pdf'}));
  const reviewIssuedPdf=vi.fn(async()=>({reviewed:true}));
  const signIssuedPdf=vi.fn().mockResolvedValue({status:'awaiting_provider_signature'});
  return {api:Object.assign(api,{prepareForSigning,openIssuedPdf,reviewIssuedPdf,signIssuedPdf}),draft,document};
}
async function open(api:ReturnType<typeof readyApi>['api']){
  render(<StrictMode><ContractFormPage live scenario="" createApi={()=>api}/></StrictMode>);
  await screen.findByRole('heading',{name:'Review & Sign'});
}

describe('verified representative automatic issuance',()=>{
  it('retries a failed signed-document read without signing again and uses one artifact for preview and opening',async()=>{
    const {api,draft,document}=readyApi();
    draft.document=document;draft.status='awaiting_provider_signature';
    draft.signedDocument={issueId:document.issueId,sha256:'b'.repeat(64),termsVersion:document.termsVersion,kind:'employer_signed_pdf'};
    const read=vi.fn().mockRejectedValueOnce(new Error('Synthetic document read failed.'))
      .mockResolvedValueOnce({...draft.signedDocument,url:'blob:synthetic-signed'});
    Object.assign(api,{openSignedPdf:read});
    vi.stubGlobal('URL',{...URL,revokeObjectURL:vi.fn()});
    await open(api);
    await screen.findByText('Synthetic document read failed.');
    expect(screen.getByText('Open signed PDF',{exact:true})).not.toHaveAttribute('href');
    fireEvent.click(screen.getByRole('button',{name:'Refresh document'}));
    await screen.findByTitle('Signed Contract of Service PDF');
    expect(screen.getByRole('link',{name:/^Open signed PDF$/})).toHaveAttribute('href','blob:synthetic-signed');
    expect(screen.getByTitle('Signed Contract of Service PDF')).toHaveAttribute('src','blob:synthetic-signed');
    expect(read).toHaveBeenCalledTimes(2);expect(api.signIssuedPdf).not.toHaveBeenCalled();
  });
  it('allows capture immediately and preserves the mark and declarations through exact PDF review',async()=>{
    const {api,document}=readyApi();
    await open(api);
    const review=await screen.findByRole('button',{name:'Review issued PDF'});
    await waitFor(()=>expect(review).toBeEnabled());
    expect(screen.getByRole('heading',{name:'Your signature'})).toBeInTheDocument();
    const canvas=screen.getByLabelText('Draw your signature');
    expect(canvas).toHaveAttribute('aria-disabled','false');
    expect(screen.getByLabelText('Upload signature image')).toBeEnabled();
    expect(screen.getByRole('button',{name:'Clear'})).toBeEnabled();
    expect(screen.getByRole('button',{name:'Redraw'})).toBeEnabled();
    expect(screen.getByRole('button',{name:'Sign & Submit Agreement'})).toBeDisabled();
    expect(screen.queryByText('Review the issued PDF and confirm that you have read it.')).not.toBeInTheDocument();
    expect(screen.getByText('Draw or upload your signature.')).toBeInTheDocument();
    act(()=>{signatureInk.empty=false;signatureInk.end();});
    await waitFor(()=>expect(screen.queryByText('Draw or upload your signature.')).not.toBeInTheDocument());
    fireEvent.click(screen.getByLabelText('I accept the Terms and Conditions in the issued PDF.'));
    fireEvent.click(screen.getByLabelText('I confirm that I am authorised to sign for the employer.'));
    expect(screen.getByRole('button',{name:'Sign & Submit Agreement'})).toBeEnabled();
    expect(screen.queryByRole('button',{name:'Continue to signature'})).not.toBeInTheDocument();
    fireEvent.click(review);
    await screen.findByTitle('Exact issued Contract of Service PDF');
    expect(api.prepareForSigning).toHaveBeenCalledTimes(1);
    expect(api.openIssuedPdf).toHaveBeenCalledTimes(1);
    expect(api.reviewIssuedPdf).not.toHaveBeenCalled();expect(api.signIssuedPdf).not.toHaveBeenCalled();
    expect(screen.getByLabelText('Draw your signature')).toBe(canvas);
    expect(screen.getByLabelText('I accept the Terms and Conditions in the issued PDF.')).toBeChecked();
    expect(screen.getByLabelText('I confirm that I am authorised to sign for the employer.')).toBeChecked();
    fireEvent.click(screen.getByLabelText('I have reviewed this exact issued PDF.'));
    await waitFor(()=>expect(screen.getByRole('button',{name:'Sign & Submit Agreement'})).toBeEnabled());
    expect(api.reviewIssuedPdf).toHaveBeenCalledWith(document.issueId,document.sha256);
    expect(screen.getByLabelText('Draw your signature')).toBe(canvas);
    fireEvent.click(screen.getByRole('button',{name:'Clear'}));
    expect(screen.getByRole('button',{name:'Sign & Submit Agreement'})).toBeDisabled();
    expect(screen.getByText('Draw or upload your signature.')).toBeInTheDocument();
    expect(api.signIssuedPdf).not.toHaveBeenCalled();
  });

  it('submits acceptance of the exact issue without opening or recording review of the PDF',async()=>{
    const {api,draft,document}=readyApi();
    draft.document=document;draft.status='awaiting_employer_signature';
    await open(api);
    await waitFor(()=>expect(screen.getByLabelText('Upload signature image')).toBeEnabled());
    act(()=>{signatureInk.empty=false;signatureInk.end();});
    fireEvent.click(screen.getByLabelText('I accept the Terms and Conditions in the issued PDF.'));
    expect(screen.getByRole('button',{name:'Sign & Submit Agreement'})).toBeDisabled();
    fireEvent.click(screen.getByLabelText('I confirm that I am authorised to sign for the employer.'));
    const button=screen.getByRole('button',{name:'Sign & Submit Agreement'});
    expect(button).toBeEnabled();
    fireEvent.click(button);
    await waitFor(()=>expect(api.signIssuedPdf).toHaveBeenCalledTimes(1));
    expect(api.signIssuedPdf).toHaveBeenCalledWith(expect.objectContaining({issueId:document.issueId,
      sha256:document.sha256,termsVersion:document.termsVersion,acceptedTerms:true,authorityDeclared:true}));
    expect(api.openIssuedPdf).not.toHaveBeenCalled();expect(api.reviewIssuedPdf).not.toHaveBeenCalled();
    expect(api.prepareForSigning).not.toHaveBeenCalled();
  });

  it('uses the existing issued contract and invitation without reissuing or restarting the sections',async()=>{
    const {api,draft,document}=readyApi();
    draft.document=document;draft.status='awaiting_employer_signature';draft.revision=55;
    const save=vi.spyOn(api,'saveDraft');
    await open(api);
    await screen.findByRole('heading',{name:'Your signature'});
    expect(screen.getByLabelText('Upload signature image')).toBeEnabled();
    expect(api.prepareForSigning).not.toHaveBeenCalled();expect(save).not.toHaveBeenCalled();
    expect(api.openIssuedPdf).not.toHaveBeenCalled();expect(api.reviewIssuedPdf).not.toHaveBeenCalled();
    expect(api.signIssuedPdf).not.toHaveBeenCalled();
    expect(screen.queryByText('Employer representative signature',{exact:true})).not.toBeInTheDocument();
    expect(screen.queryByRole('button',{name:'Continue to signature'})).not.toBeInTheDocument();
  });

  it('revises an unsigned PDF only when returning to review after edits', async () => {
    const { api, draft, document } = readyApi();
    draft.document = document;
    draft.status = 'awaiting_employer_signature';
    await open(api);
    fireEvent.click(screen.getByRole('button', { name: 'Agreement & Parties' }));
    await screen.findByRole('heading', { name: 'Agreement & Parties' });
    fireEvent.change(documentField('organisation.address_1'), { target: { value: '22 Example Road' } });
    fireEvent.change(documentField('organisation.city'), { target: { value: 'Canterbury' } });
    expect(draft.answers.organisation.city).toBe('London');
    expect(draft.document).toEqual(document);
    expect(screen.getByRole('button', { name: 'Review & Sign' })).toBeDisabled();
    fireEvent.click(screen.getByRole('checkbox', { name: /confirm the displayed/i }));
    fireEvent.click(screen.getByRole('button', { name: /^Continue/ }));
    await waitFor(() => expect(draft.answers.organisation.city).toBe('Canterbury'));
    expect(api.prepareForSigning).not.toHaveBeenCalled();
    expect(draft.document).toBeUndefined();
    expect(draft.sectionConfirmations.agreement).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Review & Sign' }));
    await screen.findByRole('heading', { name: 'Your signature' });
    expect(api.prepareForSigning).toHaveBeenCalledTimes(1);
  });

  it('shows genuine persisted requirements and does not attempt issuance until they are complete',async()=>{
    const {api,draft}=readyApi();draft.outstanding=['existing_line_manager_change_requires_review'];
    await open(api);
    expect(screen.getByText('The enrolment team must review the proposed Line Manager change.')).toBeInTheDocument();
    expect(api.prepareForSigning).not.toHaveBeenCalled();
    expect(screen.queryByText(/complete legal template must be approved/)).not.toBeInTheDocument();
  });

  it('shows backend-only blockers without a refetch or retry loop',async()=>{
    const {api}=readyApi();const error=new ContractAccessError('revision_conflict','Outstanding requirements');
    error.blockers=['verified_part_acceptance_missing'];api.prepareForSigning.mockRejectedValue(error);
    await open(api);
    await screen.findByText('Read and accept all five Terms and Conditions parts.');
    await waitFor(()=>expect(screen.getByRole('button',{name:'Try preparing PDF again'})).toBeEnabled());
    expect(api.prepareForSigning).toHaveBeenCalledTimes(1);
    expect(screen.queryByText('verified_part_acceptance_missing')).not.toBeInTheDocument();
  });

  it('supports an explicit safe retry after a lost response without automatic writes',async()=>{
    const {api}=readyApi();api.prepareForSigning.mockRejectedValueOnce(new Error('Connection interrupted. Please try again.'));
    await open(api);fireEvent.click(await screen.findByRole('button',{name:'Try preparing PDF again'}));
    await screen.findByRole('button',{name:'Review issued PDF'});
    expect(api.prepareForSigning).toHaveBeenCalledTimes(2);expect(api.signIssuedPdf).not.toHaveBeenCalled();
  });

  it('rejects a returned PDF bound to a different issue even if its hash matches',async()=>{
    const {api,document}=readyApi();vi.stubGlobal('URL',{...URL,revokeObjectURL:vi.fn()});
    api.openIssuedPdf.mockResolvedValue({...document,issueId:'different-issue',url:'blob:wrong'});
    await open(api);fireEvent.click(await screen.findByRole('button',{name:'Review issued PDF'}));
    await screen.findByText('The issued PDF changed. Reopen your invitation.');
    expect(screen.queryByTitle('Exact issued Contract of Service PDF')).not.toBeInTheDocument();
    expect(api.reviewIssuedPdf).not.toHaveBeenCalled();
  });

  it('explains standard missing fields and section confirmations without internal codes',()=>{
    expect(explainSigningBlocker('organisation.size_missing')).toMatch(/Number of employees/);
    expect(explainSigningBlocker('agreement_section_confirmation')).toMatch(/party and agreement/);
    expect(explainSigningBlocker('unknown_internal_code')).not.toMatch(/unknown_internal_code/);
  });
});

function documentField(path: string) {
  return document.getElementById(`field-${path}`) as HTMLInputElement;
}
