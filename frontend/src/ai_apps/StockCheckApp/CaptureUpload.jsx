import { useRef, useState } from 'react';
import apiClient from '../../api/client';

// 캡처 업로드 (§17): 이미지 → 글자 옮기기 → 입력 칸에 채움 → 이용자가 고친 뒤 30초 체크.
// 이미지는 화면에서 줄여 보내기만 하고 어디에도 저장하지 않습니다.
const TYPES = ['image/png', 'image/jpeg', 'image/webp'];
const MAX_SIDE = 1600; // 긴 변. 더 줄이면 작은 글씨를 못 읽을 수 있음
const JPEG_QUALITY = 0.85;

// 브라우저 안에서 캔버스로 크기를 줄이고 JPEG로 바꿉니다 (전송량·AI 비용 절감).
async function shrink(file) {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = reject;
      el.src = url;
    });
    const scale = Math.min(1, MAX_SIDE / Math.max(img.naturalWidth, img.naturalHeight));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(img.naturalWidth * scale));
    canvas.height = Math.max(1, Math.round(img.naturalHeight * scale));
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#fff'; // JPEG는 투명을 못 담아, 투명 부분을 흰색으로 (검게 변하는 것 방지)
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL('image/jpeg', JPEG_QUALITY);
  } finally {
    URL.revokeObjectURL(url);
  }
}

// children(입력 폼)을 감싸 붙여넣기(Ctrl+V)·끌어다 놓기를 받습니다.
export default function CaptureUpload({ slug, hasText, onText, onFatal, children }) {
  const inputRef = useRef(null);
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState('');
  const [notice, setNotice] = useState(null); // { kind: 'ok' | 'warn', text }

  const handleFile = async (file) => {
    if (!file || busy) return;
    if (!TYPES.includes(file.type)) {
      setNotice({ kind: 'warn', text: 'PNG·JPG·WEBP 캡처 이미지만 올릴 수 있습니다.' });
      return;
    }
    if (hasText && !window.confirm('입력 칸의 글을 이미지에서 옮긴 글로 바꿀까요?')) return;

    setBusy(true);
    setNotice(null);
    try {
      const dataUrl = await shrink(file);
      setPreview(dataUrl);
      const res = await apiClient.post(`/api/ai-apps/${slug}/run`, {
        action: 'extract_text',
        image_data_url: dataUrl,
      });
      const out = res.data?.result ?? {};
      if (out.empty) {
        setNotice({ kind: 'warn', text: '글자를 찾지 못했습니다. 글을 직접 붙여 넣어 주세요.' });
        return;
      }
      onText(out.text);
      setNotice({
        kind: 'ok',
        text:
          '이미지에서 옮긴 글입니다. 숫자·회사 이름이 원본과 같은지 확인하고 고친 뒤 30초 체크를 누르세요.' +
          (out.truncated ? ' (4,000자가 넘어 뒷부분은 잘렸습니다)' : ''),
      });
    } catch (err) {
      const status = err.response?.status;
      if (!status || status >= 500) {
        onFatal(new Error(err.response?.data?.detail || '서비스 오류'));
        return;
      }
      setNotice({
        kind: 'warn',
        text:
          status === 429 // AI 이용이 몰린 것이라 캡처를 바꿀 필요가 없음
            ? '지금 AI 이용이 몰려 글자를 옮기지 못했습니다. 10초쯤 뒤에 같은 캡처를 다시 올려 주세요.'
            : '이미지를 읽을 수 없습니다. 다른 캡처를 올려 주세요.',
      });
    } finally {
      setBusy(false);
      if (inputRef.current) inputRef.current.value = ''; // 같은 파일을 다시 골라도 동작하게
    }
  };

  const onPaste = (e) => {
    const item = [...(e.clipboardData?.items || [])].find((i) => i.kind === 'file' && TYPES.includes(i.type));
    if (!item) return; // 글 붙여넣기는 원래대로 둠
    e.preventDefault();
    handleFile(item.getAsFile());
  };

  const onDrop = (e) => {
    const file = e.dataTransfer?.files?.[0];
    if (!file) return;
    e.preventDefault();
    handleFile(file);
  };

  return (
    <div onPaste={onPaste} onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
      <div className="mb-2 flex items-center gap-3">
        <button
          type="button"
          data-testid="stock-check-image-button"
          onClick={() => inputRef.current?.click()}
          disabled={busy}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 disabled:opacity-50"
        >
          캡처로 올리기
        </button>
        <input
          ref={inputRef}
          type="file"
          accept={TYPES.join(',')}
          data-testid="stock-check-image-input"
          className="hidden"
          onChange={(e) => handleFile(e.target.files?.[0])}
        />
        <span data-testid="stock-check-image-status" className="text-xs text-slate-500">
          {busy ? '이미지에서 글자를 옮기는 중…' : '캡처를 끌어다 놓거나 Ctrl+V로 붙여 넣어도 됩니다.'}
        </span>
        {preview && (
          <img src={preview} alt="올린 캡처 미리보기" className="ml-auto h-12 w-auto rounded border border-slate-200" />
        )}
      </div>
      {notice && (
        <p
          data-testid="stock-check-image-notice"
          data-kind={notice.kind}
          className={`mb-2 rounded-lg border p-2 text-xs ${
            notice.kind === 'ok'
              ? 'border-amber-200 bg-amber-50 text-amber-800'
              : 'border-red-200 bg-red-50 text-red-700'
          }`}
        >
          {notice.text}
        </p>
      )}
      {children}
    </div>
  );
}
