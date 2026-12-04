import { describe, expect, it } from 'vitest';
import { PathTokenStore } from '../src/main/path-tokens';

describe('PathTokenStore', () => {
  it('token store expires and is single-use', () => {
    let now = 1_000;
    const store = new PathTokenStore(60_000, () => now);
    const a = store.issue('/home/u/a.wav');
    const b = store.issue('/home/u/b.wav');
    expect(a).not.toEqual(b);
    expect(a.length).toBeGreaterThanOrEqual(16);
    expect(store.resolve(a)).toBe('/home/u/a.wav');
    expect(store.resolve(a)).toBeNull();
    now += 60_001;
    expect(store.resolve(b)).toBeNull();
    expect(store.resolve('unknown-token-0000000')).toBeNull();
  });

  it('drops expired tokens when issuing', () => {
    let now = 0;
    const store = new PathTokenStore(10, () => now);
    store.issue('/a');
    now = 100;
    store.issue('/b');
    expect(store.size()).toBe(1);
  });
});
