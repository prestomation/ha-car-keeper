// The open forms of the tab, as a pure state machine. A draft holds only what the user
// typed and has not saved: the key of each touched control, with its value. A view shows
// the draft on top of the stored record (`shown`), so a new state from the store changes
// each control that the user did not touch, and never a control that the user did touch.
// Nothing here reads the DOM, so the unit tests, a fast-check model test and the mutation
// gate cover it. The Log and Add car forms have their own reducers in model.ts.

export type DraftValue = string | boolean;

export interface Draft {
  /** The number of this draft. A reply to a save of an older draft changes nothing. */
  id: number;
  /** The touched controls. */
  values: Record<string, DraftValue>;
  /** The values of the save in flight, or null. */
  sent: Record<string, DraftValue> | null;
  /** The advanced fields show. */
  advanced: boolean;
  /** The error of the last save, or "". */
  error: string;
}

export interface Drafts {
  /** The page that the forms are on. */
  page: string;
  /** The distance unit of the car on the page, or "" before the first state. */
  unit: string;
  /** The number of the next draft. */
  next: number;
  /** The open forms, by their name: `car`, `item-new`, `item-<id>`, `correct`, … */
  forms: Record<string, Draft>;
}

/** The forms that a page always shows. The first typed value opens the draft. */
export const ALWAYS_OPEN: readonly string[] = ['odometer', 'settings'];

export type DraftEvent =
  /** The tab shows *page*. Another page ends each draft. */
  | { type: 'page'; page: string }
  | { type: 'open'; form: string }
  | { type: 'cancel'; form: string }
  | { type: 'set'; form: string; key: string; value: DraftValue }
  | { type: 'advanced'; form: string }
  | { type: 'save'; form: string }
  | { type: 'saved'; form: string; id: number }
  | { type: 'failed'; form: string; id: number; error: string }
  /** The tab found an error in the typed values, so it sends no call. */
  | { type: 'refused'; form: string; error: string }
  /** The car on the page has *unit*. The typed distances are in the unit before it. */
  | { type: 'unit'; unit: string };

export function draftsStart(): Drafts {
  return { page: '', unit: '', next: 1, forms: {} };
}

/** *drafts* with the draft of *form* changed, or ended with null. */
function put(drafts: Drafts, form: string, draft: Draft | null): Drafts {
  const forms = { ...drafts.forms };
  if (draft) forms[form] = draft;
  else delete forms[form];
  return { ...drafts, forms };
}

function open(drafts: Drafts, form: string): Drafts {
  if (drafts.forms[form]) return drafts;
  const draft: Draft = { id: drafts.next, values: {}, sent: null, advanced: false, error: '' };
  return { ...put(drafts, form, draft), next: drafts.next + 1 };
}

/** The drafts after *event*. An event for a form that is not open changes nothing. */
export function draftsStep(drafts: Drafts, event: DraftEvent): Drafts {
  if (event.type === 'page') {
    return event.page === drafts.page ? drafts : { ...drafts, page: event.page, unit: '', forms: {} };
  }
  if (event.type === 'unit') {
    if (event.unit === drafts.unit) return drafts;
    const forms = drafts.unit
      ? Object.fromEntries(Object.entries(drafts.forms).filter(([, d]) => !Object.keys(d.values).length))
      : drafts.forms;
    return { ...drafts, unit: event.unit, forms };
  }
  if (event.type === 'open') return open(drafts, event.form);
  const now = ALWAYS_OPEN.includes(event.form) ? open(drafts, event.form) : drafts;
  const draft = now.forms[event.form];
  if (!draft) return drafts;
  switch (event.type) {
    case 'cancel':
      return put(now, event.form, null);
    case 'set':
      return put(now, event.form, {
        ...draft,
        values: { ...draft.values, [event.key]: event.value },
      });
    case 'advanced':
      return put(now, event.form, { ...draft, advanced: !draft.advanced });
    case 'save':
      // 1 save at a time: a second click does not send the form again.
      return draft.sent ? drafts : put(now, event.form, { ...draft, sent: draft.values, error: '' });
    case 'refused':
      // The reply to the save in flight decides what the form shows.
      return draft.sent ? drafts : put(now, event.form, { ...draft, error: event.error });
    case 'failed':
      if (draft.id !== event.id) return drafts;
      return put(now, event.form, { ...draft, sent: null, error: event.error });
    case 'saved': {
      if (draft.id !== event.id || !draft.sent) return drafts;
      // The form stays open with the text that the user typed after the save started.
      const sent = draft.sent;
      const later = Object.entries(draft.values).filter(([key, value]) => sent[key] !== value);
      if (later.length === 0) return put(now, event.form, null);
      return put(now, event.form, { ...draft, values: Object.fromEntries(later), sent: null });
    }
  }
}

/** Whether *after* has lost a typed value of *before* that no save sent. */
export function textLost(before: Drafts, after: Drafts): boolean {
  return Object.entries(before.forms).some(
    ([form, { values, sent }]) =>
      !after.forms[form] && Object.entries(values).some(([key, value]) => sent?.[key] !== value),
  );
}

/** The value of a control: the typed value, else the value of the stored record. */
export function shown<T>(draft: Draft | undefined, key: string, stored: T): T | DraftValue {
  return draft?.values[key] ?? stored;
}
