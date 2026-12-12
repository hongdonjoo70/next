import { useCallback, useEffect, useRef, useState } from 'react';
import {
  BookOpen,
  Download,
  Image as ImageIcon,
  Landmark,
  Loader2,
  Palette,
  Sparkles,
  Upload,
  Wand2,
} from 'lucide-react';
import { ServiceBadgeIcon } from '../../components/ServiceIconCard';
import { callArtDocent } from './api';

const QUICK_QUESTIONS = [
  '이 그림의 핵심 감상 포인트를 알려줘',
  '빛과 색채, 구도가 어떻게 표현되었는지 설명해줘',
  '작품이 그려진 시대적 배경과 숨은 의미가 궁금해',
];

function sanitizeFilename(raw) {
  return (raw || 'art_docent')
    .replace(/[\\/:*?"<>|]+/g, '_')
    .replace(/\s+/g, '_')
    .slice(0, 60);
}

export default function ArtDocentApp({ service }) {
  const slug = service.slug;
  const uploadInputRef = useRef(null);

  const [artworks, setArtworks] = useState([]);
  const [styles, setStyles] = useState([
    { id: 'docent', label: '미술관 도슨트 상세 해설' },
    { id: 'easy', label: '어린이·입문자 쉬운 설명' },
    { id: 'story', label: '그림 속 스토리텔링' },
    { id: 'expert', label: '미술사·기법 심층 분석' },
  ]);
  const [providerInfo, setProviderInfo] = useState({
    provider: 'openai',
    vision_model: 'gpt-6-luna',
  });
  const [selectedArtworkId, setSelectedArtworkId] = useState('');
  const [uploadedImage, setUploadedImage] = useState(null); // { dataUrl, name }
  const [customTitle, setCustomTitle] = useState('');
  const [style, setStyle] = useState('docent');
  const [question, setQuestion] = useState('');

  const [loadingInit, setLoadingInit] = useState(true);
  const [explaining, setExplaining] = useState(false);
  const [result, setResult] = useState(null);
  const [errorMsg, setErrorMsg] = useState('');
  const [saveNotice, setSaveNotice] = useState('');

  const loadCatalog = useCallback(async () => {
    setLoadingInit(true);
    setErrorMsg('');
    try {
      const res = await callArtDocent(slug, 'list_artworks');
      const list = res?.artworks || [];
      setArtworks(list);
      if (Array.isArray(res?.styles) && res.styles.length > 0) {
        setStyles(res.styles);
      }
      setProviderInfo({
        provider: res?.provider || 'openai',
        vision_model: res?.vision_model || 'gpt-6-luna',
      });
      if (list.length > 0) {
        setSelectedArtworkId((prev) => prev || list[0].id);
      }
    } catch (err) {
      setErrorMsg(
        err.response?.data?.detail || '명화 갤러리 목록을 불러오지 못했습니다.'
      );
    } finally {
      setLoadingInit(false);
    }
  }, [slug]);

  useEffect(() => {
    loadCatalog();
  }, [loadCatalog]);

  useEffect(() => {
    const onSettingsUpdated = () => {
      loadCatalog();
    };
    window.addEventListener('ai-settings-updated', onSettingsUpdated);
    return () => window.removeEventListener('ai-settings-updated', onSettingsUpdated);
  }, [loadCatalog]);

  const selectedArtwork =
    !uploadedImage && selectedArtworkId
      ? artworks.find((a) => a.id === selectedArtworkId) || null
      : null;

  const handleSelectArtwork = (artworkId) => {
    setUploadedImage(null);
    setCustomTitle('');
    setSelectedArtworkId(artworkId);
    setResult(null);
    setErrorMsg('');
    setSaveNotice('');
  };

  const handleUploadImage = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (!file.type.startsWith('image/')) {
      setErrorMsg('이미지 파일(.jpg, .png, .webp 등)만 업로드할 수 있습니다.');
      e.target.value = '';
      return;
    }
    if (file.size > 6 * 1024 * 1024) {
      setErrorMsg('6MB 이하의 이미지 파일을 선택해 주세요.');
      e.target.value = '';
      return;
    }
    const reader = new FileReader();
    reader.onload = (ev) => {
      const dataUrl = String(ev.target?.result || '');
      if (dataUrl.startsWith('data:image/')) {
        setUploadedImage({ dataUrl, name: file.name });
        setCustomTitle(file.name.replace(/\.[^.]+$/, ''));
        setResult(null);
        setErrorMsg('');
        setSaveNotice('');
      }
    };
    reader.readAsDataURL(file);
    e.target.value = '';
  };

  const handleExplain = async (overrideQuestion = null) => {
    if (!selectedArtwork && !uploadedImage) {
      setErrorMsg('해설할 명화를 선택하거나 그림 파일을 업로드해 주세요.');
      return;
    }
    const effectiveQuestion =
      typeof overrideQuestion === 'string' ? overrideQuestion : question;

    setExplaining(true);
    setErrorMsg('');
    setSaveNotice('');
    try {
      const payload = uploadedImage
        ? {
            image_data_url: uploadedImage.dataUrl,
            custom_title: customTitle.trim() || uploadedImage.name,
            style,
            question: effectiveQuestion.trim() || undefined,
          }
        : {
            artwork_id: selectedArtwork.id,
            style,
            question: effectiveQuestion.trim() || undefined,
          };

      const res = await callArtDocent(slug, 'explain_image', payload);
      setResult(res);
      if (res?.provider || res?.vision_model) {
        setProviderInfo({
          provider: res.provider || providerInfo.provider,
          vision_model: res.vision_model || providerInfo.vision_model,
        });
      }
    } catch (err) {
      setErrorMsg(
        err.response?.data?.detail ||
          'AI 비전 모델로 그림을 해설하는 중 오류가 발생했습니다.'
      );
    } finally {
      setExplaining(false);
    }
  };

  const handleDownloadTxt = () => {
    if (!result) return;
    const title =
      result.artwork?.title_ko || result.custom_title || 'AI_그림_해설';
    const lines = [
      `제목: ${title}`,
      result.artwork
        ? `작가: ${result.artwork.artist_ko} (${result.artwork.year}) · ${result.artwork.movement}`
        : '출처: 사용자 업로드 그림',
      `비전 AI 모델: ${(result.provider || 'openai').toUpperCase()} · ${result.vision_model}`,
      `해설 스타일: ${result.style_label || result.style}`,
      result.question ? `추가 질문: ${result.question}` : '',
      '',
      ...(result.sections || []).flatMap((s) => [
        `[${s.title}]`,
        s.content,
        '',
      ]),
    ].filter((line) => line !== undefined);

    const blob = new Blob([lines.join('\n')], {
      type: 'text/plain;charset=utf-8',
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    const filename = `${sanitizeFilename(title)}_AI해설.txt`;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    setSaveNotice(`'${filename}' 파일로 해설이 저장되었습니다.`);
  };

  const activeImageSrc = uploadedImage
    ? uploadedImage.dataUrl
    : selectedArtwork?.image_url || '';
  const activeTitle = uploadedImage
    ? customTitle || uploadedImage.name
    : selectedArtwork
    ? `${selectedArtwork.title_ko} (${selectedArtwork.title_en})`
    : '';

  return (
    <div className="space-y-6" data-testid="art-docent-app">
      {/* 상단 서비스 헤더 */}
      <div className="rounded-2xl bg-white border border-slate-200 shadow-sm p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3.5">
            <ServiceBadgeIcon
              iconKey={service.icon_key || 'Image'}
              badgeColor={service.badge_color || 'indigo'}
            />
            <div>
              <div className="inline-flex items-center gap-1.5 rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-semibold text-indigo-700 mb-1">
                <Palette className="w-3.5 h-3.5" aria-hidden="true" />
                <span>AI Art Docent · 비전 그림 해설 서비스</span>
              </div>
              <h1
                data-testid="art-docent-title"
                className="text-xl font-bold text-slate-900"
              >
                그림·명화 해설 도슨트
              </h1>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <span
              data-testid="art-docent-vision-model"
              className="inline-flex items-center gap-1.5 rounded-full bg-indigo-50 border border-indigo-200 px-3 py-1.5 text-xs font-mono font-semibold text-indigo-800"
            >
              <Sparkles className="w-3.5 h-3.5 text-indigo-600" aria-hidden="true" />
              <span>
                {(providerInfo.provider || 'openai').toUpperCase()} ·{' '}
                {providerInfo.vision_model}
              </span>
            </span>

            <input
              ref={uploadInputRef}
              type="file"
              accept="image/*"
              onChange={handleUploadImage}
              data-testid="art-upload-input"
              className="hidden"
            />
            <button
              type="button"
              onClick={() => uploadInputRef.current?.click()}
              data-testid="art-upload-btn"
              className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 transition-colors"
            >
              <Upload className="w-3.5 h-3.5" aria-hidden="true" />
              <span>내 그림 올리기</span>
            </button>
          </div>
        </div>

        <p className="mt-3 pt-3 border-t border-slate-100 text-xs text-slate-500">
          비전 모델 자동 연동: <strong>OpenAI → 기본 모델</strong> ·{' '}
          <strong>NVIDIA → google/paligemma</strong> ·{' '}
          <strong>사용자 설정(Custom) → qwen3-vl-32b</strong> (상단 Model 설정에 따라 자동 전환)
        </p>

        {errorMsg && (
          <div
            role="alert"
            className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3.5 py-2 text-xs text-red-700"
          >
            {errorMsg}
          </div>
        )}
      </div>

      {/* 세계 명화 10선 갤러리 */}
      <section className="rounded-2xl bg-white border border-slate-200 shadow-sm p-5">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
          <div className="flex items-center gap-2">
            <ImageIcon className="w-4 h-4 text-indigo-600" aria-hidden="true" />
            <h2 className="text-base font-bold text-slate-900">
              세계 명화 10선 갤러리
            </h2>
          </div>
          <span className="text-xs text-slate-500">
            명화를 클릭하거나 우측 상단에서 내 그림을 올려 AI 해설을 받아보세요 ({artworks.length}작품)
          </span>
        </div>

        {loadingInit ? (
          <div className="py-10 text-center text-sm text-slate-500">
            세계 명화 10선을 불러오는 중입니다...
          </div>
        ) : (
          <div
            data-testid="masterpiece-gallery"
            className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-5 gap-3"
          >
            {artworks.map((art) => {
              const isSelected = !uploadedImage && selectedArtworkId === art.id;
              return (
                <button
                  key={art.id}
                  type="button"
                  onClick={() => handleSelectArtwork(art.id)}
                  data-testid={`masterpiece-card-${art.id}`}
                  aria-pressed={isSelected}
                  className={`group text-left rounded-xl overflow-hidden border transition-all bg-white ${
                    isSelected
                      ? 'border-indigo-500 ring-2 ring-indigo-300 shadow-md'
                      : 'border-slate-200 hover:border-indigo-300 hover:shadow-sm'
                  }`}
                >
                  <div className="aspect-[4/3] bg-slate-900 overflow-hidden">
                    <img
                      src={art.image_url}
                      alt={`${art.title_ko} - ${art.artist_ko}`}
                      loading="lazy"
                      className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-300"
                    />
                  </div>
                  <div className="p-2.5">
                    <div className="text-xs font-bold text-slate-900 truncate">
                      {art.title_ko}
                    </div>
                    <div className="text-[11px] text-slate-500 truncate mt-0.5">
                      {art.artist_ko} · {art.year}
                    </div>
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </section>

      {/* 메인 감상 & AI 해설 패널 */}
      {!loadingInit && (selectedArtwork || uploadedImage) && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          {/* 왼쪽: 선택된 그림 감상 프레임 */}
          <div className="lg:col-span-5 rounded-2xl bg-white border border-slate-200 shadow-sm overflow-hidden">
            <div className="bg-slate-950 p-4 flex items-center justify-center min-h-[300px]">
              <img
                src={activeImageSrc}
                alt={activeTitle}
                data-testid="art-selected-image"
                className="max-h-[460px] w-auto max-w-full rounded-lg shadow-lg object-contain border border-white/10"
              />
            </div>

            <div className="p-5 space-y-3">
              {uploadedImage ? (
                <div className="space-y-2">
                  <span className="inline-flex items-center rounded-full bg-emerald-50 border border-emerald-200 px-2.5 py-0.5 text-xs font-semibold text-emerald-700">
                    직접 업로드한 그림
                  </span>
                  <input
                    type="text"
                    value={customTitle}
                    onChange={(e) => setCustomTitle(e.target.value)}
                    placeholder="그림 제목 (선택 입력)"
                    data-testid="art-custom-title-input"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none"
                  />
                </div>
              ) : (
                <>
                  <div>
                    <h3
                      data-testid="art-selected-title"
                      className="text-lg font-bold text-slate-900"
                    >
                      {selectedArtwork.title_ko}
                    </h3>
                    <p className="text-xs text-slate-500">
                      {selectedArtwork.title_en}
                    </p>
                  </div>

                  <div className="flex flex-wrap gap-2 text-xs">
                    <span className="rounded-full bg-indigo-50 border border-indigo-200 px-2.5 py-0.5 font-semibold text-indigo-700">
                      {selectedArtwork.artist_ko}
                    </span>
                    <span className="rounded-full bg-slate-100 border border-slate-200 px-2.5 py-0.5 text-slate-700">
                      {selectedArtwork.year}
                    </span>
                    <span className="rounded-full bg-violet-50 border border-violet-200 px-2.5 py-0.5 text-violet-700">
                      {selectedArtwork.movement}
                    </span>
                  </div>

                  <div className="flex items-center gap-1.5 text-xs text-slate-600">
                    <Landmark className="w-3.5 h-3.5 text-slate-400 shrink-0" aria-hidden="true" />
                    <span>{selectedArtwork.museum}</span>
                  </div>

                  <p className="text-xs text-slate-600 leading-relaxed pt-2 border-t border-slate-100">
                    {selectedArtwork.summary_hint}
                  </p>
                </>
              )}
            </div>
          </div>

          {/* 오른쪽: 해설 옵션, 질문 입력 및 AI 해설 결과 */}
          <div className="lg:col-span-7 space-y-5">
            <div className="rounded-2xl bg-white border border-slate-200 shadow-sm p-5 space-y-4">
              <div>
                <div className="text-xs font-bold text-slate-700 mb-2">
                  해설 스타일 선택
                </div>
                <div className="flex flex-wrap gap-2">
                  {styles.map((st) => (
                    <button
                      key={st.id}
                      type="button"
                      disabled={explaining}
                      onClick={() => setStyle(st.id)}
                      data-testid={`art-style-${st.id}`}
                      className={`rounded-lg px-3 py-1.5 text-xs font-semibold border transition-colors ${
                        style === st.id
                          ? 'bg-indigo-600 text-white border-indigo-600'
                          : 'bg-slate-50 text-slate-700 border-slate-200 hover:bg-slate-100'
                      }`}
                    >
                      {st.label}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <label
                  htmlFor="art-question-input"
                  className="block text-xs font-bold text-slate-700 mb-1.5"
                >
                  궁금한 점 추가 질문 (선택)
                </label>
                <input
                  id="art-question-input"
                  type="text"
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                  disabled={explaining}
                  placeholder="예: 이 그림에서 빛과 색채가 어떤 역할을 하나요?"
                  data-testid="art-question-input"
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200"
                />
                <div className="flex flex-wrap gap-1.5 mt-2">
                  {QUICK_QUESTIONS.map((q, idx) => (
                    <button
                      key={q}
                      type="button"
                      disabled={explaining}
                      onClick={() => {
                        setQuestion(q);
                        handleExplain(q);
                      }}
                      data-testid={`art-quick-q-${idx}`}
                      className="rounded-full border border-indigo-200 bg-indigo-50/70 px-3 py-1 text-xs text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
                    >
                      {q}
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex justify-end pt-2 border-t border-slate-100">
                <button
                  type="button"
                  disabled={explaining}
                  onClick={() => handleExplain()}
                  data-testid="art-explain-btn"
                  className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 transition-colors shadow-sm"
                >
                  {explaining ? (
                    <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                  ) : (
                    <Wand2 className="w-4 h-4" aria-hidden="true" />
                  )}
                  <span>
                    {explaining ? 'AI가 그림을 분석하는 중...' : 'AI 그림 해설 요청'}
                  </span>
                </button>
              </div>
            </div>

            {explaining && (
              <div
                role="status"
                data-testid="art-explain-loading"
                className="rounded-2xl border border-indigo-200 bg-indigo-50/70 p-5 flex items-center gap-3 text-sm text-indigo-900"
              >
                <Loader2 className="w-5 h-5 animate-spin text-indigo-600 shrink-0" aria-hidden="true" />
                <div>
                  <div className="font-bold">
                    AI 비전 모델({providerInfo.vision_model})이 그림을 살펴보고 있습니다...
                  </div>
                  <div className="text-xs text-indigo-700 mt-0.5">
                    구도, 색채, 표현 기법과 감상 포인트를 정리하고 있습니다.
                  </div>
                </div>
              </div>
            )}

            {result && !explaining && (
              <div
                data-testid="art-explanation-result"
                className="rounded-2xl bg-white border border-slate-200 shadow-sm overflow-hidden"
              >
                <div className="px-5 py-3.5 bg-slate-50 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <BookOpen className="w-4 h-4 text-indigo-600" aria-hidden="true" />
                    <span className="text-sm font-bold text-slate-900">
                      AI 도슨트 해설 결과
                    </span>
                    <span
                      data-testid="art-result-model-badge"
                      className="rounded-full bg-indigo-100 text-indigo-800 px-2.5 py-0.5 text-xs font-mono font-semibold"
                    >
                      {(result.provider || 'openai').toUpperCase()} · {result.vision_model}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={handleDownloadTxt}
                    data-testid="art-save-txt-btn"
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                  >
                    <Download className="w-3.5 h-3.5 text-indigo-600" aria-hidden="true" />
                    <span>해설 저장 (.txt)</span>
                  </button>
                </div>

                {saveNotice && (
                  <div
                    role="status"
                    className="mx-5 mt-4 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs text-emerald-800"
                  >
                    {saveNotice}
                  </div>
                )}

                <div className="p-5 space-y-4">
                  {(result.sections || []).map((sec, idx) => (
                    <article
                      key={`${sec.title}-${idx}`}
                      data-testid={`art-explanation-section-${idx}`}
                      className="rounded-xl border border-slate-100 bg-slate-50/70 p-4 space-y-1.5"
                    >
                      <h4 className="text-sm font-bold text-indigo-900">
                        {sec.title}
                      </h4>
                      <p className="text-sm text-slate-800 leading-relaxed whitespace-pre-line">
                        {sec.content}
                      </p>
                    </article>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
