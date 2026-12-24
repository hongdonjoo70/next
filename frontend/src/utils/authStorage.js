import { clearAssistantChatSessions } from './assistantChatStorage.js';

const ACCESS_TOKEN_KEY = 'access_token';
const LEAVE_TS_KEY = 'portal_page_left_at';
const LEAVE_HIST_KEY = 'portal_page_left_hist_len';
const SAME_ORIGIN_NAV_GRACE_MS = 2000;

export function getStoredToken() {
  try {
    return sessionStorage.getItem(ACCESS_TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token) {
  try {
    sessionStorage.setItem(ACCESS_TOKEN_KEY, token);
    sessionStorage.removeItem(LEAVE_TS_KEY);
    sessionStorage.removeItem(LEAVE_HIST_KEY);
    localStorage.setItem(ACCESS_TOKEN_KEY, token);
  } catch {
    // ignore storage quota errors
  }
}

export function clearStoredToken() {
  try {
    sessionStorage.removeItem(ACCESS_TOKEN_KEY);
    sessionStorage.removeItem(LEAVE_TS_KEY);
    sessionStorage.removeItem(LEAVE_HIST_KEY);
    localStorage.removeItem(ACCESS_TOKEN_KEY);
    clearAssistantChatSessions();
  } catch {
    // ignore
  }
}

/**
 * Called on `pagehide` (fires after `beforeunload`, so usage keepalive beacons
 * have already read the token). Immediately clears persistent `localStorage`
 * and records exit metadata so leaving the site or closing the tab logs out.
 */
export function markPageExit() {
  try {
    localStorage.removeItem(ACCESS_TOKEN_KEY);
    if (sessionStorage.getItem(ACCESS_TOKEN_KEY)) {
      sessionStorage.setItem(LEAVE_TS_KEY, String(Date.now()));
      sessionStorage.setItem(LEAVE_HIST_KEY, String(window.history.length));
    }
  } catch {
    // ignore
  }
}

/**
 * Evaluates on page startup whether the existing tab session should continue
 * (same-page reload or immediate same-origin route load) or be automatically
 * logged out (tab closed & reopened, new tab, external site leave, back/forward).
 */
export function restoreOrClearSessionOnBoot() {
  try {
    const token = sessionStorage.getItem(ACCESS_TOKEN_KEY);
    if (!token) {
      // Fresh tab or reopened browser: never trust stale localStorage token
      clearStoredToken();
      return null;
    }

    const leftAtRaw = sessionStorage.getItem(LEAVE_TS_KEY);
    const leftHistRaw = sessionStorage.getItem(LEAVE_HIST_KEY);
    sessionStorage.removeItem(LEAVE_TS_KEY);
    sessionStorage.removeItem(LEAVE_HIST_KEY);

    if (!leftAtRaw) {
      localStorage.setItem(ACCESS_TOKEN_KEY, token);
      return token;
    }

    const navEntry =
      typeof performance !== 'undefined' && performance.getEntriesByType
        ? performance.getEntriesByType('navigation')?.[0]
        : null;
    const navType = navEntry?.type || 'navigate';

    // Explicit same-page refresh (F5 / reload): preserve session
    if (navType === 'reload') {
      localStorage.setItem(ACCESS_TOKEN_KEY, token);
      return token;
    }

    // Returning via Back/Forward after leaving the page -> auto logout
    if (navType === 'back_forward') {
      clearStoredToken();
      return null;
    }

    // Returning from an external origin referrer -> auto logout
    if (document.referrer) {
      try {
        const refOrigin = new URL(document.referrer).origin;
        if (refOrigin !== window.location.origin) {
          clearStoredToken();
          return null;
        }
      } catch {
        clearStoredToken();
        return null;
      }
    }

    const leftAt = Number(leftAtRaw) || 0;
    const leftHist = Number(leftHistRaw) || 0;
    const elapsedMs = leftAt ? Date.now() - leftAt : Number.MAX_SAFE_INTEGER;
    const historyDelta = leftHist ? window.history.length - leftHist : 0;

    // Navigated away to another page (history jumped >= 2 steps or left > 2s) -> auto logout
    if (historyDelta > 1 || elapsedMs > SAME_ORIGIN_NAV_GRACE_MS) {
      clearStoredToken();
      return null;
    }

    // Immediate direct same-origin route entry within the same tab
    localStorage.setItem(ACCESS_TOKEN_KEY, token);
    return token;
  } catch {
    clearStoredToken();
    return null;
  }
}
