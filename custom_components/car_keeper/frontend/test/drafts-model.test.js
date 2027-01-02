// The model test of drafts.ts: the open forms of the tab. A random order of typing,
// store updates, navigation, saves, failures and late replies runs against the machine
// and against a small model. After each step, a typed value is on the screen, and a
// control that the user did not touch shows the stored record.
import * as fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { ALWAYS_OPEN, draftsStart, draftsStep, shown, textLost } from '../src/drafts.ts';

const FORMS = ['car', 'service-a', 'item-a', 'item-new', 'odometer', 'settings'];
const KEYS = ['name', 'notes', 'on'];
const PAGES = ['car:a', 'car:b', 'settings:'];
const values = fc.oneof(fc.constantFrom('', '0', 'x', 'yy'), fc.boolean());
const formArb = fc.constantFrom(...FORMS);
const keyArb = fc.constantFrom(...KEYS);

const always = (form) => ALWAYS_OPEN.includes(form);

/** The model keeps, for each open form, the typed values and the save in flight. */
const openIn = (model, form) => {
  if (!model.open.has(form) && always(form)) {
    model.open.set(form, { typed: new Map(), saving: null, advanced: false, error: '' });
  }
  return model.open.get(form);
};

class Open {
  constructor(form) {
    this.form = form;
  }
  check() {
    return true;
  }
  run(model, real) {
    if (!model.open.has(this.form)) {
      model.open.set(this.form, { typed: new Map(), saving: null, advanced: false, error: '' });
    }
    real.step({ type: 'open', form: this.form });
    agree(model, real);
  }
  toString() {
    return `open(${this.form})`;
  }
}

class Type {
  constructor(form, key, value) {
    Object.assign(this, { form, key, value });
  }
  check() {
    return true;
  }
  run(model, real) {
    openIn(model, this.form)?.typed.set(this.key, this.value);
    real.step({ type: 'set', form: this.form, key: this.key, value: this.value });
    agree(model, real);
  }
  toString() {
    return `type(${this.form}.${this.key}=${JSON.stringify(this.value)})`;
  }
}

/** A sensor reading or a write of the sync: the stored record changes. */
class Update {
  constructor(form, key, value) {
    Object.assign(this, { form, key, value });
  }
  check() {
    return true;
  }
  run(model, real) {
    model.stored.set(`${this.form}.${this.key}`, this.value);
    agree(model, real);
  }
  toString() {
    return `update(${this.form}.${this.key}=${JSON.stringify(this.value)})`;
  }
}

/** A click on Save with a bad value: the tab sends no call. */
class Refuse {
  constructor(form) {
    this.form = form;
  }
  check() {
    return true;
  }
  run(model, real) {
    const draft = openIn(model, this.form);
    if (draft && !draft.saving) draft.error = 'bad';
    real.step({ type: 'refused', form: this.form, error: 'bad' });
    agree(model, real);
  }
  toString() {
    return `refuse(${this.form})`;
  }
}

/** Another admin changes the unit of the car, or the first state arrives. */
class Unit {
  constructor(unit) {
    this.unit = unit;
  }
  check() {
    return true;
  }
  run(model, real) {
    const before = real.drafts;
    let lost = false;
    if (model.unit && model.unit !== this.unit) {
      for (const [form, draft] of [...model.open]) {
        if (!draft.typed.size) continue;
        for (const [key, value] of draft.typed) if (draft.saving?.sent.get(key) !== value) lost = true;
        model.open.delete(form);
      }
    }
    model.unit = this.unit;
    real.step({ type: 'unit', unit: this.unit });
    expect(textLost(before, real.drafts)).toBe(lost);
    agree(model, real);
  }
  toString() {
    return `unit(${this.unit})`;
  }
}

class Advanced {
  constructor(form) {
    this.form = form;
  }
  check() {
    return true;
  }
  run(model, real) {
    const draft = openIn(model, this.form);
    if (draft) draft.advanced = !draft.advanced;
    real.step({ type: 'advanced', form: this.form });
    agree(model, real);
  }
  toString() {
    return `advanced(${this.form})`;
  }
}

class Navigate {
  constructor(page) {
    this.page = page;
  }
  check() {
    return true;
  }
  run(model, real) {
    if (this.page !== model.page) {
      model.open.clear();
      model.unit = '';
    }
    model.page = this.page;
    real.step({ type: 'page', page: this.page });
    agree(model, real);
  }
  toString() {
    return `navigate(${this.page})`;
  }
}

class Cancel {
  constructor(form) {
    this.form = form;
  }
  check() {
    return true;
  }
  run(model, real) {
    model.open.delete(this.form);
    real.step({ type: 'cancel', form: this.form });
    agree(model, real);
  }
  toString() {
    return `cancel(${this.form})`;
  }
}

/** A click on Save. The reply comes later, in any order. */
class Save {
  constructor(form) {
    this.form = form;
  }
  check() {
    return true;
  }
  run(model, real) {
    const draft = openIn(model, this.form);
    const before = real.drafts.forms[this.form]?.sent ?? null;
    real.step({ type: 'save', form: this.form });
    const now = real.drafts.forms[this.form];
    if (draft && !draft.saving) {
      const call = { form: this.form, id: now.id, sent: new Map(draft.typed), draft };
      draft.saving = call;
      draft.error = '';
      model.calls.push(call);
    } else if (draft) {
      // A second click sends nothing more.
      expect(now.sent).toBe(before);
    }
    agree(model, real);
  }
  toString() {
    return `save(${this.form})`;
  }
}

class Reply {
  constructor(pick, ok) {
    Object.assign(this, { pick, ok });
  }
  check(model) {
    return model.calls.length > 0;
  }
  run(model, real) {
    const [call] = model.calls.splice(this.pick % model.calls.length, 1);
    const draft = model.open.get(call.form);
    // A reply counts only for the draft that sent it.
    if (this.ok) for (const [key, value] of call.sent) model.stored.set(`${call.form}.${key}`, value);
    if (draft === call.draft) {
      draft.saving = null;
      if (this.ok) {
        for (const [key, value] of call.sent) if (draft.typed.get(key) === value) draft.typed.delete(key);
        if (draft.typed.size === 0) model.open.delete(call.form);
      } else draft.error = 'boom';
    }
    real.step(
      this.ok
        ? { type: 'saved', form: call.form, id: call.id }
        : { type: 'failed', form: call.form, id: call.id, error: 'boom' },
    );
    agree(model, real);
  }
  toString() {
    return `reply(${this.pick}, ${this.ok})`;
  }
}

/** What the page shows, in the model and in the machine. */
function agree(model, real) {
  const { forms, page } = real.drafts;
  expect(page).toBe(model.page);
  expect(real.drafts.unit).toBe(model.unit);
  expect(Object.keys(forms).sort()).toEqual([...model.open.keys()].sort());
  for (const form of FORMS) {
    const draft = model.open.get(form);
    if (draft) {
      expect(forms[form].advanced).toBe(draft.advanced);
      expect(forms[form].error).toBe(draft.error);
      expect(forms[form].sent !== null).toBe(draft.saving !== null);
    }
    for (const key of KEYS) {
      const stored = model.stored.get(`${form}.${key}`);
      const want = draft?.typed.has(key) ? draft.typed.get(key) : stored;
      expect(shown(forms[form], key, stored)).toBe(want);
    }
  }
  const ids = Object.values(forms).map((d) => d.id);
  expect(new Set(ids).size).toBe(ids.length);
}

describe('the forms of the tab: a model test', () => {
  it('keeps each typed value until it is saved, cancelled or left', () => {
    const commands = [
      formArb.map((f) => new Open(f)),
      fc.tuple(formArb, keyArb, values).map((a) => new Type(...a)),
      fc.tuple(formArb, keyArb, values).map((a) => new Type(...a)),
      fc.tuple(formArb, keyArb, values).map((a) => new Update(...a)),
      formArb.map((f) => new Advanced(f)),
      formArb.map((f) => new Refuse(f)),
      fc.constantFrom('km', 'mi').map((u) => new Unit(u)),
      fc.constantFrom(...PAGES).map((p) => new Navigate(p)),
      formArb.map((f) => new Cancel(f)),
      formArb.map((f) => new Save(f)),
      fc.tuple(fc.nat(9), fc.boolean()).map((a) => new Reply(...a)),
    ];
    fc.assert(
      fc.property(fc.commands(commands, { maxCommands: 40 }), (cmds) => {
        fc.modelRun(() => {
          const real = {
            drafts: draftsStart(),
            step(event) {
              // The machine never changes its input.
              const before = structuredClone(this.drafts);
              const next = draftsStep(this.drafts, event);
              expect(this.drafts).toEqual(before);
              this.drafts = next;
            },
          };
          return { model: { page: '', unit: '', open: new Map(), stored: new Map(), calls: [] }, real };
        }, cmds);
      }),
    );
  });
});

describe('the forms of the tab: each rule', () => {
  const run = (...events) => events.reduce(draftsStep, draftsStart());

  it('changes nothing for a form that is not open', () => {
    const start = draftsStart();
    for (const event of [
      { type: 'set', form: 'car', key: 'name', value: 'x' },
      { type: 'save', form: 'car' },
      { type: 'advanced', form: 'car' },
      { type: 'cancel', form: 'car' },
      { type: 'saved', form: 'car', id: 1 },
      { type: 'failed', form: 'car', id: 1, error: 'x' },
      { type: 'refused', form: 'car', error: 'x' },
      { type: 'page', page: '' },
      { type: 'unit', unit: '' },
    ]) {
      expect(draftsStep(start, event)).toBe(start);
    }
  });

  it('keeps an open form when it is opened again', () => {
    const drafts = run(
      { type: 'open', form: 'car' },
      { type: 'set', form: 'car', key: 'name', value: 'x' },
    );
    expect(drafts.forms.car).toEqual({
      id: 1,
      values: { name: 'x' },
      sent: null,
      advanced: false,
      error: '',
    });
    expect(draftsStep(drafts, { type: 'open', form: 'car' })).toBe(drafts);
  });

  it('keeps the text that the user typed after the save started', () => {
    const saving = run(
      { type: 'open', form: 'car' },
      { type: 'set', form: 'car', key: 'name', value: 'A' },
      { type: 'set', form: 'car', key: 'notes', value: 'n' },
      { type: 'save', form: 'car' },
      { type: 'set', form: 'car', key: 'name', value: 'AB' },
    );
    expect(saving.forms.car.sent).toEqual({ name: 'A', notes: 'n' });
    const done = draftsStep(saving, { type: 'saved', form: 'car', id: 1 });
    expect(done.forms.car).toMatchObject({ values: { name: 'AB' }, sent: null });
  });

  it('ignores the reply to a form that was closed and opened again', () => {
    const again = run(
      { type: 'open', form: 'car' },
      { type: 'save', form: 'car' },
      { type: 'cancel', form: 'car' },
      { type: 'open', form: 'car' },
    );
    expect(again.forms.car.id).toBe(2);
    expect(draftsStep(again, { type: 'saved', form: 'car', id: 1 })).toBe(again);
    expect(draftsStep(again, { type: 'failed', form: 'car', id: 1, error: 'x' })).toBe(again);
    // A reply with no save in flight changes nothing.
    expect(draftsStep(again, { type: 'saved', form: 'car', id: 2 })).toBe(again);
  });
});
