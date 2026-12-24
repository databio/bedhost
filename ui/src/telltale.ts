// Telltale (error reports and feedback notes) for the website. The package is copied into ./vendor/telltale by
// telltale's scripts/vendor.sh; never edit it there.
//
// It reports what the page itself gets wrong (a script error, a request that got no answer, a page that crashed)
// and sends the notes people write in the feedback dialog. It never sends a real URL or a search: paths become
// route patterns. API answers of 4xx and 5xx are not reported from here, because the server records them itself.
// A server with telltale off answers 404 or 405, and the report is dropped.
import * as tt from './vendor/telltale/telltale-core.js';

/** sendFeedback rejects with an Error whose `status` is the HTTP status (0: no answer). */
export { errDetail, report, sendFeedback, setRoute } from './vendor/telltale/telltale-core.js';

/** Start telltale and the page's own error listeners. Call once, before React renders. */
export const initTelltale = () => {
  tt.init({ endpoint: import.meta.env.VITE_API_BASE || '/v1', release: import.meta.env.VITE_RELEASE || 'dev' });
  window.addEventListener('error', (e) =>
    tt.report('js_error', { message: e.error?.message || e.message, detail: tt.errDetail(e.error) }),
  );
  window.addEventListener('unhandledrejection', (e) =>
    tt.report('unhandled_rejection', {
      message: e.reason?.message || String(e.reason),
      detail: tt.errDetail(e.reason),
    }),
  );
  // Send what is queued when the tab is hidden or closed.
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') tt.flush();
  });
};

/** Report an API call that got no answer at all. */
export const reportRequestFailed = (method: string, url: string) => {
  tt.report('fetch_failed', { message: `${method.toUpperCase()} request failed`, route: tt.routeOf(url) });
};
