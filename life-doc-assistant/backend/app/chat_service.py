"""서류 챗봇: SystemRole + RAG(원문 근거) + Tool Calling(할 일·기한 저장).

- 답변은 검색된 원문 조각([1], [2]…)만 근거로 한다.
- 할 일 생성/기한 변경/완료 처리는 LLM이 도구를 호출하고, 실제 검증과 저장은 코드가 한다.
- OpenAI 키가 없거나 호출이 실패하면 '원문 검색 결과만' 보여주는 모드로 대체한다.
"""
import json
import re
from datetime import date
from typing import Callable

from . import db, ai_service as llm, document_search as rag
from . import safe_log
from . import document_rules as rules  # 납부 합계 표시 기준·기한 확정 기준 (화면과 같은 기준)
from .document_analyzer import today_kst  # 오늘 날짜는 한국 시간 기준으로 통일

MAX_TOOL_ROUNDS = 4
HISTORY_LIMIT = 8

SYSTEM_PROMPT = """너는 '생활 서류 안내 도우미'다. 사용자가 올린 서류 한 건에 대해서만 대화한다.
규칙:
1. 근거는 두 종류뿐이다. [서류 발췌]는 사용자가 올린 서류의 내용, [안내 자료]는 서류 밖의 일반 절차·제도 안내다. 둘 다에 없는 내용은 "서류와 안내 자료에서 확인되지 않습니다"라고 말하고 발신 기관에 문의하라고 안내한다. 절대 추측하지 않는다.
2. 근거로 쓴 발췌는 답변 끝에 [서류 1], [안내 1]처럼 표시한다. 서류 내용과 안내 자료 내용을 섞어 말할 때는 어느 쪽 근거인지 구분하고, 안내 자료를 쓸 때는 기준일이 지났을 수 있으니 발신 기관에서 최신 내용을 확인하라고 덧붙인다.
3. 법률·세무·의료 자문이 아니다. 판단이 필요한 사안은 전문가나 발신 기관 확인을 권한다.
4. 사용자가 할 일 추가, 기한 변경, 완료 처리를 요청하면 반드시 도구를 호출한다. 도구를 호출하지 않고 "했다"고 말하지 않는다.
5. 날짜는 YYYY-MM-DD로 도구에 전달한다. 사용자의 말이나 서류에 연도가 적혀 있지 않거나 연도를 확정할 수 없으면, 연도를 임의로 정하지 말고(가까운 미래로 추측하지 않는다) 먼저 사용자에게 몇 년인지 물어본 뒤 확인된 날짜로만 도구를 호출한다. 서류 원문에 적힌 공식 기한은 바꾸지 않는다. 할 일 기한은 사용자가 직접 바꿔 달라고 요청한 경우에만 바꾼다.
6. 한국어 해요체로, 친절하고 이해하기 쉬운 짧은 말로 답한다. (예: "납부 기한은 12월 20일이에요.")
7. 질문한 항목만 답한다. 방법을 물으면 방법만, 금액을 물으면 금액만, 준비물을 물으면 준비물만 말하고, 묻지 않은 금액·기한을 반복하지 않는다.
8. [안내 자료]는 일반 안내다. 사용자 서류의 금액·기한·자격인 것처럼 말하지 말고 '일반 안내'라고 구분한다. 예시 자료이거나 기준일이 오래된 자료는 사용자 상황에 그대로 적용하지 말라고 알린다.
9. 서류와 안내 자료에 처리 방법이 없으면 방법을 지어내지 말고 발신 기관에 확인하라고 안내한다.
10. [관련성 확인]에 '이 서류에서 찾지 못한 말'이 있으면, 이 서류의 다른 금액·기한으로 대신 답하지 말고 이 서류에서는 찾지 못했다고 말한다.
11. 원문 발췌를 길게 그대로 옮기지 않는다. 근거는 [서류 1]처럼 표시만 한다 (원문은 화면의 참고 자료에 따로 보인다).
오늘 날짜: {today}"""

TOOLS = [
    {"type": "function", "function": {
        "name": "list_tasks",
        "description": "이 서류의 할 일 목록(id, 제목, 기한, 완료 여부)을 조회한다.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "create_task",
        "description": "이 서류에 새 할 일을 추가한다.",
        "parameters": {"type": "object", "properties": {
            "title": {"type": "string", "description": "할 일 제목"},
            "due_date": {"type": "string", "description": "기한 YYYY-MM-DD (없으면 생략)"}},
            "required": ["title"]}}},
    {"type": "function", "function": {
        "name": "set_deadline",
        "description": "기존 할 일의 기한을 바꾼다. 모르는 task_id는 list_tasks로 먼저 확인한다.",
        "parameters": {"type": "object", "properties": {
            "task_id": {"type": "integer"},
            "due_date": {"type": "string", "description": "YYYY-MM-DD"}},
            "required": ["task_id", "due_date"]}}},
    {"type": "function", "function": {
        "name": "mark_done",
        "description": "할 일을 완료(또는 미완료)로 표시한다.",
        "parameters": {"type": "object", "properties": {
            "task_id": {"type": "integer"},
            "done": {"type": "boolean", "description": "기본값 true"}},
            "required": ["task_id"]}}},
]

# 화면에 보여줄 '무엇을 했는지' 라벨
_ACTION_LABELS = {"create_task": "할 일 추가", "set_deadline": "기한 변경", "mark_done": "완료 처리"}


def _parse_date(value) -> str | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value).strip()).isoformat()
    except ValueError:
        raise ValueError("날짜는 YYYY-MM-DD 형식이어야 합니다")


def _own_task(doc_id: int, task_id) -> dict:
    try:
        task = db.get_task(int(task_id))
    except (TypeError, ValueError):
        raise ValueError("task_id가 올바르지 않습니다")
    if not task or task["document_id"] != doc_id:
        raise ValueError(f"이 서류에 task_id {task_id} 할 일이 없습니다")
    return task


def execute_tool(name: str, args: dict, doc_id: int) -> dict:
    """도구 실행. 입력 검증과 저장은 항상 코드가 담당한다. 실패는 {'error': ...}로 돌려준다."""
    try:
        if name == "list_tasks":
            return {"tasks": [{"id": t["id"], "title": t["title"], "due_date": t["due_date"], "done": t["done"]}
                              for t in db.list_document_tasks(doc_id)]}
        if name == "create_task":
            title = str(args.get("title", "")).strip()
            if not title:
                raise ValueError("title이 비어 있습니다")
            t = db.create_task(doc_id, title[:120], _parse_date(args.get("due_date")))
            return {"ok": True, "task": {"id": t["id"], "title": t["title"], "due_date": t["due_date"]}}
        if name == "set_deadline":
            task = _own_task(doc_id, args.get("task_id"))
            due = _parse_date(args.get("due_date"))
            if not due:
                raise ValueError("due_date가 필요합니다")
            db.update_task(task["id"], {"due_date": due})
            return {"ok": True, "task": {"id": task["id"], "title": task["title"], "due_date": due}}
        if name == "mark_done":
            task = _own_task(doc_id, args.get("task_id"))
            done = bool(args.get("done", True))
            db.update_task(task["id"], {"done": done})
            return {"ok": True, "task": {"id": task["id"], "title": task["title"], "done": done}}
        return {"error": f"알 수 없는 도구: {name}"}
    except ValueError as e:
        return {"error": str(e)}


def _format_context(docs: list[dict], guides: list[dict], missing: list[str] | None = None) -> str:
    parts = []
    if missing:
        # 질문의 핵심어 중 이 서류에 없는 말 → AI가 다른 항목 정보로 대신 답하지 않도록 알려 줌
        parts += [f"[관련성 확인] 이 서류에서 찾지 못한 말: {', '.join(missing)}", ""]
    parts += ["[서류 발췌]"]
    parts += [f"[서류 {i}] {d['text']}" for i, d in enumerate(docs, 1)] or ["(질문과 관련된 부분을 찾지 못했습니다)"]
    parts += ["", "[안내 자료]"]
    if guides:
        for i, g in enumerate(guides, 1):
            parts.append(f"[안내 {i}] (제목: {g['title']} / 기준일: {g['as_of'] or '미상'} / 출처: {g['url'] or '미상'})\n{g['text']}")
    else:
        parts.append("(관련 안내 자료 없음)")
    return "\n".join(parts)


def _guide_caution(g: dict, today: date) -> str:
    """안내 자료를 그대로 적용하면 안 되는 이유 (없으면 빈 문자열)
    - 예시·테스트 자료로 보임 / 기준일이 없음 / 기준일이 1년 넘게 지남"""
    title, url = str(g.get("title") or ""), str(g.get("url") or "")
    if any(w in title for w in ("예시", "샘플", "테스트")) or "example." in url:
        return "예시 자료예요"
    try:
        as_of = date.fromisoformat(str(g.get("as_of") or "").strip())
    except ValueError:
        return "기준일을 알 수 없어요"
    if (today - as_of).days > 365:
        return "기준일이 1년 넘게 지난 자료예요"
    return ""


def _source_list(docs: list[dict], guides: list[dict], today: date | None = None) -> list[dict]:
    today = today or today_kst()
    out = [{"kind": "doc", "n": i, "idx": d["idx"], "text": d["text"]} for i, d in enumerate(docs, 1)]
    # 안내 자료: 출처·기준일 유지 + '일반 안내'(내 서류 아님) 표시 + 그대로 적용하면 안 되는 이유
    out += [{"kind": "guide", "n": i, "idx": g["idx"], "text": g["text"], "title": g["title"], "url": g["url"],
             "as_of": g["as_of"], "general": True, "caution": _guide_caution(g, today)}
            for i, g in enumerate(guides, 1)]
    return out


# ----- AI 없이 답하기 (규칙 기반 안내) -----
# 질문 '의도'를 나타내는 말만 넣음. 보험료·수강료·지원금 같은 '대상 이름'은 의도가 아님
_TOPICS = {
    "amount": ("얼마", "금액", "비용", "가격", "납부액"),          # 금액을 분명히 묻는 말
    "deadline": ("언제", "기한", "마감", "날짜", "며칠", "까지", "디데이", "d-day"),
    "documents": ("서류", "준비물", "구비", "첨부", "챙겨", "가져가"),
    "method": ("방법", "어떻게", "절차", "어디서", "어디에", "순서", "방식"),
    "eligibility": ("대상", "자격", "조건", "누가", "받을 수"),
    "contact": ("문의", "연락", "전화", "상담"),
    "urgent": ("급한", "먼저", "우선"),
}
# '내야 해?'처럼 약하게 금액을 뜻하는 말: 다른 의도(방법·기한 등)가 없을 때만 금액 질문으로 봄
# ('수강료를 어떻게 내야 해?' → 방법만, '얼마 내야 해?' → 금액)
_WEAK_AMOUNT = ("내야", "낼 돈", "내는 돈", "내나")
# 먼저(미리) 내야 하는지 묻는 질문: '수강료를 먼저 내야 해?', '선납해야 해?'
_PREPAY_Q = re.compile(r"선납|선결제|(?:먼저|미리|사전에?)\s*\S{0,3}?\s*(?:내|납부|결제|입금|송금)")
# 원문에서 '먼저 내야 하는지'의 근거가 되는 말
_PREPAY_EVIDENCE = re.compile(r"선납|먼저|미리|사전|납부\s*후|납부한\s*(?:뒤|후)|납부\s*완료\s*후|이후|전까지|전에")
# 의도를 나타낼 뿐 '무엇에 대한' 질문인지 알려 주지 않는 말 (질문 대상 찾기·관련성 판단에서 뺌)
_CHAT_GENERIC = {w.replace(" ", "") for ws in _TOPICS.values() for w in ws}
_CHAT_GENERIC |= {w.replace(" ", "") for w in _WEAK_AMOUNT}
_CHAT_GENERIC |= {"얼마야", "얼마를", "얼만", "얼마나", "언제야", "언제까지", "뭐야", "뭔가", "알려줘", "알려주세요",
                  "궁금", "궁금해", "해줘", "해주세요", "있어", "있나요", "되나요", "돼요", "내야해", "내야돼",
                  "어떻게해", "이서류", "서류에서", "여기", "이거", "제일", "가장", "해야", "할일", "같이", "함께",
                  "그리고", "미리", "선납", "사전", "선결제"}
# 할 일을 바꾸려는 요청 (AI가 꺼져 있으면 대화로 바꿀 수 없음)
_CHANGE_WORDS = ("바꿔", "변경", "추가해", "완료", "체크해", "지워", "삭제")
_MONEY_IN_VALUE = re.compile(r"\d[\d,]*(?:\.\d+)?\s*(?:만\s*)?원")


def question_terms(question: str) -> list[str]:
    """질문 대상 이름(핵심어): 의도를 나타내는 말·흔한 말은 뺌
    '교육비 지원금 얼마야?' → ['교육비', '지원금'],  '얼마 내야 해?' → [] (일반 질문)"""
    return sorted(t for t in rag.core_terms(question) if t not in _CHAT_GENERIC)


def missing_terms(question: str, doc_text: str) -> list[str]:
    """질문 대상 이름 중 이 서류 원문에 없는 말 (있으면 이 서류와 관련 없는 질문으로 봄)"""
    return [t for t in question_terms(question) if not rag._has_core_match({t}, doc_text)]


def question_topics(question: str) -> list[str]:
    """질문 의도. 여러 개면 모두 답함 ('얼마를 언제까지 내야 해?' → ['amount', 'deadline'])

    - '먼저(미리) 내야 해?'는 '먼저 낼지(prepay)' 질문 → 가장 급한 일·금액 질문으로 보지 않음
    - '내야 해?' 같은 약한 금액 말은 다른 의도가 없을 때만 금액 질문
    """
    q = question.lower()
    if _PREPAY_Q.search(q):
        topics = ["prepay"]
        # 먼저 낼지와 함께 금액·기한을 분명히 물었으면 그것도 답함
        topics += [k for k in ("amount", "deadline") if any(w in q for w in _TOPICS[k])]
        return topics
    topics = [k for k, words in _TOPICS.items() if any(w in q for w in words)]
    if not topics and any(w in q for w in _WEAK_AMOUNT):
        topics = ["amount"]
    return topics


def shown_payment_total(a: dict) -> dict | None:
    """화면·챗봇에 보여 줄 납부 합계 (보여 주면 안 되면 None)

    분석 단계(payment_total)에서 '확실할 때만' 만든 합계라도, 한 번 더 확인합니다. (예전 저장 데이터 대비)
    - 화면(utils/display.js의 shownTotal)과 같은 기준: document_rules.safe_payment_total
      (지원금 있음 · 분류 없는 예전 데이터 · 조건부 금액 · 항목 1:1 불일치 · 저장 합계와 항목 합 불일치 → 숨김)
    - 지원금을 임의로 빼서(차감) 계산하지 않고, 새 합계를 만들지도 않음
    """
    return rules.safe_payment_total(a)


def _date_text(d: dict) -> str:
    """기한 한 개를 쉬운 말로: 연도를 추정한 날짜는 확정된 연도로 보여 주지 않음"""
    iso = d.get("date")
    if not iso:
        return "날짜 확인 필요"
    if d.get("year_inferred"):
        _, m, dd = iso.split("-")
        text = f"{int(m)}월 {int(dd)}일 (연도 확인 필요)"
    else:
        text = iso
    if d.get("time"):
        text += f" {d['time']}"
    if d.get("needs_check") and not d.get("year_inferred"):
        text += " (확인 필요)"
    return text


def _filter(items: list, terms: list[str], key) -> list:
    """일반 질문(대상 이름 없음)이면 모두, 특정 항목 질문이면 그 항목만.
    특정 항목을 찾지 못하면 빈 목록 (관련 없는 다른 항목으로 대신 답하지 않음)"""
    if not terms:
        return items
    return [x for x in items if any(rag._has_core_match({t}, key(x)) for t in terms)]


def _topic_lines(topic: str, a: dict, tasks: list[dict], terms: list[str], text: str) -> list[str]:
    """질문 의도 하나에 대한 답 (그 서류의 분석 결과·원문만 사용, 없으면 '확인되지 않았어요')"""
    facts = [f for f in (a.get("key_facts") or []) if isinstance(f, dict)]
    what = f"'{', '.join(terms)}' " if terms else ""
    if topic == "amount":
        money = [f for f in facts if _MONEY_IN_VALUE.search(str(f.get("value") or ""))]
        money = _filter(money, terms, lambda f: f"{f.get('label')} {f.get('value')}")
        if not money:
            return [f"- 이 서류 원문에서 {what}금액은 확인되지 않았어요."]
        receive = [f for f in money if f.get("money") == "receive"]
        pay = [f for f in money if f.get("money") == "pay"]
        other = [f for f in money if f.get("money") not in ("pay", "receive")]
        out = []
        # 받는 돈과 내는 돈을 각각 원문 금액 그대로 안내 (서로 더하거나 빼지 않음)
        if receive:
            out.append("- 받는 돈(지원·환급): " + ", ".join(f"{f['label']} {f['value']}" for f in receive))
        if pay:
            out.append("- 내야 할 돈: " + ", ".join(f"{f['label']} {f['value']}" for f in pay))
        if other:
            out.append("- 그 밖의 금액: " + ", ".join(f"{f['label']} {f['value']}" for f in other))
        total = shown_payment_total(a)
        if total and not terms:
            # 원문의 '총 납부액'이 아니라 안내된 항목 금액을 더한 값임을 알려 줌 (basis: items_sum)
            out.append(f"- 안내된 항목 합계: {total['amount']} (원문에 적힌 항목 금액을 더한 값이에요)")
        elif pay and len(pay) > 1 and not terms:
            # 합계를 확정할 수 없으면 그 이유를 알려 줌 (지원금을 빼서 계산하지 않음)
            all_receive = [f for f in facts if f.get("money") == "receive"]
            why = ("지원금이 납부 금액에 어떻게 적용되는지 원문에서 확인되지 않아요"
                   if all_receive else "모든 금액을 꼭 따로 내야 하는지 원문에서 확인되지 않아요")
            out.append(f"- 실제로 낼 금액의 합계는 안내하지 않아요. {why}. 서류를 보낸 기관에 확인해 주세요.")
        return out
    if topic == "deadline":
        dls = [d for d in (a.get("deadlines") or []) if isinstance(d, dict) and d.get("date")]
        main = [d for d in dls if d.get("role") in (None, "deadline")] or dls
        main = _filter(main, terms, lambda d: f"{d.get('label')} {d.get('evidence')}")
        if not main:
            return [f"- 이 서류 원문에서 {what}기한은 확인되지 않았어요."]
        return [f"- {d.get('label') or '기한'}: {_date_text(d)}" for d in main]
    if topic == "documents":
        docs = [d for d in (a.get("required_documents") or []) if isinstance(d, dict) and d.get("name")]
        docs = _filter(docs, terms, lambda d: str(d.get("name")))
        if not docs:
            return [f"- 이 서류 원문에 {what}필요 서류는 적혀 있지 않아요."]
        label = {"optional": " (해당 시)", "check": " (제출 여부 확인 필요)"}
        return [f"- {d['name']}{label.get(d.get('requirement'), '')}" for d in docs]
    if topic == "method":
        steps = [str(s) for s in (a.get("procedure") or []) if s]
        # 원문에 적힌 절차만 안내 (할 일을 정리한 절차나 지어낸 방법은 쓰지 않음)
        if steps and a.get("procedure_source") not in ("derived", "none"):
            steps = _filter(steps, terms, str)
            if steps:
                return [f"{i}. {s}" for i, s in enumerate(steps, 1)]
        return [f"- 이 서류 원문에는 {what}처리 방법이 적혀 있지 않아요. "
                "정확한 방법은 서류를 보낸 기관에 문의해 주세요."]
    if topic == "prepay":
        # 원문에서 그 항목과 '먼저·미리·납부 후' 같은 순서 표현이 함께 있는 문장만 근거로 씀
        lines = [ln.strip() for ln in text.splitlines()
                 if ln.strip() and _PREPAY_EVIDENCE.search(ln)
                 and (not terms or rag._has_core_match(set(terms), ln))]
        if lines:
            return ["- 원문에 이렇게 적혀 있어요: " + " / ".join(f"“{ln}”" for ln in lines[:2])]
        return [f"- 이 서류 원문에서 {what}먼저 내야 하는지는 확인되지 않았어요. "
                "납부 순서는 서류를 보낸 기관에 확인해 주세요."]
    if topic == "eligibility":
        el = [f for f in facts if any(w in str(f.get("label")) for w in ("대상", "자격", "조건"))]
        return [f"- {f['value']}" for f in el] or ["- 이 서류 원문에서 대상·자격은 확인되지 않았어요."]
    if topic == "contact":
        ct = [f for f in facts if any(w in str(f.get("label")) for w in ("문의", "연락", "전화"))]
        lines = [f"- {f['value']}" for f in ct]
        if a.get("issuer"):
            lines.append(f"- 발신 기관: {a['issuer']}")
        return lines or ["- 이 서류 원문에서 문의처는 확인되지 않았어요."]
    if topic == "urgent":
        # 확정된 기한만 '가장 급한 일'로 안내 (기한 확인이 필요한 할 일은 날짜를 말하지 않고 따로 알림)
        open_tasks = [t for t in tasks if not t.get("done")]
        # 서류함·상세·전체 할 일과 같은 기준: 원문 기한의 검증 상태로 판단 (제목 문구는 예전 데이터용 보조 조건)
        deadlines = a.get("deadlines") if isinstance(a.get("deadlines"), list) else []
        unsure = [t for t in open_tasks if rules.task_due_unsure(t, deadlines)]
        sure = sorted((t for t in open_tasks if t.get("due_date") and t not in unsure), key=lambda t: t["due_date"])
        out = []
        if sure:
            out.append(f"- 가장 먼저 할 일: {sure[0]['title']} (기한 {sure[0]['due_date']})")
        else:
            out.append("- 기한이 확정된 남은 할 일이 없어요.")
        if unsure:
            out.append("- 기한을 원문에서 확정하지 못한 할 일도 있어요: "
                       + ", ".join(str(t["title"]) for t in unsure[:3]) + " (원문에서 날짜를 확인해 주세요)")
        return out
    return []


_TOPIC_TITLE = {"amount": "금액", "deadline": "기한", "documents": "필요 서류", "method": "처리 방법",
                "prepay": "먼저 내야 하는지", "eligibility": "대상·자격", "contact": "문의처",
                "urgent": "가장 급한 일"}


def _fallback_answer(doc_id: int, question: str, docs: list[dict], guides: list[dict], missing: list[str],
                     today: date) -> str:
    """AI 없이, 이 서류의 분석 결과에서 '질문한 항목만' 찾아 안내합니다.

    - 질문 대상이 이 서류에 없으면(missing) 다른 항목으로 대신 답하지 않음
    - 의도가 여러 개면(금액 + 기한) 모두 답함
    - 답변에는 원문 전문을 붙이지 않음 (원문은 화면의 접힌 '참고한 자료'에서 확인)
    - 외부 안내 자료는 제목·기준일과 '일반 안내' 표시만 하고, 내 서류 내용처럼 말하지 않음
    """
    head = "지금은 AI 연결 없이 서류에서 찾은 내용으로 안내해요."
    doc = db.get_document(doc_id) or {}
    a = doc.get("analysis") if isinstance(doc.get("analysis"), dict) else {}
    tasks = doc.get("tasks") or []
    text = str(doc.get("text") or "")
    terms = question_terms(question)
    body = []

    if missing:
        body.append("■ 내 서류 원문에서는 관련 내용을 찾지 못했어요.")
        body.append(f"- 이 서류에는 '{', '.join(missing)}' 내용이 없어요. "
                    "다른 서류에 대한 질문이라면 왼쪽 서류함에서 그 서류를 선택해 주세요.")
    else:
        topics = question_topics(question)
        lines = []
        for tp in topics:
            got = _topic_lines(tp, a, tasks, terms, text)
            if got and len(topics) > 1:
                lines.append(f"[{_TOPIC_TITLE[tp]}]")
            lines += got
        if not topics and terms:
            # 의도를 모르면: 질문 대상 이름이 들어 있는 원문 줄만 짧게 (최대 3줄)
            found = []
            for i, d in enumerate(docs, 1):
                for ln in d["text"].splitlines():
                    s = f"{ln.strip()} [서류 {i}]"
                    if ln.strip() and rag._has_core_match(set(terms), ln) and s not in found:
                        found.append(s)
            lines = [f"- {x}" for x in found[:3]]
        if lines:
            body.append("■ 내 서류 원문에서 찾은 내용")
            body += lines
        else:
            body.append("■ 내 서류 원문에서는 관련 내용을 찾지 못했어요.")
            body.append("- '납부 기한이 언제야?', '필요 서류 알려줘', '얼마 내야 해?'처럼 물어봐 주세요.")
        if any(w in question for w in _CHANGE_WORDS):
            body.append("- 지금은 AI 연결이 없어 대화로 할 일을 바꿀 수 없어요. '할 일 관리' 탭에서 직접 바꿔 주세요.")

    if guides:
        body.append("■ 외부 안내 자료 (서류 원문이 아니에요)")
        for i, g in enumerate(guides, 1):
            note = _guide_caution(g, today)
            body.append(f"- [안내 {i}] {g['title']} (기준일 {g['as_of'] or '미상'}): 일반 안내라서 "
                        "내 상황에 그대로 적용되는지는 발신 기관에 확인해 주세요."
                        + (f" ({note})" if note else ""))
    else:
        body.append("■ 이 질문과 관련된 외부 안내 자료는 없어요.")
    return head + "\n" + "\n".join(body)


def run_chat(doc_id: int, question: str, llm_fn: Callable | None = None, today: date | None = None) -> dict:
    """질문 하나를 처리하고 사용자/도우미 메시지를 저장한 뒤 {'user','assistant'}를 돌려준다."""
    llm_fn = llm_fn or llm.chat
    today = today or today_kst()

    history = [m for m in db.list_messages(doc_id, HISTORY_LIMIT) if m["role"] in ("user", "assistant")]
    user_msg = db.add_message(doc_id, "user", question)
    docs = rag.search(doc_id, question)
    guides = rag.search_knowledge(question)

    # 관련성 먼저 확인: 질문 대상 이름이 이 서류 원문에 있는지 (다른 서류의 정보는 쓰지 않음)
    doc = db.get_document(doc_id) or {}
    missing = missing_terms(question, str(doc.get("text") or ""))
    if missing:
        docs = []  # 관련 없는 원문 조각은 근거로 보여 주지 않음

    messages = [{"role": "system", "content": SYSTEM_PROMPT.format(today=today.isoformat())}]
    messages += [{"role": m["role"], "content": m["content"]} for m in history]
    messages.append({"role": "user", "content": f"{_format_context(docs, guides, missing)}\n\n[질문]\n{question}"})

    actions: list[dict] = []
    answer = ""

    if not llm.has_key() and llm_fn is llm.chat:
        # 기술 정보(오류 종류·분류)만 서버 로그에 남기고, 사용자에게는 쉬운 안내만 보여 줌
        safe_log.warn("chat_service.run_chat", llm.LLMError("OPENAI_API_KEY가 설정되지 않았습니다"))
        answer = _fallback_answer(doc_id, question, docs, guides, missing, today)
    else:
        try:
            for _ in range(MAX_TOOL_ROUNDS):
                reply = llm_fn(messages, TOOLS)
                calls = reply.get("tool_calls") or []
                if not calls:
                    answer = (reply.get("content") or "").strip()
                    break
                messages.append({"role": "assistant", "content": reply.get("content"), "tool_calls": calls})
                for call in calls:
                    fn = call.get("function", {})
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                    except json.JSONDecodeError:
                        args = {}
                    result = execute_tool(fn.get("name", ""), args, doc_id)
                    if fn.get("name") in _ACTION_LABELS:
                        detail = result.get("task", {}).get("title") if "task" in result else None
                        actions.append({"tool": fn["name"], "label": _ACTION_LABELS[fn["name"]],
                                        "ok": "error" not in result, "detail": detail or result.get("error", "")})
                    messages.append({"role": "tool", "tool_call_id": call.get("id", ""),
                                     "content": json.dumps(result, ensure_ascii=False)})
            else:
                answer = "요청이 너무 복잡해서 끝까지 처리하지 못했어요. 한 번에 하나씩 요청해 주세요."
            if not answer:
                answer = "답변을 만들지 못했어요. 질문을 다르게 해 보세요."
        except llm.LLMError as e:
            # 오류 종류·상태 코드만 서버 로그에 남김 (오류 전문·키는 화면에도 로그에도 남기지 않음)
            safe_log.warn("chat_service.run_chat", e)
            answer = _fallback_answer(doc_id, question, docs, guides, missing, today)

    # 참고한 서류/안내 출처와 도구 실행 내역(화면에서 칩으로 표시)을 함께 저장
    assistant_msg = db.add_message(doc_id, "assistant", answer, _source_list(docs, guides, today), actions)
    return {"user": user_msg, "assistant": assistant_msg, "changed": any(a["ok"] for a in actions)}
