'use strict';
const { h, ref, computed, onMounted } = Vue;
Vue.createApp({
  setup() {
    const data = ref(null), choice = ref(null), quantity = ref(0), code = ref('');
    const discount = ref(0), status = ref('No coupon'), busy = ref(false);
    const total = computed(() => choice.value ? choice.value.cents * quantity.value - discount.value : 0);
    onMounted(async () => { data.value = await request('data'); });
    async function check() {
      busy.value = true;
      const result = await request('quote', { code: code.value, id: choice.value.id, quantity: quantity.value });
      discount.value = result.discount;
      status.value = result.accepted ? 'Coupon applied' : 'Coupon expired';
      busy.value = false;
    }
    async function order() {
      busy.value = true;
      await submit({ id: choice.value.id, quantity: quantity.value, cents: total.value, code: code.value });
    }
    return () => !data.value ? h('p', 'Loading catalog') : h('div', [
      h('h1', { id: 'ready' }, data.value.items.length + ' products'),
      choice.value ? h('section', [
        h('h2', { id: 'chosen' }, choice.value.title),
        h('button', { id: 'more', disabled: busy.value, onClick: () => { quantity.value++; } }, 'Add one'),
        h('span', { id: 'quantity' }, 'Quantity ' + quantity.value),
        h('p', [h('input', { id: 'code', placeholder: 'Coupon', value: code.value,
          onInput: e => { code.value = e.target.value; discount.value = 0; status.value = 'Unchecked'; } }),
          h('button', { id: 'apply', onClick: check, disabled: busy.value }, 'Apply coupon')]),
        h('output', { id: 'discount' }, status.value),
        h('strong', { id: 'summary' }, quantity.value + ' items / ' + (total.value / 100).toFixed(2)),
        h('p', [h('button', { id: 'order', disabled: busy.value || !discount.value, onClick: order }, 'Place order')])
      ]) : h('div', { class: 'cards' }, data.value.items.map(item =>
        h('article', { key: item.id }, [h('h2', item.title), h('p', (item.cents / 100).toFixed(2)),
          h('button', { id: 'buy-' + item.id, onClick: () => { choice.value = item; quantity.value = 1; } }, 'Add to cart')]))),
    ]);
  }
}).mount(root);
