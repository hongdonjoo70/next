"""규칙 기반 문서 구조 분석 (OpenAI 없이 원문만 보고 정리).

이 파일은 '원문에 적힌 내용'만 다룹니다. 원문에 없는 서류·기관·연락처·방법은 만들지 않습니다.

큰 흐름
1. split_sections : 원문을 '■ 지원 대상', '1. 신청 방법' 같은 제목 기준으로 항목(섹션)별로 나눔
2. classify_doc_type : 제목을 가장 중요하게 보고 문서 종류를 판단
3. line_dates / extract_dates : 날짜마다 '바로 앞뒤 문맥'과 '그 날짜가 속한 구절'로 역할·행동을 구분
4. extract_key_facts / extract_required_documents / caution_texts / method_steps
   : 핵심 정보, 필요 서류(제출 불필요·선택 제출·상충 구분), 유의사항, 원문에 적힌 절차를 뽑음
5. derive_tasks : 위 정보로 '실제로 할 일' 체크리스트를 만듦 (모든 할 일에 원문 근거 문장을 붙임)
"""
import re
from datetime import date, timedelta

# ==========================================
# 1. 날짜·시각 찾기
# ==========================================

# 2026년 12월 20일 / 2026.12.20 / 2026-12-20 / 2026/12/20
FULL = re.compile(r"(\d{4})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*일?")
# 12월 20일 (연도 없음)
MD = re.compile(r"(?<!\d)(\d{1,2})\s*월\s*(\d{1,2})\s*일")
# 12/20 (연도 없음)
SLASH = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])")

# 날짜 바로 뒤의 시각: '오후 6시', '18:00', '오전 10시 30분', '(목) 18시'
_TIME_AFTER = re.compile(
    r"^\s*(?:\(\s*[월화수목금토일]\s*\)\s*)?(오전|오후)?\s*(\d{1,2})\s*(?::\s*(\d{2})|시(?:\s*(\d{1,2})\s*분)?)"
)

# 두 날짜 사이에 이 표시만 있으면 '기간(A부터 B까지)'으로 봄
_RANGE_BETWEEN = re.compile(r"^\s*(?:부터)?\s*[~∼～\-–—]?\s*$")
# 한 줄 안에서 구절을 나누는 표시 (쉼표, 세미콜론, '그리고', '/')
# 단, 숫자 사이의 쉼표(500,000원)와 슬래시(12/20)는 구절 구분이 아님
_CLAUSE_SEP = re.compile(r"(?<!\d),|,(?!\d)|;|(?<!\d)/|/(?!\d)|그리고")
# 금액 항목을 나눌 때 쓰는 구분 표시 (숫자 사이 쉼표는 유지)
PART_SEP = re.compile(r"(?<!\d),|,(?!\d)|;")


def date_spans(line: str, today: date) -> list[dict]:
    """한 줄에서 날짜를 '위치'와 함께 찾습니다.

    - 연도가 없는 날짜는 같은 줄 앞쪽 날짜의 연도를 이어받습니다. (예: 2026년 12월 7일 ~ 12월 18일)
    - 같은 줄에 연도가 전혀 없으면 오늘 기준으로 연도를 추정하고 inferred=True(확인 필요)로 표시합니다.
    """
    spans = []
    for m in FULL.finditer(line):
        try:
            # year_src: 연도를 어디서 얻었는지
            #   'written'(원문에 연도가 적힘) / 'inherited'(같은 줄 앞 날짜의 연도를 이어받음) / 'guessed'(추정)
            spans.append({"start": m.start(), "end": m.end(),
                          "date": date(int(m[1]), int(m[2]), int(m[3])), "inferred": False,
                          "year_src": "written"})
        except ValueError:
            pass
    # 이미 찾은 날짜 자리는 같은 길이의 공백으로 가려서 위치가 어긋나지 않게 함
    masked = list(line)
    for s in spans:
        masked[s["start"]:s["end"]] = " " * (s["end"] - s["start"])
    masked = "".join(masked)

    partial = sorted(list(MD.finditer(masked)) + list(SLASH.finditer(masked)), key=lambda m: m.start())
    for m in partial:
        before = [s for s in spans if s["start"] < m.start()]
        prev = max(before, key=lambda s: s["start"]) if before else None
        try:
            if prev:
                # 같은 줄 앞 날짜의 연도를 이어받음
                d = date(prev["date"].year, int(m[1]), int(m[2]))
                inferred = prev["inferred"]
                if d < prev["date"]:
                    is_range = bool(_RANGE_BETWEEN.match(line[prev["end"]:m.start()]))
                    if is_range:
                        # 기간(12월 28일 ~ 1월 5일)에서 끝 날짜가 더 이르면 해를 넘긴 것
                        d = d.replace(year=d.year + 1)
                    elif prev["date"].month - d.month >= 6:
                        # 기간 표시는 없지만 12월 → 1월처럼 크게 거꾸로 가면 다음 해일 가능성이 큼 → 확인 필요
                        d = d.replace(year=d.year + 1)
                        inferred = True
                    # 그 밖에는 같은 해로 봄
                    # 예) '신청 마감은 2026년 12월 18일, 서류 제출 마감은 12월 15일' → 2026-12-15
            else:
                d = date(today.year, int(m[1]), int(m[2]))
                if d < today - timedelta(days=180):
                    d = d.replace(year=d.year + 1)
                inferred = True
        except ValueError:
            continue
        # 추정한 연도면 'guessed', 앞 날짜에서 확실히 이어받았으면 'inherited'
        spans.append({"start": m.start(), "end": m.end(), "date": d, "inferred": inferred,
                      "year_src": "guessed" if inferred else "inherited"})

    spans.sort(key=lambda s: s["start"])
    # 각 날짜 바로 뒤의 시각을 읽음
    for s in spans:
        s["time"] = None
        tm = _TIME_AFTER.match(line[s["end"]:])
        if tm:
            ampm, hour, minute = tm[1], int(tm[2]), int(tm[3] or tm[4] or 0)
            if ampm == "오후" and hour < 12:
                hour += 12
            elif ampm == "오전" and hour == 12:
                hour = 0
            if hour < 24 and minute < 60:
                s["time"] = f"{hour:02d}:{minute:02d}"
                s["end"] += tm.end()
    return spans


# ==========================================
# 2. 항목(섹션) 나누기
# ==========================================

# 항목 제목의 종류와, 제목이 이 말로 끝나면 그 종류로 보는 단어들
_CATEGORY_WORDS = {
    "docs": ("제출서류", "구비서류", "필요서류", "준비서류", "첨부서류", "준비물", "서류"),
    "period": ("신청기간", "접수기간", "모집기간", "신청일정", "접수일정", "기간", "일정",
               "신청기한", "접수기한", "제출기한", "납부기한", "기한"),
    "announce": ("결과발표", "선정결과발표", "선정발표", "합격자발표", "발표", "발표일", "결과안내"),
    "eligibility": ("지원대상", "신청대상", "모집대상", "대상", "신청자격", "지원자격", "자격", "자격요건"),
    # 받는 돈 항목: '지원'·'혜택'이 들어간 제목만 (그냥 '금액'으로 끝나는 제목은 받는 돈으로 단정하지 않음)
    # ('■ 납부 금액'이 '금액'으로 끝난다는 이유로 지원금 항목이 되던 문제 수정)
    "benefit": ("지원금액", "지원내용", "지원규모", "지원액", "지원금", "혜택"),
    # 내는 돈 항목: '납부 금액', '미납 보험료', '청구 내역'처럼 낼 돈을 모아 적은 제목
    "payment": ("납부금액", "납부액", "청구금액", "청구액", "고지금액", "고지액", "미납금액", "미납액",
                "부과금액", "부과액", "납부내역", "청구내역", "미납내역", "부과내역", "납부항목", "보험료", "요금"),
    "method": ("신청방법", "접수방법", "제출방법", "납부방법", "방법", "절차", "신청절차",
               "처리절차", "진행절차"),
    "caution": ("유의사항", "주의사항", "참고사항", "유의", "주의"),
    "contact": ("문의", "문의처", "연락처"),
}
_ALL_CATEGORY_WORDS = {w for ws in _CATEGORY_WORDS.values() for w in ws}

# '■ 제목' 처럼 기호가 붙은 줄
_MARK_HEADING = re.compile(r"^\s*[■□◆◇●○▶▷◎★☆▣▪◈]\s*(.+?)\s*$")
# '[제목]', '【제목】' 처럼 줄 전체가 괄호로 감싸진 줄 ('[안내] 신청은…'처럼 뒤에 글이 이어지면 제목 아님)
_BRACKET_HEADING = re.compile(r"^\s*[\[【]\s*([^\]】]+?)\s*[\]】]\s*$")
# '1. 신청 방법', '가. 제출 서류' 처럼 번호가 붙은 줄
_NUMBERED = re.compile(r"^\s*(?:\d{1,2}|[가-하])\s*[.)]\s*(.+?)\s*[:：]?\s*$")
# 목록 항목 앞의 기호·번호
_ITEM = re.compile(r"^\s*(?:[-•·*▪◦]|\d{1,2}\s*[.)]|[가-하]\s*[.)]|\(\d{1,2}\)|[①-⑳])\s*(.+)$")
# '이름: 값' 형식 줄 (이름에는 숫자가 없어야 함 → '18:00' 같은 시각과 구분)
_KV = re.compile(r"^\s*(?:[-•·*▪◦]\s*)?([^:：\d]{1,20}?)\s*[:：]\s*(.+)$")


def compact(s: str) -> str:
    """비교용: 공백·괄호·콜론을 모두 지운 문자열"""
    return re.sub(r"[\s:：()\[\]【】<>]", "", s or "")


def categorize(heading: str) -> str | None:
    """항목 제목이 어떤 종류인지 판단합니다. 제목이 그 단어로 '끝나야' 인정 (가장 긴 단어 우선)."""
    c = compact(heading)
    best, best_len = None, 0
    for cat, words in _CATEGORY_WORDS.items():
        for w in words:
            if c.endswith(w) and len(w) > best_len:
                best, best_len = cat, len(w)
    return best


def item_text(line: str) -> str:
    """목록 기호·번호를 뗀 내용만 돌려줍니다."""
    m = _ITEM.match(line)
    return (m[1] if m else line).strip()


def split_sections(text: str) -> list[dict]:
    """원문을 항목 제목 기준으로 나눕니다. 각 항목: {heading, category, lines(원문 줄)}"""
    sections = [{"heading": None, "category": None, "lines": []}]
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            sections[-1]["lines"].append("")
            continue
        heading, inline = None, None
        m = _MARK_HEADING.match(line) or _BRACKET_HEADING.match(line)
        if m:
            heading = m[1].strip()
            # '■ 지원 금액: 1인당 최대 50만 원'처럼 제목 뒤에 내용이 붙은 경우
            if re.search(r"[:：]", heading):
                heading, inline = [x.strip() for x in re.split(r"[:：]", heading, maxsplit=1)]
        else:
            n = _NUMBERED.match(line)
            # 번호 줄은 짧고 제목 단어로 끝날 때만 제목으로 봄 ('1. 온라인 신청서 작성'은 절차 항목)
            if n and len(compact(n[1])) <= 15 and categorize(n[1]):
                heading = n[1]
            elif re.fullmatch(r"[^:：]{1,15}[:：]", line) and categorize(line):
                heading = line  # '제출서류:'처럼 값 없이 끝나는 줄
            elif compact(line) in _ALL_CATEGORY_WORDS:
                heading = line  # '유의사항' 한 단어만 있는 줄
        if heading is not None:
            sections.append({"heading": heading.rstrip(":：").strip(), "category": categorize(heading), "lines": []})
            if inline:
                sections[-1]["lines"].append(inline)
        else:
            sections[-1]["lines"].append(line)
    return sections


def doc_title(text: str, sections: list[dict]) -> str:
    """문서 제목: '제목:' 줄 → 종류 없는 첫 항목 제목([...] 등) → 첫 줄 순서로 찾음"""
    m = re.search(r"^\s*제목\s*[:：]\s*(.+)$", text, re.M)
    if m:
        return m[1].strip()
    for s in sections:
        if s["heading"] and s["category"] is None:
            return s["heading"]
        if any(ln for ln in s["lines"]):
            break
    for ln in text.splitlines():
        if ln.strip():
            return ln.strip().strip("[]【】").strip()
    return ""


def _items(section: dict) -> list[tuple[str, str]]:
    """항목 안의 내용 줄을 (기호를 뗀 내용, 원문 줄) 목록으로 돌려줍니다."""
    return [(item_text(ln), ln) for ln in section["lines"] if ln.strip()]


# ==========================================
# 3. 문서 종류 판단
# ==========================================

# (문서 종류, 제목에 있으면 강하게 반영할 단어, 본문에 있으면 약하게 반영할 단어)
_DOC_TYPES = [
    ("계약서", ("계약서", "계약"), ("임대인", "임차인", "계약 기간", "계약기간", "보증금", "계약금")),
    ("지원사업 신청 안내", ("지원사업", "지원 사업", "모집", "지원금", "바우처", "장학"),
     ("지원 대상", "지원대상", "지원 금액", "지원금액", "지원 내용", "선정", "지원사업")),
    ("고지서·납부 안내", ("고지서", "고지", "납부", "보험료", "요금", "세금", "과태료", "청구"),
     ("납부 기한", "납부기한", "납부 금액", "납부금액", "고지", "보험료", "연체", "체납", "청구 금액")),
    ("신청 안내문", ("신청", "접수"), ("신청 기간", "신청기간", "신청 방법", "신청방법", "접수 기간")),
]

# '구비서류: A, B' 처럼 한 줄에 적힌 필요 서류 (줄 맨 앞에 있어야 함 → 문장 속 '제출 서류'는 제외)
_DOC_INLINE = re.compile(r"^\s*(?:[-•·*]\s*)?(구비\s*서류|제출\s*서류|준비물|첨부\s*서류|필요\s*서류|준비\s*서류)\s*[:：]\s*(.+)$")


def _doc_lines(sections: list[dict]) -> set[str]:
    """필요 서류 줄들 (문서 종류 판단에서 제외: '교육비 납부 영수증' 때문에 고지서로 오인하는 것 방지)"""
    out = set()
    for s in sections:
        for ln in s["lines"]:
            if ln and (s["category"] == "docs" or _DOC_INLINE.match(ln)):
                out.add(ln)
    return out


def classify_doc_type(title: str, text: str, sections: list[dict]) -> str:
    """제목에 있는 단어는 5점, 본문(필요 서류 줄 제외)에 있는 단어는 1점으로 계산해 가장 높은 종류를 고릅니다."""
    skip = _doc_lines(sections)
    body = "\n".join(ln for ln in text.splitlines() if ln.strip() not in skip)
    best, best_score = "안내문", 0
    for name, title_words, body_words in _DOC_TYPES:
        score = 5 * sum(1 for w in title_words if w in title) + sum(1 for w in body_words if w in body)
        if score > best_score:
            best, best_score = name, score
    return best


# ==========================================
# 4. 날짜와 역할 (날짜마다 바로 앞뒤 문맥으로 판단)
# ==========================================

ROLES = ("start", "deadline", "announce", "event", "other")

# 날짜를 '기한 관련'으로 볼 단어 (예전 규칙 + 발표·기간·시작)
_DATE_CONTEXT = ("까지", "기한", "마감", "납부", "제출", "신청", "접수", "발표", "기간", "일정", "시작", "부터")
APPLY_WORDS = ("신청", "접수", "모집", "제출")
# 이 말만 있는 라벨은 무엇의 마감인지 모르므로 앞에 '신청' 등을 붙임
_GENERIC_LABELS = {"마감", "마감일", "시작", "시작일", "종료", "종료일", "기한"}


def infer_role(context: str) -> str:
    """문맥 단어로 날짜의 역할을 정합니다. (발표 → 시작 → 마감 → 일정 순서로 확인)"""
    if any(w in context for w in ("발표", "결과 안내", "결과안내", "합격자")):
        return "announce"
    if any(w in context for w in ("부터", "시작", "개시")):
        return "start"
    if any(w in context for w in ("까지", "마감", "기한", "이내")):
        return "deadline"
    if any(w in context for w in ("교육일", "행사", "면접", "시험일", "일시")):
        return "event"
    return "other"


def strip_dates(text: str, today: date) -> str:
    """글에서 날짜·시각·'까지/부터'를 지운 나머지 (라벨·할 일 제목 만들 때 사용)"""
    out = list(text)
    for s in date_spans(text, today):
        out[s["start"]:s["end"]] = " " * (s["end"] - s["start"])
    rest = re.sub(r"[~∼～]|까지|부터", " ", "".join(out))
    rest = item_text(rest)
    return re.sub(r"\s+", " ", rest).strip(" -:：,.")


def _clean_label(s: str) -> str:
    s = re.sub(r"\s+", " ", item_text(s)).strip(" ,.;:：-~·")
    return re.sub(r"(은|는|이|가|을|를|의)$", "", s).strip()


def _clause_bounds(line: str, spans: list[dict], i: int) -> tuple[int, int]:
    """i번째 날짜가 속한 구절의 시작·끝 위치 (쉼표 등 구분 표시와 앞뒤 날짜 사이에서 자름)"""
    lo = spans[i - 1]["end"] if i > 0 else 0
    hi = spans[i + 1]["start"] if i + 1 < len(spans) else len(line)
    seps_before = [m.end() for m in _CLAUSE_SEP.finditer(line, lo, spans[i]["start"])]
    seps_after = [m.start() for m in _CLAUSE_SEP.finditer(line, spans[i]["end"], hi)]
    start = seps_before[-1] if seps_before else (lo if i > 0 else 0)
    end = seps_after[0] if seps_after else hi
    return start, end


def line_dates(line: str, today: date, heading: str = "", category: str | None = None) -> list[dict]:
    """한 줄의 날짜마다 {label, date, time, role, evidence, context, inferred, needs_check}를 만듭니다.

    - 역할은 '그 날짜 바로 뒤 짧은 말(까지/부터/발표)' → '그 날짜 바로 앞 말(시작/마감)' →
      (날짜가 하나뿐일 때만) 줄 전체·항목 제목 순서로 판단합니다.
      예) '신청 시작 2026년 12월 7일, 마감 2026년 12월 18일' → 시작 / 마감
    - context는 그 날짜가 속한 구절입니다. 한 줄에 여러 행동이 있어도 섞이지 않게 합니다.
      예) '신청은 …18일까지, 납부는 …20일까지' → '신청은 …18일까지' / '납부는 …20일까지'
    - evidence는 항상 원문 줄 전체입니다. (원문 대조용)
    """
    spans = date_spans(line, today)
    if not spans:
        return []
    whole = f"{heading} {line}"
    if not (any(w in whole for w in _DATE_CONTEXT) or category in ("period", "announce")):
        return []  # 기한과 무관한 날짜(발행일 등)는 예전처럼 제외
    kv = _KV.match(line)
    apply_word = next((w for w in APPLY_WORDS if w in whole), None)
    out, i = [], 0
    while i < len(spans):
        sp = spans[i]
        nxt = spans[i + 1] if i + 1 < len(spans) else None
        # 기간(A ~ B): 앞은 시작, 뒤는 마감(신청·납부 등 문맥일 때) 또는 일정 종료
        if nxt and _RANGE_BETWEEN.match(line[sp["end"]:nxt["start"]]):
            is_apply = bool(apply_word) or any(w in whole for w in ("납부", "마감", "기한"))
            prefix = apply_word or (kv[1].strip() if kv else heading) or "기간"
            out.append(_date_item(f"{prefix} 시작" if apply_word else f"{prefix} 시작일",
                                  sp, "start" if is_apply else "event", line, line))
            out.append(_date_item(f"{prefix} 마감" if apply_word else f"{prefix} 종료일",
                                  nxt, "deadline" if is_apply else "event", line, line))
            i += 2
            continue
        c_start, c_end = _clause_bounds(line, spans, i)
        clause = line[c_start:c_end].strip(" ,;/")
        before = line[c_start:sp["start"]]
        after_short = line[sp["end"]:c_end][:10]
        role = infer_role(after_short)
        if role == "other":
            role = infer_role(before)
        if role == "other":
            role = infer_role(whole if len(spans) == 1 else heading)

        if len(spans) == 1 and kv:
            label = kv[1].strip()                     # '납부 기한: 2026년 12월 20일' → '납부 기한'
        elif len(spans) > 1:
            label = _clean_label(before) or _clean_label(after_short) or heading or "날짜"
            if apply_word and label in _GENERIC_LABELS:
                label = f"{apply_word} {label}"       # ', 마감 …' → '신청 마감'
        elif len(compact(strip_dates(line, today))) <= 3 and heading:
            label = heading                           # 날짜만 있는 줄 → 항목 제목 ('선정 결과 발표')
        else:
            label = item_text(line)[:60]              # 그 밖에는 원문 줄 (예전 방식)
        out.append(_date_item(label, sp, role, line, clause if len(spans) > 1 else line))
        i += 1
    return out


def _date_item(label: str, span: dict, role: str, line: str, context: str) -> dict:
    return {
        "label": label[:60],
        "date": span["date"].isoformat(),
        "time": span["time"],
        "role": role,
        "evidence": line,
        "context": context,
        "inferred": bool(span["inferred"]),
        "year_source": span.get("year_src", "written"),
        # 연도를 추정했거나 역할을 알 수 없으면 사용자가 확인해야 함
        "needs_check": bool(span["inferred"]) or role == "other",
    }


def extract_dates(sections: list[dict], today: date) -> list[dict]:
    """모든 항목의 날짜를 모읍니다.

    같은 날짜에 서로 다른 업무 마감이 있을 수 있으므로, 날짜·역할이 같아도 라벨이나 근거 줄이 다르면 모두 남깁니다.
    """
    found = []
    for s in sections:
        for line in s["lines"]:
            if line:
                found += line_dates(line, today, s["heading"] or "", s["category"])
    out, seen = [], set()
    for d in found:
        key = (d["date"], d["role"], d["label"], d["evidence"])
        if key not in seen:
            seen.add(key)
            out.append(d)
    return out


def main_deadline(deadlines: list[dict]) -> str | None:
    """문서의 대표 마감일 = 역할이 '마감'이고 확인이 필요 없는 날짜 중 가장 이른 날
    (발표일·시작일·연도를 추정한 날짜는 제외)"""
    dates = [d["date"] for d in deadlines
             if d.get("role") == "deadline" and d.get("date") and not d.get("needs_check")]
    return min(dates) if dates else None


# ----- 저장된 기한의 확정 여부 (서류함 표시 · 6차 자동 알림 공통 기준) -----
# 불확실한 날짜를 확정된 기한(D-Day·알림)으로 쓰지 않기 위해 한곳에서 판단합니다.
def _ev_key(s) -> str:
    """근거 문장 비교용: 공백 제거"""
    return re.sub(r"\s+", "", str(s or ""))


def deadline_confirmed(d) -> bool:
    """확정된 날짜인지: 날짜가 있고, 확인 필요 · 연도 추정 · 원문 불일치가 아님
    (예전 데이터처럼 year_inferred·verified 칸이 없으면 그 조건은 통과로 봄)"""
    return (isinstance(d, dict) and isinstance(d.get("date"), str) and bool(d["date"])
            and not d.get("needs_check") and not d.get("year_inferred") and d.get("verified") is not False)


def _linked(d, ev: str) -> bool:
    """기한 d가 근거 ev(공백 제거한 근거 문장)의 할 일과 '정확히' 연결되는지

    - 같은 근거 문장 (예: '- 수강료 500,000원 (2026년 12월 20일까지)')
    - 또는 분석 때 원문 구조로 확인해 기록해 둔 금액 줄(applies_to)
      (예: 공통 '■ 납부 기한'의 날짜 ↔ '- 수강료: 350,000원' 할 일)
    applies_to가 없는 예전 데이터는 '같은 근거 문장'만 봄 (기존과 같음)
    """
    if not ev or not isinstance(d, dict):
        return False
    if _ev_key(d.get("evidence")) == ev:
        return True
    links = d.get("applies_to")
    return isinstance(links, list) and any(_ev_key(x) == ev for x in links)


def task_due_unsure(task: dict, deadlines: list) -> bool:
    """할 일의 기한을 확정할 수 없는지 (True면 D-Day·기한 초과·알림에 쓰지 않음)

    - 제목에 '기한 확인 필요'가 붙은 할 일 (예전 데이터용 보조 조건)
    - 할 일과 '같은 날짜 + 같은 근거 문장'으로 정확히 연결된 기한이 있으면 그 기한들만 보고 판단
      → 같은 날짜에 확정된 신청 기한과 불확실한 납부 기한이 함께 있어도 서로 영향을 주지 않음
    - 정확히 연결된 기한이 없는데, 같은 날짜에 확정할 수 없는 기한이 있으면
      어느 기한의 날짜인지 알 수 없으므로 확정하지 않음 (날짜만으로 연결을 확정하지 않음)
    - 같은 날짜의 기한이 아예 없으면 할 일 자체의 날짜로 봄 (분석 단계에서 확인된 날짜만 할 일 기한이 됨)
    """
    if "기한 확인 필요" in str(task.get("title") or ""):
        return True
    due = task.get("due_date")
    if not due:
        return False  # 기한 없음 ('기한 확인 필요'와 구분)
    same_date = [d for d in (deadlines or []) if isinstance(d, dict) and d.get("date") == due]
    # 정확한 연결: 같은 근거 문장 또는 분석 때 기록한 금액 줄(applies_to) — task_time과 같은 목록·같은 기준
    exact = _exact_links(task, deadlines)
    if exact:
        if not all(deadline_confirmed(d) for d in exact):
            return True  # 확정 기한과 불확실한 기한에 함께 연결 → 확정하지 않음
        # 서로 다른 기한에 중복 연결 → 어느 기한의 할 일인지 불분명 → 확정하지 않음
        # (같은 기한이 두 번 저장된 단순 중복은 _deadline_key가 같으므로 하나로 봄)
        return len({_deadline_key(d) for d in exact}) > 1
    return any(not deadline_confirmed(d) for d in same_date)


def _deadline_key(d: dict) -> tuple:
    """기한 구분용 열쇠: 날짜 + 근거 문장 + 역할 + 시각 + 기한 이름이 모두 같으면 '같은 기한'(단순 중복 데이터)
    (같은 문장에서 나온 '신청 마감'과 '서류 제출 마감'처럼 이름이 다르면 서로 다른 기한
     → 할 일이 어느 기한의 것인지 구분할 수 없으므로 확정하지 않음. 프론트 deadlineKey와 같은 기준)"""
    return (d.get("date"), _ev_key(d.get("evidence")), d.get("role"), d.get("time"), _ev_key(d.get("label")))


def _exact_links(task: dict, deadlines: list) -> list[dict]:
    """할 일과 '같은 날짜 + 정확한 연결(같은 근거 문장 또는 applies_to)'인 원문 기한 목록
    (task_due_unsure와 task_time이 같은 목록으로 판단하도록 한곳에 둠)"""
    due = task.get("due_date")
    ev = _ev_key(task.get("evidence"))
    if not due or not ev:
        return []
    return [d for d in (deadlines or []) if isinstance(d, dict) and d.get("date") == due and _linked(d, ev)]


def task_time(task: dict, deadlines: list) -> str | None:
    """할 일의 마감 시각을 원문 기한에서 가져옵니다. 정확히 연결될 때만 쓰고, 아니면 None(날짜만으로 계산).

    연결 조건 (모두 만족해야 함) — 다른 할 일의 마감 시각을 임의로 가져오지 않기 위함
    - task_due_unsure가 '확정'으로 판단한 할 일 (같은 연결 목록 · 같은 기준)
      → 확정 + 불확실 기한에 함께 연결되거나, 서로 다른 기한에 중복 연결되면 시각을 쓰지 않음
    - 정확히 연결된 기한(같은 근거 문장 또는 applies_to)의 역할이 '마감(deadline)'
    - 그 시각이 딱 하나
    """
    if not task.get("due_date") or task_due_unsure(task, deadlines):
        return None
    exact = _exact_links(task, deadlines)
    if not exact or any(d.get("role") != "deadline" for d in exact):
        return None  # 연결된 마감이 없거나, 마감이 아닌 날짜(시작일 등)와 연결됨
    times = {d.get("time") for d in exact}
    t = times.pop() if len(times) == 1 else None
    return t if isinstance(t, str) and t else None


def doc_due_of(analysis) -> tuple[str | None, str | None]:
    """서류 자체의 공식 마감일과 시각 (서류함 '서류 마감' · 6차 알림 공통 기준)

    - 역할이 '마감'(예전 데이터는 역할 없음 포함)이고 확정된 날짜 중 가장 이른 날
    - 저장된 main_deadline 값과 예전 데이터 대체 계산에 같은 기준을 적용하기 위해 deadlines에서 다시 계산
    - 시각: 그 날짜의 확정된 마감 시각이 딱 하나일 때만 (여러 개면 임의로 고르지 않음)
    """
    deadlines = analysis.get("deadlines") if isinstance(analysis, dict) else None
    cands = [d for d in (deadlines if isinstance(deadlines, list) else [])
             if deadline_confirmed(d) and d.get("role") in (None, "deadline")]
    if not cands:
        return None, None
    due = min(d["date"] for d in cands)
    times = {d.get("time") for d in cands if d["date"] == due}
    time = times.pop() if len(times) == 1 else None
    return due, time if isinstance(time, str) and time else None


# ==========================================
# 5. 핵심 정보
# ==========================================

# 값 안에 이런 말이 있으면 '정확하지 않을 수 있음' → 확인 필요
_UNCERTAIN = ("약 ", "예정", "변동", "미정", "추후", "○○", "내외", "가량")


def extract_key_facts(sections: list[dict]) -> list[dict]:
    """지원 대상·지원 금액·문의처 항목의 내용과, '납부 금액: 125,000원' 같은 금액 줄을 뽑습니다."""
    facts = []
    for s in sections:
        if s["category"] in ("eligibility", "benefit", "contact"):
            for value, line in _items(s):
                facts.append(make_fact(s["heading"], value, line))
        elif s["category"] == "payment":
            # 낼 돈을 모아 적은 항목('■ 납부 금액', '■ 미납 보험료')
            # - 금액 줄: 금액별 핵심 정보(money_facts)가 '수강료'처럼 항목 이름으로 따로 만들므로 여기서는 넣지 않음
            #   (넣으면 '납부 금액 · 수강료: 350,000원'이 먼저 남아 합계 항목과 이름이 맞지 않게 됨)
            # - 날짜 줄('납부 기한: …'): 신청·납부 기한에 이미 나오므로 핵심 정보에 다시 넣지 않음
            # - 그 밖의 '이름: 값' 줄('납부 방법: 계좌이체'): 그 줄의 이름으로 기록
            #   (제목 '납부 금액'을 이름으로 쓰면 금액 정보처럼 보이고 '확인 필요'가 붙음)
            for value, line in _items(s):
                if MONEY_RE.search(line) or FULL.search(line) or MD.search(line):
                    continue
                kv = _KV.match(line)
                if kv:
                    facts.append(make_fact(kv[1].strip(), kv[2].strip(), line))
        elif s["category"] not in ("docs", "method", "caution"):
            for line in s["lines"]:
                kv = _KV.match(line) if line else None
                if kv and re.search(r"(금액|액|요금|보험료|세액|금)$", kv[1].strip()) and re.search(r"\d.*원", kv[2]):
                    facts.append(make_fact(kv[1].strip(), kv[2].strip(), line))
    return facts


def amount_numbers(s: str) -> list[str]:
    """값 속의 숫자 덩어리 (예: '125,000원' → ['125,000'])"""
    return re.findall(r"\d[\d,.]*\d|\d", s or "")


def make_fact(label: str, value: str, line: str) -> dict:
    needs = any(w in value for w in _UNCERTAIN) or ("금액" in label and not re.search(r"\d", value))
    return {"label": label, "value": value, "evidence": line, "needs_check": needs}


# ==========================================
# 6. 필요 서류 (필수 / 선택 / 제출 불필요 / 확인 필요)
# ==========================================

# 제출하지 않아도 되는 서류를 뜻하는 표현
_NOT_REQUIRED = ("필요 없", "필요없", "필요하지 않", "불필요", "제출하지 않", "내지 않아도", "않아도 됩",
                 "생략 가능", "생략할 수", "생략 가", "면제", "제출 제외", "제출에서 제외")
# 상황에 따라 내는 서류(선택 제출)를 뜻하는 표현
_OPTIONAL = ("선택 제출", "선택제출", "선택 사항", "선택사항", "(선택)", "해당자만", "해당자에 한",
             "해당 시", "해당하는 경우", "해당되는 경우", "필요 시", "필요시", "희망자")

_BULLET_ONLY = re.compile(r"^\s*[-•·*▪◦]\s*(.+)$")
# 문장 속 서류 이름의 끝말
_DOC_SUFFIX = ("신청서", "등본", "초본", "증명서", "사본", "영수증", "확인서", "증빙서류", "진단서", "신분증", "계약서")
_STANDALONE = ("사본", "등본", "초본", "증명서", "영수증", "확인서", "서류", "진단서")
_ACTION_WORDS = ("제출", "첨부", "지참", "준비", "구비", "가져", "내야")


def requirement_of(phrase: str) -> str:
    """'required'(필수) / 'optional'(선택·해당 시) / 'not_required'(제출 불필요)"""
    if any(w in phrase for w in _NOT_REQUIRED):
        return "not_required"
    if any(w in phrase for w in _OPTIONAL):
        return "optional"
    return "required"


def _clean_doc_name(name: str) -> str:
    name = re.sub(r"\s*(각\s*)?\d+\s*부\s*$", "", name.strip())
    # 이름 뒤의 '(선택)', '(해당자만)' 같은 꼬리표는 이름에서 뺌 (구분은 requirement로 함)
    name = re.sub(r"\s*\((?:선택|해당|필요|생략|제출)[^)]*\)\s*$", "", name)
    return name.strip(" .,·")


def _doc(name_phrase: str, evidence: str, req: str | None = None) -> dict | None:
    name = _clean_doc_name(name_phrase)
    if not name:
        return None
    return {"name": name, "evidence": evidence, "requirement": req or requirement_of(name_phrase),
            "needs_check": False, "note": ""}


def _clauses(line: str) -> list[str]:
    """한 줄을 '쉼표·마침표·하되·지만' 기준으로 나눠, 부정 표현이 어느 서류에 걸리는지 구분합니다."""
    # 숫자 사이의 쉼표·마침표(1,000원 / 1.5)는 나누지 않음
    return [c for c in re.split(r"\s*(?:(?<!\d)[,.]|[,.](?!\d)|;|하되|지만|으나)\s*", item_text(line)) if c.strip()]


def _doc_names_in(clause: str) -> list[str]:
    """'신분증과 통장 사본을 제출' → ['신분증', '통장 사본']"""
    names = []
    for seg in re.split(r"\s*(?:·|및|그리고)\s*|(?<=[가-힣])(?:과|와)\s+", clause):
        words = seg.split()
        for k, w in enumerate(words):
            w = re.sub(r"(을|를|이|가|은|는|도|만|의|과|와)$", "", w)
            if not w.endswith(_DOC_SUFFIX):
                continue
            if w in _STANDALONE and k > 0:
                w = f"{words[k - 1]} {w}"  # '통장 사본'처럼 띄어 쓴 서류명
            names.append(w)
    return names


def _same_doc(a: str, b: str) -> bool:
    """서류 이름이 같은지 (공백 무시, 한쪽이 다른 쪽을 포함해도 같다고 봄: '등본' ⊂ '주민등록등본')"""
    ca, cb = compact(a), compact(b)
    return bool(ca and cb) and (ca == cb or (len(min(ca, cb, key=len)) >= 3 and (ca in cb or cb in ca)))


def extract_required_documents(sections: list[dict]) -> tuple[list[dict], list[dict]]:
    """(필요 서류 목록, 제출하지 않아도 되는 서류 목록)을 돌려줍니다.

    1. 목록: '제출 서류' 항목과 '구비서류: …' 줄
    2. 문장: 유의사항을 포함한 모든 문장에서 '…은 제출할 필요 없습니다', '해당자만 제출' 같은 말을 찾음
    3. 목록에 있는데 다른 문장에서 '불필요/선택/생략'이라고 하면 서로 어긋나므로
       requirement='check'(제출 여부 확인 필요)로 바꾸고 그 문장을 note로 붙임
    4. 목록이 아예 없으면 '제출·첨부' 문장 속 서류 이름을 필요 서류로 씀 (유의사항 문장은 제외)
    """
    listed = []
    for s in sections:
        if s["category"] == "docs":
            for value, line in _items(s):
                row_req = requirement_of(value)
                for name in re.split(r"[,、]", value):
                    d = _doc(name, line, row_req if row_req != "required" else None)
                    if d:
                        listed.append(d)
        lines = s["lines"]
        i = 0
        while i < len(lines):
            m = _DOC_INLINE.match(lines[i]) if lines[i] else None
            if not m:
                i += 1
                continue
            for name in re.split(r"[,、·]", m[2]):
                d = _doc(name, lines[i])
                if d:
                    listed.append(d)
            j = i + 1
            # 바로 아래 '- 통장 사본' 같은 기호 목록만 이어서 받음 (빈 줄·다른 줄에서 멈춤)
            while j < len(lines) and lines[j] and _BULLET_ONLY.match(lines[j]):
                d = _doc(_BULLET_ONLY.match(lines[j])[1], lines[j])
                if d:
                    listed.append(d)
                j += 1
            i = j

    # 문장 속 서류 언급 (유의사항 포함, 서류 목록 줄은 제외)
    mentions = []
    for s in sections:
        if s["category"] == "docs":
            continue
        for line in s["lines"]:
            if not line or _DOC_INLINE.match(line) or _BULLET_ONLY.match(line) and line in {d["evidence"] for d in listed}:
                continue
            for clause in _clauses(line):
                req = requirement_of(clause)
                if req == "required" and not any(w in clause for w in _ACTION_WORDS):
                    continue
                for name in _doc_names_in(clause):
                    mentions.append({**_doc(name, line, req), "caution": s["category"] == "caution"})

    excluded = [d for d in listed if d["requirement"] == "not_required"]
    if listed:
        required = [d for d in listed if d["requirement"] != "not_required"]
        for d in required:
            conflict = next((m for m in mentions if m["requirement"] != "required"
                             and _same_doc(m["name"], d["name"])), None)
            if conflict:
                # 목록에는 있는데 다른 곳에서 '불필요/선택'이라고 함 → 사용자 확인 필요
                d["requirement"] = "check"
                d["needs_check"] = True
                d["note"] = conflict["evidence"]
        for m in mentions:
            if m["requirement"] == "not_required" and not any(_same_doc(m["name"], d["name"]) for d in required):
                excluded.append(m)
    else:
        positives = [m for m in mentions if m["requirement"] != "not_required" and not m["caution"]]
        negatives = [m for m in mentions if m["requirement"] == "not_required"]
        required = []
        for p in positives:
            neg = next((n for n in negatives if _same_doc(n["name"], p["name"])), None)
            if neg:
                # 한 문서 안에서 '제출'과 '제출 불필요'가 함께 나옴 → 확인 필요
                p = {**p, "requirement": "check", "needs_check": True, "note": neg["evidence"]}
            required.append(p)
        excluded = [n for n in negatives if not any(_same_doc(n["name"], p["name"]) for p in positives)]

    def unique(items):
        out, seen = [], set()
        for d in items:
            key = compact(d["name"])
            if key and key not in seen:
                seen.add(key)
                out.append({k: v for k, v in d.items() if k != "caution"})
        return out

    return unique(required), unique(excluded)


# ==========================================
# 7. 유의사항, 절차, 발신 기관
# ==========================================

def caution_texts(sections: list[dict]) -> list[str]:
    """유의사항·주의사항 항목의 문장과 '※'로 시작하는 줄을 원문 그대로 돌려줍니다."""
    out = []
    for s in sections:
        for line in s["lines"]:
            if not line:
                continue
            if s["category"] == "caution":
                out.append(item_text(line))
            elif line.startswith("※"):
                out.append(line.lstrip("※").strip())
    return [c for c in out if c]


def method_steps(sections: list[dict]) -> list[str]:
    """원문의 '신청 방법·절차' 항목에 적힌 단계만 돌려줍니다. 없으면 빈 목록."""
    steps = []
    for s in sections:
        if s["category"] == "method":
            steps += [value for value, _ in _items(s)]
    return steps


def find_issuer(text: str) -> str:
    m = re.search(r"(?:발신|발행|기관|보내는\s*곳)\s*[:：]\s*(.+)", text)
    return m[1].strip() if m else ""


# ==========================================
# 8. 할 일(체크리스트) 만들기
# ==========================================

def _pay_subject(text: str) -> str:
    for w in ("보험료", "세금", "요금", "과태료", "수수료"):
        if w in text:
            return w
    return ""


# ----- 금액 항목: 내는 돈(납부) / 받는 돈(지원금·환급금) 구분 -----
# 금액: 500,000원 / 2만 원 / 1.5만원 (숫자 속 쉼표는 금액의 일부)
MONEY_RE = re.compile(r"\d[\d,]*(?:\.\d+)?\s*(?:만\s*)?원")
# 받는 돈: 핵심 정보에만 보여 주고 납부 할 일은 만들지 않음
RECEIVE_WORDS = ("지원", "환급", "혜택", "장려금", "보조금", "감면", "할인", "적립", "포상", "상금")
# 내는 돈: 이 말이 항목 이름에 있으면 납부 항목
PAY_WORDS = ("납부", "납입", "청구", "고지", "보험료", "요금", "세액", "세금", "수수료", "수강료",
             "과태료", "참가비", "등록금", "이용료", "회비", "부담금", "본인부담", "자부담")
# 할 일 제목에 그대로 쓸 수 있는 '돈 이름' (납부 금액·납부액처럼 일반적인 이름은 제외)
_PAY_NOUNS = ("보험료", "요금", "세금", "세액", "수수료", "수강료", "과태료", "참가비", "등록금", "이용료",
              "회비", "부담금")


def _money_name(seg: str, today: date) -> str:
    """금액 앞의 말에서 항목 이름만 남김: '(12월 18일까지) 및 수강료' → '수강료'"""
    name = strip_dates(seg, today)
    name = re.sub(r"[()\[\]【】:：·]", " ", name)
    name = re.sub(r"^\s*(및|그리고|또는)\s+", "", name)
    # 이름 끝의 꾸밈말을 모두 뗌: '1인당 최대' → '' (그러면 항목 제목을 이름으로 씀)
    name = re.sub(r"(?:\s*(?:1인당|1회|최대|최소|약|총|월|각))+\s*$", "", name)
    return _clean_label(name)


# 금액 사이의 관계(선차감·감면·사후 지원·본인부담·정산 등)를 뜻하는 말
# → 그 관계가 원문으로 검증되기 전에는(2단계 money_plan) 받는 돈·내는 돈으로 단정하지 않음
#   (금액 자체는 핵심 정보에 그대로 남고 '확인 필요'로 표시됨)
_MONEY_RELATION = ("차감", "공제", "감면", "할인", "사후", "정산", "본인부담", "자부담", "차액", "실납부")


def _money_kind(name: str, seg: str, heading: str, category: str | None) -> str:
    """'pay'(내는 돈) / 'receive'(받는 돈) / 'other'(확인 필요).

    seg: 그 금액 자신의 구절 (한 구절에 금액이 여러 개면 다른 금액의 말이 섞이지 않게 그 금액 부분만)

    판단 순서
    1) 항목 이름·구절에 금액 관계를 뜻하는 말(차감·감면·사후·본인부담·정산 등) → 'other'
    2) 항목 이름과 구절을 '모두' 검사해서 근거를 모음
       - 한쪽 근거만 있으면 → 그대로 판단
       - 받는 돈·내는 돈 근거가 함께 있으면(충돌) → 상위 제목으로 정하지 않고 'other'
       - 근거가 하나도 없으면 → 3)으로
    3) 항목 제목(상위 문맥): 한쪽만 있으면 판단 / 함께 있거나 하나도 없으면 'other' (지원금으로 단정하지 않음)
       예) '■ 납부 금액' 아래 '교재비' → 내는 돈, '■ 지원 내용' 아래 '교재비' → 받는 돈,
           '■ 지원금 및 납부 금액' 아래 '교재비' → 확인 필요
    """
    near = f"{name} {seg}"
    if any(w in near for w in _MONEY_RELATION):
        return "other"
    receive = any(w in near for w in RECEIVE_WORDS)
    pay = any(w in near for w in PAY_WORDS)
    if receive and pay:
        return "other"  # 근거 충돌 → 상위 제목으로 확정하지 않음
    if receive or pay:
        return "receive" if receive else "pay"
    h = heading or ""
    receive = category == "benefit" or any(w in h for w in RECEIVE_WORDS)
    pay = category == "payment" or any(w in h for w in PAY_WORDS)
    if receive != pay:
        return "receive" if receive else "pay"
    return "other"  # 상위 제목도 근거가 없거나 충돌


def extract_money_items(sections: list[dict], today: date) -> list[dict]:
    """원문의 금액마다 {name, amount, kind, evidence, dates}를 만듭니다.

    - 쉼표·세미콜론으로 구절을 나누되, 숫자 사이 쉼표(500,000원)는 나누지 않음
    - 한 구절에 금액이 여러 개면 금액마다 따로 ('지원금 500,000원 및 자부담 20,000원')
    - dates: 그 금액 바로 뒤(다음 금액 전까지)에 적힌 날짜. 첫 금액보다 앞의 날짜는 첫 금액 것으로 봄
    """
    items = []
    for si, s in enumerate(sections):
        if s["category"] in ("docs", "caution"):
            continue
        heading = s["heading"] or ""
        for line in s["lines"]:
            if not line or not MONEY_RE.search(line):
                continue
            body = item_text(line)
            spans = date_spans(body, today)
            cuts = [0] + [m.end() for m in PART_SEP.finditer(body)] + [len(body) + 1]
            for ps, pe in zip(cuts, cuts[1:]):
                pe = min(pe, len(body))
                part = body[ps:pe]
                moneys = list(MONEY_RE.finditer(body, ps, pe))
                for k, m in enumerate(moneys):
                    seg_start = moneys[k - 1].end() if k else ps
                    seg_end = moneys[k + 1].start() if k + 1 < len(moneys) else pe
                    kv = _KV.match(part) if k == 0 else None
                    name = kv[1].strip() if kv else _money_name(body[seg_start:m.start()], today)
                    if not name:
                        name = heading
                    # 이 금액에 딸린 날짜: 금액 뒤 ~ 다음 금액 전 (첫 금액은 구절 시작부터)
                    lo = ps if k == 0 else m.start()
                    dates = [sp["date"].isoformat() for sp in spans if lo <= sp["start"] < seg_end]
                    items.append({
                        "name": name,
                        "amount": re.sub(r"\s+", " ", m[0]).strip(),
                        # 금액 성격: 이름 + 그 금액 자신의 구절(seg) + 항목 제목으로 판단
                        "kind": _money_kind(name, body[seg_start:seg_end], heading, s["category"]),
                        "evidence": line,
                        # 이 금액이 들어 있는 항목(섹션) 번호·제목 (공통 납부 기한의 적용 범위 확인용)
                        "section": si,
                        "heading": heading,
                        "dates": dates,
                        # 이 금액에 붙은 조건 ('1인당 최대', '(해당자만)' 등): 금액 앞뒤의 같은 구절에서 찾음
                        "cond_before": money_conditions(body[seg_start:m.start()]),
                        "cond_after": money_conditions(body[m.end():seg_end], after=True),
                    })
    return items


# 금액의 뜻을 바꾸는 조건 (중복 제거·항목 분리 때 잃으면 안 되는 말)
# 짧은 말은 문맥으로 판단: '약 50만 원'의 약(계약·예약 제외), '월 3만 원'의 월('12월' 제외)
_MONEY_COND = re.compile(
    r"1인당|인당|최대|최소|(?<![가-힣])약(?=\s*\d)|매\s*월|월별|(?<![가-힣\d])월(?=\s*\d)|회당|1\s*회"
    r"|해당\s*자\s*만|해당\s*자|해당\s*시|선택\s*(?:사항|납부)?|희망자|별도")
# '10만 원 이상'처럼 금액 바로 뒤에 붙을 때만 조건인 말 ('만 19세 이상 청년'의 이상은 금액 조건이 아님)
_MONEY_COND_AFTER = re.compile(r"^\s*(이상|이하|미만|초과)")


def money_conditions(s: str, after: bool = False) -> list[str]:
    """글 속 금액 조건을 나온 순서대로 돌려줍니다 (공백은 하나로 정리, 중복 없음)
    after=True: 금액 뒤의 글 → 바로 뒤의 '이상·이하·미만·초과'도 조건으로 봄"""
    out = []
    if after:
        m = _MONEY_COND_AFTER.match(s or "")
        if m:
            out.append(m[1])
    for m in _MONEY_COND.finditer(s or ""):
        c = re.sub(r"\s+", " ", m[0]).strip()
        if c not in out:
            out.append(c)
    return out


def conditions_of(f: dict) -> set[str]:
    """핵심 정보(항목 이름 + 값)에 들어 있는 조건 (공백 무시해서 비교)"""
    s = f"{f.get('label', '')} {f.get('value', '')}"
    conds = {compact(c) for c in money_conditions(s)}
    # 금액 바로 뒤의 '이상·이하·미만·초과'
    conds |= set(re.findall(r"원\s*(이상|이하|미만|초과)", s))
    return conds


# '비·료·금·세'로 끝나는 비용 이름 (교재비·실습비·연체금 등) — 이것만으로 확정하지 않고 아래 조건을 함께 봄
_COST_SUFFIX = re.compile(r"[가-힣](?:비|료|금|세)$")
# 무엇의 돈인지 알 수 없는 일반 명칭: '이름 전체가 정확히 같을 때만' 일반 명칭으로 봄
# ('요금'은 일반 명칭이지만 '전기요금'·'수도요금'·'통신요금'·'가스요금'은 구체적인 항목)
_GENERIC_PAY_NAMES = {"금액", "비용", "요금", "납부금", "납입금", "청구금", "고지금", "부과금", "미납금", "체납금", "세"}
# 여러 금액을 묶은 말 (총액·합계 등): 이름 어디에 있어도 개별 항목으로 더하지 않음 (중복 합산 방지)
_TOTAL_NAME = re.compile(r"합계|총액|총금액|총납부|소계|전체|잔금|잔액|일괄|^총")


def concrete_pay_name(name: str) -> bool:
    """원문 항목 이름이 '무엇의 돈인지' 알 수 있는 구체적인 이름인지 (할 일 제목에 그대로 쓸지 판단)

    True : '신청 수수료', '수강료', '건강보험료', '전기요금', '교재비', '실습비', '연체금', '정산보험료'
    False: '납부 금액', '금액', '요금', '납부금', '비용'(일반 명칭과 정확히 같음), '합계', '총액'
    - 보험료·요금 같은 정해진 돈 이름이 들어 있거나, '비·료·금·세'로 끝나야 함
    """
    core = compact(_name_core(name))
    if not core or core in _GENERIC_PAY_NAMES or _TOTAL_NAME.search(core):
        return False
    return any(w in core for w in _PAY_NOUNS) or bool(_COST_SUFFIX.search(core))


def summable_pay_name(name: str) -> bool:
    """합계에 더해도 되는 이름인지 (할 일 제목 판단보다 엄격)

    concrete_pay_name 조건 + 받는 돈 이름('지원금')이나 금액 관계 표현('정산보험료'·'본인부담금')이 없어야 함
    → 이런 항목은 이름은 그대로 보여 주되, 합계는 만들지 않음 (관계 검증은 2단계 money_plan)
    """
    core = compact(_name_core(name))
    if any(w in core for w in RECEIVE_WORDS) or any(w in core for w in _MONEY_RELATION):
        return False
    return concrete_pay_name(name)


def _pay_display(name: str, text: str) -> str:
    """할 일 제목에 쓸 돈 이름: '연체금'·'교재비'·'전기요금'처럼 원문 이름이 구체적이면 그대로(다른 이름으로 바꾸지 않음),
    '납부 금액'처럼 일반 명칭이면 문서의 돈 이름(보험료 등)"""
    return name if concrete_pay_name(name) else _pay_subject(text)


def _name_core(name: str) -> str:
    """'수강료 납부 금액' → '수강료' (기한 줄과 이름으로 짝지을 때 사용)"""
    core = re.sub(r"(납부|납입)?\s*(금액|액)$", "", name).strip()
    return "" if core in ("", "납부", "납입", "청구", "고지") else core


def _ws_eq(a: str, b: str) -> bool:
    """공백을 무시하고 같은 문장인지"""
    return re.sub(r"\s+", "", a or "") == re.sub(r"\s+", "", b or "")


def _due_ctx(d: dict) -> str:
    """기한의 문맥: 라벨 + 그 날짜가 속한 구절 (없으면 원문 줄)"""
    return f"{d['label']} {d.get('context') or d['evidence']}"


def _is_pay_due(d: dict) -> bool:
    """납부 기한인지: 구절에 내는 돈 말(납부·수수료 등)이 있고 '신청·제출' 같은 말이 없을 때만
    ('분할 납부를 원하시는 경우 …까지 신청'은 납부가 아니라 신청 기한)
    '신청 수수료'·'접수비'처럼 돈 이름 속의 '신청·접수'는 신청 행동으로 보지 않음"""
    c = re.sub(r"(신청|접수|제출)\s*(수수료|비|료)", r"\2", _due_ctx(d))
    return any(w in c for w in PAY_WORDS) and not any(w in c for w in APPLY_WORDS)


def _line_section(sections: list[dict] | None, line) -> int | None:
    """원문 줄이 들어 있는 항목(섹션) 번호.
    원문 전체에서 그 줄이 '정확히 한 번'만 나올 때만 돌려줌
    → 없거나, 다른 항목에서 반복되거나, 같은 항목 안에서 반복되면 None (어느 줄인지 알 수 없음)"""
    key = _ws(str(line or ""))
    if not sections or not key:
        return None
    hits = [i for i, s in enumerate(sections) for ln in s["lines"] if ln and _ws(ln) == key]
    return hits[0] if len(hits) == 1 else None


def _is_pay_section(s: dict) -> bool:
    """낼 돈을 적은 항목인지
    - 제목이 있어야 함 (제목 없는 목록은 적용 범위를 알 수 없음)
    - 제목에 받는 돈 말(지원·환급 등)이 함께 있으면 '납부 항목'으로 분류되었어도 아님 ('지원금 및 납부 금액')
    - '납부 금액'처럼 납부 항목으로 분류되었거나, 제목에 내는 돈 말이 있음"""
    h = s.get("heading") or ""
    if not h or any(w in h for w in RECEIVE_WORDS):
        return False
    return s.get("category") == "payment" or any(w in h for w in PAY_WORDS)


def _is_pay_due_section(s: dict) -> bool:
    """별도의 '■ 납부 기한' 항목인지: 기한 항목이고 제목에 납부 말이 있으며 신청·제출 말이 없음"""
    h = s.get("heading") or ""
    return (s.get("category") == "period" and any(w in h for w in ("납부", "납입"))
            and not any(w in h for w in APPLY_WORDS))


# '비·료·금·세'로 끝나지만 비용 이름이 아닌 흔한 말 (기한 문구 속 비용 이름 찾기에서 제외)
_NOT_COST_WORDS = {"완료", "종료", "무료", "자료", "재료", "입금", "송금", "현금", "출금", "예금", "지금", "방금", "조금"}
# 낱말 끝의 조사 ('교재비는' → '교재비')
_JOSA_END = re.compile(r"(?:으로|은|는|이|가|을|를|의|와|과|도|만|에|로)$")


def _cost_names_in(text: str, item_names: set[str]) -> set[str]:
    """글(기한 문구) 속의 '특정 비용·지원금 이름' (공백 없이)
    1) 이 서류에 실제로 적힌 금액 항목 이름 (교재비·실습비·전기요금·지원금 등)
    2) 정해진 돈 이름 (보험료·수수료·요금 등)
    3) '비·료·금·세'로 끝나는 구체적인 비용 이름, 받는 돈 말 (지원·환급 등)
    → 목록에 없는 비용 이름도 놓치지 않기 위해 세 가지를 함께 봄"""
    c = compact(text)
    found = {n for n in item_names if n and n in c}
    found |= {w for w in _PAY_NOUNS if w in c}
    for tok in re.findall(r"[가-힣]+", text or ""):
        tok = _JOSA_END.sub("", tok)
        if not tok or tok in _NOT_COST_WORDS:
            continue
        if concrete_pay_name(tok) or any(w in tok for w in RECEIVE_WORDS):
            found.add(tok)
    return found


def _receive_due(d: dict) -> bool:
    """지원금 지급·환급 같은 '받는 돈'의 기한인지 (납부 기한으로 연결하지 않음)"""
    c = _due_ctx(d)
    return "지급" in c or any(w in c for w in RECEIVE_WORDS)


def _due_in_scope(p: dict, d: dict, sections: list[dict] | None, item_names: set[str]) -> bool:
    """'금액 1개 + 납부 기한 1개' 연결의 적용 범위가 원문 구조로 분명한지
    - 확정된 마감 날짜여야 함 (deadline_confirmed: 연도 추정·확인 필요·원문 불일치 제외)
    - 받는 돈(지원금 지급 등)의 기한이 아니어야 함
    - 기한 문구에 이 금액이 아닌 다른 비용 이름이 있으면 연결 안 함 ('교재비 납부 기한' ↛ 수강료)
    - 금액과 기한이 같은 항목(제목 없는 목록 포함) 안에 있거나,
      금액은 납부 항목 제목 아래 · 기한은 별도의 '■ 납부 기한' 항목 아래
    원문 항목 정보(sections)가 없으면 확인할 수 없으므로 연결하지 않음 (검증 우회 방지)"""
    if not sections or not deadline_confirmed(d) or _receive_due(d):
        return False
    si = _line_section(sections, d.get("evidence"))
    ps = _line_section(sections, p.get("evidence"))
    if si is None or ps is None:
        return False
    core = compact(_name_core(p["name"]))
    if core and any(not (n in core or core in n) for n in _cost_names_in(_due_ctx(d), item_names)):
        return False
    if si == ps:
        return True
    return _is_pay_section(sections[ps]) and _is_pay_due_section(sections[si])


def _common_pay_due(payments: list[dict], free_pay: list[dict], due_list: list[dict],
                    sections: list[dict] | None, items: list[dict] | None) -> dict | None:
    """여러 납부 금액에 '공통 납부 기한' 하나를 연결해도 되는지 판단합니다. 원문 구조로 확실할 때만 그 기한을 돌려줌.

    조건 (모두 만족해야 함)
    0) 원문 항목(sections)과 전체 금액 목록(items)이 있어야 함 (없으면 적용 범위를 확인할 수 없음)
    1) 어느 금액에도 따로 적힌 날짜가 없고, 이름 등으로 먼저 연결된 금액도 없음
       (금액별 개별 기한이 있으면 그쪽 우선 → 개별·공통이 섞인 서류는 공통 기한을 연결하지 않음)
    2) 남은 납부 기한이 딱 하나이고, 확정된 '마감' 날짜 (deadline_confirmed: 연도 추정·확인 필요·원문 불일치 제외)
    3) 일반적인 공통 납부 기한이어야 함: 기한 문구에 특정 비용·지원금 이름이 없고 지급·환급 기한이 아님
       ('수강료 납부 기한', '교재비 납부 기한', '지원금 지급 기한'은 공통 기한이 아님)
    4) 모든 금액이 '하나의' 납부 항목 제목 아래에 있음 (납부 구역이 여러 개면 연결 안 함)
       그 제목에 받는 돈 말이 섞여 있지 않고, 그 항목 안의 금액은 모두 내는 돈
    5) 적용 범위가 원문 구조로 분명함
       (가) 금액들과 기한이 같은 납부 항목 제목 아래 (예: '■ 납부 금액' 안의 '- 납부 기한: …')
       (나) 기한은 별도의 '■ 납부 기한' 항목 아래
       어느 쪽이든 그 항목 안의 마감은 이 기한 하나뿐
    6) 그 기한 줄과 금액 줄이 원문에 한 번씩만 나옴 (같은 문장이 반복되면 어느 줄인지 알 수 없음)
    """
    if not sections or items is None or len(free_pay) != 1 or not payments:
        return None
    if any(p["dates"] or p["due"] is not None or p["unclear"] for p in payments):
        return None
    d = free_pay[0]
    if not deadline_confirmed(d) or d.get("role") != "deadline" or _receive_due(d):
        return None
    item_names = {compact(i["name"]) for i in items if i.get("name")}
    if _cost_names_in(_due_ctx(d), item_names):
        return None  # 특정 비용·지원금의 기한 → 공통 기한이 아님
    secs = {_line_section(sections, p["evidence"]) for p in payments}
    if len(secs) != 1 or None in secs:
        return None  # 납부 구역이 여러 개이거나, 금액 줄이 반복됨
    ps = secs.pop()
    if not _is_pay_section(sections[ps]):
        return None
    if any(i.get("section") == ps and i.get("kind") != "pay" for i in items):
        return None
    si = _line_section(sections, d.get("evidence"))
    if si is None:
        return None
    if sum(1 for x in due_list if _line_section(sections, x.get("evidence")) == si) != 1:
        return None  # 그 항목 안에 마감이 여러 개
    if si == ps or _is_pay_due_section(sections[si]):
        return d
    return None


def link_payments(payments: list[dict], due_list: list[dict], ctx, is_pay,
                  sections: list[dict] | None = None, items: list[dict] | None = None) -> list[dict]:
    """납부 항목마다 기한을 하나씩 연결합니다. 연결된 기한 목록을 돌려줍니다.

    1) 그 금액 바로 뒤에 적힌 날짜 → 같은 줄의 마감 날짜와 연결
    2) 이름이 맞는 납부 기한 ('수강료' ↔ '수강료 납부 기한: …')
    3) 남은 납부 금액 1개 + 남은 납부 기한 1개 → 적용 범위가 원문 구조로 분명할 때만 (_due_in_scope)
    4) 공통 납부 기한: 여러 금액 + 납부 기한 1개 → 원문 구조로 확실할 때만 (_common_pay_due)
    그 밖에는 임의로 연결하지 않고 unclear=True (기한 확인 필요)
    sections·items: 원문 항목과 전체 금액 목록. 없으면 3·4번은 확인할 수 없으므로 연결하지 않음
    """
    used = []
    for p in payments:
        p["due"], p["unclear"] = None, False
        if p["dates"]:
            same = [d for d in due_list if _ws_eq(d["evidence"], p["evidence"]) and d["date"] in p["dates"]]
            if len(same) == 1:
                p["due"] = same[0]
                used.append(same[0])
            else:
                p["unclear"] = True  # 날짜가 적혀 있지만 마감으로 확인되지 않거나 여러 개
    free = lambda: [d for d in due_list if is_pay(d) and not any(d is u for u in used)]  # noqa: E731
    waiting = [p for p in payments if p["due"] is None and not p["unclear"]]
    for p in waiting:
        core = _name_core(p["name"])
        named = [d for d in free() if core and compact(core) in compact(ctx(d))]
        if len(named) == 1:
            p["due"] = named[0]
            used.append(named[0])
    waiting = [p for p in waiting if p["due"] is None]
    item_names = {compact(i["name"]) for i in (items or []) if i.get("name")}
    common = _common_pay_due(payments, free(), due_list, sections, items) if len(waiting) > 1 else None
    if len(waiting) == 1 and len(free()) == 1 and _due_in_scope(waiting[0], free()[0], sections, item_names):
        # 3) 금액 1개 + 기한 1개: 적용 범위가 원문 구조로 분명하고 확정된 기한일 때만
        waiting[0]["due"] = free()[0]
        used.append(waiting[0]["due"])
    elif common is not None:
        # 4) 공통 납부 기한: 원문 구조로 모든 금액에 적용됨이 확실할 때만
        for p in waiting:
            p["due"] = common
        used.append(common)
    else:
        for p in waiting:
            p["unclear"] = True  # 적용 대상이 불명확 → 기한 확인 필요
    return used


def attach_payment_links(text: str, deadlines: list[dict], today: date) -> None:
    """납부 금액과 연결된 기한에 그 금액의 원문 줄을 기록합니다. (deadlines[i]['applies_to'])

    왜: 공통 '■ 납부 기한'처럼 할 일(금액 줄)과 기한의 근거 문장이 다를 때도
        할 일 기한·마감 시각·완료 상태를 '정확히' 연결하기 위함 (날짜만으로 연결하지 않음)
    - 할 일 만들기·합계와 같은 연결 규칙(link_payments)을 원문에 다시 적용해서 기록
      → AI가 준 연결 정보는 쓰지 않음 (들어온 applies_to는 지우고 새로 만듦)
    - 기록하는 것: 원문에 한 번만 나오는 금액 줄 + 확정된 마감 기한에 연결된 경우만
      (같은 줄이 반복되거나 기한이 불확실하면 기록하지 않음 → 날짜·시각을 임의로 확정하지 않음)
    """
    for d in deadlines:
        if isinstance(d, dict):
            d.pop("applies_to", None)
    sections = split_sections(text)
    items = extract_money_items(sections, today)
    pays = [p for p in items if p["kind"] == "pay"]
    dated = [d for d in deadlines if isinstance(d, dict) and d.get("date")]
    due_list = sorted((d for d in dated if d.get("role") == "deadline"),
                      key=lambda d: (bool(d.get("needs_check")), d["date"]))
    link_payments(pays, due_list, _due_ctx, _is_pay_due, sections, items)
    for p in pays:
        d = p["due"]
        if d is None or p["unclear"] or not deadline_confirmed(d):
            continue
        if _line_section(sections, p["evidence"]) is None:
            continue  # 같은 금액 줄이 원문에 여러 번 → 어느 줄의 할 일인지 알 수 없음
        links = d.setdefault("applies_to", [])
        if p["evidence"] not in links:
            links.append(p["evidence"])


def derive_tasks(doc_type: str, text: str, deadlines: list[dict], docs: list[dict], facts: list[dict],
                 today: date) -> list[dict]:
    """원문에서 찾은 기한·서류·금액으로 '실제 행동' 할 일을 만듭니다. 모든 할 일에 원문 근거를 붙입니다.

    - 행동(신청/납부 등)은 날짜가 속한 '구절(context)'로만 판단 → 한 줄에 여러 행동이 있어도 섞이지 않음
    - 필요 서류 준비의 기한은 '신청(제출) 마감일' (시작일·발표일이 아님)
    - 납부 금액마다 '항목명 금액 납부하기' 할 일을 따로 만들고 그 금액의 기한만 연결
      (지원금·환급금 같은 받는 돈은 할 일을 만들지 않음, 금액과 기한 연결이 불분명하면 '기한 확인 필요')
    - 결과 발표일 → '결과 확인' (마감으로 취급하지 않음)
    - 확인이 필요한 날짜(연도 추정 등)는 할 일 기한으로 쓰지 않고 제목에 '기한 확인 필요'를 붙임
    - 제출 여부가 서로 어긋나는 서류는 '제출 여부 확인' 할 일로 만들고 기한을 붙이지 않음
    """
    dated = [d for d in deadlines if d.get("date")]
    due_list = sorted((d for d in dated if d.get("role") == "deadline"),
                      key=lambda d: (bool(d.get("needs_check")), d["date"]))

    # 기한 문맥·납부 기한 판단은 합계(payment_total)·연결 기록(attach_payment_links)과 같은 함수 사용
    ctx, is_pay = _due_ctx, _is_pay_due

    def due_of(d):
        return None if (d is None or d.get("needs_check")) else d["date"]

    def suffix(d):
        return " (기한 확인 필요)" if d is not None and d.get("needs_check") else ""

    # 납부 금액과 기한 짝짓기 (짝지어진 기한은 아래에서 일반 마감 할 일로 또 만들지 않음)
    # 원문 항목(sections)과 전체 금액 목록(items)을 함께 넘겨 적용 범위를 확인함
    sections = split_sections(text)
    items = extract_money_items(sections, today)
    payments = [p for p in items if p["kind"] == "pay"]
    used = link_payments(payments, due_list, ctx, is_pay, sections, items)

    def is_used(d):
        return any(d is u for u in used)

    apply_due = next((d for d in due_list if not is_pay(d) and not is_used(d)
                      and any(w in ctx(d) for w in APPLY_WORDS)), None)
    # 필요 서류 준비의 기한 = '신청·제출 마감'만 사용
    # (납부 기한이나 다른 마감을 서류 준비 기한으로 임의 지정하지 않음)
    doc_due = apply_due
    # 원문에 마감 날짜는 있지만 신청·제출 마감이 아니면 → '기한 확인 필요' (날짜가 아예 없으면 '기한 없음')
    doc_note = suffix(doc_due) if doc_due else (" (기한 확인 필요)" if due_list else "")
    is_application = doc_type in ("지원사업 신청 안내", "신청 안내문")

    tasks = []
    for d in docs:
        if d.get("requirement") == "check":
            tasks.append(_task(f"(확인 필요) 제출 여부 확인: {d['name']}", None, d.get("note") or d["evidence"]))
            continue
        head = "(해당 시) 서류 준비" if d.get("requirement") == "optional" else "필요 서류 준비"
        tasks.append(_task(f"{head}: {d['name']}{doc_note}", due_of(doc_due), d["evidence"]))
    if is_application and apply_due:
        tasks.append(_task(("신청서 제출" if docs else "신청하기") + suffix(apply_due),
                           due_of(apply_due), apply_due["evidence"]))

    # 납부 금액마다 할 일 1개: '신청 수수료 20,000원 납부하기' (kind='payment' 표시 → AI 결과와 합칠 때 사용)
    for p in payments:
        title = f"{_pay_display(p['name'], text)} {p['amount']} 납부하기".strip()
        d = p["due"]
        if p["unclear"] or d is None:
            tasks.append(_task(title + " (기한 확인 필요)", None, p["evidence"], kind="payment"))
        else:
            tasks.append(_task(title + suffix(d), due_of(d), p["evidence"], kind="payment"))

    # 금액과 기한을 짝짓지 못한 납부 항목이 있으면, 남은 납부 기한은 그 항목들의 '확인 필요' 할 일로 대신함
    # (같은 납부를 '수수료 납부' 할 일로 한 번 더 만들지 않음)
    unclear_pay = any(p["unclear"] or p["due"] is None for p in payments)

    for d in due_list:
        if (d is apply_due and is_application) or is_used(d):
            continue
        if is_pay(d):
            if unclear_pay:
                continue
            # 금액이 적히지 않은 정상적인 납부 기한은 그대로 할 일로 만듦
            title = f"{_pay_subject(text)} 납부".strip()
            tasks.append(_task(title + suffix(d), due_of(d), d["evidence"], kind="payment"))
            continue
        else:
            title = _action_title(d, today)
        tasks.append(_task(title + suffix(d), due_of(d), d["evidence"]))

    for d in dated:
        if d.get("role") == "announce":
            title = "선정 결과 확인" if "선정" in ctx(d) else "결과 확인"
            tasks.append(_task(title + suffix(d), due_of(d), d["evidence"]))
    return tasks


def _action_title(d: dict, today: date) -> str:
    """신청·납부가 아닌 마감의 할 일 제목: 그 날짜가 속한 구절에서 날짜를 뺀 말
    ('신청은'처럼 너무 짧으면 '신청하기'로 바꿈)"""
    rest = _clean_label(strip_dates(d.get("context") or d["evidence"], today))
    if len(compact(rest)) <= 4:
        word = next((w for w in APPLY_WORDS + ("납부",) if w in rest or w in d["label"]), None)
        return f"{word}하기" if word else (d["label"] or "마감 확인")
    return rest


def _task(title: str, due: str | None, evidence: str, kind: str = "action") -> dict:
    """kind: 'payment'(납부 할 일) / 'action'(그 밖의 할 일)"""
    return {"title": title[:120], "due_date": due, "evidence": evidence, "source": "derived", "kind": kind}


# 실제로 돈을 내는 행동 / 그 밖의 행동 (신청·확인·서류 준비 등)
PAY_ACTIONS = ("납부", "납입", "내기", "결제", "송금", "이체")
OTHER_ACTIONS = ("신청", "확인", "제출", "접수", "준비", "발급", "첨부", "조회", "수령", "받기")
# 제목 뒤·앞에 붙는 상태 안내 문구: 행동 분류에서는 빼고 봄 (제목 자체는 바꾸지 않음)
# 서류 이름에 들어가는 말 ('교육비 납부 영수증 준비'는 서류 준비 할 일)
_DOC_NOUNS = ("영수증", "서류", "증명서", "사본", "등본", "초본", "확인서", "신청서")
_STATUS_NOTES = re.compile(r"\((?:기한|금액|날짜|제출 여부)?\s*확인 필요\)|\(해당 시\)|\(선택\)")


def _last_pos(text: str, words: tuple) -> int:
    """글에서 단어들이 마지막으로 나오는 위치 (없으면 -1)"""
    return max(text.rfind(w) for w in words)


def is_payment_title(title: str) -> bool:
    """할 일 제목이 '실제로 돈을 내는' 할 일인지 판단합니다. 금액이 있다는 이유만으로는 판단하지 않습니다.

    - '(기한 확인 필요)' 같은 상태 안내 문구는 먼저 빼고 판단
        '수강료 500,000원 납부하기 (기한 확인 필요)' → 납부 할 일
    - 마지막 행동이 납부·결제·내기 → 납부 할 일
        '신청 수수료 20,000원 납부하기', '주민등록등본 발급 수수료 납부'
    - 마지막 행동이 신청·확인·준비·발급 등 → 납부 할 일 아님
        '지원금 500,000원 신청', '환급금 확인', '분할납부 신청', '교육비 납부 영수증 준비'
    - 행동 말이 없으면: 내는 돈 이름(수수료·보험료 등)이 있고 받는 돈(지원금·환급금)이 아닐 때만 납부
    """
    t = _STATUS_NOTES.sub(" ", title or "")
    # 서류(영수증·등본 등) 준비 할 일은 납부가 아님. 단 '등본 발급 수수료 납부'처럼 수수료를 내는 일은 납부
    if any(w in t for w in _DOC_NOUNS) and not any(w in t for w in _PAY_NOUNS):
        return False
    pay, other = _last_pos(t, PAY_ACTIONS), _last_pos(t, OTHER_ACTIONS)
    if pay >= 0:
        return pay > other
    if other >= 0:
        return False
    return any(w in t for w in _PAY_NOUNS) and not any(w in t for w in RECEIVE_WORDS)


# ==========================================
# 9. 전체 규칙 분석
# ==========================================

def amounts_in(value: str) -> list[str]:
    """글 속 금액을 공백 없이 정확한 단위로 꺼냄: '1인당 최대 50만 원' → ['50만원'], '1,500,000원' → ['1,500,000원']"""
    return [re.sub(r"\s+", "", m) for m in MONEY_RE.findall(value or "")]


def _ws(s: str) -> str:
    """공백을 모두 뺀 글 (근거 줄 비교용)"""
    return re.sub(r"\s+", "", s or "")


def parse_won(amount: str) -> int | None:
    """금액 글자를 원 단위 숫자로: '500,000원' → 500000, '50만 원' → 500000, '1.5만원' → 15000
    (읽을 수 없으면 None)"""
    m = re.fullmatch(r"(\d[\d,]*(?:\.\d+)?)\s*(만)?\s*원", (amount or "").strip())
    if not m:
        return None
    try:
        n = float(m[1].replace(",", ""))
    except ValueError:
        return None
    return int(round(n * 10000)) if m[2] else int(round(n))


def won_values(value: str) -> list:
    """글 속 금액들을 '실제 금액'으로 바꾼 목록 (50만 원과 500,000원은 둘 다 500000)
    숫자로 읽지 못한 금액은 공백을 뺀 글자 그대로 둠"""
    out = []
    for a in amounts_in(value):
        n = parse_won(a)
        out.append(n if n is not None else a)
    return out


def same_money_fact(a: dict, b: dict) -> bool:
    """두 핵심 정보가 '같은 금액 정보'인지 판단합니다.

    - 근거 줄이 같고, 실제 금액이 정확히 같아야 함 ('50만 원' = '500,000원', '500,000원' ≠ '1,500,000원')
    - 그 줄에 금액이 하나뿐이면 → 같은 정보 ('지원 내용 · 교육비 지원금 500,000원' = '교육비 지원금 · 500,000원')
    - 그 줄에 금액이 여러 개면 → 항목 이름이 겹칠 때만 같은 정보
      (같은 줄의 '지원금 500,000원'과 '수강료 500,000원'은 서로 다른 항목이므로 둘 다 유지)
    """
    if not a.get("evidence") or _ws(a.get("evidence")) != _ws(b.get("evidence")):
        return False
    am, bm = won_values(str(a.get("value", ""))), won_values(str(b.get("value", "")))
    if not am or sorted(map(str, am)) != sorted(map(str, bm)):
        return False
    if len(MONEY_RE.findall(a["evidence"])) == 1:
        return True
    la, lb = compact(str(a.get("label", ""))), compact(str(b.get("label", "")))
    return bool(la and lb) and (la in lb or lb in la)


def dedupe_money_facts(facts: list[dict]) -> list[dict]:
    """같은 금액 정보가 여러 번 있으면 하나만 남깁니다. (글자 수가 아니라 '조건'으로 고름)

    - 한쪽의 조건('최대', '1인당', '해당자만', '선택' 등)이 다른 쪽 조건을 모두 포함하면 → 그쪽을 남김
    - 서로 상대에게 없는 조건을 갖고 있으면 → 하나로 합치지 않고 둘 다 남김 (조건을 잃지 않기 위해)
    - 조건이 같으면 먼저 나온 것을 남김
    - 하나라도 '확인 필요'였으면 확인 필요를 유지
    """
    out: list[dict] = []
    for f in facts:
        merged = False
        for k, g in enumerate(out):
            if not same_money_fact(g, f):
                continue
            cg, cf = conditions_of(g), conditions_of(f)
            if cf <= cg:
                keep = g
            elif cg <= cf:
                keep = f
            else:
                continue  # 조건이 서로 달라 합치면 정보가 사라짐 → 따로 둠
            out[k] = {**keep, "needs_check": bool(g.get("needs_check")) or bool(f.get("needs_check"))}
            merged = True
            break
        if not merged:
            out.append(f)
    return out


def _money_value(m: dict) -> str:
    """금액 항목의 표시 값: 원문 조건을 함께 붙임 ('1인당 최대 50만 원', '500,000원 (해당자만)')"""
    before = " ".join(m.get("cond_before") or [])
    after = list(m.get("cond_after") or [])
    # '이상·이하·미만·초과'는 금액 바로 뒤에 그대로 붙임: '10만 원 이상'
    tail = f" {after.pop(0)}" if after and after[0] in ("이상", "이하", "미만", "초과") else ""
    value = f"{before} {m['amount']}{tail}".strip()
    return f"{value} ({', '.join(after)})" if after else value


def money_facts(facts: list[dict], sections: list[dict], today: date) -> list[dict]:
    """금액 항목(받는 돈·내는 돈 모두)을 핵심 정보에 추가합니다.

    - 금액을 항목별로 나눌 때도 그 금액의 조건('1인당 최대', '해당자만' 등)을 값에 함께 적음
    - 이미 같은 금액 정보가 있으면 추가하지 않음 (단, 조건이 서로 다르면 둘 다 유지)
    - 한 줄에 금액이 여러 개 묶인 정보('지원금 500,000원, 수강료 500,000원')는 금액별 항목으로 대신함
      (나눈 항목마다 조건을 붙였으므로 묶음 정보를 빼도 조건이 사라지지 않음)
    """
    out = list(facts)
    split_lines = set()  # 금액별로 나눈 줄
    for m in extract_money_items(sections, today):
        item = {"label": m["name"] or "금액", "value": _money_value(m), "evidence": m["evidence"], "needs_check": False}
        if len(MONEY_RE.findall(m["evidence"])) > 1:
            split_lines.add(_ws(m["evidence"]))
        out.append(item)
    out = [f for f in out if not (_ws(f["evidence"]) in split_lines and len(amounts_in(str(f["value"]))) > 1)]
    return dedupe_money_facts(out)


def money_kind_of(fact: dict, items: list[dict]) -> str | None:
    """핵심 정보가 받는 돈(receive)인지 내는 돈(pay)인지: 같은 근거 줄·같은 금액의 금액 항목에서 가져옴
    금액이 없거나 한 정보에 성격이 다른 금액이 섞여 있으면 None (임의로 판단하지 않음)"""
    amts = won_values(str(fact.get("value", "")))
    if not amts:
        return None
    kinds = set()
    for a in amts:
        same = [i for i in items if _ws(i["evidence"]) == _ws(fact.get("evidence"))
                and won_values(i["amount"]) == [a]]
        if len(same) > 1:  # 같은 줄에 같은 금액이 여러 번 → 이름이 맞는 것만
            named = [i for i in same if compact(i["name"]) and compact(i["name"]) in compact(
                f"{fact.get('label', '')}{fact.get('value', '')}")]
            same = named or same
        kinds |= {i["kind"] for i in same}
    if len(kinds) == 1:
        k = kinds.pop()
        return k if k in ("pay", "receive") else None
    return None


# ----- 합계를 만들지 않는 조건 (짧은 말은 단순 포함이 아니라 문맥 패턴으로 판단) -----
# 원문 어디에 있어도(제목·유의사항 등 다른 문장 포함) 합계를 만들지 않는 조건
_NO_SUM_TEXT = re.compile(
    r"선택\s*(?:납부|납입|사항|항목|과목)|선택하여|분할|분납|할부|할인|감면|면제|합계|총액|소계"
    r"|(?<![가-힣])총\s*(?:\d|납부|금액|비용|액)"            # '총 520,000원' ('총무·총회' 제외)
    r"|일부\s*(?:납부|금액|만)|잔액|잔금|중도금|계약금|선납|택일|(?<![가-힣])택\s*\d|\d\s*택"
    r"|(?:둘|셋|\d+\s*개)\s*중|중\s*(?:하나|택|선택)|하나만"  # '둘 중 하나만 납부' ('중위소득' 제외)
    r"|해당\s*자\s*만|해당\s*시|해당하는\s*경우|해당되는\s*경우|희망자|원하는\s*경우|필요\s*시|필요한\s*경우"
    r"|경우에\s*한(?:해|하여)|대상자\s*만")
# '앞으로 연체되면 생기는 돈'을 뜻하는 조건 표현 (화면 utils/display.js의 LATE_COND와 같은 말)
# - 이미 확정된 '연체금: 2,300원'은 해당 안 됨 (합산 가능)
# - '연체 시 …', '기한 경과 시 연체금 부과', '지나면 … 발생할 수 있습니다'는 해당 (확정된 납부액이 아님)
_LATE_COND = (r"연체\s*(?:시|하면|되면|될|할|된|중|이자|일수|기간)|(?:지나|넘기|넘|경과하|초과하)면"
              r"|(?:미납|체납|경과|초과)\s*시|(?:부과|발생)\s*(?:될|됩|할|합|되|돼)")
# 금액 줄에 있으면 확정된 '따로 내는 돈'이 아님: 최대·약·월별·연체 조건 등
_NO_SUM_LINE = re.compile(
    r"최대|최소|내외|가량|이상|미만|(?<![가-힣])약\s*\d"     # '약 50만 원' ('계약·예약' 제외)
    r"|매\s*월|월별|월정액|월\s*납|/\s*월|(?<![가-힣\d])월\s*\d[\d,.]*\s*(?:만\s*)?원|개월"  # 월별 금액 ('12월' 제외)
    r"|1인당|인당|회당|1\s*회|" + _LATE_COND + r"|가산|차감|공제|환급|또는|추가\s*(?:납부|금액|요금|비용)"
    r"|이하|초과|포함")  # '교재비 포함'처럼 다른 금액을 포함하면 따로 더할 수 없음
# 일반 금액 표기(500,000원 · 1,000,000 원 · 50만 원) 밖의 금액 표기
# - 5천원 · 1억 원처럼 천·억 단위를 쓴 금액
# - 125,000 · 1,000,000처럼 쉼표는 있지만 '원'이 없는 금액
#   (앞뒤로 숫자·쉼표가 붙어 있지 않은 숫자 덩어리 전체를 봄 → '1,000,000원'의 앞부분 '1,000'만 잘라 잡지 않음)
# → 금액 항목으로 읽히지 않으므로, 지원금 등을 놓쳤을 수 있어 합계를 만들지 않음
_OTHER_AMOUNT = re.compile(
    r"\d[\d,]*(?:\.\d+)?\s*(?:천|억)\s*원?"
    r"|(?<![\d,])\d{1,3}(?:,\d{3})+(?![\d,]|\s*(?:만\s*)?원)"
)
# 금액을 뜻하는 말 '바로 뒤'에 '원' 없는 숫자가 오면 금액일 수 있음 → 합계 없음
# (예: '지원금 125000', '지원금 50만', '교재비 30000', '참가비 1인 30000')
# - 사이에는 띄어쓰기·쌍점과 '1인 · 1회 · 2개월' 같은 짧은 수량 표현만 허용
#   → '계좌 110123456789', '입금 계좌 110…', '납부 계좌: 110-…', '문의 02-…'는 해당 안 됨
# - 숫자 바로 뒤에 - / : . 이 오면 날짜·시각(2026-12-18, 12/18, 18:00, 2026.12.18)으로 보고 제외
# - 2026년 · 3개월 · 2명처럼 날짜·개수 단위가 붙은 숫자, '500,000원'처럼 원이 붙은 금액도 제외
_BARE_AMOUNT = re.compile(
    r"(?:금액|비용|요금|수수료|료|비|금|지원|환급|보조|납부|지급)\s*[:：]?\s*"
    r"(?:\d+\s*(?:인|회|명|개월|개|건|매)\s*(?:당\s*)?)?"
    r"\d[\d,]*(?:\.\d+)?(?![\d,.\-/:])"
    r"(?!\s*(?:만\s*|천\s*|억\s*)?원|\s*(?:년|월|일|시|분|개|명|회|%|세|인|차|호|번))"
)


def payment_total(text: str, today: date) -> dict | None:
    """내야 할 금액의 합계. 모든 금액이 '각각 따로, 반드시 내야 하는 항목'임이 확실할 때만 계산합니다.

    합계를 만들지 않는 경우 (하나라도 해당하면 None → 화면에 합계를 보여 주지 않음)
    - 내는 돈이 2개 미만
    - 연도·기한이 불확실하거나 금액과 기한의 연결이 불분명한 납부 항목이 있음
      (불확실한 항목만 빼고 더하면 '일부 합계'가 되어 오해할 수 있으므로 합계 자체를 만들지 않음)
    - 원문(필요 서류 목록 제외, 제목·유의사항 등 다른 문장 포함)에 선택·분할·할인·감면·합계·해당자만·
      둘 중 하나 같은 조건이 있음
    - 그 납부 항목 이름이 들어간 다른 문장에 조건부 납부 표현이 있음 ('※ 수강료는 해당자만 납부')
    - 금액 줄에 최대·약·월별·연체 조건 등 확정되지 않은 금액을 뜻하는 말이 있음
      ('연체금: 2,300원'처럼 이미 확정된 연체금은 합산 가능, '연체 시 …'처럼 앞으로 생길 돈은 불가)
    - 그 항목 이름이 들어간 다른 줄에 조건이 있음 ('※ 연체금은 기한 경과 시 부과됩니다')
      단 '추가 연체금이 발생할 수 있습니다'처럼 '추가로 생길 돈'에 대한 안내는 확정된 금액의 조건이 아님
    - 받는 돈인지 내는 돈인지 정할 수 없는 금액(other)이 있음 → 그 금액만 빼고 더하지 않고 합계 자체를 만들지 않음
    - 항목 이름이 '납부 금액'·'납부금'·'총액'처럼 일반적이거나 서로 겹침 (같은 돈을 두 번 적었을 수 있음)
    - 금액을 숫자로 읽을 수 없음
    결과의 basis='items_sum': 원문에 적힌 '총 납부액'이 아니라 항목 금액을 더한 '안내된 항목 합계'
    """
    sections = split_sections(text)
    items = extract_money_items(sections, today)
    pays = [i for i in items if i["kind"] == "pay"]
    if len(pays) < 2:
        return None
    # 지원금·환급금(받는 돈)이 하나라도 있으면 합계를 만들지 않음 (최종 확정 규칙)
    # - 지원금이 납부 금액에서 빠지는지, 따로 받는지 원문만으로는 확실히 알 수 없기 때문
    # - 지원금을 임의로 빼서(차감) 계산하지도 않음 → 항목별 금액·기한만 보여 줌
    if any(i["kind"] == "receive" for i in items):
        return None
    # 성격을 정할 수 없는 금액이 있으면 합계 전체가 불확실 (그 금액만 빼고 더하면 '일부 합계'가 됨)
    if any(i["kind"] != "pay" for i in items):
        return None
    # 필요 서류 목록의 '(선택 사항)' 같은 말은 납부 조건이 아니므로 빼고 검사
    skip = _doc_lines(sections)
    body_lines = [ln for ln in text.splitlines() if ln.strip() and ln.strip() not in skip]
    if any(_NO_SUM_TEXT.search(ln) for ln in body_lines):
        return None
    # 5천원 · 1억 원 · 125,000 · '지원금 125000'처럼 일반 표기 밖의 금액이 있으면
    # 금액 항목으로 읽지 못한 돈(지원금 등)이 있을 수 있으므로 합계를 만들지 않음
    if any(_OTHER_AMOUNT.search(ln) or _BARE_AMOUNT.search(ln) for ln in body_lines):
        return None
    # 금액과 기한 연결은 할 일 만들기(derive_tasks)와 같은 규칙·같은 함수로 확인
    dated = extract_dates(sections, today)
    due_list = sorted((d for d in dated if d.get("role") == "deadline" and d.get("date")),
                      key=lambda d: (bool(d.get("needs_check")), d["date"]))
    link_payments(pays, due_list, _due_ctx, _is_pay_due, sections, items)
    names, parts, total = [], [], 0
    for p in pays:
        d = p["due"]
        if p["unclear"] or d is None or not deadline_confirmed(d):  # 기한·연도가 불확실
            return None
        if _NO_SUM_LINE.search(p["evidence"]) or p.get("cond_before") or p.get("cond_after"):
            return None
        # '납부금'·'총액'처럼 일반적이거나 묶은 이름, '정산보험료'처럼 관계가 검증되지 않은 이름은 더하지 않음
        if not summable_pay_name(p["name"]):
            return None
        core = compact(_name_core(p["name"]))
        if any(core in n or n in core for n in names):
            return None
        # 유의사항 등 다른 줄에 이 금액의 조건이 적혀 있으면 확정된 금액이 아님
        if _cond_elsewhere(core, p["evidence"], body_lines):
            return None
        names.append(core)
        won = parse_won(p["amount"])
        if won is None:
            return None
        total += won
        parts.append({"name": p["name"], "amount": p["amount"], "due_date": d["date"]})
    # basis: 원문의 '총 납부액'이 아니라 안내된 항목 금액을 더한 값 (화면·챗봇은 '안내된 항목 합계'로 표시)
    return {"amount": f"{total:,}원", "items": parts, "basis": "items_sum"}


def _cond_elsewhere(core: str, evidence: str, body_lines: list[str]) -> bool:
    """그 항목 이름이 들어간 '다른 줄'(유의사항 포함)에 그 금액의 조건이 적혀 있는지

    줄을 구절(쉼표 등)로 나눠 구절마다 확인합니다.
    - 구절에서 '추가 연체금'처럼 앞으로 더 생길 돈을 가리키는 표현만 지운 뒤에도 항목 이름이 남아 있으면
      그 구절은 '기존 금액'을 가리킴 → 그 구절에 조건(경과 시·부과·연체 시 등)이 있으면 True
      예) '※ 연체금은 기한 경과 시 부과됩니다' → True
          '연체금은 기한 경과 시 부과되며 추가 연체금이 발생할 수 있습니다' → True (기존 연체금의 조건이 함께 있음)
    - 항목 이름이 '추가 ○○'로만 나오는 구절은 앞으로 생길 돈에 대한 안내라 이 금액의 조건으로 보지 않음
      예) '납부 기한이 지나면 추가 연체금이 발생할 수 있습니다' → 확정된 연체금 2,300원의 조건이 아님
    """
    if not core:
        return False
    own = _ws(evidence)
    for ln in body_lines:
        if _ws(ln) == own:
            continue
        for clause in _CLAUSE_SEP.split(ln):
            c = compact(clause)
            if core not in c:
                continue
            if core not in c.replace(f"추가{core}", ""):
                continue  # '추가 ○○'로만 나옴 → 앞으로 생길 돈에 대한 안내
            if _NO_SUM_LINE.search(clause):
                return True
    return False


# ----- 저장된 합계를 보여 줘도 되는지 (챗봇용, 화면 utils/display.js의 shownTotal과 같은 기준) -----
# 금액 표기 (500,000원 / 50만 원 / 5천원 / 1억 원 / 1.5만원 / 단위 없이 '125,000')
_SHOW_AMOUNT = re.compile(r"\d[\d,]*(?:\.\d+)?\s*(?:천|만|억)?\s*원|\d[\d,]*(?:\.\d+)?\s*(?:천|만|억)(?![가-힣])"
                          r"|\d{1,3}(?:,\d{3})+")
# 금액을 나타내는 항목 이름 (값에 단위가 없어도 금액 정보로 봄)
_SHOW_MONEY_LABEL = re.compile(r"금액|금$|액$|요금|보험료|수수료|수강료|지원금|환급금|비용|납부|부담금|등록금|회비|이용료")
# 이 말로 끝나는 이름은 금액 정보가 아님 ('납부 기한', '납부 방법', '문의처' 등) — 화면 NOT_MONEY_LABEL과 같은 말
# 단, 값에 금액이 적혀 있거나 금액 분류(money)가 있으면 이름과 관계없이 금액 정보로 봄 (무조건 제외하지 않음)
_SHOW_NOT_MONEY_LABEL = re.compile(r"(?:기한|기간|마감|일|일자|날짜|방법|장소|계좌|은행|문의|대상|절차|안내|번호|처)$")
# 따로 확정된 납부가 아닐 수 있는 조건 (화면과 같은 말 목록)
# '연체'는 '연체 시·경과 시 부과' 같은 조건 표현일 때만 (확정된 '연체금 2,300원'은 조건이 아님)
_SHOW_CONDITIONAL = re.compile(
    r"1인당|인당|최대|최소|(?<![가-힣])약\s*\d|매\s*월|월별|월정액|(?<![가-힣\d])월\s*\d"
    r"|회당|1\s*회|해당|선택|희망자|별도|이상|이하|미만|초과|포함|내외|가량"
    r"|분할|분납|할부|할인|감면|면제|또는|중\s*하나|" + _LATE_COND + r"|가산|차감|공제|환급")


def _show_key(s) -> str:
    """비교용: 공백 제거 ('50만 원' → '50만원')"""
    return re.sub(r"\s+", "", str(s or ""))


def safe_payment_total(analysis) -> dict | None:
    """저장된 납부 합계를 보여 줘도 되는지 확인하고, 안전할 때만 그 합계를 그대로 돌려줍니다. (아니면 None)

    화면(shownTotal)과 같은 순서로 확인 — 하나라도 걸리면 합계를 숨김
    1) 지원금·환급금(받는 돈)이 하나라도 있으면 숨김 (지원금을 빼서 계산하지도 않음)
    2) 금액 정보가 하나도 없으면 숨김
    3) 납부(pay)로 분류되지 않은 금액 정보가 있으면 숨김 (분류가 없는 예전 데이터 포함)
    4) 조건부 금액(1인당·최대·선택·포함 등)이 있으면 숨김
    5) 합계 항목이 비정상(2개 미만·이름이나 금액 없음)이거나 납부 정보 수와 다르면 숨김
    6) 항목마다 '같은 이름 + 금액이 하나뿐이고 같은 금액'인 납부 정보가 딱 하나여야 함 (1:1)
    7) 저장된 합계가 항목 금액을 더한 값과 정확히 같아야 함 (다르거나 읽을 수 없으면 숨김)
    ※ 7)은 '검증'만 하고, 다르다고 새 합계를 만들어 보여 주지 않음
    """
    if not isinstance(analysis, dict):
        return None
    total = analysis.get("payment_total")
    if not isinstance(total, dict) or not isinstance(total.get("amount"), str) or not total["amount"].strip():
        return None
    facts = [f for f in (analysis.get("key_facts") if isinstance(analysis.get("key_facts"), list) else [])
             if isinstance(f, dict)]
    if any(f.get("money") == "receive" for f in facts):  # 1)
        return None
    # 금액 정보: 금액 분류가 있거나, 값에 금액이 있거나, 이름이 금액 항목인 것
    # ('납부 기한'·'납부 방법'처럼 금액이 아닌 이름은 값에 금액이 없을 때만 제외)
    money = [f for f in facts if f.get("money") or _SHOW_AMOUNT.search(str(f.get("value") or ""))
             or (_SHOW_MONEY_LABEL.search(str(f.get("label") or ""))
                 and not _SHOW_NOT_MONEY_LABEL.search(_show_key(f.get("label"))))]
    if not money:  # 2)
        return None
    if any(f.get("money") != "pay" for f in money):  # 3)
        return None
    if any(_SHOW_CONDITIONAL.search(f"{f.get('label') or ''} {f.get('value') or ''}") for f in money):  # 4)
        return None
    items = total.get("items")
    if not isinstance(items, list) or len(items) < 2 or len(items) != len(money):  # 5)
        return None
    if any(not isinstance(i, dict) or not _show_key(i.get("name")) or not isinstance(i.get("amount"), str)
           or not _show_key(i["amount"]) for i in items):
        return None
    used: set[int] = set()
    for it in items:  # 6)
        hits = []
        for k, f in enumerate(money):
            amts = [_show_key(a) for a in _SHOW_AMOUNT.findall(str(f.get("value") or ""))]
            if (k not in used and _show_key(f.get("label")) == _show_key(it["name"])
                    and len(amts) == 1 and amts[0] == _show_key(it["amount"])):
                hits.append(k)
        if len(hits) != 1:
            return None
        used.add(hits[0])
    values = [parse_won(i["amount"]) for i in items]  # 7)
    stored = parse_won(total["amount"])
    if stored is None or any(v is None for v in values) or sum(values) != stored:
        return None
    return total


def display_title(text: str, sections: list[dict]) -> str:
    """서류함에 보여 줄 원문 제목. 원문에서 찾은 제목이 제목답지 않으면 빈 문자열(→ 문서 종류 사용)
    원문에 없는 제목은 만들지 않음"""
    t = doc_title(text, sections).strip()
    if not t or len(t) > 60 or _ws(t) not in _ws(text):
        return ""
    # 날짜·금액·목록 기호로 된 줄은 제목이 아님
    if FULL.search(t) or MD.search(t) or MONEY_RE.search(t) or re.match(r"^\s*[-•·*▪◦]", t):
        return ""
    return t


def task_category(title: str) -> str:
    """할 일 단계: 'prepare'(서류 준비) / 'apply'(신청) / 'payment'(납부) / 'result'(결과 확인) / 'other'(기타)"""
    t = _STATUS_NOTES.sub(" ", title or "")
    if ("결과" in t or "발표" in t) and "확인" in t:
        return "result"
    if is_payment_title(title):
        return "payment"
    if "준비" in t or "제출 여부" in t or (("발급" in t or "첨부" in t) and any(w in t for w in _DOC_NOUNS)):
        return "prepare"
    if any(w in t for w in ("신청", "접수", "제출")):
        return "apply"
    return "other"


def analyze_structure(text: str, today: date) -> dict:
    """원문 구조를 한 번에 분석합니다. (OpenAI 결과 검증에도 같은 결과를 씀)"""
    sections = split_sections(text)
    title = doc_title(text, sections)
    required, excluded = extract_required_documents(sections)
    return {
        "sections": sections,
        "title": title,
        "doc_type": classify_doc_type(title, text, sections),
        "issuer": find_issuer(text),
        "deadlines": extract_dates(sections, today),
        "key_facts": money_facts(extract_key_facts(sections), sections, today),
        "required_documents": required,
        "excluded_documents": excluded,
        "cautions": caution_texts(sections),
        "procedure": method_steps(sections),
    }
