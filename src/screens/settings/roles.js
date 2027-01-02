import { ROLE } from '../../data/platform';
import { msg, tx } from '../../lib/i18n';

// The words of ROLE in data/platform.js, listed so that they have a translation.
msg('Owner'); msg('Everything, including moving credits between companies.');
msg('Admin'); msg('Buys credits, invites and removes people, deletes.');
msg('Member'); msg('Works on tenders and spends credits. Can’t buy, invite or delete.');
msg('Viewer'); msg('Sees everything, changes nothing.');

export const roleName = (role) => tx(ROLE[role]?.label || role);
export const roleWhat = (role) => tx(ROLE[role]?.what);
