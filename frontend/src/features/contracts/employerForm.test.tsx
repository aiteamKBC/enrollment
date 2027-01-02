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
  await screen.findByDisplayValue('Example Engineering Ltd');return api;
}
const input=(path:string)=>document.getElementById(`field-${path}`) as HTMLInputElement;

describe('employer form usability and protection',()=>{
  it('uses the real logo and clean presentation, with protected identities and directly editable ordinary fields',async()=>{
    const api=await open();
    expect(screen.getByRole('img',{name:'Kent Business College'})).toHaveAttribute('src','/assets/kbc-logo.png');
    expect(screen.queryByText(/EMPLOYER AGREEMENT|Draft.*Revision|account is not created|From existing records/)).not.toBeInTheDocument();
    expect(screen.queryByText('Prefilled')).not.toBeInTheDocument();
    for(const path of ['learner.name','learner.email','learner.phone'])
      expect(input(path)).toHaveAttribute('aria-readonly','true');
    for(const path of ['organisation.name','organisation.address_1','organisation.size','representative.email','representative.phone']) expect(input(path)).toBeEnabled();
    const levy=screen.getByRole('combobox',{name:/Levy status/});
    expect(within(levy).getAllByRole('option').map(option=>option.textContent)).toEqual(['Select levy status','Levy','Non levy']);
    expect(levy).toHaveValue('Non levy');
    expect((await api.loadDraft()).answers.organisation.levy_status).toBe('Non Levy');
    expect(screen.getByRole('navigation',{name:'Contract sections'}).querySelectorAll('li')).toHaveLength(7);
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

  it('requires a UK-format organisation postcode before continuing', async () => {
    await open();
    const postcode = input('organisation.postcode');
    const continueButton = screen.getByRole('button', { name: /^Continue/ });
    const error = () => document.getElementById('error-organisation.postcode');

    fireEvent.change(postcode, { target: { value: '10001' } });
    expect(error()).toHaveTextContent('Enter a valid UK postcode.');
    expect(postcode).toHaveAttribute('aria-invalid', 'true');
    fireEvent.click(continueButton);
    await waitFor(() => expect(postcode).toHaveFocus());

    fireEvent.change(postcode, { target: { value: '' } });
    fireEvent.click(continueButton);
    expect(error()).toHaveTextContent('Please complete this field.');

    fireEvent.change(postcode, { target: { value: 'sw1a1aa' } });
    expect(error()).not.toBeInTheDocument();
    const confirmation = document.querySelector<HTMLInputElement>('#contract-section-confirmation input')!;
    fireEvent.click(confirmation);
    await waitFor(() => expect(confirmation).toBeChecked());
    fireEvent.click(continueButton);
    await waitFor(() => expect(postcode).not.toBeInTheDocument());
  });

  it('saves missing organisation values in the draft',async()=>{
    const api=await open(employerFixture({missingOrganisation:true}));
    fireEvent.change(input('organisation.size'),{target:{value:'24'}});
    fireEvent.change(screen.getByRole('combobox',{name:/Levy status/}),{target:{value:'Levy'}});
    fireEvent.click(document.querySelector<HTMLInputElement>('#contract-section-confirmation input')!);
    fireEvent.click(screen.getByRole('button',{name:/^Continue/}));
    await screen.findByRole('heading', { name: 'Apprenticeship Programme & Modules' });
    const saved=await api.loadDraft();
    expect(saved.answers.organisation.size).toBe(24);expect(saved.answers.organisation.levy_status).toBe('Levy');
    expect(saved.fields['organisation.size']).toBeUndefined();
  });

  it('saves organisation edits on exit and restores them after verification',async()=>{
    const api=await open();
    fireEvent.change(input('organisation.address_1'),{target:{value:'Unfinished proposed office'}});
    fireEvent.click(screen.getByRole('button',{name:/Save & Exit/}));
    await screen.findByText('Resume your saved draft');
    fireEvent.click(screen.getByRole('button',{name:/Send verification code/}));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'),{target:{value:'123456'}});
    fireEvent.click(screen.getByRole('button',{name:/Verify and open draft/}));
    await screen.findByDisplayValue('Example Engineering Ltd');
    expect(input('organisation.address_1')).toHaveValue('Unfinished proposed office');
    expect((await api.loadDraft()).answers.organisation.address_1).toBe('Unfinished proposed office');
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
    expect(screen.queryByRole('button',{name:'Sign & Submit Agreement'})).not.toBeInTheDocument();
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
