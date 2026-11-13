/**
 * Which layer the loading chip should show when several load at once: the newest one that has not finished,
 * with its own progress. Older loads come back into view when newer ones finish.
 */
export class LoadingTracker<K> {
  private readonly active = new Map<K, number>();

  start(key: K): void {
    this.active.delete(key);
    this.active.set(key, 0);
  }

  progress(key: K, fraction: number): void {
    if (this.active.has(key)) this.active.set(key, fraction);
  }

  finish(key: K): void {
    this.active.delete(key);
  }

  current(): { key: K; fraction: number } | null {
    let last: { key: K; fraction: number } | null = null;
    for (const [key, fraction] of this.active) last = { key, fraction };
    return last;
  }

  clear(): void {
    this.active.clear();
  }
}
