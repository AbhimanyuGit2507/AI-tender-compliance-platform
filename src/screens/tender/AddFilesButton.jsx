import { useRef } from 'react';
import { Upload } from 'lucide-react';
import { Button, useToast } from '../../ui';
import { useAddTenderDocuments, useCredits } from '../../data/hooks';
import { costState, costText } from '../../lib/costState';

/** Attach a BOQ or corrigendum file to this tender. */
export function AddFilesButton({ tenderId, unlocked = [], category, accept, label, variant = 'secondary' }) {
  const ref = useRef(null);
  const add = useAddTenderDocuments(tenderId);
  const { toast } = useToast();
  const credits = useCredits();
  // Adding files re-reads the tender: free while its read is paid, otherwise a normal read.
  const cost = costState('read', { costs: credits.data?.costs, unlocked, dailyFree: credits.data?.dailyFreeAvailable });
  return (
    <>
      <Button variant={variant} icon={Upload} loading={add.isPending} busyLabel="Uploading…" cost={cost} costNote={false} title={costText(cost)} onClick={() => ref.current?.click()}>{label}</Button>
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
            onSuccess: () => toast('Uploaded. Reading it now.'),
            onError: (err) => toast(err.status === 404 || err.status === 405 ? 'Adding files to a tender isn’t available yet.' : err.message, 'error'),
          });
        }}
      />
    </>
  );
}
