const STATUS = { IDLE: '空闲', PREPARING: '准备中', RUNNING: '清洁中', PAUSED: '已暂停', COMPLETED: '空闲', STOPPED: '空闲', ERROR: '故障' };
const ORDER = {
  CREATED: '待支付', PAID: '已支付，启动中', RUNNING: '清洁中', COMPLETED: '已完成', STOPPED: '已停止',
  INTERRUPTED: '已中断', START_FAILED: '启动失败', REFUNDED: '已退款', EXPIRED: '已超时', CANCELLED: '已取消',
};
const MODE = { QUICK: '快速', STANDARD: '标准', DEEP_CLEAN: '深度' };
const money = (c) => '¥' + (c / 100).toFixed(2);
const mmss = (s) => { s = Math.max(0, Math.round(s || 0)); return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0'); };
const time = (ts) => { if (!ts) return ''; const d = new Date(ts * 1000); return (d.getMonth() + 1) + '-' + d.getDate() + ' ' + String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); };

/** 设备 ID：小程序码(scene) / 扫普通链接二维码(q=原始链接 ?d=) / 页面参数(d) */
function deviceFromOptions(o, fallback) {
  if (o.scene) return decodeURIComponent(o.scene);
  if (o.q) { const m = decodeURIComponent(o.q).match(/[?&]d=([A-Za-z0-9_-]+)/); if (m) return m[1]; }
  return o.d || fallback;
}

module.exports = { STATUS, ORDER, MODE, money, mmss, time, deviceFromOptions };
