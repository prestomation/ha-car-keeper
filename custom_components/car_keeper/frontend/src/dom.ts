// The render of the tab and of the cards. A render can come at each moment, because a
// change of the store makes one. It must not disturb a user who types or presses:
//
// - A date field keeps a half-typed date only inside the control. So a render never
//   takes the control with the focus out of the document (`renderKeepFocus`).
// - A browser sends a click only when the press and the release are on the same element.
//   So a render waits while a button is down (`Press`).

/** The child of *parent* that holds *node*, or *node* itself. */
function childHolding(parent: Node, node: Node): Node {
  let at = node;
  while (at.parentNode && at.parentNode !== parent) at = at.parentNode;
  return at;
}

function syncAttributes(old: Element, fresh: Element): void {
  for (const { name } of [...old.attributes]) if (!fresh.hasAttribute(name)) old.removeAttribute(name);
  for (const { name, value } of [...fresh.attributes]) {
    if (old.getAttribute(name) !== value) old.setAttribute(name, value);
  }
}

/** Give the control with the focus its new markup. A half-typed value stays. */
function syncControl(old: Element, fresh: Element): void {
  if (old instanceof HTMLInputElement && fresh instanceof HTMLInputElement) {
    if (old.validity.badInput) return;
    const typed = old.value;
    syncAttributes(old, fresh);
    if (old.checked !== fresh.checked) old.checked = fresh.checked;
    if (fresh.value !== typed) old.value = fresh.value;
    else if (old.value !== typed) old.value = typed;
    return;
  }
  const value = (fresh as HTMLSelectElement | HTMLTextAreaElement).value;
  syncAttributes(old, fresh);
  if (old.innerHTML !== fresh.innerHTML) old.innerHTML = fresh.innerHTML;
  if (value !== undefined && (old as HTMLSelectElement).value !== value) (old as HTMLSelectElement).value = value;
}

/** The elements from a child of *root* down to *node*. */
function pathTo(root: Node, node: Element): Element[] {
  const path: Element[] = [];
  for (let at: Node | null = node; at && at !== root; at = at.parentNode) path.unshift(at as Element);
  return path;
}

/**
 * Put *html* in *root*. The control with the focus, and each element around it, stays in
 * the document, when the new markup has the same control (`data-k`) at the same depth.
 * Else the new control gets the focus. *keep* is an element of *root* that stays, such as
 * an open question. *prepare* can change the new markup before it goes in.
 */
export function renderKeepFocus(
  root: ShadowRoot,
  html: string,
  { keep, prepare }: { keep?: Element | null; prepare?: (fresh: DocumentFragment) => void } = {},
): void {
  const template = document.createElement('template');
  template.innerHTML = html;
  const fresh = document.importNode(template.content, true);
  prepare?.(fresh);
  const active = root.activeElement as HTMLElement | null;
  const key = active && !keep?.contains(active) ? active.dataset.k : undefined;
  const target = key ? [...fresh.querySelectorAll<HTMLElement>('[data-k]')].find((el) => el.dataset.k === key) : undefined;
  const oldPath = active && target ? pathTo(root, active) : [];
  const newPath = target ? pathTo(fresh, target) : [];
  const same =
    oldPath.length > 0 &&
    oldPath.length === newPath.length &&
    oldPath.every((el, i) => el.tagName === newPath[i].tagName);
  let parent: ParentNode & Node = root;
  let source: ParentNode & Node = fresh;
  if (same) {
    oldPath.forEach((el, i) => {
      swapAround(parent, source, el, newPath[i], keep);
      if (i === oldPath.length - 1) syncControl(el, newPath[i]);
      else syncAttributes(el, newPath[i]);
      parent = el;
      source = newPath[i];
    });
    return;
  }
  for (const child of [...root.childNodes]) if (child !== keep) child.remove();
  root.insertBefore(fresh, keep ?? null);
  target?.focus();
}

/** Put the children of *source* in *parent* around *stay*, which takes the place of *its*. */
function swapAround(parent: Node, source: Node, stay: Node, its: Node, keep?: Element | null): void {
  const children = [...source.childNodes];
  const at = children.indexOf(childHolding(source, its) as ChildNode);
  for (const child of [...parent.childNodes]) if (child !== stay && child !== keep) child.remove();
  for (const child of children.slice(0, at)) parent.insertBefore(child, stay);
  const after = stay.nextSibling;
  for (const child of children.slice(at + 1)) parent.insertBefore(child, after);
}

/**
 * Whether each field of the form around *button* has a complete value. The browser shows
 * its own message on a half-edited date or number, which has no value to save.
 */
export function inputComplete(button: Element): boolean {
  const form = button.closest('[data-form], [data-log], [data-view]');
  const bad = [...(form?.querySelectorAll('input') ?? [])].find((el) => el.validity.badInput);
  bad?.reportValidity();
  return !bad;
}

/** The time for the click after a release. A touch screen sends it a moment later. */
const CLICK_MS = 100;
/** The longest press. A browser can keep the release event, for example for a menu. */
const PRESS_MS = 3000;

/**
 * Holds the renders while the user presses something in *root*. `hold()` says whether a
 * render must wait, and *render* runs when the press is over.
 */
export class Press {
  private _down = false;
  private _waits = false;
  private _timer?: ReturnType<typeof setTimeout>;

  constructor(
    root: ShadowRoot,
    private _render: () => void,
  ) {
    root.addEventListener('pointerdown', (ev) => {
      // A press on a scroll bar has no release event, and a right click opens a menu.
      if ((ev as PointerEvent).button !== 0) return;
      if ((ev.target as Element).closest('button, a, label, [data-act]')) this._start();
    });
    root.addEventListener('keydown', (ev) => {
      const { key, repeat } = ev as KeyboardEvent;
      if (key === ' ' && !repeat && (ev.target as Element).closest('button')) this._start();
    });
    // The click handler of the page comes after this one, so its own render can run.
    root.addEventListener('click', () => this._end(0), { capture: true });
  }

  hold(): boolean {
    this._waits = this._waits || this._down;
    return this._down;
  }

  /** End the press with no click, when the element leaves the page. */
  stop(): void {
    clearTimeout(this._timer);
    this._listen(false);
    this._down = false;
    this._waits = false;
  }

  private _start(): void {
    clearTimeout(this._timer);
    this._down = true;
    this._listen(true);
    this._timer = setTimeout(() => this._end(), PRESS_MS);
  }

  /** The release can be outside the element, so the window hears it. */
  private _listen(on: boolean): void {
    for (const type of ['pointerup', 'pointercancel', 'keyup', 'blur']) {
      if (on) window.addEventListener(type, this._released, true);
      else window.removeEventListener(type, this._released, true);
    }
  }

  private _released = (ev: Event): void => {
    if (ev.type === 'blur' && ev.target !== window) return;
    this._listen(false);
    clearTimeout(this._timer);
    this._timer = setTimeout(() => this._end(), CLICK_MS);
  };

  private _end(wait?: number): void {
    clearTimeout(this._timer);
    this._listen(false);
    this._down = false;
    const flush = (): void => {
      if (!this._waits || this._down) return;
      this._waits = false;
      this._render();
    };
    if (wait === undefined) flush();
    else this._timer = setTimeout(flush, wait);
  }
}
