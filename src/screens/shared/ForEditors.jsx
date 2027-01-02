import { useCan } from '../../data/platform';
import { tx } from '../../lib/i18n';
import '../platform.css';

export const EditorsOnly = () => <p className="small muted">{tx('Only the owner, admins and members can change this.')}</p>;

/** A form that a viewer can read but not change; everyone else gets it as it is. */
export function ForEditors({ children }) {
  if (useCan().edit) return children;
  return (
    <>
      <EditorsOnly />
      <fieldset disabled className="plain-set stack">{children}</fieldset>
    </>
  );
}
