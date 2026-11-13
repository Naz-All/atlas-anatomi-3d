import { fireEvent, render, screen } from '@testing-library/react';
import { initialViewState } from '../atlas/viewState';
import { STRINGS } from './strings';
import TopBar from './TopBar';

test('the female body can be chosen', () => {
  const dispatch = vi.fn();
  render(<TopBar state={initialViewState('male')} dispatch={dispatch} search={null} />);
  expect(screen.getByRole('group', { name: STRINGS.bodySwitch })).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Perempuan' }));
  expect(dispatch).toHaveBeenCalledWith({ type: 'setBody', body: 'female' });
});

test('the atlas opens on the female body', () => {
  expect(initialViewState().body).toBe('female');
});
