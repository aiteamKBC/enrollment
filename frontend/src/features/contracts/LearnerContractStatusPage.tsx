import { useEffect, useState } from 'react';
import { FileText } from 'lucide-react';
import { Panel } from '@/components/ui/Panel';
import { contractRequest } from './httpClient';
import './contract.css';

type Row = { id: string; status: string; issuedAt: string | null };
const label = (status: string) => ({ draft: 'Draft', invited: 'Awaiting Employer',
  correction_pending: 'Correction Pending', ready_to_issue: 'Awaiting Issue',
  awaiting_employer_signature: 'Awaiting Employer Signature',
  awaiting_provider_signature: 'Awaiting Provider Signature', completed: 'Completed',
  cancelled: 'Cancelled', superseded: 'Superseded' } as Record<string, string>)[status] || status;

export default function LearnerContractStatusPage() {
  const [rows, setRows] = useState<Row[]>([]);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    contractRequest<{ results: Row[] }>('/learner/status/').then(value => { if (active) setRows(value.results); })
      .catch(cause => { if (active) setError(cause instanceof Error ? cause.message : 'Could not load contract status.'); });
    return () => { active = false; };
  }, []);
  return <div className="contract-page"><header className="contract-header"><div className="contract-brand"><span className="contract-brand-mark">K</span><div><strong>Kent Business College</strong><span>Contract of Services</span></div></div></header>
    <main className="contract-main"><Panel className="contract-section-panel" padding="lg"><div className="contract-section-heading"><div><h1>My contract status</h1><p>Progress for Contract of Services linked to your learner record.</p></div><FileText size={22} /></div>
      {error ? <div className="contract-alert error" role="alert">{error}</div> : null}
      {rows.length ? rows.map(row => <div className="contract-review-group" key={row.id}><h2>{label(row.status)}</h2><p>Contract reference: {row.id}</p>{row.issuedAt ? <p>Issued {new Date(row.issuedAt).toLocaleString('en-GB')}</p> : null}</div>) : !error ? <p>No Contract of Services record is currently linked to your account.</p> : null}
    </Panel></main></div>;
}
