// The shared dialogs of the tab. Each delete asks first in `confirmDestructive`:
// there is no undo, so the question comes before the call. The keyboard rules are the
// same as in the confirm dialog of Home Keeper: Cancel has the focus, Escape and a
// click on the backdrop cancel, and Tab stays on the 2 buttons.
import { t } from './i18n';
import { escapeHTML } from './utils';

export interface ConfirmOptions {
  title: string;
  text: string;
  /** A second line under the text, such as the records that go with a car. */
  detail?: string;
  /** The label of the confirm button. It names the action: "Delete car". */
  confirm: string;
  onConfirm: () => void | Promise<void>;
}

/** The close function of the open question of each root, so a new question can end it. */
const openQuestion = new WeakMap<ShadowRoot, () => void>();

/**
 * Show a modal question in *root*. The confirm button runs `onConfirm` and closes
 * the dialog. Cancel, Escape and a click on the backdrop close it with no call.
 */
export function confirmDestructive(root: ShadowRoot, opts: ConfirmOptions): HTMLElement {
  // A new question ends the open one, with its keydown listener.
  openQuestion.get(root)?.();
  root.querySelector('.ck-modal[data-confirm]')?.remove();
  const wrap = document.createElement('div');
  wrap.className = 'ck-modal';
  wrap.dataset.confirm = '';
  // The dialog reads its heading as its name, and its text and detail as its
  // description.
  const described = opts.detail ? 'ck-confirm-text ck-confirm-detail' : 'ck-confirm-text';
  wrap.innerHTML = `<div class="ck-dialog" role="alertdialog" aria-modal="true"
      aria-labelledby="ck-confirm-title" aria-describedby="${described}">
    <h3 id="ck-confirm-title">${escapeHTML(opts.title)}</h3>
    <p id="ck-confirm-text">${escapeHTML(opts.text)}</p>
    ${opts.detail ? `<p id="ck-confirm-detail">${escapeHTML(opts.detail)}</p>` : ''}
    <div class="ck-actions">
      <button class="ck-btn" data-confirm-act="cancel">${escapeHTML(t('action.cancel'))}</button>
      <button class="ck-btn danger" data-confirm-act="ok">${escapeHTML(opts.confirm)}</button>
    </div></div>`;
  const buttons = [...wrap.querySelectorAll<HTMLElement>('[data-confirm-act]')];
  const close = (): void => {
    wrap.remove();
    document.removeEventListener('keydown', onKey);
    if (openQuestion.get(root) === close) openQuestion.delete(root);
  };
  const onKey = (ev: KeyboardEvent): void => {
    // A tab that the panel removed takes its dialog with it: stop listening.
    if (!wrap.isConnected) {
      close();
      return;
    }
    if (ev.key === 'Escape') {
      // 1 press closes 1 dialog: a keydown handler that comes after this one does not run.
      ev.stopImmediatePropagation();
      close();
      return;
    }
    if (ev.key !== 'Tab') return;
    // Tab and Shift+Tab move between the 2 buttons and never reach the page behind.
    ev.preventDefault();
    const at = buttons.indexOf(root.activeElement as HTMLElement);
    const step = ev.shiftKey ? -1 : 1;
    const next = at < 0 ? (ev.shiftKey ? buttons.length - 1 : 0) : at + step;
    buttons[(next + buttons.length) % buttons.length].focus();
  };
  wrap.addEventListener('click', (ev) => {
    const target = ev.target as HTMLElement;
    const act = target.closest<HTMLElement>('[data-confirm-act]')?.dataset.confirmAct;
    if (target === wrap || act === 'cancel') close();
    if (act === 'ok') {
      close();
      void opts.onConfirm();
    }
  });
  document.addEventListener('keydown', onKey);
  openQuestion.set(root, close);
  root.appendChild(wrap);
  buttons[0].focus();
  return wrap;
}
