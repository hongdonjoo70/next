import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  CheckCircle2,
  Cpu,
  KeyRound,
  Layers,
  RotateCcw,
  Save,
  Server,
  Sliders,
  X,
} from 'lucide-react';
import apiClient from '../api/client';

export const PROVIDER_LABELS = {
  openai: 'OPENAI API',
  nvidia: 'NVIDIA API',
  custom: '사용자 설정',
};

const SLOT_KIND_BADGES = {
  text: { label: '텍스트 LLM', className: 'bg-indigo-50 text-indigo-700 border-indigo-200' },
  image: { label: '이미지 생성', className: 'bg-violet-50 text-violet-700 border-violet-200' },
  vision: { label: '비전(Vision)', className: 'bg-cyan-50 text-cyan-700 border-cyan-200' },
  embedding: { label: '임베딩(Embedding)', className: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  speech: { label: '음성 읽기(Speech)', className: 'bg-sky-50 text-sky-700 border-sky-200' },
};

function getRecommendedModelsForSlot(slotKind, providerId, providers) {
  const meta = (providers || []).find((p) => p.id === providerId);
  if (slotKind === 'embedding') {
    const list = [];
    if (meta?.embedding_model) list.push(meta.embedding_model);
    const fallbacks =
      providerId === 'openai'
        ? ['text-embedding-3-small', 'text-embedding-3-large']
        : providerId === 'nvidia'
        ? ['nvidia/nemotron-3.5-embed-8b', 'nvidia/nv-embedqa-e5-v5']
        : ['qwen3-embedding-4b', 'bge-m3'];
    fallbacks.forEach((m) => {
      if (!list.includes(m)) list.push(m);
    });
    return list;
  }
  if (slotKind === 'image') {
    const list = [];
    if (meta?.image_model) list.push(meta.image_model);
    const fallbacks =
      providerId === 'openai'
        ? ['gpt-image-2.5-flare', 'gpt-image-1', 'dall-e-3']
        : providerId === 'nvidia'
          ? ['black-forest-labs/flux-3-image-klein']
          : ['Qwen-Image', 'gpt-image-2.5-flare'];
    fallbacks.forEach((m) => {
      if (!list.includes(m)) list.push(m);
    });
    return list;
  }
  if (slotKind === 'vision') {
    const list = [];
    if (meta?.vision_model) list.push(meta.vision_model);
    if (meta?.default_model && !list.includes(meta.default_model)) {
      list.push(meta.default_model);
    }
    if (providerId === 'openai' && Array.isArray(meta?.models)) {
      meta.models.forEach((m) => {
        if (!list.includes(m)) list.push(m);
      });
    } else if (providerId === 'nvidia') {
      // NVIDIA VLM endpoint: https://ai.api.nvidia.com/v1/vlm/{model}
      ['google/paligemma'].forEach((m) => {
        if (!list.includes(m)) list.push(m);
      });
    } else {
      ['qwen3-vl-32b', 'google/paligemma'].forEach((m) => {
        if (!list.includes(m)) list.push(m);
      });
    }
    return list;
  }
  if (slotKind === 'speech') {
    const list = [];
    if (meta?.speech_model) list.push(meta.speech_model);
    const fallbacks =
      providerId === 'openai'
        ? ['gpt-4o-mini-tts', 'tts-1', 'tts-1-hd']
        : ['cosyvoice3-0.5b'];
    fallbacks.forEach((m) => {
      if (!list.includes(m)) list.push(m);
    });
    return list;
  }
  const baseModels = Array.isArray(meta?.models) ? [...meta.models] : [];
  if (providerId === 'custom' && !baseModels.includes('solar-open-100b')) {
    baseModels.unshift('solar-open-100b');
  }
  return baseModels;
}

export default function AiModelSettingsModal({ isOpen, onClose, onSettingsLoaded }) {
  const [settings, setSettings] = useState(null);
  const [provider, setProvider] = useState('openai');
  const [model, setModel] = useState('');
  const [customBaseUrl, setCustomBaseUrl] = useState('');
  const [temperature, setTemperature] = useState(0.7);
  // { [service_key]: { [slot_key]: { provider: '', model: '', custom_base_url: '' } } }
  const [serviceDraft, setServiceDraft] = useState({});
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [savedMsg, setSavedMsg] = useState('');

  const syncFormFromData = useCallback(
    (data) => {
      setSettings(data);
      setProvider(data.provider);
      setModel(data.model);
      const customMeta = (data.providers || []).find((p) => p.id === 'custom');
      setCustomBaseUrl(
        data.custom_base_url || customMeta?.default_base_url || 'http://localhost:11434/v1'
      );
      setTemperature(typeof data.temperature === 'number' ? data.temperature : 0.7);

      const nextDraft = {};
      (data.service_specs || []).forEach((svc) => {
        nextDraft[svc.service_key] = {};
        (svc.slots || []).forEach((slot) => {
          const ov = slot.override || {};
          nextDraft[svc.service_key][slot.slot_key] = {
            provider: ov.provider || '',
            model: ov.model || '',
            custom_base_url: ov.custom_base_url || '',
          };
        });
      });
      setServiceDraft(nextDraft);
      if (onSettingsLoaded) {
        onSettingsLoaded(data);
      }
    },
    [onSettingsLoaded]
  );

  const fetchSettings = useCallback(() => {
    setLoading(true);
    setErrorMsg('');
    return apiClient
      .get('/api/ai-settings/me')
      .then((res) => {
        syncFormFromData(res.data);
      })
      .catch((err) => {
        setErrorMsg(
          err.response?.data?.detail || 'AI API 설정을 불러오지 못했습니다.'
        );
      })
      .finally(() => {
        setLoading(false);
      });
  }, [syncFormFromData]);

  // Initial load for Header badge
  useEffect(() => {
    fetchSettings();
  }, [fetchSettings]);

  // When opening the modal, sync form from already-loaded settings (avoid racing background GET with user clicks)
  useEffect(() => {
    if (!isOpen) return;
    setErrorMsg('');
    setSavedMsg('');
    if (settings) {
      syncFormFromData(settings);
    } else {
      fetchSettings();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen]);

  // Escape key closes modal
  useEffect(() => {
    if (!isOpen) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [isOpen, onClose]);

  const providers = settings?.providers || [];
  const serviceSpecs = settings?.service_specs || [];

  const activeProviderMeta = useMemo(
    () => providers.find((p) => p.id === provider) || null,
    [providers, provider]
  );

  const handleSelectProvider = (nextProviderId) => {
    setProvider(nextProviderId);
    setErrorMsg('');
    setSavedMsg('');
    const meta = providers.find((p) => p.id === nextProviderId);
    if (!meta) return;
    if (settings && settings.provider === nextProviderId) {
      setModel(settings.model);
    } else {
      setModel(meta.default_model);
    }
    if (nextProviderId === 'custom' && !customBaseUrl.trim()) {
      setCustomBaseUrl(meta.default_base_url);
    }
  };

  const updateSlotField = (serviceKey, slotKey, field, value) => {
    setSavedMsg('');
    setServiceDraft((prev) => ({
      ...prev,
      [serviceKey]: {
        ...(prev[serviceKey] || {}),
        [slotKey]: {
          provider: prev[serviceKey]?.[slotKey]?.provider || '',
          model: prev[serviceKey]?.[slotKey]?.model || '',
          custom_base_url: prev[serviceKey]?.[slotKey]?.custom_base_url || '',
          [field]: value,
        },
      },
    }));
  };

  const resetSlot = (serviceKey, slotKey) => {
    setSavedMsg('');
    setServiceDraft((prev) => ({
      ...prev,
      [serviceKey]: {
        ...(prev[serviceKey] || {}),
        [slotKey]: { provider: '', model: '', custom_base_url: '' },
      },
    }));
  };

  const handleSave = async (e) => {
    e.preventDefault();
    setErrorMsg('');
    setSavedMsg('');

    if (!model.trim()) {
      setErrorMsg('공통 기본 모델명을 선택하거나 입력해 주세요.');
      return;
    }

    const serviceModelsPayload = {};
    Object.entries(serviceDraft).forEach(([svcKey, slotsObj]) => {
      const cleanedSlots = {};
      Object.entries(slotsObj || {}).forEach(([slotKey, vals]) => {
        const prov = (vals?.provider || '').trim() || null;
        const mdl = (vals?.model || '').trim() || null;
        const url = (vals?.custom_base_url || '').trim() || null;
        if (prov || mdl || url) {
          cleanedSlots[slotKey] = {
            provider: prov,
            model: mdl,
            custom_base_url: url,
          };
        }
      });
      if (Object.keys(cleanedSlots).length > 0) {
        serviceModelsPayload[svcKey] = cleanedSlots;
      }
    });

    setSaving(true);
    try {
      const res = await apiClient.put('/api/ai-settings/me', {
        provider,
        model: model.trim(),
        custom_base_url: provider === 'custom' ? customBaseUrl.trim() : null,
        temperature: Number(temperature),
        service_models: serviceModelsPayload,
      });
      syncFormFromData(res.data);
      setSavedMsg(
        `${PROVIDER_LABELS[res.data.provider] || res.data.provider} · ${res.data.model} 및 서비스별 모델 설정이 저장되었습니다.`
      );
      window.dispatchEvent(
        new CustomEvent('ai-settings-updated', { detail: res.data })
      );
    } catch (err) {
      const detail = err.response?.data?.detail;
      setErrorMsg(
        typeof detail === 'string'
          ? detail
          : Array.isArray(detail) && detail[0]?.msg
          ? detail[0].msg
          : 'AI API 설정 저장 중 오류가 발생했습니다.'
      );
    } finally {
      setSaving(false);
    }
  };

  if (!isOpen) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-xs p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="ai-model-modal-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <form
        onSubmit={handleSave}
        data-testid="ai-model-settings-panel"
        className="w-full max-w-4xl max-h-[90vh] flex flex-col rounded-2xl bg-white border border-slate-200 shadow-2xl overflow-hidden"
      >
        {/* 모달 헤더 */}
        <div className="px-6 py-4 bg-gradient-to-r from-slate-50 via-white to-indigo-50/60 border-b border-slate-200 flex items-center justify-between gap-3 shrink-0">
          <div className="flex items-center gap-3">
            <span className="inline-flex items-center justify-center w-10 h-10 rounded-xl bg-indigo-600 text-white shrink-0">
              <Cpu className="w-5 h-5" aria-hidden="true" />
            </span>
            <div>
              <h2
                id="ai-model-modal-title"
                className="text-base font-bold text-slate-900"
              >
                AI Model 설정 (공통 기본 &amp; 서비스별 다중 모델)
              </h2>
              <p className="text-xs text-slate-500 mt-0.5">
                공통 기본 AI 공급자를 선택하고, 각 서비스별·역할별(2개 이상 모델 포함)로 원하는 모델을 개별 지정할 수 있습니다.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="Model 설정 닫기"
            data-testid="ai-settings-close-btn"
            className="rounded-lg border border-slate-200 bg-white p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
          >
            <X className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>

        {/* 스크롤 본문 */}
        <div className="flex-1 overflow-y-auto p-6 space-y-6">
          {loading && !settings ? (
            <div className="py-12 text-center text-sm text-slate-500">
              AI 모델 설정을 불러오는 중...
            </div>
          ) : (
            <>
              {/* 1. 공통 기본 공급자 & 모델 */}
              <section className="space-y-4 rounded-xl border border-slate-200 bg-slate-50/40 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-bold text-slate-900 flex items-center gap-1.5">
                    <Sliders className="w-4 h-4 text-indigo-600" aria-hidden="true" />
                    <span>1. 공통 기본 AI 공급자 &amp; 모델</span>
                  </h3>
                  <span className="text-xs text-slate-500">
                    서비스별 개별 지정이 없는 항목에 자동 적용됩니다.
                  </span>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  {providers.map((item) => {
                    const selected = provider === item.id;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => handleSelectProvider(item.id)}
                        data-testid={`ai-provider-${item.id}`}
                        className={`text-left rounded-xl border p-3.5 transition-all ${
                          selected
                            ? 'border-indigo-500 bg-indigo-50/70 ring-1 ring-indigo-300 shadow-xs'
                            : 'border-slate-200 bg-white hover:border-slate-300'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2 mb-1">
                          <span className="text-sm font-bold text-slate-900">
                            {item.label}
                          </span>
                          <span
                            data-testid={`ai-key-status-${item.id}`}
                            className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                              item.api_key_configured
                                ? 'bg-emerald-100 text-emerald-800'
                                : 'bg-amber-100 text-amber-800'
                            }`}
                          >
                            <KeyRound className="w-2.5 h-2.5" aria-hidden="true" />
                            {item.api_key_configured ? 'Key 설정됨' : 'Key 미설정'}
                          </span>
                        </div>
                        <p className="text-[11px] text-slate-500 leading-relaxed">
                          {item.description}
                        </p>
                      </button>
                    );
                  })}
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div>
                    <label
                      htmlFor="ai-global-model-input"
                      className="block text-xs font-bold text-slate-700 mb-1"
                    >
                      공통 기본 모델명
                    </label>
                    <input
                      id="ai-global-model-input"
                      type="text"
                      value={model}
                      onChange={(e) => setModel(e.target.value)}
                      data-testid="ai-model-input"
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-mono text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200"
                    />
                    {activeProviderMeta?.models?.length > 0 && (
                      <div className="flex flex-wrap gap-1.5 mt-2">
                        {activeProviderMeta.models.map((m) => (
                          <button
                            key={m}
                            type="button"
                            onClick={() => setModel(m)}
                            data-testid={`ai-model-preset-${m}`}
                            className={`rounded-md px-2 py-0.5 text-[11px] font-mono border transition-colors ${
                              model === m
                                ? 'bg-indigo-600 text-white border-indigo-600'
                                : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-100'
                            }`}
                          >
                            {m}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="space-y-3">
                    {provider === 'custom' && (
                      <div>
                        <label
                          htmlFor="ai-custom-base-url"
                          className="flex items-center gap-1 text-xs font-bold text-slate-700 mb-1"
                        >
                          <Server className="w-3.5 h-3.5 text-slate-500" aria-hidden="true" />
                          <span>사용자 설정 Base URL</span>
                        </label>
                        <input
                          id="ai-custom-base-url"
                          type="url"
                          value={customBaseUrl}
                          onChange={(e) => setCustomBaseUrl(e.target.value)}
                          placeholder="http://localhost:11434/v1"
                          data-testid="ai-custom-base-url-input"
                          className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-mono text-slate-900 focus:border-indigo-500 focus:outline-none"
                        />
                      </div>
                    )}

                    <div>
                      <div className="flex items-center justify-between text-xs font-bold text-slate-700 mb-1">
                        <label htmlFor="ai-temp-range">창의성 (Temperature)</label>
                        <span className="font-mono text-indigo-700">
                          {Number(temperature).toFixed(1)}
                        </span>
                      </div>
                      <input
                        id="ai-temp-range"
                        type="range"
                        min={0}
                        max={2}
                        step={0.1}
                        value={temperature}
                        onChange={(e) => setTemperature(Number(e.target.value))}
                        data-testid="ai-temperature-input"
                        className="w-full accent-indigo-600"
                      />
                    </div>
                  </div>
                </div>
              </section>

              {/* 2. 서비스별 모델 개별 설정 (2개 이상 모델 포함) */}
              <section
                data-testid="per-service-models-section"
                className="space-y-3"
              >
                <div>
                  <h3 className="text-sm font-bold text-slate-900 flex items-center gap-1.5">
                    <Layers className="w-4 h-4 text-indigo-600" aria-hidden="true" />
                    <span>2. 서비스별 모델 개별 설정 (다중 모델 지원)</span>
                  </h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    각 AI 서비스마다 필요한 모델(텍스트·이미지·비전 등 2개 이상 포함)의 공급자와 모델명을 독립적으로 지정할 수 있습니다. 비워 두면 해당 공급자의 기본 모델이 자동 적용됩니다.
                  </p>
                </div>

                <div className="space-y-3">
                  {serviceSpecs.map((svc) => (
                    <div
                      key={svc.service_key}
                      data-testid={`service-model-card-${svc.service_key}`}
                      className="rounded-xl border border-slate-200 bg-white p-4 space-y-3"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-slate-100">
                        <div>
                          <div className="text-sm font-bold text-slate-900">
                            {svc.service_name}
                          </div>
                          <p className="text-xs text-slate-500">{svc.description}</p>
                        </div>
                        <span className="rounded-full bg-indigo-50 border border-indigo-200 px-2.5 py-0.5 text-[11px] font-semibold text-indigo-700">
                          모델 {svc.slots.length}개 설정 가능
                        </span>
                      </div>

                      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                        {svc.slots.map((slot) => {
                          const draft = serviceDraft[svc.service_key]?.[slot.slot_key] || {
                            provider: '',
                            model: '',
                            custom_base_url: '',
                          };
                          const effectiveProv = draft.provider || provider;
                          const kindBadge =
                            SLOT_KIND_BADGES[slot.kind] || SLOT_KIND_BADGES.text;
                          const recommendations = getRecommendedModelsForSlot(
                            slot.kind,
                            effectiveProv,
                            providers
                          );
                          const hasOverride = Boolean(
                            draft.provider || draft.model || draft.custom_base_url
                          );

                          return (
                            <div
                              key={slot.slot_key}
                              data-testid={`service-slot-${svc.service_key}-${slot.slot_key}`}
                              className={`rounded-xl border p-3.5 space-y-2.5 ${
                                hasOverride
                                  ? 'border-indigo-300 bg-indigo-50/35'
                                  : 'border-slate-200 bg-slate-50/50'
                              }`}
                            >
                              <div className="flex flex-wrap items-center justify-between gap-1.5">
                                <div className="flex items-center gap-1.5">
                                  <span
                                    className={`rounded-full border px-2 py-0.5 text-[10px] font-bold ${kindBadge.className}`}
                                  >
                                    {kindBadge.label}
                                  </span>
                                  <span className="text-xs font-bold text-slate-900">
                                    {slot.label}
                                  </span>
                                </div>
                                {hasOverride && (
                                  <button
                                    type="button"
                                    onClick={() => resetSlot(svc.service_key, slot.slot_key)}
                                    data-testid={`slot-reset-${svc.service_key}-${slot.slot_key}`}
                                    className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-600 hover:bg-slate-100"
                                  >
                                    <RotateCcw className="w-3 h-3" aria-hidden="true" />
                                    <span>기본값</span>
                                  </button>
                                )}
                              </div>

                              <p className="text-[11px] text-slate-500">
                                {slot.description}
                              </p>

                              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                                <div>
                                  <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                                    공급자
                                  </label>
                                  <select
                                    value={draft.provider}
                                    onChange={(e) =>
                                      updateSlotField(
                                        svc.service_key,
                                        slot.slot_key,
                                        'provider',
                                        e.target.value
                                      )
                                    }
                                    data-testid={`slot-provider-${svc.service_key}-${slot.slot_key}`}
                                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-indigo-500 focus:outline-none"
                                  >
                                    <option value="">
                                      공통 설정 따름 ({PROVIDER_LABELS[provider] || provider})
                                    </option>
                                    <option value="openai">OPENAI API</option>
                                    <option value="nvidia">NVIDIA API</option>
                                    <option value="custom">사용자 설정</option>
                                  </select>
                                </div>

                                <div>
                                  <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                                    모델명 (비우면 자동 기본값)
                                  </label>
                                  <input
                                    type="text"
                                    value={draft.model}
                                    onChange={(e) =>
                                      updateSlotField(
                                        svc.service_key,
                                        slot.slot_key,
                                        'model',
                                        e.target.value
                                      )
                                    }
                                    placeholder={`기본: ${slot.effective_model}`}
                                    data-testid={`slot-model-${svc.service_key}-${slot.slot_key}`}
                                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-mono text-slate-900 focus:border-indigo-500 focus:outline-none"
                                  />
                                </div>
                              </div>

                              {effectiveProv === 'custom' && (
                                <div>
                                  <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                                    사용자 설정 Endpoint URL (비우면 공통 Custom URL 사용)
                                  </label>
                                  <input
                                    type="url"
                                    value={draft.custom_base_url}
                                    onChange={(e) =>
                                      updateSlotField(
                                        svc.service_key,
                                        slot.slot_key,
                                        'custom_base_url',
                                        e.target.value
                                      )
                                    }
                                    placeholder={
                                      providers.find((p) => p.id === 'custom')?.default_base_url ||
                                      'https://open.hasa.re.kr/v1'
                                    }
                                    data-testid={`slot-base-url-${svc.service_key}-${slot.slot_key}`}
                                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-mono text-slate-900 focus:border-indigo-500 focus:outline-none"
                                  />
                                </div>
                              )}

                              {recommendations.length > 0 && (
                                <div className="flex flex-wrap gap-1">
                                  {recommendations.slice(0, 5).map((rec) => (
                                    <button
                                      key={rec}
                                      type="button"
                                      onClick={() =>
                                        updateSlotField(
                                          svc.service_key,
                                          slot.slot_key,
                                          'model',
                                          rec
                                        )
                                      }
                                      className={`rounded-md px-2 py-0.5 text-[10px] font-mono border transition-colors ${
                                        draft.model === rec
                                          ? 'bg-indigo-600 text-white border-indigo-600'
                                          : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-100'
                                      }`}
                                    >
                                      {rec}
                                    </button>
                                  ))}
                                </div>
                              )}

                              <div className="text-[11px] text-slate-500 pt-1 border-t border-slate-200/70">
                                현재 적용:{' '}
                                <span
                                  data-testid={`slot-effective-${svc.service_key}-${slot.slot_key}`}
                                  className="font-mono font-semibold text-indigo-700"
                                >
                                  {(slot.effective_provider || provider).toUpperCase()} ·{' '}
                                  {slot.effective_model}
                                </span>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              </section>
            </>
          )}
        </div>

        {/* 고정 하단 액션 바 */}
        <div className="px-6 py-3.5 bg-slate-50 border-t border-slate-200 flex flex-wrap items-center justify-between gap-3 shrink-0">
          <div className="min-w-0 flex-1">
            {errorMsg && (
              <div
                role="alert"
                className="text-xs font-medium text-red-700"
              >
                {errorMsg}
              </div>
            )}
            {savedMsg && (
              <div
                role="status"
                data-testid="ai-settings-saved-msg"
                className="inline-flex items-center gap-1.5 text-xs font-semibold text-emerald-700"
              >
                <CheckCircle2 className="w-4 h-4 shrink-0" aria-hidden="true" />
                <span>{savedMsg}</span>
              </div>
            )}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100"
            >
              닫기
            </button>
            <button
              type="submit"
              disabled={saving || loading}
              data-testid="ai-settings-save-btn"
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 transition-colors shadow-xs"
            >
              <Save className="w-3.5 h-3.5" aria-hidden="true" />
              <span>{saving ? '저장 중...' : 'Model 설정 저장'}</span>
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}
