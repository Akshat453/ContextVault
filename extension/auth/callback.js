chrome.runtime.sendMessage({
  type: 'AUTH_CALLBACK_PAGE_LOADED',
  payload: {
    href: window.location.href,
  },
});
window.close();
