import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const source = await readFile(new URL('../../ui/pages/soporte.js', import.meta.url), 'utf8');
const support = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);

test('contact intent opens support as a general consultation', () => {
  const request = support.getInitialSupportRequest(new URLSearchParams('motivo=consulta_general'));

  assert.equal(request.reason, 'support');
  assert.equal(request.subject, 'Consulta general — MyManageRH');
  assert.equal(request.description, '');
});

test('demo intent opens a service request for the platform', () => {
  const request = support.getInitialSupportRequest(new URLSearchParams('motivo=solicitar_servicio'));

  assert.equal(request.reason, 'service');
  assert.equal(request.subject, 'Demostración de MyManageRH');
  assert.equal(request.budget, 'Plataforma');
  assert.match(request.description, /demostración/);
});

test('unknown support intents safely default to general support', () => {
  const request = support.getInitialSupportRequest(new URLSearchParams('motivo=unknown'));

  assert.equal(request.reason, 'support');
  assert.equal(request.subject, '');
});
