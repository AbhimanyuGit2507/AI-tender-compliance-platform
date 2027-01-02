import { LETTER } from '../../data/platform';
import { kindLabel } from '../../data/phase2';
import { msg, tx } from '../../lib/i18n';

// The names of data/phase2.js and data/platform.js, listed so that they have a translation where tx(name) shows them.
msg('EMD'); msg('Bank guarantee'); msg('Performance guarantee'); msg('Bid security declaration');
msg('Earnest money deposit'); msg('Bank guarantee given as bid security'); msg('Performance bank guarantee after award'); msg('Declaration in place of EMD');
msg('Paid online'); msg('Demand draft'); msg('Fixed deposit (FDR)'); msg('Exempt (MSE / startup)');
msg('With the department'); msg('Refund due'); msg('Refunded'); msg('Released'); msg('Forfeited');
msg('Refund request'); msg('Reminder'); msg('Escalation to head of office'); msg('Guarantee return request');

export const kindName = (kind) => tx(kindLabel(kind));
export const letterName = (letter) => tx(LETTER[letter]);
