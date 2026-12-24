import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createDomEnv } from './helpers.mjs';

function createRendererEnv() {
  const env = createDomEnv({ html: '<!DOCTYPE html><html><body><div id="out"></div></body></html>' });
  env.loadScript('static/admin_shell.js');
  return env;
}

test('IGSafeMarkdown neutralizes script, img onerror, and javascript links as inert text', () => {
  const env = createRendererEnv();
  try {
    const out = env.window.document.getElementById('out');
    env.window.IGSafeMarkdown.render(
      out,
      '<script>window.__xss=1</script>\n<img src=x onerror=alert(1)>\n[點我](javascript:alert(1))'
    );
    assert.equal(out.querySelectorAll('script, img, a, iframe').length, 0);
    assert.equal(env.window.__xss, undefined);
    assert.ok(out.textContent.includes('<script>window.__xss=1</script>'));
    assert.ok(out.textContent.includes('<img src=x onerror=alert(1)>'));
    assert.ok(out.textContent.includes('javascript:alert(1)'));
  } finally {
    env.cleanup();
  }
});

test('IGSafeMarkdown renders headings, bold, inline code, lists, and normalizes LaTeX arrows', () => {
  const env = createRendererEnv();
  try {
    const out = env.window.document.getElementById('out');
    env.window.IGSafeMarkdown.render(
      out,
      '## 統計摘要\n- **重點** 與 `visible_ms`\n- 流程 A $\\rightarrow$ B\n1. 第一步\n2. 第二步'
    );
    assert.equal(out.querySelectorAll('.ig-md-heading').length, 1);
    assert.equal(out.querySelector('.ig-md-heading').textContent, '統計摘要');
    assert.equal(out.querySelector('strong').textContent, '重點');
    assert.equal(out.querySelector('code.ig-md-code').textContent, 'visible_ms');
    assert.equal(out.querySelectorAll('ul.ig-md-list li').length, 2);
    assert.equal(out.querySelectorAll('ol.ig-md-list li').length, 2);
    assert.ok(out.textContent.includes('流程 A → B'));
  } finally {
    env.cleanup();
  }
});
