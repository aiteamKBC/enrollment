"""Print a proposed systemd timer. Never installs, schedules or starts anything."""
import argparse


def proposal(interval_minutes):
    if interval_minutes not in (1,5):
        raise ValueError('Approved comparison intervals are one and five minutes.')
    return f'''# PROPOSAL ONLY: paths, service account, credentials and interval need deployment review.
# meeting-cleanup.service
[Unit]
Description=Enrolment temporary hold recovery
[Service]
Type=oneshot
User=enrolment
WorkingDirectory=/opt/enrollment/backend
EnvironmentFile=/etc/enrolment/backend.env
ExecStart=/opt/enrollment/backend/.venv/bin/python manage.py expire_meeting_reservations --batch-size 200 --max-batches 10 --hold-limit 20
TimeoutStartSec=30min

# meeting-cleanup.timer
[Unit]
Description=Enrolment original-deadline cleanup
[Timer]
OnBootSec=30s
OnCalendar=*-*-* *:0/{interval_minutes}:00
Persistent=true
AccuracySec=1s
Unit=meeting-cleanup.service
[Install]
WantedBy=timers.target
'''


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--interval-minutes',type=int,choices=(1,5),required=True)
    print(proposal(parser.parse_args().interval_minutes))
