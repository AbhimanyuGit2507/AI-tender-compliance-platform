import { useEffect, useRef, useState } from 'react';
import { Automatic } from './messages/Automatic';
import { Campaigns } from './messages/Campaigns';
import { Delivery, WhatsApp } from './messages/Delivery';
import { useReload } from './messages/data';
import '../../screens/screens.css';
import '../../screens/platform.css';

const PARTS = [['automatic', 'Automatic messages'], ['campaigns', 'Campaigns'], ['whatsapp', 'WhatsApp'], ['delivery', 'Delivery']];

export function AdminCommsTab({ refreshToken = 0 }) {
  const [part, setPart] = useState('automatic');
  const reload = useReload();
  const seen = useRef(refreshToken);
  useEffect(() => {
    if (seen.current !== refreshToken) reload();
    seen.current = refreshToken;
  }, [refreshToken]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="stack">
      <div className="row" role="tablist" aria-label="Messages">
        {PARTS.map(([id, label]) => <button key={id} type="button" role="tab" aria-selected={part === id} className={`chip-toggle${part === id ? ' is-on' : ''}`} onClick={() => setPart(id)}>{label}</button>)}
      </div>
      {part === 'automatic' && <Automatic />}
      {part === 'campaigns' && <Campaigns />}
      {part === 'whatsapp' && <WhatsApp onOpenAutomatic={() => setPart('automatic')} />}
      {part === 'delivery' && <Delivery />}
    </div>
  );
}
