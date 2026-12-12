import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Bot,
  ChevronDown,
  ChevronUp,
  Send,
  User as UserIcon,
} from 'lucide-react';
import apiClient from '../api/client';
import { useAuth } from '../context/AuthContext';
import {
  DEFAULT_MAX_BYTES,
  DEFAULT_MAX_MESSAGES,
  getLocalDateKey,
  loadAssistantChatSession,
  saveAssistantChatSession,
} from '../utils/assistantChatStorage';

const DEFAULT_META = {
  login_status: 'returning',
  days_since_last_login: null,
  quick_replies: [],
  provider: 'openai',
  model: '',
};

export default function AssistantChatbot() {
  const { user, token } = useAuth();
  const [isOpen, setIsOpen] = useState(true);
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [meta, setMeta] = useState(DEFAULT_META);
  const [messages, setMessages] = useState([]);
  const [storageStats, setStorageStats] = useState({
    totalBytes: 0,
    maxMessages: DEFAULT_MAX_MESSAGES,
    maxBytes: DEFAULT_MAX_BYTES,
  });
  const [prunedNotice, setPrunedNotice] = useState('');
  const [input, setInput] = useState('');
  const [errorMsg, setErrorMsg] = useState('');
  const endRef = useRef(null);
  const initializedTokenRef = useRef(null);

  const persistMessages = useCallback(
    (nextMessages, nextMeta, limitsOverride = {}) => {
      const saved = saveAssistantChatSession(
        user?.id,
        token,
        {
          messages: nextMessages,
          meta: nextMeta,
        },
        limitsOverride
      );
      setMessages(saved.messages);
      setStorageStats({
        totalBytes: saved.totalBytes,
        maxMessages: saved.maxMessages,
        maxBytes: saved.maxBytes,
      });
      if (saved.removedCount > 0) {
        setPrunedNotice(
          `대화 저장 한도(${saved.maxMessages}건 / ${Math.round(
            saved.maxBytes / 1024
          )}KB)를 초과한 오래된 대화 ${saved.removedCount}건이 자동 정리되었습니다.`
        );
      }
      return saved;
    },
    [user?.id, token]
  );

  const initializeChat = useCallback(async () => {
    if (!user?.id || !token) return;
    const initKey = `${user.id}:${token}:${getLocalDateKey()}`;
    if (initializedTokenRef.current === initKey) return;
    initializedTokenRef.current = initKey;

    // 1) 다른 서비스를 이용하다가 돌아온 경우(동일 로그인 세션):
    //    새로운 로그인 인사를 생성하지 않고 기존 대화 내용만 그대로 복원
    const cachedSession = loadAssistantChatSession(user.id, token);
    if (cachedSession && cachedSession.messages.length > 0) {
      setMeta(cachedSession.meta || DEFAULT_META);
      setMessages(cachedSession.messages);
      setStorageStats({
        totalBytes: cachedSession.totalBytes,
        maxMessages: cachedSession.maxMessages,
        maxBytes: cachedSession.maxBytes,
      });
      setErrorMsg('');
      setLoading(false);
      return;
    }

    // 2) 신규 로그인 직후: 이전 대화는 초기화하고 새 로그인 브리핑 인사만 표시·저장
    setLoading(true);
    setErrorMsg('');

    let backendLimits = {};
    try {
      const histRes = await apiClient.get('/api/assistant/history');
      const histData = histRes.data || {};
      if (histData.max_messages || histData.max_bytes) {
        backendLimits = {
          maxMessages: histData.max_messages,
          maxBytes: histData.max_bytes,
        };
      }
    } catch {
      backendLimits = {};
    }

    try {
      const res = await apiClient.get('/api/assistant/greeting');
      const data = res.data;
      const nextMeta = {
        login_status: data.login_status || 'returning',
        days_since_last_login: data.days_since_last_login ?? null,
        quick_replies: data.quick_replies || [],
        provider: data.provider || 'openai',
        model: data.model || '',
      };
      setMeta(nextMeta);
      const greetingMsg = {
        id: `greeting-${Date.now()}`,
        role: 'assistant',
        content: data.greeting,
        isGreeting: true,
      };
      persistMessages([greetingMsg], nextMeta, backendLimits);
    } catch {
      const fallbackMsg = {
        id: `greeting-fallback-${Date.now()}`,
        role: 'assistant',
        content:
          '안녕하세요! 오늘의 날씨와 주요 뉴스를 확인해 보세요.\n무엇을 도와 드릴까요?',
        isGreeting: true,
      };
      persistMessages([fallbackMsg], DEFAULT_META, backendLimits);
    } finally {
      setLoading(false);
    }
  }, [user?.id, token, persistMessages]);

  useEffect(() => {
    initializeChat();
  }, [initializeChat]);

  useEffect(() => {
    if (messages.length > 1) {
      endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }, [messages.length]);

  const latestGreetingIdx = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      if (messages[i]?.isGreeting) return i;
    }
    return -1;
  }, [messages]);

  const sendMessage = async (text) => {
    const trimmed = (text || '').trim();
    if (!trimmed || sending) return;

    const historyPayload = messages.slice(-20).map((m) => ({
      role: m.role,
      content: m.content,
    }));

    const userMsg = {
      id: `user-${Date.now()}`,
      role: 'user',
      content: trimmed,
    };
    const withUserSaved = persistMessages([...messages, userMsg], meta);
    setInput('');
    setSending(true);
    setErrorMsg('');

    try {
      const res = await apiClient.post('/api/assistant/chat', {
        message: trimmed,
        history: historyPayload,
      });
      const assistantMsg = {
        id: `assistant-${Date.now()}`,
        role: 'assistant',
        content: res.data.reply,
      };
      const serverLimits =
        res.data.max_messages || res.data.max_bytes
          ? {
              maxMessages: res.data.max_messages,
              maxBytes: res.data.max_bytes,
            }
          : {};
      const finalSaved = persistMessages(
        [...withUserSaved.messages, assistantMsg],
        meta,
        serverLimits
      );
      if (res.data.pruned_count > 0 && finalSaved.removedCount === 0) {
        setPrunedNotice(
          `대화 저장 한도를 초과한 오래된 대화 ${res.data.pruned_count}건이 자동 정리되었습니다.`
        );
      }
    } catch (err) {
      setErrorMsg(
        err.response?.data?.detail ||
          'AI 비서 응답 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.'
      );
    } finally {
      setSending(false);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    sendMessage(input);
  };

  return (
    <section
      data-testid="assistant-chatbot"
      aria-labelledby="assistant-chatbot-heading"
      className="mb-6 rounded-2xl bg-white border border-indigo-200/80 shadow-sm overflow-hidden"
    >
      {/* 헤더 바 */}
      <div className="flex flex-wrap items-center justify-between gap-3 px-5 sm:px-6 py-4 bg-gradient-to-r from-indigo-50/80 via-white to-violet-50/70 border-b border-indigo-100">
        <div className="flex flex-wrap items-center gap-3.5">
          <span className="w-12 h-12 rounded-xl bg-indigo-600 text-white inline-flex items-center justify-center shrink-0 shadow-xs">
            <Bot className="w-6 h-6" aria-hidden="true" />
          </span>
          <div>
            <h2
              id="assistant-chatbot-heading"
              className="text-[24px] sm:text-[28px] font-bold text-slate-900 leading-tight"
            >
              비서 챗봇
            </h2>
          </div>
        </div>

        <button
          type="button"
          onClick={() => setIsOpen((prev) => !prev)}
          data-testid="assistant-toggle-btn"
          aria-expanded={isOpen}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-4 py-2 text-[18px] font-medium text-slate-600 hover:bg-slate-50"
        >
          <span>{isOpen ? '접기' : '비서 열기'}</span>
          {isOpen ? (
            <ChevronUp className="w-5 h-5" aria-hidden="true" />
          ) : (
            <ChevronDown className="w-5 h-5" aria-hidden="true" />
          )}
        </button>
      </div>

      {isOpen && (
        <div className="p-5 sm:p-6 space-y-5">
          {prunedNotice && (
            <div
              role="status"
              data-testid="assistant-pruned-notice"
              className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-[18px] text-amber-800"
            >
              {prunedNotice}
            </div>
          )}

          {/* 대화 영역 (약 2배 확대) */}
          <div
            data-testid="assistant-chat-messages"
            className="space-y-5 min-h-[360px] sm:min-h-[420px] max-h-[580px] overflow-y-auto rounded-xl bg-slate-50/60 border border-slate-100 p-5 pr-4"
          >
            {loading ? (
              <div className="rounded-xl bg-white border border-slate-200 px-5 py-4 text-[21px] text-slate-500">
                AI 비서가 오늘의 날씨와 주요 뉴스를 정리하고 있습니다...
              </div>
            ) : (
              messages.map((msg, idx) => (
                <div
                  key={msg.id}
                  className={`flex items-start gap-3.5 ${
                    msg.role === 'user' ? 'justify-end' : 'justify-start'
                  }`}
                >
                  {msg.role === 'assistant' && (
                    <span className="w-11 h-11 rounded-full bg-indigo-100 text-indigo-700 inline-flex items-center justify-center shrink-0 mt-0.5">
                      <Bot className="w-5 h-5" aria-hidden="true" />
                    </span>
                  )}

                  <div
                    data-testid={
                      idx === latestGreetingIdx
                        ? 'assistant-greeting-message'
                        : `assistant-msg-${idx}`
                    }
                    className={`rounded-2xl px-5 py-4 text-[22px] sm:text-[23px] leading-relaxed whitespace-pre-line max-w-[85%] ${
                      msg.role === 'user'
                        ? 'bg-indigo-600 text-white rounded-tr-sm shadow-xs'
                        : 'bg-white border border-slate-200 text-slate-800 rounded-tl-sm shadow-xs'
                    }`}
                  >
                    {msg.content}
                  </div>

                  {msg.role === 'user' && (
                    <span className="w-11 h-11 rounded-full bg-slate-200 text-slate-700 inline-flex items-center justify-center shrink-0 mt-0.5">
                      <UserIcon className="w-5 h-5" aria-hidden="true" />
                    </span>
                  )}
                </div>
              ))
            )}
            {sending && (
              <div className="flex items-center gap-2 text-[21px] text-slate-400 pl-14">
                <span>AI 비서가 답변을 작성 중입니다...</span>
              </div>
            )}
            <div ref={endRef} />
          </div>

          {errorMsg && (
            <div
              role="alert"
              className="rounded-lg border border-red-200 bg-red-50 px-5 py-3 text-[21px] text-red-700"
            >
              {errorMsg}
            </div>
          )}

          {/* 빠른 질문 칩 */}
          {!loading && meta.quick_replies.length > 0 && (
            <div className="flex flex-wrap items-center gap-2.5">
              {meta.quick_replies.map((q, idx) => (
                <button
                  key={q}
                  type="button"
                  disabled={sending}
                  onClick={() => sendMessage(q)}
                  data-testid={`assistant-quick-reply-${idx}`}
                  className="rounded-full border border-indigo-200 bg-indigo-50/70 px-4 py-2 text-[18px] font-medium text-indigo-700 hover:bg-indigo-100 disabled:opacity-50 transition-colors"
                >
                  {q}
                </button>
              ))}
            </div>
          )}

          {/* 채팅 입력창 */}
          <form onSubmit={handleSubmit} className="flex items-center gap-3">
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={loading || sending}
              placeholder="AI 비서에게 질문하거나 도움을 요청하세요 (예: 오늘 날씨에 어울리는 옷차림 알려줘)"
              aria-label="AI 비서에게 메시지 입력"
              data-testid="assistant-chat-input"
              className="flex-1 rounded-xl border border-slate-300 bg-white px-5 py-3.5 text-[21px] text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200"
            />
            <button
              type="submit"
              disabled={loading || sending || !input.trim()}
              data-testid="assistant-chat-send-btn"
              className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-6 py-3.5 text-[21px] font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 transition-colors shrink-0"
            >
              <Send className="w-5 h-5" aria-hidden="true" />
              <span>전송</span>
            </button>
          </form>
        </div>
      )}
    </section>
  );
}
