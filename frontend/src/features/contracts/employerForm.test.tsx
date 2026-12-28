import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe,it,expect,vi,beforeEach } from 'vitest';
import { ContractFormPage } from './ContractPreviewPage';
import { employerFixture } from './__tests__/employerFixture';
import { fieldError } from './employerFields';
import { definitions } from './fields';

beforeEach(()=>{window.history.replaceState(null,'','/contract-preview');window.scrollTo=vi.fn();});
async function open(api=employerFixture()) {
  render(<ContractFormPage live={false} scenario="approved" createApi={()=>api}/>);
  fireEvent.click(screen.getByRole('button',{name:/Send verification code/}));
  fireEvent.change(await screen.findByLabelText('Six-digit verification code'),{target:{value:'123456'}});
  fireEvent.click(screen.getByRole('button',{name:/Verify and open draft/}));
  await screen.findByText('Example Engineering Ltd');return api;
}
const input=(path:string)=>document.getElementById(`field-${path}`) as HTMLInputElement;

describe('employer form usability and protection',()=>{
  it('opens the existing modal directly for each protected identity, with no global link or field selector',async()=>{
    const api=await open();
    expect(screen.queryByRole('button',{name:'Request an identity correction'})).not.toBeInTheDocument();
    const saved=await api.loadDraft();
    for(const path of ['organisation.name','representative.name','representative.email','learner.name','learner.email']) {
      const field=within(document.querySelector(`[data-field="${path}"]`) as HTMLElement);
      const action=field.getByRole('button',{name:/Request correction/});
      fireEvent.click(action);
      const dialog=within(screen.getByRole('dialog'));
      expect(dialog.queryByRole('combobox')).not.toBeInTheDocument();
      const [group,key]=path.split('.');
      expect(dialog.getByText(String(saved.answers[group][key]),{exact:true})).toBeInTheDocument();
      expect(dialog.getByText('Field',{exact:true})).toBeInTheDocument();
      expect(dialog.getByRole('button',{name:'Submit request'})).toBeDisabled();
      fireEvent.change(dialog.getByLabelText('Proposed value'),{target:{value:'Proposed update'}});
      expect(dialog.getByRole('button',{name:'Submit request'})).toBeDisabled();
      fireEvent.change(dialog.getByLabelText('Reason for change'),{target:{value:'The details need review'}});
      expect(dialog.getByRole('button',{name:'Submit request'})).toBeEnabled();
      fireEvent.click(dialog.getByRole('button',{name:'Cancel'}));
    }
    for(const path of ['organisation.address_1','organisation.size','representative.phone','learner.phone'])
      expect(within(document.querySelector(`[data-field="${path}"]`) as HTMLElement).queryByRole('button',{name:/Request correction/})).not.toBeInTheDocument();
  });

  it('shows a field-level pending status after one request and preserves that status after resuming',async()=>{
    const api=employerFixture(),request=vi.spyOn(api,'requestCorrection');
    await open(api);
    const field=()=>within(document.querySelector('[data-field="organisation.name"]') as HTMLElement);
    fireEvent.click(field().getByRole('button',{name:/Request correction/}));
    const dialog=within(screen.getByRole('dialog'));
    expect(dialog.getByText('Organisation name',{exact:true})).toBeInTheDocument();
    fireEvent.change(dialog.getByLabelText('Proposed value'),{target:{value:'Example Holdings Ltd'}});
    fireEvent.change(dialog.getByLabelText('Reason for change'),{target:{value:'Registered name changed'}});
    fireEvent.click(dialog.getByRole('button',{name:'Submit request'}));
    await waitFor(()=>expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(request).toHaveBeenCalledTimes(1);
    expect(request).toHaveBeenCalledWith('organisation.name','Example Holdings Ltd','Registered name changed');
    expect(field().getByRole('status')).toHaveTextContent('Pending review');
    expect(field().queryByRole('button',{name:/Request correction/})).not.toBeInTheDocument();
    expect((await api.loadDraft()).answers.organisation.name).toBe('Example Engineering Ltd');
    await expect(api.requestCorrection('organisation.name','Other Ltd','Duplicate')).rejects.toThrow(/already being reviewed/);
    expect((await api.loadDraft()).corrections).toHaveLength(1);
    fireEvent.click(screen.getByRole('button',{name:/Save & Exit/}));
    await screen.findByText('Resume your saved draft');
    fireEvent.click(screen.getByRole('button',{name:/Send verification code/}));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'),{target:{value:'123456'}});
    fireEvent.click(screen.getByRole('button',{name:/Verify and open draft/}));
    await screen.findByText('Example Engineering Ltd');
    expect(field().getByRole('status')).toHaveTextContent('Pending review');
  });

  it('offers the same field-specific action for protected programme values and module schedule',async()=>{
    await open();
    fireEvent.click(document.querySelector<HTMLInputElement>('#contract-section-confirmation input')!);
    await waitFor(()=>expect(document.querySelector('#contract-section-confirmation input')).toBeChecked());
    fireEvent.click(screen.getByRole('button',{name:/^Continue/}));
    await screen.findByRole('heading',{name:'Apprenticeship Programme & Modules'});
    for(const path of ['programme.title','programme.schedule','programme.planned_start_date','programme.total_cost']) {
      const field=within(document.querySelector(`[data-field="${path}"]`) as HTMLElement);
      fireEvent.click(field.getByRole('button',{name:/Request correction/}));
      expect(within(screen.getByRole('dialog')).queryByRole('combobox')).not.toBeInTheDocument();
      fireEvent.click(within(screen.getByRole('dialog')).getByRole('button',{name:'Cancel'}));
    }
  });

  it('uses the real logo and clean presentation, with protected identities and directly editable ordinary fields',async()=>{
    const api=await open();
    expect(screen.getByRole('img',{name:'Kent Business College'})).toHaveAttribute('src','/assets/kbc-logo.png');
    expect(screen.queryByText(/EMPLOYER AGREEMENT|Draft.*Revision|account is not created|From existing records/)).not.toBeInTheDocument();
    expect(screen.queryByText('Prefilled')).not.toBeInTheDocument();
    for(const path of ['organisation.name','representative.email','learner.name','learner.email'])
      expect(input(path)).toHaveAttribute('aria-readonly','true');
    for(const path of ['organisation.address_1','organisation.size','representative.phone','learner.phone']) expect(input(path)).toBeEnabled();
    expect(input('learner.phone')).toHaveAttribute('type','tel');
    const levy=screen.getByRole('combobox',{name:/Levy status/});
    expect(within(levy).getAllByRole('option').map(option=>option.textContent)).toEqual(['Select levy status','Levy','Non levy']);
    expect(levy).toHaveValue('Non levy');
    expect((await api.loadDraft()).answers.organisation.levy_status).toBe('Non Levy');
    expect(screen.getByRole('navigation',{name:'Contract sections'}).querySelectorAll('li')).toHaveLength(7);
  });

  it('autosaves ordinary proposed edits, submits one consolidated review, and leaves source records untouched',async()=>{
    const api=employerFixture(),batch=vi.spyOn(api,'requestCorrections');
    await open(api);
    fireEvent.change(input('organisation.address_1'),{target:{value:'22 New Example Road'}});
    fireEvent.change(input('organisation.size'),{target:{value:'72'}});
    fireEvent.change(screen.getByLabelText('Why do these details need updating?'),{target:{value:'The office and headcount changed'}});
    await waitFor(()=>expect(document.querySelector('.contract-save-status')).toHaveTextContent('All changes saved'),{timeout:2500});
    let saved=await api.loadDraft();
    expect(saved.answers.organisation.address_1).toBe('10 Sample Road');
    expect(saved.progress?.correctionDrafts['organisation.address_1'].proposed).toBe('22 New Example Road');
    fireEvent.click(screen.getByRole('button',{name:'Send changes for review'}));
    await screen.findByText('Your changes have been sent for review. Your existing records are unchanged.');
    expect(batch).toHaveBeenCalledTimes(1);
    saved=await api.loadDraft();
    expect(saved.corrections).toHaveLength(2);
    expect(saved.corrections.every(row=>row.status==='pending')).toBe(true);
    expect(saved.answers.organisation.size).toBe(48);
    expect(saved.fields['organisation.address_1'].value).toBe('10 Sample Road');
    expect(input('organisation.address_1')).toHaveValue('22 New Example Road');
    expect(input('organisation.address_1')).toBeDisabled();
  });

  it('shows inline validation and focuses the first invalid field on Continue',async()=>{
    await open();
    fireEvent.change(input('organisation.size'),{target:{value:'0'}});
    fireEvent.click(screen.getByRole('button',{name:/^Continue/}));
    expect(input('organisation.size')).toHaveAttribute('aria-invalid','true');
    await waitFor(()=>expect(input('organisation.size')).toHaveFocus());
    expect(document.getElementById('error-organisation.size')).toHaveTextContent('whole number greater than zero');
    expect(screen.getByRole('heading',{name:/Parties|Agreement/i,level:2})).toBeInTheDocument();
  });

  it('saves missing organisation values directly without a correction or a master-record update',async()=>{
    const api=await open(employerFixture({missingOrganisation:true})),batch=vi.spyOn(api,'requestCorrections');
    fireEvent.change(input('organisation.size'),{target:{value:'24'}});
    fireEvent.change(screen.getByRole('combobox',{name:/Levy status/}),{target:{value:'Levy'}});
    await waitFor(()=>expect(document.querySelector('.contract-save-status')).toHaveTextContent('All changes saved'),{timeout:2500});
    const saved=await api.loadDraft();
    expect(saved.answers.organisation.size).toBe(24);expect(saved.answers.organisation.levy_status).toBe('Levy');
    expect(saved.fields['organisation.size']).toBeUndefined();expect(saved.corrections).toHaveLength(0);
    expect(batch).not.toHaveBeenCalled();
  });

  it('permits clearing an optional source phone through the existing review workflow',async()=>{
    const api=await open();
    fireEvent.change(input('representative.phone'),{target:{value:''}});
    fireEvent.change(screen.getByLabelText('Why do these details need updating?'),{target:{value:'The old line is no longer used'}});
    fireEvent.click(screen.getByRole('button',{name:'Send changes for review'}));
    await screen.findByText('Your changes have been sent for review. Your existing records are unchanged.');
    const saved=await api.loadDraft();
    expect(saved.corrections[0].proposed).toBe('');expect(saved.answers.representative.phone).toBe('020 7000 0200');
  });

  it('saves unfinished proposed edits on exit and restores them after verification without submitting or changing identity',async()=>{
    const api=await open(),batch=vi.spyOn(api,'requestCorrections');
    fireEvent.change(input('organisation.address_1'),{target:{value:'Unfinished proposed office'}});
    fireEvent.click(screen.getByRole('button',{name:/Save & Exit/}));
    await screen.findByText('Resume your saved draft');
    fireEvent.click(screen.getByRole('button',{name:/Send verification code/}));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'),{target:{value:'123456'}});
    fireEvent.click(screen.getByRole('button',{name:/Verify and open draft/}));
    await screen.findByText('Example Engineering Ltd');
    expect(input('organisation.address_1')).toHaveValue('Unfinished proposed office');
    expect((await api.loadDraft()).answers.organisation.address_1).toBe('10 Sample Road');
    expect(batch).not.toHaveBeenCalled();
  });

  it('preserves all seven sections and their required choices through review, without signing or provisioning',async()=>{
    const api=await open();
    const titles:string[]=[];
    for(let step=0;step<6;step++) {
      const draft=await api.loadDraft(),layout=draft.legal.formLayout!,section=layout[step];
      titles.push(section.title);
      for(const details of document.querySelectorAll<HTMLDetailsElement>('.contract-terms-part')) details.open=true;
      for(const field of section.fields.filter(item=>item.visible && item.required && item.kind==='bool')) {
        const selector=`[data-field="${field.path}"] input`;
        let element=document.querySelector<HTMLInputElement>(selector);
        if(field.path.startsWith('declarations.terms_part_')) element=document.querySelector<HTMLInputElement>(`[data-terms-part="${field.path.split('_')[2]}"] input`);
        if(!element && field.path.startsWith('declarations.terms_part_')) {
          const number=Number(field.path.match(/part_(\d)/)?.[1]);
          element=document.querySelectorAll<HTMLInputElement>('.contract-part-acceptance input')[number-1];
        }
        if(element && !element.checked && !element.disabled && element.type==='checkbox') {
          fireEvent.click(element);
          await waitFor(()=>expect(document.querySelector('.contract-save-status')).toHaveTextContent('All changes saved'),{timeout:2500});
        }
      }
      const confirmation=document.querySelector<HTMLInputElement>('#contract-section-confirmation input');
      if(confirmation && !confirmation.checked) {
        fireEvent.click(confirmation);
        await waitFor(()=>expect(confirmation).toBeChecked());
      }
      fireEvent.click(screen.getByRole('button',{name:/^Continue/}));
      await waitFor(()=>expect(document.querySelector('.contract-section-heading h2')?.textContent).not.toBe(section.title));
    }
    expect(screen.getByRole('heading',{name:'Review & Sign'})).toBeInTheDocument();
    expect(titles).toHaveLength(6);
    expect(screen.getByRole('button',{name:/Sign and submit/})).toBeDisabled();
  });
});

describe('employer input validation',()=>{
  it.each([['organisation.size',0],['organisation.size',1.5],['organisation.company_registration_number','123'],
    ['line_manager.email','invalid'],['learner.phone','123'],['organisation.levy_status','anything']])('rejects %s=%s',(path,value)=>{
    const field=definitions.find(item=>`${item.section}.${item.key}`===path)!;
    expect(fieldError(field,value)).toBeTruthy();
  });
  it('allows the optional registration number and valid phone and employee values',()=>{
    for(const [path,value] of [['organisation.company_registration_number',''],['organisation.company_registration_number','SC123456'],
      ['learner.phone','+44 7700 900123'],['organisation.size',12]] as const)
      expect(fieldError(definitions.find(field=>`${field.section}.${field.key}`===path)!,value)).toBeUndefined();
  });
});
