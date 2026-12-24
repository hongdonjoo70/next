import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Download,
  FolderCog,
  FolderOpen,
  KeyRound,
  Loader2,
  Unlink,
  Upload,
  X,
} from 'lucide-react';
import { useDataDirectory } from '../context/DataDirectoryContext';
import { BOOKCLUB_SUBDIR, DIARY_SUBDIR, SSHLOG_SUBDIR } from '../storage/dataDirectory';

/** Header modal: choose the local data folder shared by 그림일기(diary) and 독서토론(bookclub). */
export default function DataDirectorySettings({ isOpen, onClose }) {
  const dataDir = useDataDirectory();
  const { status, folderName, isVirtual } = dataDir;
  const importInputRef = useRef(null);
  const [backupNotice, setBackupNotice] = useState({ type: '', text: '' });

  const handleExport = async () => {
    setBackupNotice({ type: '', text: '' });
    try {
      const backup = await dataDir.exportBackup();
      if (!backup) return;
      const blob = new Blob([JSON.stringify(backup)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `next-backup-${backup.userKey}-${new Date().toISOString().slice(0, 10)}.json`;
      a.click();
      URL.revokeObjectURL(url);
      setBackupNotice({
        type: 'ok',
        text: `이 기기 전용 백업을 내보냈습니다 (${Object.keys(backup.files || {}).length}개 파일).`,
      });
    } catch (err) {
      setBackupNotice({ type: 'error', text: err?.message || '백업 내보내기에 실패했습니다.' });
    }
  };

  const handleImportFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    setBackupNotice({ type: '', text: '' });
    try {
      const parsed = JSON.parse(await file.text());
      const count = await dataDir.importBackup(parsed);
      setBackupNotice({
        type: 'ok',
        text: `백업에서 ${count}개 파일을 현재 사용자 저장소로 복원했습니다.`,
      });
    } catch (err) {
      setBackupNotice({ type: 'error', text: err?.message || '백업 가져오기에 실패했습니다.' });
    }
  };

  useEffect(() => {
    if (!isOpen) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const isWarning = status === 'unset' || status === 'needs-permission' || status === 'unsupported';

  const statusText = {
    loading: '저장된 폴더 설정을 확인하는 중...',
    unsupported: '이 브라우저는 로컬 폴더 저장을 지원하지 않습니다. Chrome 또는 Edge에서 이용해 주세요.',
    unset: '아직 폴더가 설정되지 않았습니다. 그림일기·독서토론 데이터를 저장할 폴더를 선택해 주세요.',
    'needs-permission': `'${folderName}' 폴더에 다시 접근하려면 권한 허용이 필요합니다.`,
    ready: `'${folderName}' 폴더에 저장합니다.`,
  }[status];

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-slate-900/40 px-4 py-6"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="data-directory-heading"
        data-testid="data-directory-settings"
        className="w-full max-w-lg max-h-[90vh] overflow-y-auto rounded-2xl bg-white shadow-xl border border-slate-200 p-6"
      >
        <div className="flex items-start justify-between gap-3 mb-4">
          <div className="flex items-center gap-3 min-w-0">
            <span
              className={`w-10 h-10 rounded-xl inline-flex items-center justify-center shrink-0 ${
                isWarning
                  ? 'bg-rose-100 text-rose-700'
                  : status === 'ready'
                    ? 'bg-emerald-100 text-emerald-700'
                    : 'bg-slate-100 text-slate-600'
              }`}
            >
              {isWarning ? (
                <AlertTriangle className="w-5 h-5" aria-hidden="true" />
              ) : (
                <FolderCog className="w-5 h-5" aria-hidden="true" />
              )}
            </span>
            <div className="min-w-0">
              <h2 id="data-directory-heading" className="text-lg font-bold text-slate-900">
                내 PC 데이터 폴더 설정
              </h2>
              <p className="text-xs text-slate-500">
                그림일기 · 독서토론 · SSH 로그 데이터가 저장될 로컬 폴더
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="폴더 설정 닫기"
            className="shrink-0 rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
          >
            <X className="w-5 h-5" aria-hidden="true" />
          </button>
        </div>

        <div
          className={`rounded-xl border px-4 py-3 text-sm ${
            isWarning
              ? 'border-rose-200 bg-rose-50 text-rose-900'
              : status === 'ready'
                ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                : 'border-slate-200 bg-slate-50 text-slate-700'
          }`}
        >
          <p data-testid="data-directory-status" className="font-medium">
            {statusText}
          </p>
          {status === 'ready' && (
            <p className="mt-1.5 text-xs text-emerald-800/90">
              하위 폴더:{' '}
              <span className="font-mono font-semibold">
                {folderName}/{DIARY_SUBDIR}
              </span>{' '}
              (그림일기) ·{' '}
              <span className="font-mono font-semibold">
                {folderName}/{BOOKCLUB_SUBDIR}
              </span>{' '}
              (독서토론) ·{' '}
              <span className="font-mono font-semibold">
                {folderName}/{SSHLOG_SUBDIR}
              </span>{' '}
              (SSH 로그)
            </p>
          )}
        </div>

        {dataDir.error && (
          <p role="alert" className="mt-3 text-sm text-rose-700">
            {dataDir.error}
          </p>
        )}

        {isVirtual && status === 'ready' && (
          <div className="mt-3 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-xs text-sky-900 space-y-2">
            <p className="font-semibold">
              모바일/브라우저 환경: 사용자별 기기 내부 저장소로 자동 설정되었습니다.
            </p>
            <p className="text-sky-800">
              내보내기/가져오기는 <strong>동일한 기기·동일한 사용자</strong>에서만 동작합니다.
            </p>
            <div className="flex flex-wrap gap-2 pt-1">
              <button
                type="button"
                onClick={handleExport}
                data-testid="virtual-fs-export-btn"
                className="inline-flex items-center gap-1.5 rounded-lg border border-sky-300 bg-white px-3 py-1.5 text-xs font-bold text-sky-800 hover:bg-sky-100"
              >
                <Download className="w-3.5 h-3.5" aria-hidden="true" />
                <span>내보내기 (백업)</span>
              </button>
              <button
                type="button"
                onClick={() => importInputRef.current?.click()}
                data-testid="virtual-fs-import-btn"
                className="inline-flex items-center gap-1.5 rounded-lg border border-sky-300 bg-white px-3 py-1.5 text-xs font-bold text-sky-800 hover:bg-sky-100"
              >
                <Upload className="w-3.5 h-3.5" aria-hidden="true" />
                <span>가져오기 (복원)</span>
              </button>
              <input
                ref={importInputRef}
                type="file"
                accept="application/json,.json"
                onChange={handleImportFile}
                className="hidden"
              />
            </div>
            {backupNotice.text && (
              <p
                role={backupNotice.type === 'error' ? 'alert' : 'status'}
                className={
                  backupNotice.type === 'error' ? 'text-rose-700 font-medium' : 'text-emerald-700 font-medium'
                }
              >
                {backupNotice.text}
              </p>
            )}
          </div>
        )}

        <div className="mt-5 flex flex-wrap items-center justify-end gap-2">
          {status === 'loading' && (
            <Loader2 className="w-5 h-5 animate-spin text-slate-400 mr-auto" aria-hidden="true" />
          )}
          {!isVirtual && (status === 'ready' || status === 'needs-permission') && (
            <button
              type="button"
              onClick={dataDir.clear}
              data-testid="data-directory-clear-btn"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 px-3 py-2 text-sm text-slate-600 mr-auto"
            >
              <Unlink className="w-4 h-4" aria-hidden="true" />
              <span>해제</span>
            </button>
          )}
          {status === 'needs-permission' && (
            <button
              type="button"
              onClick={dataDir.requestPermission}
              data-testid="data-directory-permission-btn"
              className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 px-3.5 py-2 text-sm font-bold text-white"
            >
              <KeyRound className="w-4 h-4" aria-hidden="true" />
              <span>접근 권한 허용</span>
            </button>
          )}
          {!isVirtual && status !== 'loading' && status !== 'unsupported' && (
            <button
              type="button"
              onClick={dataDir.pick}
              data-testid="data-directory-pick-btn"
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-bold transition-colors ${
                status === 'unset'
                  ? 'bg-rose-600 hover:bg-rose-700 text-white'
                  : 'border border-slate-300 bg-white hover:bg-slate-50 text-slate-800'
              }`}
            >
              <FolderOpen className="w-4 h-4" aria-hidden="true" />
              <span>{status === 'unset' ? '폴더 선택' : '폴더 변경'}</span>
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-200 bg-white hover:bg-slate-50 px-3.5 py-2 text-sm font-medium text-slate-700"
          >
            닫기
          </button>
        </div>
      </div>
    </div>
  );
}
