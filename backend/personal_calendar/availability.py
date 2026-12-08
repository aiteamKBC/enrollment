"""No Graph/client booking code. Providers return observations, never reservations."""
from datetime import datetime


def overlaps(start, end, events):
    return any(start < datetime.fromisoformat(event['end']) and datetime.fromisoformat(event['start']) < end
               for event in events if event.get('start') and event.get('end') and event.get('timeVerified') is not False)


class DisconnectedAvailability:
    verified = False
    name = 'not_connected'

    def available(self, organiser, start, end):
        return None


class MockAvailability:
    """Only explicitly injected by tests/development previews; never selected by normal views."""
    verified = True
    name = 'simulated'

    def __init__(self, busy=()):
        self.busy = busy

    def available(self, organiser, start, end):
        return bool(organiser) and not overlaps(start, end, [event for event in self.busy if event.get('organiser') == organiser])
