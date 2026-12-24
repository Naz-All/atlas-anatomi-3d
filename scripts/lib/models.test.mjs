import {
  budgetReport, findManifestProblems, findSideProblems, INITIAL_BUDGET_BYTES, SIMPLIFY_ERROR_OVERRIDES, simplifyError,
} from './models.mjs';

const manifest = {
  parts: [
    { id: 'BP3D:FJ1', system: 'skeletal', file: 'skeletal.glb', triangles: 10 },
    { id: 'BP3D:FJ2', system: 'muscular', file: 'muscular.glb', triangles: 0 },
  ],
  systems: [
    { id: 'skeletal', file: 'skeletal.glb', bytes: 30 * 1024 * 1024 },
    { id: 'muscular', file: 'muscular.glb', bytes: 20 * 1024 * 1024 },
  ],
};

test('budget counts only initial systems', () => {
  const r = budgetReport(manifest);
  expect(r.initialBytes).toBe(30 * 1024 * 1024);
  expect(r.totalBytes).toBe(50 * 1024 * 1024);
  expect(r.overBudget).toBe(30 * 1024 * 1024 > INITIAL_BUDGET_BYTES);
});

test('finds missing nodes, extra nodes and empty parts', () => {
  const problems = findManifestProblems(manifest, { skeletal: ['BP3D:FJ1', 'BP3D:FJ9'], muscular: [] });
  expect(problems).toEqual(expect.arrayContaining([
    expect.stringContaining('BP3D:FJ2'),
    expect.stringContaining('BP3D:FJ9'),
  ]));
});

test('budget flags initial layers above 40 MB', () => {
  const over = {
    parts: [],
    systems: [{ id: 'skeletal', bytes: 30 * 1048576 }, { id: 'digestive', bytes: 11 * 1048576 }, { id: 'muscular', bytes: 99 * 1048576 }],
  };
  const r = budgetReport(over);
  expect(r.initialBytes).toBe(41 * 1048576);
  expect(r.overBudget).toBe(true);
});

test('side problems ignore parts near the midline', () => {
  const part = (id, side, x) => ({ id, side, bounds: [[x - 0.01, 0, 0], [x + 0.01, 1, 0]] });
  expect(findSideProblems({ parts: [part('a', 'left', -0.2), part('b', 'left', 0.2), part('c', 'right', 0.03)] }))
    .toEqual([expect.stringContaining('a')]);
  expect(findSideProblems({ parts: [part('d', 'right', 0.2), part('e', 'none', 0.3)] }))
    .toEqual([expect.stringContaining('d')]);
});

test('female parts must be original or fitted', () => {
  const m = { body: 'female', parts: [{ id: 'x', system: 'skeletal', file: 'skeletal.glb', triangles: 1, origin: 'laki-laki-asli' }], systems: [] };
  expect(findManifestProblems(m, { skeletal: ['x'] })).toEqual([expect.stringContaining('x')]);
  const ok = { body: 'female', parts: [{ id: 'y', system: 'skeletal', file: 'skeletal.glb', triangles: 1, origin: 'dipasang-dari-laki-laki' }], systems: [] };
  expect(findManifestProblems(ok, { skeletal: ['y'] })).toEqual([]);
});

test('simplify error uses overrides per body and system', () => {
  SIMPLIFY_ERROR_OVERRIDES.female.digestive = 0.004;
  expect(simplifyError('female', 'digestive')).toBe(0.004);
  expect(simplifyError('female', 'skeletal')).toBe(0.002);
  expect(simplifyError('male', 'digestive')).toBe(0.002);
  expect(simplifyError('female', 'integumentary')).toBe(0.0003);
  expect(simplifyError('male', 'integumentary')).toBe(0.0001);
  expect(simplifyError('male', 'muscular')).toBe(0.001);
  delete SIMPLIFY_ERROR_OVERRIDES.female.digestive;
});
