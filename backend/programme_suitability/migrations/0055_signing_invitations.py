import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0054_provisional_coach_assignment_mode')]

    operations = [
        migrations.CreateModel(
            name='SigningInvitation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('learner_id', models.BigIntegerField()),
                ('role', models.CharField(max_length=12)),
                ('package_fingerprint', models.CharField(max_length=64)),
                ('recipient_email', models.EmailField(max_length=320)),
                ('cc_email', models.EmailField(blank=True, max_length=320)),
                ('status', models.CharField(default='sending', max_length=16)),
                ('sent_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={'db_table': 'signing_invitations'},
        ),
        migrations.CreateModel(
            name='SigningInvitationAttempt',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('request_key', models.UUIDField(unique=True)),
                ('sender_account_id', models.BigIntegerField(blank=True, null=True)),
                ('attempted_at', models.DateTimeField(auto_now_add=True)),
                ('provider_status', models.CharField(default='sending', max_length=16)),
                ('provider_error', models.CharField(blank=True, max_length=500)),
                ('accepted_at', models.DateTimeField(blank=True, null=True)),
                ('resend', models.BooleanField(default=False)),
                ('invitation', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='attempts', to='programme_suitability.signinginvitation')),
            ],
            options={'db_table': 'signing_invitation_attempts'},
        ),
        migrations.AddConstraint(
            model_name='signinginvitation',
            constraint=models.UniqueConstraint(fields=('learner_id', 'role', 'package_fingerprint', 'recipient_email', 'cc_email'), name='unique_signing_invitation_package'),
        ),
    ]
