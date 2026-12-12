import { useRef, useState } from 'react';
import {
  Clock,
  FileUp,
  Layers,
  Loader2,
  MapPin,
  Sparkles,
  Wand2,
} from 'lucide-react';
import AiGenerationProgress from './AiGenerationProgress';
import { callStoryTree } from './api';

const SAMPLE_TITLE = '안개 낀 항구의 오래된 등대';
const SAMPLE_DRAFT = `비 내리는 밤, 민수는 할아버지가 남긴 낡은 열쇠 하나를 들고 폐쇄된 등대 앞에 섰다.

등대 문을 열자 먼지 쌓인 나선형 계단 끝에서 희미한 푸른 빛이 흘러내리고 있었다.

꼭대기 방에 도착한 민수는 멈춰 선 줄 알았던 등대 렌즈 옆에서 날짜가 내일로 적힌 항해 일지를 발견했다.`;

export default function DraftInputStep({
  slug,
  onProjectCreated,
  onCancel,
  hasExistingProjects,
}) {
  const fileInputRef = useRef(null);
  const [title, setTitle] = useState('');
  const [sourceText, setSourceText] = useState('');
  const [locationInfo, setLocationInfo] = useState('');
  const [timeInfo, setTimeInfo] = useState('');
  const [relatedInfo, setRelatedInfo] = useState('');
  const [targetStages, setTargetStages] = useState(3);
  const [creating, setCreating] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  const handleFileUpload = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (ev) => {
      const content = String(ev.target?.result || '');
      setSourceText(content);
      if (!title.trim()) {
        setTitle(file.name.replace(/\.[^.]+$/, ''));
      }
      setErrorMsg('');
    };
    reader.readAsText(file, 'utf-8');
    e.target.value = '';
  };

  const handleLoadSample = () => {
    setTitle(SAMPLE_TITLE);
    setSourceText(SAMPLE_DRAFT);
    setLocationInfo('안개 낀 동해안 외딴 항구와 폐쇄된 석조 등대');
    setTimeInfo('가랑비가 내리는 깊은 자정');
    setRelatedInfo('낡은 황동 열쇠에는 할아버지의 이니셜과 비밀 좌표가 새겨져 있다.');
    setErrorMsg('');
  };

  const handleQuickAutoExpandAndIllustrate = async (e) => {
    e?.preventDefault?.();
    if (!sourceText.trim()) {
      setErrorMsg('자동 확장할 초안 텍스트를 입력하거나 .txt 파일을 불러와 주세요.');
      return;
    }
    setCreating(true);
    setErrorMsg('');
    try {
      const projectTitle =
        title.trim() || sourceText.trim().slice(0, 32) || '새 AI 스토리북';
      const paragraphs = sourceText
        .trim()
        .split(/\n{2,}/)
        .map((p) => p.trim())
        .filter(Boolean);
      const segments = (paragraphs.length > 0 ? paragraphs : [sourceText.trim()]).map(
        (text, idx) => ({
          title: paragraphs.length > 1 ? `장면 ${idx + 1}` : projectTitle,
          story_text: text,
        })
      );

      const created = await callStoryTree(slug, 'create_project', {
        title: projectTitle,
        source_text: sourceText.trim(),
        segments,
        auto_expand: false,
      });
      const autoRes = await callStoryTree(slug, 'auto_expand_story', {
        project_id: created.project.project_id,
        location_info: locationInfo.trim(),
        time_info: timeInfo.trim(),
        related_info: relatedInfo.trim(),
        target_stages: Number(targetStages),
        generate_image: true,
      });
      onProjectCreated(autoRes, 'auto-story');
    } catch (err) {
      const detail = err.response?.data?.detail;
      setErrorMsg(
        typeof detail === 'string'
          ? detail
          : '자동 확장 및 삽화 생성 중 오류가 발생했습니다.'
      );
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="space-y-6" data-testid="story-draft-step">
      {creating && (
        <AiGenerationProgress
          title={`AI가 ${targetStages}단계 스토리 자동 확장 및 삽화를 생성하는 중입니다...`}
          description="초안과 지역·시간·관련 정보를 분석해 중복 없이 이야기를 확장하고, 영문 번역 후 맞춤 삽화를 그리고 있습니다."
        />
      )}

      <form
        onSubmit={handleQuickAutoExpandAndIllustrate}
        className="rounded-2xl bg-white border border-slate-200 shadow-sm p-6"
      >
        <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
          <div>
            <h2 className="text-base font-bold text-slate-900">
              스토리 초안 입력 · 자동 확장 및 삽화 생성
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              초안 텍스트와 지역·시간·관련 정보를 입력하고 버튼을 누르면 AI가 자동으로 이야기를 확장하고 맞춤 삽화를 생성합니다.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input
              ref={fileInputRef}
              type="file"
              accept=".txt,text/plain"
              onChange={handleFileUpload}
              data-testid="story-file-input"
              className="hidden"
            />
            <button
              type="button"
              disabled={creating}
              onClick={() => fileInputRef.current?.click()}
              data-testid="story-upload-btn"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              <FileUp className="w-3.5 h-3.5" aria-hidden="true" />
              <span>.txt 파일 불러오기</span>
            </button>
            <button
              type="button"
              disabled={creating}
              onClick={handleLoadSample}
              data-testid="story-sample-btn"
              className="inline-flex items-center gap-1.5 rounded-lg border border-violet-200 bg-violet-50 px-3 py-1.5 text-xs font-medium text-violet-700 hover:bg-violet-100 disabled:opacity-50"
            >
              <Sparkles className="w-3.5 h-3.5" aria-hidden="true" />
              <span>샘플 초안 채우기</span>
            </button>
            {hasExistingProjects && (
              <button
                type="button"
                disabled={creating}
                onClick={onCancel}
                className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-50"
              >
                스토리북으로 돌아가기
              </button>
            )}
          </div>
        </div>

        <div className="space-y-4">
          <div>
            <label
              htmlFor="story-project-title"
              className="block text-xs font-semibold text-slate-700 mb-1"
            >
              스토리 제목
            </label>
            <input
              id="story-project-title"
              type="text"
              disabled={creating}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="예: 안개 낀 항구의 오래된 등대"
              data-testid="story-title-input"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-violet-500 focus:outline-none focus:ring-2 focus:ring-violet-200 disabled:bg-slate-50"
            />
          </div>

          <div>
            <label
              htmlFor="story-draft-textarea"
              className="block text-xs font-semibold text-slate-700 mb-1"
            >
              줄거리 / 시놉시스 초안
            </label>
            <textarea
              id="story-draft-textarea"
              rows={5}
              disabled={creating}
              value={sourceText}
              onChange={(e) => setSourceText(e.target.value)}
              placeholder="이야기의 짧은 줄거리나 초안을 입력하세요."
              data-testid="story-source-textarea"
              className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm text-slate-900 leading-relaxed focus:border-violet-500 focus:outline-none focus:ring-2 focus:ring-violet-200 disabled:bg-slate-50"
            />
          </div>

          {/* 지역·시간·관련 정보 입력 */}
          <div className="rounded-xl border border-indigo-100 bg-indigo-50/40 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs font-bold text-indigo-900 flex items-center gap-1.5">
                <Layers className="w-3.5 h-3.5 text-indigo-600" aria-hidden="true" />
                <span>배경 및 관련 정보 (선택)</span>
              </div>
              <div className="flex items-center gap-2">
                <label
                  htmlFor="draft-target-stages"
                  className="text-[11px] font-medium text-slate-600"
                >
                  자동 확장 단계:
                </label>
                <select
                  id="draft-target-stages"
                  disabled={creating}
                  value={targetStages}
                  onChange={(e) => setTargetStages(Number(e.target.value))}
                  data-testid="draft-target-stages-select"
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-800 focus:border-indigo-500 focus:outline-none"
                >
                  <option value={3}>3단계 자동 확장 (권장)</option>
                  <option value={2}>2단계 자동 확장</option>
                  <option value={1}>1단계 자동 확장</option>
                </select>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
              <div>
                <label
                  htmlFor="draft-location-input"
                  className="flex items-center gap-1 text-[11px] font-semibold text-slate-700 mb-1"
                >
                  <MapPin className="w-3 h-3 text-blue-600" aria-hidden="true" />
                  <span>지역 정보</span>
                </label>
                <input
                  id="draft-location-input"
                  type="text"
                  disabled={creating}
                  value={locationInfo}
                  onChange={(e) => setLocationInfo(e.target.value)}
                  placeholder="예: 1920년대 안개 낀 부산 영도 부두"
                  data-testid="draft-location-input"
                  className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none disabled:bg-slate-50"
                />
              </div>
              <div>
                <label
                  htmlFor="draft-time-input"
                  className="flex items-center gap-1 text-[11px] font-semibold text-slate-700 mb-1"
                >
                  <Clock className="w-3 h-3 text-emerald-600" aria-hidden="true" />
                  <span>시간 정보</span>
                </label>
                <input
                  id="draft-time-input"
                  type="text"
                  disabled={creating}
                  value={timeInfo}
                  onChange={(e) => setTimeInfo(e.target.value)}
                  placeholder="예: 비가 내리는 깊은 자정"
                  data-testid="draft-time-input"
                  className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none disabled:bg-slate-50"
                />
              </div>
            </div>
            <div>
              <label
                htmlFor="draft-related-info"
                className="block text-[11px] font-semibold text-slate-700 mb-1"
              >
                관련 정보 텍스트
              </label>
              <textarea
                id="draft-related-info"
                rows={2}
                disabled={creating}
                value={relatedInfo}
                onChange={(e) => setRelatedInfo(e.target.value)}
                placeholder="예: 해당 상자는 장난감 상자이고 크기가 크다. 인물 설정·소품·배경 단서를 자유롭게 입력하세요."
                data-testid="draft-related-info-textarea"
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none disabled:bg-slate-50"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100">
            <div className="text-[11px] text-slate-500">
              그림 생성: <strong>AI 모델 영문 번역 → 삽화 생성</strong> (OPENAI: gpt-image-2.5-flare · NVIDIA: FLUX.3 [klein] · Custom: Qwen-Image)
            </div>
            <button
              type="submit"
              disabled={creating}
              data-testid="story-quick-auto-expand-btn"
              className="inline-flex items-center gap-2 rounded-xl bg-violet-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-violet-700 disabled:opacity-60 transition-colors shadow-sm"
            >
              {creating ? (
                <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
              ) : (
                <Wand2 className="w-4 h-4" aria-hidden="true" />
              )}
              <span>
                {creating
                  ? 'AI 자동 확장 및 삽화 생성 진행 중...'
                  : '자동 확장 및 삽화 생성'}
              </span>
            </button>
          </div>
        </div>

        {errorMsg && (
          <div
            role="alert"
            className="mt-4 rounded-lg border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-700"
          >
            {errorMsg}
          </div>
        )}
      </form>
    </div>
  );
}
