const { request } = require('../../utils/api');
const { ORDER, MODE, money, mmss, time } = require('../../utils/format');

const DONE = ['COMPLETED', 'STOPPED', 'INTERRUPTED', 'REFUNDED', 'START_FAILED', 'EXPIRED', 'CANCELLED'];

Page({
  data: { o: null, statusText: '', modeText: '', amount: '', remain: '', progress: 0, done: false, ok: false, paidAt: '' },
  onLoad(q) { this.id = q.id; },
  onShow() { this.load(); this.timer = setInterval(() => this.load(), 2000); },
  onHide() { clearInterval(this.timer); },
  onUnload() { clearInterval(this.timer); },

  async load() {
    try {
      const o = await request('/api/u/orders/' + this.id);
      const m = o.machine || {};
      const done = DONE.includes(o.status);
      if (done) clearInterval(this.timer);
      this.setData({
        o, done, ok: o.status === 'COMPLETED',
        statusText: o.status === 'RUNNING' && m.status === 'PREPARING' ? '准备中' : (ORDER[o.status] || o.status),
        modeText: MODE[o.mode] || o.mode,
        amount: money(o.amount_cents),
        progress: o.status === 'COMPLETED' ? 100 : (o.status === 'RUNNING' ? (m.progress || 0) : 0),
        remain: mmss(m.remaining_time),
        paidAt: time(o.paid_at),
      });
    } catch (e) {
      wx.showToast({ title: e.message, icon: 'none' });
    }
  },
  again() { wx.navigateBack({ fail: () => wx.redirectTo({ url: '/pages/machine/machine?d=' + this.data.o.device_id }) }); },
});
