import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Download,
  FileText,
  FolderOpen,
  Globe,
  HardDrive,
  Heart,
  HelpCircle,
  Languages,
  Layers,
  ListOrdered,
  Loader2,
  MessageSquare,
  Plus,
  RefreshCw,
  Search,
  Send,
  ShieldCheck,
  Smile,
  Sparkles,
  Trash2,
  Upload,
  Volume2,
  X,
} from 'lucide-react';
import { callReadingClub } from './api';
import { ChapterReadAloudPanel, useReadAloud } from './ReadAloud';
import { useAuth } from '../../context/AuthContext';
import {
  checkDirectoryPermission,
  clearSavedDirectoryHandle,
  createBookInLocalDirectory,
  deleteBookFromLocalDirectory,
  downloadBookBackupJson,
  extractRelevantExcerptFromText,
  isClientDirectoryPickerSupported,
  listBooksFromLocalDirectory,
  loadDiscussionsFromLocalDirectory,
  loadSavedDirectoryHandle,
  pickClientLocalDirectory,
  readChapterTextFromLocalDirectory,
  saveBookMetaToLocalDirectory,
  saveDiscussionsToLocalDirectory,
} from './localBookStore';

const LENS_ITEMS = [
  {
    key: 'memorable',
    label: '특별한 문장·분위기',
    icon: Sparkles,
    cls: 'border-violet-200 bg-violet-50 text-violet-800 hover:bg-violet-100',
    activeCls: 'border-violet-600 bg-violet-600 text-white',
  },
  {
    key: 'question',
    label: '이해 안 됨·다른 생각',
    icon: HelpCircle,
    cls: 'border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100',
    activeCls: 'border-amber-600 bg-amber-600 text-white',
  },
  {
    key: 'empathy',
    label: '공감되는 내용',
    icon: Heart,
    cls: 'border-rose-200 bg-rose-50 text-rose-800 hover:bg-rose-100',
    activeCls: 'border-rose-600 bg-rose-600 text-white',
  },
  {
    key: 'emotion',
    label: '독서 후 감정',
    icon: Smile,
    cls: 'border-teal-200 bg-teal-50 text-teal-800 hover:bg-teal-100',
    activeCls: 'border-teal-600 bg-teal-600 text-white',
  },
];

function formatKb(bytes) {
  if (!bytes) return '';
  if (bytes < 1024) return `${bytes} B`;
  return `${(bytes / 1024).toFixed(1)} KB`;
}

function sourceModeLabel(mode) {
  if (mode === 'txt_toc') return 'TXT 목차 기반 자동 분류';
  if (mode === 'txt_chapter_markers') return 'TXT 챕터 기호 자동 분리';
  if (mode === 'txt_chunk_30k') return 'TXT 30KB 문단 분리';
  return '도서명(지식) 기반 토론';
}

function arrayBufferToBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  let binary = '';
  const chunkSize = 0x8000;
  for (let i = 0; i < bytes.length; i += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
  }
  return btoa(binary);
}

function applyGeneratedSummariesToBook(book, generatedSummaries) {
  if (!Array.isArray(generatedSummaries) || generatedSummaries.length === 0) return book;
  const map = new Map(generatedSummaries.map((s) => [Number(s.chapter_index), s.summary || '']));
  return {
    ...book,
    chapters: (book.chapters || []).map((c) =>
      map.has(Number(c.chapter_index)) ? { ...c, summary: map.get(Number(c.chapter_index)) } : c
    ),
  };
}

export default function ReadingClubApp({ service }) {
  const slug = service.slug;
  const { user } = useAuth();
  const readerName = (user?.name || user?.username || '').trim();

  const [loadingInit, setLoadingInit] = useState(true);
  const [errorMsg, setErrorMsg] = useState('');
  const [noticeMsg, setNoticeMsg] = useState('');

  const [modelInfo, setModelInfo] = useState({
    provider: 'openai',
    model: '',
    embedding_provider: 'openai',
    embedding_model: 'text-embedding-3-small',
  });

  // Visitor PC local storage (File System Access API — ZERO host persistence)
  const clientPickerSupported = useMemo(() => isClientDirectoryPickerSupported(), []);
  const [clientDirHandle, setClientDirHandle] = useState(null);
  const [pendingSavedHandle, setPendingSavedHandle] = useState(null);
  const [clientFolderName, setClientFolderName] = useState('');
  const [loadingLocalFolder, setLoadingLocalFolder] = useState(false);

  // Books & selection (loaded purely from visitor's local folder)
  const [books, setBooks] = useState([]);
  const [activeBook, setActiveBook] = useState(null);
  const [showCreateForm, setShowCreateForm] = useState(false);

  // Create book form
  const [newTitle, setNewTitle] = useState('');
  const [newAuthor, setNewAuthor] = useState('');
  const [txtFileName, setTxtFileName] = useState('');
  const [txtBase64, setTxtBase64] = useState('');
  const [txtFileSize, setTxtFileSize] = useState(0);
  const [creatingBook, setCreatingBook] = useState(false);

  // Active chapter discussion
  const [selectedChapterIdx, setSelectedChapterIdx] = useState(null);
  const [chapterModalOpen, setChapterModalOpen] = useState(false);
  const [chapterSearch, setChapterSearch] = useState('');
  const [loadingChapter, setLoadingChapter] = useState(false);
  const [messages, setMessages] = useState([]);
  const [chapterState, setChapterState] = useState({
    stage: 'discussing_lenses',
    covered_lenses: [],
    current_lens: 'memorable',
  });
  const [previousSummaries, setPreviousSummaries] = useState([]);
  const [showPrevSummaries, setShowPrevSummaries] = useState(false);
  const [relatedDiscussions, setRelatedDiscussions] = useState([]);
  const [spoilerGuard, setSpoilerGuard] = useState({
    blocked_future_chapters: [],
    allowed_future_chapters: [],
  });
  const [selectedLens, setSelectedLens] = useState('');
  const [draftMessage, setDraftMessage] = useState('');
  const [sendingMsg, setSendingMsg] = useState(false);
  const [translatingIds, setTranslatingIds] = useState({});
  const [visibleTranslations, setVisibleTranslations] = useState({});
  const [togglingComplete, setTogglingComplete] = useState(false);

  const fileInputRef = useRef(null);
  const messagesEndRef = useRef(null);

  const applyModelInfo = useCallback((res) => {
    if (!res) return;
    setModelInfo((prev) => ({
      provider: res.provider || prev.provider,
      model: res.model || prev.model,
      embedding_provider: res.embedding_provider || prev.embedding_provider,
      embedding_model: res.embedding_model || prev.embedding_model,
      speech_provider: res.speech_provider || prev.speech_provider,
      speech_model: res.speech_model || prev.speech_model,
    }));
  }, []);

  // 챕터 전체 읽어주기 · 토론 메시지 읽어주기 (영어 공부와 같은 TTS API)
  const readAloud = useReadAloud(slug, applyModelInfo);
  const stopReadAloud = readAloud.stop;
  const [activeChapterText, setActiveChapterText] = useState('');
  useEffect(() => {
    stopReadAloud();
  }, [selectedChapterIdx, stopReadAloud]);

  const syncBookInList = useCallback((updatedBook) => {
    if (!updatedBook) return;
    setActiveBook(updatedBook);
    setBooks((prev) => {
      const exists = prev.some((b) => b.book_id === updatedBook.book_id);
      if (!exists) return [updatedBook, ...prev];
      return prev.map((b) => (b.book_id === updatedBook.book_id ? updatedBook : b));
    });
  }, []);

  const loadBooksFromHandle = useCallback(async (handle, keepSelectedId = null) => {
    if (!handle) return;
    setLoadingLocalFolder(true);
    setErrorMsg('');
    try {
      const list = await listBooksFromLocalDirectory(handle);
      setBooks(list);
      if (list.length > 0) {
        const chosen =
          (keepSelectedId && list.find((b) => b.book_id === keepSelectedId)) || list[0];
        setActiveBook(chosen);
        setShowCreateForm(false);
      } else {
        setActiveBook(null);
        setShowCreateForm(true);
      }
    } catch {
      setErrorMsg('선택한 로컬 폴더에서 도서 목록을 읽지 못했습니다.');
    } finally {
      setLoadingLocalFolder(false);
    }
  }, []);

  const fetchInit = useCallback(async () => {
    setLoadingInit(true);
    setErrorMsg('');
    try {
      const res = await callReadingClub(slug, 'init');
      if (res) applyModelInfo(res);
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || '독서 토론 모델 정보를 불러오지 못했습니다.');
    } finally {
      setLoadingInit(false);
    }
  }, [slug, applyModelInfo]);

  useEffect(() => {
    fetchInit();
  }, [fetchInit]);

  // Try restoring previously chosen visitor PC folder from IndexedDB
  useEffect(() => {
    if (!clientPickerSupported) return;
    let alive = true;
    loadSavedDirectoryHandle()
      .then(async (savedHandle) => {
        if (!alive || !savedHandle) return;
        const granted = await checkDirectoryPermission(savedHandle, false);
        if (!alive) return;
        if (granted) {
          setClientDirHandle(savedHandle);
          setPendingSavedHandle(null);
          setClientFolderName(savedHandle.name || 'Local Folder');
          await loadBooksFromHandle(savedHandle);
        } else {
          setPendingSavedHandle(savedHandle);
          setClientFolderName(savedHandle.name || 'Local Folder');
        }
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [clientPickerSupported, loadBooksFromHandle]);

  // Listen for header Model 설정 updates
  useEffect(() => {
    const onSettingsUpdated = () => {
      callReadingClub(slug, 'init')
        .then((res) => {
          if (res) applyModelInfo(res);
        })
        .catch(() => {});
    };
    window.addEventListener('ai-settings-updated', onSettingsUpdated);
    return () => window.removeEventListener('ai-settings-updated', onSettingsUpdated);
  }, [slug, applyModelInfo]);

  const handlePickVisitorLocalFolder = async () => {
    setErrorMsg('');
    setNoticeMsg('');
    if (!clientPickerSupported) {
      setErrorMsg(
        '현재 브라우저는 파일 탐색창 로컬 폴더 접근(File System Access API)을 지원하지 않습니다. Chrome 또는 Edge에서 이용해 주세요.'
      );
      return;
    }
    try {
      const picked = await pickClientLocalDirectory();
      if (picked.cancelled) return;
      if (picked.handle) {
        setClientDirHandle(picked.handle);
        setPendingSavedHandle(null);
        setClientFolderName(picked.name);
        setSelectedChapterIdx(null);
        setMessages([]);
        setPreviousSummaries([]);
        setRelatedDiscussions([]);
        await loadBooksFromHandle(picked.handle);
        setNoticeMsg(
          `내 PC 로컬 폴더 '${picked.name}'가 연결되었습니다. 모든 도서·분석·토론·임베딩 데이터는 호스트가 아닌 이 로컬 폴더에만 저장됩니다.`
        );
      }
    } catch (err) {
      setErrorMsg(
        err?.message
          ? `로컬 파일 탐색창을 열지 못했습니다: ${err.message}`
          : '로컬 파일 탐색창을 열지 못했습니다.'
      );
    }
  };

  const handleReauthorizeSavedFolder = async () => {
    if (!pendingSavedHandle) return;
    setErrorMsg('');
    const granted = await checkDirectoryPermission(pendingSavedHandle, true);
    if (granted) {
      setClientDirHandle(pendingSavedHandle);
      setPendingSavedHandle(null);
      setClientFolderName(pendingSavedHandle.name || 'Local Folder');
      await loadBooksFromHandle(pendingSavedHandle);
      setNoticeMsg(`로컬 폴더 '${pendingSavedHandle.name}' 접근 권한을 확인했습니다.`);
    } else {
      setErrorMsg('로컬 폴더 접근 권한이 거부되었습니다. 다시 선택해 주세요.');
    }
  };

  const handleDisconnectLocalFolder = async () => {
    await clearSavedDirectoryHandle();
    setClientDirHandle(null);
    setPendingSavedHandle(null);
    setClientFolderName('');
    setBooks([]);
    setActiveBook(null);
    setSelectedChapterIdx(null);
    setMessages([]);
    setPreviousSummaries([]);
    setRelatedDiscussions([]);
    setShowCreateForm(false);
    setNoticeMsg('로컬 폴더 연결을 해제했습니다.');
  };

  const handleFileChange = async (e) => {
    const file = e.target.files?.[0];
    const prevAutoStem = txtFileName ? txtFileName.replace(/\.[^.]+$/, '').trim() : '';
    if (!file) {
      setTxtFileName('');
      setTxtBase64('');
      setTxtFileSize(0);
      if (prevAutoStem && newTitle.trim() === prevAutoStem) {
        setNewTitle('');
      }
      return;
    }
    try {
      const buf = await file.arrayBuffer();
      const nextStem = file.name.replace(/\.[^.]+$/, '').trim();
      setTxtFileName(file.name);
      setTxtFileSize(buf.byteLength);
      setTxtBase64(arrayBufferToBase64(buf));
      if (!newTitle.trim() || (prevAutoStem && newTitle.trim() === prevAutoStem)) {
        setNewTitle(nextStem);
      }
    } catch {
      setErrorMsg('선택한 txt 파일을 읽지 못했습니다.');
    }
  };

  const handleCreateBook = async (e) => {
    e.preventDefault();
    if (!clientDirHandle) {
      setErrorMsg('먼저 상단의 [내 PC 로컬 폴더 선택 (파일 탐색창)] 버튼으로 저장 폴더를 지정해 주세요.');
      return;
    }
    const fallbackTitle = txtFileName ? txtFileName.replace(/\.[^.]+$/, '').trim() : '';
    const effectiveTitle = newTitle.trim() || fallbackTitle;
    if (!effectiveTitle && !txtBase64) {
      setErrorMsg('도서명을 입력하거나 TXT 파일을 선택해 주세요.');
      return;
    }
    setErrorMsg('');
    setNoticeMsg('');
    setCreatingBook(true);
    try {
      let analyzed;
      if (txtBase64) {
        analyzed = await callReadingClub(slug, 'analyze_txt', {
          title: effectiveTitle,
          author: newAuthor.trim(),
          txt_filename: txtFileName || undefined,
          txt_base64: txtBase64,
        });
      } else {
        analyzed = await callReadingClub(slug, 'generate_outline', {
          title: effectiveTitle,
          author: newAuthor.trim(),
        });
      }
      applyModelInfo(analyzed);

      // Save strictly to visitor's own local PC folder (ZERO host storage!)
      const createdBook = await createBookInLocalDirectory(clientDirHandle, {
        ...analyzed,
        language_mode: 'en',
      });
      syncBookInList(createdBook);
      setShowCreateForm(false);
      setSelectedChapterIdx(null);
      setMessages([]);
      setPreviousSummaries([]);
      setRelatedDiscussions([]);
      setNewTitle('');
      setNewAuthor('');
      setTxtFileName('');
      setTxtBase64('');
      setTxtFileSize(0);
      if (fileInputRef.current) fileInputRef.current.value = '';
      const excludedText =
        createdBook.excluded_sections?.length > 0
          ? ` · 제외됨: ${createdBook.excluded_sections.join(', ')}`
          : '';
      setNoticeMsg(
        `'${createdBook.title}' 내 PC 로컬 폴더('${clientFolderName}/${createdBook.folder_name}')에 저장 완료 (${sourceModeLabel(createdBook.source_mode)} · 총 ${createdBook.chapter_count}개 챕터${excludedText}).`
      );
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || err?.message || '도서를 등록하지 못했습니다.');
    } finally {
      setCreatingBook(false);
    }
  };

  const handleSelectBook = (bookObj) => {
    setActiveBook(bookObj);
    setSelectedChapterIdx(null);
    setMessages([]);
    setPreviousSummaries([]);
    setRelatedDiscussions([]);
    setSpoilerGuard({ blocked_future_chapters: [], allowed_future_chapters: [] });
    setNoticeMsg('');
    setErrorMsg('');
  };

  const handleDeleteBook = async (bookObj) => {
    if (!clientDirHandle || !bookObj?.folder_name) return;
    setErrorMsg('');
    try {
      await deleteBookFromLocalDirectory(clientDirHandle, bookObj.folder_name);
      const remaining = books.filter((b) => b.book_id !== bookObj.book_id);
      setBooks(remaining);
      if (activeBook?.book_id === bookObj.book_id) {
        setActiveBook(remaining[0] || null);
        setSelectedChapterIdx(null);
        setMessages([]);
        if (remaining.length === 0) setShowCreateForm(true);
      }
      setNoticeMsg(`내 PC 로컬 폴더에서 '${bookObj.title}' 기록을 삭제했습니다.`);
    } catch {
      setErrorMsg('로컬 폴더에서 도서를 삭제하지 못했습니다.');
    }
  };

  const buildPreviousChaptersPayload = async (book, targetChapterIndex, queryText = '') => {
    const prevList = [];
    for (const ch of book.chapters || []) {
      if (ch.chapter_index >= targetChapterIndex) continue;
      const item = {
        chapter_index: ch.chapter_index,
        title: ch.title,
        summary: ch.summary || '',
      };
      // Read local ch_XXX.txt only if we need to summarize OR search for relevant excerpts
      if (!ch.summary || queryText) {
        const prevText = await readChapterTextFromLocalDirectory(
          clientDirHandle,
          book.folder_name,
          ch.chapter_index
        );
        if (!ch.summary && prevText) {
          item.summary_source_text = prevText.slice(0, 6000);
        }
        if (queryText && prevText) {
          const found = extractRelevantExcerptFromText(prevText, queryText, 1600);
          if (found.excerpt) {
            item.relevant_excerpt = found.excerpt;
            item.matched_tokens = found.matched_tokens;
          }
        }
      }
      prevList.push(item);
    }
    return prevList;
  };

  const handleStartChapter = async (chapterIndex) => {
    if (!activeBook || !clientDirHandle) return;
    const targetCh = (activeBook.chapters || []).find((c) => c.chapter_index === chapterIndex);
    if (!targetCh) return;

    setErrorMsg('');
    setNoticeMsg('');
    setSelectedChapterIdx(chapterIndex);
    setLoadingChapter(true);
    try {
      const [chapterText, discData, previousChapters] = await Promise.all([
        readChapterTextFromLocalDirectory(clientDirHandle, activeBook.folder_name, chapterIndex),
        loadDiscussionsFromLocalDirectory(clientDirHandle, activeBook.folder_name),
        buildPreviousChaptersPayload(activeBook, chapterIndex, ''),
      ]);

      setActiveChapterText(chapterText || '');
      const existingChapterMsgs = (discData.messages || []).filter(
        (m) => Number(m.chapter_index) === chapterIndex
      );
      const currentState = discData.chapter_states?.[String(chapterIndex)] || {
        stage: targetCh.status === 'completed' ? 'completed' : 'discussing_lenses',
        covered_lenses: [],
        current_lens: targetCh.status === 'completed' ? null : 'memorable',
      };

      const res = await callReadingClub(slug, 'start_chapter', {
        reader_name: readerName || undefined,
        book: {
          title: activeBook.title,
          author: activeBook.author,
          source_mode: activeBook.source_mode,
          language_mode: activeBook.language_mode || 'en',
        },
        chapter: {
          chapter_index: targetCh.chapter_index,
          title: targetCh.title,
          text: chapterText,
          status: targetCh.status,
          has_been_discussed: targetCh.has_been_discussed,
        },
        chapters_meta: (activeBook.chapters || []).map((c) => ({
          chapter_index: c.chapter_index,
          title: c.title,
          status: c.status,
          has_been_discussed: c.has_been_discussed,
        })),
        previous_chapters: previousChapters,
        existing_messages: existingChapterMsgs,
        chapter_state: currentState,
        same_book_memories: discData.memories || [],
      });
      applyModelInfo(res);

      // Update local book_meta.json (generated summaries + chapter in_progress / has_been_discussed)
      let updatedBook = applyGeneratedSummariesToBook(activeBook, res?.generated_summaries);
      updatedBook = {
        ...updatedBook,
        chapters: (updatedBook.chapters || []).map((c) =>
          c.chapter_index === chapterIndex
            ? {
                ...c,
                has_been_discussed: true,
                status: c.status === 'not_started' ? 'in_progress' : c.status,
              }
            : c
        ),
      };

      const nextMessagesAll = [...(discData.messages || [])];
      if (res?.opening_message) {
        nextMessagesAll.push(res.opening_message);
      }
      const nextChapterStates = {
        ...(discData.chapter_states || {}),
        [String(chapterIndex)]: res?.chapter_state || currentState,
      };
      const nextDiscData = {
        ...discData,
        book_id: activeBook.book_id,
        messages: nextMessagesAll,
        chapter_states: nextChapterStates,
      };

      await Promise.all([
        saveBookMetaToLocalDirectory(clientDirHandle, updatedBook),
        saveDiscussionsToLocalDirectory(clientDirHandle, activeBook.folder_name, nextDiscData),
      ]);

      const normalizedUpdated = {
        ...updatedBook,
        completed_chapters: (updatedBook.chapters || []).filter((c) => c.status === 'completed')
          .length,
        discussion_memory_count: (nextDiscData.memories || []).length,
      };
      syncBookInList(normalizedUpdated);

      setMessages(nextMessagesAll.filter((m) => Number(m.chapter_index) === chapterIndex));
      if (res?.chapter_state) setChapterState(res.chapter_state);
      setPreviousSummaries(res?.previous_summaries || []);
      setRelatedDiscussions(res?.related_discussions || []);
      setSpoilerGuard(
        res?.spoiler_guard || { blocked_future_chapters: [], allowed_future_chapters: [] }
      );
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || '챕터 토론을 시작하지 못했습니다.');
    } finally {
      setLoadingChapter(false);
    }
  };

  const handleLanguageChange = async (lang) => {
    if (!activeBook || !clientDirHandle) return;
    setErrorMsg('');
    try {
      const updated = await saveBookMetaToLocalDirectory(clientDirHandle, {
        ...activeBook,
        language_mode: lang,
      });
      syncBookInList(updated);
      setNoticeMsg(
        lang === 'en'
          ? '토론 언어: English (기본) — 한국어로 입력 시 자동으로 영어로 번역해 전달합니다.'
          : '토론 언어: 한국어 모드로 전환되었습니다.'
      );
    } catch {
      setErrorMsg('토론 언어 설정을 로컬에 저장하지 못했습니다.');
    }
  };

  const handleToggleChapterComplete = async () => {
    if (!activeBook || !activeChapter || !clientDirHandle) return;
    setTogglingComplete(true);
    setErrorMsg('');
    const nextCompleted = activeChapter.status !== 'completed';
    try {
      const updatedChapters = (activeBook.chapters || []).map((c) =>
        c.chapter_index === activeChapter.chapter_index
          ? {
              ...c,
              status: nextCompleted ? 'completed' : 'in_progress',
              has_been_discussed: true,
            }
          : c
      );
      const updatedBook = await saveBookMetaToLocalDirectory(clientDirHandle, {
        ...activeBook,
        chapters: updatedChapters,
      });

      const discData = await loadDiscussionsFromLocalDirectory(
        clientDirHandle,
        activeBook.folder_name
      );
      const prevSt = discData.chapter_states?.[String(activeChapter.chapter_index)] || {
        stage: 'discussing_lenses',
        covered_lenses: [],
        current_lens: 'memorable',
      };
      const nextSt = {
        ...prevSt,
        stage: nextCompleted ? 'completed' : 'asking_additional',
        current_lens: null,
      };
      await saveDiscussionsToLocalDirectory(clientDirHandle, activeBook.folder_name, {
        ...discData,
        book_id: activeBook.book_id,
        chapter_states: {
          ...(discData.chapter_states || {}),
          [String(activeChapter.chapter_index)]: nextSt,
        },
      });

      syncBookInList(updatedBook);
      setChapterState(nextSt);
      setNoticeMsg(
        nextCompleted
          ? `Chapter ${activeChapter.chapter_index} 토론을 완료 처리했습니다.`
          : `Chapter ${activeChapter.chapter_index}을 다시 토론 진행 중 상태로 변경했습니다.`
      );
    } catch {
      setErrorMsg('챕터 상태를 로컬에 저장하지 못했습니다.');
    } finally {
      setTogglingComplete(false);
    }
  };

  const submitChatMessage = async (textToSend, lensOverride = undefined) => {
    if (!activeBook || !selectedChapterIdx || !textToSend.trim() || !clientDirHandle) return;
    const targetCh = (activeBook.chapters || []).find(
      (c) => c.chapter_index === selectedChapterIdx
    );
    if (!targetCh) return;

    setErrorMsg('');
    setNoticeMsg('');
    setSendingMsg(true);
    try {
      const [chapterText, discData, previousChapters] = await Promise.all([
        readChapterTextFromLocalDirectory(
          clientDirHandle,
          activeBook.folder_name,
          selectedChapterIdx
        ),
        loadDiscussionsFromLocalDirectory(clientDirHandle, activeBook.folder_name),
        buildPreviousChaptersPayload(activeBook, selectedChapterIdx, textToSend.trim()),
      ]);

      const chapterMsgs = (discData.messages || []).filter(
        (m) => Number(m.chapter_index) === selectedChapterIdx
      );
      const currentSt = discData.chapter_states?.[String(selectedChapterIdx)] || chapterState;

      const res = await callReadingClub(slug, 'send_message', {
        reader_name: readerName || undefined,
        book: {
          title: activeBook.title,
          author: activeBook.author,
          source_mode: activeBook.source_mode,
          language_mode: activeBook.language_mode || 'en',
        },
        chapter: {
          chapter_index: targetCh.chapter_index,
          title: targetCh.title,
          text: chapterText,
          status: targetCh.status,
          has_been_discussed: targetCh.has_been_discussed,
        },
        chapters_meta: (activeBook.chapters || []).map((c) => ({
          chapter_index: c.chapter_index,
          title: c.title,
          status: c.status,
          has_been_discussed: c.has_been_discussed,
        })),
        previous_chapters: previousChapters,
        chapter_messages: chapterMsgs.slice(-10),
        chapter_state: currentSt,
        same_book_memories: discData.memories || [],
        message: textToSend.trim(),
        focus_tag:
          lensOverride !== undefined ? lensOverride || undefined : selectedLens || undefined,
      });
      applyModelInfo(res);

      // Persist turn messages, new embedding memory, chapter_state, and summaries strictly to visitor's local PC
      const nextMessagesAll = [...(discData.messages || [])];
      if (res?.user_message) nextMessagesAll.push(res.user_message);
      if (res?.assistant_message) nextMessagesAll.push(res.assistant_message);

      const nextMemories = [...(discData.memories || [])];
      if (res?.new_memory) nextMemories.push(res.new_memory);

      const nextChapterStates = {
        ...(discData.chapter_states || {}),
        [String(selectedChapterIdx)]: res?.chapter_state || currentSt,
      };
      const nextDiscData = {
        ...discData,
        book_id: activeBook.book_id,
        messages: nextMessagesAll,
        memories: nextMemories,
        chapter_states: nextChapterStates,
      };

      let updatedBook = applyGeneratedSummariesToBook(activeBook, res?.generated_summaries);
      updatedBook = {
        ...updatedBook,
        discussion_memory_count: nextMemories.length,
        chapters: (updatedBook.chapters || []).map((c) => {
          if (c.chapter_index !== selectedChapterIdx) return c;
          return {
            ...c,
            has_been_discussed: true,
            status: res?.auto_completed
              ? 'completed'
              : c.status === 'not_started'
                ? 'in_progress'
                : c.status,
          };
        }),
      };

      const savedBook = await saveBookMetaToLocalDirectory(clientDirHandle, updatedBook);
      await saveDiscussionsToLocalDirectory(clientDirHandle, activeBook.folder_name, nextDiscData);

      syncBookInList({
        ...savedBook,
        discussion_memory_count: nextMemories.length,
      });
      setMessages(nextMessagesAll.filter((m) => Number(m.chapter_index) === selectedChapterIdx));
      if (res?.chapter_state) setChapterState(res.chapter_state);
      setPreviousSummaries(res?.previous_summaries || []);
      setRelatedDiscussions(res?.referenced_discussions || []);
      setSpoilerGuard(
        res?.spoiler_guard || { blocked_future_chapters: [], allowed_future_chapters: [] }
      );
      if (res?.auto_completed) {
        setNoticeMsg(`Chapter ${selectedChapterIdx} 독서 토론이 마무리되어 완료 처리되었습니다.`);
      }
      setDraftMessage('');
      setSelectedLens('');
      setTimeout(() => {
        messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }, 60);
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || '토론 메시지를 전송하지 못했습니다.');
    } finally {
      setSendingMsg(false);
    }
  };

  const handleSendMessage = async (e) => {
    e.preventDefault();
    await submitChatMessage(draftMessage);
  };

  const handleQuickWrapUp = async () => {
    const wrapText =
      (activeBook?.language_mode || 'en') === 'ko'
        ? '추가로 이야기할 내용은 없어요. 이번 챕터 토론을 마무리할게요.'
        : "Nothing else to add — let's wrap up this chapter's discussion.";
    await submitChatMessage(wrapText, '');
  };

  const handleTranslateMessage = async (msg) => {
    if (!activeBook || !msg?.message_id || !clientDirHandle) return;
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
      const res = await callReadingClub(slug, 'translate_message', {
        text: msg.text,
      });
      if (res?.korean_translation) {
        const discData = await loadDiscussionsFromLocalDirectory(
          clientDirHandle,
          activeBook.folder_name
        );
        const updatedMsgs = (discData.messages || []).map((item) =>
          item.message_id === mid
            ? { ...item, korean_translation: res.korean_translation }
            : item
        );
        await saveDiscussionsToLocalDirectory(clientDirHandle, activeBook.folder_name, {
          ...discData,
          messages: updatedMsgs,
        });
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
      setErrorMsg(err.response?.data?.detail || '한국어 번역 중 오류가 발생했습니다.');
    } finally {
      setTranslatingIds((prev) => ({ ...prev, [mid]: false }));
    }
  };

  const activeChapter = useMemo(() => {
    if (!activeBook || !selectedChapterIdx) return null;
    return (activeBook.chapters || []).find((c) => c.chapter_index === selectedChapterIdx) || null;
  }, [activeBook, selectedChapterIdx]);

  const filteredChapters = useMemo(() => {
    const list = activeBook?.chapters || [];
    const q = chapterSearch.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      (ch) =>
        String(ch.chapter_index).includes(q) ||
        String(ch.title || '')
          .toLowerCase()
          .includes(q)
    );
  }, [activeBook, chapterSearch]);

  useEffect(() => {
    if (!chapterModalOpen) return undefined;
    const onKeyDown = (e) => {
      if (e.key === 'Escape') setChapterModalOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [chapterModalOpen]);

  const handleSelectChapterFromModal = async (chapterIndex) => {
    setChapterModalOpen(false);
    setChapterSearch('');
    await handleStartChapter(chapterIndex);
  };

  return (
    <div className="space-y-5 text-base" data-testid="reading-club-app">
      {/* 1. 상단 헤더 & 접속자 PC 로컬 저장소 바 */}
      <div className="rounded-2xl bg-white border border-slate-200 shadow-sm p-5 sm:p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3.5">
            <img
              src="/service-icons/app-10.svg"
              alt="독서 토론"
              className="w-14 h-14 rounded-xl object-cover ring-1 ring-teal-200 shadow-xs shrink-0"
            />
            <div>
              <h1
                data-testid="reading-club-title"
                className="text-2xl sm:text-3xl font-bold text-slate-900"
              >
                독서 토론
              </h1>
              <p className="text-sm text-slate-600 mt-0.5">
                접속자 내 PC 로컬 전용 저장(호스트 미저장) · TXT 목차/챕터/30KB 자동 분리 · 스포일러 방지 · 영어 기본/한국어 번역 · 동일 도서 임베딩 기억
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs sm:text-sm font-mono">
            <span
              data-testid="reading-local-only-badge"
              className="inline-flex items-center gap-1.5 rounded-full bg-indigo-50 border border-indigo-200 px-3 py-1 text-indigo-800 font-semibold font-sans"
            >
              <HardDrive className="w-3.5 h-3.5" aria-hidden="true" />
              <span>호스트 미저장 · 내 PC 로컬 전용</span>
            </span>
            <span
              data-testid="reading-text-model-badge"
              className="inline-flex items-center gap-1.5 rounded-full bg-teal-50 border border-teal-200 px-3 py-1 text-teal-800 font-semibold"
            >
              <BookOpen className="w-3.5 h-3.5" aria-hidden="true" />
              <span>
                Chat: {(modelInfo.provider || 'openai').toUpperCase()} · {modelInfo.model}
              </span>
            </span>
            <span
              data-testid="reading-embed-model-badge"
              className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 border border-emerald-200 px-3 py-1 text-emerald-800 font-semibold"
            >
              <Layers className="w-3.5 h-3.5" aria-hidden="true" />
              <span>
                Embed: {(modelInfo.embedding_provider || 'openai').toUpperCase()} ·{' '}
                {modelInfo.embedding_model}
              </span>
            </span>
            {modelInfo.speech_model && (
              <span
                data-testid="reading-speech-model-badge"
                className="inline-flex items-center gap-1.5 rounded-full bg-sky-50 border border-sky-200 px-3 py-1 text-sky-800 font-semibold"
              >
                <Volume2 className="w-3.5 h-3.5" aria-hidden="true" />
                <span>
                  Speech: {(modelInfo.speech_provider || 'openai').toUpperCase()} ·{' '}
                  {modelInfo.speech_model}
                </span>
              </span>
            )}
          </div>
        </div>

        {/* 접속자 PC 로컬 저장 폴더 연결 바 (파일 탐색창) */}
        <div
          data-testid="reading-local-storage-bar"
          className={`rounded-xl border px-4 py-3 flex flex-wrap items-center justify-between gap-2.5 ${
            clientDirHandle
              ? 'border-emerald-200 bg-emerald-50/60'
              : 'border-amber-200 bg-amber-50/70'
          }`}
        >
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <FolderOpen
              className={`w-5 h-5 shrink-0 ${
                clientDirHandle ? 'text-emerald-700' : 'text-amber-700'
              }`}
              aria-hidden="true"
            />
            {clientDirHandle ? (
              <span
                data-testid="reading-client-folder-status"
                className="font-semibold text-emerald-950"
              >
                내 PC 저장 폴더 연결됨:{' '}
                <code className="font-mono bg-white/80 px-2 py-0.5 rounded border border-emerald-200">
                  {clientFolderName}
                </code>{' '}
                <span className="font-normal text-emerald-800">
                  (book_meta.json · chapters/*.txt · discussions.json 직접 저장)
                </span>
              </span>
            ) : pendingSavedHandle ? (
              <span className="font-semibold text-amber-950">
                이전 내 PC 폴더(
                <code className="font-mono">{clientFolderName}</code>)가 기억되어 있습니다. 권한을
                허용해 이어서 불러오거나 새 폴더를 선택하세요.
              </span>
            ) : (
              <span className="font-semibold text-amber-950">
                독서 토론 데이터는 호스트에 저장되지 않습니다. 파일 탐색창으로 내 PC의 로컬 저장
                폴더를 먼저 선택해 주세요.
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {pendingSavedHandle && !clientDirHandle && (
              <button
                type="button"
                onClick={handleReauthorizeSavedFolder}
                data-testid="reading-reauthorize-dir-btn"
                className="inline-flex items-center gap-1.5 rounded-xl bg-amber-600 px-3.5 py-2 text-sm font-bold text-white hover:bg-amber-700 transition-colors"
              >
                <CheckCircle2 className="w-4 h-4" aria-hidden="true" />
                <span>이전 폴더 다시 열기</span>
              </button>
            )}
            <button
              type="button"
              onClick={handlePickVisitorLocalFolder}
              data-testid="reading-pick-client-dir-btn"
              className={`inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-sm font-bold transition-colors ${
                clientDirHandle
                  ? 'border border-emerald-300 bg-white text-emerald-900 hover:bg-emerald-100'
                  : 'bg-teal-600 text-white hover:bg-teal-700'
              }`}
            >
              <FolderOpen className="w-4 h-4" aria-hidden="true" />
              <span>
                {clientDirHandle ? '저장 폴더 변경 (파일 탐색창)' : '내 PC 로컬 폴더 선택 (파일 탐색창)'}
              </span>
            </button>
            {clientDirHandle && (
              <>
                <button
                  type="button"
                  onClick={() => loadBooksFromHandle(clientDirHandle, activeBook?.book_id)}
                  disabled={loadingLocalFolder}
                  title="로컬 폴더 도서 목록 새로고침"
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                  <RefreshCw
                    className={`w-4 h-4 ${loadingLocalFolder ? 'animate-spin' : ''}`}
                    aria-hidden="true"
                  />
                  <span>새로고침</span>
                </button>
                {activeBook && (
                  <button
                    type="button"
                    onClick={() => downloadBookBackupJson(clientDirHandle, activeBook)}
                    data-testid="reading-download-json-btn"
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    <Download className="w-4 h-4" aria-hidden="true" />
                    <span>JSON 백업</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={handleDisconnectLocalFolder}
                  className="rounded-xl border border-rose-200 bg-white px-3 py-2 text-sm font-bold text-rose-700 hover:bg-rose-50"
                >
                  연결 해제
                </button>
              </>
            )}
          </div>
        </div>

        {/* 등록된 도서 선택 바 + 새 도서 등록 버튼 (로컬 폴더 연결 시 표시) */}
        {clientDirHandle && (
          <div className="flex flex-wrap items-center justify-between gap-2.5 pt-2 border-t border-slate-100">
            <div className="flex flex-wrap items-center gap-2">
              {books.map((bk) => {
                const selected = activeBook?.book_id === bk.book_id;
                return (
                  <div key={bk.book_id} className="inline-flex items-center">
                    <button
                      type="button"
                      onClick={() => handleSelectBook(bk)}
                      data-testid={`reading-book-pill-${bk.book_id}`}
                      className={`inline-flex items-center gap-1.5 rounded-l-xl border px-3.5 py-2 text-sm font-bold transition-colors ${
                        selected
                          ? 'bg-teal-600 text-white border-teal-600'
                          : 'bg-slate-50 text-slate-700 border-slate-200 hover:bg-teal-50'
                      }`}
                    >
                      <BookOpen className="w-4 h-4" aria-hidden="true" />
                      <span className="max-w-[200px] truncate">{bk.title}</span>
                      <span className="font-mono text-xs opacity-85">
                        ({bk.chapter_count}ch)
                      </span>
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDeleteBook(bk)}
                      aria-label={`${bk.title} 삭제`}
                      title="내 PC 로컬 폴더에서 도서 및 토론 기록 삭제"
                      className={`rounded-r-xl border border-l-0 px-2.5 py-2 text-sm transition-colors ${
                        selected
                          ? 'bg-teal-700 text-teal-100 border-teal-600 hover:bg-rose-600 hover:text-white'
                          : 'bg-slate-50 text-slate-400 border-slate-200 hover:bg-rose-50 hover:text-rose-600'
                      }`}
                    >
                      <Trash2 className="w-4 h-4" aria-hidden="true" />
                    </button>
                  </div>
                );
              })}
              <button
                type="button"
                onClick={() => setShowCreateForm((v) => !v)}
                data-testid="reading-toggle-create-btn"
                className="inline-flex items-center gap-1.5 rounded-xl border border-teal-300 bg-teal-50 px-3.5 py-2 text-sm font-bold text-teal-900 hover:bg-teal-100 transition-colors"
              >
                <Plus className="w-4 h-4" aria-hidden="true" />
                <span>{showCreateForm ? '등록 창 닫기' : '새 도서 등록'}</span>
              </button>
            </div>

            {activeBook && (
              <div className="inline-flex items-center gap-2">
                <span className="text-sm font-bold text-slate-600 inline-flex items-center gap-1">
                  <Globe className="w-4 h-4" aria-hidden="true" />
                  토론 언어:
                </span>
                <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-sm font-bold">
                  <button
                    type="button"
                    onClick={() => handleLanguageChange('en')}
                    data-testid="reading-lang-en-btn"
                    className={`rounded-md px-3 py-1 transition-colors ${
                      (activeBook.language_mode || 'en') === 'en'
                        ? 'bg-teal-600 text-white'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    English (기본)
                  </button>
                  <button
                    type="button"
                    onClick={() => handleLanguageChange('ko')}
                    data-testid="reading-lang-ko-btn"
                    className={`rounded-md px-3 py-1 transition-colors ${
                      activeBook.language_mode === 'ko'
                        ? 'bg-teal-600 text-white'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    한국어
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        {/* 새 도서 등록 폼 (도서명 + 선택적 TXT 파일) */}
        {clientDirHandle && showCreateForm && (
          <form
            onSubmit={handleCreateBook}
            data-testid="reading-create-book-form"
            className="rounded-2xl border border-teal-200 bg-teal-50/40 p-5 space-y-3.5"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-base sm:text-lg font-bold text-teal-950">새 독서 토론 도서 등록</h2>
              <span className="text-sm text-teal-800">
                저장 위치(내 PC 로컬): <code className="font-mono font-semibold">{clientFolderName}</code>
              </span>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-12 gap-3.5">
              <div className="md:col-span-5">
                <label
                  htmlFor="reading-book-title-input"
                  className="block text-sm font-bold text-slate-700 mb-1.5"
                >
                  도서명{' '}
                  <span className="font-normal text-slate-500">
                    (TXT 선택 시 파일명 자동 등록)
                  </span>
                </label>
                <input
                  id="reading-book-title-input"
                  type="text"
                  data-testid="reading-book-title-input"
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="비워 두고 TXT만 올리면 파일명이 도서명이 됩니다"
                  className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-teal-500 focus:outline-none focus:ring-2 focus:ring-teal-200"
                />
              </div>

              <div className="md:col-span-3">
                <label
                  htmlFor="reading-book-author-input"
                  className="block text-sm font-bold text-slate-700 mb-1.5"
                >
                  저자 (선택)
                </label>
                <input
                  id="reading-book-author-input"
                  type="text"
                  data-testid="reading-book-author-input"
                  value={newAuthor}
                  onChange={(e) => setNewAuthor(e.target.value)}
                  placeholder="예: Jane Austen"
                  className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-teal-500 focus:outline-none focus:ring-2 focus:ring-teal-200"
                />
              </div>

              <div className="md:col-span-4">
                <label
                  htmlFor="reading-txt-file-input"
                  className="block text-sm font-bold text-slate-700 mb-1.5"
                >
                  도서 원문 TXT 파일 (선택)
                </label>
                <div className="flex items-center gap-2">
                  <label className="flex-1 cursor-pointer inline-flex items-center justify-center gap-2 rounded-xl border border-dashed border-teal-400 bg-white px-3.5 py-2.5 text-sm font-semibold text-teal-800 hover:bg-teal-50 truncate">
                    <Upload className="w-4 h-4 shrink-0" aria-hidden="true" />
                    <span className="truncate">
                      {txtFileName
                        ? `${txtFileName} (${formatKb(txtFileSize)})`
                        : '.txt 파일 선택 (선택 사항)'}
                    </span>
                    <input
                      ref={fileInputRef}
                      id="reading-txt-file-input"
                      type="file"
                      accept=".txt,text/plain"
                      data-testid="reading-txt-file-input"
                      onChange={handleFileChange}
                      className="sr-only"
                    />
                  </label>
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
              <p className="text-sm text-slate-600 leading-relaxed">
                • <strong>도서명만 입력</strong>: 알고 있는 도서 지식으로 챕터를 구성해 토론합니다.
                &nbsp;• <strong>TXT 업로드</strong>: AI 호출 없이 순수 도구로 30KB 이내를 스캔해{' '}
                <strong>① 목차(Contents)</strong> → <strong>② 본문 챕터 기호(Chapter / 제N장)</strong>{' '}
                → <strong>③ 30KB 이하 문단 단위</strong> 순으로 분리해 내 PC 로컬 폴더에만 저장합니다.
              </p>
              <button
                type="submit"
                disabled={creatingBook || (!newTitle.trim() && !txtBase64)}
                data-testid="reading-create-book-btn"
                className="inline-flex items-center gap-2 rounded-xl bg-teal-600 px-5 py-2.5 text-sm font-bold text-white hover:bg-teal-700 disabled:opacity-50 shrink-0"
              >
                {creatingBook ? (
                  <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                ) : (
                  <BookOpen className="w-4 h-4" aria-hidden="true" />
                )}
                <span>{creatingBook ? '도서 분석·로컬 저장 중...' : '도서 등록 및 로컬 저장'}</span>
              </button>
            </div>
          </form>
        )}

        {errorMsg && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-700">
            {errorMsg}
          </div>
        )}
        {noticeMsg && (
          <div className="rounded-xl border border-teal-200 bg-teal-50 px-4 py-3 text-sm font-medium text-teal-900">
            {noticeMsg}
          </div>
        )}
      </div>

      {/* 2. 본문 작업 영역 */}
      {loadingInit ? (
        <div className="rounded-2xl bg-white border border-slate-200 p-10 text-center text-base text-slate-500">
          <Loader2 className="w-7 h-7 animate-spin mx-auto mb-2.5 text-teal-600" />
          독서 토론 환경을 준비하고 있습니다...
        </div>
      ) : !clientDirHandle ? (
        <div
          data-testid="reading-folder-required-card"
          className="rounded-2xl bg-white border border-dashed border-teal-300 p-12 text-center space-y-4"
        >
          <FolderOpen className="w-12 h-12 mx-auto text-teal-600" aria-hidden="true" />
          <h2 className="text-xl font-bold text-slate-900">
            내 PC 로컬 저장 폴더를 선택해 시작하세요
          </h2>
          <p className="text-sm sm:text-base text-slate-600 max-w-xl mx-auto leading-relaxed">
            모든 도서 분리 원문, 챕터 요약, 독서 토론 기록 및 임베딩 벡터는{' '}
            <strong>호스트 서버에 저장되지 않고</strong> 웹 접속자 본인의 PC 로컬 폴더에만 평문
            파일로 안전하게 저장됩니다.
          </p>
          <div className="pt-1 flex flex-wrap items-center justify-center gap-2.5">
            {pendingSavedHandle && (
              <button
                type="button"
                onClick={handleReauthorizeSavedFolder}
                className="inline-flex items-center gap-2 rounded-xl bg-amber-600 px-5 py-3 text-sm font-bold text-white hover:bg-amber-700"
              >
                <CheckCircle2 className="w-4 h-4" aria-hidden="true" />
                <span>이전 폴더(&apos;{clientFolderName}&apos;) 다시 열기</span>
              </button>
            )}
            <button
              type="button"
              onClick={handlePickVisitorLocalFolder}
              className="inline-flex items-center gap-2 rounded-xl bg-teal-600 px-5 py-3 text-sm font-bold text-white hover:bg-teal-700"
            >
              <FolderOpen className="w-4 h-4" aria-hidden="true" />
              <span>내 PC 로컬 폴더 선택 (파일 탐색창)</span>
            </button>
          </div>
        </div>
      ) : !activeBook ? (
        <div className="rounded-2xl bg-white border border-dashed border-slate-300 p-12 text-center text-base text-slate-500">
          선택한 로컬 폴더(<strong>{clientFolderName}</strong>)에 아직 등록된 도서가 없습니다. 위에서
          도서명 또는 TXT 파일을 등록해 독서 토론을 시작해 보세요.
        </div>
      ) : (
        <div className="w-full space-y-4">
          {/* 상단 풀와이드: 도서 분석 정보 + 토론할 챕터 선택 버튼 */}
          <div className="w-full rounded-2xl bg-white border border-slate-200 shadow-sm p-5 space-y-3.5">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="space-y-1.5 min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2.5">
                  <h2 className="text-lg sm:text-xl font-bold text-slate-900 leading-snug">
                    {activeBook.title}
                  </h2>
                  <span
                    data-testid="reading-source-mode-badge"
                    className="shrink-0 rounded-full bg-teal-50 border border-teal-200 px-2.5 py-0.5 text-xs font-bold text-teal-800"
                  >
                    {sourceModeLabel(activeBook.source_mode)}
                  </span>
                </div>
                <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-sm text-slate-600">
                  {activeBook.author && (
                    <>
                      <span>저자: {activeBook.author}</span>
                      <span>·</span>
                    </>
                  )}
                  <span>총 {activeBook.chapter_count}개 챕터</span>
                  <span>·</span>
                  <span>완료 {activeBook.completed_chapters}개</span>
                  <span>·</span>
                  <span>로컬 기억 {activeBook.discussion_memory_count || 0}건</span>
                  {activeBook.total_bytes > 0 && (
                    <>
                      <span>·</span>
                      <span className="text-slate-500">
                        원문 {formatKb(activeBook.total_bytes)} (초기 목차 스캔{' '}
                        {formatKb(activeBook.initial_scan_bytes)})
                      </span>
                    </>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-2 pt-0.5">
                  {activeBook.excluded_sections?.length > 0 && (
                    <span
                      data-testid="reading-excluded-sections"
                      className="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-2.5 py-1"
                    >
                      제외된 섹션: {activeBook.excluded_sections.join(', ')}
                    </span>
                  )}
                  <span className="text-xs font-mono text-slate-500 truncate">
                    내 PC: {clientFolderName}/{activeBook.folder_name}
                  </span>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2.5 shrink-0">
                {activeChapter && (
                  <div className="inline-flex items-center gap-2 rounded-xl border border-teal-200 bg-teal-50/70 px-3.5 py-2">
                    <span className="text-xs font-bold text-teal-700">현재:</span>
                    <span className="text-sm font-bold text-slate-900 max-w-[260px] truncate">
                      {activeChapter.chapter_index}. {activeChapter.title}
                    </span>
                    <span
                      data-testid="reading-sidebar-active-status"
                      className={`shrink-0 rounded-full border px-2 py-0.5 text-xs font-bold ${
                        activeChapter.status === 'completed'
                          ? 'bg-emerald-100 text-emerald-800 border-emerald-200'
                          : activeChapter.status === 'in_progress'
                            ? 'bg-amber-100 text-amber-800 border-amber-200'
                            : 'bg-slate-100 text-slate-600 border-slate-200'
                      }`}
                    >
                      {activeChapter.status === 'completed'
                        ? '완료'
                        : activeChapter.status === 'in_progress'
                          ? '토론중'
                          : '시작전'}
                    </span>
                  </div>
                )}

                <button
                  type="button"
                  onClick={() => {
                    setChapterSearch('');
                    setChapterModalOpen(true);
                  }}
                  data-testid="reading-open-chapter-modal-btn"
                  className="inline-flex items-center justify-center gap-2 rounded-xl bg-teal-600 px-5 py-2.5 text-sm sm:text-base font-bold text-white shadow-xs hover:bg-teal-700 transition-colors"
                >
                  <ListOrdered className="w-4 h-4" aria-hidden="true" />
                  <span>
                    {activeChapter
                      ? `다른 챕터 선택 (총 ${activeBook.chapter_count}개)`
                      : `토론할 챕터 선택 (총 ${activeBook.chapter_count}개)`}
                  </span>
                </button>
              </div>
            </div>

            {/* 동일 도서 연관 과거 토론 기억 (로컬 임베딩 유사도 검색 — 컴팩트 폰트) */}
            <div className="border-t border-slate-100 pt-3 space-y-1.5">
              <div className="flex items-center justify-between">
                <h3 className="text-xs sm:text-sm font-bold text-slate-800 inline-flex items-center gap-1.5">
                  <Sparkles className="w-3.5 h-3.5 text-teal-600" aria-hidden="true" />
                  <span>같은 책 연관 토론 기억 (임베딩)</span>
                </h3>
                <span className="text-[11px] text-slate-400">동일 도서 전용</span>
              </div>
              {relatedDiscussions.length === 0 ? (
                <p className="text-xs text-slate-500 leading-snug">
                  다른 챕터에서 토론을 진행하면 유사한 주제가 있을 때 이곳에 자동으로 연결됩니다.
                </p>
              ) : (
                <div
                  className="grid grid-cols-1 md:grid-cols-3 gap-2"
                  data-testid="reading-related-memories"
                >
                  {relatedDiscussions.map((mem, idx) => (
                    <div
                      key={mem.memory_id || idx}
                      data-testid={`reading-memory-card-${idx}`}
                      className="rounded-xl border border-teal-100 bg-teal-50/50 p-2.5 space-y-1"
                    >
                      <div className="flex items-center justify-between gap-1.5 text-xs">
                        <span className="font-bold text-teal-900 truncate">
                          Ch.{mem.chapter_index} · {mem.chapter_title}
                        </span>
                        <span className="shrink-0 font-mono text-[11px] font-bold text-teal-700 bg-white px-1.5 py-0.5 rounded border border-teal-200">
                          {mem.similarity_percent}%
                        </span>
                      </div>
                      <p className="text-xs text-slate-600 line-clamp-2 leading-snug">
                        {mem.summary_text}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* 풀와이드: 챕터 토론 채팅방 (전체 서비스 화면과 동일한 가로 크기) */}
          <div className="w-full rounded-2xl bg-white border border-slate-200 shadow-sm overflow-hidden flex flex-col min-h-[660px]">
            {!activeChapter ? (
              <div className="flex-1 flex flex-col items-center justify-center p-12 text-center space-y-4">
                <MessageSquare className="w-12 h-12 text-teal-400" aria-hidden="true" />
                <h3 className="text-lg sm:text-xl font-bold text-slate-800">
                  토론할 챕터를 선택해 주세요
                </h3>
                <p className="text-sm sm:text-base text-slate-500 max-w-lg leading-relaxed">
                  챕터 선택 창에서 원하는 챕터를 고르면 1:1 독서 토론 챗봇이 한 번에 1가지 관점씩
                  대화형으로 질문을 건넵니다. 미토론 이후 챕터는 자동으로 스포일러가 차단됩니다.
                </p>
                <button
                  type="button"
                  onClick={() => {
                    setChapterSearch('');
                    setChapterModalOpen(true);
                  }}
                  className="inline-flex items-center gap-2 rounded-xl bg-teal-600 px-5 py-3 text-sm sm:text-base font-bold text-white hover:bg-teal-700 transition-colors"
                >
                  <ListOrdered className="w-4 h-4" aria-hidden="true" />
                  <span>토론할 챕터 선택 열기</span>
                </button>
              </div>
            ) : (
              <>
                {/* 챕터 헤더 + 스포일러 가드 배지 + 완료 토글 */}
                <div className="border-b border-slate-200 bg-slate-50/80 px-5 py-4 space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2.5">
                    <div className="min-w-0">
                      <p className="text-sm font-bold text-teal-700">
                        Chapter {activeChapter.chapter_index}
                      </p>
                      <h3
                        data-testid="reading-active-chapter-title"
                        className="text-lg sm:text-xl font-bold text-slate-900 truncate"
                      >
                        {activeChapter.title}
                      </h3>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={handleToggleChapterComplete}
                        disabled={togglingComplete}
                        data-testid="reading-complete-chapter-btn"
                        className={`inline-flex items-center gap-1.5 rounded-xl border px-3.5 py-2 text-sm font-bold transition-colors ${
                          activeChapter.status === 'completed'
                            ? 'bg-emerald-600 text-white border-emerald-600 hover:bg-emerald-700'
                            : 'bg-white text-slate-700 border-slate-300 hover:bg-emerald-50 hover:border-emerald-400 hover:text-emerald-800'
                        }`}
                      >
                        <CheckCircle2 className="w-4 h-4" aria-hidden="true" />
                        <span>
                          {activeChapter.status === 'completed'
                            ? '챕터 토론 완료됨'
                            : '이 챕터 토론 완료'}
                        </span>
                      </button>
                    </div>
                  </div>

                  {/* 스포일러 방지 정책 + 이전 챕터 요약 토글 */}
                  <div className="flex flex-wrap items-center gap-2 text-xs sm:text-sm">
                    <span
                      data-testid="reading-spoiler-badge"
                      className="inline-flex items-center gap-1.5 rounded-full bg-indigo-50 border border-indigo-200 px-3 py-1 font-semibold text-indigo-800"
                    >
                      <ShieldCheck className="w-4 h-4" aria-hidden="true" />
                      {spoilerGuard.blocked_future_chapters?.length > 0
                        ? `스포일러 방지: 이후 미토론 ${spoilerGuard.blocked_future_chapters.length}개 챕터 언급 차단`
                        : '스포일러 차단 대상 없음 (마지막 챕터 또는 이후 챕터 선행 토론 완료)'}
                    </span>

                    {spoilerGuard.allowed_future_chapters?.length > 0 && (
                      <span
                        data-testid="reading-allowed-future-badge"
                        className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 border border-emerald-200 px-3 py-1 font-semibold text-emerald-800"
                      >
                        선행 토론된 이후 챕터 언급 허용:{' '}
                        {spoilerGuard.allowed_future_chapters
                          .map((c) => `Ch.${c.chapter_index}`)
                          .join(', ')}
                      </span>
                    )}

                    {previousSummaries.length > 0 && (
                      <button
                        type="button"
                        onClick={() => setShowPrevSummaries((v) => !v)}
                        data-testid="reading-toggle-prev-summaries-btn"
                        className="inline-flex items-center gap-1.5 rounded-full bg-white border border-slate-200 px-3 py-1 font-semibold text-slate-700 hover:bg-slate-100"
                      >
                        <FileText className="w-3.5 h-3.5 text-teal-600" aria-hidden="true" />
                        <span>이전 챕터 요약 {previousSummaries.length}건 (토큰 절약)</span>
                        {showPrevSummaries ? (
                          <ChevronUp className="w-3.5 h-3.5" aria-hidden="true" />
                        ) : (
                          <ChevronDown className="w-3.5 h-3.5" aria-hidden="true" />
                        )}
                      </button>
                    )}
                  </div>

                  {showPrevSummaries && previousSummaries.length > 0 && (
                    <div
                      data-testid="reading-prev-summaries-panel"
                      className="rounded-xl border border-slate-200 bg-white p-3.5 space-y-2 text-sm leading-relaxed"
                    >
                      {previousSummaries.map((ps) => (
                        <div key={ps.chapter_index} className="text-slate-700">
                          <span className="font-bold text-slate-900">
                            Ch.{ps.chapter_index} ({ps.title}):
                          </span>{' '}
                          {ps.summary}
                        </div>
                      ))}
                    </div>
                  )}

                  {/* 챕터 전체 읽어주기 (한 문장씩) */}
                  {!loadingChapter && (
                    <ChapterReadAloudPanel
                      player={readAloud}
                      chapterText={activeChapterText}
                      chapterKey={`${activeBook?.folder_name || ''}-${selectedChapterIdx}`}
                    />
                  )}
                  {readAloud.notice && (
                    <div
                      data-testid="reading-readaloud-notice"
                      className="rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2 text-xs sm:text-sm font-medium text-amber-900"
                    >
                      {readAloud.notice}
                    </div>
                  )}

                  {/* 대화 진행 상태 표시 (1가지 관점씩 순차 진행 -> 추가 토론 확인 -> 완료) */}
                  <div
                    data-testid="reading-pacing-bar"
                    className="flex flex-wrap items-center gap-1.5 text-xs pt-0.5"
                  >
                    <span className="font-bold text-slate-600">대화 진행:</span>
                    {LENS_ITEMS.map((lens) => {
                      const covered = (chapterState.covered_lenses || []).includes(lens.key);
                      const isCurrent =
                        chapterState.stage === 'discussing_lenses' &&
                        chapterState.current_lens === lens.key;
                      return (
                        <span
                          key={lens.key}
                          className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 font-semibold border ${
                            covered
                              ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
                              : isCurrent
                                ? 'bg-teal-600 border-teal-600 text-white'
                                : 'bg-white border-slate-200 text-slate-500'
                          }`}
                        >
                          {covered ? '✓' : isCurrent ? '●' : '○'} {lens.label}
                        </span>
                      );
                    })}
                    {chapterState.stage === 'asking_additional' && (
                      <span
                        data-testid="reading-stage-additional-badge"
                        className="inline-flex items-center gap-1 rounded-full bg-amber-100 border border-amber-300 px-2.5 py-0.5 font-bold text-amber-900"
                      >
                        추가 토론 여부 확인 중
                      </span>
                    )}
                    {chapterState.stage === 'completed' && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-600 px-2.5 py-0.5 font-bold text-white">
                        토론 완료
                      </span>
                    )}
                  </div>
                </div>

                {/* 메시지 리스트 */}
                <div
                  data-testid="reading-messages-list"
                  className="flex-1 overflow-y-auto p-5 space-y-4 bg-slate-50/40 max-h-[540px]"
                >
                  {loadingChapter ? (
                    <div className="py-12 text-center text-sm sm:text-base text-slate-500">
                      <Loader2 className="w-6 h-6 animate-spin mx-auto mb-2.5 text-teal-600" />
                      챕터 내용과 이전 챕터 요약을 준비하고 있습니다...
                    </div>
                  ) : (
                    messages.map((msg) => {
                      const isUser = msg.role === 'user';
                      const showKo = Boolean(visibleTranslations[msg.message_id]);
                      const isTranslating = Boolean(translatingIds[msg.message_id]);
                      return (
                        <div
                          key={msg.message_id}
                          className={`flex ${isUser ? 'justify-end' : 'justify-start'}`}
                        >
                          <div
                            className={`max-w-[85%] rounded-2xl px-4.5 py-3.5 text-base leading-relaxed shadow-xs space-y-2.5 ${
                              isUser
                                ? 'bg-teal-600 text-white rounded-br-sm'
                                : 'bg-white border border-slate-200 text-slate-800 rounded-bl-sm'
                            }`}
                          >
                            {msg.focus_tag && (
                              <span
                                className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-bold ${
                                  isUser
                                    ? 'bg-teal-700 text-teal-100'
                                    : 'bg-teal-50 text-teal-800 border border-teal-200'
                                }`}
                              >
                                {LENS_ITEMS.find((l) => l.key === msg.focus_tag)?.label ||
                                  msg.focus_tag}
                              </span>
                            )}

                            <div className="whitespace-pre-wrap">{msg.text}</div>

                            {/* 한국어 입력 -> 영문 자동 번역 전달 표시 */}
                            {isUser && msg.was_auto_translated_to_en && msg.delivered_text && (
                              <div
                                data-testid={`reading-auto-en-${msg.message_id}`}
                                className="rounded-xl bg-teal-700/75 px-3 py-2 text-sm text-teal-50"
                              >
                                <span className="font-bold">EN 전달됨:</span> {msg.delivered_text}
                              </div>
                            )}

                            {/* 어시스턴트 메타: 이전 챕터 원문 참조 표시 + 한국어 번역 버튼 */}
                            {!isUser && (
                              <div className="pt-1.5 flex flex-wrap items-center gap-2 border-t border-slate-100">
                                {msg.language !== 'ko' && (
                                  <button
                                    type="button"
                                    onClick={() => handleTranslateMessage(msg)}
                                    disabled={isTranslating}
                                    data-testid={`reading-translate-btn-${msg.message_id}`}
                                    className="inline-flex items-center gap-1.5 rounded-lg border border-teal-200 bg-teal-50 px-2.5 py-1 text-xs sm:text-sm font-bold text-teal-800 hover:bg-teal-100 disabled:opacity-50"
                                  >
                                    {isTranslating ? (
                                      <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
                                    ) : (
                                      <Languages className="w-3.5 h-3.5" aria-hidden="true" />
                                    )}
                                    <span>{showKo ? '한국어 번역 숨기기' : '한국어 번역'}</span>
                                  </button>
                                )}

                                <button
                                  type="button"
                                  onClick={() =>
                                    readAloud.speak(msg.text, `msg-${msg.message_id}`, {
                                      // 책 설정 언어(en/ko/ja...)를 우선 사용, 없으면 글자 비율로 자동 판단
                                      language: ['en', 'ko', 'ja', 'fr', 'es'].includes(msg.language) ? msg.language : undefined,
                                    })
                                  }
                                  data-testid={`reading-speak-btn-${msg.message_id}`}
                                  className="inline-flex items-center gap-1.5 rounded-lg border border-sky-200 bg-sky-50 px-2.5 py-1 text-xs sm:text-sm font-bold text-sky-800 hover:bg-sky-100"
                                >
                                  {readAloud.loadingKey === `msg-${msg.message_id}` ? (
                                    <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
                                  ) : (
                                    <Volume2 className="w-3.5 h-3.5" aria-hidden="true" />
                                  )}
                                  <span>
                                    {readAloud.speakingKey === `msg-${msg.message_id}` ? '읽기 멈춤' : '읽어주기'}
                                  </span>
                                </button>

                                {msg.retrieved_previous_chapters?.length > 0 && (
                                  <span
                                    data-testid={`reading-retrieved-prev-${msg.message_id}`}
                                    className="text-xs font-semibold text-indigo-700 bg-indigo-50 border border-indigo-200 rounded-md px-2.5 py-0.5"
                                  >
                                    이전 원문 확인:{' '}
                                    {msg.retrieved_previous_chapters
                                      .map((p) => `Ch.${p.chapter_index}`)
                                      .join(', ')}
                                  </span>
                                )}
                              </div>
                            )}

                            {/* 한국어 번역 결과 박스 */}
                            {!isUser && showKo && msg.korean_translation && (
                              <div
                                data-testid={`reading-ko-translation-${msg.message_id}`}
                                className="rounded-xl border border-teal-200 bg-teal-50/70 p-3 text-sm sm:text-base text-slate-800 whitespace-pre-wrap leading-relaxed"
                              >
                                <span className="flex items-center justify-between gap-2 text-xs font-bold text-teal-800 mb-1">
                                  <span>한국어 번역</span>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      readAloud.speak(msg.korean_translation, `ko-${msg.message_id}`, {
                                        language: 'ko',
                                      })
                                    }
                                    data-testid={`reading-ko-speak-btn-${msg.message_id}`}
                                    className="inline-flex items-center gap-1 rounded-md border border-teal-200 bg-white px-2 py-0.5 font-bold text-teal-800 hover:bg-teal-100"
                                  >
                                    <Volume2 className="w-3 h-3" aria-hidden="true" />
                                    {readAloud.speakingKey === `ko-${msg.message_id}` ? '멈춤' : '번역 읽기'}
                                  </button>
                                </span>
                                {msg.korean_translation}
                              </div>
                            )}
                          </div>
                        </div>
                      );
                    })
                  )}
                  <div ref={messagesEndRef} />
                </div>

                {/* 하단 토론 관점 칩 + 입력창 */}
                <form
                  onSubmit={handleSendMessage}
                  className="border-t border-slate-200 bg-white p-4 space-y-3"
                >
                  {chapterState.stage === 'asking_additional' &&
                    activeChapter?.status !== 'completed' && (
                      <div
                        data-testid="reading-wrapup-bar"
                        className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-emerald-200 bg-emerald-50/80 px-3.5 py-2.5"
                      >
                        <span className="text-sm font-medium text-emerald-900">
                          기본 4가지 관점 토론을 마쳤습니다. 추가 주제를 자유롭게 입력하거나 바로
                          토론을 마무리할 수 있어요.
                        </span>
                        <button
                          type="button"
                          onClick={handleQuickWrapUp}
                          disabled={sendingMsg}
                          data-testid="reading-wrapup-btn"
                          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-sm font-bold text-white hover:bg-emerald-700 disabled:opacity-50 shrink-0"
                        >
                          <CheckCircle2 className="w-4 h-4" aria-hidden="true" />
                          <span>추가 내용 없음 · 토론 완료</span>
                        </button>
                      </div>
                    )}

                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-bold text-slate-600 mr-1">토론 관점:</span>
                    {LENS_ITEMS.map((lens) => {
                      const IconComp = lens.icon;
                      const active = selectedLens === lens.key;
                      return (
                        <button
                          key={lens.key}
                          type="button"
                          onClick={() => setSelectedLens(active ? '' : lens.key)}
                          data-testid={`reading-lens-${lens.key}`}
                          className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs sm:text-sm font-bold transition-colors ${
                            active ? lens.activeCls : lens.cls
                          }`}
                        >
                          <IconComp className="w-3.5 h-3.5" aria-hidden="true" />
                          <span>{lens.label}</span>
                        </button>
                      );
                    })}
                  </div>

                  <div className="flex items-end gap-2.5">
                    <textarea
                      rows={2}
                      data-testid="reading-message-input"
                      value={draftMessage}
                      onChange={(e) => setDraftMessage(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && !e.shiftKey) {
                          e.preventDefault();
                          handleSendMessage(e);
                        }
                      }}
                      placeholder={
                        (activeBook.language_mode || 'en') === 'en'
                          ? '영어로 의견을 입력하거나, 한국어로 입력하면 자동으로 영어로 번역해 토론합니다... (Enter 전송)'
                          : '이 챕터에서 인상 깊은 문장, 의문점, 공감 포인트, 감정을 자유롭게 적어보세요...'
                      }
                      className="flex-1 rounded-xl border border-slate-300 bg-slate-50 px-4 py-3 text-base text-slate-900 placeholder:text-slate-400 focus:border-teal-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-teal-200 resize-none"
                    />
                    <button
                      type="submit"
                      disabled={sendingMsg || !draftMessage.trim() || loadingChapter}
                      data-testid="reading-send-btn"
                      className="inline-flex items-center gap-1.5 rounded-xl bg-teal-600 px-5 py-3.5 text-sm sm:text-base font-bold text-white hover:bg-teal-700 disabled:opacity-50 shrink-0"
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
              </>
            )}
          </div>
        </div>
      )}

      {/* 챕터 선택 새 창 (모달) */}
      {chapterModalOpen && activeBook && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="토론할 챕터 선택"
          data-testid="reading-chapter-modal"
          onClick={(e) => {
            if (e.target === e.currentTarget) setChapterModalOpen(false);
          }}
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/55 p-4 sm:p-6"
        >
          <div className="w-full max-w-3xl max-h-[85vh] rounded-2xl bg-white border border-slate-200 shadow-2xl overflow-hidden flex flex-col">
            <div className="flex items-start justify-between gap-3 px-6 py-4 bg-teal-50/90 border-b border-teal-100">
              <div className="min-w-0">
                <p className="text-xs sm:text-sm font-bold text-teal-700">
                  {activeBook.title} · 총 {activeBook.chapter_count}개 챕터 (완료{' '}
                  {activeBook.completed_chapters}개)
                </p>
                <h2 className="text-lg sm:text-xl font-bold text-slate-900 mt-0.5">
                  토론할 챕터를 선택하세요
                </h2>
              </div>
              <button
                type="button"
                onClick={() => setChapterModalOpen(false)}
                data-testid="reading-close-chapter-modal-btn"
                aria-label="챕터 선택 창 닫기"
                className="rounded-xl p-2 text-slate-500 hover:bg-white hover:text-slate-900 transition-colors"
              >
                <X className="w-5 h-5" aria-hidden="true" />
              </button>
            </div>

            {(activeBook.chapters || []).length > 8 && (
              <div className="px-6 py-3 border-b border-slate-100 bg-slate-50/70">
                <div className="relative">
                  <Search
                    className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2"
                    aria-hidden="true"
                  />
                  <input
                    type="text"
                    value={chapterSearch}
                    onChange={(e) => setChapterSearch(e.target.value)}
                    data-testid="reading-chapter-search-input"
                    placeholder="챕터 번호 또는 제목으로 빠르게 검색... (예: 12, XLVI)"
                    className="w-full rounded-xl border border-slate-300 bg-white pl-10 pr-4 py-2 text-sm text-slate-900 focus:border-teal-500 focus:outline-none focus:ring-2 focus:ring-teal-200"
                  />
                </div>
              </div>
            )}

            <div className="p-5 sm:p-6 overflow-y-auto flex-1">
              {filteredChapters.length === 0 ? (
                <div className="py-12 text-center text-sm text-slate-500">
                  검색어와 일치하는 챕터가 없습니다.
                </div>
              ) : (
                <div
                  className="grid grid-cols-1 sm:grid-cols-2 gap-3"
                  data-testid="reading-chapter-list"
                >
                  {filteredChapters.map((ch) => {
                    const isSelected = selectedChapterIdx === ch.chapter_index;
                    const statusBadge =
                      ch.status === 'completed'
                        ? {
                            text: '완료',
                            cls: 'bg-emerald-100 text-emerald-800 border-emerald-200',
                          }
                        : ch.status === 'in_progress'
                          ? { text: '토론중', cls: 'bg-amber-100 text-amber-800 border-amber-200' }
                          : { text: '시작전', cls: 'bg-slate-100 text-slate-500 border-slate-200' };
                    return (
                      <button
                        key={ch.chapter_index}
                        type="button"
                        onClick={() => handleSelectChapterFromModal(ch.chapter_index)}
                        data-testid={`reading-chapter-btn-${ch.chapter_index}`}
                        className={`w-full text-left rounded-xl border px-4 py-3 transition-all ${
                          isSelected
                            ? 'border-teal-500 bg-teal-50 ring-2 ring-teal-200'
                            : 'border-slate-200 bg-white hover:border-teal-400 hover:bg-teal-50/40'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-sm sm:text-base font-bold text-slate-900 truncate">
                            {ch.chapter_index}. {ch.title}
                          </span>
                          <span
                            className={`shrink-0 rounded-full border px-2.5 py-0.5 text-xs font-bold ${statusBadge.cls}`}
                          >
                            {statusBadge.text}
                          </span>
                        </div>
                        {ch.byte_size > 0 && (
                          <p className="text-xs text-slate-500 mt-1">
                            {formatKb(ch.byte_size)}
                            {ch.summary ? ' · 요약 캐시됨' : ''}
                          </p>
                        )}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            <div className="px-6 py-3 bg-slate-50 border-t border-slate-200 flex items-center justify-between text-xs sm:text-sm text-slate-500">
              <span>원하는 챕터를 클릭하면 창이 닫히고 즉시 1:1 독서 토론이 시작됩니다.</span>
              <button
                type="button"
                onClick={() => setChapterModalOpen(false)}
                className="rounded-xl border border-slate-300 bg-white px-4 py-1.5 text-sm font-semibold text-slate-700 hover:bg-slate-100"
              >
                닫기
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
