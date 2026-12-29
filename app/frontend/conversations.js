/* History UI shares the existing chat controller and never keeps a second transcript. */
(() => {
  'use strict';
  const list = $('history-list'), toggle = $('toggle-history');
  const welcome = $('messages').querySelector('.welcome')?.cloneNode(true);
  let rows = [], listSequence = 0, selectionSequence = 0;
  toggle.setAttribute('aria-controls', 'history-list');
  toggle.setAttribute('aria-expanded', 'false');
  list.setAttribute('aria-label', '历史对话');

  function setOpen(open) {
    list.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
    if (!open) listSequence++;
  }

  function syncBusy(state) {
    list.querySelectorAll('button').forEach(button => { button.disabled = state; });
  }

  function render() {
    list.replaceChildren(node('p', '打开历史对话继续学习，或整理对话名称。', 'conversation-history-hint'));
    if (!rows.length) list.append(node('p', '暂无历史对话', 'muted small'));
    for (const row of rows) {
      const card = node('article', undefined, 'conversation-history-row');
      card.dataset.conversationId = row.id;
      const open = node('button', undefined, 'conversation-open');
      open.dataset.action = 'open';
      if (row.id === conversation) open.setAttribute('aria-current', 'true');
      open.title = '打开对话：' + row.title;
      open.append(node('span', row.title, 'conversation-history-title'));
      const date = new Date(row.created_at);
      const stamp = Number.isNaN(date.getTime()) ? '' : date.toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
      open.append(node('small', `${stamp}${Number.isInteger(row.message_count) ? ' · ' + row.message_count + '条消息' : ''}`));
      open.onclick = () => load(row.id);
      const actions = node('div', undefined, 'conversation-actions');
      for (const [action, label, handler] of [['rename', '重命名', rename], ['delete', '删除', remove]]) {
        const button = node('button', label, 'secondary conversation-' + action);
        button.dataset.action = action;
        button.setAttribute('aria-label', label + '对话：' + row.title);
        button.onclick = () => { if (!busy) handler(row); };
        actions.append(button);
      }
      card.append(open, actions); list.append(card);
    }
    syncBusy(busy);
  }

  async function refreshHistory() {
    if (list.hidden) return;
    const sequence = ++listSequence;
    try {
      const data = await api('/conversations');
      if (sequence !== listSequence || list.hidden) return;
      rows = data.conversations; render();
    } catch (error) {
      if (sequence !== listSequence || list.hidden) return;
      list.replaceChildren(node('p', error.message, 'conversation-history-error'));
      const retry = node('button', '重新读取', 'secondary');
      retry.onclick = refreshHistory; retry.disabled = busy; list.append(retry);
    }
  }

  function reset({ clearDraft = false } = {}) {
    selectionSequence++;
    conversation = null;
    const blank = welcome ? welcome.cloneNode(true) : node('div', '带着一个问题开始', 'welcome');
    blank.querySelectorAll('[data-question]').forEach(button => {
      button.onclick = () => { $('question').value = button.dataset.question; $('question').focus(); };
    });
    $('messages').replaceChildren(blank); sources([]);
    if (clearDraft) $('question').value = '';
    if (!list.hidden) render();
  }

  function missing(id) {
    rows = rows.filter(row => row.id !== id);
    if (conversation === id) reset();
    else if (!list.hidden) render();
    refreshHistory(); refresh();
  }

  async function load(id) {
    if (busy) return;
    const sequence = ++selectionSequence;
    setBusy(true);
    try {
      const data = await api('/conversations/' + encodeURIComponent(id));
      if (sequence !== selectionSequence) return;
      if (!Array.isArray(data.messages)) throw Error('对话读取失败，请重试');
      conversation = id; $('messages').replaceChildren();
      for (const item of data.messages){
        const box=message(item.role,item.content,item.sources,item.status==='error',item.request_id||item.id);
        if(item.role==='assistant')showAnswerCost(box,item.scope);
        if(item.status==='unknown'||item.status==='pending')box.append(node('p','结果未确认，可能已产生费用。请勿重复发送。'));
      }
      const last = [...data.messages].reverse().find(item => item.role === 'assistant');
      sources(last?.sources || [],last?.request_id||last?.id); setOpen(false);
      $('question').focus();
    } catch (error) {
      if (sequence !== selectionSequence) return;
      if (error.status === 404) missing(id);
      toast(error.status === 404 ? '这段对话已被删除，历史列表已更新。' : error.message);
    } finally { setBusy(false); }
  }

  function modal(title, confirmText, danger = false) {
    if (document.querySelector('dialog.conversation-dialog[open]')) return null;
    const previous = document.activeElement;
    const dialog = node('dialog', undefined, 'conversation-dialog');
    dialog.setAttribute('aria-labelledby', 'conversation-dialog-heading');
    const form = node('form'), heading = node('h2', title);
    heading.id = 'conversation-dialog-heading';
    const body = node('div', undefined, 'conversation-dialog-body');
    const error = node('p', undefined, 'conversation-dialog-error');
    error.setAttribute('role', 'alert'); error.hidden = true;
    const actions = node('div', undefined, 'conversation-dialog-actions');
    const cancel = node('button', '取消', 'secondary'); cancel.type = 'button';
    const submit = node('button', confirmText, danger ? 'primary conversation-danger' : 'primary'); submit.type = 'submit';
    actions.append(cancel, submit); form.append(heading, body, error, actions); dialog.append(form);
    let pending = false;
    cancel.onclick = () => dialog.close();
    dialog.addEventListener('cancel', event => { if (pending) event.preventDefault(); });
    dialog.addEventListener('close', () => {
      dialog.remove();
      requestAnimationFrame(() => (previous?.isConnected ? previous : toggle).focus());
    });
    document.body.append(dialog); dialog.showModal();
    return { dialog, form, body, error,
      close: () => dialog.close(),
      pending(value) {
        pending = value;
        form.querySelectorAll('button,input').forEach(control => { control.disabled = value; });
        if (value) { error.hidden = true; error.textContent = ''; }
      },
      fail(message) { error.textContent = message; error.hidden = false; }
    };
  }

  function rename(row) {
    const view = modal('重命名对话', '保存名称'); if (!view) return;
    const label = node('label', '对话名称'); label.htmlFor = 'conversation-title-input';
    const input = node('input'); input.id = 'conversation-title-input'; input.type = 'text';
    input.maxLength = 80; input.required = true; input.value = row.title; input.autocomplete = 'off';
    view.body.append(label, input, node('p', '1至80字。后续提问会保留你设置的名称。', 'muted small'));
    input.focus(); input.select();
    view.form.onsubmit = async event => {
      event.preventDefault(); if (busy) return;
      const title = input.value.trim();
      if (!title) { view.fail('请输入对话名称'); input.focus(); return; }
      view.pending(true); setBusy(true);
      try {
        const data = await api('/conversations/' + encodeURIComponent(row.id) + '/title', { ...json({ title }), method: 'PUT' });
        rows = rows.map(item => item.id === row.id ? { ...item, title: data.conversation.title } : item);
        render(); view.close(); toast('对话名称已保存'); refreshHistory();
      } catch (error) {
        if (error.status === 404) { view.close(); missing(row.id); toast('这段对话已被删除，历史列表已更新。'); }
        else view.fail(error.message);
      } finally { setBusy(false); if (view.dialog.isConnected) { view.pending(false); input.focus(); } }
    };
  }

  function remove(row) {
    const view = modal('删除对话', '确认删除', true); if (!view) return;
    view.body.append(node('p', '确定删除“' + row.title + '”吗？', 'conversation-delete-title'));
    view.body.append(node('p', '这段对话的消息、引用和关联提问记录会被删除，当前提问统计随之更新。'));
    view.body.append(node('p', '资料、测评和笔记保留；已生成周报保留原快照。', 'muted small'));
    if (conversation === row.id) view.body.append(node('p', '当前对话的未发送输入也会清空。', 'muted small'));
    view.form.onsubmit = async event => {
      event.preventDefault(); if (busy) return;
      view.pending(true); setBusy(true);
      try {
        try { await api('/conversations/' + encodeURIComponent(row.id), { method: 'DELETE' }); }
        catch (error) { if (error.status !== 404) throw error; }
        rows = rows.filter(item => item.id !== row.id);
        if (conversation === row.id) reset({ clearDraft: true }); else render();
        view.close(); toast('对话已删除'); refreshHistory(); refresh();
      } catch (error) { view.fail(error.message); }
      finally { setBusy(false); if (view.dialog.isConnected) view.pending(false); }
    };
  }

  toggle.onclick = () => {
    if (busy) return;
    setOpen(list.hidden);
    if (!list.hidden) { list.replaceChildren(node('p', '正在读取历史对话…', 'muted small')); refreshHistory(); }
  };
  $('new-chat').onclick = () => {
    if (busy) return;
    reset(); setOpen(false); $('question').focus(); toast('已开始新对话；历史对话可继续查看');
  };
  window.ConversationHistory = { refresh: refreshHistory, setBusy: syncBusy, missing };
})();
