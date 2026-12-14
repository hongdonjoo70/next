"""문서 분석: OpenAI(SystemRole + JSON 출력) 우선, 실패/키 없음이면 규칙 기반 폴백.

날짜 계산(D-day)과 원문 근거 검증은 LLM이 아니라 코드로 처리한다.
"""
import json
import os
import re
import urllib.request
from datetime import date, datetime, timedelta, timezone

from . import document_rules as rules
from . import safe_log

# 한국 시간(KST, UTC+9). 한국은 서머타임이 없어 고정 시차를 씀 (추가 패키지 불필요)
KST = timezone(timedelta(hours=9))


def now_kst() -> datetime:
    """지금 한국 시각"""
    return datetime.now(KST)


def today_kst() -> date:
    """오늘 한국 날짜 (컴퓨터 시간대 설정과 관계없이 한국 기준)"""
    return now_kst().date()

SYSTEM_PROMPT = """너는 '생활 서류 안내 도우미'다.
사용자가 올린 서류 원문만 근거로 분석한다.
규칙:
1. 법률·세무 자문이 아니다. 원문에 없는 기관·연락처·방법·URL·서류는 절대 만들지 않는다. 없으면 비워 둔다.
2. 날짜는 반드시 YYYY-MM-DD 형식으로 쓴다. 원문에 연도가 없으면 needs_check를 true로 한다.
3. 날짜마다 role을 정한다: start(시작일), deadline(마감·기한), announce(결과 발표일), event(행사·일정), other(모름).
   발표일을 신청 마감으로 쓰지 않는다. '오후 6시까지' 같은 시각은 time에 HH:MM으로 쓴다.
4. 한 문장에 여러 날짜가 있으면, 각 날짜가 어떤 행동(신청, 납부 등)의 날짜인지 따로 구분한다.
5. '제출할 필요 없음', '생략 가능' 서류는 required_documents에 넣지 않는다. '해당 시 제출'은 requirement를 optional로 한다.
   제출 조건이 서로 어긋나거나(예: 서류 목록에는 있는데 유의사항에서 '제출 불필요') 조건이 불분명하면
   requirement를 check(제출 여부 확인 필요)로 하고, 어긋나는 원문 문장을 note에 쓴다.
6. procedure에는 원문에 적힌 절차만 쓴다. 원문에 절차가 없으면 빈 배열로 둔다.
7. 금액·대상 등 핵심 정보는 key_facts에 원문 그대로 쓴다. 불확실하면 needs_check를 true로 한다.
8. 모든 항목에는 '원문에서 그대로 복사한' 짧은 문장을 evidence로 붙인다.
9. 아래 JSON 스키마만 출력한다. 다른 텍스트는 쓰지 않는다.
{
  "doc_type": "문서 종류(예: 고지서·납부 안내, 지원사업 신청 안내, 계약서, 안내문)",
  "issuer": "발신 기관(원문에 없으면 빈 문자열)",
  "summary": "3문장 이내 쉬운 말 요약",
  "deadlines": [{"label": "무엇의 날짜인지", "date": "YYYY-MM-DD", "time": "HH:MM 또는 null",
                 "role": "start|deadline|announce|event|other", "needs_check": false, "evidence": "원문 문장"}],
  "key_facts": [{"label": "항목(예: 지원 대상, 지원 금액, 납부 금액)", "value": "원문 값",
                 "needs_check": false, "evidence": "원문 문장"}],
  "required_documents": [{"name": "서류명", "requirement": "required|optional|check",
                          "note": "check일 때 어긋나는 원문 문장, 아니면 빈 문자열", "evidence": "원문 문장"}],
  "tasks": [{"title": "해야 할 일", "due_date": "YYYY-MM-DD 또는 null", "evidence": "원문 문장"}],
  "procedure": ["원문에 적힌 절차 1단계", "2단계"],
  "cautions": ["원문에 적힌 주의할 점"]
}"""

MAX_CHARS = 12000


# ---------- 날짜 유틸 (코드로 계산) ----------
_FULL = re.compile(r"(\d{4})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*일?")
_MD = re.compile(r"(?<!\d)(\d{1,2})\s*월\s*(\d{1,2})\s*일")
_SLASH = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])")


def find_dates(line: str, today: date) -> list[date]:
    found = []
    for m in _FULL.finditer(line):
        try:
            found.append(date(int(m[1]), int(m[2]), int(m[3])))
        except ValueError:
            pass
    rest = _FULL.sub(" ", line)
    for m in list(_MD.finditer(rest)) + list(_SLASH.finditer(rest)):
        try:
            d = date(today.year, int(m[1]), int(m[2]))
        except ValueError:
            continue
        if d < today - timedelta(days=180):
            d = d.replace(year=d.year + 1)
        found.append(d)
    return found


def days_left(iso: str | None, today: date | None = None) -> int | None:
    if not iso:
        return None
    try:
        return (date.fromisoformat(iso) - (today or today_kst())).days
    except ValueError:
        return None


def due_status(iso: str | None, time: str | None = None, needs_check: bool = False,
               now: datetime | None = None) -> str:
    """기한 표시 상태를 한국 시간 기준으로 정합니다.

    순서가 중요합니다: '확인 필요'가 D-Day·기한 초과 판단보다 먼저입니다.
    - 'check'  : 날짜를 확정할 수 없음 (연도 추정, 기한 연결 불분명 등) → D-Day 표시 안 함
    - 'none'   : 기한 없음
    - 'overdue': 기한 초과 (마감 당일이라도 원문에 적힌 시각이 지났으면 초과)
    - 'today'  : 오늘까지
    - 'soon'   : D-3 ~ D-1 (주의)
    - 'normal' : D-4 이상
    """
    if needs_check:
        return "check"
    if not iso:
        return "none"
    try:
        due = date.fromisoformat(str(iso))
    except ValueError:
        return "check"  # 날짜 형식이 이상하면 확정할 수 없음
    now = (now or now_kst()).astimezone(KST)
    days = (due - now.date()).days
    if days < 0:
        return "overdue"
    if days == 0:
        m = _TIME.match(time or "") if isinstance(time, str) else None
        if m and (now.hour, now.minute) > (int(m[1]), int(m[2])):
            return "overdue"  # 오늘 18:00까지인데 지금 18:01
        return "today"
    return "soon" if days <= 3 else "normal"


def _valid_iso(value) -> str | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError:
        return None


def _ws(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def _verified(evidence: str, text: str) -> bool:
    return bool(evidence) and _ws(evidence) in _ws(text)


def _find_line(text: str, needle: str) -> str:
    """원문에서 needle(공백 무시)을 포함하는 첫 줄을 돌려준다. 없으면 빈 문자열."""
    n = _ws(needle)
    if not n:
        return ""
    for ln in text.splitlines():
        if n in _ws(ln):
            return ln.strip()
    return ""


def _supported_date(date_iso: str | None, evidence: str, today: date) -> str | None:
    """근거 문장에 실제로 적힌 날짜일 때만 날짜를 인정한다.
    'N일 이내' 같은 상대 기간이나 근거 없는 날짜(AI가 오늘 날짜로 채운 경우 등)는 None."""
    if not date_iso:
        return None
    written = {d.isoformat() for d in find_dates(evidence or "", today)}
    return date_iso if date_iso in written else None


# ---------- 규칙 기반 폴백 ----------
# 실제 분석 규칙은 document_rules.py에 있습니다. (항목 나누기, 날짜 역할, 서류 구분, 할 일 만들기)
_DOC_HEADER = re.compile(r"(구비\s*서류|제출\s*서류|준비물|첨부\s*서류|필요\s*서류)\s*[:：]?\s*(.*)")


def rule_summary(text: str) -> str:
    """원문 앞쪽 세 줄을 이어 붙인 요약 (원문 그대로라 지어낸 내용이 없음)"""
    lines = [ln.strip() for ln in text.splitlines()]
    body = [ln for ln in lines if ln and not _DOC_HEADER.search(ln)]
    return " ".join(body[:3])[:200]


# 요약 속 '기관 이름'으로 볼 끝말 ('신청'의 '청'처럼 흔한 글자는 넣지 않음)
_ORG = re.compile(r"[가-힣]{2,}(?:공단|공사|시청|구청|군청|도청|센터|은행|위원회|협회|재단|사무소|세무서|보험공단)")
# 요약 속 조건 숫자: 나이·퍼센트·개월·인원 등 ('만 19세', '150%', '6개월')
_COND_NUM = re.compile(r"\d[\d,.]*\s*(?:세|%|퍼센트|개월|년|명|회|일)")


def verify_summary(summary: str, text: str, today: date) -> tuple[str, int]:
    """요약 문장마다 날짜·금액·기관·조건 숫자가 원문에 있는지 확인하고, 없는 문장은 뺍니다.
    돌려주는 값: (검증된 요약, 뺀 문장 수)"""
    if not summary.strip():
        return "", 0
    text_dates = {d.isoformat() for ln in text.splitlines() for d in find_dates(ln, today)}
    kept, dropped = [], 0
    for sent in re.split(r"(?<=[.!?。])\s+|\n+", summary.strip()):
        if not sent.strip():
            continue
        bad = (
            any(d.isoformat() not in text_dates for d in find_dates(sent, today))      # 원문에 없는 날짜
            or any(not _in_text(m, text) for m in _MONEY.findall(sent))               # 원문에 없는 금액
            or any(not _in_text(m, text) for m in _ORG.findall(sent))                 # 원문에 없는 기관
            or any(not _in_text(m, text) for m in _COND_NUM.findall(sent))            # 원문에 없는 조건 숫자
        )
        if bad:
            dropped += 1
        else:
            kept.append(sent.strip())
    return " ".join(kept), dropped


def rule_based(text: str, today: date) -> dict:
    """OpenAI 없이 원문 규칙만으로 분석합니다. 결과 형식은 OpenAI 응답과 같습니다."""
    st = rules.analyze_structure(text, today)
    summary = rule_summary(text)
    tasks = rules.derive_tasks(st["doc_type"], text, st["deadlines"], st["required_documents"],
                               st["key_facts"], today)
    return {
        "doc_type": st["doc_type"],
        "issuer": st["issuer"],
        "summary": summary,
        "deadlines": st["deadlines"],
        "key_facts": st["key_facts"],
        "required_documents": st["required_documents"],
        "excluded_documents": st["excluded_documents"],
        "tasks": tasks,
        "procedure": st["procedure"],
        # '규칙 기반 분석' 안내는 주의사항이 아니라 화면 위쪽 안내(warning)로 한 번만 보여 줌
        "cautions": st["cautions"],
    }


# ---------- LLM 호출 ----------
def _call_openai(text: str, today: date) -> dict:
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        raise RuntimeError("OPENAI_API_KEY가 설정되지 않았습니다")
    base = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    body = {
        "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"오늘 날짜: {today.isoformat()}\n\n[서류 원문]\n{text[:MAX_CHARS]}"},
        ],
    }
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.load(resp)
    return json.loads(data["choices"][0]["message"]["content"])


# ---------- 정규화 + 후처리 ----------
def _as_list(v):
    return v if isinstance(v, list) else []


DISCLAIMER = "법률·세무 자문이 아닌 참고용 정리입니다. 중요한 날짜·금액은 원문과 발신 기관에 확인하세요."
RULE_NOTE = "규칙 기반 분석 결과입니다. 원문과 반드시 대조하세요."
# 원문에 없어도 유의사항에 넣을 수 있는 '프로그램 안내 문구' (그 밖의 유의사항은 원문에 있어야 함)
_SYSTEM_NOTES = {RULE_NOTE, DISCLAIMER}
_TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_MONEY = re.compile(r"\d[\d,]*\s*(?:만\s*)?원")


def _in_text(fragment: str, text: str) -> bool:
    """공백·괄호를 무시하고 원문에 들어 있는지"""
    f = rules.compact(fragment)
    return bool(f) and f in rules.compact(text)


def _date_info(iso: str | None, evidence: str, today: date) -> dict | None:
    """근거 문장 속에서 그 날짜를 찾아 '연도를 추정했는지' 등을 돌려줍니다. 없으면 None."""
    if not iso:
        return None
    for s in rules.date_spans(evidence or "", today):
        if s["date"].isoformat() == iso:
            return s
    return None


def _norm_deadline(d: dict, text: str, today: date, text_dates: list[dict]) -> dict:
    """날짜 하나를 검증합니다. 역할·시각·확인 필요 여부를 코드가 다시 판단합니다.
    text_dates: 원문 전체를 규칙으로 분석한 날짜 목록 (항목 제목까지 반영된 역할)"""
    ev = str(d.get("evidence", ""))
    label = str(d.get("label", ""))[:100]
    iso = _supported_date(_valid_iso(d.get("date")), ev, today)
    span = _date_info(iso, ev, today)

    mismatch = False  # AI 값이 원문과 다르면 True → 확인 필요

    # 역할: 원문 분석 결과에서 '같은 날짜 + 같은 근거 줄'을 찾아 그 역할을 기준으로 삼음
    def same_line(x):
        a, b = _ws(x["evidence"]), _ws(ev)
        return bool(a and b) and (a in b or b in a)

    same = [x for x in text_dates if x["date"] == iso and same_line(x)] if iso else []
    if len(same) > 1:  # 한 줄에 같은 날짜가 여러 번 → 라벨이 비슷한 것을 고름
        same = [x for x in same if rules.compact(x["label"]) in rules.compact(label)
                or rules.compact(label) in rules.compact(x["label"])] or same[:1]
    rule_role = same[0]["role"] if same else None
    ai_role = d.get("role") if d.get("role") in rules.ROLES else None
    if ai_role and rule_role and rule_role != "other" and ai_role != rule_role:
        mismatch = True  # 예: AI는 '마감'이라 했지만 원문은 '발표' → 원문 쪽 역할을 쓰고 확인 필요
    role = (rule_role if rule_role and rule_role != "other" else None) or ai_role or rules.infer_role(f"{label} {ev}")
    context = str(d.get("context") or (same[0]["context"] if same else ev))

    # 시각: 원문 날짜 바로 뒤에 적힌 시각과 비교 (원문에 시각이 있으면 원문 값 사용)
    t = d.get("time")
    ai_time = t if isinstance(t, str) and _TIME.match(t) else None
    text_time = span["time"] if span else None
    if ai_time and ai_time != text_time:
        mismatch = True  # 원문에 없는 시각이거나 다른 시각
    time = text_time
    verified = _verified(ev, text)
    inferred = bool(span and span["inferred"])
    return {
        "label": label,
        "date": iso,
        # 연도 출처: 'written'(원문에 적힘) / 'inherited'(같은 줄 앞 날짜에서 이어받음) / 'guessed'(추정)
        # 추정한 연도는 화면에 확정된 연도로 보여 주지 않음
        "year_source": span.get("year_src") if span else None,
        "year_inferred": inferred,
        "time": time,
        "role": role,
        "evidence": ev,
        "context": context,
        "verified": verified,
        # 연도 추정 · 역할 모름 · 근거 불일치 · AI가 불확실하다고 한 날짜는 사용자 확인 필요
        "needs_check": bool(d.get("needs_check")) or inferred or role == "other" or not verified or mismatch,
        "mismatch": mismatch,
    }


def _norm_fact(f: dict, text: str) -> dict | None:
    """핵심 정보(대상·금액 등) 검증: 근거가 원문에 없으면 버리고, 금액 숫자가 근거에 없으면 확인 필요"""
    if not isinstance(f, dict) or not f.get("value"):
        return None
    label, value = str(f.get("label", ""))[:50], str(f["value"])[:200]
    ev = str(f.get("evidence", ""))
    if not _verified(ev, text):
        ev = _find_line(text, value)  # 값이 그대로 들어 있는 원문 줄로 교체
        if not ev:
            return None  # 원문 근거가 없는 정보는 보여 주지 않음
    numbers_ok = all(rules.compact(n) in rules.compact(ev) for n in rules.amount_numbers(value))
    uncertain = any(w in value for w in rules._UNCERTAIN)
    return {"label": label, "value": value, "evidence": ev,
            "needs_check": bool(f.get("needs_check")) or not numbers_ok or uncertain}


def _norm_doc(d, text: str) -> dict | None:
    """필요 서류 검증: 서류 이름이 원문에 없으면 버림 (AI가 지어낸 서류 제거)"""
    if isinstance(d, str):
        d = {"name": d, "evidence": ""}
    if not isinstance(d, dict) or not d.get("name"):
        return None
    name = str(d["name"])[:100]
    if not _in_text(name, text):
        return None
    ev = str(d.get("evidence", ""))
    ok = _verified(ev, text)
    if not ok:  # AI가 근거 문장을 요약해 적은 경우: 서류명이 들어 있는 원문 줄로 교체
        line = _find_line(text, name)
        if line:
            ev, ok = line, True
    req = d.get("requirement") if d.get("requirement") in ("required", "optional", "check", "not_required") else "required"
    note = str(d.get("note") or "")
    if req == "required" and rules.requirement_of(ev) != "required":
        req = rules.requirement_of(ev)  # 근거 줄에 '선택 제출/제출 불필요'가 적혀 있으면 그대로 따름
    return {"name": name, "evidence": ev, "verified": ok, "requirement": req,
            "needs_check": req == "check" or bool(d.get("needs_check")), "note": note}


def _same_payment(ai: dict, rule: dict) -> bool:
    """AI 납부 할 일과 원문 기준 납부 할 일이 '같은 납부'인지 판단합니다.

    금액이 같아도 항목명(수강료·수수료 등)이나 기한이 다르면 다른 납부입니다.
    - 금액이 둘 다 있는데 정확히 같은 금액이 없으면 → 다름 (AI 400,000원 ≠ 원문 500,000원)
    - 항목명이 둘 다 있는데 겹치지 않으면 → 다름
    - 기한이 둘 다 있는데 다르면 → 다름
    - 위에 걸리지 않고, 금액·항목명·기한 중 하나라도 일치하면 → 같음
    """
    # 금액은 실제 값으로 비교 ('50만 원' = '500,000원')
    a_amt, r_amt = set(map(str, rules.won_values(ai["title"]))), set(map(str, rules.won_values(rule["title"])))
    a_noun = {w for w in rules._PAY_NOUNS if w in ai["title"]}
    r_noun = {w for w in rules._PAY_NOUNS if w in rule["title"]}
    a_due, r_due = ai.get("due_date"), rule.get("due_date")
    if a_amt and r_amt and not (a_amt & r_amt):
        return False
    if a_noun and r_noun and not (a_noun & r_noun):
        return False
    if a_due and r_due and a_due != r_due:
        return False
    return bool(a_amt & r_amt) or bool(a_noun & r_noun) or bool(a_due and a_due == r_due)


def _merge_payment_tasks(tasks: list[dict], rule_pay: list[dict], checks: list[str]) -> list[dict]:
    """AI 할 일에 원문 기준 납부 할 일을 합칩니다.

    - 체크리스트의 납부 할 일은 '원문 기준' 할 일만 사용 (금액·기한이 원문으로 확인된 것)
    - AI의 납부 할 일은 원문 납부 할 일과 대조만 하고 체크리스트에는 넣지 않음 (중복 방지)
      · 원문과 같은 납부 → 원문 쪽이 이미 있으므로 조용히 생략
      · 원문에서 확인되지 않는 납부 → checks에만 안내 (예: AI는 400,000원, 원문은 500,000원)
    - AI의 신청·서류 준비·결과 확인 할 일은 그대로 유지
    """
    out = [t for t in tasks if t["kind"] != "payment"]
    for a in (t for t in tasks if t["kind"] == "payment"):
        if not any(_same_payment(a, r) for r in rule_pay):
            checks.append(f"원문에서 금액·기한을 확인할 수 없어 체크리스트에 넣지 않은 납부 할 일: {a['title']}")
    return out + rule_pay


def normalize(raw: dict, text: str, today: date | None = None, from_ai: bool = False) -> dict:
    """AI 또는 규칙 분석 결과를 원문과 대조해 정리합니다.

    - 원문에 없는 서류·기관·핵심 정보·유의사항은 버림
    - 날짜는 근거 문장에 실제로 적힌 것만 인정하고, 역할(시작/마감/발표)과 확인 필요 여부를 표시
    - 확인 필요 날짜(연도 추정 등)는 할 일 기한으로 쓰지 않음
    - 처리 절차는 원문 절차 → 원문으로 확인되는 AI 절차 → 할 일 순서 정리 순으로 쓰고 출처를 표시
    """
    today = today or today_kst()
    checks = [str(c) for c in _as_list(raw.get("checks")) if c]

    sections = rules.split_sections(text)
    text_dates = rules.extract_dates(sections, today)  # 원문 기준 날짜·역할 (AI 결과 대조용)
    deadlines = [_norm_deadline(d, text, today, text_dates)
                 for d in _as_list(raw.get("deadlines")) if isinstance(d, dict)]
    # 납부 금액과 연결된 기한에 그 금액의 원문 줄을 기록 (applies_to)
    # → 공통 '납부 기한'처럼 근거 문장이 달라도 할 일 기한·마감 시각을 정확히 연결 (원문으로 확인된 연결만)
    rules.attach_payment_links(text, deadlines, today)
    # 할 일 기한으로 쓸 수 있는 날짜 = 확인이 필요 없는 날짜
    confirmed = {d["date"] for d in deadlines if d["date"] and not d["needs_check"]}
    unsure = {d["date"] for d in deadlines if d["date"] and d["needs_check"]}

    key_facts = [f for f in (_norm_fact(f, text) for f in _as_list(raw.get("key_facts"))) if f]
    # 같은 금액 정보가 AI와 원문 분석에서 두 번 들어온 경우 하나로 (조건이 더 많은 쪽 유지)
    key_facts = rules.dedupe_money_facts(key_facts)
    # 금액마다 받는 돈(receive)·내는 돈(pay) 표시 (원문 금액 항목 기준, 모르면 None)
    money_items = rules.extract_money_items(sections, today)
    for f in key_facts:
        f["money"] = rules.money_kind_of(f, money_items)
        # 금액은 있는데 받는 돈인지 내는 돈인지 원문 근거로 정할 수 없으면 확인 필요
        # (지원금으로 단정하지 않고, 금액 자체는 그대로 보여 줌)
        if f["money"] is None and rules.won_values(str(f.get("value", ""))):
            f["needs_check"] = True

    docs, excluded = [], []
    for d in _as_list(raw.get("required_documents")):
        nd = _norm_doc(d, text)
        if nd is None:
            if isinstance(d, (dict, str)) and (d.get("name") if isinstance(d, dict) else d):
                checks.append(f"원문에서 찾을 수 없는 서류를 제외했습니다: {(d.get('name') if isinstance(d, dict) else d)}")
            continue
        (excluded if nd["requirement"] == "not_required" else docs).append(nd)
    for d in _as_list(raw.get("excluded_documents")):
        nd = _norm_doc(d, text)
        if nd and not any(rules._same_doc(nd["name"], x["name"]) for x in excluded):
            excluded.append({**nd, "requirement": "not_required"})
    for d in docs:
        if d["requirement"] == "check":
            checks.append(f"제출 여부 확인 필요: {d['name']} ({d['note'] or d['evidence']})")

    # ----- 할 일 -----
    def task_due(v: str | None, ev: str) -> str | None:
        if not v:
            return None
        if v in confirmed or v in unsure:
            # 원문 기한과 같은 날짜: '같은 날짜 + 같은 근거 문장'으로 정확히 연결된 기한의 검증 상태로 판단
            # → 같은 날짜에 확정된 신청 기한과 불확실한 납부 기한이 함께 있어도 서로 영향을 주지 않음
            # → 정확한 연결이 없는데 같은 날짜에 불확실한 기한이 있으면 확정하지 않음 (서류함·상세와 같은 기준)
            return None if rules.task_due_unsure({"due_date": v, "evidence": ev}, deadlines) else v
        span = _date_info(_supported_date(v, ev, today), ev, today)
        return v if span and not span["inferred"] else None

    def mark_unsure(title: str) -> str:
        """기한을 확정하지 못한 할 일 → '기한 없음'과 구분되도록 제목에 '기한 확인 필요' 표시"""
        return title if "기한 확인 필요" in title else f"{title} (기한 확인 필요)"

    tasks = []
    for t in _as_list(raw.get("tasks")):
        if isinstance(t, str):
            t = {"title": t}
        if not isinstance(t, dict) or not t.get("title"):
            continue
        title, ev = str(t["title"])[:120], str(t.get("evidence", ""))
        # 원문 근거가 없는 할 일은 체크리스트에 넣지 않음
        if not _verified(ev, text):
            checks.append(f"원문 근거가 없는 할 일을 제외했습니다: {title}")
            continue
        given = _valid_iso(t.get("due_date"))
        due = task_due(given, ev)
        # 제출하지 않아도 되는 서류를 준비하라는 할 일은 버림
        if "확인" not in title and any(rules.compact(x["name"]) in rules.compact(title) for x in excluded):
            continue
        # 제출 여부가 어긋나는 서류는 '확인' 할 일로 바꾸고 기한을 붙이지 않음
        chk = next((d for d in docs if d["requirement"] == "check" and _in_text(d["name"], title)), None)
        if chk and "확인" not in title:
            title, due = f"(확인 필요) 제출 여부 확인: {chk['name']}", None
        elif given and due is None and (given in confirmed or given in unsure):
            # 원문 기한 날짜였지만 불확실하거나 연결이 불분명해 확정하지 못함 → '기한 확인 필요'
            title = mark_unsure(title)
        # 제목 속 금액이 원문에 없으면 표시
        if any(not _in_text(m, text) for m in _MONEY.findall(title)):
            title += " (금액 확인 필요)"
        # source·kind는 입력값을 믿지 않고 코드가 정함
        # - source: analyze()가 AI 결과라고 알려 주면 'ai', 아니면 규칙 분석이 만든 'derived'
        # - kind: 제목의 행동으로 판단 ('납부하기' → payment, '신청·확인·서류 준비' → action)
        tasks.append({"title": title, "due_date": due, "evidence": ev, "verified": _verified(ev, text),
                      "source": "ai" if from_ai else "derived",
                      "kind": "payment" if rules.is_payment_title(title) else "action"})

    def rule_tasks() -> list[dict]:
        """원문 정보로 코드가 만든 할 일 (확인된 날짜만 기한으로 씀)"""
        out = []
        for t in rules.derive_tasks(str(raw.get("doc_type") or ""), text, deadlines, docs, key_facts, today):
            due, title = t["due_date"], t["title"]
            if due and rules.task_due_unsure(t, deadlines):
                # 같은 날짜 + 같은 근거로 정확히 연결된 확정 기한만 유지
                # (예: 서류 준비 할 일은 근거가 서류 목록 줄이라, 같은 날짜에 불확실한 기한이 있으면 연결이 불분명)
                due, title = None, mark_unsure(title)
            elif due not in confirmed:
                due = None  # 원문의 확정된 날짜가 아니면 기한으로 쓰지 않음 (기존 규칙 유지)
            out.append({**t, "title": title, "due_date": due, "verified": _verified(t["evidence"], text),
                        "kind": "payment" if rules.is_payment_title(t["title"]) else "action"})
        return out

    if not tasks:
        # AI가 할 일을 주지 않았으면 원문 정보로 코드가 만듦
        tasks = rule_tasks()
    elif from_ai:
        tasks = _merge_payment_tasks(tasks, [t for t in rule_tasks() if t["kind"] == "payment"], checks)

    # ----- 처리 절차 (원문 우선, 지어낸 절차 금지) -----
    procedure, procedure_source = rules.method_steps(sections), "original"
    if not procedure:
        procedure = [str(s) for s in _as_list(raw.get("procedure")) if s and _in_text(str(s), text)]
    if not procedure and tasks:
        # 원문에 절차가 없으면 할 일을 기한 순서로 나열 (화면에 '할 일 기준 정리'로 표시)
        ordered = sorted(tasks, key=lambda t: (t["due_date"] is None, t["due_date"] or ""))
        procedure = [t["title"] + (f" (~{t['due_date']})" if t["due_date"] else "") for t in ordered]
        procedure_source = "derived"
    if not procedure:
        procedure_source = "none"

    # ----- 유의사항: 원문 문장 + 원문으로 확인되는 AI 문장 + 안내 문구 -----
    # - 법률·세무 안내 문구와 '규칙 기반 분석' 문구는 화면 아래·위에 한 번씩만 보여 주므로 여기서는 뺌
    # - 앞에 붙은 글머리 기호(-, •, ※ 등)는 떼어 화면에서 기호가 두 번 나오지 않게 함
    cautions = []
    for c in rules.caution_texts(sections) + [str(s) for s in _as_list(raw.get("cautions")) if s]:
        c = re.sub(r"^\s*(?:[-•·*▪◦※]\s*)+", "", c).strip()
        if c and c not in _SYSTEM_NOTES and _in_text(c, text) and c not in cautions:
            cautions.append(c)

    for d in deadlines:
        if d.pop("mismatch", False):
            checks.append(f"AI가 준 날짜 역할·시각이 원문과 달라 원문 기준으로 고쳤습니다: {d['label']} {d['date']}")
        if d["date"] and d["needs_check"]:
            checks.append(f"날짜 확인 필요: {d['label']} {d['date']}")
    for t in tasks:
        if "기한 확인 필요" in t["title"]:
            checks.append(f"할 일의 기한을 원문에서 확정하지 못했습니다: {t['title']}")
    for f in key_facts:
        if f["needs_check"]:
            checks.append(f"내용 확인 필요: {f['label']} {f['value']}")

    issuer = str(raw.get("issuer") or "")[:100]
    if issuer and not _in_text(issuer, text):
        checks.append(f"원문에서 찾을 수 없는 발신 기관을 지웠습니다: {issuer}")
        issuer = ""

    summary, dropped = verify_summary(str(raw.get("summary") or ""), text, today)
    if dropped:
        checks.append(f"요약에서 원문에 없는 내용이 있는 문장 {dropped}개를 뺐습니다")
    if not summary:
        summary = rule_summary(text)

    # 대표 마감일의 시각: 그 날짜의 확정된 마감이 모두 같은 시각일 때만 (서로 다르면 임의로 고르지 않음)
    main = rules.main_deadline(deadlines)
    main_times = {d["time"] for d in deadlines
                  if d["date"] == main and d["role"] == "deadline" and not d["needs_check"]}
    main_time = main_times.pop() if len(main_times) == 1 else None

    return {
        # 서류함에 보여 줄 원문 제목 (원문에서 찾지 못하면 빈 값 → 화면은 문서 종류 사용)
        "title": rules.display_title(text, sections),
        "doc_type": str(raw.get("doc_type") or "안내문")[:50],
        "issuer": issuer,
        "summary": summary[:500],
        "deadlines": deadlines,
        "main_deadline": main,
        "main_deadline_time": main_time,
        # 내야 할 금액 합계: 모든 금액이 따로 내야 하는 항목임이 확실할 때만 (아니면 None)
        "payment_total": rules.payment_total(text, today),
        "key_facts": key_facts,
        "required_documents": docs,
        "required_documents_note": "" if docs else "원문에 명시되지 않음",
        "excluded_documents": excluded,
        "tasks": tasks,
        "procedure": procedure,
        "procedure_source": procedure_source,
        "cautions": cautions,
        "checks": list(dict.fromkeys(checks)),  # 중복 제거 (순서 유지)
    }


def cross_check(ai: dict, rb: dict) -> dict:
    """AI 결과를 규칙 분석 결과(원문 기준)와 비교해 보완합니다.

    - AI가 놓친 날짜를 추가 (같은 날짜라도 근거 문장이 다르면 다른 날짜로 봄)
    - 같은 날짜·근거인데 역할이 다르면 규칙 결과로 고치고 '확인 필요' 표시
    - AI가 놓친 서류·핵심 정보 추가, 제출 불필요/확인 필요 서류 반영
    """
    ai = dict(ai)
    checks = [str(c) for c in _as_list(ai.get("checks"))]

    def same_ev(a: str, b: str) -> bool:
        a, b = _ws(a), _ws(b)
        return bool(a and b) and (a in b or b in a)

    dls = [dict(d) for d in _as_list(ai.get("deadlines")) if isinstance(d, dict)]
    for r in rb["deadlines"]:
        same = [a for a in dls if _valid_iso(a.get("date")) == r["date"] and same_ev(str(a.get("evidence", "")), r["evidence"])]
        if not same:
            dls.append(dict(r))
            checks.append(f"AI가 놓친 날짜를 원문에서 추가했습니다: {r['label']} {r['date']}")
        for a in same:
            a.setdefault("context", r.get("context"))
            if a.get("role") in rules.ROLES and a["role"] != r["role"]:
                checks.append(f"날짜 역할이 서로 달라 확인이 필요합니다: {r['label']} {r['date']}")
                a["role"], a["needs_check"] = r["role"], True
            elif a.get("role") not in rules.ROLES:
                a["role"] = r["role"]
    ai["deadlines"] = dls

    docs = [d if isinstance(d, dict) else {"name": str(d), "evidence": ""}
            for d in _as_list(ai.get("required_documents")) if d]
    kept = []
    for d in docs:
        if any(rules._same_doc(str(d.get("name", "")), x["name"]) for x in rb["excluded_documents"]):
            checks.append(f"원문에 제출 불필요로 적힌 서류를 필요 서류에서 뺐습니다: {d.get('name')}")
            continue
        r = next((x for x in rb["required_documents"] if rules._same_doc(str(d.get("name", "")), x["name"])), None)
        if r and r["requirement"] in ("check", "optional"):
            d = {**d, "requirement": r["requirement"], "note": r.get("note", "")}
        kept.append(d)
    for r in rb["required_documents"]:
        if not any(rules._same_doc(str(d.get("name", "")), r["name"]) for d in kept):
            kept.append(dict(r))
            checks.append(f"AI가 놓친 서류를 원문에서 추가했습니다: {r['name']}")
    ai["required_documents"] = kept
    ai["excluded_documents"] = _as_list(ai.get("excluded_documents")) + rb["excluded_documents"]

    # 핵심 정보: 같은 항목 이름(예: '지원 대상')에 여러 조건이 있을 수 있으므로
    # 이름이 아니라 '이름 + 값'으로 비교해, AI가 빠뜨린 조건을 모두 추가
    facts = [f for f in _as_list(ai.get("key_facts")) if isinstance(f, dict)]

    def covered(r: dict) -> bool:
        rv = rules.compact(r["value"])
        return any(rules.compact(str(f.get("label", ""))) == rules.compact(r["label"])
                   and rv and rv in rules.compact(str(f.get("value", ""))) for f in facts)

    for r in rb["key_facts"]:
        if not covered(r):
            facts.append(dict(r))
            checks.append(f"AI가 놓친 핵심 정보를 원문에서 추가했습니다: {r['label']} - {r['value']}")
    ai["key_facts"] = facts
    ai["checks"] = checks
    return ai


_LIST_FIELDS = ("deadlines", "key_facts", "required_documents", "tasks", "procedure", "cautions")
_STR_FIELDS = ("doc_type", "issuer", "summary")


def validate_ai(raw) -> dict:
    """AI 응답이 약속한 형식인지 확인합니다. 아니면 ValueError → 규칙 기반 분석으로 전환.

    - JSON 객체(dict)여야 함
    - 목록 칸(deadlines 등)은 목록, 글자 칸(doc_type 등)은 글자여야 함 (없으면 괜찮음)
    - 쓸 만한 내용(날짜·서류·할 일·요약 중 하나)이 있어야 함
    """
    if not isinstance(raw, dict):
        raise ValueError("AI 응답이 JSON 객체가 아닙니다")
    for k in _LIST_FIELDS:
        if k in raw and raw[k] is not None and not isinstance(raw[k], list):
            raise ValueError(f"AI 응답의 {k} 형식이 잘못되었습니다")
    for k in _STR_FIELDS:
        if k in raw and raw[k] is not None and not isinstance(raw[k], str):
            raise ValueError(f"AI 응답의 {k} 형식이 잘못되었습니다")
    if not any(raw.get(k) for k in ("deadlines", "required_documents", "tasks", "summary", "key_facts")):
        raise ValueError("AI 응답에 분석 내용이 없습니다")
    return raw


# AI를 쓰지 못했을 때 화면에 보여 줄 쉬운 안내 (기술적인 원인은 서버 로그에만 남김)
RULE_WARNING = "AI 연결 없이 규칙 기반으로 분석했어요. 중요한 날짜와 금액은 원문에서 한 번 더 확인해 주세요."


def analyze(text: str, today: date | None = None) -> dict:
    today = today or today_kst()
    engine, warning = "openai", None
    rb = rule_based(text, today)
    try:
        raw = cross_check(validate_ai(_call_openai(text, today)), rb)
        result = normalize(raw, text, today, from_ai=True)  # AI 결과임을 코드가 알려 줌
    except Exception as e:  # 키 없음, 네트워크 오류, JSON 파싱 오류, 이상한 응답 형식 등
        # 오류 종류·상태 코드만 서버 로그에 기록 (오류 전문·키·서류 원문은 남기지 않음)
        safe_log.warn("document_analyzer.analyze", e)
        engine, warning = "rule_based", RULE_WARNING
        result = normalize(rb, text, today)
    result["engine"] = engine
    result["warning"] = warning
    return result
