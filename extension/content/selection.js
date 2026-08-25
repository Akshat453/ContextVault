import { MESSAGE_TYPES, TOOLTIP_ID } from '../shared/constants.js';
import { sendRuntimeMessage } from '../messaging/messages.js';

let hideTooltipTimer = null;

function createTooltip() {
  let tooltip = document.getElementById(TOOLTIP_ID);
  if (tooltip) return tooltip;

  tooltip = document.createElement('button');
  tooltip.id = TOOLTIP_ID;
  tooltip.textContent = 'Search KB';
  Object.assign(tooltip.style, {
    position: 'absolute',
    zIndex: '2147483646',
    display: 'none',
    padding: '8px 12px',
    borderRadius: '999px',
    border: 'none',
    background: '#0f172a',
    color: '#f8fafc',
    fontSize: '12px',
    fontWeight: '700',
    boxShadow: '0 12px 30px rgba(15, 23, 42, 0.35)',
    cursor: 'pointer',
  });
  tooltip.addEventListener('click', async () => {
    const selection = window.getSelection()?.toString().trim() || '';
    const payload = {
      query: selection,
      selectedText: selection,
      source: 'tooltip',
      pageUrl: window.location.href,
      pageTitle: document.title,
    };
    await sendRuntimeMessage(MESSAGE_TYPES.SET_SEARCH_CONTEXT, payload);
    chrome.runtime.sendMessage({ type: MESSAGE_TYPES.OPEN_DRAWER, payload });
    hideTooltip(tooltip);
  });
  document.body.appendChild(tooltip);
  return tooltip;
}

function positionTooltip(tooltip, range) {
  const rect = range.getBoundingClientRect();
  tooltip.style.left = `${window.scrollX + rect.left}px`;
  tooltip.style.top = `${window.scrollY + rect.bottom + 8}px`;
  tooltip.style.display = 'inline-flex';
  tooltip.style.alignItems = 'center';
  tooltip.style.justifyContent = 'center';
}

function hideTooltip(tooltip) {
  if (!tooltip) return;
  tooltip.style.display = 'none';
}

export async function bootstrapContentSurface() {
  const tooltip = createTooltip();
  const drawerModule = await import(chrome.runtime.getURL('drawer/drawer.js'));
  const drawer = drawerModule.createDrawer();

  document.addEventListener('mouseup', async () => {
    const selection = window.getSelection();
    const text = selection?.toString().trim() || '';
    if (!selection || !text || selection.rangeCount === 0) {
      hideTooltip(tooltip);
      return;
    }
    positionTooltip(tooltip, selection.getRangeAt(0));
    clearTimeout(hideTooltipTimer);
    hideTooltipTimer = setTimeout(() => hideTooltip(tooltip), 3000);
    await sendRuntimeMessage(MESSAGE_TYPES.SET_SEARCH_CONTEXT, {
      query: text,
      selectedText: text,
      source: 'selection',
      pageUrl: window.location.href,
      pageTitle: document.title,
    });
  });

  chrome.runtime.onMessage.addListener((message) => {
    if (message?.type === MESSAGE_TYPES.OPEN_DRAWER) {
      drawer.open(message.payload || {});
    }
    if (message?.type === MESSAGE_TYPES.CLOSE_DRAWER) {
      drawer.close();
    }
  });
}
