"""Pure, conservative component/occurrence binding. No calendar generation."""
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

UK = ZoneInfo('Europe/London')
ALIASES = {'GMT Standard Time': 'Europe/London', 'UTC': 'UTC'}
INACTIVE = {'archived', 'deleted', 'inactive'}


def text(value):
    return str(value or '').strip()


def day(value):
    try: return date.fromisoformat(text(value))
    except ValueError: return None


def instant(value):
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(text(value).replace('Z','+00:00'))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError): return None


def authored_interval(component):
    saved_day = day(component.get('saved_date'))
    start = instant(component.get('saved_instant'))
    if start and saved_day and start.astimezone(UK).date() != saved_day:
        start = None
    if not start and saved_day and component.get('saved_time'):
        try:
            zone = ZoneInfo(ALIASES.get(text(component.get('saved_timezone')), text(component.get('saved_timezone')) or 'Europe/London'))
            naive = datetime.fromisoformat(f'{saved_day}T{component["saved_time"]}')
            start = naive.replace(tzinfo=zone)
            if (start.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != naive
                or start.utcoffset() != naive.replace(tzinfo=zone, fold=1).utcoffset()):
                start = None
        except (ValueError, KeyError): start = None
    try:
        minutes = int(component.get('duration_minutes') or 0)
        end = start.astimezone(timezone.utc) + timedelta(minutes=minutes) if start and 0 < minutes <= 1440 else None
    except (ValueError, TypeError): end = None
    return saved_day, start, end


def project(snapshot, source_module, pinned):
    module_id = source_module['module_catalogue_id']
    weeks = {w['id']: w for w in snapshot['weeks'] if w['module_catalogue_id']==module_id and text(w.get('status')).lower() not in INACTIVE}
    components = [c for c in snapshot['components'] if c['module_catalogue_id']==module_id and c['week_id'] in weeks
        and c.get('type') in ('live_session','live-session') and text(c.get('status')).lower() not in INACTIVE]
    allowed_modules = {module_id}
    shared_id = text(source_module.get('teams_shared_source_module_id'))
    if shared_id and any(m['module_catalogue_id']==shared_id and m['programme_id']==source_module['programme_id']
        and text(m.get('status')).lower() not in INACTIVE for m in snapshot['modules']):
        allowed_modules.add(shared_id)
    occurrences = [o for o in snapshot['occurrences'] if o['module_catalogue_id'] in allowed_modules]
    pinned_weeks = {text(w.get('id')): w for w in pinned.get('weeks', []) if w.get('id')}
    pinned_components = {text(c['id']): (w,c) for w in pinned_weeks.values() for c in w.get('components', []) if c.get('type') in ('live_session','live-session')}
    def series(c):
        scope = text(c.get('meeting_scope')).lower()
        if scope == 'main': return text(c.get('series_id'))
        if scope == 'additional': return text(c.get('extra_series_id'))
        return text(c.get('extra_series_id') or c.get('series_id'))
    series_counts = Counter(series(c) for c in components)
    date_counts = Counter(day(c.get('saved_date')) for c in components)
    results, used = [], set()
    for component in components:
        week = weeks[component['week_id']]
        target = pinned_components.get(component['id']) or pinned_components.get(text(component.get('copied_from_id')))
        if target and text(target[0].get('id')) not in (week['id'], text(week.get('copied_from_id'))):
            target = None
        saved_day, start, end = authored_interval(component)
        series_id = series(component)
        additional = text(component.get('meeting_scope')).lower() == 'additional' or bool(component.get('extra_series_id') and text(component.get('meeting_scope')).lower() != 'main')
        occurrence_id = '' if additional else text(component.get('occurrence_id'))
        number = '' if additional else text(component.get('session_number'))
        scope = [o for o in occurrences if not series_id or o['live_session_id']==series_id]
        matched, basis = [], 'authored_component'
        if occurrence_id:
            matched = [o for o in scope if o['id']==occurrence_id]
            basis = 'explicit_occurrence' if matched else 'occurrence_link_unavailable'
        elif series_id and number:
            matched = [o for o in scope if text(o.get('session_number'))==number]
            basis = 'explicit_series_number' if len(matched)==1 else 'ambiguous_or_missing_series_number'
            if len(matched)!=1: matched=[]
        elif series_id:
            matched = scope if series_counts[series_id]==1 else []
            basis = 'explicit_series' if matched else 'ambiguous_or_missing_series'
        elif additional:
            basis = 'additional_series_unavailable'
        elif saved_day and date_counts[saved_day]==1:
            candidates = [o for o in scope if instant(o.get('scheduled_start')) and instant(o['scheduled_start']).astimezone(UK).date()==saved_day]
            if len(candidates)==1: matched, basis = candidates, 'unique_module_date'
            elif candidates: basis = 'ambiguous_occurrence_date'
        common = {'source_module_id':module_id, 'source_week_id':week['id'], 'source_component_id':component['id'],
            'week_id':text(target[0]['id']) if target else '', 'week_number':target[0]['week'] if target else None,
            'component_id':text(target[1]['id']) if target else '', 'authored_delivery_date':saved_day,
            'title':component.get('title') or source_module.get('title') or '', 'match_basis':basis if target else 'pinned_component_unavailable'}
        if matched:
            for occurrence in matched:
                used.add(occurrence['id'])
                begin, finish = instant(occurrence.get('scheduled_start')), instant(occurrence.get('scheduled_end'))
                if begin and finish and finish<=begin: finish=None
                results.append({**common, 'source_key':f'component:{component["id"]}:occurrence:{occurrence["id"]}',
                    'live_session_id':occurrence['live_session_id'], 'occurrence_id':occurrence['id'],
                    'title':occurrence.get('title') or common['title'],
                    'delivery_date':begin.astimezone(UK).date() if begin else None, 'start_at':begin, 'end_at':finish,
                    'source_timezone':text(occurrence.get('timezone')), 'status':text(occurrence.get('series_status')) if text(occurrence.get('series_status')).lower() in ('cancelled','canceled','deleted') else text(occurrence.get('status')), 'date_basis':'occurrence',
                    'match_basis':('shared_'+basis) if occurrence['module_catalogue_id']!=module_id else common['match_basis']})
        else:
            results.append({**common, 'source_key':f'component:{component["id"]}:authored',
                'live_session_id':series_id, 'occurrence_id':occurrence_id, 'delivery_date':saved_day, 'start_at':start, 'end_at':end,
                'source_timezone':text(component.get('saved_timezone')), 'status':text(component.get('status')),
                'date_basis':'authored' if saved_day else 'unavailable'})
    # Retain genuine unlinked occurrences for a future exact-delivery consumer;
    # never attach them to an arbitrary component or week to make a badge.
    for occurrence in occurrences:
        if occurrence['id'] in used: continue
        begin, finish = instant(occurrence.get('scheduled_start')), instant(occurrence.get('scheduled_end'))
        if begin and finish and finish<=begin: finish=None
        results.append({'source_module_id':module_id,'source_week_id':'','source_component_id':'','week_id':'','week_number':None,'component_id':'',
            'source_key':f'unlinked:{occurrence["id"]}', 'live_session_id':occurrence['live_session_id'], 'occurrence_id':occurrence['id'],
            'authored_delivery_date':None,'delivery_date':begin.astimezone(UK).date() if begin else None,
            'start_at':begin,'end_at':finish,'source_timezone':text(occurrence.get('timezone')),
            'title':text(occurrence.get('title')),'status':text(occurrence.get('status')), 'date_basis':'occurrence','match_basis':'unlinked'})
    return results
