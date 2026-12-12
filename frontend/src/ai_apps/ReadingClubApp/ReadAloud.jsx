import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Loader2,
  Pause,
  Play,
  SkipBack,
  SkipForward,
  Square,
  Volume2,
} from 'lucide-react';
import { callReadingClub } from './api';

// 읽어주기: 영어 공부와 같은 백엔드 TTS(NVIDIA Magpie 등)를 쓰고,
// 음성이 없을 때(예: 한국어)는 브라우저 기본 음성으로 읽습니다.
const BROWSER_LANG = { en: 'en-US', ko: 'ko-KR', ja: 'ja-JP', fr: 'fr-FR', es: 'es-ES' };
const MAX_SENTENCE_CHARS = 400;
const ABBREVIATION_END = /(?:^|\s)(?:Mr|Mrs|Ms|Dr|St|Jr|Sr|Prof|vs|etc|e\.g|i\.e|No)\.$/i;

// 글자 비율로 판단: 영어 문장 속 한글 이름 몇 글자 때문에 한국어로 잘못 판단하지 않도록 합니다.
const SCRIPT_RATIO_THRESHOLD = 0.3;

export function detectTextLanguage(text) {
  const sample = String(text || '').slice(0, 400);
  const letters = (sample.match(/\p{L}/gu) || []).length;
  if (!letters) return 'en';
  const hangul = (sample.match(/[가-힣]/g) || []).length;
  const kana = (sample.match(/[぀-ヿ]/g) || []).length;
  if (hangul / letters >= SCRIPT_RATIO_THRESHOLD) return 'ko';
  if (kana && kana / letters >= SCRIPT_RATIO_THRESHOLD / 3) return 'ja';
  return 'en';
}

function splitLongSentence(sentence) {
  if (sentence.length <= MAX_SENTENCE_CHARS) return [sentence];
  const parts = [];
  let rest = sentence;
  while (rest.length > MAX_SENTENCE_CHARS) {
    const window = rest.slice(0, MAX_SENTENCE_CHARS);
    const cut = Math.max(window.lastIndexOf(', '), window.lastIndexOf('; '), window.lastIndexOf(' '));
    const at = cut > MAX_SENTENCE_CHARS / 2 ? cut + 1 : MAX_SENTENCE_CHARS;
    parts.push(rest.slice(0, at).trim());
    rest = rest.slice(at).trim();
  }
  if (rest) parts.push(rest);
  return parts;
}

/** 챕터 본문을 읽어줄 문장 목록으로 나눕니다 (문장부호·줄바꿈 기준, 너무 긴 문장은 다시 나눔). */
export function splitIntoSentences(text) {
  const sentences = [];
  String(text || '')
    .replace(/\r\n?/g, '\n')
    .split(/\n+/)
    .forEach((paragraph) => {
      const matches =
        paragraph.match(/[^.!?。！？…]+(?:[.!?。！？…]+["'”’」』)\]]*|$)/g) || [];
      const merged = [];
      matches.forEach((m) => {
        const s = m.trim();
        if (!s) return;
        const prev = merged[merged.length - 1];
        const isFragment = s.replace(/[^\p{L}\p{N}]/gu, '').length < 2; // 따옴표·기호만 남은 조각
        const afterAbbreviation = prev && ABBREVIATION_END.test(prev); // Mr. / Dr. / e.g. ...
        const continuesDialogue =
          prev && /[?!]["'”’」』]$/.test(prev) && /^[a-z가-힣぀-ヿ]/.test(s); // "Hi?" she asked
        if (prev !== undefined && (isFragment || afterAbbreviation || continuesDialogue)) {
          merged[merged.length - 1] = `${prev} ${s}`;
          return;
        }
        merged.push(s);
      });
      merged.forEach((s) => sentences.push(...splitLongSentence(s)));
    });
  return sentences;
}

/** 하나의 플레이어로 메시지 읽기와 챕터 읽기를 함께 관리해 소리가 겹치지 않게 합니다. */
export function useReadAloud(slug, onModelInfo) {
  const audioRef = useRef(null);
  const finishRef = useRef(null);
  // stop()이 불릴 때마다 증가: 챕터 읽기가 다른 재생(메시지 읽기 등)에 의해 멈췄는지 알아냅니다.
  const epochRef = useRef(0);
  const [speakingKey, setSpeakingKey] = useState('');
  const [loadingKey, setLoadingKey] = useState('');
  const [notice, setNotice] = useState('');

  const stop = useCallback(() => {
    epochRef.current += 1;
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current = null;
    }
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    if (finishRef.current) {
      const finish = finishRef.current;
      finishRef.current = null;
      finish();
    }
    setSpeakingKey('');
    setLoadingKey('');
  }, []);

  useEffect(() => stop, [stop]);

  const fetchSpeech = useCallback(
    async (text, { language, gender = 'female' } = {}) => {
      const lang = language || detectTextLanguage(text);
      const res = await callReadingClub(slug, 'speak', { text, language: lang, gender });
      if (onModelInfo) onModelInfo(res);
      return { res, text, lang, gender };
    },
    [slug, onModelInfo]
  );

  /** 받아 둔 음성을 재생하고, 끝나거나 멈추면 resolve 됩니다. */
  const play = useCallback((prepared, key) => {
    const { res, text, lang, gender } = prepared;
    if (res?.fallback_notice) setNotice(res.fallback_notice);
    return new Promise((resolve) => {
      finishRef.current = resolve;
      const done = () => {
        if (finishRef.current === resolve) finishRef.current = null;
        setSpeakingKey((k) => (k === key ? '' : k));
        resolve();
      };
      setSpeakingKey(key);
      if (res?.audio_url) {
        const audio = new Audio(res.audio_url);
        audioRef.current = audio;
        audio.onended = done;
        audio.onerror = done;
        audio.play().catch(done);
        return;
      }
      if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
        const utter = new SpeechSynthesisUtterance(text);
        utter.lang = BROWSER_LANG[lang] || 'en-US';
        if (gender === 'male') utter.pitch = 0.85;
        utter.onend = done;
        utter.onerror = done;
        window.speechSynthesis.speak(utter);
        return;
      }
      done();
    });
  }, []);

  /** 메시지 하나 읽기 (같은 버튼을 다시 누르면 멈춤). */
  const speak = useCallback(
    async (text, key, options = {}) => {
      const cleaned = String(text || '').trim();
      if (!cleaned) return;
      if (speakingKey === key || loadingKey === key) {
        stop();
        return;
      }
      stop();
      setNotice('');
      setLoadingKey(key);
      try {
        const prepared = await fetchSpeech(cleaned, options);
        setLoadingKey('');
        await play(prepared, key);
      } catch (err) {
        setLoadingKey('');
        setNotice(err.response?.data?.detail || '읽어주기에 실패했습니다.');
      }
    },
    [speakingKey, loadingKey, stop, fetchSpeech, play]
  );

  return { speak, stop, play, fetchSpeech, epochRef, speakingKey, loadingKey, notice, setNotice };
}

/** 챕터 전체 읽어주기: 한 문장씩 차례로 읽고, 다음 문장 음성은 미리 받아 둡니다. */
export function ChapterReadAloudPanel({ player, chapterText, chapterKey }) {
  const sentences = useMemo(() => splitIntoSentences(chapterText), [chapterText]);
  const language = useMemo(() => detectTextLanguage(chapterText), [chapterText]);
  const [index, setIndex] = useState(0);
  const [status, setStatus] = useState('idle'); // idle | loading | playing | paused | finished
  const [gender, setGender] = useState('female');
  const runRef = useRef(0);
  const { stop, play, fetchSpeech, epochRef, setNotice } = player;

  const halt = useCallback(() => {
    runRef.current += 1;
    stop();
  }, [stop]);

  // 챕터가 바뀌면 처음부터 다시
  useEffect(() => {
    halt();
    setIndex(0);
    setStatus('idle');
  }, [chapterKey, halt]);

  useEffect(() => () => halt(), [halt]);

  const readFrom = useCallback(
    async (start) => {
      if (!sentences.length) return;
      halt();
      const run = runRef.current;
      const epoch = epochRef.current;
      // superseded: 이 패널이 다시 시작/일시정지/정지함, interrupted: 다른 재생이 끼어듦
      const superseded = () => run !== runRef.current;
      const interrupted = () => epoch !== epochRef.current;
      setNotice('');
      let i = Math.max(0, Math.min(start, sentences.length - 1));
      setIndex(i);
      setStatus('loading');
      try {
        let next = fetchSpeech(sentences[i], { language, gender });
        while (i < sentences.length) {
          const prepared = await next;
          if (superseded()) return;
          if (interrupted()) {
            setStatus('paused');
            return;
          }
          if (i + 1 < sentences.length) {
            next = fetchSpeech(sentences[i + 1], { language, gender });
            next.catch(() => {}); // 실패는 그 문장 차례에 처리
          }
          setIndex(i);
          setStatus('playing');
          await play(prepared, `chapter-${chapterKey}-${i}`);
          if (superseded()) return;
          if (interrupted()) {
            setStatus('paused');
            return;
          }
          i += 1;
          if (i < sentences.length) setStatus('loading');
        }
        setStatus('finished');
      } catch (err) {
        if (superseded()) return;
        setStatus('paused');
        setNotice(err.response?.data?.detail || '챕터 읽어주기에 실패했습니다.');
      }
    },
    [sentences, language, gender, chapterKey, halt, fetchSpeech, play, epochRef, setNotice]
  );

  const pause = () => {
    halt();
    setStatus('paused');
  };
  const stopAll = () => {
    halt();
    setIndex(0);
    setStatus('idle');
  };

  if (!sentences.length) {
    return (
      <div
        data-testid="reading-readaloud-unavailable"
        className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-500"
      >
        이 챕터는 본문 텍스트가 없어 전체 읽어주기를 사용할 수 없습니다 (도서명만으로 만든 목차 등).
      </div>
    );
  }

  const isActive = status === 'playing' || status === 'loading';
  const btn =
    'inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs sm:text-sm font-bold disabled:opacity-40';

  return (
    <div
      data-testid="reading-readaloud-panel"
      className="rounded-xl border border-sky-200 bg-sky-50/70 p-3.5 space-y-2.5"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center gap-1.5 text-sm font-bold text-sky-900">
          <Volume2 className="w-4 h-4" aria-hidden="true" />
          챕터 전체 읽어주기
        </span>
        <span data-testid="reading-readaloud-progress" className="text-xs font-mono text-sky-800">
          {Math.min(index + 1, sentences.length)} / {sentences.length} 문장
        </span>
        <div className="flex flex-wrap items-center gap-1.5 ml-auto">
          <button
            type="button"
            onClick={() => readFrom(index - 1)}
            disabled={index <= 0}
            data-testid="reading-readaloud-prev-btn"
            className={`${btn} border-sky-200 bg-white text-sky-800 hover:bg-sky-100`}
            title="이전 문장"
          >
            <SkipBack className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
          {isActive ? (
            <button
              type="button"
              onClick={pause}
              data-testid="reading-readaloud-pause-btn"
              className={`${btn} border-amber-300 bg-amber-100 text-amber-900 hover:bg-amber-200`}
            >
              {status === 'loading' ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <Pause className="w-3.5 h-3.5" aria-hidden="true" />
              )}
              <span>일시정지</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={() => readFrom(status === 'finished' ? 0 : index)}
              data-testid="reading-readaloud-play-btn"
              className={`${btn} border-sky-600 bg-sky-600 text-white hover:bg-sky-700`}
            >
              <Play className="w-3.5 h-3.5" aria-hidden="true" />
              <span>
                {status === 'paused' ? '이어서 읽기' : status === 'finished' ? '처음부터 다시' : '전체 읽어주기'}
              </span>
            </button>
          )}
          <button
            type="button"
            onClick={() => readFrom(index + 1)}
            disabled={index >= sentences.length - 1}
            data-testid="reading-readaloud-next-btn"
            className={`${btn} border-sky-200 bg-white text-sky-800 hover:bg-sky-100`}
            title="다음 문장"
          >
            <SkipForward className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={stopAll}
            disabled={status === 'idle'}
            data-testid="reading-readaloud-stop-btn"
            className={`${btn} border-slate-200 bg-white text-slate-700 hover:bg-slate-100`}
            title="정지"
          >
            <Square className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={() => setGender((g) => (g === 'male' ? 'female' : 'male'))}
            disabled={isActive}
            data-testid="reading-readaloud-gender-btn"
            className={`${btn} border-sky-200 bg-white text-sky-800 hover:bg-sky-100`}
            title="읽어주는 목소리 성별 (읽기를 멈춘 상태에서 변경)"
          >
            {gender === 'male' ? '남성 목소리' : '여성 목소리'}
          </button>
        </div>
      </div>
      {status !== 'idle' && (
        <p
          data-testid="reading-readaloud-current"
          className="rounded-lg bg-white border border-sky-100 px-3 py-2 text-sm sm:text-base leading-relaxed text-slate-800"
        >
          {sentences[index]}
        </p>
      )}
    </div>
  );
}
