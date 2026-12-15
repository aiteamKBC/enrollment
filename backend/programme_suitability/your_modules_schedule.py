"""Pure proposal scheduling. No assignments, calendar calls or database access.

Partial choices are accepted only when at least one complete combination remains.
The optimistic bridge check prunes impossible gaps without assuming that an
unselected intermediate requirement has been omitted. Memoization is per engine.
"""
import calendar
from datetime import date, timedelta

POLICY = 'provisional-alternatives-gap-v3'


def anniversary(day, months=1):
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def gap(previous_end, following_start):
    first = date.fromisoformat(previous_end) + timedelta(days=1)
    following = date.fromisoformat(following_start)
    days = (following - first).days
    return {'days': max(0, days), 'allowed': days <= 0 or following < anniversary(first)}


def gaps(schedule):
    ordered = sorted(schedule, key=lambda o: (o['start'], o['end'], o['id']))
    result = []
    if not ordered:
        return result
    end = ordered[0]['end']
    for item in ordered[1:]:
        interval = gap(end, item['start'])
        if not interval['allowed']:
            result.append({**interval, 'previousEnd': end, 'followingStart': item['start']})
        end = max(end, item['end'])
    return result


class Schedule:
    def __init__(self, data, state, overlap_allowed, required_module):
        self.overlap_allowed = overlap_allowed
        self.required = required_module
        self.fixed = [o for o in data.get('offerings', []) if o.get('home') and o['moduleId'] in state['fixedModuleIds']]
        self.ids = set(state['selectableModuleIds'])
        home = data.get('homeCohort') or {}
        self.offers = {o['id']: o for o in data.get('offerings', [])}
        lower = max((o['start'] for o in self.fixed), default='')
        self.domains = {mid: [] for mid in self.ids}
        for o in data.get('offerings', []):
            mid = required_module(o)
            if (mid in self.ids and not o.get('home')
                    and o.get('programmeId', data.get('programmeId')) == data.get('programmeId')
                    and home.get('start', '') <= o['start'] <= o['end'] <= home.get('end', '')
                    and o['start'] >= max(data.get('evaluatedOn', ''), lower)):
                self.domains[mid].append(o)
        self.memo = {}

    def compatible(self, item, placed):
        return all(self.overlap_allowed(item, other) for other in placed)

    def selected(self, selections):
        chosen, used = [], set()
        for item in selections:
            mid, did = item.get('moduleId'), item.get('deliveryId')
            candidate = self.offers.get(did)
            if mid in used or not candidate or candidate not in self.domains.get(mid, []):
                return None
            used.add(mid)
            chosen.append(candidate)
        return chosen

    def possible(self, chosen):
        key = tuple(sorted(o['id'] for o in chosen))
        if key in self.memo:
            return self.memo[key]
        placed = self.fixed + chosen
        if any(not self.compatible(o, placed[:i]) for i, o in enumerate(placed)):
            self.memo[key] = False
            return False
        used = {self.required(o) for o in chosen}
        domains = {mid: [o for o in self.domains[mid] if self.compatible(o, placed)] for mid in self.ids - used}
        bad = gaps(placed)
        if not domains:
            self.memo[key] = not bad
            return not bad
        if any(not items for items in domains.values()):
            self.memo[key] = False
            return False
        # An optimistic union may use several alternatives of one requirement;
        # it can only rule OUT completion. Exact search still chooses one each.
        bridges = sorted((o for items in domains.values() for o in items), key=lambda o: o['start'])
        for interval in bad:
            end, target = interval['previousEnd'], interval['followingStart']
            for item in bridges:
                if item['start'] >= target:
                    break
                if item['end'] > end and gap(end, item['start'])['allowed']:
                    end = item['end']
            if not gap(end, target)['allowed']:
                self.memo[key] = False
                return False
        mid = min(domains, key=lambda mid: (len(domains[mid]), mid))
        answer = any(self.possible(chosen + [o]) for o in domains[mid])
        self.memo[key] = answer
        return answer

    def options(self, selections):
        chosen = self.selected(selections)
        if chosen is None:
            return []
        used = {self.required(o) for o in chosen}
        return [o for mid in sorted(self.ids - used) for o in self.domains[mid]
                if self.possible(chosen + [o])]
