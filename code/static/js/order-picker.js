import { $, esc } from './format.js';
import { st } from './state.js';

const PAGE_SIZE = 7;

function matching(query, orders) {
  const normalized = query.trim().toLocaleLowerCase('ru').replaceAll('ё', 'е');
  if (!normalized) return orders;
  const number = normalized.match(/^[oо]?(\d+)$/)?.[1];
  const withoutZeros = value => value.replace(/^0+(?=\d)/, '');
  if (number) {
    const prefix = /^[oо]/.test(normalized) ? normalized[0] : '';
    const score = order => {
      const id = order.id.toLowerCase();
      if (id === normalized) return 0;
      const match = id.match(/^([oо]?)(\d+)$/);
      if (!match) return id.includes(normalized) ? 3 : 4;
      if (prefix && !match[1]) return 4;
      if (withoutZeros(match[2]) === withoutZeros(number)) return 1;
      if (match[2].startsWith(number) || withoutZeros(match[2]).startsWith(withoutZeros(number))) return 2;
      return 4;
    };
    return orders.map(order => ({ order, score: score(order) }))
      .filter(entry => entry.score < 4).sort((a, b) => a.score - b.score).map(entry => entry.order);
  }
  const words = normalized.split(/\s+/);
  return orders.filter(order => {
    const label = [order.id, order.material, ...order.material_names].join(' ').toLocaleLowerCase('ru').replaceAll('ё', 'е');
    return words.every(word => label.includes(word));
  });
}

export function initOrderPicker(onSelect) {
  const dialog = $('#orderPicker'), query = $('#orderQuery'), results = $('#orderResults');
  const trigger = $('#orderSearch'), prev = $('#orderPrev'), next = $('#orderNext');
  let page = 0;

  function render() {
    const found = matching(query.value, st.S.orders || []);
    const start = page * PAGE_SIZE;
    $('#orderResultCount').textContent = found.length
      ? `${start + 1}–${Math.min(start + PAGE_SIZE, found.length)} из ${found.length}`
      : 'Заказы не найдены. Попробуйте другой номер или материал.';
    results.innerHTML = found.slice(start, start + PAGE_SIZE).map(order => {
      const material = order.material_names.join(', ');
      const current = order.id === st.card?.order;
      return `<li><button type="button" data-order="${esc(order.id)}"${current ? ' aria-current="true"' : ''}>
        <span class="picker-id">${esc(order.id)}</span>
        <span>${esc(material)}</span>
        <span class="cap picker-count">${order.covered}/${order.parts} со склада</span>
      </button></li>`;
    }).join('');
    $('#orderPages').hidden = found.length <= PAGE_SIZE;
    prev.disabled = !page;
    next.disabled = start + PAGE_SIZE >= found.length;
  }

  trigger.onclick = () => {
    page = 0;
    query.value = '';
    render();
    dialog.showModal();
    query.focus();
  };
  $('#orderSearchClose').onclick = () => dialog.close();
  dialog.addEventListener('close', () => trigger.focus());
  query.oninput = () => { page = 0; render(); };
  function changePage(step, button) {
    page += step;
    render();
    if (button.disabled) (step > 0 ? prev : next).focus();
  }
  prev.onclick = () => changePage(-1, prev);
  next.onclick = () => changePage(1, next);
  results.onclick = event => {
    const button = event.target.closest('button[data-order]');
    if (button) {
      dialog.close();
      onSelect(button.dataset.order);
    }
  };
  dialog.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      event.preventDefault();
      dialog.close();
      return;
    }
    const buttons = [...results.querySelectorAll('button')];
    const current = buttons.indexOf(document.activeElement);
    if (document.activeElement !== query && current < 0) return;
    if (event.key === 'Enter' && document.activeElement === query && buttons.length) {
      event.preventDefault();
      buttons[0].click();
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      const offset = event.key === 'ArrowDown' ? 1 : -1;
      if (!buttons.length || (current < 0 && offset < 0)) return;
      event.preventDefault();
      if (offset < 0 && current === 0) query.focus();
      else buttons[Math.min(current + offset, buttons.length - 1)].focus();
    }
  });
}
