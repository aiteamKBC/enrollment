from django.db import models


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
