import { storedPdfAction } from '@/features/compliance-documents/persistOriginalPdf';
import {MEETING_SCHEDULE_CHANGED} from '@/features/personal-calendar/api';
import { DocumentSignatureTarget } from '@/features/pending-signatures/DocumentSignatureTarget';
import { LearnerDocumentRevisions } from '@/features/compliance-documents/LearnerDocumentRevisions';
import { useCallback, useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { WorkspaceShell } from '@/components/feature/WorkspaceShell';
import { roleNavMap } from '@/mocks/navigation';
import { useMyLearner } from '@/hooks/useMyLearner';
import { useToast } from "@/hooks/useToast.helpers";
import { invalidateLearnerDetailCache } from '@/api/learnerDetail';
import { formatHoursMinutes } from '@/lib/format';
import {
  fetchAgreement,
  signAgreement,
  fmtAgreementDate,
  type AgreementResponse,
} from '@/api/apprenticeshipAgreement';
import {
  buildApprenticeshipAgreementPdf,
  renderAgreementPdf,
  agreementFilename,
} from '@/lib/apprenticeshipAgreementPdf';
import {
  fetchIlrDocument,
  signIlrDocument,
  type IlrResponse,
} from '@/api/ilrDocument';
import { buildIlrPdf, renderIlrPdf, ilrFilename } from '@/lib/ilrDocumentPdf';
import {
  fetchTrainingPlanDocument,
  signTrainingPlanDocument,
  type TrainingPlanResponse,
} from '@/api/trainingPlanDocument';
import {
  buildTrainingPlanPdf,
  renderTrainingPlanPdf,
  trainingPlanFilename,
} from '@/lib/trainingPlanPdf';
import {
  fetchWrittenAgreement,
  signWrittenAgreement,
  type WrittenAgreementResponse,
} from '@/api/writtenAgreement';
import {
  buildWrittenAgreementPdf,
  renderWrittenAgreementPdf,
  writtenAgreementFilename,
} from '@/lib/writtenAgreementPdf';
import { DocumentCard, Field, FieldGroup } from './DocumentCard';
import { RowsSkeleton } from '@/components/feature/Skeletons';
import { SuitabilityRplIssuedCard } from '@/features/compliance-documents/SuitabilityRplIssuedCard';
import { Building2, CalendarDays, ClipboardList, FileSignature, FileText, Flag, GraduationCap, Layers3, Phone, UserRound } from 'lucide-react';
import styles from './compliance.module.css';
import { currentDocument } from './currentDocument';
import { signRevision, type RevisionDetail } from '@/features/compliance-documents/revisionApi';
import { DocumentPreview } from '@/features/compliance-documents/DocumentPreview';
import { previewPdf } from '@/features/compliance-documents/previewPdf';
import { PENDING_SIGNATURES_CHANGED } from '@/features/pending-signatures/events';
import type { PreviewResponse } from '@/features/compliance-documents/types';
import { fetchBulkSignManifest, confirmAndSignAll, type BulkDocument, type BulkSignManifest } from '@/features/compliance-documents/bulkSignApi';
import { BulkSignPanel } from './BulkSignPanel';
import { fetchReviewForm } from '@/api/reviewForm';

// ============================================================================
// Compliance documents — the learner's statutory paperwork.
//
// Four documents, each with its own table, signatories and lifecycle:
//   * Apprenticeship Agreement — learner + EMPLOYER.
//   * Individual Learner Record — learner + PROVIDER. The employer has no part
//     in an ILR and never sees it.
//   * Training Plan — learner + employer + provider.
//   * Written Agreement — learner + employer + provider.
//
// All are issued by the provider, and each renders its PDF on demand from the
// record so the file always carries the signatures actually on file.
// ============================================================================

const learnerNav = roleNavMap.learner;

export default function LearnerCompliancePage() {
  const signatureTarget = new URLSearchParams(useLocation().search).get('signature');
  const { kind, id } = useMyLearner();
  const isCommercial = kind === 'commercial';
  const toast = useToast();

  const [agreementData, setAgreementData] = useState<AgreementResponse | null>(null);
  const [ilrData, setIlrData] = useState<IlrResponse | null>(null);
  const [planData, setPlanData] = useState<TrainingPlanResponse | null>(null);
  const [writtenData, setWrittenData] = useState<WrittenAgreementResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [warnings, setWarnings] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [current, setCurrent] = useState<Partial<Record<'agreement' | 'ilr' | 'plan' | 'written', RevisionDetail>>>({});
  const [currentPreview, setCurrentPreview] = useState<PreviewResponse | null>(null);
  const [bulk, setBulk] = useState<BulkSignManifest | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    setWarnings([]);
    if (isCommercial) {
      setLoading(false);
      return;
    }
    try {
      const [agreement, ilr, plan, written] = await Promise.allSettled([
        fetchAgreement(id),
        fetchIlrDocument(id),
        fetchTrainingPlanDocument(id),
        fetchWrittenAgreement(id),
      ]);
      const results = [agreement, ilr, plan, written];
      const labels = ['Apprenticeship Agreement', 'Individual Learner Record', 'Training Plan', 'Written Agreement'];
      const failures = results.flatMap((result, index) => result.status === 'rejected'
        ? [`${labels[index]}: ${result.reason instanceof Error ? result.reason.message : 'Could not load this document.'}`] : []);
      setWarnings(failures);
      const allFailed = results.every(result => result.status === 'rejected');
      const a = agreement.status === 'fulfilled' ? await currentDocument(id, 'apprenticeship-agreement', agreement.value.agreement)
        .catch(() => ({ document: agreement.value.agreement, revision: null })) : null;
      const i = ilr.status === 'fulfilled' ? await currentDocument(id, 'ilr', ilr.value.document)
        .catch(() => ({ document: ilr.value.document, revision: null })) : null;
      const p = plan.status === 'fulfilled' ? await currentDocument(id, 'training-plan', plan.value.document)
        .catch(() => ({ document: plan.value.document, revision: null })) : null;
      const w = written.status === 'fulfilled' ? await currentDocument(id, 'written-agreement', written.value.document)
        .catch(() => ({ document: written.value.document, revision: null })) : null;
      setCurrent({ agreement: a?.revision || undefined, ilr: i?.revision || undefined,
        plan: p?.revision || undefined, written: w?.revision || undefined });
      setAgreementData(agreement.status === 'fulfilled' ? { ...agreement.value, agreement: a?.document ?? null } : null);
      setIlrData(ilr.status === 'fulfilled' ? { ...ilr.value, document: i?.document ?? null } : null);
      setPlanData(plan.status === 'fulfilled' ? { ...plan.value, document: p?.document ?? null } : null);
      setWrittenData(written.status === 'fulfilled' ? { ...written.value, document: w?.document ?? null } : null);
      let manifest: BulkSignManifest | null = null;
      try { manifest = await fetchBulkSignManifest(id); } catch { /* Individual documents remain available. */ }
      setBulk(manifest);
      if (allFailed && !manifest?.documents.length) throw new Error('Could not load your compliance documents. Try again.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load your compliance documents.');
    } finally {
      setLoading(false);
    }
  }, [id, isCommercial]);

  useEffect(() => {
    void load();
    const refresh = () => { void load(); };
    window.addEventListener(PENDING_SIGNATURES_CHANGED, refresh);
    window.addEventListener(MEETING_SCHEDULE_CHANGED,refresh);
    return () => {window.removeEventListener(PENDING_SIGNATURES_CHANGED, refresh);window.removeEventListener(MEETING_SCHEDULE_CHANGED,refresh);};
  }, [load, signatureTarget]);

  const currentPdf = (kind: keyof typeof current, filename?: string) => {
    const detail = current[kind];
    if (!detail) return false;
    if (!filename) setCurrentPreview(detail.preview);
    else void previewPdf(detail.preview).then(blob => {
      const url = URL.createObjectURL(blob), link = document.createElement('a');
      link.href = url; link.download = filename; link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    }).catch(err => toast.error('Could not download', err.message));
    return true;
  };

  // ---- Apprenticeship Agreement ----
  const agreement = agreementData?.agreement ?? null;
  const agreementName = agreementData?.particulars.apprenticeName || '';
  const agreementPdf = () => {
    if (!agreementData) return null;
    return agreement
      ? renderAgreementPdf(agreement)
      : buildApprenticeshipAgreementPdf(agreementData.particulars);
  };
  const agreementShown = agreement ? agreement.particulars : agreementData?.particulars;

  // ---- Individual Learner Record ----
  const ilr = ilrData?.document ?? null;
  const ilrPdf = () => {
    if (!ilrData) return null;
    return ilr ? renderIlrPdf(ilr) : buildIlrPdf(ilrData.learnerDetails, ilrData.answers);
  };
  const ilrShown = ilr ? ilr.learnerDetails : ilrData?.learnerDetails;

  // ---- Training Plan ----
  const plan = planData?.document ?? null;
  const planPdf = () => {
    if (!planData) return null;
    return plan
      ? renderTrainingPlanPdf(plan)
      : buildTrainingPlanPdf(
          planData.programme,
          planData.employment,
          planData.learningPlan,
          planData.otjh,
          planData.epa,
          planData.contacts,
        );
  };
  const planShown = plan ? plan.programme : planData?.programme;
  const planRows = plan ? plan.learningPlan : planData?.learningPlan ?? [];

  // ---- Written Agreement ----
  const written = writtenData?.document ?? null;
  const writtenPdf = () => {
    if (!writtenData) return null;
    return written
      ? renderWrittenAgreementPdf(written)
      : buildWrittenAgreementPdf(
          writtenData.particulars,
          writtenData.delivery,
          writtenData.epa,
          writtenData.costs,
          writtenData.contacts,
        );
  };
  const writtenShown = written ? written.particulars : writtenData?.particulars;

  const openPdf = (doc: ReturnType<typeof agreementPdf>) => {
    if (doc) window.open(doc.output('bloburl'), '_blank', 'noopener');
  };

  const bulkDocumentAction = (item: BulkDocument, download: boolean) => {
    if (item.key.startsWith('review-')) {
      if (!item.eventKey) { toast.error('Review unavailable', 'Refresh the document list before opening this review.'); return; }
      if (download) {
        void Promise.all([
          fetchReviewForm(kind, id, item.eventKey),
          import('@/pages/learner/onboarding/reviews/reviewDocument'),
          import('@/pages/learner/onboarding/reviews/questions'),
        ]).then(([data, { downloadReviewPdf }, { REVIEW_QUESTION_LABELS }]) => downloadReviewPdf(data, REVIEW_QUESTION_LABELS))
          .catch(err => toast.error('Could not download review', err instanceof Error ? err.message : 'Try again.'));
      } else {
        window.open(`/learner/onboarding/reviews/${encodeURIComponent(item.eventKey)}`, '_blank', 'noopener');
      }
    } else if (item.key === 'apprenticeship-agreement') {
      const filename = download ? agreementFilename(agreementName) : undefined;
      if (!currentPdf('agreement', filename) && !storedPdfAction(agreement, filename)) {
        if (download) agreementPdf()?.save(filename); else openPdf(agreementPdf());
      }
    } else if (item.key === 'training-plan') {
      const filename = download ? trainingPlanFilename(planData?.learner.name || '') : undefined;
      if (!currentPdf('plan', filename) && !storedPdfAction(plan, filename)) {
        if (download) planPdf()?.save(filename); else openPdf(planPdf());
      }
    } else {
      const filename = download ? writtenAgreementFilename(writtenData?.learner.name || '') : undefined;
      if (!currentPdf('written', filename) && !storedPdfAction(written, filename)) {
        if (download) writtenPdf()?.save(filename); else openPdf(writtenPdf());
      }
    }
  };

  const bulkSign = async () => {
    if (!bulk?.manifest || busy) return;
    setBusy(true);
    try {
      const result = await confirmAndSignAll(id, bulk.manifest);
      toast.success('Documents signed', `${result.count} current document${result.count === 1 ? '' : 's'} signed.`);
      invalidateLearnerDetailCache('apprenticeship', id);
      await load();
    } catch (err) {
      toast.error('Could not sign documents', err instanceof Error ? err.message : 'Refresh and try again.');
      try { setBulk(await fetchBulkSignManifest(id)); } catch { setBulk(null); }
    } finally { setBusy(false); }
  };

  if (isCommercial) {
    return (
      <WorkspaceShell
        role="learner"
        roleLabel={learnerNav.label}
        navItems={learnerNav.items}
        workspaceLabel={learnerNav.workspaceLabel}
        pageTitle="Compliance documents"
        pageSubtitle="Not required for commercial delivery"
        userName="Learner"
        userRole="Learner"
      >
        <main className=" page-container min-w-0 w-full space-y-3 p-3 md:space-y-4 md:p-6">
          <div className="mx-auto max-w-2xl rounded-2xl border border-primary-200 bg-primary-50/40 p-8 text-center">
            <i className="ri-information-line text-3xl text-primary-600" />
            <h2 className="mt-3 text-lg font-heading font-semibold text-foreground-900">No compliance documents are required</h2>
            <p className="mt-2 text-[13px] leading-relaxed text-foreground-600">Commercial learners follow a delivery-only programme and do not complete apprenticeship compliance documents.</p>
          </div>
        </main>
      </WorkspaceShell>
    );
  }

  const sign = async (
    kind: 'agreement' | 'ilr' | 'plan' | 'written',
    mark: string,
    name: string,
    otherParty: string,
  ) => {
    if (!mark) {
      toast.error('Signature required', 'Enter your name to sign.');
      return;
    }
    setBusy(true);
    try {
      if (current[kind]) await signRevision(id, current[kind]!.revision.id, kind === 'agreement' || kind === 'plan' ? 'apprentice' : 'learner', name, mark);
      else if (kind === 'agreement') await signAgreement(id, 'apprentice', name, mark);
      else if (kind === 'plan') await signTrainingPlanDocument(id, 'apprentice', name, mark);
      else if (kind === 'written') await signWrittenAgreement(id, 'learner', name, mark);
      else await signIlrDocument(id, 'learner', name, mark);
      toast.success('Signed', `Your ${otherParty} still needs to sign this document.`);
      invalidateLearnerDetailCache('apprenticeship', id);
      await load();
    } catch (err) {
      toast.error('Could not sign', err instanceof Error ? err.message : 'Please try again.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <WorkspaceShell
      role="learner"
      roleLabel={learnerNav.label}
      navItems={learnerNav.items}
      workspaceLabel={learnerNav.workspaceLabel}
      pageTitle="Compliance documents"
      pageSubtitle="Your statutory apprenticeship paperwork"
    >
      <div className={`page-container min-w-0 w-full space-y-3 p-3 md:space-y-4 md:p-6 ${styles.page}`}>
        {loading ? (
          <RowsSkeleton rows={5} className="py-2" />
        ) : error ? (
          <div className="rounded-xl border border-foreground-200/60 bg-background-50 p-6 text-center">
            <p className="text-[13px] text-red-600">{error}</p>
            <button
              onClick={() => void load()}
              className="mt-3 rounded-lg border border-foreground-200 px-3 py-1.5 text-[12px] font-medium text-foreground-600 hover:border-primary-300 hover:bg-primary-50/60 hover:text-primary-700 cursor-pointer"
            >
              Try again
            </button>
          </div>
        ) : (
          <>
            {warnings.length > 0 && <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
              <strong>Some documents need attention</strong>
              <ul className="mt-1 list-disc pl-5">{warnings.map(message => <li key={message}>{message}</li>)}</ul>
            </div>}
            <BulkSignPanel data={bulk} busy={busy} onView={item => bulkDocumentAction(item, false)}
              onDownload={item => bulkDocumentAction(item, true)} onConfirm={bulkSign} />
            <DocumentSignatureTarget documentKey="apprenticeship-agreement" sourceId={agreement?.id}>
            <DocumentCard
              title="Apprenticeship Agreement"
              icon={FileText}
              revisions={agreement && <LearnerDocumentRevisions learnerId={String(id)} documentKey="apprenticeship-agreement" sourceId={agreement.id} />}
              blurb="The agreement between you and your employer. It sets out your apprenticeship standard, the dates it runs, and your planned off-the-job training hours."
              signedBy="You and your employer"
              issued={Boolean(agreement)}
              fullySigned={Boolean(agreement?.fullySigned)}
              canSign={!current.agreement || current.agreement.revision.signatureMethod === 'sign-again'}
              currentVersion={current.agreement?.revision.number}
              learner={agreement?.signatures.apprentice}
              other={agreement?.signatures.employer}
              otherLabel="Employer"
              signatoryName={agreementName}
              busy={busy}
              fmtDate={fmtAgreementDate}
              onPreview={() => { if (!currentPdf('agreement') && !storedPdfAction(agreement)) openPdf(agreementPdf()); }}
              onDownload={() => { if (!currentPdf('agreement', agreementFilename(agreementName)) && !storedPdfAction(agreement, agreementFilename(agreementName))) agreementPdf()?.save(agreementFilename(agreementName)); }}
              onSign={(mark) => void sign('agreement', mark, agreementName, 'employer')}
              fields={
                agreementShown && (
                  <>
                    <FieldGroup title="Key details" icon={Layers3}>
                      <Field label="Apprentice" value={agreementShown.apprenticeName} />
                      <Field label="Start date" value={fmtAgreementDate(agreementShown.startDate)} />
                    <Field
                      label="Planned off-the-job training"
                      value={agreementShown.plannedOtjHours != null ? formatHoursMinutes(agreementShown.plannedOtjHours) : ''}
                      hint={
                        agreementData?.meta.moduleCount
                          ? `from ${agreementData.meta.moduleCount} module${agreementData.meta.moduleCount === 1 ? '' : 's'} on your learning plan`
                          : undefined
                      }
                    />
                    </FieldGroup>
                    <FieldGroup title="Employer" icon={Building2}>
                      <Field label="Employer" value={agreementShown.employerName} />
                      <Field label="End date" value={fmtAgreementDate(agreementShown.endDate)} />
                    </FieldGroup>
                    <FieldGroup title="Apprenticeship details" icon={GraduationCap}>
                      <Field label="Apprenticeship standard" value={agreementShown.standard} />
                      <Field label="Duration of practical period" value={agreementShown.durationWeeks != null ? `${agreementShown.durationWeeks} weeks` : ''} />
                    </FieldGroup>
                  </>
                )
              }
            />
            </DocumentSignatureTarget>

            <DocumentSignatureTarget documentKey="ilr" sourceId={ilr?.id}>
            <DocumentCard
              title="Individual Learner Record"
              icon={UserRound}
              revisions={ilr && <LearnerDocumentRevisions learnerId={String(id)} documentKey="ilr" sourceId={ilr.id} />}
              blurb="Your enrolment record: your details, eligibility and the information you gave during onboarding. Your training provider confirms they have seen your identity and eligibility evidence."
              signedBy="You and your training provider"
              issued={Boolean(ilr)}
              fullySigned={Boolean(ilr?.fullySigned)}
              canSign={!current.ilr || current.ilr.revision.signatureMethod === 'sign-again'}
              currentVersion={current.ilr?.revision.number}
              learner={ilr?.signatures.learner}
              other={ilr?.signatures.provider}
              otherLabel="Provider"
              signatoryName={ilrData?.learner.name}
              busy={busy}
              fmtDate={fmtAgreementDate}
              onPreview={() => { if (!currentPdf('ilr') && !storedPdfAction(ilr)) openPdf(ilrPdf()); }}
              onDownload={() => { if (!currentPdf('ilr', ilrFilename(ilrData?.learner.name || '')) && !storedPdfAction(ilr, ilrFilename(ilrData?.learner.name || ''))) ilrPdf()?.save(ilrFilename(ilrData?.learner.name || '')); }}
              onSign={(mark) => void sign('ilr', mark, ilrData?.learner.name || '', 'training provider')}
              fields={
                ilrShown && (
                  <>
                    <FieldGroup title="Learner details" icon={UserRound}>
                    <Field
                      label="Name"
                      value={[ilrShown.givenNames, ilrShown.familyName].filter(Boolean).join(' ')}
                    />
                    <Field label="National insurance number" value={ilrShown.nationalInsuranceNumber ?? ''} />
                    </FieldGroup>
                    <FieldGroup title="Personal details" icon={CalendarDays}>
                    <Field label="Date of birth" value={fmtAgreementDate(ilrShown.dateOfBirth)} />
                    <Field label="Sex" value={ilrShown.sex ?? ''} />
                    </FieldGroup>
                    <FieldGroup title="Contact details" icon={Phone}>
                    <Field label="ULN" value={ilrShown.uln ?? ''} />
                    <Field label="Telephone" value={ilrShown.telephone ?? ''} />
                    </FieldGroup>
                  </>
                )
              }
            />
            </DocumentSignatureTarget>

            <DocumentSignatureTarget documentKey="training-plan" sourceId={plan?.id}>
            <DocumentCard
              title="Training Plan"
              icon={ClipboardList}
              revisions={plan && <LearnerDocumentRevisions learnerId={String(id)} documentKey="training-plan" sourceId={plan.id} />}
              blurb="How you, your employer and your training provider will each support your apprenticeship, together with the learning plan and off-the-job hours that deliver it."
              signedBy="You, your employer and your training provider"
              issued={Boolean(plan)}
              fullySigned={Boolean(plan?.fullySigned)}
              canSign={!current.plan || current.plan.revision.signatureMethod === 'sign-again'}
              currentVersion={current.plan?.revision.number}
              learner={plan?.signatures.apprentice}
              other={plan?.signatures.employer}
              otherLabel="Employer"
              third={plan?.signatures.provider}
              thirdLabel="Provider"
              signatoryName={planData?.learner.name}
              busy={busy}
              fmtDate={fmtAgreementDate}
              onPreview={() => { if (!currentPdf('plan') && !storedPdfAction(plan)) openPdf(planPdf()); }}
              onDownload={() => { if (!currentPdf('plan', trainingPlanFilename(planData?.learner.name || '')) && !storedPdfAction(plan, trainingPlanFilename(planData?.learner.name || ''))) planPdf()?.save(trainingPlanFilename(planData?.learner.name || '')); }}
              onSign={(mark) => void sign('plan', mark, planData?.learner.name || '', 'employer and provider')}
              fields={
                planShown && (
                  <>
                    <FieldGroup title="Programme details" icon={GraduationCap}>
                    <Field label="Programme" value={planShown.programme ?? ''} />
                    <Field
                      label="Duration of practical period"
                      value={planShown.durationWeeks != null ? `${planShown.durationWeeks} weeks` : ''}
                    />
                    </FieldGroup>
                    <FieldGroup title="Plan schedule" icon={CalendarDays}>
                    <Field label="Start date" value={fmtAgreementDate(planShown.startDate)} />
                    <Field
                      label="ILR planned hours"
                      value={planShown.ilrPlannedHours != null ? `${planShown.ilrPlannedHours} hours` : ''}
                    />
                    </FieldGroup>
                    <FieldGroup title="Completion" icon={Flag}>
                    <Field label="End date" value={fmtAgreementDate(planShown.endDate)} />
                    <Field
                      label="Learning plan"
                      value={planRows.length ? `${planRows.length} activities` : ''}
                    />
                    </FieldGroup>
                  </>
                )
              }
            />
            </DocumentSignatureTarget>

            <DocumentSignatureTarget documentKey="written-agreement" sourceId={written?.id}>
            <DocumentCard
              title="Written Agreement"
              icon={FileSignature}
              revisions={written && <LearnerDocumentRevisions learnerId={String(id)} documentKey="written-agreement" sourceId={written.id} />}
              blurb="The agreement between your employer and your training provider: what will be delivered, the end-point assessment arrangements, and the costs against the funding band."
              signedBy="You, your employer and your training provider"
              issued={Boolean(written)}
              fullySigned={Boolean(written?.fullySigned)}
              canSign={!current.written || current.written.revision.signatureMethod === 'sign-again'}
              currentVersion={current.written?.revision.number}
              learner={written?.signatures.learner}
              other={written?.signatures.employer}
              otherLabel="Employer"
              third={written?.signatures.provider}
              thirdLabel="Provider"
              signatoryName={writtenData?.learner.name}
              busy={busy}
              fmtDate={fmtAgreementDate}
              onPreview={() => { if (!currentPdf('written') && !storedPdfAction(written)) openPdf(writtenPdf()); }}
              onDownload={() => { if (!currentPdf('written', writtenAgreementFilename(writtenData?.learner.name || '')) && !storedPdfAction(written, writtenAgreementFilename(writtenData?.learner.name || ''))) writtenPdf()?.save(writtenAgreementFilename(writtenData?.learner.name || '')); }}
              onSign={(mark) => void sign('written', mark, writtenData?.learner.name || '', 'employer and provider')}
              fields={
                writtenShown && (
                  <>
                    <FieldGroup title="Key details" icon={Layers3}>
                    <Field label="Apprentice" value={writtenShown.apprenticeName ?? ''} />
                    <Field label="Apprenticeship title" value={writtenShown.apprenticeshipTitle ?? ''} />
                    </FieldGroup>
                    <FieldGroup title="Provider details" icon={Building2}>
                    <Field label="Main provider" value={writtenShown.mainProvider ?? ''} />
                    </FieldGroup>
                    <FieldGroup title="Plan schedule" icon={CalendarDays}>
                    <Field label="Start date" value={fmtAgreementDate(writtenShown.startDate)} />
                    <Field label="Planned end date" value={fmtAgreementDate(writtenShown.plannedEndDate)} />
                    <Field
                      label="Planned off-the-job training"
                      value={
                        (written ?? writtenData)?.delivery?.totalOtjHours != null
                          ? formatHoursMinutes((written ?? writtenData)!.delivery.totalOtjHours!)
                          : ''
                      }
                      hint={
                        writtenData?.meta.activityCount
                          ? `across ${writtenData.meta.activityCount} delivery activities`
                          : undefined
                      }
                    />
                    </FieldGroup>
                  </>
                )
              }
            />
            </DocumentSignatureTarget>
            {written && <LearnerDocumentRevisions learnerId={String(id)} documentKey="written-agreement" sourceId={written.id} />}
            <SuitabilityRplIssuedCard kind={kind} learnerId={String(id)} signatoryName={agreementName || writtenData?.learner.name || ''} />
          </>
        )}
      </div>
      {currentPreview && <DocumentPreview value={currentPreview} onClose={() => setCurrentPreview(null)} />}
    </WorkspaceShell>
  );
}
