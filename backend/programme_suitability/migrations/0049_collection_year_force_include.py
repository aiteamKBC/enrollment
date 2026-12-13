"""Allow audited Force Include intent within the existing collection-year decision registry.

Earlier include and exclude rows retain their meanings and exact history.
"""
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0048_merge_ilr_staff_assignments')]

    operations = [
        migrations.RemoveConstraint(model_name='ilrbatchdecision', name='ilr_batch_decision_choice_ck'),
        migrations.AddConstraint(
            model_name='ilrbatchdecision',
            constraint=models.CheckConstraint(condition=Q(decision__in=('include', 'exclude', 'force')),
                                              name='ilr_batch_decision_choice_ck'),
        ),
    ]
