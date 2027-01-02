import * as fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { partOn, partRows, partsData } from '../src/parts.ts';

const ASSETS = [
  {
    id: 'car',
    name: 'Civic',
    parts: [
      { id: 'oil', name: 'Oil', type: 'consumable', stock: 6, stock_unit: 'l', consume_quantity: 4 },
      { id: 'filter', name: 'Filter', type: 'consumable', stock: null },
      { id: 'belt', name: 'Belt', type: 'wear' },
    ],
  },
  { id: 'shed', name: 'Shed', parts: [{ id: 'rag', name: 'Rag', type: 'consumable', stock: 0 }] },
];
const link = (asset_id, part_id, quantity) => ({ asset_id, part_id, quantity });
const FORM = 'item-x';
const mark = (key) => `${FORM}-part-${key}`;
const amount = (key) => `${FORM}-amount-${key}`;

describe('partRows', () => {
  it('shows the consumables of the car with the stock', () => {
    expect(partRows(ASSETS, 'car', [link('car', 'filter', 2)])).toEqual([
      { key: 'car/oil', asset_id: 'car', part_id: 'oil', name: 'Oil', appliance: '', stock: 6, unit: 'l', isLinked: false, amount: 4 },
      { key: 'car/filter', asset_id: 'car', part_id: 'filter', name: 'Filter', appliance: '', stock: null, unit: '', isLinked: true, amount: 2 },
    ]);
  });

  it('shows a linked part of another appliance, a wear part and a deleted part', () => {
    const links = [link('shed', 'rag', 1), link('car', 'belt', 1), link('car', 'gone', 3), link('no', 'x', 1)];
    const rows = partRows(ASSETS, 'car', links).slice(2);
    expect(rows.map((r) => [r.name, r.appliance, r.stock, r.isLinked, r.amount])).toEqual([
      ['Rag', 'Shed', 0, true, 1],
      ['Belt', '', null, true, 1],
      ['', '', null, true, 3],
      ['', '', null, true, 1],
    ]);
  });

  it('shows nothing with no Home Keeper, and nothing for a car with no appliance', () => {
    expect(partRows(undefined, 'car', [link('car', 'oil', 1)])).toEqual([]);
    expect(partRows(ASSETS, null, [])).toEqual([]);
    expect(partRows([{ id: 'car' }], 'car', [])).toEqual([]);
  });

  it('shows a part that is in the list 2 times as 1 row with the sum', () => {
    const rows = partRows([], 'car', [link('a', 'b', 1), link('a', 'b', 2)]);
    expect(rows.map((row) => row.amount)).toEqual([3]);
  });
});

describe('partsData', () => {
  const save = (links, values) => partsData(FORM, partRows(ASSETS, 'car', links), links, values);

  it('sends nothing when the list is the same', () => {
    const links = [link('car', 'oil', 5), link('car', 'gone', 1)];
    expect(save(links, {})).toBeUndefined();
    expect(save(links, { [`${FORM}-name`]: 'x' })).toBeUndefined();
    expect(save(links, { [mark('car/oil')]: true, [amount('car/oil')]: '5' })).toBeUndefined();
    expect(save(links, { [mark('car/filter')]: false, [amount('car/filter')]: '9' })).toBeUndefined();
  });

  it('adds a part with its amount, and keeps the others', () => {
    const links = [link('car', 'gone', 7)];
    expect(save(links, { [mark('car/oil')]: true })).toEqual([links[0], link('car', 'oil', 4)]);
    expect(save(links, { [mark('car/oil')]: true, [amount('car/oil')]: '4.5' })).toEqual([links[0], link('car', 'oil', 4.5)]);
    expect(links).toEqual([link('car', 'gone', 7)]);
  });

  it('changes an amount and removes a part', () => {
    const links = [link('car', 'oil', 5), link('shed', 'rag', 1)];
    expect(save(links, { [amount('car/oil')]: '3' })).toEqual([link('car', 'oil', 3), links[1]]);
    expect(save(links, { [mark('shed/rag')]: false })).toEqual([links[0]]);
    expect(save([links[0]], { [mark('car/oil')]: false })).toEqual([]);
    expect(links[0].quantity).toBe(5);
  });

  it('makes 1 link of a part that is in the list 2 times, only on a change', () => {
    const links = [link('car', 'oil', 1), link('shed', 'rag', 1), link('car', 'oil', 2)];
    expect(save(links, { [amount('car/oil')]: '3' })).toBeUndefined();
    expect(save(links, { [amount('car/oil')]: '4' })).toEqual([link('car', 'oil', 4), links[1]]);
    expect(save(links, { [mark('car/oil')]: false })).toEqual([links[1]]);
  });

  it('refuses an amount that is not above 0, only for a selected part', () => {
    for (const bad of ['', '0', '-1', 'x']) {
      expect(save([], { [mark('car/oil')]: true, [amount('car/oil')]: bad })).toBe('bad_amount');
      expect(save([], { [mark('car/oil')]: false, [amount('car/oil')]: bad })).toBeUndefined();
    }
    // A stored amount of 0 from a service call does not stop the save of a name.
    expect(save([link('car', 'oil', 0)], {})).toBeUndefined();
  });

  it('gives the list that the form shows', () => {
    const KEYS = ['car/oil', 'car/filter', 'shed/rag', 'car/gone'];
    const links = fc.uniqueArray(fc.constantFrom(...KEYS)).chain((keys) =>
      fc.tuple(...keys.map((k) => fc.integer({ min: 1, max: 9 }).map((q) => link(...k.split('/'), q)))),
    );
    const values = fc.dictionary(
      fc.constantFrom(...KEYS.slice(0, 2).flatMap((k) => [mark(k), amount(k)])),
      fc.integer({ min: 1, max: 9 }),
    ).map((d) => Object.fromEntries(Object.entries(d).map(([k, v]) => [k, k.includes('-part-') ? v > 4 : String(v)])));
    fc.assert(
      fc.property(links, values, (stored, typed) => {
        const rows = partRows(ASSETS, 'car', stored);
        const want = rows
          .filter((row) => partOn(FORM, { values: typed }, row))
          .map((row) => [row.key, Number(typed[amount(row.key)] ?? row.amount)]);
        const sent = partsData(FORM, rows, stored, typed);
        const got = (sent ?? stored).map((l) => [`${l.asset_id}/${l.part_id}`, l.quantity]);
        expect(new Map(got)).toEqual(new Map(want));
        const old = stored.map((l) => [`${l.asset_id}/${l.part_id}`, l.quantity]);
        expect(sent === undefined).toBe(JSON.stringify([...old].sort()) === JSON.stringify([...want].sort()));
      }),
    );
  });
});
