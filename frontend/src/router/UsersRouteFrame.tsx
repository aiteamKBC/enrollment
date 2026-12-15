import type { ReactNode } from 'react';
import { WorkspaceShell } from '@/components/feature/WorkspaceShell';
import { roleNavMap } from '@/mocks/navigation';
import '@/pages/users/usersPortal.css';

const enrolmentNav = roleNavMap.apprentice;

/** The authorized Users chrome stays mounted while its route content loads. */
export function UsersRouteFrame({ children }: { children: ReactNode }) {
  return <WorkspaceShell role="compliance" roleLabel={enrolmentNav.label} navItems={enrolmentNav.items}
    workspaceLabel={enrolmentNav.workspaceLabel} pageTitle="Users"
    pageSubtitle="Directory of learners, administrators and employers">{children}</WorkspaceShell>;
}
