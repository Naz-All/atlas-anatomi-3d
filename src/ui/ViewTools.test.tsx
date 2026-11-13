import { fireEvent, render, screen } from '@testing-library/react';
import { initialViewState } from '../atlas/viewState';
import { STRINGS } from './strings';
import ViewTools from './ViewTools';

test('the fitted highlight toggle dispatches, and is disabled without fitted parts', () => {
  const dispatch = vi.fn();
  const { rerender } = render(<ViewTools state={initialViewState()} dispatch={dispatch} onPreset={vi.fn()} hasFitted />);
  const toggle = screen.getByLabelText('Sorot bagian dipasang');
  expect(toggle.closest('label')).toHaveAttribute('title', STRINGS.highlightFittedHint);
  fireEvent.click(toggle);
  expect(dispatch).toHaveBeenCalledWith({ type: 'setHighlightFitted', on: true });
  rerender(<ViewTools state={initialViewState()} dispatch={dispatch} onPreset={vi.fn()} hasFitted={false} />);
  expect(screen.getByLabelText('Sorot bagian dipasang')).toBeDisabled();
});
