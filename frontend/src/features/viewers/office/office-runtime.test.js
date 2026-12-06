import test from 'node:test';
import assert from 'node:assert/strict';
import {officeCacheKey, syncOfficeCacheKey, boundedCache, withTimeout} from './office-runtime.js';
test('same name/size/ZIP header with different content cannot reuse an Office conversion', async () => {
 const a = 'UEsDBAoAAAAAAAAAAAAAAAAAAAA1111', b = 'UEsDBAoAAAAAAAAAAAAAAAAAAAA2222';
 assert.notEqual(await officeCacheKey('a.docx', a), await officeCacheKey('a.docx', b));
 assert.equal(await officeCacheKey('a.docx', a), await officeCacheKey('a.docx', a));
 assert.notEqual(syncOfficeCacheKey('a.docx', a), syncOfficeCacheKey('a.docx', b));
 assert.equal(syncOfficeCacheKey('a.docx', a), syncOfficeCacheKey('a.docx', a));
 assert.equal(syncOfficeCacheKey('a.docx', ''), '');
});
test('Office cache key still works without crypto.subtle', async () => {
 const subtle = globalThis.crypto?.subtle;
 if (subtle) Object.defineProperty(globalThis.crypto, 'subtle', {configurable: true, value: undefined});
 try {
  const a = 'UEsDBAoAAAAAAAAAAAAAAAAAAAA1111', b = 'UEsDBAoAAAAAAAAAAAAAAAAAAAA2222';
  assert.notEqual(await officeCacheKey('a.xlsx', a), await officeCacheKey('a.xlsx', b));
  assert.equal(await officeCacheKey('a.xlsx', a), await officeCacheKey('a.xlsx', a));
 } finally {
  if (subtle) Object.defineProperty(globalThis.crypto, 'subtle', {configurable: true, value: subtle});
 }
});
test('conversion cache has a bounded LRU lifetime', () => {
 const cache = boundedCache(2); cache.set('a', 1); cache.set('b', 2); cache.get('a'); cache.set('c', 3);
 assert.equal(cache.get('b'), undefined); assert.equal(cache.get('a'), 1); assert.equal(cache.size, 2);
});
test('unresponsive converter rejects instead of hanging forever', async () => {
 await assert.rejects(withTimeout(new Promise(()=>{}), 5, 'timeout'), /timeout/);
});
