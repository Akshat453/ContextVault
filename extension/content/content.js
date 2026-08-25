(async () => {
  const moduleUrl = chrome.runtime.getURL('content/selection.js');
  const { bootstrapContentSurface } = await import(moduleUrl);
  bootstrapContentSurface();
})();
