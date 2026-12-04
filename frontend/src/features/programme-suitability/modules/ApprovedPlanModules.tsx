import type { EnrolmentBoard } from '@/pages/users/types';

export function ApprovedPlanModules({ board }: { board: EnrolmentBoard }) {
  const review = board.trainingPlanReview;
  if (!review) return null;
  const pending = review.status === 'awaiting_assessment';
  return <section aria-label="Official Training Plan" className="my-4 rounded-xl border border-primary-200 bg-background-50 p-4">
    <h3 className="font-semibold text-primary-950">{pending ? 'Training Plan Under Review' : 'Approved Training Plan'}</h3>
    <p className="mt-2 text-sm">{board.programme.name} · Cohort: {board.programme.cohort || 'Not assigned'} · Group: {board.contact.groupMembership || 'Awaiting Group Assignment'}</p>
    {pending ? <p role="status" className="mt-3 text-sm">Your modules will be assigned once your assessor has reviewed and approved your training plan.</p>
      : <div className="mt-3 overflow-x-auto"><table className="w-full text-left text-sm">
        <thead><tr>{['Module', 'Delivery cohort', 'Group', 'Start', 'End', 'Training hours'].map(label => <th className="p-2" key={label}>{label}</th>)}</tr></thead>
        <tbody>{(review.modules || board.trainingPlan).map((module, index) => <tr key={`${module.moduleId}-${index}`} className="border-t border-primary-100">
          <td className="p-2">{module.moduleTitle}</td><td className="p-2">{module.cohortName}</td><td className="p-2">{module.groupName}</td>
          <td className="p-2">{module.startDate}</td><td className="p-2">{module.endDate}</td>
          <td className="p-2">{module.hours == null ? 'Not available' : `${Number(module.hours).toLocaleString('en-GB', { maximumFractionDigits: 2 })} hours`}</td>
        </tr>)}</tbody>
      </table>{!(review.modules || board.trainingPlan).length && <p className="mt-3 text-sm">No modules remain after the approved full reductions.</p>}</div>}
  </section>;
}
