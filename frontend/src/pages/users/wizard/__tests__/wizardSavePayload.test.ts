import { afterEach, expect, it, vi } from 'vitest';
import { saveExtendedIlr } from '@/api/extendedIlr';
import { changedWizardSections, changedWizardAnswerFields, samePersistedWizardDraft } from '../persistedDraft';
import type { WizardDraft } from '../../types';

afterEach(() => vi.unstubAllGlobals());

it('ignores a retired prior postcode when comparing wizard answers', () => {
  const historical = { ilrDetails: { postcodePriorToEnrolment: 'CT1 1AA', niNumber: 'AB123456C' } } as WizardDraft;
  const current = { ilrDetails: { niNumber: 'AB123456C' } } as WizardDraft;
  expect(samePersistedWizardDraft(historical, current)).toBe(true);
  expect(changedWizardSections(current, historical)).toEqual({});
});

it('sends only changed ILR answer keys, including an explicit clear', () => {
  const previous = { ilrDetails: { employmentStatus: 'In paid employment', pronouns: 'she/her',
    jobTitle: 'Analyst' }, personalDetails: { title: 'Ms', phone: '07123456789' },
    custom: { ilrExtra: 'Old', other: 'Keep' } };
  const current = { ilrDetails: { ...previous.ilrDetails, pronouns: 'they/them', jobTitle: '' },
    personalDetails: { ...previous.personalDetails, title: 'Dr' },
    custom: { ...previous.custom, ilrExtra: 'New' } };
  expect(changedWizardAnswerFields(current, previous)).toEqual({
    ilrDetails: { pronouns: 'they/them', jobTitle: '' },
    personalDetails: { title: 'Dr' }, custom: { ilrExtra: 'New' },
  });
});

it('sends only changed sections while retaining explicit clearing and unchanged academic records', () => {
  const previous = { completedContentSteps: {}, cvJob: { experienceText: 'Old' },
    skillsRadar: { assessments: { K1: { level: 'rarely' } }, programmeKsbIds: ['K1'] },
    plr: { records: [{ id: 'local', recordType: 'Manual' }, { id: 'external', recordType: 'Imported' }] } };
  const changed = changedWizardSections({ ...previous, completedContentSteps: { introduction: true },
    cvJob: { experienceText: '' }, skillsRadar: { assessments: previous.skillsRadar.assessments, catalogueToken: 'fresh' },
    plr: { records: [previous.plr.records[0]] } }, previous);
  expect(changed).toEqual({ completedContentSteps: { introduction: true }, cvJob: { experienceText: '' } });
});

it('omits the unchanged Extended ILR document while retaining changed wizard answers in the HTTP payload', async () => {
  const transport = vi.fn().mockResolvedValue(new Response(JSON.stringify({
    answers: { retained: true }, draft: { policies: { acknowledged: { policy: true } } },
    meta: { updatedAt: 'synthetic' },
  }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
  vi.stubGlobal('fetch', transport);
  const saved = await saveExtendedIlr('apprenticeship', 'synthetic-payload', undefined,
    { policies: { acknowledged: { policy: true } } });
  const payload = JSON.parse(transport.mock.calls[0][1].body);
  expect(payload).not.toHaveProperty('answers');
  expect(payload.draft.policies.acknowledged).toEqual({ policy: true });
  expect(saved.answers).toEqual({ retained: true });
});

it('serializes explicit merge semantics for a content-only Next without academic payloads', async () => {
  const transport = vi.fn().mockResolvedValue(new Response(JSON.stringify({
    draft: { completedContentSteps: { introduction: true } }, meta: { updatedAt: 'synthetic' },
  }), { headers: { 'Content-Type': 'application/json' } }));
  vi.stubGlobal('fetch', transport);
  await saveExtendedIlr('apprenticeship', 'synthetic-next', undefined,
    { completedContentSteps: { introduction: true }, programmeChangeRevision: 3 }, { mergeDraft: true });
  const payload = JSON.parse(transport.mock.calls[0][1].body);
  expect(payload).toEqual({ mergeDraft: true, draft: {
    completedContentSteps: { introduction: true }, programmeChangeRevision: 3,
  } });
});
