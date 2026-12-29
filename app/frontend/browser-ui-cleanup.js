// This app has no Suno login flow. Hide only the known userscript panel.
(() => {
  'use strict';

  function checkHost(host) {
    if (host.nodeType !== Node.ELEMENT_NODE || !host.shadowRoot) return;
    const root = host.shadowRoot;
    const title = root.querySelector('.head b')?.textContent || '';
    const action = root.querySelector('.sync')?.textContent || '';
    if (root.querySelector('.card') && title.includes('登录同步助手') && /suno/i.test(action)) {
      // Keep it connected: the userscript remounts disconnected panels.
      host.setAttribute('data-zhixu-hidden-panel', 'suno-login');
    }
  }

  const observer = new MutationObserver(records => {
    for (const record of records) {
      for (const added of record.addedNodes) checkHost(added);
    }
  });
  observer.observe(document.documentElement, { childList: true, subtree: true });
  document.querySelectorAll('*').forEach(checkHost);
})();
