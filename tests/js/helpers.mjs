import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { JSDOM } from 'jsdom';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
export const ROOT_DIR = path.resolve(__dirname, '..', '..');

export function createDomEnv({
  html = '<!DOCTYPE html><html><body></body></html>',
  url = 'http://127.0.0.1/',
  globals = {},
  fetchHandler = null,
  preInit = null,
} = {}) {
  const dom = new JSDOM(html, {
    runScripts: 'outside-only',
    url,
    pretendToBeVisual: true,
  });
  const { window } = dom;
  const fetchCalls = [];

  const mockFetch = async (targetUrl, options = {}) => {
    const bodyText = options.body ?? '';
    let parsedBody = null;
    try {
      parsedBody = bodyText ? JSON.parse(bodyText) : null;
    } catch (_) {
      parsedBody = bodyText;
    }
    const call = { url: targetUrl, options, body: parsedBody };
    fetchCalls.push(call);

    if (typeof fetchHandler === 'function') {
      const custom = await fetchHandler(call);
      if (custom) return custom;
    }
    return {
      ok: true,
      status: 200,
      async json() {
        return {
          success: true,
          id: fetchCalls.length,
          event_id: parsedBody?.event_id,
        };
      },
    };
  };

  window.fetch = mockFetch;
  window.console.debug = () => {};
  window.console.warn = () => {};
  Object.assign(window, globals);
  if (typeof preInit === 'function') {
    preInit(window);
  }

  const loadScript = (relPath) => {
    const src = fs.readFileSync(path.join(ROOT_DIR, relPath), 'utf8');
    window.eval(src);
  };

  const waitDomReady = () => {
    if (window.document.readyState !== 'loading') {
      return Promise.resolve();
    }
    return new Promise((resolve) => {
      window.document.addEventListener('DOMContentLoaded', () => resolve(), { once: true });
    });
  };

  const cleanup = () => {
    dom.window.close();
  };

  return { dom, window, fetchCalls, loadScript, waitDomReady, cleanup };
}

export function flushMicrotasks(ticks = 6) {
  let p = Promise.resolve();
  for (let i = 0; i < ticks; i += 1) {
    p = p.then(() => new Promise((resolve) => setTimeout(resolve, 0)));
  }
  return p;
}
