"""Link verified legacy Eligibility applications to their learner contacts."""
from django.core.management.base import BaseCommand
from django.db import connections, transaction

from enrolment_api.eligibility_link import verified_application
from enrolment_api.organisation_matching import resolve_application_organisation
from learner_api.mappers import ValidationError
from learner_api.models import EnrolmentUser
from learner_api.organisation_contacts import save_application_contact, validate_assignments


class Command(BaseCommand):
    help = "Backfill representative contact links from verified Eligibility applications."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Commit the reconciled links.")

    def handle(self, *args, **options):
        database = "enrolment"
        with connections[database].cursor() as cursor:
            cursor.execute("""
                SELECT DISTINCT learner_id FROM enrolment.eligibility_learner_links
                WHERE learner_id IS NOT NULL AND accepted_at IS NOT NULL ORDER BY learner_id
            """)
            learner_ids = [row[0] for row in cursor.fetchall()]
        linked = 0
        review = []
        with transaction.atomic(using=database):
            for learner_id in learner_ids:
                try:
                    with transaction.atomic(using=database):
                        learner = EnrolmentUser.all_learners.select_for_update().filter(pk=learner_id).first()
                        if not learner or learner.representative_contact_id:
                            continue
                        application = verified_application(learner_id)
                        if not application:
                            continue
                        organisation = resolve_application_organisation(application)
                        if learner.organisation_id and learner.organisation_id != organisation.pk:
                            raise ValidationError("The existing organisation differs from the verified application.")
                        representative = save_application_contact(
                            organisation.pk, name=application.get("representative_name"),
                            email=application.get("representative_email"),
                        )
                        if representative is None:
                            raise ValidationError("The application has no complete representative identity.")
                        fields = {"organisation_id": organisation.pk, "representative_contact_id": representative.pk}
                        validate_assignments(fields, learner)
                        EnrolmentUser.all_learners.filter(pk=learner_id).update(**fields)
                        linked += 1
                except (ValueError, ValidationError) as exc:
                    review.append((learner_id, str(exc)))
            if not options["apply"]:
                transaction.set_rollback(True, using=database)
        action = "Linked" if options["apply"] else "Would link"
        self.stdout.write(f"{action} {linked} learner representatives. Needs review: {len(review)}.")
        for learner_id, reason in review:
            self.stdout.write(f"Learner #{learner_id}: {reason}")
