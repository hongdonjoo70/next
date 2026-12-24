import { useCallback, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { AlertTriangle, LogOut, MapPin, Settings } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useDataDirectory } from '../context/DataDirectoryContext';
import AiModelSettingsModal from './AiModelSettingsModal';
import DataDirectorySettings from './DataDirectorySettings';
import LocationSettingsModal from './LocationSettingsModal';
import NextBrandIcon from './NextBrandIcon';
import ProfileModal from './ProfileModal';

export default function Header() {
  const { user, logout } = useAuth();
  const dataDir = useDataDirectory();
  const navigate = useNavigate();
  const [modelModalOpen, setModelModalOpen] = useState(false);
  const [folderModalOpen, setFolderModalOpen] = useState(false);
  const [locationModalOpen, setLocationModalOpen] = useState(false);
  const [activeLocation, setActiveLocation] = useState(null);
  const [activeSettings, setActiveSettings] = useState(null);
  const [profileOpen, setProfileOpen] = useState(false);
  const closeProfile = useCallback(() => setProfileOpen(false), []);
  const closeFolderModal = useCallback(() => setFolderModalOpen(false), []);
  const closeLocationModal = useCallback(() => setLocationModalOpen(false), []);
  const handleLocationLoaded = useCallback((info) => {
    setActiveLocation(info);
  }, []);

  const folderWarning =
    dataDir.status === 'unset' ||
    dataDir.status === 'needs-permission' ||
    dataDir.status === 'unsupported';

  const activeProviderMeta = activeSettings?.providers?.find(
    (p) => p.id === activeSettings.provider
  );
  const apiKeyMissing = Boolean(
    activeSettings &&
      !activeSettings.mock_mode &&
      activeProviderMeta &&
      !activeProviderMeta.api_key_configured
  );
  const hasSettingsWarning = Boolean(
    apiKeyMissing || folderWarning || (!user?.name_en || !user?.gender)
  );

  const handleSettingsLoaded = useCallback((data) => {
    setActiveSettings(data);
  }, []);

  const handleLogout = () => {
    logout();
    navigate('/login', { replace: true });
  };

  const isAdmin = user?.role === 'ADMIN';

  return (
    <>
      <header className="bg-white border-b border-slate-200 sticky top-0 z-20">
        <div className="max-w-7xl mx-auto px-2.5 sm:px-6 lg:px-8 h-16 flex items-center justify-between gap-2 sm:gap-4">
          <Link
            to={isAdmin ? '/admin' : '/'}
            className="flex items-center gap-1.5 sm:gap-2.5 text-slate-900 font-extrabold text-lg sm:text-xl tracking-wider hover:text-red-600 transition-colors shrink-0"
          >
            <NextBrandIcon className="w-8 h-8 sm:w-9 sm:h-9 rounded-xl shadow-xs shrink-0" />
            <span>NEXT</span>
          </Link>

          {user && (
            <div className="flex items-center gap-1.5 sm:gap-2.5 min-w-0">
              {isAdmin && (
                <Link
                  to="/admin"
                  data-testid="admin-nav-btn"
                  className="inline-flex h-9 shrink-0 items-center gap-1 sm:gap-1.5 whitespace-nowrap rounded-lg border border-indigo-200 bg-indigo-50 px-2 sm:px-3 text-xs sm:text-sm font-medium text-indigo-700 hover:bg-indigo-100 transition-colors"
                >
                  <Settings className="w-4 h-4" aria-hidden="true" />
                  <span>관리자 설정</span>
                </Link>
              )}

              {!isAdmin && (
                <>
              <button
                type="button"
                onClick={() => setProfileOpen(true)}
                data-testid="header-settings-btn"
                title={
                  apiKeyMissing
                    ? `${activeProviderMeta?.env_key_name || 'API Key'}가 설정되지 않았습니다`
                    : folderWarning
                      ? '데이터 저장 폴더 설정이 필요합니다'
                      : '설정 (가입 정보 / Model / 폴더)'
                }
                className={`inline-flex h-9 shrink-0 items-center gap-1 sm:gap-1.5 whitespace-nowrap rounded-lg border px-2 sm:px-3 text-xs sm:text-sm font-medium transition-colors ${
                  apiKeyMissing || folderWarning
                    ? 'border-rose-300 bg-rose-50 text-rose-800 hover:bg-rose-100'
                    : 'border-indigo-200 bg-indigo-50 text-indigo-800 hover:bg-indigo-100'
                }`}
              >
                {apiKeyMissing || folderWarning ? (
                  <AlertTriangle className="w-4 h-4 text-rose-600" aria-hidden="true" />
                ) : (
                  <Settings className="w-4 h-4 text-indigo-600" aria-hidden="true" />
                )}
                <span>설정</span>
                {hasSettingsWarning && (
                  <span
                    data-testid="header-settings-warning-badge"
                    className="hidden sm:inline-flex items-center rounded-full bg-white border border-rose-200 px-2 py-0.5 text-[10px] font-bold text-rose-700"
                  >
                    {apiKeyMissing
                      ? 'API Key 오류'
                      : folderWarning
                        ? '폴더 미설정'
                        : '정보 입력'}
                  </span>
                )}
              </button>

              {/* 위치 설정 버튼 */}
              <button
                type="button"
                onClick={() => setLocationModalOpen(true)}
                data-testid="weather-change-location-btn"
                title={
                  activeLocation?.city
                    ? `현재 위치: ${activeLocation.city}`
                    : '날씨 기준 위치 설정'
                }
                className={`inline-flex h-9 shrink-0 items-center gap-1 sm:gap-1.5 whitespace-nowrap rounded-lg border px-2 sm:px-3 text-xs sm:text-sm font-medium transition-colors ${
                  activeLocation?.manualCity
                    ? 'border-sky-300 bg-sky-50 text-sky-800 hover:bg-sky-100'
                    : 'border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100'
                }`}
              >
                <MapPin className="w-4 h-4 text-sky-600" aria-hidden="true" />
                <span>위치 설정</span>
                {activeLocation?.city && (
                  <span
                    data-testid="header-location-badge"
                    className="hidden md:inline-flex items-center rounded-full bg-white border border-sky-200 px-2 py-0.5 text-[11px] font-bold text-sky-700 max-w-[90px] truncate"
                  >
                    {activeLocation.city}
                  </span>
                )}
              </button>
                </>
              )}

              <button
                type="button"
                onClick={handleLogout}
                data-testid="logout-btn"
                className="inline-flex h-9 shrink-0 items-center gap-1 sm:gap-1.5 whitespace-nowrap rounded-lg border border-slate-300 bg-white px-2 sm:px-3 text-xs sm:text-sm font-medium text-slate-700 hover:bg-slate-50 transition-colors"
              >
                <LogOut className="w-4 h-4" aria-hidden="true" />
                <span>로그아웃</span>
              </button>
            </div>
          )}
        </div>
      </header>

      {user && !isAdmin && (
        <ProfileModal
          isOpen={profileOpen}
          onClose={closeProfile}
          activeSettings={activeSettings}
          apiKeyMissing={apiKeyMissing}
          folderStatus={dataDir.status}
          folderName={dataDir.folderName}
          onOpenModelSettings={() => {
            setProfileOpen(false);
            setModelModalOpen(true);
          }}
          onOpenFolderSettings={() => {
            setProfileOpen(false);
            setFolderModalOpen(true);
          }}
        />
      )}

      {user && !isAdmin && (
        <LocationSettingsModal
          isOpen={locationModalOpen}
          onClose={closeLocationModal}
          onLocationLoaded={handleLocationLoaded}
        />
      )}

      {user && !isAdmin && (
        <DataDirectorySettings isOpen={folderModalOpen} onClose={closeFolderModal} />
      )}

      {user && !isAdmin && (
        <AiModelSettingsModal
          isOpen={modelModalOpen}
          onClose={() => setModelModalOpen(false)}
          onSettingsLoaded={handleSettingsLoaded}
        />
      )}
    </>
  );
}
