"""Read-only ILR Admin source view. No profile, episode or revision is created here."""
from __future__ import annotations

from datetime import date

from django.utils import timezone

from enrolment_api.models import WizardIlrLearnerDetails, WizardPlr
from learner_api.models import EnrolmentUser
from programme_suitability.catalog_models import CatalogProgramme
from programme_suitability.enrolment_catalogue import programme_for
from programme_suitability.phase4b_identity_models import IlrProviderIdentity
from programme_suitability.phase4b_models import IlrProviderReportingConfig
from programme_suitability.models import Assessment, SuitabilityRplReport

from .catalogue import release
from .learner_repository import LearnerIlrError, _confirmed_placement
from .template_repository import select_effective_version
from .template_rules import publication_snapshot
from .phase4b_service import _table_exists
from .lars import aim_status


def _source_date(value: date | str | None) -> str | None:
    """Keep historical text dates visible without assuming a DateField value."""
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        return value.strip() or None
    return None


def _preview_date(year: str, proposed_start: date | str | None) -> date:
    first = date(int(year[:4]), 8, 1)
    last = date(int(year[:4]) + 1, 7, 31)
    try:
        proposed = date.fromisoformat(_source_date(proposed_start) or '')
    except ValueError:
        proposed = None
    if proposed and first <= proposed <= last:
        return proposed
    return min(max(timezone.localdate(), first), last)


def _provisional_programme(learner_id: int, learner_programme: str | None):
    """Resolve a preview source only when one catalogue programme is identifiable."""
    assessment = Assessment.objects.filter(learner_id=learner_id,
        learner_kind='apprenticeship').first()
    if assessment and assessment.selected_programme and isinstance(assessment.configuration, dict):
        definitions = assessment.configuration.get('programmes', [])
        if not isinstance(definitions, list):
            definitions = []
        definition = next((row for row in definitions if isinstance(row, dict)
                           and row.get('id') == assessment.selected_programme), None)
        try:
            selected = programme_for(definition) if definition else None
        except (KeyError, TypeError, ValueError):
            selected = None
        if selected:
            if not learner_programme or learner_programme.strip().casefold() == selected.name.strip().casefold():
                return selected
    if learner_programme:
        matches = list(CatalogProgramme.objects.filter(
            archived_at__isnull=True, status__in=('draft', 'active'),
            name__iexact=learner_programme.strip())[:2])
        if len(matches) == 1:
            return matches[0]
    return None


def learner_admin_preview(learner_id: int, year: str, *, recorded_start: str | None = None) -> dict:
    release(year)
    learner = EnrolmentUser.all_learners.using('default').only(
        'id', 'uuid', 'learner_type', 'reference_number', 'programme', 'cohort',
        'learner_start_date', 'learner_end_date', 'start_date', 'end_date',
    ).filter(pk=learner_id).first()
    if learner is None:
        raise LearnerIlrError('learner_not_found', 'Learner was not found', 404)
    # Rows predating the learner-type backfill are apprenticeship learners.
    if str(learner.learner_type or 'apprenticeship').casefold() != 'apprenticeship':
        raise LearnerIlrError('learner_kind', 'Only apprenticeship learners have ILR Admin records', 422)

    as_of = _preview_date(year, recorded_start or learner.learner_start_date)
    missing = []
    identity = {
        'reference': learner.reference_number or None,
        'programme': learner.programme or None,
        'cohort': learner.cohort or None,
        'learner_start_date': _source_date(learner.learner_start_date),
        'learner_end_date': _source_date(learner.learner_end_date),
        'cohort_start_date': _source_date(learner.start_date),
        'cohort_end_date': _source_date(learner.end_date),
    }
    details = (WizardIlrLearnerDetails.objects.using('default').filter(
        learner_id=learner_id, learner_kind='apprenticeship').first()
        if _table_exists(WizardIlrLearnerDetails) else None)
    plr = (WizardPlr.objects.using('default').filter(
        learner_id=learner_id, learner_kind='apprenticeship').first()
        if _table_exists(WizardPlr) else None)
    learner_fields = {
        'uln': plr.uln if plr else None,
        'postcode_prior': details.postcode_prior_to_enrolment if details else None,
        'national_insurance_number': details.national_insurance_number if details else None,
        'ni_number_applied': details.ni_number_applied if details else None,
        'years_at_address': details.years_at_address if details else None,
        'at_address_since_birth': details.at_address_since_birth if details else None,
        'legal_sex': details.legal_sex if details else None,
        'pronouns': details.pronouns if details else None,
        'ethnicity': details.ethnicity if details else None,
        'long_term_disability': details.long_term_disability if details else None,
        'highest_qualification': details.highest_qualification if details else None,
        'employment_status': details.employment_status if details else None,
        'employment_start_date': _source_date(details.employment_start_date) if details else None,
        'job_title': details.job_title if details else None,
        'self_employed': details.self_employed if details else None,
        'full_time_education': details.full_time_education if details else None,
        'working_hours_per_week': (str(details.working_hours_per_week)
                                   if details and details.working_hours_per_week is not None else None),
        'expected_leaving_date': _source_date(details.expected_leaving_date) if details else None,
        'length_of_unemployment': details.length_of_unemployment if details else None,
        'volunteers': details.volunteers if details else None,
        'state_benefits': details.state_benefits if details else None,
        'benefit_claim_basis': details.benefit_claim_basis if details else None,
        'health_condition_codes': details.health_condition_codes if details else None,
        'primary_health_condition_code': details.primary_health_condition_code if details else None,
        'additional_support_details': details.additional_support_details if details else None,
        'declaration_signed_date': _source_date(details.declaration_signed_date) if details else None,
        'ilr_finalised_at': details.ilr_finalised_at.isoformat() if details and details.ilr_finalised_at else None,
    }
    if not learner.reference_number:
        missing.append('Learner ILR reference is not recorded.')
    if not learner.uuid:
        missing.append('Stable learner identity is not recorded.')

    placement = None
    template = None
    version = None
    catalogue_programme = None
    try:
        _, cohort = _confirmed_placement(learner_id, {
            'programme': learner.programme or '', 'cohort': learner.cohort or '',
        }, lock=False)
        placement = {'programme_id': str(cohort.programme_id),
                     'programme': cohort.programme.name, 'cohort': cohort.name,
                     'confirmed': True}
        catalogue_programme = cohort.programme
    except LearnerIlrError as exc:
        missing.append(str(exc))
        selected = _provisional_programme(learner_id, learner.programme)
        if selected:
            placement = {'programme_id': str(selected.pk), 'programme': selected.name,
                         'cohort': learner.cohort or None, 'confirmed': False}
            catalogue_programme = selected
    if placement:
        placement['catalogue_standard'] = getattr(catalogue_programme, 'standard', None) or None
    if placement:
        version = select_effective_version(placement['programme_id'], year, as_of)
        if version is None:
            missing.append('No published ILR programme template covers the preview date.')
        else:
            try:
                snapshot, digest = publication_snapshot(version.snapshot)
            except (ValueError, KeyError, TypeError):
                snapshot, digest = None, None
            if digest != version.snapshot_sha256:
                missing.append('The published ILR programme template failed its integrity check.')
            else:
                template = {'version': version.number, 'effective_from': version.effective_from.isoformat(),
                            'effective_to': version.effective_to.isoformat() if version.effective_to else None,
                            'preview_date': as_of.isoformat(), 'snapshot': snapshot}

    # The generic programme aim is official LARS data, but is only a proposal
    # here. No standard, funding or component aim is inferred from a name.
    proposed_aims = None
    if placement and version is None:
        generic = aim_status('ZPROG001', funding_model='36', programme_type='25', start_date=as_of.isoformat())
        if generic['valid']:
            proposed_aims = {'source': 'lars_v12', 'preview_date': as_of.isoformat(),
                             'programme_aim': {'aim_type': '1', 'learn_aim_ref': generic['aim'].code,
                                               'title': generic['aim'].title},
                             'component_aims': []}

    # A finalised RPL assessment is shown as current only for the same saved
    # programme. Historical reports for another placement remain untouched.
    rpl_report = (SuitabilityRplReport.objects.filter(
        learner_kind='apprenticeship', learner_id=learner_id, status='finalised',
        rpl_reviewed_at__isnull=False, programme_name__iexact=learner.programme.strip(),
    ).only('rpl_reviewed_at', 'relevant_prior_learning', 'reduction_justified',
           'source_versions').order_by('-finalised_at', '-id').first()
        if learner.programme and _table_exists(SuitabilityRplReport) else None)
    rpl = ({'reviewed_at': rpl_report.rpl_reviewed_at.isoformat(),
            'relevant_prior_learning': rpl_report.relevant_prior_learning,
            'reduction_justified': rpl_report.reduction_justified,
            'projected_delivery_hours': ((rpl_report.source_versions or {}).get(
                'rplAssessment') or {}).get('projectedDeliveryHours')}
           if rpl_report else None)

    # A recorded ILR learning start is a separate reviewed fact. A later
    # programme-date confirmation must not silently rewrite it.
    warnings = []
    recorded = _source_date(recorded_start)
    planned = identity['learner_start_date']
    if recorded and planned and recorded != planned:
        warnings.append('The recorded ILR learning start differs from the learner-specific programme Start Date. Review the ILR correction path; this preview does not change a return.')
    if rpl and rpl['projected_delivery_hours'] is not None:
        warnings.append('Compare approved projected training hours with the recorded ILR HRS and TNP values before making a reviewed ILR change. RPL approval does not submit or amend a return.')

    approved = list(IlrProviderIdentity.objects.filter(status='approved').only(
        'id', 'ukprn', 'legal_name')[:2])
    reporting = None
    if len(approved) == 1:
        provider = approved[0]
        config = IlrProviderReportingConfig.objects.filter(
            provider=provider, collection_year=year, status='approved',
            effective_from__lte=as_of,
        ).order_by('-effective_from', '-version').first()
        reporting = {'legal_name': provider.legal_name, 'ukprn': provider.ukprn,
                     'configuration': {'version': config.version,
                                       'effective_from': config.effective_from.isoformat(),
                                       'effective_to': config.effective_to.isoformat() if config.effective_to else None,
                                       'reporting_scope': config.reporting_scope,
                                       'he_applicability': config.he_applicability}
                     if config and (config.effective_to is None or config.effective_to >= as_of) else None}
        if reporting['configuration'] is None:
            missing.append('No approved reporting configuration covers the preview date.')
    elif approved:
        missing.append('Multiple approved reporting identities require review before official reporting.')
    else:
        missing.append('An approved reporting identity is needed for official reporting.')

    return {'collection_year': year, 'identity': identity, 'learner_fields': learner_fields, 'placement': placement,
            'template': template, 'proposed_aims': proposed_aims, 'rpl': rpl,
            'reporting': reporting, 'missing': missing, 'warnings': warnings}
