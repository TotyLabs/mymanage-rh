import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const source = (await readFile(new URL('../../ui/layout.js', import.meta.url), 'utf8'))
  .replace(
    /^import .*?;\s*/m,
    'const logoutSession = (...args) => globalThis.__layoutLogoutSession(...args);\n' +
      'const showToast = (...args) => globalThis.__layoutShowToast(...args);\n',
  );
const layout = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);

function createRoot(route) {
  let html = '';
  return {
    querySelector(selector) {
      if (selector === '#page') {
        return {
          innerHTML: '<article id="server-rendered">Contenido disponible</article>',
          dataset: { prerenderedRoute: route },
        };
      }
      return null;
    },
    set innerHTML(value) {
      html = value;
    },
    get html() {
      return html;
    },
  };
}

test('layout keeps prerendered content when it matches the requested route', () => {
  const previousLocation = globalThis.location;
  globalThis.location = { hash: '', pathname: '/ui/', search: '' };
  const root = createRoot('#/');

  try {
    layout.renderLayout(root);
  } finally {
    if (previousLocation === undefined) delete globalThis.location;
    else globalThis.location = previousLocation;
  }

  assert.match(root.html, /data-prerendered-route="#\/"/);
  assert.match(root.html, /<article id="server-rendered">Contenido disponible<\/article>/);
  assert.match(root.html, /class="route-progress"/);
});

test('layout drops the landing prerender when another route was requested', () => {
  const previousLocation = globalThis.location;
  globalThis.location = { hash: '#/select-role', pathname: '/ui/', search: '' };
  const root = createRoot('#/');

  try {
    layout.renderLayout(root);
  } finally {
    if (previousLocation === undefined) delete globalThis.location;
    else globalThis.location = previousLocation;
  }

  assert.doesNotMatch(root.html, /data-prerendered-route/);
  assert.doesNotMatch(root.html, /server-rendered/);
});

test('layout maps a clean legal URL to its prerendered documentation route', () => {
  const previousLocation = globalThis.location;
  globalThis.location = { hash: '', pathname: '/terminos-y-condiciones', search: '' };
  const root = createRoot('#/documentacion?docId=tos');

  try {
    layout.renderLayout(root);
  } finally {
    if (previousLocation === undefined) delete globalThis.location;
    else globalThis.location = previousLocation;
  }

  assert.match(root.html, /data-prerendered-route="#\/documentacion\?docId=tos"/);
  assert.match(root.html, /server-rendered/);
  assert.match(root.html, /src="\/ui\/assets\/logo\/logo-horizontal\.svg"/);
  assert.doesNotMatch(root.html, /src="\.\/assets\/logo\/logo-horizontal\.svg"/);
});

test('logout navigates to the public route without reloading the UI', async () => {
  const previousLocation = globalThis.location;
  const previousLogoutSession = globalThis.__layoutLogoutSession;
  const previousShowToast = globalThis.__layoutShowToast;
  let reloadCount = 0;
  let logoutCount = 0;
  globalThis.location = {
    hash: '#/empresa/dashboard',
    reload() {
      reloadCount += 1;
    },
  };
  globalThis.__layoutLogoutSession = async () => {
    logoutCount += 1;
  };
  globalThis.__layoutShowToast = () => {};

  try {
    await layout.logoutAndReturnHome();

    assert.equal(logoutCount, 1);
    assert.equal(globalThis.location.hash, '#/select-role');
    assert.equal(reloadCount, 0);
  } finally {
    if (previousLocation === undefined) delete globalThis.location;
    else globalThis.location = previousLocation;
    if (previousLogoutSession === undefined) delete globalThis.__layoutLogoutSession;
    else globalThis.__layoutLogoutSession = previousLogoutSession;
    if (previousShowToast === undefined) delete globalThis.__layoutShowToast;
    else globalThis.__layoutShowToast = previousShowToast;
  }
});
