import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const source = await readFile(new URL('../../ui/common.js', import.meta.url), 'utf8');
const common = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);

test('known authentication codes are shown as clear Spanish messages', () => {
  assert.equal(
    common.formatErrorMessage({ body: { detail: 'credenciales_invalidas' }, status: 401 }),
    'El usuario o la contraseña no son correctos.',
  );
  assert.equal(
    common.formatErrorMessage({ body: { detail: 'invalid_credentials' }, status: 401 }),
    'El usuario o la contraseña no son correctos.',
  );
});

test('validation details are converted to a field-specific message', () => {
  const error = {
    body: {
      detail: [{ loc: ['body', 'clave'], type: 'string_too_short' }],
    },
    status: 400,
    url: '/api/auth/login-empresa',
  };

  assert.equal(
    common.formatErrorMessage(error),
    'La clave de acceso debe tener al menos 8 caracteres.',
  );
});

test('technical codes, server traces and URLs are not shown to users', () => {
  assert.equal(
    common.formatErrorMessage({
      body: { detail: 'kms_unavailable_encryption_failed' },
      status: 503,
      url: '/api/signatures/user/upload-sign',
    }),
    'El servicio está temporalmente no disponible. Intentá nuevamente en unos minutos.',
  );
  assert.equal(
    common.formatErrorMessage(new TypeError('Failed to fetch')),
    'No se pudo completar la operación. Intentá nuevamente.',
  );
  assert.equal(
    common.formatErrorMessage('Error al guardar la firma: invalid_credentials'),
    'El usuario o la contraseña no son correctos.',
  );
  assert.equal(
    common.formatErrorMessage({ status: 502, message: '<html><body>Bad Gateway</body></html>' }),
    'El servicio está temporalmente no disponible. Intentá nuevamente en unos minutos.',
  );
  assert.equal(
    common.formatErrorMessage('Error al llamar /api/auth/me'),
    'No se pudo completar la operación. Intentá nuevamente.',
  );
});

test('inline errors show the translated message without an endpoint URL', () => {
  const previousDocument = globalThis.document;
  const previousConsoleError = console.error;
  globalThis.document = {
    createElement() {
      return {
        children: [],
        setAttribute() {},
        appendChild(child) {
          this.children.push(child);
        },
      };
    },
  };
  console.error = () => {};
  const target = {
    children: [],
    innerHTML: '',
    appendChild(child) {
      this.children.push(child);
    },
  };

  try {
    common.showError(target, {
      body: { detail: [{ loc: ['body', 'clave'], type: 'string_too_short' }] },
      status: 400,
      url: '/api/auth/login-empresa',
    });

    assert.equal(target.children[0].children.length, 1);
    assert.equal(
      target.children[0].children[0].textContent,
      'La clave de acceso debe tener al menos 8 caracteres.',
    );
  } finally {
    if (previousDocument === undefined) delete globalThis.document;
    else globalThis.document = previousDocument;
    console.error = previousConsoleError;
  }
});

test('plain user-facing messages remain unchanged', () => {
  assert.equal(
    common.formatErrorMessage('Ingresá tu clave corporativa.'),
    'Ingresá tu clave corporativa.',
  );
});
