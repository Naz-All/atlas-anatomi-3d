import { loadManifest, parseManifest } from './manifest';

const part = { id: 'BP3D:FJ1', system: 'skeletal', side: 'left', origin: 'laki-laki-asli', source: 'bodyparts3d',
  sourceRef: 'FJ1', fma: 'FMA1', names: { en: 'Femur' }, bounds: [[0, 0, 0], [1, 1, 1]], file: 'skeletal.glb', triangles: 4 };
const ok = { version: 1, body: 'male', units: 'm', up: 'y', parts: [part],
  systems: [{ id: 'skeletal', file: 'skeletal.glb', bytes: 10, parts: 1, triangles: 4 }] };

test('accepts a valid manifest', () => expect(parseManifest(ok).parts[0].id).toBe('BP3D:FJ1'));
test('rejects an unknown system', () =>
  expect(() => parseManifest({ ...ok, parts: [{ ...part, system: 'magic' }] })).toThrow(/^Manifest tidak valid:/));
test('rejects malformed bounds', () =>
  expect(() => parseManifest({ ...ok, parts: [{ ...part, bounds: [[0, 0], [1, 1]] }] })).toThrow(/^Manifest tidak valid:/));

test('rejects non-text Indonesian or Latin names', () =>
  expect(() => parseManifest({ ...ok, parts: [{ ...part, names: { en: 'Femur', id: 7 } }] })).toThrow(/^Manifest tidak valid:/));
test('accepts known notes and rejects unknown ones', () => {
  expect(parseManifest({ ...ok, parts: [{ ...part, notes: ['pose-disesuaikan'] }] }).parts[0].notes).toEqual(['pose-disesuaikan']);
  expect(() => parseManifest({ ...ok, parts: [{ ...part, notes: ['rahasia'] }] })).toThrow(/^Manifest tidak valid:/);
  expect(() => parseManifest({ ...ok, parts: [{ ...part, notes: 'pose-disesuaikan' }] })).toThrow(/^Manifest tidak valid:/);
});
test('rejects a non-text UBERON id', () =>
  expect(() => parseManifest({ ...ok, parts: [{ ...part, uberon: 2107 }] })).toThrow(/^Manifest tidak valid:/));
test('rejects a manifest for another body', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ok }));
  await expect(loadManifest('female', '/models')).rejects.toThrow(/^Manifest tidak valid:/);
  await expect(loadManifest('male', '/models')).resolves.toMatchObject({ body: 'male' });
  vi.unstubAllGlobals();
});
