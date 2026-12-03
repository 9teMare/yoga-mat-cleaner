// 后端请求 + 登录。登录优先用微信（wx.login -> 后端 code2session）；后端未配置微信时回退到模拟登录。
const { BASE_URL } = require('../config');

function rawRequest(path, { method = 'GET', data, token } = {}) {
  return new Promise((resolve, reject) => {
    wx.request({
      url: BASE_URL + path,
      method,
      data,
      header: token ? { Authorization: 'Bearer ' + token } : {},
      success(res) {
        if (res.statusCode >= 200 && res.statusCode < 300) resolve(res.data);
        else reject({ status: res.statusCode, message: (res.data && res.data.detail) || ('HTTP ' + res.statusCode) });
      },
      fail(err) { reject({ status: 0, message: '网络错误：' + (err.errMsg || '') }); },
    });
  });
}

function wxLoginCode() {
  return new Promise((resolve, reject) => wx.login({ success: (r) => (r.code ? resolve(r.code) : reject({ message: 'wx.login 失败' })), fail: reject }));
}

function clientId() {
  let id = wx.getStorageSync('client_id');
  if (!id) {
    id = 'mp-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
    wx.setStorageSync('client_id', id);
  }
  return id;
}

let loggingIn = null;
async function login() {
  if (loggingIn) return loggingIn;
  loggingIn = (async () => {
    const cfg = await rawRequest('/api/u/config');
    let res;
    if (cfg.wechat_login) {
      res = await rawRequest('/api/u/login/wechat', { method: 'POST', data: { code: await wxLoginCode() } });
    } else if (cfg.mock_login) {
      res = await rawRequest('/api/u/login/mock', { method: 'POST', data: { client_id: clientId() } });
    } else {
      throw { message: '服务器未开启登录' };
    }
    wx.setStorageSync('token', res.token);
    wx.setStorageSync('user', res.user);
    return res.token;
  })();
  try { return await loggingIn; } finally { loggingIn = null; }
}

async function request(path, opts = {}) {
  let token = wx.getStorageSync('token');
  if (opts.auth !== false && !token) token = await login();
  try {
    return await rawRequest(path, { ...opts, token });
  } catch (e) {
    if (e.status === 401 && opts.auth !== false) {
      token = await login();
      return rawRequest(path, { ...opts, token });
    }
    throw e;
  }
}

module.exports = { request, login };
