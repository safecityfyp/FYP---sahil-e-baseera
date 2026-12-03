// A modal window (native <dialog>): title, optional kicker, body. Esc or the close button closes it;
// a click on the backdrop closes it too. Returns { body, close }.
import { esc } from './util.js';

export function openPopup({ title, kicker = '', html = '', wide = false, onClose } = {}) {
  const dlg = document.createElement('dialog');
  dlg.className = `popup${wide ? ' wide' : ''}`;
  dlg.setAttribute('aria-labelledby', 'pp-title');
  dlg.innerHTML = `<div class="pp-shell"><header class="pp-head"><div><h2 id="pp-title">${esc(title)}</h2>${kicker ? `<p class="kicker">${kicker}</p>` : ''}</div>
    <button class="icon-btn" type="button" data-close aria-label="Close (Esc)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg></button></header>
    <div class="pp-body">${html}</div></div>`;
  document.body.append(dlg);
  const close = () => dlg.open && dlg.close();
  dlg.addEventListener('close', () => { onClose?.(); dlg.remove(); });
  dlg.addEventListener('click', (e) => { if (e.target === dlg || e.target.closest('[data-close]')) close(); });
  dlg.showModal();
  return { dlg, body: dlg.querySelector('.pp-body'), close };
}
