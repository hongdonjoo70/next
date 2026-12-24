import test from 'node:test';
import assert from 'node:assert/strict';

import {
  DiaryDecryptionError,
  bytesToHex,
  decryptDiaryPayload,
  deriveSymmetricKey,
  encryptDiaryPayload,
  hmacSha256,
  sha256,
} from './diaryCrypto.js';

const enc = new TextEncoder();

test('sha256 and hmacSha256 match standard RFC test vectors', () => {
  // SHA-256("abc")
  assert.equal(
    bytesToHex(sha256(enc.encode('abc'))),
    'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad',
  );
  // Multi-part hashing equals single-buffer hashing
  assert.equal(
    bytesToHex(sha256(enc.encode('a'), enc.encode('b'), enc.encode('c'))),
    bytesToHex(sha256(enc.encode('abc'))),
  );
  // HMAC-SHA256 RFC 4231 test vector 2 ("Jefe", "what do ya want for nothing?")
  assert.equal(
    bytesToHex(hmacSha256(enc.encode('Jefe'), enc.encode('what do ya want for nothing?'))),
    '5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843',
  );
});

test('encryptDiaryPayload and decryptDiaryPayload round-trip Korean Unicode payloads', () => {
  const payload = {
    date: '2026-12-23',
    title: '눈 내리는 겨울 아침 ❄️',
    content: '창밖을 바라보며 따뜻한 커피를 마셨다. '.repeat(25),
    mood: 'calm',
    tags: ['겨울', '일기'],
  };

  const encrypted1 = encryptDiaryPayload(payload, 'MySecret!123');
  const encrypted2 = encryptDiaryPayload(payload, 'MySecret!123');

  // Random salt/nonce produce different ciphertexts each time
  assert.notEqual(bytesToHex(encrypted1), bytesToHex(encrypted2));
  assert.equal(new TextDecoder().decode(encrypted1.subarray(0, 4)), 'PDR1');
  assert.deepEqual(decryptDiaryPayload(encrypted1, 'MySecret!123'), payload);
  assert.deepEqual(decryptDiaryPayload(encrypted2, 'MySecret!123'), payload);
});

test('decryptDiaryPayload rejects wrong password, tampered ciphertext, bad header, and truncated data', () => {
  const payload = { title: '비밀 일기', body: '내용입니다.' };
  const encrypted = encryptDiaryPayload(payload, 'CorrectPass!');

  assert.throws(
    () => decryptDiaryPayload(encrypted, 'WrongPass!'),
    DiaryDecryptionError,
  );
  assert.throws(
    () => decryptDiaryPayload(encrypted, ''),
    DiaryDecryptionError,
  );
  assert.throws(
    () => decryptDiaryPayload(encrypted.subarray(0, 10), 'CorrectPass!'),
    DiaryDecryptionError,
  );

  // Flip a magic header byte
  const badMagic = new Uint8Array(encrypted);
  badMagic[0] ^= 0xff;
  assert.throws(
    () => decryptDiaryPayload(badMagic, 'CorrectPass!'),
    DiaryDecryptionError,
  );

  // Flip a ciphertext byte (must fail HMAC verification)
  const tampered = new Uint8Array(encrypted);
  tampered[tampered.length - 1] ^= 0x01;
  assert.throws(
    () => decryptDiaryPayload(tampered, 'CorrectPass!'),
    DiaryDecryptionError,
  );

  assert.throws(() => deriveSymmetricKey(''), /암호/);
});
