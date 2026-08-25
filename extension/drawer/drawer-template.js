export function buildDrawerMarkup() {
  return `
    <div class="ksd-shell">
      <div class="ksd-header">
        <div>
          <div class="ksd-eyebrow">KnowledgeSearch</div>
          <div class="ksd-title">Search your internal knowledge base</div>
        </div>
        <button class="ksd-close" data-action="close" aria-label="Close search drawer">×</button>
      </div>
      <div class="ksd-auth-banner" data-role="auth-banner"></div>
      <form class="ksd-search-form" data-role="search-form">
        <textarea class="ksd-input" data-role="query-input" rows="3" placeholder="Highlight text or type a question..."></textarea>
        <div class="ksd-actions">
          <button class="ksd-button primary" type="submit">Search</button>
          <button class="ksd-button secondary" type="button" data-action="sign-in">Sign In</button>
        </div>
      </form>
      <div class="ksd-meta-row">
        <span data-role="status"></span>
        <span data-role="user"></span>
      </div>
      <div class="ksd-content" data-role="content">
        <div class="ksd-empty">Select text on the page or enter a query to start.</div>
      </div>
    </div>
  `;
}
