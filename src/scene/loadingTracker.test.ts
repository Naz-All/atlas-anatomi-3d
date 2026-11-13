import { LoadingTracker } from './loadingTracker';

test('the newest unfinished load is shown until all are done', () => {
  const t = new LoadingTracker<string>();
  t.start('a');
  t.start('b');
  t.progress('a', 0.5);
  expect(t.current()).toEqual({ key: 'b', fraction: 0 });
  t.finish('b');
  expect(t.current()).toEqual({ key: 'a', fraction: 0.5 });
  t.finish('a');
  expect(t.current()).toBeNull();
});

test('clear forgets every load, and progress for an unknown key is ignored', () => {
  const t = new LoadingTracker<string>();
  t.start('a');
  t.clear();
  t.progress('a', 0.3);
  expect(t.current()).toBeNull();
});
