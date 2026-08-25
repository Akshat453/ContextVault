export function normalizeError(error, fallback = 'Something went wrong.') {
  if (!error) return fallback;
  if (typeof error === 'string') return error;
  if (error.message) return error.message;
  return fallback;
}

export function formatSearchError(error) {
  const message = normalizeError(error, 'Search failed.');
  if (/401|unauthorized/i.test(message)) return 'Your session expired. Please sign in again.';
  if (/offline|network/i.test(message)) return 'You appear to be offline or the backend is unreachable.';
  return message;
}
