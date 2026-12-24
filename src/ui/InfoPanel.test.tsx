import { render, screen } from '@testing-library/react';
import { initialViewState } from '../atlas/viewState';
import InfoPanel from './InfoPanel';

const part = { id: 'BP3D:FJ1', system: 'skeletal', side: 'left', origin: 'laki-laki-asli', source: 'bodyparts3d',
  sourceRef: 'FJ1', names: { en: 'Left femur', id: 'tulang paha kiri', la: 'femur sinistrum' },
  bounds: [[0, 0, 0], [1, 1, 1]], file: 'skeletal.glb', triangles: 4 } as const;

test('shows names in the chosen style, side and origin in Indonesian', () => {
  render(<InfoPanel part={part as any} state={{ ...initialViewState(), istilah: 'kesehatan' }} dispatch={vi.fn()} />);
  expect(screen.getByRole('heading', { name: 'femur sinistrum' })).toBeInTheDocument();
  expect(screen.getByText('tulang paha kiri')).toBeInTheDocument();
  expect(screen.getByText('kiri')).toBeInTheDocument();
  expect(screen.getByText('Asli laki-laki (BodyParts3D)')).toBeInTheDocument();
});

test('fitted parts say they come from the male model, with the source', () => {
  render(<InfoPanel part={{ ...part, origin: 'dipasang-dari-laki-laki' } as any} state={initialViewState()} dispatch={vi.fn()} />);
  expect(screen.getByText('Dipasang dari model laki-laki (BodyParts3D)')).toBeInTheDocument();
});
test('original female bones show their source and notes', () => {
  const bone = { ...part, origin: 'perempuan-asli', source: 'bonehub', notes: ['siku-tidak-lengkap'] };
  render(<InfoPanel part={bone as any} state={initialViewState()} dispatch={vi.fn()} />);
  expect(screen.getByText('Asli perempuan (BoneHub)')).toBeInTheDocument();
  expect(screen.getByText('Catatan')).toBeInTheDocument();
  expect(screen.getByText(/CT-nya terpotong/)).toBeInTheDocument();
});
test('parts without notes show no notes heading', () => {
  render(<InfoPanel part={part as any} state={initialViewState()} dispatch={vi.fn()} />);
  expect(screen.queryByText('Catatan')).not.toBeInTheDocument();
});
