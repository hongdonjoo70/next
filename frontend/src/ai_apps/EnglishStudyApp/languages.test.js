import test from 'node:test';
import assert from 'node:assert/strict';

import { STUDY_LANGUAGES, getStudyLanguage } from './languages.js';

test('STUDY_LANGUAGES defines en, fr, ja, es with speech locales and avatars', () => {
  assert.deepEqual(Object.keys(STUDY_LANGUAGES), ['en', 'fr', 'ja', 'es']);
  for (const [code, lang] of Object.entries(STUDY_LANGUAGES)) {
    assert.equal(lang.code, code);
    assert.ok(lang.speechLang.includes('-'));
    assert.ok(lang.icon.startsWith('/service-icons/app-'));
    assert.ok(lang.partnerAvatar.startsWith('/study-partners/partner-'));
  }
  assert.equal(getStudyLanguage('ja').serviceName, '일본어 공부');
  assert.equal(getStudyLanguage('unknown').code, 'en');
  assert.equal(getStudyLanguage(undefined).code, 'en');
});
