// Общее состояние экрана заказа и связи между модулями.
// ui.* заполняет main.js, чтобы модули не импортировали друг друга по кругу.
export const st = {
  S: {},          // /api/state: демо-случай, проверка плана, список заказов
  card: null,     // /api/order: карточка заказа
  focus: null,    // выбранная деталь
  cmp: null,      // /api/compare: два плана
  view: 'none',   // compare | one | none
  reco: '',       // текст рекомендации для полосы действия
  sel: null,      // выбранный в переключателе вариант: 'A' | 'B'
};
export const ui = {
  renderOrder() {}, renderChoice() {}, renderAction() {}, renderAfter() {},
  runCompare: async () => {}, refreshPlanState() {},
};
export const cur = () => st.card.parts.find(p => p.part === st.focus);
