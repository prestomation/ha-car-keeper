// Property tests of the routes of the tab (`parseRoute` and `buildPath` in utils.ts).
// The URL is the state of the tab, so a route that does not come back the same from its
// path loses a view, a car or a filter when the user reloads or shares the link.
import * as fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { buildPath, parseRoute, routeTo } from '../src/utils.ts';

// Any text, also `/`, `;`, `=`, `%`, `?`, spaces and characters outside ASCII. All of
// Unicode has too many characters to draw a separator by chance, so half of the draws
// come from the separators.
const char = fc.oneof(
  fc.constantFrom('/', ';', '=', '%', '?', ' '),
  fc.string({ unit: 'binary', minLength: 1, maxLength: 1 }),
);
const text = fc.string({ unit: char, minLength: 1, maxLength: 12 });
// Keys also include the names that an object has on its prototype.
const key = fc.oneof(text, fc.constantFrom('__proto__', 'constructor', 'toString'));
const params = fc.dictionary(key, text, { maxKeys: 4 });

// A path made of the pieces that a tab URL holds, so the edge cases come often: a bad
// `%` escape, a `;` with no `=`, an empty segment, a query, and the names of the views.
const piece = fc.constantFrom(
  '/', '//', 'car', 'log', 'add', 'settings', ';', '=', ';k=v', '%', '%zz', '%E0%A4%A', '%2F', '?',
  'a', '__proto__', 'constructor',
);
const rawPath = fc.array(piece, { maxLength: 8 }).map((parts) => parts.join(''));

const route = fc.oneof(
  fc.record({ view: fc.constant('garage'), id: fc.constant(''), log: fc.constant(false), params }),
  fc.record({ view: fc.constantFrom('add', 'settings'), id: fc.constant(''), log: fc.constant(false), params }),
  fc.record({ view: fc.constant('car'), id: text, log: fc.boolean(), params }),
);

describe('routes', () => {
  it('reads back each route from its path', async () => {
    await fc.assert(
      fc.property(route, (r) => {
        expect(parseRoute(buildPath(r))).toEqual(r);
      }),
    );
  });

  it('builds the same path from a path that it built', async () => {
    await fc.assert(
      fc.property(route, (r) => {
        const path = buildPath(r);
        expect(buildPath(parseRoute(path))).toBe(path);
      }),
    );
  });

  it('leaves out a parameter with no value', async () => {
    await fc.assert(
      fc.property(route, text, (r, key) => {
        const withEmpty = { ...r, params: { ...r.params, [key]: '' } };
        expect(buildPath(withEmpty)).toBe(buildPath({ ...r, params: Object.fromEntries(Object.entries(withEmpty.params).filter(([, v]) => v !== '')) }));
      }),
    );
  });

  it('gives each route a path that starts with 1 slash and has no query', async () => {
    await fc.assert(
      fc.property(route, (r) => {
        const path = buildPath(r);
        expect(path.startsWith('/')).toBe(true);
        expect(path.startsWith('//')).toBe(false);
        expect(path.includes('?')).toBe(false);
      }),
    );
  });

  it('opens a known view for any path, and the garage for an unknown one', async () => {
    await fc.assert(
      fc.property(fc.oneof(rawPath, fc.string({ unit: 'binary', maxLength: 30 })), (path) => {
        const r = parseRoute(path);
        expect(['garage', 'car', 'add', 'settings']).toContain(r.view);
        if (r.view !== 'car') expect(r.id).toBe('');
        if (r.view !== 'car') expect(r.log).toBe(false);
      }),
    );
  });

  it('opens the garage for a path with a bad escape, and skips a parameter with one', () => {
    expect(parseRoute('%zz')).toEqual(routeTo('garage'));
    expect(parseRoute('/car/%zz/log')).toEqual(routeTo('garage'));
    expect(parseRoute('/car/civic/%zz')).toEqual(routeTo('garage'));
    // An empty segment is skipped.
    expect(parseRoute('car//civic')).toEqual(routeTo('car', 'civic'));
    expect(parseRoute('/car/civic;k=%zz;a=b;%E0=c')).toEqual({ ...routeTo('car', 'civic'), params: { a: 'b' } });
  });

  it('keeps a parameter named like a property of an object', () => {
    const r = parseRoute('/;__proto__=x;constructor=y');
    expect(Object.keys(r.params).sort()).toEqual(['__proto__', 'constructor']);
    expect(r.params.constructor).toBe('y');
    expect(Object.getPrototypeOf(r.params)).toBe(Object.prototype);
  });

  it('keeps the garage route with no parameter at the root path', () => {
    expect(buildPath(routeTo('garage'))).toBe('/');
  });
});
