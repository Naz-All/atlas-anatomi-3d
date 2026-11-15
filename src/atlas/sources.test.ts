import { sourceLabel } from './sources';

test('source labels', () => {
  expect(sourceLabel('hra')).toBe('HuBMAP HRA');
  expect(sourceLabel('bonehub')).toBe('BoneHub');
  expect(sourceLabel('andreassen')).toBe('Andreassen dkk. 2023');
  expect(sourceLabel('totalsegmentator')).toBe('TotalSegmentator pada CT Visible Human Female');
  expect(sourceLabel('bodyparts3d')).toBe('BodyParts3D');
  expect(sourceLabel('lain')).toBe('lain');
});
