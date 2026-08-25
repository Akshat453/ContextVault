import { clearSession, getSession, saveSession } from '../storage/session-store.js';

export const tokenStore = {
  getSession,
  saveSession,
  clearSession,
};
