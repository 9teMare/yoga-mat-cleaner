const { request } = require('../../utils/api');
const { STATUS, MODE, money, mmss, deviceFromOptions } = require('../../utils/format');
const { DEFAULT_DEVICE } = require('../../config');

Page({
  data: { deviceId: '', m: null, loading: true, error: '', selected: 'STANDARD', paying: false, statusText: '', remainText: '', priceText: '', modes: [] },

  onLoad(options) {
    this.setData({ deviceId: deviceFromOptions(options, DEFAULT_DEVICE) });
  },
  onShow() { this.refresh(); this.timer = setInterval(() => this.refresh(true), 3000); },
  onHide() { clearInterval(this.timer); },
  onUnload() { clearInterval(this.timer); },
  onPullDownRefresh() { this.refresh().then(() => wx.stopPullDownRefresh()); },

  async refresh(silent) {
    try {
      const m = await request('/api/u/machines/' + this.data.deviceId);
      const modes = m.modes.map((x) => ({ ...x, price: money(x.your_price_cents || x.price_cents), was: x.your_price_cents < x.price_cents ? money(x.price_cents) : '' }));
      const sel = modes.find((x) => x.mode === this.data.selected) || modes[1];
      this.setData({
        m, modes, loading: false, error: '',
        statusText: !m.online ? '离线' : (STATUS[m.status] || '未知'),
        remainText: mmss(m.remaining_time),
        priceText: money(sel.your_price_cents || sel.price_cents),
      });
    } catch (e) {
      if (!silent) this.setData({ loading: false, error: e.message });
    }
  },

  choose(e) {
    const mode = e.currentTarget.dataset.mode;
    const x = this.data.modes.find((i) => i.mode === mode);
    this.setData({ selected: mode, priceText: money(x.your_price_cents || x.price_cents) });
  },

  goMyOrder() { wx.navigateTo({ url: '/pages/order/order?id=' + this.data.m.my_order.id }); },
  goOrders() { wx.navigateTo({ url: '/pages/orders/orders' }); },

  async pay() {
    if (this.data.paying) return;
    this.setData({ paying: true });
    try {
      const order = await request('/api/u/orders', { method: 'POST', data: { device_id: this.data.deviceId, mode: this.data.selected } });
      // 模拟支付。接入微信支付后：后端下单返回 prepay 参数 -> wx.requestPayment(...)
      const ok = await new Promise((resolve) => wx.showModal({
        title: '微信支付（模拟）',
        content: '向「瑜伽垫自助清洁」支付 ' + money(order.amount_cents) + '\n' + MODE[order.mode] + '模式。演示环境，不会真实扣款。',
        confirmText: '确认支付', confirmColor: '#07c160',
        success: (r) => resolve(r.confirm), fail: () => resolve(false),
      }));
      if (!ok) { this.setData({ paying: false }); return; }
      wx.showLoading({ title: '支付中', mask: true });
      const paid = await request('/api/u/orders/' + order.id + '/mock-pay', { method: 'POST' });
      wx.hideLoading();
      wx.navigateTo({ url: '/pages/order/order?id=' + paid.id });
    } catch (e) {
      wx.hideLoading();
      wx.showToast({ title: e.message || '下单失败', icon: 'none', duration: 2500 });
      this.refresh(true);
    } finally {
      this.setData({ paying: false });
    }
  },
});
