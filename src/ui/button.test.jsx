import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it, vi } from 'vitest';
import { renderWithProviders } from '../test/render';
import { Button, Menu, MenuItem } from '.';

it('a working button cannot be pressed again, whatever "disabled" says', async () => {
  const onClick = vi.fn();
  renderWithProviders(<><Button loading disabled={false} onClick={onClick}>Pay</Button><Button disabled={false} onClick={onClick}>Go</Button></>);
  expect(screen.getByRole('button', { name: /pay/i })).toBeDisabled();
  await userEvent.click(screen.getByRole('button', { name: /pay/i }));
  expect(onClick).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole('button', { name: 'Go' }));
  expect(onClick).toHaveBeenCalledOnce();
});

it('a closed menu gives the focus back to its button, and a choice says it is one', async () => {
  renderWithProviders(
    <Menu label="More" trigger={(p) => <button type="button" {...p}>Open</button>}>
      <MenuItem aria-checked>Light</MenuItem><MenuItem>Edit</MenuItem>
    </Menu>,
  );
  const open = screen.getByRole('button', { name: 'Open' });
  await userEvent.click(open);
  expect(screen.getByRole('menuitemradio', { name: 'Light' })).toBeChecked();
  await userEvent.keyboard('{Escape}');
  expect(open).toHaveFocus();
  await userEvent.click(open);
  await userEvent.click(screen.getByRole('menuitem', { name: 'Edit' }));
  expect(open).toHaveFocus();
});
