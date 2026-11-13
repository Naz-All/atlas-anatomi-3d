/** Display names for the data sources recorded in each part's `source`. */
const SOURCE_LABELS: Record<string, string> = {
  hra: 'HuBMAP HRA',
  bonehub: 'BoneHub',
  andreassen: 'Andreassen dkk. 2023',
  bodyparts3d: 'BodyParts3D',
};

export function sourceLabel(source: string): string {
  return SOURCE_LABELS[source] ?? source;
}
