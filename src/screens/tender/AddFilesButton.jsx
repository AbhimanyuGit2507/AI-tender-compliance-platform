import { useRef } from 'react';
import { Upload } from 'lucide-react';
import { Button, useToast } from '../../ui';
import { useAddTenderDocuments, useCredits } from '../../data/hooks';
import { useCan } from '../../data/platform';
import { costState, costText } from '../../lib/costState';
import { tx } from '../../lib/i18n';

/** Attach a BOQ or corrigendum file to this tender. */
export function AddFilesButton({ tenderId, unlocked = [], category, accept, label, variant = 'secondary' }) {
  const ref = useRef(null);
  const add = useAddTenderDocuments(tenderId);
  const { toast } = useToast();
  const can = useCan();
  const credits = useCredits();
  // Adding files re-reads the tender: free while its read is paid, otherwise a normal read.
  const cost = costState('read', { costs: credits.data?.costs, unlocked, dailyFree: credits.data?.dailyFreeAvailable });
  if (!can.edit) return null;
  return (
    <>
      <Button variant={variant} icon={Upload} loading={add.isPending} busyLabel={tx('Uploading…')} cost={cost} costNote={false} title={costText(cost)} onClick={() => ref.current?.click()}>{label}</Button>
      <input
        ref={ref}
        type="file"
        hidden
        multiple
        accept={accept}
        onChange={(e) => {
          const files = [...e.target.files];
          e.target.value = '';
          if (!files.length) return;
          add.mutate({ files, category }, {
            onSuccess: () => toast(tx('Uploaded. Reading it now.')),
            onError: (err) => toast(err.status === 404 || err.status === 405 ? tx('Adding files to a tender isn’t available yet.') : err.message, 'error'),
          });
        }}
      />
    </>
  );
}
