import { afterEach, describe, expect, it, vi } from 'vitest';
import { Press, renderKeepFocus } from '../src/dom.ts';

function mount() {
  const el = document.createElement('div');
  document.body.appendChild(el);
  const root = el.attachShadow({ mode: 'open' });
  return { root, $: (sel) => root.querySelector(sel) };
}

const FORM = (title, body) => `<style>a{}</style><div class="page"><h1>${title}</h1><form>${body}</form><p>end ${title}</p></div>`;

describe('renderKeepFocus', () => {
  it('keeps the control with the focus and changes all around it', () => {
    const { root, $ } = mount();
    renderKeepFocus(root, FORM('A', '<b>1</b><input data-k="x" value="old" class="a"><i>2</i>'));
    const input = $('[data-k="x"]');
    const removed = vi.fn();
    input.addEventListener('blur', removed);
    input.focus();
    renderKeepFocus(root, FORM('B', '<b>3</b><b>4</b><input data-k="x" value="old" title="t"><i>5</i>'));
    expect($('[data-k="x"]')).toBe(input);
    expect(root.activeElement).toBe(input);
    expect(removed).not.toHaveBeenCalled();
    expect(root.innerHTML).toBe(
      FORM('B', '<b>3</b><b>4</b><input data-k="x" value="old" title="t"><i>5</i>'),
    );
  });

  it('gives the control the value of the new markup', () => {
    const { root, $ } = mount();
    renderKeepFocus(root, '<input data-k="x" value="1">');
    $('input').focus();
    $('input').value = 'typed';
    renderKeepFocus(root, '<input data-k="x" value="typed">');
    expect($('input').value).toBe('typed');
    renderKeepFocus(root, '<input data-k="x" value="">');
    expect($('input').value).toBe('');
  });

  it('never touches a half-typed value', () => {
    const { root, $ } = mount();
    renderKeepFocus(root, '<input type="date" data-k="x" value="">');
    const input = $('input');
    input.focus();
    Object.defineProperty(input, 'validity', { value: { badInput: true } });
    const set = vi.spyOn(input, 'value', 'set');
    renderKeepFocus(root, '<input type="date" data-k="x" value="2026-01-01">');
    expect($('input')).toBe(input);
    expect(set).not.toHaveBeenCalled();
    expect(input.getAttribute('value')).toBe('');
  });

  it('keeps a checkbox, a select and a button', () => {
    const { root, $ } = mount();
    renderKeepFocus(root, '<input type="checkbox" data-k="x">');
    $('input').focus();
    $('input').checked = true;
    renderKeepFocus(root, '<input type="checkbox" data-k="x">');
    expect($('input').checked).toBe(false);
    const select = (on) => `<select data-k="s">${['a', 'b'].map((o) => `<option ${o === on ? 'selected' : ''}>${o}</option>`).join('')}</select>`;
    renderKeepFocus(root, select('a'));
    const old = $('select');
    old.focus();
    renderKeepFocus(root, select('b'));
    expect($('select')).toBe(old);
    expect(old.value).toBe('b');
    renderKeepFocus(root, '<button data-k="b">One</button>');
    $('button').focus();
    const button = $('button');
    renderKeepFocus(root, '<button data-k="b" aria-expanded="true">Two</button>');
    expect($('button')).toBe(button);
    expect(button.outerHTML).toBe('<button data-k="b" aria-expanded="true">Two</button>');
  });

  it('moves the focus when the control is at another place, and lets it go when it is gone', () => {
    const { root, $ } = mount();
    renderKeepFocus(root, '<input data-k="x">');
    $('input').focus();
    renderKeepFocus(root, '<p><input data-k="x"></p>');
    expect(root.activeElement).toBe($('p input'));
    renderKeepFocus(root, '<p>none</p>');
    expect(root.activeElement).toBeNull();
    expect(root.innerHTML).toBe('<p>none</p>');
  });

  it('keeps an open question and its focus', () => {
    const { root, $ } = mount();
    renderKeepFocus(root, '<input data-k="x">');
    const keep = document.createElement('div');
    keep.innerHTML = '<button data-k="x">Cancel</button>';
    root.appendChild(keep);
    keep.firstChild.focus();
    renderKeepFocus(root, '<input data-k="x"><b>1</b>', { keep });
    expect(root.activeElement).toBe(keep.firstChild);
    expect(root.lastChild).toBe(keep);
    $('input').focus();
    renderKeepFocus(root, '<input data-k="x"><b>2</b>', { keep });
    expect(root.innerHTML).toBe('<input data-k="x"><b>2</b><div><button data-k="x">Cancel</button></div>');
  });
});

describe('Press', () => {
  afterEach(() => vi.useRealTimers());

  function pressed() {
    vi.useFakeTimers();
    const { root, $ } = mount();
    root.innerHTML = '<div class="scroll"><button>Go</button></div>';
    const render = vi.fn();
    const press = new Press(root, render);
    const fire = (type, target = $('button'), init = {}) =>
      target.dispatchEvent(Object.assign(new Event(type, { bubbles: true, composed: true }), { button: 0 }, init));
    return { root, $, render, press, fire };
  }

  it('holds a render until the click is over', () => {
    const { render, press, fire, $ } = pressed();
    expect(press.hold()).toBe(false);
    fire('pointerdown');
    expect(press.hold()).toBe(true);
    fire('pointerup');
    expect(press.hold()).toBe(true);
    let held;
    $('button').addEventListener('click', () => (held = press.hold()));
    fire('click');
    expect(held).toBe(false);
    expect(render).not.toHaveBeenCalled();
    vi.runAllTimers();
    expect(render).toHaveBeenCalledTimes(1);
  });

  it('ends a press with no release after 3 seconds', () => {
    const { render, press, fire, $ } = pressed();
    fire('pointerdown');
    expect(press.hold()).toBe(true);
    vi.advanceTimersByTime(2000);
    // A key that the user holds sends more events. They do not make the press longer.
    fire('keydown', $('button'), { key: ' ', repeat: true });
    vi.advanceTimersByTime(999);
    expect(render).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(render).toHaveBeenCalledTimes(1);
    expect(press.hold()).toBe(false);
  });

  it('does not hold for the menu of a right click', () => {
    const { press, fire, $ } = pressed();
    fire('pointerdown', $('button'), { button: 2 });
    expect(press.hold()).toBe(false);
  });

  it('goes on after a press with no click', () => {
    const { render, press, fire } = pressed();
    fire('pointerdown');
    press.hold();
    fire('pointerup', document.body);
    vi.runAllTimers();
    expect(render).toHaveBeenCalledTimes(1);
    expect(press.hold()).toBe(false);
  });

  it('makes no render when none waited', () => {
    const { render, fire } = pressed();
    fire('pointerdown');
    fire('pointerup');
    fire('click');
    vi.runAllTimers();
    expect(render).not.toHaveBeenCalled();
  });

  it('holds for the space key on a button only, and never for a scroll bar', () => {
    const { press, fire, $ } = pressed();
    fire('pointerdown', $('.scroll'));
    fire('keydown', $('button'), { key: 'a' });
    fire('keydown', $('.scroll'), { key: ' ' });
    expect(press.hold()).toBe(false);
    fire('keydown', $('button'), { key: ' ' });
    expect(press.hold()).toBe(true);
    press.stop();
    expect(press.hold()).toBe(false);
  });
});
