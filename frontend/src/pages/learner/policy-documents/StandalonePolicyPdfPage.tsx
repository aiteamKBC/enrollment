import { useParams } from 'react-router-dom';
import { POLICY_DOCS_KBC } from '@/mocks/enrolment-console';
import { PolicyPdfDocument } from '@/pages/users/wizard/steps/PolicyPdfPreview';
import styles from '@/pages/users/wizard/steps/policies.module.css';

/** A document-only tab. AccessGate protects the route; Django checks the PDF GET. */
export default function StandalonePolicyPdfPage() {
  const { policyId } = useParams();
  const policy = POLICY_DOCS_KBC.find(doc => doc.id === policyId);

  if (!policy) return <main className={styles.standaloneViewer} role="alert">
    <p className={styles.previewError}>Policy document not found.</p>
  </main>;

  return <main className={styles.standaloneViewer} aria-label={`${policy.label} PDF viewer`}>
    <header className={styles.standaloneHeader}>
      <h1>{policy.label}</h1>
      <a href={`${policy.url}?download=1`} download={policy.label} referrerPolicy="no-referrer">Download PDF</a>
    </header>
    <PolicyPdfDocument policy={policy} standalone />
  </main>;
}
