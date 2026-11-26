import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const docsSource = await readFile(new URL('../../ui/docs-content.js', import.meta.url), 'utf8');
const docsModule = await import(
  `data:text/javascript;base64,${Buffer.from(docsSource).toString('base64')}`
);
const constantsSource = await readFile(new URL('../../ui/constants.js', import.meta.url), 'utf8');
const configSource = await readFile(new URL('../../config.py', import.meta.url), 'utf8');
const version = constantsSource.match(/export const TOS_VERSION = "([^"]+)";/)[1];
const contentHash = constantsSource.match(/export const TOS_CONTENT_SHA256 = "([a-f0-9]{64})";/)[1];
const serverVersion = configSource.match(/TOS_VERSION = "([^"]+)"/)[1];
const serverContentHash = configSource.match(/TOS_CONTENT_SHA256 = "([a-f0-9]{64})"/)[1];

test('terms acceptance version and hash match the published terms content', () => {
  const terms = docsModule.docsContent.tos;
  const canonical = [
    terms.title,
    terms.version,
    terms.lastUpdated,
    terms.effectiveDate,
    terms.html.trim(),
  ].join('\n');
  const actualHash = createHash('sha256').update(canonical, 'utf8').digest('hex');

  assert.equal(terms.version, version);
  assert.equal(actualHash, contentHash);
  assert.equal(serverVersion, version);
  assert.equal(serverContentHash, contentHash);
});
