/* A quiet header action: settings stay on this device, outside navigation. */
(() => {
  'use strict';
  const trigger = document.getElementById('api-settings-open');
  if (!trigger) return;
  trigger.setAttribute('aria-haspopup', 'dialog');
  trigger.setAttribute('aria-controls', 'api-settings-dialog');
  const make = (tag, text, className) => {
    const item = document.createElement(tag);
    if (text !== undefined) item.textContent = text;
    if (className) item.className = className;
    return item;
  };
  const dialog = make('dialog', undefined, 'api-settings-dialog');
  dialog.id = 'api-settings-dialog';
  dialog.setAttribute('aria-labelledby', 'api-settings-title');
  dialog.setAttribute('aria-describedby', 'api-settings-description');
  const form = make('form');
  const heading = make('div', undefined, 'api-settings-heading');
  const title = make('h2', 'API 设置'); title.id = 'api-settings-title';
  const close = make('button', '×', 'api-settings-close');
  close.type = 'button'; close.setAttribute('aria-label', '关闭 API 设置');
  heading.append(title, close);
  const description = make('p', '在线问答、出题和简答评分使用这里的服务。仅检索原文和生成周报无需配置。', 'api-settings-description');
  description.id = 'api-settings-description';
  const status = make('p', '', 'api-settings-status');
  status.setAttribute('role', 'status');
  const field = (label, id, type, help) => {
    const wrap = make('div', undefined, 'api-settings-field');
    const caption = make('label', label); caption.htmlFor = id;
    const input = make('input'); input.id = id; input.type = type;
    input.autocomplete = 'off'; input.spellcheck = false;
    input.setAttribute('autocapitalize', 'none');
    const hint = make('small', help); hint.id = id + '-help';
    input.setAttribute('aria-describedby', hint.id);
    wrap.append(caption, input, hint);
    return { wrap, input, hint };
  };
  const key = field('API Key', 'api-settings-key', 'password', '密钥只保存在本机。留空可保留已保存的密钥。');
  key.input.autocomplete = 'new-password';
  key.input.maxLength = 512;
  const advanced = make('details', undefined, 'api-settings-advanced');
  advanced.append(make('summary', '高级设置'));
  const url = field('API 地址', 'api-settings-base-url', 'url', '默认使用 DeepSeek；兼容接口填写到 /v1 等前缀，不包含 /chat/completions。');
  url.input.maxLength = 500; url.input.required = true;
  const model = field('模型名称', 'api-settings-model', 'text', '填写服务商提供的模型名称。');
  model.input.maxLength = 128; model.input.required = true;
  advanced.append(url.wrap, model.wrap);
  const endpoint = make('label', undefined, 'api-settings-endpoint'); endpoint.hidden = true;
  const confirm = make('input'); confirm.type = 'checkbox'; confirm.id = 'api-settings-confirm-endpoint';
  const endpointText = make('span'); endpoint.append(confirm, endpointText);
  const environment = make('p', '', 'api-settings-environment'); environment.hidden = true;
  const privacy = make('p', '保存后对下一次请求生效，不会自动发起模型调用。', 'api-settings-privacy');
  const error = make('p', '', 'api-settings-error'); error.id = 'api-settings-error';
  error.hidden = true; error.setAttribute('role', 'alert');
  const retry = make('button', '重新读取', 'secondary api-settings-retry'); retry.type = 'button'; retry.hidden = true;
  const actions = make('div', undefined, 'api-settings-actions');
  const cancel = make('button', '取消', 'secondary'); cancel.type = 'button';
  const save = make('button', '保存设置', 'primary'); save.id = 'api-settings-save'; save.type = 'submit';
  actions.append(cancel, save);
  form.append(heading, description, status, key.wrap, advanced, endpoint, environment, privacy, error, retry, LocalCheck.help(), actions);
  dialog.append(form); document.body.append(dialog);
  let settings = null, loading = false, pending = false, sequence = 0;

  function showError(message) {
    error.textContent = message; error.hidden = false;
  }
  function syncControls() {
    const locked = settings?.locked_fields || [];
    for (const [name, input] of [['api_key', key.input], ['base_url', url.input], ['model', model.input]]) {
      input.disabled = loading || pending || !settings || locked.includes(name);
    }
    save.disabled = loading || pending || !settings || locked.length === 3;
    confirm.disabled = pending || loading;
    cancel.disabled = close.disabled = pending;
    retry.disabled = loading || pending;
    save.textContent = pending ? '保存中…' : '保存设置';
    form.setAttribute('aria-busy', String(loading || pending));
  }
  function origin(value) {
    try { return new URL(value).origin; } catch (_) { return null; }
  }
  function changedEndpoint() {
    const proposed = origin(url.input.value.trim());
    return !!(settings && proposed && proposed !== origin(settings.base_url));
  }
  function endpointHint() {
    const changed = changedEndpoint();
    endpoint.hidden = !changed;
    if (changed) {
      endpointText.textContent = `我确认将 API Key 和请求内容发送到 ${origin(url.input.value.trim())}`;
    } else {
      confirm.checked = false;
    }
  }
  async function request(method, payload) {
    const response = await fetch('/api/settings/llm', {
      method, cache: 'no-store', credentials: 'same-origin',
      headers: pageHeaders(payload === undefined ? {} : { 'Content-Type': 'application/json' }),
      body: payload === undefined ? undefined : JSON.stringify(payload)
    });
    const data = await response.json();
    if (!response.ok) throw Error(data.error || 'API 设置暂时无法保存，请重试');
    if (!data.settings || typeof data.settings.configured !== 'boolean') throw Error('API 设置读取失败，请重试');
    return data.settings;
  }
  async function load() {
    const ticket = ++sequence;
    settings = null; loading = true;
    error.hidden = retry.hidden = true;
    status.textContent = '正在读取本机配置…'; key.input.value = '';
    url.input.value = model.input.value = ''; environment.hidden = endpoint.hidden = true;
    confirm.checked = false; syncControls();
    try {
      const value = await request('GET');
      if (ticket !== sequence || !dialog.open) return;
      settings = value;
      status.textContent = value.configured ? '已保存 · 密钥不会在页面回显' : '尚未配置 API Key';
      if (value.storage === 'windows-user') {
        key.hint.textContent = '密钥由当前 Windows 账号在本机加密保存。留空保留原密钥。';
        privacy.textContent = '保存不会调用模型。确认发送后，模型服务商可能向你的 API 账户收费。';
      }
      key.input.placeholder = value.configured ? '留空保留；填写则替换' : '粘贴你的 API Key';
      url.input.value = value.base_url; model.input.value = value.model;
      const locked = value.locked_fields || [];
      const labels = { api_key: 'API Key', base_url: 'API 地址', model: '模型名称' };
      environment.hidden = !locked.length;
      environment.textContent = locked.length ? `${locked.map(name => labels[name]).join('、')}由系统环境变量控制，请在系统中修改后重启。` : '';
      if (value.configuration_error) {
        advanced.open = true;
        showError('已有 API 地址或模型名称格式无效，请检查高级设置。');
      }
    } catch (failure) {
      if (ticket !== sequence || !dialog.open) return;
      status.textContent = '配置读取失败'; retry.hidden = false; showError(failure.message);
    } finally {
      if (ticket === sequence) { loading = false; syncControls(); }
    }
  }
  function dismiss() { if (!pending) dialog.close(); }
  trigger.addEventListener('click', () => {
    if (dialog.open) return;
    advanced.open = false; dialog.showModal(); load();
  });
  retry.onclick = load; cancel.onclick = close.onclick = dismiss;
  url.input.addEventListener('input', () => { confirm.checked = false; endpointHint(); });
  dialog.addEventListener('cancel', event => { if (pending) event.preventDefault(); });
  dialog.addEventListener('close', () => {
    sequence++; key.input.value = ''; confirm.checked = false;
    settings = null; loading = false; trigger.focus();
  });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (pending || loading || !settings) return;
    error.hidden = true; endpointHint();
    if (changedEndpoint() && !confirm.checked) {
      showError('请先确认新的 API 服务地址。'); confirm.focus(); return;
    }
    const payload = {};
    if (!key.input.disabled && key.input.value.trim()) payload.api_key = key.input.value.trim();
    if (!url.input.disabled) payload.base_url = url.input.value.trim();
    if (!model.input.disabled) payload.model = model.input.value.trim();
    if (changedEndpoint()) payload.confirm_endpoint = confirm.checked;
    pending = true; syncControls();
    try {
      const saved = await request('PUT', payload);
      const receiverChanged = saved.base_url !== settings.base_url || saved.model !== settings.model;
      key.input.value = ''; settings = saved;
      document.dispatchEvent(new CustomEvent('zhixu:api-settings-saved', { detail: { configured: saved.configured, receiverChanged } }));
      if (typeof refresh === 'function') Promise.resolve(refresh()).catch(() => {});
      if (typeof toast === 'function') toast('API 设置已保存，下一次请求即刻生效。');
      pending = false; dialog.close();
    } catch (failure) {
      showError(failure.message); // Retain this unsaved input only for an explicit retry.
    } finally { pending = false; syncControls(); }
  });
})();
