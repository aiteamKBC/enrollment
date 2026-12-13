"""Explicit, default-off deployment configuration; no database or network work."""
from django.core.exceptions import ImproperlyConfigured

NAMES=tuple('PERSONAL_CALENDAR_'+name+'_ENABLED' for name in (
    'RESERVATIONS','OUTLOOK_HOLDS','OUTLOOK_WRITES','OUTLOOK_FINALISATION',
    'OUTLOOK_INVITATIONS','MANAGER_REVIEW'))


def feature_flags(environment):
    result={}
    for name in NAMES:
        value=environment.get(name,'false').strip().casefold()
        if value not in ('true','false','1','0','yes','no','on','off'):
            raise ImproperlyConfigured(f'{name} must be an explicit boolean.')
        result[name]=value in ('true','1','yes','on')
    for child,parent in (('OUTLOOK_HOLDS','RESERVATIONS'),('MANAGER_REVIEW','RESERVATIONS'),
                         ('OUTLOOK_FINALISATION','OUTLOOK_HOLDS'),('OUTLOOK_INVITATIONS','OUTLOOK_FINALISATION'),
                         ('OUTLOOK_WRITES','OUTLOOK_HOLDS')):
        if result['PERSONAL_CALENDAR_'+child+'_ENABLED'] and not result['PERSONAL_CALENDAR_'+parent+'_ENABLED']:
            raise ImproperlyConfigured(f'Personal Calendar {child} requires {parent}.')
    return result
