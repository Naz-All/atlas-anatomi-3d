/** Shared checks for the packaged anatomy models in public/models/<body>/. */

/** Layers shown when a body first loads: skin, bones, heart, and the organ systems. */
export const INITIAL_SYSTEMS = [
  'integumentary', 'skeletal', 'cardiac', 'digestive', 'respiratory',
  'urinary', 'reproductive', 'endocrine', 'lymphatic',
];

export const INITIAL_BUDGET_BYTES = 40 * 1024 * 1024;

/**
 * meshoptimizer simplification error (fraction of mesh extent). Per body and system it is raised only to fit the
 * budget, and lowered for the skin: one mesh spans the whole body, so 0.2% of its extent (3 mm) leaves it faceted.
 */
export const SIMPLIFY_ERROR = 0.002;
// The male skin is lowered further (its face, finely shaped in BodyParts3D, still showed facets at 0.03%), and
// the male muscles, subdivided in the pipeline, are not simplified back to their coarse facets.
export const SIMPLIFY_ERROR_OVERRIDES = {
  female: { integumentary: 0.0003 },
  male: { integumentary: 0.0001, muscular: 0.001 },
};

export function simplifyError(body, system) {
  return SIMPLIFY_ERROR_OVERRIDES[body]?.[system] ?? SIMPLIFY_ERROR;
}

const ORIGINS_BY_BODY = { female: ['perempuan-asli', 'dipasang-dari-laki-laki'] };
const SIDE_TOLERANCE_M = 0.05;

/** Parts whose centre lies clearly on the other side of the body (atlas space: the body's left is +X). */
export function findSideProblems(manifest) {
  const problems = [];
  for (const part of manifest.parts) {
    if (!part.bounds) continue;
    const x = (part.bounds[0][0] + part.bounds[1][0]) / 2;
    if ((part.side === 'left' && x < -SIDE_TOLERANCE_M) || (part.side === 'right' && x > SIDE_TOLERANCE_M)) {
      problems.push(`sisi ${part.side} tetapi pusat x = ${x.toFixed(3)} m: ${part.id}`);
    }
  }
  return problems;
}

export function budgetReport(manifest) {
  const bySystem = {};
  let initialBytes = 0;
  let totalBytes = 0;
  for (const system of manifest.systems) {
    bySystem[system.id] = system.bytes;
    totalBytes += system.bytes;
    if (INITIAL_SYSTEMS.includes(system.id)) initialBytes += system.bytes;
  }
  return { initialBytes, totalBytes, overBudget: initialBytes > INITIAL_BUDGET_BYTES, bySystem };
}

export function findManifestProblems(manifest, nodeNamesBySystem) {
  const problems = [];
  const seen = new Set();
  const partIdsBySystem = new Map();
  for (const part of manifest.parts) {
    if (seen.has(part.id)) problems.push(`id ganda: ${part.id}`);
    seen.add(part.id);
    if (part.file !== `${part.system}.glb`) problems.push(`file tidak cocok dengan sistem: ${part.id} (${part.file})`);
    if (part.triangles === 0) problems.push(`bagian tanpa segitiga: ${part.id}`);
    const origins = ORIGINS_BY_BODY[manifest.body];
    if (origins && !origins.includes(part.origin)) problems.push(`asal tidak dikenal (${part.origin}): ${part.id}`);
    if (!(nodeNamesBySystem[part.system] ?? []).includes(part.id)) {
      problems.push(`bagian tanpa node di ${part.system}.glb: ${part.id}`);
    }
    if (!partIdsBySystem.has(part.system)) partIdsBySystem.set(part.system, new Set());
    partIdsBySystem.get(part.system).add(part.id);
  }
  for (const [system, nodes] of Object.entries(nodeNamesBySystem)) {
    for (const node of nodes) {
      if (!partIdsBySystem.get(system)?.has(node)) problems.push(`node tanpa bagian di ${system}.glb: ${node}`);
    }
  }
  return problems;
}
