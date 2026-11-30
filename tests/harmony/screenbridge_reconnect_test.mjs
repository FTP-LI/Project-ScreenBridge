import assert from 'node:assert/strict';
import { test } from 'node:test';
import { AccessoryReconnect } from '../../apps/harmony/screenbridge/entry/src/main/ets/reconnect.ts';

test('late attachment starts once and replug waits for previous async cleanup', () => {
  const session = new AccessoryReconnect();
  assert.equal(session.observe(false), 'wait');
  assert.equal(session.observe(true), 'start');
  assert.equal(session.observe(true), 'wait');
  assert.equal(session.observe(false), 'stop');
  assert.equal(session.observe(true), 'wait');
  assert.equal(session.finish(), 'start');
  assert.equal(session.observe(true), 'wait');
});

test('stop cancels pending restart and a rejected attempt waits for a new attachment', () => {
  const session = new AccessoryReconnect();
  assert.equal(session.observe(true), 'start');
  assert.equal(session.finish(), 'wait');
  assert.equal(session.observe(true), 'wait');
  assert.equal(session.observe(false), 'wait');
  assert.equal(session.observe(true), 'start');
  assert.equal(session.observe(false), 'stop');
  assert.equal(session.observe(true), 'wait');
  assert.equal(session.observe(false), 'stop');
  assert.equal(session.finish(), 'wait');
});
