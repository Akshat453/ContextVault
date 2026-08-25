export function createMessageRouter(handlers) {
  return (message, sender, sendResponse) => {
    const handler = handlers[message?.type];
    if (!handler) return false;
    Promise.resolve(handler(message.payload || {}, sender))
      .then((result) => sendResponse({ ok: true, data: result }))
      .catch((error) => sendResponse({ ok: false, error: error?.message || 'Unhandled extension error' }));
    return true;
  };
}
