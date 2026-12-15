"""Single allocator for new learner references and permanent ILR reservations."""
import secrets

from django.conf import settings
from django.db import DatabaseError, IntegrityError, connections, router, transaction


PREFIX = 'KBC'
ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
MAX_ATTEMPTS = 16
COLLISION_CONSTRAINTS = frozenset({
    'created_users_ilr_reference_unique',
    'ilr_learner_reference_value_key',
    'ilr_reference_value_normalized_uq',
})


class ReferenceAllocationError(DatabaseError):
    pass


def generate_reference() -> str:
    return PREFIX + ''.join(secrets.choice(ALPHABET) for _ in range(9))


def allocation_enabled() -> bool:
    # Activation needs the reviewed 0037 schema on the *same* PostgreSQL
    # database as enrolment.Created_users. The normal setting is default-off.
    return bool(getattr(settings, 'ILR_REFERENCE_ALLOCATION_ENABLED', False))


def _database_alias(instance, requested):
    alias = requested or router.db_for_write(type(instance), instance=instance) or 'default'
    if connections[alias].vendor != 'postgresql':
        raise ReferenceAllocationError('Learner reference allocation requires PostgreSQL')
    if alias != 'default':
        source = connections[alias].settings_dict
        target = connections['default'].settings_dict
        keys = ('ENGINE', 'NAME', 'HOST', 'USER')
        same_target = all(str(source.get(key) or '') == str(target.get(key) or '')
                          for key in keys)
        # database_from_url leaves an omitted PostgreSQL port blank, whereas
        # the default alias explicitly uses 5432 for the same physical DB.
        source_port = str(source.get('PORT') or '5432')
        target_port = str(target.get('PORT') or '5432')
        if not same_target or source_port != target_port:
            raise ReferenceAllocationError('Learner and ILR registry databases must be colocated')
    return alias


def _is_reference_collision(exc: IntegrityError) -> bool:
    diagnostic = getattr(getattr(exc, '__cause__', None), 'diag', None)
    name = getattr(diagnostic, 'constraint_name', None)
    return name in COLLISION_CONSTRAINTS


def _lock_logical_learner(instance, alias):
    """Serialize ORM creation by the same normalized person email.

    The public/staff creation paths already take the cross-profile email lock.
    This repeats that lock at the allocator boundary for any future caller.
    """
    from login.security import normalize_email
    address = normalize_email(getattr(instance, 'email', None))
    if not address:
        return
    with connections[alias].cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', [address])
        cursor.execute('SELECT id FROM enrolment."Created_users" '
                       'WHERE lower(btrim("Email")) = %s LIMIT 1', [address])
        if cursor.fetchone() is not None:
            raise ReferenceAllocationError('This learner already has an enrolment account')


def save_new_learner(instance, save_base, args, kwargs):
    """Insert a learner and reservation in one transaction, retrying only refs.

    A failed savepoint rolls back both inserts. The learner UUID is held fixed
    across attempts; another request for the same person is handled by the
    caller's profile/email lock and the registry's learner uniqueness keys.
    """
    if instance.reference_number:
        raise ReferenceAllocationError('New learner references are assigned by the backend')
    alias = _database_alias(instance, kwargs.get('using'))
    from programme_suitability.phase4b_identity_models import IlrLearnerReference

    with transaction.atomic(using=alias):
        _lock_logical_learner(instance, alias)
        for _ in range(MAX_ATTEMPTS):
            instance.reference_number = generate_reference()
            try:
                with transaction.atomic(using=alias):
                    save_base(*args, **{**kwargs, 'using': alias})
                    IlrLearnerReference.objects.using(alias).create(
                        learner_id=instance.pk,
                        learner_uuid=instance.uuid,
                        value=instance.reference_number,
                        source='generated',
                        created_by='system:learner_creation',
                    )
                return
            except IntegrityError as exc:
                if not _is_reference_collision(exc):
                    raise
                instance.pk = None
                instance._state.adding = True
        instance.reference_number = None
        raise ReferenceAllocationError('Could not allocate a unique learner reference; retry later')
