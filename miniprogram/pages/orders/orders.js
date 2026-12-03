const { request } = require('../../utils/api');
const { ORDER, MODE, money, time } = require('../../utils/format');

Page({
  data: { list: null },
  onShow() { this.load(); },
  onPullDownRefresh() { this.load().then(() => wx.stopPullDownRefresh()); },
  async load() {
    try {
      const rows = await request('/api/u/orders');
      this.setData({ list: rows.map((o) => ({ ...o, statusText: ORDER[o.status] || o.status, modeText: MODE[o.mode], amount: money(o.amount_cents), t: time(o.created_at) })) });
    } catch (e) {
      wx.showToast({ title: e.message, icon: 'none' });
    }
  },
  open(e) { wx.navigateTo({ url: '/pages/order/order?id=' + e.currentTarget.dataset.id }); },
});
