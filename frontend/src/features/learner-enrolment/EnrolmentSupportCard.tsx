import { useState } from 'react';
import { CalendarDays, Headset, Mail } from 'lucide-react';
import styles from './learnerEnrolment.module.css';

const BOOKING_URL = 'https://bookings.cloud.microsoft/book/ComplianceMeetingwithJennifer@kentbusinesscollege.com/s/fphMdsyG20aBBX-07Lqghw2?ismsaljsauthenabled';

export function EnrolmentSupportCard() {
  const [open, setOpen] = useState(false);

  return (
    <aside className={styles.supportDock} aria-label="Enrolment support">
      <button
        type="button"
        className={styles.supportToggle}
        aria-controls="enrolment-support-details"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <Headset size={17} aria-hidden="true" />
        Need help?
      </button>
      <div id="enrolment-support-details" className={styles.supportCard} data-open={open}>
        <div className={styles.supportTitle}>
          <Headset size={18} aria-hidden="true" />
          <h2>Need help?</h2>
        </div>
        <p>Having difficulty completing your enrolment? We're here to help.</p>
        <div className={styles.supportEmail}>
          <div className={styles.supportEmailHeading}>
            <Mail size={15} aria-hidden="true" />
            <span>Email our team</span>
          </div>
          <a href="mailto:office@kentbusinesscollege.org"><span>office@</span><wbr /><span>kentbusinesscollege.org</span></a>
        </div>
        <a href={BOOKING_URL} target="_blank" rel="noopener noreferrer">
          <CalendarDays size={15} aria-hidden="true" />
          Book an enrolment meeting
        </a>
      </div>
    </aside>
  );
}
