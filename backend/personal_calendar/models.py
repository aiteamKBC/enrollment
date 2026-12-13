import uuid
from datetime import timedelta
from django.db import models
from django.db.models import Q, F
from django.contrib.postgres.indexes import GinIndex, OpClass
from .policy import SUPPORT_MEETING_MINUTES, MEETING_RESERVATION_DURATION


class ProgrammeSessionSnapshot(models.Model):
    programme = models.OneToOneField('programme_suitability.CatalogProgramme', on_delete=models.PROTECT, primary_key=True)
    source_branch_id = models.CharField(max_length=100)
    sessions = models.JSONField(default=list)
    coverage = models.JSONField(default=dict)
    fingerprint = models.CharField(max_length=64)
    synced_at = models.DateTimeField()


class LearningCalendar(models.Model):
    learner_kind = models.CharField(max_length=20)
    learner_id = models.BigIntegerField()
    revision = models.PositiveIntegerField(default=1)
    academic_fingerprint = models.CharField(max_length=64)
    academic_snapshot = models.JSONField(default=dict)
    preferences = models.JSONField(default=dict)
    occurrence_storage_version = models.PositiveSmallIntegerField(default=0)
    monthly_day = models.PositiveSmallIntegerField(null=True, blank=True)
    monthly_time = models.CharField(max_length=5, blank=True)
    revealed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('learner_kind', 'learner_id'), name='personal_calendar_learner_unique')]


class LearningCalendarRevision(models.Model):
    calendar = models.ForeignKey(LearningCalendar, on_delete=models.PROTECT, related_name='history')
    number = models.PositiveIntegerField()
    academic_snapshot = models.JSONField(default=dict)
    preferences = models.JSONField(default=dict)
    summary = models.JSONField(default=dict)
    actor = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('calendar', 'number'), name='personal_calendar_revision_unique')]
        ordering = ('number',)


class MeetingOccurrence(models.Model):
    """Current occurrence state. Immutable earlier values live in calendar history.

    The calendar holds the recurring preference; preference_revision identifies
    its exact saved specification. Validated local ownership snapshots (including
    the staff UUID) live in metadata and immutable calendar revision history.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    calendar = models.ForeignKey(LearningCalendar, on_delete=models.PROTECT, related_name='%(class)s_occurrences')
    learner = models.ForeignKey('learner_api.EnrolmentUser', on_delete=models.PROTECT, related_name='+')
    programme = models.ForeignKey('programme_suitability.CatalogProgramme', null=True, on_delete=models.PROTECT, related_name='+')
    cohort = models.ForeignKey('programme_suitability.CatalogCohort', null=True, on_delete=models.PROTECT, related_name='+')
    preference_revision = models.ForeignKey(LearningCalendarRevision, null=True, on_delete=models.PROTECT, related_name='+')
    preference_key = models.CharField(max_length=20)
    requirement_id = models.CharField(max_length=250)
    confirmed_programme_id = models.CharField(max_length=30, blank=True)
    actual_date = models.DateField(null=True)
    start_at = models.DateTimeField(null=True)
    end_at = models.DateTimeField(null=True)
    timezone = models.CharField(max_length=64, default='Europe/London')
    duration_minutes = models.PositiveSmallIntegerField(default=SUPPORT_MEETING_MINUTES)
    status = models.CharField(max_length=30, choices=[(v,v) for v in (
        'unverified_preference','availability_verified','confirmed','cancelled','superseded','needs_rescheduling','historical','contingent')])
    required = models.BooleanField(default=True)
    academic_status = models.CharField(max_length=40, blank=True)
    approved_exception = models.JSONField(default=dict)
    requirement_snapshot = models.JSONField(default=dict)
    metadata = models.JSONField(default=dict)
    outlook_event_id = models.CharField(max_length=1024, blank=True)
    calendar_owner = models.CharField(max_length=320, blank=True)
    teams_url = models.URLField(max_length=2048, blank=True)
    sync_status = models.CharField(max_length=30, default='not_connected')
    booking_status = models.CharField(max_length=30, default='preference')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
        constraints = [
            models.UniqueConstraint(fields=('learner','requirement_id'), name='%(class)s_learner_requirement'),
            models.CheckConstraint(condition=Q(status__in=('historical','confirmed','cancelled','superseded')) | Q(duration_minutes=SUPPORT_MEETING_MINUTES), name='%(class)s_duration'),
            models.CheckConstraint(condition=(Q(start_at__isnull=True,end_at__isnull=True,actual_date__isnull=True) |
                Q(start_at__isnull=False,end_at__isnull=False,actual_date__isnull=False,end_at__gt=F('start_at'))), name='%(class)s_interval'),
            models.CheckConstraint(condition=(Q(start_at__isnull=True) | Q(status__in=('historical','confirmed','cancelled','superseded')) |
                Q(end_at=F('start_at') + timedelta(minutes=SUPPORT_MEETING_MINUTES))), name='%(class)s_fifty_minutes'),
            models.CheckConstraint(condition=Q(status__in=('unverified_preference','availability_verified','confirmed','cancelled','superseded','needs_rescheduling','historical','contingent')),name='%(class)s_status'),
            models.CheckConstraint(condition=~Q(status='unverified_preference') | Q(programme__isnull=False,start_at__isnull=False),name='%(class)s_provisional'),
        ]
        indexes = [models.Index(fields=('learner','status','actual_date'),name='pc_%(class)s_date')]


class MonthlyCoachingMeeting(MeetingOccurrence):
    coaching_month = models.DateField(help_text='First day of the original coaching month, independent of actual_date.')

    class Meta(MeetingOccurrence.Meta):
        db_table = '"curriculum"."personal_calendar_monthly_coaching_meetings"'
        constraints = MeetingOccurrence.Meta.constraints + [
            models.UniqueConstraint(fields=('learner','coaching_month'),condition=Q(status__in=('unverified_preference','availability_verified','confirmed','needs_rescheduling')),name='pc_mcm_active_month'),
            models.CheckConstraint(condition=Q(coaching_month__day=1),name='pc_mcm_original_month'),
        ]


class ProgressReview(MeetingOccurrence):
    academic_module = models.ForeignKey('programme_suitability.CatalogModule', null=True, on_delete=models.PROTECT, related_name='+')
    module_delivery = models.ForeignKey('programme_suitability.CatalogDelivery', null=True, on_delete=models.PROTECT, related_name='+')
    review_number = models.PositiveSmallIntegerField(null=True)
    window_start = models.DateField(null=True)
    window_end = models.DateField(null=True)

    class Meta(MeetingOccurrence.Meta):
        db_table = '"curriculum"."personal_calendar_progress_reviews"'
        constraints = MeetingOccurrence.Meta.constraints + [
            models.UniqueConstraint(fields=('learner','academic_module','review_number'),condition=Q(required=True,status__in=('unverified_preference','availability_verified','confirmed','needs_rescheduling')),name='pc_pr_active_requirement'),
            models.CheckConstraint(condition=~Q(status='unverified_preference') | Q(academic_module__isnull=False,module_delivery__isnull=False,review_number__in=(1,2),window_start__isnull=False,window_end__isnull=False),name='pc_pr_provisional_refs'),
            models.CheckConstraint(condition=Q(window_start__isnull=True) | Q(window_end__gte=F('window_start')),name='pc_pr_window_order'),
        ]


class MeetingReservation(models.Model):
    """One lease for a complete schedule; occurrence history stays in calendar revisions."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    calendar = models.ForeignKey(LearningCalendar, on_delete=models.PROTECT, related_name='reservations')
    learner = models.ForeignKey('learner_api.EnrolmentUser', on_delete=models.PROTECT, related_name='+')
    schedule_revision = models.ForeignKey(LearningCalendarRevision, on_delete=models.PROTECT)
    version = models.PositiveIntegerField()
    request_id = models.UUIDField()
    status = models.CharField(max_length=30, default='temporarily_reserved')
    created_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    confirmed_at = models.DateTimeField(null=True)
    expired_at = models.DateTimeField(null=True)
    reason = models.CharField(max_length=200, blank=True)
    supersedes = models.ForeignKey('self', null=True, on_delete=models.PROTECT)
    occurrence_ids = models.JSONField(default=list)
    schedule_hash = models.CharField(max_length=64)
    resource_bindings = models.JSONField(default=dict)
    training_plan = models.ForeignKey('learner_api.TrainingPlanDocument', null=True, on_delete=models.PROTECT, related_name='+')
    document_revision_id = models.UUIDField(null=True)
    document_hash = models.CharField(max_length=64, blank=True)
    signature_evidence = models.JSONField(default=dict)
    # Immutable per-version identities; never reuse occurrence-level event IDs.
    hold_operations = models.JSONField(default=list)
    hold_state = models.CharField(max_length=24, default='not_requested')
    hold_next_attempt_at = models.DateTimeField(null=True)
    hold_lease_id = models.UUIDField(null=True)
    hold_lease_until = models.DateTimeField(null=True)
    manager_review = models.JSONField(default=dict)

    class Meta:
        db_table = '"curriculum"."personal_calendar_meeting_reservations"'
        indexes = [
            models.Index(fields=('hold_next_attempt_at',), condition=Q(hold_state__in=('pending','cleanup_pending')), name='pc_hold_due'),
            models.Index(fields=('hold_lease_until',), condition=Q(hold_state='processing'), name='pc_hold_lease'),
            models.Index(fields=('expires_at',), condition=Q(status='temporarily_reserved'), name='pc_reservation_expiry'),
            GinIndex(OpClass(models.Func('resource_bindings', models.Value('$.*[*]'),
                     function='jsonb_path_query_array',output_field=models.JSONField()),name='jsonb_path_ops'),
                     condition=Q(status__in=('temporarily_reserved','confirmed_internally')), name='pc_reservation_resources'),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(hold_state__in=('not_requested','pending','processing','ready','cleanup_pending','cleaned','attention_required')),name='pc_hold_state'),
            models.CheckConstraint(condition=(Q(hold_state='processing',hold_lease_id__isnull=False,hold_lease_until__isnull=False) | (~Q(hold_state='processing') & Q(hold_lease_id__isnull=True,hold_lease_until__isnull=True))),name='pc_hold_claim'),
            models.UniqueConstraint(fields=('calendar','version'), name='pc_reservation_version'),
            models.UniqueConstraint(fields=('calendar','request_id'), name='pc_reservation_request'),
            models.UniqueConstraint(fields=('calendar',), condition=Q(status__in=('temporarily_reserved','confirmed_internally')), name='pc_reservation_active'),
            models.CheckConstraint(condition=Q(status__in=('temporarily_reserved','confirmed_internally','expired','superseded','requires_rescheduling')), name='pc_reservation_status'),
            models.CheckConstraint(condition=Q(expires_at=F('created_at')+MEETING_RESERVATION_DURATION),name='pc_reservation_48_hours'),
        ]
