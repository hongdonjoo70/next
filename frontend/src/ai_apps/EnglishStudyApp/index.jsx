import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowLeft,
  BookMarked,
  CheckCircle2,
  Image as ImageIcon,
  Languages,
  Lightbulb,
  Loader2,
  MapPin,
  MessageSquare,
  Plus,
  RefreshCw,
  Send,
  Shuffle,
  SlidersHorizontal,
  Sparkles,
  Square,
  Trash2,
  Volume2,
  VolumeX,
  Wand2,
  X,
  Zap,
} from 'lucide-react';
import { callEnglishStudy } from './api';
import { useAuth } from '../../context/AuthContext';
import { getStudyLanguage } from './languages';

// Curated scene illustrations where the depicted learner ("대화당사자") is female; all other preset scenes depict a male learner.
const FEMALE_LEARNER_SCENE_URLS = new Set([
  '/english-scenes/airport_delay.jpg',
  '/english-scenes/airport_dutyfree.jpg',
]);

function resolveLearnerVoiceGenderFromScene(situation, sceneUrl = '') {
  const explicit = String(situation?.learner_gender || '').trim().toLowerCase();
  if (explicit === 'male' || explicit === 'female') {
    return explicit;
  }
  const cleanUrl = String(sceneUrl || '').split('?')[0].trim();
  if (FEMALE_LEARNER_SCENE_URLS.has(cleanUrl)) {
    return 'female';
  }
  const sitId = String(situation?.id || '').trim().toLowerCase();
  if (sitId === 'airport_3' || sitId === 'airport_5') {
    return 'female';
  }
  return 'male';
}

export default function EnglishStudyApp({ service, language = 'en' }) {
  const slug = service.slug;
  const L = getStudyLanguage(language);
  const { user } = useAuth();
  const learnerName = (user?.name || user?.username || '').trim();

  const [loadingInit, setLoadingInit] = useState(true);
  const [errorMsg, setErrorMsg] = useState('');
  const [noticeMsg, setNoticeMsg] = useState('');

  const [modelInfo, setModelInfo] = useState({
    provider: 'openai',
    model: '',
    image_provider: 'openai',
    image_model: '',
    speech_provider: 'openai',
    speech_model: '',
  });
  const [locations, setLocations] = useState([]);
  const [difficulties, setDifficulties] = useState([
    { id: 'beginner', label_ko: '초급 (쉬운 표현)' },
    { id: 'intermediate', label_ko: '중급 (실전 회화)' },
    { id: 'advanced', label_ko: '고급 (원어민 표현)' },
  ]);

  // Setup state
  const [mode, setMode] = useState('setup'); // 'setup' | 'chat' | 'review'
  const [reviewCount7d, setReviewCount7d] = useState(0);
  const [reviewItems, setReviewItems] = useState([]);
  const [reviewIdx, setReviewIdx] = useState(0);
  const [loadingReview, setLoadingReview] = useState(false);
  const [selectedLocationId, setSelectedLocationId] = useState('airport');
  const [customLocationName, setCustomLocationName] = useState('');
  const [extraSituationsByLoc, setExtraSituationsByLoc] = useState({});
  const [selectedSituationId, setSelectedSituationId] = useState('airport_1');
  const [hoveredSituationId, setHoveredSituationId] = useState(null);
  const [difficulty, setDifficulty] = useState('intermediate');

  // AI situation generation & manual situation input
  const [aiHint, setAiHint] = useState('');
  const [generatingSituations, setGeneratingSituations] = useState(false);
  const [customSituationInput, setCustomSituationInput] = useState('');
  const [customPartnerRole, setCustomPartnerRole] = useState('');

  // Active conversation state
  const [activeSession, setActiveSession] = useState(null); // { location, situation, difficulty }
  const [startingChat, setStartingChat] = useState(false);
  const [sceneImageUrl, setSceneImageUrl] = useState('');
  const [sceneIsAiGenerated, setSceneIsAiGenerated] = useState(false);
  const [generatingScene, setGeneratingScene] = useState(false);
  const [sceneFallbackNotice, setSceneFallbackNotice] = useState('');
  const [messages, setMessages] = useState([]);
  const [recommendedExpressions, setRecommendedExpressions] = useState([]);
  const [showExpressions, setShowExpressions] = useState(false);
  const [draftMessage, setDraftMessage] = useState('');
  const [sendingMsg, setSendingMsg] = useState(false);
  const [visibleTranslations, setVisibleTranslations] = useState({});
  const [translatingIds, setTranslatingIds] = useState({});
  const [openFeedbackIds, setOpenFeedbackIds] = useState({});

  // Speech / TTS playback state
  const [autoSpeak, setAutoSpeak] = useState(false);
  const [voiceGender, setVoiceGender] = useState('female');
  const [learnerVoiceGender, setLearnerVoiceGender] = useState('male');
  const [voiceTone, setVoiceTone] = useState('default'); // 'default' | 'date'
  const [speakingKey, setSpeakingKey] = useState('');
  const [loadingSpeakKey, setLoadingSpeakKey] = useState('');
  const [speechNotice, setSpeechNotice] = useState('');
  const audioRef = useRef(null);

  // Mid-conversation special condition / unexpected twist controls
  const [specialPresets, setSpecialPresets] = useState([]);
  const [activeSpecialCondition, setActiveSpecialCondition] = useState('');
  const [specialConditionDraft, setSpecialConditionDraft] = useState('');
  const [showSpecialPanel, setShowSpecialPanel] = useState(false);
  const [applyingSpecial, setApplyingSpecial] = useState(false);

  const messagesEndRef = useRef(null);

  const applyModelInfo = useCallback((res) => {
    if (!res) return;
    setModelInfo((prev) => ({
      provider: res.provider || prev.provider,
      model: res.model || prev.model,
      image_provider: res.image_provider || prev.image_provider,
      image_model: res.image_model || prev.image_model,
      speech_provider: res.speech_provider || prev.speech_provider,
      speech_model: res.speech_model || prev.speech_model,
    }));
  }, []);

  const stopSpeech = useCallback(() => {
    if (audioRef.current) {
      try {
        audioRef.current.pause();
        audioRef.current.currentTime = 0;
      } catch {
        // ignore audio stop errors
      }
      audioRef.current = null;
    }
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      try {
        window.speechSynthesis.cancel();
      } catch {
        // ignore speechSynthesis cancel errors
      }
    }
    setSpeakingKey('');
    setLoadingSpeakKey('');
  }, []);

  useEffect(() => {
    return () => {
      stopSpeech();
    };
  }, [stopSpeech]);

  const handleSpeakText = useCallback(
    async (text, key, genderOverride = null, toneOverride = null) => {
      const cleaned = String(text || '').trim();
      if (!cleaned) return;
      if (speakingKey === key || loadingSpeakKey === key) {
        stopSpeech();
        return;
      }
      stopSpeech();
      setSpeechNotice('');
      setLoadingSpeakKey(key);
      const effectiveGender = genderOverride || voiceGender || 'female';
      const effectiveTone = toneOverride || voiceTone || 'default';
      try {
        const res = await callEnglishStudy(slug, 'speak', {
          text: cleaned,
          gender: effectiveGender,
          tone: effectiveTone,
        });
        applyModelInfo(res);
        setLoadingSpeakKey('');

        if (res?.fallback_notice) {
          setSpeechNotice(res.fallback_notice);
        }

        if (res?.audio_url) {
          const audio = new Audio(res.audio_url);
          audioRef.current = audio;
          setSpeakingKey(key);
          audio.onended = () => {
            if (audioRef.current === audio) {
              audioRef.current = null;
            }
            setSpeakingKey('');
          };
          audio.onerror = () => {
            if (audioRef.current === audio) {
              audioRef.current = null;
            }
            setSpeakingKey('');
          };
          await audio.play().catch(() => {
            setSpeakingKey('');
          });
          return;
        }

        if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
          const utter = new SpeechSynthesisUtterance(cleaned);
          utter.lang = L.speechLang;
          const voices = window.speechSynthesis.getVoices?.() || [];
          const langPrefix = new RegExp(`^${L.code}`, 'i');
          const enVoices = voices.filter((v) => langPrefix.test(v.lang || ''));
          const maleRx = /\b(male|david|mark|george|daniel|alex|james|guy|ryan|andrew|christopher)\b/i;
          const femaleRx = /\b(female|zira|samantha|victoria|karen|hazel|susan|aria|jenny|sonia|emma|ava)\b/i;
          const picked =
            effectiveGender === 'male'
              ? enVoices.find((v) => maleRx.test(v.name || ''))
              : enVoices.find((v) => femaleRx.test(v.name || ''));
          if (picked) {
            utter.voice = picked;
          } else {
            utter.pitch = effectiveGender === 'male' ? 0.85 : 1.05;
          }
          if (effectiveTone === 'date') {
            utter.rate = 0.94;
            if (!picked) {
              utter.pitch = effectiveGender === 'male' ? 0.9 : 1.08;
            }
          }
          setSpeakingKey(key);
          utter.onend = () => setSpeakingKey('');
          utter.onerror = () => setSpeakingKey('');
          window.speechSynthesis.speak(utter);
        }
      } catch (err) {
        setLoadingSpeakKey('');
        setSpeakingKey('');
        setErrorMsg(err.response?.data?.detail || `${L.ko} 음성 읽기에 실패했습니다.`);
      }
    },
    [slug, L, voiceGender, voiceTone, speakingKey, loadingSpeakKey, stopSpeech, applyModelInfo]
  );

  const fetchInit = useCallback(async () => {
    setLoadingInit(true);
    setErrorMsg('');
    try {
      const res = await callEnglishStudy(slug, 'init');
      if (res) {
        applyModelInfo(res);
        const locs = Array.isArray(res.locations) ? res.locations : [];
        setLocations(locs);
        if (Array.isArray(res.difficulties) && res.difficulties.length > 0) {
          setDifficulties(res.difficulties);
        }
        if (typeof res.review_count_7d === 'number') {
          setReviewCount7d(res.review_count_7d);
        }
        if (locs.length > 0) {
          setSelectedLocationId(locs[0].id);
          setSelectedSituationId(locs[0].situations?.[0]?.id || '');
        }
      }
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || `${L.serviceName} 설정 정보를 불러오지 못했습니다.`);
    } finally {
      setLoadingInit(false);
    }
  }, [slug, applyModelInfo]);

  useEffect(() => {
    fetchInit();
  }, [fetchInit]);

  useEffect(() => {
    const onSettingsUpdated = () => {
      callEnglishStudy(slug, 'init')
        .then((res) => {
          if (res) applyModelInfo(res);
        })
        .catch(() => {});
    };
    window.addEventListener('ai-settings-updated', onSettingsUpdated);
    return () => window.removeEventListener('ai-settings-updated', onSettingsUpdated);
  }, [slug, applyModelInfo]);

  const currentLocation = useMemo(() => {
    return locations.find((l) => l.id === selectedLocationId) || locations[0] || null;
  }, [locations, selectedLocationId]);

  const availableSituations = useMemo(() => {
    if (!currentLocation) return [];
    const base = Array.isArray(currentLocation.situations) ? currentLocation.situations : [];
    const extras = extraSituationsByLoc[currentLocation.id] || [];
    return [...base, ...extras];
  }, [currentLocation, extraSituationsByLoc]);

  const selectedSituation = useMemo(() => {
    return (
      availableSituations.find((s) => s.id === selectedSituationId) ||
      availableSituations[0] ||
      null
    );
  }, [availableSituations, selectedSituationId]);

  const handleSelectLocation = (loc) => {
    setSelectedLocationId(loc.id);
    setErrorMsg('');
    setNoticeMsg('');
    const extras = extraSituationsByLoc[loc.id] || [];
    const first = loc.situations?.[0] || extras[0] || null;
    setSelectedSituationId(first?.id || '');
  };

  const handleGenerateSituations = async () => {
    if (!currentLocation) return;
    if (currentLocation.id === 'custom' && !customLocationName.trim()) {
      setErrorMsg('사용자 지정 장소 이름을 먼저 입력해 주세요. (예: 카페, 병원, 쇼핑몰)');
      return;
    }
    setErrorMsg('');
    setNoticeMsg('');
    setGeneratingSituations(true);
    try {
      const existingTitles = availableSituations.map((s) => s.title_ko);
      const res = await callEnglishStudy(slug, 'generate_situations', {
        location_id: currentLocation.id,
        custom_location_name:
          currentLocation.id === 'custom' ? customLocationName.trim() : undefined,
        existing_titles: existingTitles,
        user_hint: aiHint.trim() || undefined,
      });
      applyModelInfo(res);
      const added = Array.isArray(res?.situations) ? res.situations : [];
      if (added.length > 0) {
        setExtraSituationsByLoc((prev) => ({
          ...prev,
          [currentLocation.id]: [...(prev[currentLocation.id] || []), ...added],
        }));
        setSelectedSituationId(added[0].id);
        setAiHint('');
        setNoticeMsg(
          `'${res.location_name_ko || currentLocation.name_ko}'에 어울리는 AI 상황 ${added.length}개를 추가했습니다.`
        );
      }
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || 'AI 추가 상황을 생성하지 못했습니다.');
    } finally {
      setGeneratingSituations(false);
    }
  };

  const handleAddCustomSituation = (e) => {
    e.preventDefault();
    if (!currentLocation) return;
    const raw = customSituationInput.trim();
    if (!raw) {
      setErrorMsg('직접 설정할 상황 내용을 입력해 주세요.');
      return;
    }
    setErrorMsg('');
    const customId = `user_${Date.now()}`;
    const newSit = {
      id: customId,
      title_ko: raw,
      title_en: raw,
      partner_role:
        customPartnerRole.trim() ||
        currentLocation.default_partner_role ||
        'Local Staff / Host at the Location',
      description_ko: `사용자가 직접 설정한 실전 ${L.ko} 대화 상황입니다.`,
      is_custom_situation: true,
    };
    setExtraSituationsByLoc((prev) => ({
      ...prev,
      [currentLocation.id]: [...(prev[currentLocation.id] || []), newSit],
    }));
    setSelectedSituationId(customId);
    setCustomSituationInput('');
    setCustomPartnerRole('');
    setNoticeMsg(`직접 입력한 상황 '${raw}'이(가) 선택되었습니다.`);
  };

  // fallbackUrl: 생성 실패 시 대체 삽화 대신 보여 줄 기존 장소 그림 (있을 때)
  const requestAiSceneImage = useCallback(
    async (locObj, sitObj, fallbackUrl = '') => {
      if (!locObj || !sitObj) return;
      setGeneratingScene(true);
      setSceneFallbackNotice('');
      try {
        const imgRes = await callEnglishStudy(slug, 'generate_scene_image', {
          location: locObj,
          situation: sitObj,
        });
        applyModelInfo(imgRes);
        if (imgRes?.is_fallback && fallbackUrl) {
          setSceneImageUrl(fallbackUrl);
          setSceneIsAiGenerated(false);
        } else if (imgRes?.image_url) {
          setSceneImageUrl(imgRes.image_url);
          setSceneIsAiGenerated(true);
        }
        if (imgRes?.learner_gender === 'male' || imgRes?.learner_gender === 'female') {
          setLearnerVoiceGender(imgRes.learner_gender);
        }
        if (imgRes?.fallback_notice) {
          setSceneFallbackNotice(imgRes.fallback_notice);
        }
      } catch (err) {
        if (fallbackUrl) {
          setSceneImageUrl(fallbackUrl);
          setSceneIsAiGenerated(false);
        }
        setSceneFallbackNotice(
          err.response?.data?.detail || 'AI 장면 그림을 생성하지 못했습니다.'
        );
      } finally {
        setGeneratingScene(false);
      }
    },
    [slug, applyModelInfo]
  );

  const startConversation = async (locOverride = null, sitOverride = null, diffOverride = null) => {
    const loc = locOverride || currentLocation;
    const sit = sitOverride || selectedSituation;
    const diff = diffOverride || difficulty;
    if (!loc || !sit) {
      setErrorMsg('대화할 장소와 상황을 선택해 주세요.');
      return;
    }
    if (loc.id === 'custom' && !customLocationName.trim() && !locOverride) {
      setErrorMsg('사용자 지정 장소 이름을 입력해 주세요. (예: 카페, 병원, 쇼핑몰)');
      return;
    }

    setErrorMsg('');
    setNoticeMsg('');
    setStartingChat(true);
    try {
      const res = await callEnglishStudy(slug, 'start_conversation', {
        location_id: loc.id,
        custom_location_name:
          loc.id === 'custom' ? (customLocationName.trim() || loc.name_ko) : undefined,
        location_name_ko: loc.id === 'custom' ? customLocationName.trim() || loc.name_ko : loc.name_ko,
        location_name_en: loc.id === 'custom' ? customLocationName.trim() || loc.name_en : loc.name_en,
        situation: sit,
        difficulty: diff,
        learner_name: learnerName || undefined,
      });
      applyModelInfo(res);
      const nextSession = {
        location: res.location,
        situation: res.situation,
        difficulty: res.difficulty || diff,
      };
      const nextGender = res?.situation?.partner_gender === 'male' ? 'male' : 'female';
      const nextLearnerGender = resolveLearnerVoiceGenderFromScene(
        res?.situation,
        res?.preset_scene_url
      );
      const nextTone = res?.situation?.partner_tone === 'date' ? 'date' : 'default';
      setVoiceGender(nextGender);
      setLearnerVoiceGender(nextLearnerGender);
      setVoiceTone(nextTone);
      setActiveSession(nextSession);
      setMessages(res?.opening_message ? [res.opening_message] : []);
      setRecommendedExpressions(res?.recommended_expressions || []);
      if (autoSpeak && res?.opening_message?.text) {
        handleSpeakText(
          res.opening_message.text,
          `msg-${res.opening_message.message_id || 'opening'}`,
          nextGender,
          nextTone
        );
      }
      setVisibleTranslations({});
      setOpenFeedbackIds({});
      setShowExpressions(false);
      setDraftMessage('');
      setSceneFallbackNotice('');
      setSpecialPresets(
        Array.isArray(res?.special_condition_presets) ? res.special_condition_presets : []
      );
      setActiveSpecialCondition('');
      setSpecialConditionDraft('');
      setShowSpecialPanel(false);
      setMode('chat');

      if (res?.requires_ai_scene_image || !res?.preset_scene_url) {
        setSceneImageUrl('');
        setSceneIsAiGenerated(false);
        requestAiSceneImage(res.location, res.situation, res?.preset_scene_url || '');
      } else {
        setSceneImageUrl(res.preset_scene_url);
        setSceneIsAiGenerated(false);
      }
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || `${L.ko} 대화를 시작하지 못했습니다.`);
    } finally {
      setStartingChat(false);
    }
  };

  const handleSendMessage = async (e) => {
    e.preventDefault();
    const trimmed = draftMessage.trim();
    if (!trimmed || !activeSession || sendingMsg) return;

    setErrorMsg('');
    setSendingMsg(true);
    try {
      const historyPayload = messages.slice(-12).map((m) => ({
        role: m.role,
        text: m.text,
      }));
      const res = await callEnglishStudy(slug, 'send_message', {
        location: activeSession.location,
        situation: activeSession.situation,
        difficulty: activeSession.difficulty,
        history: historyPayload,
        message: trimmed,
        special_condition: activeSpecialCondition || undefined,
        learner_name: learnerName || undefined,
      });
      applyModelInfo(res);
      setMessages((prev) => {
        const next = [...prev];
        if (res?.user_message) next.push(res.user_message);
        if (res?.assistant_message) next.push(res.assistant_message);
        return next;
      });
      if (autoSpeak && res?.assistant_message?.text) {
        handleSpeakText(
          res.assistant_message.text,
          `msg-${res.assistant_message.message_id || 'reply'}`
        );
      }
      if (Array.isArray(res?.recommended_expressions)) {
        setRecommendedExpressions(res.recommended_expressions);
      }
      if (typeof res?.review_count_7d === 'number') {
        setReviewCount7d(res.review_count_7d);
      }
      setDraftMessage('');
      setTimeout(() => {
        messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }, 60);
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || '메시지를 전송하지 못했습니다.');
    } finally {
      setSendingMsg(false);
    }
  };

  const handleApplySpecialCondition = async ({ triggerReply = false } = {}) => {
    const cond = specialConditionDraft.trim();
    if (!cond || !activeSession) {
      setErrorMsg('적용할 특별 상황을 입력하거나 추천 항목에서 선택해 주세요.');
      return;
    }
    setErrorMsg('');
    setActiveSpecialCondition(cond);
    if (!triggerReply) {
      setShowSpecialPanel(false);
      setNoticeMsg(`특별 상황이 설정되었습니다: "${cond}" (다음 대화부터 반영됩니다)`);
      return;
    }
    setApplyingSpecial(true);
    try {
      const historyPayload = messages.slice(-10).map((m) => ({
        role: m.role,
        text: m.text,
      }));
      const res = await callEnglishStudy(slug, 'apply_special_condition', {
        location: activeSession.location,
        situation: activeSession.situation,
        difficulty: activeSession.difficulty,
        history: historyPayload,
        special_condition: cond,
        learner_name: learnerName || undefined,
      });
      applyModelInfo(res);
      if (res?.assistant_message) {
        setMessages((prev) => [...prev, res.assistant_message]);
        if (autoSpeak && res.assistant_message.text) {
          handleSpeakText(
            res.assistant_message.text,
            `msg-${res.assistant_message.message_id || 'special'}`
          );
        }
      }
      if (Array.isArray(res?.recommended_expressions)) {
        setRecommendedExpressions(res.recommended_expressions);
      }
      setShowSpecialPanel(false);
      setTimeout(() => {
        messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }, 60);
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || '특별 상황을 대화에 반영하지 못했습니다.');
    } finally {
      setApplyingSpecial(false);
    }
  };

  const handleClearSpecialCondition = () => {
    setActiveSpecialCondition('');
    setSpecialConditionDraft('');
    setNoticeMsg('특별 상황이 해제되어 일반 상황으로 돌아갑니다.');
  };

  const handleToggleTranslate = async (msg) => {
    if (!msg?.message_id) return;
    const mid = msg.message_id;
    if (visibleTranslations[mid]) {
      setVisibleTranslations((prev) => ({ ...prev, [mid]: false }));
      return;
    }
    if (msg.korean_translation) {
      setVisibleTranslations((prev) => ({ ...prev, [mid]: true }));
      return;
    }
    setTranslatingIds((prev) => ({ ...prev, [mid]: true }));
    try {
      const res = await callEnglishStudy(slug, 'translate_message', { text: msg.text });
      if (res?.korean_translation) {
        setMessages((prev) =>
          prev.map((item) =>
            item.message_id === mid
              ? { ...item, korean_translation: res.korean_translation }
              : item
          )
        );
        setVisibleTranslations((prev) => ({ ...prev, [mid]: true }));
      }
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || '한국어 번역에 실패했습니다.');
    } finally {
      setTranslatingIds((prev) => ({ ...prev, [mid]: false }));
    }
  };

  const shuffleArray = (arr) => {
    const copy = [...arr];
    for (let i = copy.length - 1; i > 0; i -= 1) {
      const j = Math.floor(Math.random() * (i + 1));
      [copy[i], copy[j]] = [copy[j], copy[i]];
    }
    return copy;
  };

  const handleOpenReview = async () => {
    setErrorMsg('');
    setNoticeMsg('');
    setLoadingReview(true);
    setMode('review');
    try {
      const res = await callEnglishStudy(slug, 'get_review_items', { days: 7 });
      const items = Array.isArray(res?.items) ? res.items : [];
      setReviewItems(items);
      setReviewIdx(0);
      setReviewCount7d(items.length);
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || '최근 7일 복습 표현을 불러오지 못했습니다.');
    } finally {
      setLoadingReview(false);
    }
  };

  const handleNextReviewCard = () => {
    if (reviewItems.length <= 1) return;
    if (reviewIdx + 1 < reviewItems.length) {
      setReviewIdx((prev) => prev + 1);
    } else {
      // Completed full random cycle -> reshuffle cleanly for the next round
      const currentId = reviewItems[reviewIdx]?.id;
      let nextDeck = shuffleArray(reviewItems);
      if (nextDeck.length > 1 && nextDeck[0]?.id === currentId) {
        [nextDeck[0], nextDeck[1]] = [nextDeck[1], nextDeck[0]];
      }
      setReviewItems(nextDeck);
      setReviewIdx(0);
    }
  };

  const handleShuffleReview = () => {
    if (reviewItems.length <= 1) return;
    setReviewItems((prev) => shuffleArray(prev));
    setReviewIdx(0);
  };

  const handleDeleteReviewCard = async (noteId) => {
    if (!noteId) return;
    try {
      const res = await callEnglishStudy(slug, 'delete_review_item', { note_id: noteId });
      setReviewItems((prev) => {
        const filtered = prev.filter((item) => item.id !== noteId);
        setReviewIdx((idx) => (filtered.length === 0 ? 0 : Math.min(idx, filtered.length - 1)));
        return filtered;
      });
      if (typeof res?.review_count_7d === 'number') {
        setReviewCount7d(res.review_count_7d);
      }
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || '복습 항목을 삭제하지 못했습니다.');
    }
  };

  return (
    <div className="space-y-5 text-base" data-testid="english-study-app">
      {/* 상단 헤더 */}
      <div className="rounded-2xl bg-white border border-slate-200 shadow-sm p-5 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3.5">
            <img
              src={L.icon}
              alt={L.serviceName}
              className="w-14 h-14 rounded-xl object-cover ring-1 ring-blue-200 shadow-xs shrink-0"
            />
            <div>
              <h1
                data-testid="english-study-title"
                className="text-2xl sm:text-3xl font-bold text-slate-900"
              >
                {L.serviceName}
              </h1>
              <p className="text-sm text-slate-600 mt-0.5">
                장소와 상황을 선택해 실전 {L.ko} 대화를 연습하고, 어색한 표현은 자연스러운 {L.ko} 예시문으로 바로 교정받으세요.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs sm:text-sm font-mono">
            {mode === 'setup' && (
              <button
                type="button"
                onClick={handleOpenReview}
                data-testid="english-review-btn"
                className="inline-flex items-center gap-2 rounded-xl bg-amber-500 hover:bg-amber-600 px-4 py-2 text-sm font-sans font-bold text-white shadow-sm transition-colors"
              >
                <BookMarked className="w-4 h-4" aria-hidden="true" />
                <span>복습하기</span>
                <span
                  data-testid="english-review-count-badge"
                  className="rounded-full bg-white/25 px-2 py-0.5 text-xs font-extrabold text-white"
                >
                  {reviewCount7d}
                </span>
              </button>
            )}
            <span
              data-testid="english-model-badge"
              className="inline-flex items-center gap-1.5 rounded-full bg-blue-50 border border-blue-200 px-3 py-1 text-blue-800 font-semibold"
            >
              <Languages className="w-3.5 h-3.5" aria-hidden="true" />
              <span>
                Chat: {(modelInfo.provider || 'openai').toUpperCase()} · {modelInfo.model}
              </span>
            </span>
            {modelInfo.image_model && (
              <span
                data-testid="english-image-model-badge"
                className="inline-flex items-center gap-1.5 rounded-full bg-violet-50 border border-violet-200 px-3 py-1 text-violet-800 font-semibold"
              >
                <ImageIcon className="w-3.5 h-3.5" aria-hidden="true" />
                <span>
                  Image: {(modelInfo.image_provider || 'openai').toUpperCase()} ·{' '}
                  {modelInfo.image_model}
                </span>
              </span>
            )}
            {modelInfo.speech_model && (
              <span
                data-testid="english-speech-model-badge"
                className="inline-flex items-center gap-1.5 rounded-full bg-sky-50 border border-sky-200 px-3 py-1 text-sky-800 font-semibold"
              >
                <Volume2 className="w-3.5 h-3.5" aria-hidden="true" />
                <span>
                  Speech: {(modelInfo.speech_provider || 'custom').toUpperCase()} ·{' '}
                  {modelInfo.speech_model}
                </span>
              </span>
            )}
          </div>
        </div>

        {errorMsg && (
          <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-700">
            {errorMsg}
          </div>
        )}
        {noticeMsg && (
          <div className="mt-4 rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-sm font-medium text-blue-900">
            {noticeMsg}
          </div>
        )}
        {speechNotice && (
          <div
            data-testid="english-speech-notice"
            className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs sm:text-sm font-medium text-amber-900"
          >
            {speechNotice}
          </div>
        )}
      </div>

      {loadingInit ? (
        <div className="rounded-2xl bg-white border border-slate-200 p-12 text-center text-base text-slate-500">
          <Loader2 className="w-7 h-7 animate-spin mx-auto mb-2.5 text-blue-600" />
          {L.serviceName} 장소와 상황을 준비하고 있습니다...
        </div>
      ) : mode === 'review' ? (
        /* 최근 7일 랜덤 복습하기 화면 */
        <div className="space-y-4" data-testid="english-review-view">
          <div className="rounded-2xl bg-white border border-slate-200 shadow-sm p-5 sm:p-6 space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-slate-100">
              <div className="space-y-0.5">
                <div className="inline-flex items-center gap-1.5 rounded-full bg-amber-50 border border-amber-200 px-3 py-0.5 text-xs font-bold text-amber-800">
                  <BookMarked className="w-3.5 h-3.5" aria-hidden="true" />
                  <span>최근 7일 이내 코멘트 표현 · 랜덤 복습</span>
                </div>
                <h2 className="text-xl sm:text-2xl font-bold text-slate-900">
                  {L.ko} 표현 복습하기
                </h2>
              </div>
              <button
                type="button"
                onClick={() => setMode('setup')}
                data-testid="english-review-back-btn"
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 px-4 py-2 text-sm font-bold text-slate-700"
              >
                <ArrowLeft className="w-4 h-4" aria-hidden="true" />
                <span>첫 화면으로</span>
              </button>
            </div>

            {loadingReview ? (
              <div className="py-16 text-center text-slate-500">
                <Loader2 className="w-7 h-7 animate-spin mx-auto mb-2.5 text-amber-500" />
                최근 1주일간 저장된 표현을 랜덤으로 불러오고 있습니다...
              </div>
            ) : reviewItems.length === 0 ? (
              <div
                data-testid="english-review-empty"
                className="rounded-2xl border border-dashed border-slate-300 bg-slate-50/70 p-12 text-center space-y-3"
              >
                <BookMarked className="w-10 h-10 text-slate-400 mx-auto" aria-hidden="true" />
                <p className="text-lg font-bold text-slate-800">
                  최근 7일 이내에 저장된 복습 표현이 아직 없습니다.
                </p>
                <p className="text-sm text-slate-600">
                  {L.ko} 대화를 진행하면서 어색한 문장 교정이나 더 자연스러운 추천 표현을 받으면
                  자동으로 저장되어 이곳에서 랜덤으로 복습할 수 있습니다.
                </p>
              </div>
            ) : (
              (() => {
                const card = reviewItems[reviewIdx] || reviewItems[0];
                const isCorrection = card.kind === 'correction';
                const savedDate = card.created_at
                  ? new Date(card.created_at).toLocaleString('ko-KR', {
                      month: 'short',
                      day: 'numeric',
                      hour: '2-digit',
                      minute: '2-digit',
                    })
                  : '';
                return (
                  <div className="space-y-5" data-testid="english-review-card">
                    {/* 진행률 및 출처 배지 */}
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={`rounded-full border px-3 py-1 text-xs font-bold ${
                            isCorrection
                              ? 'bg-amber-100 border-amber-300 text-amber-900'
                              : 'bg-emerald-100 border-emerald-300 text-emerald-900'
                          }`}
                        >
                          {isCorrection ? '교정된 표현' : '더 자연스러운 추천 표현'}
                        </span>
                        {card.location_name_ko && (
                          <span className="rounded-full bg-blue-50 border border-blue-200 px-3 py-1 text-xs font-semibold text-blue-800">
                            {card.location_name_ko}
                            {card.situation_title_ko ? ` · ${card.situation_title_ko}` : ''}
                          </span>
                        )}
                        {savedDate && (
                          <span className="text-xs text-slate-500">{savedDate}</span>
                        )}
                      </div>
                      <span
                        data-testid="english-review-progress"
                        className="rounded-full bg-slate-100 px-3 py-1 text-xs font-bold text-slate-700"
                      >
                        {reviewIdx + 1} / {reviewItems.length}
                      </span>
                    </div>

                    {/* 내가 말했던 문장 */}
                    <div className="rounded-2xl border border-slate-200 bg-slate-50 p-5 space-y-1.5">
                      <span className="block text-xs font-bold text-slate-500">
                        내가 말했던 표현
                      </span>
                      <p
                        data-testid="english-review-user-sentence"
                        className="text-xl sm:text-2xl font-bold text-slate-900 leading-relaxed"
                      >
                        “{card.user_sentence}”
                      </p>
                    </div>

                    {/* 추천 / 자연스러운 영어 표현 */}
                    <div
                      className={`rounded-2xl border p-5 space-y-3 ${
                        isCorrection
                          ? 'border-amber-200 bg-amber-50/70'
                          : 'border-emerald-200 bg-emerald-50/70'
                      }`}
                    >
                      <span
                        className={`inline-flex items-center gap-1.5 text-sm font-bold ${
                          isCorrection ? 'text-amber-950' : 'text-emerald-950'
                        }`}
                      >
                        <Lightbulb className="w-4 h-4" aria-hidden="true" />
                        <span>
                          {isCorrection
                            ? `자연스러운 ${L.ko} 예시문`
                            : '같은 뜻의 더 자연스러운 표현'}
                        </span>
                      </span>

                      <div className="space-y-2.5" data-testid="english-review-expressions">
                        {(card.recommended_expressions || []).map((expr, eIdx) => {
                          const revSpeakKey = `rev-${card.id}-${eIdx}`;
                          const isRevSpeaking = speakingKey === revSpeakKey;
                          const isRevLoading = loadingSpeakKey === revSpeakKey;
                          return (
                            <div
                              key={eIdx}
                              className="rounded-xl bg-white border border-slate-200 px-4 py-3.5 space-y-1 shadow-xs"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="text-xl sm:text-2xl font-bold text-slate-900 leading-snug">
                                  “{expr.en}”
                                </span>
                                <div className="flex items-center gap-2 shrink-0">
                                  {expr.nuance && (
                                    <span className="rounded-full bg-indigo-50 border border-indigo-200 px-2.5 py-0.5 text-xs font-bold text-indigo-700">
                                      {expr.nuance}
                                    </span>
                                  )}
                                  <button
                                    type="button"
                                    onClick={() =>
                                      handleSpeakText(
                                        expr.en,
                                        revSpeakKey,
                                        learnerVoiceGender,
                                        'default'
                                      )
                                    }
                                    data-testid={`english-review-speak-btn-${eIdx}`}
                                    className="inline-flex items-center gap-1 rounded-lg border border-sky-200 bg-sky-50 hover:bg-sky-100 px-2.5 py-1 text-xs font-bold text-sky-800"
                                  >
                                    {isRevLoading ? (
                                      <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
                                    ) : isRevSpeaking ? (
                                      <Square className="w-3.5 h-3.5" aria-hidden="true" />
                                    ) : (
                                      <Volume2 className="w-3.5 h-3.5" aria-hidden="true" />
                                    )}
                                    <span>{isRevSpeaking ? '정지' : '듣기'}</span>
                                  </button>
                                </div>
                              </div>
                              {expr.ko && (
                                <p className="text-sm sm:text-base text-slate-600">{expr.ko}</p>
                              )}
                            </div>
                          );
                        })}
                      </div>

                      {card.explanation_ko && (
                        <div
                          data-testid="english-review-explanation"
                          className="rounded-xl bg-white/80 border border-slate-200/80 px-4 py-3 text-sm sm:text-base text-slate-800 leading-relaxed"
                        >
                          <span className="font-bold text-slate-900 mr-1.5">간단 설명:</span>
                          {card.explanation_ko}
                        </div>
                      )}
                    </div>

                    {/* 하단 랜덤 다음 / 다시 섞기 / 삭제 컨트롤 */}
                    <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          onClick={handleShuffleReview}
                          disabled={reviewItems.length <= 1}
                          data-testid="english-review-shuffle-btn"
                          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 px-4 py-2.5 text-sm font-bold text-slate-700 disabled:opacity-45"
                        >
                          <Shuffle className="w-4 h-4" aria-hidden="true" />
                          <span>다시 섞기</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDeleteReviewCard(card.id)}
                          data-testid="english-review-delete-btn"
                          className="inline-flex items-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50 hover:bg-rose-100 px-4 py-2.5 text-sm font-bold text-rose-700"
                        >
                          <Trash2 className="w-4 h-4" aria-hidden="true" />
                          <span>외웠어요 (목록에서 제거)</span>
                        </button>
                      </div>

                      <button
                        type="button"
                        onClick={handleNextReviewCard}
                        disabled={reviewItems.length <= 1}
                        data-testid="english-review-next-btn"
                        className="inline-flex items-center gap-2 rounded-xl bg-blue-600 hover:bg-blue-700 px-6 py-3 text-base font-bold text-white shadow-sm disabled:opacity-45 transition-colors"
                      >
                        <RefreshCw className="w-4 h-4" aria-hidden="true" />
                        <span>다음 랜덤 표현 보기</span>
                      </button>
                    </div>
                  </div>
                );
              })()
            )}
          </div>
        </div>
      ) : mode === 'setup' ? (
        <div className="space-y-5" data-testid="english-setup-view">
          {/* 1단계: 장소 선택 (13개 장소) */}
          <div className="rounded-2xl bg-white border border-slate-200 shadow-sm p-5 sm:p-6 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-lg sm:text-xl font-bold text-slate-900 inline-flex items-center gap-2">
                <MapPin className="w-5 h-5 text-blue-600" aria-hidden="true" />
                <span>장소 선택</span>
              </h2>
              <span className="text-xs sm:text-sm text-slate-500">
                총 {locations.length}개 장소 (사용자 지정 포함)
              </span>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-2.5">
              {locations.map((loc) => {
                const selected = loc.id === selectedLocationId;
                return (
                  <button
                    key={loc.id}
                    type="button"
                    onClick={() => handleSelectLocation(loc)}
                    data-testid={`english-location-${loc.id}`}
                    className={`flex items-center gap-2.5 rounded-xl border px-3.5 py-3 text-left transition-all ${
                      selected
                        ? 'border-blue-600 bg-blue-600 text-white shadow-sm ring-2 ring-blue-200'
                        : 'border-slate-200 bg-slate-50/70 text-slate-800 hover:border-blue-300 hover:bg-blue-50/60'
                    }`}
                  >
                    <span className="text-xl shrink-0" aria-hidden="true">
                      {loc.emoji}
                    </span>
                    <div className="min-w-0">
                      <div className="text-sm sm:text-base font-bold truncate">{loc.name_ko}</div>
                      <div
                        className={`text-xs truncate ${
                          selected ? 'text-blue-100' : 'text-slate-500'
                        }`}
                      >
                        {loc.name_en}
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>

            {selectedLocationId === 'custom' && (
              <div className="rounded-xl border border-blue-200 bg-blue-50/50 p-4 space-y-2">
                <label
                  htmlFor="english-custom-location-input"
                  className="block text-sm font-bold text-blue-950"
                >
                  원하는 장소 이름을 직접 입력해 주세요
                </label>
                <input
                  id="english-custom-location-input"
                  type="text"
                  data-testid="english-custom-location-input"
                  value={customLocationName}
                  onChange={(e) => setCustomLocationName(e.target.value)}
                  placeholder="예: 스타벅스 카페, 현지 병원, 백화점, 도서관, 헬스장..."
                  className="w-full rounded-xl border border-blue-300 bg-white px-4 py-2.5 text-sm sm:text-base text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-200"
                />
              </div>
            )}
          </div>

          {/* 2단계: 상황 선택 (기본 5개 + AI 추가 선정 + 사용자 직접 입력) */}
          {currentLocation && (
            <div className="rounded-2xl bg-white border border-slate-200 shadow-sm p-5 sm:p-6 space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-lg sm:text-xl font-bold text-slate-900 inline-flex items-center gap-2">
                  <MessageSquare className="w-5 h-5 text-blue-600" aria-hidden="true" />
                  <span>상황선택</span>
                </h2>
                <span className="text-xs sm:text-sm text-slate-500">
                  기본 6개 상황 (데이트 포함) · AI 추가 선정 · 직접 입력 가능
                </span>
              </div>

              {/* 상황 카드 목록 (3열 그리드 · 간결한 제목만 표시, 마우스 올릴 때 상세 내용 툴팁 표시) */}
              <div
                className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5"
                data-testid="english-situation-list"
              >
                {availableSituations.map((sit) => {
                  const selected = selectedSituation?.id === sit.id;
                  const isHovered = hoveredSituationId === sit.id;
                  const hasDetails = Boolean(
                    (sit.title_en && sit.title_en !== sit.title_ko) ||
                      sit.description_ko ||
                      sit.partner_role
                  );
                  return (
                    <div
                      key={sit.id}
                      className="relative"
                      onMouseEnter={() => setHoveredSituationId(sit.id)}
                      onMouseLeave={() =>
                        setHoveredSituationId((prev) => (prev === sit.id ? null : prev))
                      }
                    >
                      <button
                        type="button"
                        onClick={() => setSelectedSituationId(sit.id)}
                        onFocus={() => setHoveredSituationId(sit.id)}
                        onBlur={() =>
                          setHoveredSituationId((prev) => (prev === sit.id ? null : prev))
                        }
                        data-testid={`english-situation-${sit.id}`}
                        className={`w-full text-left rounded-xl border px-3.5 py-3 transition-all ${
                          selected
                            ? 'border-blue-600 bg-blue-50/80 ring-2 ring-blue-200'
                            : 'border-slate-200 bg-white hover:border-blue-300 hover:bg-slate-50'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-1.5">
                          <span className="text-sm sm:text-base font-bold text-slate-900 truncate">
                            {sit.title_ko}
                          </span>
                          <div className="flex items-center gap-1 shrink-0">
                            {sit.is_ai_generated && (
                              <span className="rounded-full bg-violet-100 border border-violet-200 px-2 py-0.5 text-[11px] font-bold text-violet-800">
                                AI
                              </span>
                            )}
                            {sit.is_custom_situation && (
                              <span className="rounded-full bg-emerald-100 border border-emerald-200 px-2 py-0.5 text-[11px] font-bold text-emerald-800">
                                직접
                              </span>
                            )}
                          </div>
                        </div>
                      </button>

                      {isHovered && hasDetails && (
                        <div
                          role="tooltip"
                          data-testid={`english-situation-detail-${sit.id}`}
                          className="pointer-events-none absolute left-0 right-0 bottom-full mb-2 z-30 rounded-xl border border-slate-700 bg-slate-900/95 px-4 py-3 text-left shadow-xl space-y-1.5"
                        >
                          <p className="text-sm font-bold text-white leading-snug">
                            {sit.title_ko}
                          </p>
                          {sit.title_en && sit.title_en !== sit.title_ko && (
                            <p className="text-xs sm:text-sm font-semibold text-sky-300 leading-snug">
                              {sit.title_en}
                            </p>
                          )}
                          {sit.description_ko && (
                            <p className="text-xs sm:text-sm text-slate-100 leading-snug">
                              {sit.description_ko}
                            </p>
                          )}
                          {sit.partner_role && (
                            <p className="text-xs text-slate-300 pt-0.5">
                              대화 상대: <strong className="text-white">{sit.partner_role}</strong>
                            </p>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>

              {/* AI 추가 상황 선정 + 사용자 직접 상황 입력 */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 pt-2 border-t border-slate-100">
                {/* AI 추가 상황 선정 */}
                <div className="rounded-xl border border-violet-200 bg-violet-50/40 p-4 space-y-2.5">
                  <div className="flex items-center gap-1.5 text-sm font-bold text-violet-950">
                    <Wand2 className="w-4 h-4 text-violet-600" aria-hidden="true" />
                    <span>AI로 새로운 상황 추가 선정</span>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      type="text"
                      value={aiHint}
                      onChange={(e) => setAiHint(e.target.value)}
                      data-testid="english-ai-hint-input"
                      placeholder="원하는 키워드 (선택, 예: 비상 상황, 할인, 알레르기)"
                      className="flex-1 min-w-[180px] rounded-xl border border-violet-200 bg-white px-3.5 py-2 text-sm text-slate-900 focus:border-violet-500 focus:outline-none focus:ring-2 focus:ring-violet-200"
                    />
                    <button
                      type="button"
                      onClick={handleGenerateSituations}
                      disabled={generatingSituations}
                      data-testid="english-generate-situations-btn"
                      className="inline-flex items-center gap-1.5 rounded-xl bg-violet-600 px-4 py-2 text-sm font-bold text-white hover:bg-violet-700 disabled:opacity-50 shrink-0"
                    >
                      {generatingSituations ? (
                        <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                      ) : (
                        <Sparkles className="w-4 h-4" aria-hidden="true" />
                      )}
                      <span>{generatingSituations ? '상황 생성 중...' : 'AI 추가 상황 생성'}</span>
                    </button>
                  </div>
                </div>

                {/* 사용자 직접 상황 입력 */}
                <form
                  onSubmit={handleAddCustomSituation}
                  className="rounded-xl border border-emerald-200 bg-emerald-50/40 p-4 space-y-2.5"
                >
                  <div className="flex items-center gap-1.5 text-sm font-bold text-emerald-950">
                    <Plus className="w-4 h-4 text-emerald-600" aria-hidden="true" />
                    <span>사용자가 직접 상황 입력하기</span>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      type="text"
                      value={customSituationInput}
                      onChange={(e) => setCustomSituationInput(e.target.value)}
                      data-testid="english-custom-situation-input"
                      placeholder="예: 와이파이 비밀번호 물어보고 충전기 빌리기"
                      className="flex-1 min-w-[180px] rounded-xl border border-emerald-200 bg-white px-3.5 py-2 text-sm text-slate-900 focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-200"
                    />
                    <button
                      type="submit"
                      data-testid="english-add-custom-situation-btn"
                      className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-sm font-bold text-white hover:bg-emerald-700 shrink-0"
                    >
                      <Plus className="w-4 h-4" aria-hidden="true" />
                      <span>상황 추가</span>
                    </button>
                  </div>
                </form>
              </div>

              {/* 난이도 선택 + 대화 시작 버튼 */}
              <div className="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-slate-100">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-bold text-slate-700">회화 난이도:</span>
                  {difficulties.map((d) => (
                    <button
                      key={d.id}
                      type="button"
                      onClick={() => setDifficulty(d.id)}
                      data-testid={`english-difficulty-${d.id}`}
                      className={`rounded-full border px-3.5 py-1.5 text-sm font-bold transition-colors ${
                        difficulty === d.id
                          ? 'border-blue-600 bg-blue-600 text-white'
                          : 'border-slate-200 bg-slate-50 text-slate-700 hover:bg-blue-50'
                      }`}
                    >
                      {d.label_ko}
                    </button>
                  ))}
                </div>

                <button
                  type="button"
                  onClick={() => startConversation()}
                  disabled={startingChat || !selectedSituation}
                  data-testid="english-start-chat-btn"
                  className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-6 py-3 text-base font-bold text-white shadow-sm hover:bg-blue-700 disabled:opacity-50 transition-colors"
                >
                  {startingChat ? (
                    <Loader2 className="w-5 h-5 animate-spin" aria-hidden="true" />
                  ) : (
                    <MessageSquare className="w-5 h-5" aria-hidden="true" />
                  )}
                  <span>{startingChat ? '대화 준비 중...' : `이 상황으로 ${L.ko} 대화 시작`}</span>
                </button>
              </div>
            </div>
          )}
        </div>
      ) : (
        /* 실전 영어 회화 화면 */
        <div className="space-y-4" data-testid="english-chat-view">
          {/* 상단 장소·상황 맞춤 장면 그림 배너 */}
          <div
            data-testid="english-scene-banner"
            className="rounded-2xl bg-white border border-slate-200 shadow-sm overflow-hidden"
          >
            {/* 그림 위 헤더: 1행(장소·상황 정보 + 기본 제어) / 2행(음성·장면·특별상황 툴바) */}
            <div className="border-b border-slate-200 bg-white">
              <div className="px-5 py-4 flex flex-col md:flex-row md:items-start md:justify-between gap-3">
                <div className="space-y-1.5 min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xl" aria-hidden="true">
                      {activeSession?.location?.emoji || '🌍'}
                    </span>
                    <span
                      data-testid="english-active-location"
                      className="rounded-full bg-blue-600 px-3 py-0.5 text-sm font-bold text-white"
                    >
                      {activeSession?.location?.name_ko} ({activeSession?.location?.name_en})
                    </span>
                    <span className="rounded-full bg-slate-100 border border-slate-200 px-2.5 py-0.5 text-xs font-semibold text-slate-700">
                      상대 역할: {activeSession?.situation?.partner_role}
                    </span>
                    <span className="rounded-full bg-indigo-100 border border-indigo-200 px-2.5 py-0.5 text-xs font-semibold text-indigo-800">
                      {difficulties.find((d) => d.id === activeSession?.difficulty)?.label_ko ||
                        activeSession?.difficulty}
                    </span>
                    {sceneIsAiGenerated && (
                      <span
                        data-testid="english-scene-ai-badge"
                        className="inline-flex items-center gap-1 rounded-full bg-violet-600 px-3 py-0.5 text-xs font-bold text-white"
                      >
                        <Sparkles className="w-3.5 h-3.5" aria-hidden="true" />
                        <span>AI 생성 장면</span>
                      </span>
                    )}
                  </div>
                  <h2
                    data-testid="english-active-situation"
                    className="text-lg sm:text-xl font-bold text-slate-900 leading-snug"
                  >
                    {activeSession?.situation?.title_ko}
                  </h2>
                  {activeSession?.situation?.description_ko && (
                    <p
                      data-testid="english-active-situation-desc"
                      className="text-xs sm:text-sm text-slate-600 leading-relaxed"
                    >
                      {activeSession.situation.description_ko}
                    </p>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() =>
                      startConversation(
                        activeSession?.location,
                        activeSession?.situation,
                        activeSession?.difficulty
                      )
                    }
                    disabled={startingChat}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 px-3.5 py-2 text-sm font-semibold text-slate-800 disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`w-4 h-4 ${startingChat ? 'animate-spin' : ''}`}
                      aria-hidden="true"
                    />
                    <span>처음부터 다시</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setMode('setup')}
                    data-testid="english-change-scenario-btn"
                    className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 hover:bg-slate-950 px-4 py-2 text-sm font-bold text-white shadow-xs"
                  >
                    <ArrowLeft className="w-4 h-4" aria-hidden="true" />
                    <span>장소·상황 변경</span>
                  </button>
                </div>
              </div>

              {/* 2행 툴바: 음성(성별·톤·자동읽기) 및 장면·특별상황 */}
              <div className="px-5 py-2.5 bg-slate-50/80 border-t border-slate-100 flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      setVoiceGender((g) => (g === 'male' ? 'female' : 'male'))
                    }
                    data-testid="english-voice-gender-toggle"
                    title={`상대방 ${L.ko} 읽기 목소리 성별 전환 (남성/여성)`}
                    className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs sm:text-sm font-bold transition-colors ${
                      voiceGender === 'male'
                        ? 'border-indigo-300 bg-indigo-50 hover:bg-indigo-100 text-indigo-900'
                        : 'border-pink-200 bg-pink-50 hover:bg-pink-100 text-pink-900'
                    }`}
                  >
                    <span>
                      {voiceGender === 'male' ? '상대: 남성 목소리' : '상대: 여성 목소리'}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      setLearnerVoiceGender((g) => (g === 'male' ? 'female' : 'male'))
                    }
                    data-testid="english-learner-voice-gender-toggle"
                    title={`대화당사자(내 입력) ${L.ko} 읽기 목소리 성별 전환 (그림 주인공 기준 자동 설정)`}
                    className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs sm:text-sm font-bold transition-colors ${
                      learnerVoiceGender === 'male'
                        ? 'border-sky-300 bg-sky-50 hover:bg-sky-100 text-sky-900'
                        : 'border-rose-200 bg-rose-50 hover:bg-rose-100 text-rose-900'
                    }`}
                  >
                    <span>
                      {learnerVoiceGender === 'male'
                        ? '내 목소리: 남성'
                        : '내 목소리: 여성'}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      setVoiceTone((t) => (t === 'date' ? 'default' : 'date'))
                    }
                    data-testid="english-voice-tone-toggle"
                    title="데이트 등 친밀한 톤과 기본 안내 톤 전환"
                    className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs sm:text-sm font-bold transition-colors ${
                      voiceTone === 'date'
                        ? 'border-rose-300 bg-rose-50 hover:bg-rose-100 text-rose-800'
                        : 'border-slate-200 bg-white hover:bg-slate-100 text-slate-700'
                    }`}
                  >
                    <span>{voiceTone === 'date' ? '💕 친밀한 톤' : '기본 톤'}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setAutoSpeak((v) => {
                        const next = !v;
                        if (!next) stopSpeech();
                        return next;
                      });
                    }}
                    aria-pressed={autoSpeak}
                    data-testid="english-auto-speak-toggle"
                    className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs sm:text-sm font-bold transition-colors ${
                      autoSpeak
                        ? 'bg-sky-600 hover:bg-sky-700 text-white ring-2 ring-sky-200'
                        : 'border border-sky-200 bg-sky-50 hover:bg-sky-100 text-sky-900'
                    }`}
                  >
                    {autoSpeak ? (
                      <Volume2 className="w-4 h-4" aria-hidden="true" />
                    ) : (
                      <VolumeX className="w-4 h-4" aria-hidden="true" />
                    )}
                    <span>{autoSpeak ? '자동 읽기 ON' : '자동 읽기 OFF'}</span>
                  </button>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      requestAiSceneImage(
                        activeSession?.location,
                        activeSession?.situation,
                        sceneImageUrl
                      )
                    }
                    disabled={generatingScene}
                    data-testid="english-generate-scene-btn"
                    className="inline-flex items-center gap-1.5 rounded-xl border border-violet-200 bg-violet-50 hover:bg-violet-100 px-3 py-1.5 text-xs sm:text-sm font-bold text-violet-800 disabled:opacity-50 transition-colors"
                  >
                    <Wand2 className="w-4 h-4 text-violet-600" aria-hidden="true" />
                    <span>{sceneIsAiGenerated ? 'AI 그림 다시 그리기' : 'AI 맞춤 그림 그리기'}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setSpecialConditionDraft(activeSpecialCondition);
                      setShowSpecialPanel((v) => !v);
                    }}
                    data-testid="english-special-condition-btn"
                    className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs sm:text-sm font-bold shadow-xs transition-colors ${
                      activeSpecialCondition
                        ? 'bg-amber-500 hover:bg-amber-600 text-white ring-2 ring-amber-200'
                        : 'border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-950'
                    }`}
                  >
                    <Zap className="w-4 h-4" aria-hidden="true" />
                    <span>{activeSpecialCondition ? '특별 상황 변경' : '특별 상황 설정'}</span>
                  </button>
                </div>
              </div>
            </div>

            <div className="relative h-[448px] sm:h-[576px] w-full bg-gradient-to-br from-sky-900 via-blue-800 to-indigo-900">
              {generatingScene ? (
                <div
                  data-testid="english-scene-loading"
                  className="absolute inset-0 flex flex-col items-center justify-center gap-2.5 text-white bg-slate-900/60"
                >
                  <Loader2 className="w-8 h-8 animate-spin text-sky-300" aria-hidden="true" />
                  <p className="text-sm sm:text-base font-bold">
                    AI가 &apos;{activeSession?.location?.name_ko}&apos; 상황에 맞는 그림을 그리고
                    있습니다...
                  </p>
                  <p className="text-xs text-sky-200 font-mono">
                    {(modelInfo.image_provider || 'openai').toUpperCase()} · {modelInfo.image_model}
                  </p>
                </div>
              ) : sceneImageUrl ? (
                <img
                  src={sceneImageUrl}
                  alt={`${activeSession?.location?.name_ko || ''} — ${activeSession?.situation?.title_ko || ''}`}
                  data-testid="english-scene-image"
                  className="w-full h-full object-cover object-[center_25%]"
                />
              ) : (
                <div className="absolute inset-0 flex items-center justify-center text-sky-100 text-sm">
                  장면 그림을 준비하고 있습니다...
                </div>
              )}
            </div>
            {sceneFallbackNotice && (
              <div className="bg-amber-50 border-t border-amber-200 px-4 py-2 text-xs text-amber-800">
                {sceneFallbackNotice}
              </div>
            )}
          </div>

          {/* 활성화된 특별 상황 표시 배너 */}
          {activeSpecialCondition && !showSpecialPanel && (
            <div
              data-testid="english-active-special-banner"
              className="rounded-2xl border border-amber-300 bg-amber-50 px-4 py-3 flex flex-wrap items-center justify-between gap-2 shadow-xs"
            >
              <div className="flex items-center gap-2 text-sm sm:text-base font-bold text-amber-950">
                <Zap className="w-4 h-4 text-amber-600 shrink-0" aria-hidden="true" />
                <span>적용 중인 특별 상황:</span>
                <span className="font-semibold text-amber-900">{activeSpecialCondition}</span>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setSpecialConditionDraft(activeSpecialCondition);
                    setShowSpecialPanel(true);
                  }}
                  className="rounded-lg border border-amber-300 bg-white hover:bg-amber-100 px-3 py-1 text-xs font-bold text-amber-900"
                >
                  변경
                </button>
                <button
                  type="button"
                  onClick={handleClearSpecialCondition}
                  data-testid="english-special-condition-clear-btn"
                  className="rounded-lg bg-amber-200/80 hover:bg-amber-300 px-3 py-1 text-xs font-bold text-amber-950"
                >
                  해제
                </button>
              </div>
            </div>
          )}

          {/* 대화 중 특별 상황(돌발 변수) 설정 패널 */}
          {showSpecialPanel && (
            <div
              data-testid="english-special-condition-panel"
              className="rounded-2xl border border-amber-300 bg-amber-50/95 p-5 shadow-md space-y-3.5"
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <SlidersHorizontal className="w-4 h-4 text-amber-700" aria-hidden="true" />
                  <h3 className="text-base font-bold text-amber-950">
                    대화 중 특별 상황 설정 (돌발 변수 추가·변경)
                  </h3>
                </div>
                <button
                  type="button"
                  onClick={() => setShowSpecialPanel(false)}
                  className="rounded-lg p-1 text-amber-800 hover:bg-amber-200/60"
                  aria-label="닫기"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>

              <p className="text-xs sm:text-sm text-amber-900">
                예: 표 매진, 연속 좌석 없음, 품절, 지연, 결제 오류 등 예상치 못한 상황을 대화
                중간에 넣어 실전 대처 {L.ko}를 연습할 수 있습니다.
              </p>

              {specialPresets.length > 0 && (
                <div className="flex flex-wrap gap-2">
                  {specialPresets.map((preset, pIdx) => (
                    <button
                      key={pIdx}
                      type="button"
                      onClick={() => setSpecialConditionDraft(preset)}
                      data-testid={`english-special-preset-${pIdx}`}
                      className={`rounded-full border px-3 py-1.5 text-xs sm:text-sm font-semibold transition-colors ${
                        specialConditionDraft === preset
                          ? 'border-amber-600 bg-amber-500 text-white'
                          : 'border-amber-300 bg-white text-amber-950 hover:bg-amber-100'
                      }`}
                    >
                      ⚡ {preset}
                    </button>
                  ))}
                </div>
              )}

              <input
                type="text"
                value={specialConditionDraft}
                onChange={(e) => setSpecialConditionDraft(e.target.value)}
                data-testid="english-special-condition-input"
                placeholder="특별 상황을 직접 입력하세요 (예: 2자리를 요청했는데 연속된 자리가 없음)"
                className="w-full rounded-xl border border-amber-300 bg-white px-4 py-2.5 text-sm sm:text-base text-slate-900 focus:border-amber-500 focus:outline-none focus:ring-2 focus:ring-amber-200"
              />

              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  {activeSpecialCondition && (
                    <button
                      type="button"
                      onClick={() => {
                        handleClearSpecialCondition();
                        setShowSpecialPanel(false);
                      }}
                      className="rounded-xl border border-rose-200 bg-rose-50 hover:bg-rose-100 px-3.5 py-2 text-xs sm:text-sm font-bold text-rose-700"
                    >
                      특별 상황 해제
                    </button>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={applyingSpecial || !specialConditionDraft.trim()}
                    onClick={() => handleApplySpecialCondition({ triggerReply: false })}
                    data-testid="english-special-condition-apply-btn"
                    className="rounded-xl border border-amber-400 bg-white hover:bg-amber-100 px-4 py-2 text-xs sm:text-sm font-bold text-amber-950 disabled:opacity-50"
                  >
                    설정만 적용 (다음 턴 반영)
                  </button>
                  <button
                    type="button"
                    disabled={applyingSpecial || !specialConditionDraft.trim()}
                    onClick={() => handleApplySpecialCondition({ triggerReply: true })}
                    data-testid="english-special-condition-trigger-btn"
                    className="inline-flex items-center gap-1.5 rounded-xl bg-amber-600 hover:bg-amber-700 px-4 py-2 text-xs sm:text-sm font-bold text-white shadow-xs disabled:opacity-50"
                  >
                    {applyingSpecial ? (
                      <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                    ) : (
                      <Zap className="w-4 h-4" aria-hidden="true" />
                    )}
                    <span>적용 후 상대방 바로 반응</span>
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* 풀와이드 대화창 (대화 글자 1.5배 확대) */}
          <div className="rounded-2xl bg-white border border-slate-200 shadow-sm overflow-hidden flex flex-col min-h-[620px]">
            <div
              data-testid="english-messages-list"
              className="flex-1 overflow-y-auto p-5 sm:p-6 space-y-5 bg-slate-50/50 max-h-[580px]"
            >
              {messages.map((msg, idx) => {
                const isUser = msg.role === 'user';
                const showKo = Boolean(visibleTranslations[msg.message_id]);
                const isTranslating = Boolean(translatingIds[msg.message_id]);
                const fb = msg.feedback;

                return (
                  <div key={msg.message_id || idx} className="space-y-2.5">
                    {msg.special_condition_event && (
                      <div className="flex justify-center">
                        <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-300 bg-amber-50 px-3.5 py-1 text-xs font-bold text-amber-900">
                          <Zap className="w-3.5 h-3.5 text-amber-600" aria-hidden="true" />
                          <span>특별 상황 발생: {msg.special_condition_event}</span>
                        </span>
                      </div>
                    )}
                    <div className={`flex ${isUser ? 'justify-end' : 'justify-start'}`}>
                      <div
                        className={`max-w-[88%] rounded-2xl px-5 py-4 text-[22px] sm:text-[24px] leading-relaxed shadow-xs space-y-2.5 ${
                          isUser
                            ? 'bg-blue-600 text-white rounded-br-sm'
                            : 'bg-white border border-slate-200 text-slate-900 rounded-bl-sm'
                        }`}
                      >
                        {!isUser && (
                          <span className="block text-sm font-bold text-blue-700">
                            {activeSession?.situation?.partner_role || `${L.nameEn} Partner`}
                          </span>
                        )}
                        <div className="whitespace-pre-wrap">{msg.text}</div>

                        {isUser && (
                          <div className="pt-2 border-t border-blue-500/40 flex justify-end">
                            <button
                              type="button"
                              onClick={() =>
                                handleSpeakText(
                                  msg.text,
                                  `user-msg-${msg.message_id || idx}`,
                                  learnerVoiceGender,
                                  'default'
                                )
                              }
                              data-testid={`english-user-speak-btn-${msg.message_id || idx}`}
                              className="inline-flex items-center gap-1.5 rounded-lg border border-white/30 bg-white/15 px-3 py-1 text-xs sm:text-sm font-bold text-white hover:bg-white/25 transition-colors"
                            >
                              {loadingSpeakKey === `user-msg-${msg.message_id || idx}` ? (
                                <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
                              ) : speakingKey === `user-msg-${msg.message_id || idx}` ? (
                                <Square className="w-3.5 h-3.5" aria-hidden="true" />
                              ) : (
                                <Volume2 className="w-3.5 h-3.5" aria-hidden="true" />
                              )}
                              <span>
                                {speakingKey === `user-msg-${msg.message_id || idx}`
                                  ? '정지'
                                  : '음성 듣기'}
                              </span>
                            </button>
                          </div>
                        )}

                        {!isUser && (
                          <div className="pt-2 border-t border-slate-100 flex flex-wrap items-center gap-2">
                            <button
                              type="button"
                              onClick={() =>
                                handleSpeakText(msg.text, `msg-${msg.message_id}`)
                              }
                              data-testid={`english-speak-btn-${msg.message_id}`}
                              className="inline-flex items-center gap-1.5 rounded-lg border border-sky-200 bg-sky-50 px-3 py-1.5 text-sm font-bold text-sky-800 hover:bg-sky-100"
                            >
                              {loadingSpeakKey === `msg-${msg.message_id}` ? (
                                <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                              ) : speakingKey === `msg-${msg.message_id}` ? (
                                <Square className="w-4 h-4" aria-hidden="true" />
                              ) : (
                                <Volume2 className="w-4 h-4" aria-hidden="true" />
                              )}
                              <span>
                                {speakingKey === `msg-${msg.message_id}` ? '정지' : '음성 듣기'}
                              </span>
                            </button>
                            <button
                              type="button"
                              onClick={() => handleToggleTranslate(msg)}
                              disabled={isTranslating}
                              data-testid={`english-translate-btn-${msg.message_id}`}
                              className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-sm font-bold text-blue-800 hover:bg-blue-100 disabled:opacity-50"
                            >
                              {isTranslating ? (
                                <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                              ) : (
                                <Languages className="w-4 h-4" aria-hidden="true" />
                              )}
                              <span>{showKo ? '한국어 번역 숨기기' : '한국어 번역'}</span>
                            </button>
                          </div>
                        )}

                        {!isUser && showKo && msg.korean_translation && (
                          <div
                            data-testid={`english-ko-translation-${msg.message_id}`}
                            className="rounded-xl border border-blue-200 bg-blue-50/70 p-3.5 text-[18px] sm:text-[20px] text-slate-800 whitespace-pre-wrap leading-relaxed"
                          >
                            <span className="block text-xs font-bold text-blue-800 mb-1">
                              한국어 번역
                            </span>
                            {msg.korean_translation}
                          </div>
                        )}
                      </div>
                    </div>

                    {/* 사용자 영어 문장 피드백: 기본은 아이콘만 표시, 클릭 시 설명·예시문·추천 표현 열림 */}
                    {isUser && fb && (() => {
                      const fbKey = msg.message_id || `msg_${idx}`;
                      const isFbOpen = Boolean(openFeedbackIds[fbKey]);
                      const toggleFb = () =>
                        setOpenFeedbackIds((prev) => ({ ...prev, [fbKey]: !prev[fbKey] }));

                      return (
                        <div className="flex flex-col items-end gap-2">
                          <button
                            type="button"
                            onClick={toggleFb}
                            data-testid={
                              fb.is_natural
                                ? `english-natural-icon-${idx}`
                                : `english-correction-icon-${idx}`
                            }
                            aria-expanded={isFbOpen}
                            aria-label={
                              fb.is_natural
                                ? '자연스러운 표현 코멘트 및 추천 표현 보기'
                                : `교정 설명 및 자연스러운 ${L.ko} 예시문 보기`
                            }
                            title={
                              fb.is_natural
                                ? '자연스러운 표현 코멘트 및 추천 표현 보기'
                                : `교정 설명 및 자연스러운 ${L.ko} 예시문 보기`
                            }
                            className={`relative inline-flex items-center justify-center w-10 h-10 rounded-full border shadow-xs transition-all ${
                              fb.is_natural
                                ? isFbOpen
                                  ? 'border-emerald-500 bg-emerald-600 text-white ring-2 ring-emerald-200'
                                  : 'border-emerald-300 bg-emerald-50 text-emerald-600 hover:bg-emerald-100'
                                : isFbOpen
                                  ? 'border-amber-500 bg-amber-500 text-white ring-2 ring-amber-200'
                                  : 'border-amber-300 bg-amber-50 text-amber-600 hover:bg-amber-100'
                            }`}
                          >
                            {fb.is_natural ? (
                              <CheckCircle2 className="w-5 h-5" aria-hidden="true" />
                            ) : (
                              <Lightbulb className="w-5 h-5" aria-hidden="true" />
                            )}
                            {!isFbOpen && !fb.is_natural && (
                              <span
                                className="absolute -top-0.5 -right-0.5 w-2.5 h-2.5 rounded-full bg-amber-500 ring-2 ring-white"
                                aria-hidden="true"
                              />
                            )}
                          </button>

                          {isFbOpen &&
                            (fb.is_natural ? (
                              <div
                                data-testid={`english-natural-badge-${idx}`}
                                className="w-full max-w-[88%] rounded-2xl border border-emerald-200 bg-emerald-50/90 p-4 space-y-2 shadow-xs"
                              >
                                <div className="inline-flex items-center gap-2 text-sm sm:text-base font-bold text-emerald-900">
                                  <CheckCircle2
                                    className="w-5 h-5 text-emerald-600 shrink-0"
                                    aria-hidden="true"
                                  />
                                  <span>{fb.praise_ko || `자연스러운 ${L.ko} 표현이에요!`}</span>
                                </div>
                                {Array.isArray(fb.alternative_expressions) &&
                                  fb.alternative_expressions.length > 0 && (
                                    <div className="pt-1.5 border-t border-emerald-200/80 space-y-1.5">
                                      <span className="block text-xs font-bold text-emerald-800">
                                        방금 말한 문장의 다른 표현 (같은 뜻)
                                      </span>
                                      <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                                        {fb.alternative_expressions.map((alt, aIdx) => {
                                          const altSpeakKey = `alt-${idx}-${aIdx}`;
                                          return (
                                            <div
                                              key={aIdx}
                                              className="rounded-xl bg-white border border-emerald-200 px-3.5 py-2 space-y-1"
                                            >
                                              <div className="flex items-center justify-between gap-2">
                                                <span className="text-sm sm:text-base font-bold text-slate-900">
                                                  “{alt.en}”
                                                </span>
                                                <div className="flex items-center gap-1.5 shrink-0">
                                                  {alt.nuance && (
                                                    <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-bold text-emerald-800">
                                                      {alt.nuance}
                                                    </span>
                                                  )}
                                                  <button
                                                    type="button"
                                                    onClick={() =>
                                                      handleSpeakText(
                                                        alt.en,
                                                        altSpeakKey,
                                                        learnerVoiceGender,
                                                        'default'
                                                      )
                                                    }
                                                    data-testid={`english-alt-speak-btn-${idx}-${aIdx}`}
                                                    className="inline-flex items-center gap-1 rounded-lg border border-sky-200 bg-sky-50 hover:bg-sky-100 px-2 py-0.5 text-[11px] font-bold text-sky-800"
                                                  >
                                                    {loadingSpeakKey === altSpeakKey ? (
                                                      <Loader2 className="w-3 h-3 animate-spin" aria-hidden="true" />
                                                    ) : speakingKey === altSpeakKey ? (
                                                      <Square className="w-3 h-3" aria-hidden="true" />
                                                    ) : (
                                                      <Volume2 className="w-3 h-3" aria-hidden="true" />
                                                    )}
                                                    <span>{speakingKey === altSpeakKey ? '정지' : '듣기'}</span>
                                                  </button>
                                                </div>
                                              </div>
                                              {alt.ko && (
                                                <p className="text-xs sm:text-sm text-slate-600">
                                                  {alt.ko}
                                                </p>
                                              )}
                                            </div>
                                          );
                                        })}
                                      </div>
                                    </div>
                                  )}
                              </div>
                            ) : (
                              <div
                                data-testid={`english-correction-card-${idx}`}
                                className="w-full max-w-[88%] rounded-2xl border border-amber-300 bg-amber-50/90 p-4 sm:p-5 space-y-2.5 shadow-xs"
                              >
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <span className="inline-flex items-center gap-1.5 text-sm sm:text-base font-bold text-amber-950">
                                    <Lightbulb
                                      className="w-5 h-5 text-amber-600"
                                      aria-hidden="true"
                                    />
                                    <span>자연스러운 {L.ko} 예시문</span>
                                  </span>
                                  {fb.detected_issue_ko && (
                                    <span className="rounded-full bg-white border border-amber-200 px-3 py-0.5 text-xs font-bold text-amber-800">
                                      {fb.detected_issue_ko}
                                    </span>
                                  )}
                                </div>

                                {Array.isArray(fb.natural_examples) &&
                                  fb.natural_examples.length > 0 && (
                                    <ul className="space-y-2">
                                      {fb.natural_examples.map((ex, eIdx) => (
                                        <li
                                          key={eIdx}
                                          className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-white border border-amber-200 px-4 py-2.5 text-[18px] sm:text-[20px] font-semibold text-slate-900"
                                        >
                                          <span>“{ex}”</span>
                                          <div className="flex items-center gap-1.5 shrink-0">
                                            <button
                                              type="button"
                                              onClick={() =>
                                                handleSpeakText(
                                                  ex,
                                                  `ex-${idx}-${eIdx}`,
                                                  learnerVoiceGender,
                                                  'default'
                                                )
                                              }
                                              data-testid={`english-example-speak-btn-${idx}-${eIdx}`}
                                              className="inline-flex items-center gap-1 rounded-lg border border-sky-200 bg-sky-50 hover:bg-sky-100 px-2.5 py-1 text-xs sm:text-sm font-bold text-sky-800"
                                            >
                                              {loadingSpeakKey === `ex-${idx}-${eIdx}` ? (
                                                <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
                                              ) : speakingKey === `ex-${idx}-${eIdx}` ? (
                                                <Square className="w-3.5 h-3.5" aria-hidden="true" />
                                              ) : (
                                                <Volume2 className="w-3.5 h-3.5" aria-hidden="true" />
                                              )}
                                              <span>{speakingKey === `ex-${idx}-${eIdx}` ? '정지' : '듣기'}</span>
                                            </button>
                                            <button
                                              type="button"
                                              onClick={() => setDraftMessage(ex)}
                                              className="rounded-lg bg-amber-100 hover:bg-amber-200 px-3 py-1 text-xs sm:text-sm font-bold text-amber-900"
                                            >
                                              입력창에 넣기
                                            </button>
                                          </div>
                                        </li>
                                      ))}
                                    </ul>
                                  )}

                                {fb.explanation_ko && (
                                  <p className="text-sm sm:text-base text-amber-950 leading-relaxed">
                                    {fb.explanation_ko}
                                  </p>
                                )}
                              </div>
                            ))}
                        </div>
                      );
                    })()}
                  </div>
                );
              })}

              {sendingMsg && (
                <div className="flex items-center gap-2 text-base text-slate-500 pl-2">
                  <Loader2 className="w-5 h-5 animate-spin text-blue-600" aria-hidden="true" />
                  <span>상대방이 답변하고 문장을 살펴보고 있습니다...</span>
                </div>
              )}
              <div ref={messagesEndRef} />
            </div>

            {/* 대화 중 추천 표현(아이콘 클릭 시 표시) + 입력창 */}
            <form
              onSubmit={handleSendMessage}
              className="border-t border-slate-200 bg-white p-4 sm:p-5 space-y-3.5"
            >
              {recommendedExpressions.length > 0 && showExpressions && (
                <div className="space-y-2">
                  <div className="text-xs font-bold text-indigo-800">
                    상대방 말에 이어갈 다음 답변 추천 표현 (클릭하면 입력창에 들어갑니다)
                  </div>
                  <div
                    className="grid grid-cols-1 md:grid-cols-2 gap-2.5"
                    data-testid="english-recommended-expressions-panel"
                  >
                    {recommendedExpressions.map((expr, idx) => {
                      const exprSpeakKey = `rec-expr-${idx}`;
                      return (
                        <div
                          key={idx}
                          className="flex items-stretch gap-2 rounded-xl border border-indigo-100 bg-indigo-50/45 hover:border-indigo-300 hover:bg-indigo-50 px-3 py-2 transition-colors"
                        >
                          <button
                            type="button"
                            onClick={() => setDraftMessage(expr.en)}
                            data-testid={`english-recommended-expr-${idx}`}
                            className="flex-1 text-left space-y-1 min-w-0"
                          >
                            <div className="flex items-start justify-between gap-2">
                              <span className="text-base font-bold text-slate-900 leading-snug">
                                {expr.en}
                              </span>
                              {expr.nuance && (
                                <span className="shrink-0 rounded-full bg-white border border-indigo-200 px-2 py-0.5 text-xs font-bold text-indigo-700">
                                  {expr.nuance}
                                </span>
                              )}
                            </div>
                            {expr.ko && (
                              <p className="text-xs sm:text-sm text-slate-600">{expr.ko}</p>
                            )}
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              handleSpeakText(
                                expr.en,
                                exprSpeakKey,
                                learnerVoiceGender,
                                'default'
                              )
                            }
                            data-testid={`english-expr-speak-btn-${idx}`}
                            aria-label="추천 표현 음성 듣기"
                            title="음성 듣기"
                            className="inline-flex items-center justify-center rounded-lg border border-sky-200 bg-sky-50 hover:bg-sky-100 px-2.5 text-xs font-bold text-sky-800 shrink-0"
                          >
                            {loadingSpeakKey === exprSpeakKey ? (
                              <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                            ) : speakingKey === exprSpeakKey ? (
                              <Square className="w-4 h-4" aria-hidden="true" />
                            ) : (
                              <Volume2 className="w-4 h-4" aria-hidden="true" />
                            )}
                          </button>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              <div className="flex items-end gap-3">
                {recommendedExpressions.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setShowExpressions((v) => !v)}
                    data-testid="english-expressions-toggle-btn"
                    aria-expanded={showExpressions}
                    aria-label="다음 답변 추천 표현 보기"
                    title="다음 답변 추천 표현 보기"
                    className={`relative inline-flex items-center justify-center w-12 h-12 rounded-xl border transition-all shrink-0 ${
                      showExpressions
                        ? 'border-indigo-500 bg-indigo-600 text-white ring-2 ring-indigo-200'
                        : 'border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100'
                    }`}
                  >
                    <BookMarked className="w-6 h-6" aria-hidden="true" />
                    <span
                      className={`absolute -top-1.5 -right-1.5 min-w-[20px] h-5 px-1 rounded-full text-[11px] font-bold flex items-center justify-center shadow-xs ${
                        showExpressions
                          ? 'bg-white text-indigo-700'
                          : 'bg-indigo-600 text-white'
                      }`}
                    >
                      {recommendedExpressions.length}
                    </span>
                  </button>
                )}
                <textarea
                  rows={2}
                  data-testid="english-chat-input"
                  value={draftMessage}
                  onChange={(e) => setDraftMessage(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault();
                      handleSendMessage(e);
                    }
                  }}
                  placeholder={`${L.ko}로 자유롭게 말해 보세요! 어색한 문장이면 자연스러운 예시문을 따로 알려드립니다... (Enter 전송)`}
                  className="flex-1 rounded-xl border border-slate-300 bg-slate-50 px-4 py-3 text-[20px] sm:text-[22px] text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-200 resize-none"
                />
                <button
                  type="button"
                  disabled={!draftMessage.trim()}
                  onClick={() =>
                    handleSpeakText(
                      draftMessage,
                      'draft-preview',
                      learnerVoiceGender,
                      'default'
                    )
                  }
                  data-testid="english-draft-speak-btn"
                  title={`입력한 ${L.ko} 문장 미리 듣기`}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-sky-200 bg-sky-50 hover:bg-sky-100 px-4 py-4 text-sm sm:text-base font-bold text-sky-800 disabled:opacity-45 shrink-0"
                >
                  {loadingSpeakKey === 'draft-preview' ? (
                    <Loader2 className="w-5 h-5 animate-spin" aria-hidden="true" />
                  ) : speakingKey === 'draft-preview' ? (
                    <Square className="w-5 h-5" aria-hidden="true" />
                  ) : (
                    <Volume2 className="w-5 h-5" aria-hidden="true" />
                  )}
                  <span className="hidden sm:inline">
                    {speakingKey === 'draft-preview' ? '정지' : '미리 듣기'}
                  </span>
                </button>
                <button
                  type="submit"
                  disabled={sendingMsg || !draftMessage.trim()}
                  data-testid="english-chat-send-btn"
                  className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-6 py-4 text-base font-bold text-white hover:bg-blue-700 disabled:opacity-50 shrink-0"
                >
                  {sendingMsg ? (
                    <Loader2 className="w-5 h-5 animate-spin" aria-hidden="true" />
                  ) : (
                    <Send className="w-5 h-5" aria-hidden="true" />
                  )}
                  <span>전송</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
