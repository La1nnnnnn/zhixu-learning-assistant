/* The optional local ranking control lives inside the existing quiet gear. */
(() => {
  'use strict';
  const dialog = document.getElementById('api-settings-dialog');
  const advanced = dialog?.querySelector('.api-settings-advanced');
  const trigger = document.getElementById('api-settings-open');
  if (!advanced || !trigger) return;
  const section = document.createElement('div');
  section.className = 'rerank-settings';
  const label = document.createElement('label');
  const toggle = document.createElement('input');
  toggle.type = 'checkbox'; toggle.id = 'rerank-enabled'; toggle.disabled = true;
  label.append(toggle, document.createTextNode('启用本地重排序'));
  const hint = document.createElement('small');
  hint.textContent = '再次比较问题与资料的相关性；关闭后使用原有向量排序。';
  const status = document.createElement('p');
  status.setAttribute('role', 'status'); status.setAttribute('aria-live', 'polite');
  const save = document.createElement('button');
  save.type = 'button'; save.className = 'secondary'; save.textContent = '保存重排设置'; save.disabled = true;
  section.append(label, hint, status, save); advanced.append(section);
  let settings = null, pending = false, sequence = 0;
  async function request(method, payload) {
    const response = await fetch('/api/settings/retrieval', {
      method, cache: 'no-store', credentials: 'same-origin',
      headers: pageHeaders(payload === undefined ? {} : { 'Content-Type': 'application/json' }),
      body: payload === undefined ? undefined : JSON.stringify(payload)
    });
    const data = await response.json();
    if (!response.ok) throw Error(data.error || '重排设置暂时不可用，请重试');
    if (!data.settings || typeof data.settings.enabled !== 'boolean') throw Error('重排设置读取失败');
    return data.settings;
  }
  function render(value) {
    settings = value; toggle.checked = value.enabled;
    toggle.disabled = save.disabled = value.locked || pending;
    status.textContent = value.locked ? '此设置由系统环境变量控制。' :
      !value.enabled ? '已关闭 · 使用原有向量排序。' :
      !value.available ? '重排模型未就绪，当前自动使用向量排序。' :
      ['unavailable', 'timeout'].includes(value.last_status) ? '重排暂不可用，当前自动使用向量排序。' :
      '已开启 · 本机离线运行，首次查询需要加载模型。';
  }
  trigger.addEventListener('click', async () => {
    const ticket = ++sequence;
    toggle.disabled = save.disabled = true; status.textContent = '正在读取重排设置…';
    try {
      const value = await request('GET');
      if (ticket === sequence && dialog.open) render(value);
    } catch (failure) {
      if (ticket === sequence && dialog.open) status.textContent = failure.message;
    }
  });
  save.addEventListener('click', async () => {
    if (pending || !settings) return;
    pending = true; toggle.disabled = save.disabled = true; status.textContent = '正在保存…';
    try {
      const value = await request('PUT', { rerank_enabled: toggle.checked });
      pending = false; render(value);
      if (typeof toast === 'function') toast('重排设置已保存，下一次查询生效。');
    } catch (failure) {
      pending = false; toggle.disabled = save.disabled = settings.locked; status.textContent = failure.message;
    }
  });
  dialog.addEventListener('close', () => { sequence++; });
})();
