"""금액 계획(money_plan): 지원금과 납부 금액의 관계를 '원문으로 확인된 범위에서만' 정리·계산합니다.

3-1차 2단계(2-1) 백엔드 데이터·계산 — 기능 단위로 나누어 작성 중
  1단위: 기본 자료형 도움 함수 + 지원 비율 '후보' 인식·검증
  2단위: 지원 대상·제외 항목·조건 및 지원 관계 판단 (금액 계산 없음)
  3단위 이후: 항목별 지원금·공통 계산 → 원문 가림·단일 금액·A안
              → 금액 계획·계산 과정 → 저장 데이터 형식 검사·원문 재검증

공통 원칙
- 원문은 절대 고치지 않습니다. 기존 금액 분석(document_rules)과 payment_total은 바꾸지 않고 함수만 다시 씁니다.
- 확실하지 않으면 계산하지 않고 '확인 필요'로 남깁니다. 반올림·임의 배분은 하지 않습니다.
- 심사중·통과·탈락·지급완료 같은 사용자의 실제 진행 상태는 만들지 않습니다.
- 1단위가 찾는 것은 '지원 비율 후보'입니다. 지원·환급·본인 부담·할인·부정 표현·지급 조건 같은
  실제 지원 관계는 2단위에서 검증하며, 검증 전에는 금액 계산·지원금 저장에 쓰지 않습니다.
"""
import re

from . import document_rules as rules

# 저장 형식 버전 (정수만 허용, true 같은 불리언은 버전으로 인정하지 않음)
VERSION = 1


# ==========================================
# 1. 기본 자료형 도움 함수
# ==========================================

def _is_int(v) -> bool:
    """정수인지 (True/False는 파이썬에서 정수의 한 종류지만 금액·버전·분수로 인정하지 않음)"""
    return isinstance(v, int) and not isinstance(v, bool)


def _is_won(v) -> bool:
    """금액으로 쓸 수 있는 값인지: 0 이상 정수"""
    return _is_int(v) and v >= 0


def _won(n: int) -> str:
    """금액 표시 글자: 350000 → '350,000원' (0 이상 정수가 아니면 오류 — 잘못된 금액을 글자로 만들지 않음)"""
    if not _is_won(n):
        raise ValueError("금액은 0 이상 정수여야 합니다")
    return f"{n:,}원"


def _won_text_ok(text, n) -> bool:
    """저장된 표시 글자와 숫자가 정확히 같은 금액인지: ('350,000원', 350000) → True"""
    return _is_won(n) and isinstance(text, str) and text == f"{n:,}원"


def _strict_equal(a, b) -> bool:
    """JSON 값 비교 (자료형까지 같아야 같음)
    파이썬 기본 비교는 True == 1, 1 == 1.0 을 같다고 보므로, 저장 데이터 검증에는 이 함수를 씀"""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_strict_equal(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_strict_equal(x, y) for x, y in zip(a, b))
    return a == b


def _uniq(xs) -> list:
    """순서를 지키며 중복·빈 값 제거"""
    return list(dict.fromkeys(x for x in xs if x))


def _check(kind: str, field: str, text: str) -> dict:
    """확인 필요 항목 하나
    kind: missing(원문에 정보 없음) / unverified(관계·값을 확인하지 못함) / mismatch(적힌 금액과 계산이 다름)
          / conditional(지급 조건 있음) / rounding(원 단위로 안 떨어짐) / over(지원금이 대상 비용보다 큼)"""
    return {"type": kind, "field": field, "text": text}


def _name_pattern(name: str) -> str:
    """비용 이름을 띄어쓰기와 관계없이 찾는 정규식: '신청 수수료' → '신\\s*청\\s*수\\s*수\\s*료'"""
    return r"\s*".join(re.escape(ch) for ch in rules.compact(name))


# ==========================================
# 2. 지원 비율 '후보' 인식
# ==========================================
# 검증 순서: ① 숫자 표기 형식 → ② 역할(지원 비율 후보 / 조건 비율 등) 판단 → ③ 역할에 맞는 값 범위
# - 0% 초과·100% 이하 제한은 '지원 비율 후보'에만 적용
# - 조건 비율은 측정 대상별 기준을 따로 적용 (출석률 0~100%, 소득 기준은 100% 초과도 정상)
# - 비용 이름과 비율이 연결되어도 '후보'일 뿐: 지원 관계는 2단위에서 검증 (그 전에는 계산·저장 불가)

# 비율 숫자 바로 앞에 올 수 있는 글자: 공백·한글·괄호·쌍점·따옴표·가운뎃점 (또는 글 맨 앞)
# → '1e2%'의 '2', '+50%'의 '50', '５0%'의 '0'처럼 다른 글자에 붙은 숫자 일부를 비율로 읽지 않음
_START_OK = r"(?<![^\s가-힣ㄱ-ㅎㅏ-ㅣ()\[\]{}<>:：;\"'“”‘’·])"
# 비율 표기 후보: 숫자 덩어리 '전체'(부호·쉼표·범위 기호 포함) + '%·％·퍼센트'
#  숫자는 0-9만 인정 (전각 숫자 등은 읽지 않음 → 아래 기호 수 검사로 '읽지 못한 비율'이 됨)
_RATE_TOKEN = re.compile(_START_OK + r"([\-−–~∼～]?[0-9](?:[0-9.,\-−–~∼～]*[0-9])?)\s*(%|％|퍼센트)")
# 비율 기호 개수 (읽은 비율 수와 다르면 읽지 못한 비율이 있다는 뜻: '오십 퍼센트', '1e2%' 등)
_RATE_MARK = re.compile(r"%|％|퍼센트")
# 범위 표기: '30 ~ 50%', '30%~50%'의 50 / '30%~50%'의 30
_RANGE_BEFORE = re.compile(r"(?:[0-9]|%|％)\s*[~∼～\-−–]\s*$")
_RANGE_AFTER = re.compile(r"^\s*[~∼～\-−–]\s*[0-9]")
# 문장 중간의 떨어진 음수 부호: '할인율 - 12.5%' (줄 맨 앞 목록 기호 '- 50%'는 제외)
_SIGN_BEFORE = re.compile(r"\S\s*[\-−–]\s*$")
# '%p'·'퍼센트포인트': 비율이 아니라 차이 → 지원 비율로 쓰지 않음
_POINT_AFTER = re.compile(r"^\s*(?:p|P|포인트)")
# 앞 비율과 '또는' 관계인 비율: '응시료의 50% 또는 30%'의 30% → 여러 비율 중 선택 (계산하지 않음)
_ALT_BEFORE = re.compile(r"(?:%|％|퍼센트)\s*(?:또는|혹은|이거나|이나|거나|나|,|/)\s*$")

# 지원 비율을 뜻하는 말: '응시료 환급률 50%', '지원 비율은 50%' (조건 비율로 보지 않음)
_SUPPORT_RATE_WORD = re.compile(r"(?:지원|환급|보조)\s*(?:비율|률|율)\s*(?:은|는|이|가|을|를)?\s*$")
# 관계가 확인되지 않은 비율: '할인율 20%', '감면율 30%' → 지원 비율로 계산하지 않음
_RELATION_RATE_WORD = re.compile(r"(?:감면|할인|차감|공제)\s*(?:비율|률|율)\s*(?:은|는|이|가|을|를)?\s*$")
# 비율 앞의 '측정 대상' → 지원 비율이 아니라 조건에 쓰인 비율
#  지급 조건(출석률 등): 0~100%만 정상 / 대상 조건(소득·재산 기준): 0% 초과 (150%도 정상)
_PAYOUT_MEASURE = re.compile(r"(?:출석률|출석율|이수율|진도율|참여율|달성률|달성율|성취도|점수|성적)"
                             r"\s*(?:이|가|은|는)?\s*$")
_ELIGIBLE_MEASURE = re.compile(r"(?:중위\s*소득|소득\s*기준|소득|재산)\s*(?:의|이|가|은|는)?\s*$")
_OTHER_MEASURE = re.compile(r"[가-힣](?:률|율)\s*(?:이|가|은|는)?\s*$")
# 비율 뒤의 말: 한도(이하·이내·까지) / 상한 불명확(이상·초과·미만) / 불확실(내외·가량 등)
_AFTER_CAP = re.compile(r"^\s*(?:이하|이내|까지)")
_AFTER_BOUND = re.compile(r"^\s*(?:이상|초과|미만)")
_AFTER_UNSURE = re.compile(r"^\s*(?:내외|가량|정도|안팎|전후)")
_BEFORE_UNSURE = re.compile(r"(?<![가-힣])약\s*$")
# 비율 바로 앞의 꾸밈말: '응시료의 최대 50%'
_BEFORE_CAP = re.compile(r"(?<![가-힣])(?:최대|최고)\s*$")
_BEFORE_JOSA = re.compile(r"(?:의|은|는|을|를|에\s*대해|에\s*대한|에서)\s*$")
# 계산 기준 표현
_PER_ITEM = re.compile(r"(?:(?<![가-힣])각\s*항목|항목별|(?<![가-힣])각각|(?<![가-힣])각)\s*$")
_TOTAL_SUFFIX = re.compile(r"\s*(?<![가-힣])(?:전체|합계|총액|총합)\s*$")   # '교육비 전체의 50%'
_TOTAL_BEFORE_NAMES = re.compile(r"(?<![가-힣])(?:전체|총|모든)\s*$")        # '전체 교육비의 50%' (교육비가 비용 이름)
_TOTAL_PREFIX = re.compile(r"(?<![가-힣])(?:전체|총|모든)\s*[가-힣]{1,8}\s*$")  # '전체 비용의 50%' (비용 이름 없음)
# 비용 이름 자체에 들어 있는 전체 기준 표현: '전체 교육비', '총 교육비', '전체교육비', '교육비 합계'
_TOTAL_IN_NAME = re.compile(r"^(?:전체|총|모든)|합계|총액|총합|전체$")
# 비용 이름 목록의 연결 표시
#  - 와·과·및·그리고·/·· : 항상 목록 연결 → 앞에 이 서류의 비용 이름이 없으면 목록 일부를 읽지 못한 것
#  - 쉼표 : 목록 연결 또는 문장 구분 → 앞말이 '시·경우·면·며·고·후·때' 등으로 끝나면 문장 구분
_WORD_SEP = re.compile(r"(?:(?<=[가-힣])(?:와|과)|(?<![가-힣])(?:및|그리고)|[·/])\s*$")
_COMMA_SEP = re.compile(r"[,，]\s*$")
_SENTENCE_END = re.compile(r"(?:시|경우|면|며|고|후|뒤|때|에는|다)\s*$")


def _parse_number(tok) -> tuple[int, int] | str:
    """① 숫자 표기 형식만 검사: 비율 숫자 글자 → 정확한 정수 분수 (분자, 분모). 안 되면 이유(글자)
    '12.5' → (125, 1000), '150' → (150, 100)  ※ 0%·100% 초과 여부는 여기서 판단하지 않음 (역할별로 판단)
    이유: range(범위) / negative(음수) / format(쉼표·소수 넷째 자리 초과·앞자리 0·정수 부분 7자리 이상 등)
    정수 부분은 6자리까지만 읽음 → 비정상적으로 긴 숫자로 인한 변환 예외 방지"""
    if not isinstance(tok, str):
        return "format"
    if re.search(r"[~∼～]", tok) or re.search(r"[0-9][\-−–]", tok):
        return "range"
    if re.match(r"[\-−–]", tok):
        return "negative"
    if "," in tok:
        return "format"
    m = re.fullmatch(r"(0|[1-9][0-9]{0,5})(?:\.([0-9]{1,4}))?", tok)
    if not m:
        return "format"
    frac = m[2] or ""
    return int(m[1] + frac), 100 * 10 ** len(frac)


def _support_range_reason(num: int, den: int) -> str | None:
    """③ 지원 비율 후보의 값 범위: 0% 초과 100% 이하만"""
    if num <= 0:
        return "zero"
    if num > den:
        return "over100"
    return None


def _condition_range_reason(ctype: str, num: int, den: int) -> str | None:
    """③ 조건 비율의 값 범위 (측정 대상별 기준)
    - payout(출석률·이수율 등): 0~100%만 정상 → '출석률 150%'는 비정상
    - eligibility(소득·재산 기준): 0% 초과 (100% 초과도 정상 → '중위소득 150% 이하')
    - other(측정 기준을 정할 수 없음): 범위 판단 안 함 (조건으로만 기록, range_checked False)
    ※ 어떤 경우에도 사용자가 조건을 '충족했는지'는 판단하지 않음"""
    if ctype == "payout" and num > den:
        return "condition_range"
    if ctype == "eligibility" and num <= 0:
        return "condition_range"
    return None


def _condition_type(before: str) -> str | None:
    """비율 앞말로 조건 비율인지 판단: payout(지급 조건) / eligibility(대상 조건) / other / None(조건 아님)
    '환급률·지원 비율'은 지원 비율 후보, '할인율·감면율'은 관계 불명 → 조건으로 보지 않음"""
    if _SUPPORT_RATE_WORD.search(before) or _RELATION_RATE_WORD.search(before):
        return None
    if _PAYOUT_MEASURE.search(before):
        return "payout"
    if _ELIGIBLE_MEASURE.search(before):
        return "eligibility"
    if _OTHER_MEASURE.search(before):
        return "other"
    return None


def _name_at_end(text: str, names: list[str]) -> tuple[str, int] | None:
    """글 끝에 있는 비용 이름 (긴 이름 우선, 낱말 경계 확인: '재응시료' 끝의 '응시료'는 인정하지 않음)"""
    for n in names:
        m = re.search(r"(?<![가-힣])" + _name_pattern(n) + r"$", text)
        if m:
            return n, m.start()
    return None


def _names_at_end(text: str, cost_names: list[str]) -> tuple[list[str], str, bool]:
    """글 끝에 붙은 비용 이름 목록
    반환: (비용 이름 목록, 이름 앞의 글, 목록을 다 읽었는지)
      '수강료와 교재비'               → (['수강료', '교재비'], '', True)
      '출석률 80% 이상 시, 응시료'    → (['응시료'], '출석률 80% 이상 시,', True)   ← 문장 구분용 쉼표
      '기타 비용과 교재비'            → (['교재비'], '기타 비용과', False)          ← 목록 일부를 읽지 못함
      '기타 비용, 교재비'             → (['교재비'], '기타 비용,', False)
    같은 이름이 두 번 나오면 그대로 두 번 돌려줌 (합치지 않음 → 부르는 쪽에서 중복으로 판단)"""
    names = sorted((n for n in _uniq(cost_names) if isinstance(n, str) and rules.compact(n)),
                   key=lambda n: len(rules.compact(n)), reverse=True)
    found, rest = [], text.rstrip()
    while True:
        hit = _name_at_end(rest, names)
        if hit is None:
            return found, rest, True
        found.insert(0, hit[0])
        rest = rest[:hit[1]].rstrip()
        sep = _WORD_SEP.search(rest) or _COMMA_SEP.search(rest)
        if not sep:
            return found, rest, True
        head = rest[:sep.start()].rstrip()
        if _name_at_end(head, names) is not None:
            rest = head
            continue
        # 연결 표시 앞에 이 서류의 비용 이름이 없음
        if _COMMA_SEP.search(rest) and _SENTENCE_END.search(head):
            return found, rest, True   # 문장 구분용 쉼표
        return found, rest, False      # 목록 속에 확인되지 않은 비용이 있음


def _rate_subject(before: str, cost_names: list[str]) -> dict:
    """지원 비율 후보가 '무엇의' 비율인지: 비율 바로 앞의 말로 판단
    결과: {targets, basis, cap, problem}
      basis  : single(비용 하나) / per_item(항목마다) / total(전체 비용 기준) / unclear(기준 불명확)
      problem: None / unlinked(무엇의 비율인지 모름) / targets_partial(목록 일부를 읽지 못함)
               / targets_duplicate(같은 비용 이름이 두 번)
    - '응시료의 50%' → ['응시료'], single
    - '각 항목의 50%', '수강료와 교재비 각각 50%' → per_item
    - '전체 교육비의 50%', '총 교육비의 50%', '수강료와 교재비 전체의 50%', '총 비용의 50%' → total
      (비용 이름 자체가 '전체 교육비'·'총 교육비'·'전체교육비'여도 total — 구성 항목은 2단위에서 확인)
    - '수강료와 교재비의 50%' → unclear (항목별인지 전체인지 원문에 없음 → 결과가 같아도 방식을 정하지 않음)
    - 항목별 표현과 전체 표현이 함께 있음 → unclear
    - '교재비와 교재비 각각 50%' → targets_duplicate (서로 다른 비용인지 원문 위치로 확인하기 전까지 계산 안 함)
    """
    s, cap = before.rstrip(), False
    while True:  # 비율 바로 앞의 꾸밈말을 차례로 뗌: '응시료의 지원 비율은 최대 50%'
        prev = s
        if _BEFORE_CAP.search(s):
            cap = True
            s = _BEFORE_CAP.sub("", s).rstrip()
        s = _SUPPORT_RATE_WORD.sub("", s).rstrip()
        s = _BEFORE_JOSA.sub("", s).rstrip()
        if s == prev:
            break
    per_item = bool(_PER_ITEM.search(s))
    s = _BEFORE_JOSA.sub("", _PER_ITEM.sub("", s).rstrip()).rstrip()
    total = bool(_TOTAL_SUFFIX.search(s))
    s = _TOTAL_SUFFIX.sub("", s).rstrip()
    names, rest, complete = _names_at_end(s, cost_names)
    if names and not complete:
        return {"targets": names, "basis": "unclear", "cap": cap, "problem": "targets_partial"}
    if len({rules.compact(n) for n in names}) != len(names):
        return {"targets": names, "basis": "unclear", "cap": cap, "problem": "targets_duplicate"}
    if names and _TOTAL_BEFORE_NAMES.search(rest):
        total = True
    if any(_TOTAL_IN_NAME.search(rules.compact(n)) for n in names):
        total = True   # 비용 이름에 전체 기준 표현이 들어 있음
    if not names and _TOTAL_PREFIX.search(s):
        total = True
    if not names and not per_item and not total:
        return {"targets": [], "basis": "unclear", "cap": cap, "problem": "unlinked"}
    if per_item and total:
        basis = "unclear"
    elif total:
        basis = "total"
    elif per_item:
        basis = "per_item"
    else:
        basis = "single" if len(names) == 1 else "unclear"
    return {"targets": names, "basis": basis, "cap": cap, "problem": None}


def scan_rates(clause: str, cost_names: list[str]) -> list[dict]:
    """구절 하나의 비율을 모두 찾아 역할을 붙입니다. (원문 글자·위치 그대로 기록)

    역할(role)
      candidate   : 지원 비율 '후보' (kind: fixed 정률 / cap 최대·이하, basis·targets 포함)
                    → 지원·환급·본인 부담·할인·부정 표현·지급 조건은 2단위에서 검증 (relation_verified False)
                      예) '응시료의 50%는 본인 부담', '50% 지원하지 않습니다', '50% 할인'도 여기서는 후보일 뿐
      condition   : 조건에 쓰인 비율 (condition_type: payout 지급 조건 / eligibility 대상 조건 / other)
      invalid     : 계산할 수 없는 표기·값
                    (reason: range / negative / format / point / zero / over100 / condition_range / unreadable)
      uncertain   : '약 50%', '50% 내외', '출석률 약 80%'처럼 불확실
      bound       : '50% 이상·초과·미만 지원'처럼 상한을 알 수 없음
      alternative : '50% 또는 30%'처럼 여러 비율 중 선택
      unlinked    : 무엇의 비율인지 알 수 없음 (reason: unlinked / targets_partial / targets_duplicate / relation)
    """
    out = []
    for m in _RATE_TOKEN.finditer(clause):
        tok = m[1]
        before, after = clause[:m.start()], clause[m.end():]
        info = {"text": m[0].strip(), "value": tok, "numerator": None, "denominator": None,
                "role": None, "kind": None, "basis": None, "targets": [], "condition_type": None,
                "range_checked": False, "relation_verified": False,
                "reason": None, "start": m.start(), "clause": clause}
        parsed = _parse_number(tok)  # ① 숫자 표기 형식
        if isinstance(parsed, str):
            info.update(role="invalid", reason=parsed)
        elif _RANGE_BEFORE.search(before) or _RANGE_AFTER.match(after):
            info.update(role="invalid", reason="range")
        elif _SIGN_BEFORE.search(before):
            info.update(role="invalid", reason="negative")
        elif _POINT_AFTER.match(after):
            info.update(role="invalid", reason="point")
        else:
            info["numerator"], info["denominator"] = parsed
            unsure = bool(_BEFORE_UNSURE.search(before) or _AFTER_UNSURE.match(after))
            ctype = _condition_type(before)  # ② 역할 판단
            if _ALT_BEFORE.search(before):
                info.update(role="alternative", reason="multiple")
            elif _RELATION_RATE_WORD.search(before):
                info.update(role="unlinked", reason="relation")
            elif ctype:
                cond_reason = _condition_range_reason(ctype, *parsed)  # ③ 조건 비율 값 범위
                if unsure:
                    info.update(role="uncertain", reason="uncertain", condition_type=ctype)
                elif cond_reason:
                    info.update(role="invalid", reason=cond_reason, condition_type=ctype)
                else:
                    bound = _AFTER_BOUND.match(after) or _AFTER_CAP.match(after)
                    info.update(role="condition", condition_type=ctype, range_checked=ctype != "other",
                                text=info["text"] + (f" {bound[0].strip()}" if bound else ""))
            elif unsure:
                info.update(role="uncertain", reason="uncertain")
            elif _AFTER_BOUND.match(after):
                info.update(role="bound", reason="bound")
            else:
                subj = _rate_subject(before, cost_names)
                range_reason = _support_range_reason(*parsed)  # ③ 지원 비율 후보 값 범위
                if subj["problem"]:
                    info.update(role="unlinked", reason=subj["problem"], targets=subj["targets"])
                elif range_reason:
                    info.update(role="invalid", reason=range_reason)
                else:
                    kind = "cap" if (subj["cap"] or _AFTER_CAP.match(after)) else "fixed"
                    info.update(role="candidate", kind=kind, basis=subj["basis"], targets=subj["targets"],
                                range_checked=True)
        out.append(info)
    # 비율 기호 수와 읽은 비율 수가 다르면 읽지 못한 비율이 있음 → 일부만 읽은 결과를 쓰지 않음
    if len(_RATE_MARK.findall(clause)) != len(out):
        out.append({"text": "", "value": "", "numerator": None, "denominator": None, "role": "invalid",
                    "kind": None, "basis": None, "targets": [], "condition_type": None,
                    "range_checked": False, "relation_verified": False,
                    "reason": "unreadable", "start": -1, "clause": clause})
    return out


# 계산하지 않는 이유의 우선순위 (여러 문제가 함께 있으면 앞의 것을 대표 이유로)
_PROBLEM_ORDER = (("invalid", "rate_invalid"), ("uncertain", "rate_uncertain"), ("alternative", "rate_multiple"),
                  ("bound", "rate_bound"), ("unlinked", "rate_unlinked"))


def clause_rate_candidate(clause: str, cost_names: list[str]) -> dict:
    """구절 하나에서 '지원 비율 후보'를 정합니다. (구절 안의 판단만 함 — 지원 관계 검증은 2단위)

    반환 {candidate, candidates, conditions, problems, reason, needs_targets}
      candidate    : 다음 단계에서 지원 관계를 검증할 후보 하나 (없으면 None)
                     항상 relation_verified False → 그대로는 계산·저장에 쓸 수 없음
      candidates   : 구절의 후보 전부 (위치·근거 보존 — 같은 값이어도 합치지 않음)
      conditions   : 조건 비율 (계산에 쓰지 않고 조건으로만 기록)
      problems     : 문제 비율 (invalid·uncertain·alternative·bound·unlinked)
      reason       : 후보를 정하지 못한 이유 (rate_invalid / rate_uncertain / rate_multiple / rate_bound
                     / rate_unlinked / rate_targets_partial / rate_targets_duplicate / rate_basis) 또는 None
      needs_targets: 대상·구성 항목 검증이 더 필요함
                     (대상 목록이 비어 있음, 또는 전체 기준 — 전체 비용에 들어가는 항목이 원문으로 확인되어야 함)
    - 문제 비율이 하나라도 있으면 정상 후보가 함께 있어도 후보를 정하지 않음
    - 후보가 둘 이상이면 같은 값이라도 rate_multiple (같은 지원금인지는 2단위의 관계 검증 후 판단)
    - 기준이 불명확(unclear)하면 rate_basis
    """
    infos = scan_rates(clause, cost_names)
    result = {"candidate": None, "candidates": [i for i in infos if i["role"] == "candidate"],
              "conditions": [i for i in infos if i["role"] == "condition"],
              "problems": [i for i in infos if i["role"] in ("invalid", "uncertain", "alternative", "bound", "unlinked")],
              "reason": None, "needs_targets": False}
    for role, reason in _PROBLEM_ORDER:
        hit = next((i for i in result["problems"] if i["role"] == role), None)
        if hit:
            if hit["reason"] in ("targets_partial", "targets_duplicate"):
                reason = f"rate_{hit['reason']}"
            result["reason"] = reason
            return result
    if len(result["candidates"]) > 1:
        result["reason"] = "rate_multiple"
        return result
    if not result["candidates"]:
        return result
    cand = result["candidates"][0]
    if cand["basis"] == "unclear":
        result["reason"] = "rate_basis"
        return result
    result["candidate"] = cand
    result["needs_targets"] = (not cand["targets"]) or cand["basis"] == "total"
    return result


# ==========================================
# 3. 비율 계산 · 저장 형식 · 저장값 형식 검사
# ==========================================
# ※ 저장값 형식 검사는 '모양과 숫자 관계'만 확인합니다. 원문 근거·지원 관계 검증을 대신하지 않습니다.

def _valid_fraction(num, den) -> bool:
    """지원 비율 분수가 정상인지: 정수(불리언 아님), 분모는 100·1000·…·1000000 중 하나, 0 < 분자 ≤ 분모"""
    if not (_is_int(num) and _is_int(den)):
        return False
    if den not in tuple(100 * 10 ** k for k in range(5)):
        return False
    return 0 < num <= den


def _rate_amount(cost, rate) -> int | None:
    """[내부 산술 전용] 비용 × 비율 분수를 정확히 계산 (원 단위로 딱 떨어질 때만, 아니면 None — 반올림하지 않음)
    예) 100,000원 × 12.5%(125/1000) = 12,500원 / 55,555원 × 12.5% → None
    - 이 함수는 정수 분수 산술만 합니다. 분자·분모가 정상이라는 것은 지원금이 검증되었다는 뜻이 아닙니다.
    - 실제 사용 경로에서는 저장값 형식 검사(_valid_rate)와 2단위 지원 관계 검증을 먼저 통과한 비율에만 씁니다.
    - 비용이 0 이상 정수가 아니거나 비율 자료가 비정상이면 None"""
    if not isinstance(rate, dict) or not _is_won(cost):
        return None
    num, den = rate.get("numerator"), rate.get("denominator")
    if not _valid_fraction(num, den):
        return None
    prod = cost * num
    if prod % den:
        return None
    return prod // den


_RATE_KEYS = {"text", "value", "numerator", "denominator", "kind", "basis", "targets", "evidence"}


def _valid_rate(rate) -> bool:
    """저장된 지원 비율의 형식 검사 (자료형·분수·표시 글자·대상 목록이 서로 맞아야 함)
    - 칸이 정확히 있어야 함 (누락·추가 칸 차단), 자료형이 정확해야 함 (분자에 true·1.0 같은 값 차단)
    - 분수: 지원 비율 범위 (0 < 분자 ≤ 분모)
    - 표시 값(value)을 다시 읽은 분수 = 저장된 분자·분모, 원문 글자(text) = '값 + % 기호'
    - 대상: 비어 있지 않은 글자 목록, 같은 비용 중복 없음, single은 대상 1개
    ※ 원문에 그 비율이 실제로 있는지·지원 관계가 맞는지는 이 함수가 확인하지 않음 (원문 재검증 단계에서 확인)"""
    if not isinstance(rate, dict) or set(rate) != _RATE_KEYS:
        return False
    if not all(isinstance(rate[k], str) for k in ("text", "value", "evidence", "kind", "basis")):
        return False
    if not rate["evidence"].strip():
        return False
    if not _valid_fraction(rate["numerator"], rate["denominator"]):
        return False
    if _parse_number(rate["value"]) != (rate["numerator"], rate["denominator"]):
        return False
    if not re.fullmatch(re.escape(rate["value"]) + r"\s*(?:%|％|퍼센트)", rate["text"]):
        return False
    if rate["kind"] not in ("fixed", "cap") or rate["basis"] not in ("single", "per_item", "total"):
        return False
    targets = rate["targets"]
    if not isinstance(targets, list) or not targets:
        return False
    if not all(isinstance(t, str) and rules.compact(t) for t in targets):
        return False
    if len({rules.compact(t) for t in targets}) != len(targets):
        return False  # 같은 비용이 두 번
    return not (rate["basis"] == "single" and len(targets) != 1)


def rate_record(info, evidence) -> dict | None:
    """저장·화면용 지원 비율 (승인된 JSON 형식: 실수 없이 정수 분수 + 원문 글자)
    - 2단위에서 지원 관계가 검증된 후보(relation_verified True)만 저장 형식으로 만듦
    - 자료형이 틀리거나(info가 dict가 아님, targets가 목록이 아님 등) 필수 칸이 없거나
      형식 검사를 통과하지 못하면 예외 없이 None"""
    if not isinstance(info, dict) or info.get("role") != "candidate" or info.get("relation_verified") is not True:
        return None
    if not isinstance(info.get("targets"), list) or not isinstance(evidence, str):
        return None
    rec = {
        "text": info.get("text"),               # 원문 글자 그대로 ('12.5%')
        "value": info.get("value"),             # 표시용 정확한 십진 글자 ('12.5')
        "numerator": info.get("numerator"),     # 계산용 정수 분수: 125/1000
        "denominator": info.get("denominator"),
        "kind": info.get("kind"),               # fixed(정률) / cap(최대·이하)
        "basis": info.get("basis"),             # single / per_item / total
        "targets": list(info["targets"]),
        "evidence": evidence,                   # 원문 줄
    }
    return rec if _valid_rate(rec) else None


def condition_rate_record(info, evidence) -> dict | None:
    """저장·화면용 조건 비율: 계산에 쓰지 않고 조건으로만 기록 ('출석률 80% 이상', '중위소득 150% 이하')
    자료형이 틀리거나 필수 칸이 없으면 예외 없이 None (조건 충족 여부는 기록·판단하지 않음)"""
    if not isinstance(info, dict) or info.get("role") != "condition":
        return None
    if info.get("condition_type") not in ("payout", "eligibility", "other"):
        return None
    text = info.get("text")
    if not isinstance(text, str) or not text.strip() or not isinstance(evidence, str) or not evidence.strip():
        return None
    return {"text": text, "type": info["condition_type"], "range_checked": info.get("range_checked") is True,
            "evidence": evidence}


# ==========================================
# 4. (2단위) 지원 대상·제외 항목·조건 및 지원 관계 판단
# ==========================================
# 이 단위는 원문에서 '관계'만 확인합니다. 지원금 배분·차감·합계 같은 금액 계산은 하지 않습니다 (3단위).
# - 구절 단위로 판단: 한 구절의 조건·대상을 다른 구절이나 다른 지원금에 이어 붙이지 않음
# - 구절은 명확한 근거가 있을 때만 지원금에 연결: 그 지원금 금액 구절 / 지원금 이름 전체 / 그 지원금만 있는 지원 문단
#   (지원금이 하나뿐이라는 이유만으로 연결하지 않음)
# - 비용은 '역할'로만 지원 대상이 됨
#     name('응시료 지원금') / direct('교재비를 지원') / list('교재비와 실습비를 지원') / kv('지원 항목: 교재비, 실습비')
#   시점(timing: '수강료 납부 후 환급'), 언급(mention), 신청 안내(notice: '교재비 환급 신청 마감'),
#   불확실 안내(unsure: '교재비 지원 여부는 문의')는 대상이 아님
# - 부정된 지원 서술어('환급하지 않', '전액 지원하지 않')·불확실한 지원 안내('전액 지원 가능 여부')는
#   지원 방식·전액·지원 근거로 쓰지 않음
#   비용에 붙은 부정은 대상 제외 / 범위 부정(전액·비율·금액) / 방식 부정(차감·환급) / 이중 부정으로 나누고,
#   대상 제외 외에는 확인 필요
# - 지원 방식은 방향·순서가 분명할 때만: 선차감('수강료에서 지원금을 차감', '납부 시 차감'),
#   사후 환급('납부 후 환급', '사후 지급'). 단어가 비용 이름에 붙었다는 것만으로 정하지 않음 (계좌 지급은 지급 수단)
# - 전액 지원은 '전액'이 지원 서술어에 바로 붙을 때만 ('전액 납부'는 전액 지원이 아님)
# - 예상 지급 일정은 날짜·기한 하나마다 앞·뒤 조각까지 지급 서술어와의 관계를 따로 확인하고,
#   원문 표현·유형·날짜/기간·기준 사건과 함께 보존
#   (확정일로 바꾸지 않고, 상대 기한은 계산하지 않음. 부정·변경·취소·불확실 표현이 붙은 날짜는 유효한 일정으로 안내하지 않음)
# - 연결되지 않은 자격·지급 조건은 근거와 함께 보존하고, 확정 선차감 계산을 막는 표시(confirmed_blocked)를 남김
# - 확실하지 않으면 issues(확인 필요)에 남기고 relation_verified를 True로 만들지 않음
# - 조건 충족 여부, 심사·지급 진행 상태는 판단하지 않음 (actual_status는 항상 'unknown')

# ----- 금액 항목 분류 -----
_RECEIVE_NAME = re.compile(r"지원|환급|보조|장려|혜택")
_PAY_NAME = re.compile(r"납부|납입|결제|청구|고지|부담")
_TOTAL_WORD = re.compile(r"합계|총액|총합|소계|(?<![가-힣])총(?=\s*[가-힣])|최종")
# 원문이 '납부할 금액'을 직접 적은 이름 (계산의 정답으로 쓰지 않고, 4단위 A안 판단 재료로만 씀)
_STATED_RELATION = re.compile(
    r"(?:차감|지원|공제|환급|감면|할인)\s*(?:금|액)?\s*(?:적용\s*)?(?:후|뒤)\s*(?:실\s*)?(?:납부|납입|결제|부담)"
    r"|실\s*(?:납부|납입|부담)\s*(?:액|금액|금)")
_STATED_BURDEN = re.compile(r"본인\s*부담|자부담|자기\s*부담")
_STATED_NOW = re.compile(r"(?:본인|이번|금회|금번)\s*(?:납부|납입)\s*(?:액|금액)|납부\s*하실\s*금액|내실\s*금액")
# 이름만으로 지원금으로 볼 수 있는 말 ('할인 금액'·'감면액'은 관계가 확인되지 않아 지원금으로 보지 않음)
_SUPPORT_NAME = re.compile(r"지원|환급|보조금|장려금")


def _item_group(name: str, kind) -> tuple:
    """금액 항목 하나의 묶음: (묶음, 세부)
    - 이름의 뜻(받는 돈·내는 돈·합계)과 기존 kind가 충돌하면 정하지 않고 ('unresolved', 'kind_conflict')
    - '합계·총액·소계'만으로 원문 납부액으로 보지 않음
        '납부금 합계'·'총 납부액'                 → ('stated', 'total')  내는 돈 말이 함께 있음
        '지원금 합계'·'환급금 총액'·'지원금 소계' → ('unresolved', 'support_total')  받는 돈의 합계 (납부액 아님)
        '합계'·'총 수강료'                        → ('unresolved', 'total_unclear')  무엇의 합계인지 이름만으로 모름"""
    receive_w, pay_w = bool(_RECEIVE_NAME.search(name)), bool(_PAY_NAME.search(name))
    if _STATED_RELATION.search(name):
        return ("unresolved", "kind_conflict") if kind == "receive" else ("stated", "relation")
    if _STATED_BURDEN.search(name) or _STATED_NOW.search(name):
        if kind == "receive" or receive_w:
            return "unresolved", "kind_conflict"
        return "stated", "burden" if _STATED_BURDEN.search(name) else "now"
    if _TOTAL_WORD.search(name):
        if receive_w and pay_w:
            return "unresolved", "kind_conflict"
        if receive_w:
            return "unresolved", "kind_conflict" if kind == "pay" else "support_total"
        if pay_w:
            return ("unresolved", "kind_conflict") if kind == "receive" else ("stated", "total")
        return "unresolved", "total_unclear"
    if kind == "pay":
        return ("unresolved", "kind_conflict") if receive_w else ("pays", None)
    if kind == "receive" or _SUPPORT_NAME.search(name):
        return ("unresolved", "kind_conflict") if pay_w else ("supports", None)
    return "unresolved", "kind_unclear"


def classify_items(items) -> dict:
    """금액 항목(extract_money_items 결과)을 네 묶음으로 나눕니다. 원래 항목은 바꾸지 않고 복사본에만 표시합니다.
    stated(원문 납부액, stated_kind 칸) / pays(내는 돈) / supports(지원금) / unresolved(확인 필요, reason 칸)"""
    out = {"supports": [], "pays": [], "stated": [], "unresolved": []}
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        it = dict(it)  # 복사본 (원래 분석 결과는 그대로)
        name = it.get("name") if isinstance(it.get("name"), str) else ""
        group, detail = _item_group(name, it.get("kind"))
        if group == "stated":
            it["stated_kind"] = detail
        elif group == "unresolved":
            it["reason"] = detail
        out[group].append(it)
    return out


def _exact_won(amount) -> int | None:
    """금액 글자 → 정확한 원 단위 정수 (반올림하지 않음)
    '500,000원' → 500000, '50만 원' → 500000, '1.5만원' → 15000
    쉼표 자리가 틀림('50,00원'), 원 단위로 안 떨어짐('12.5원', '1.23456만원') → None
    숫자 길이(정수 13자리, 소수 4자리)는 정수로 바꾸기 '전에' 확인 → 비정상적으로 긴 숫자도 예외 없이 None"""
    if not isinstance(amount, str) or len(amount) > 40:
        return None
    m = re.fullmatch(r"([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.([0-9]+))?\s*(만)?\s*원", amount.strip())
    if not m:
        return None
    digits, frac = m[1].replace(",", ""), m[2] or ""
    if len(digits) > 13 or len(frac) > 4:
        return None
    if not m[3]:
        return None if frac else int(digits)
    value = int(digits) * 10000 + (int(frac) * 10 ** (4 - len(frac)) if frac else 0)
    return value if value < 10 ** 13 else None


def _line_ref(sections, section, line) -> list | None:
    """원문 줄 위치 [항목(섹션) 번호, 항목 안 줄 번호]
    그 줄이 원문 전체에서 정확히 한 번만 나오고 그 항목 안에 있을 때만 (아니면 None — 어느 줄인지 단정하지 않음)"""
    if not isinstance(line, str) or not line:
        return None
    hits = [[i, k] for i, s in enumerate(sections) for k, ln in enumerate(s["lines"]) if ln == line]
    return hits[0] if len(hits) == 1 and hits[0][0] == section else None


# 비용 이름에 붙은 1인 기준 표현: '수강료(1인)', '1인당 수강료', '수강료 1인 기준'
_PER_PERSON_LEAD = re.compile(r"^\s*1\s*인\s*당\s*")
_PER_PERSON_TAIL = re.compile(r"\s*\(?\s*1\s*인\s*(?:당|기준)?\s*\)?\s*$")
# 기간·횟수 단위 금액 조건 (money_conditions 결과를 공백 없이 비교)
_PERIOD_CONDS = ("월", "매월", "월별", "회당", "1회")


def _cost_ref(name: str) -> str | None:
    """납부 항목 이름 → 구절에서 찾을 비용 이름 ('수강료 납부 금액' → '수강료', '수강료(1인)' → '수강료')
    구체적인 비용 이름이 아니면 None"""
    if not rules.concrete_pay_name(name):
        return None
    core = _PER_PERSON_TAIL.sub("", _PER_PERSON_LEAD.sub("", rules._name_core(name))).strip()
    return core if core and rules.concrete_pay_name(core) else None


# ----- 구절 나누기 -----
# 문장 끝: 마침표·느낌표·물음표(뒤에 공백이나 줄 끝) / 세미콜론. 숫자 뒤 점('1.' '12.5')은 문장 끝이 아님
_SENT_CUT = re.compile(r"(?<![0-9])[.。!?](?=\s|$)|[;；]")
# 서술어로 끝나는 연결 어미 후보: '아니며', '지원하지만', '제외하고', '지원하지 않고', '대상이 아니고'
# (조건 어미 '시·경우·면'은 없음. 후보일 뿐이고 split_clauses의 조건을 모두 통과해야 나눔)
_COORD_CUT = re.compile(r"(?:(?<=[가-힣])(?:이며|며|지만|으나|(?:하|되|있|없|받|주|내)고)|(?:않|아니)고)"
                        r"\s*[,，]?(?=\s)")
# 연결 어미 왼쪽이 '뜻이 끝난 구절'인지 확인하는 서술어 ('출석률 80% 이상이며'는 서술어가 없어 나누지 않음)
_PREDICATE = re.compile(r"지원|환급|보조|차감|공제|지급|납부|부담|제외|않|없|불가|아니|아님|아닙")


def _keeps_meaning(body: str, parts: list) -> bool:
    """나눈 뒤에도 부정·조건·금액·비율 표현의 개수가 그대로인지 (표현이 잘려 뜻이 바뀌지 않았는지)
    ※ 글자를 이어 붙여 원문과 같은지만으로는 뜻이 보존되었다고 보지 않음"""
    for pat in (_NEG, _NEG_ANY, _NEG_PRED, _COND_MARK, rules.MONEY_RE, _RATE_MARK):
        if sum(len(pat.findall(p)) for p in parts) != len(pat.findall(body)):
            return False
    return True


def split_clauses(line, cost_names=None) -> list[dict]:
    """원문 줄 하나를 뜻이 갈리는 구절로 나눕니다. 반환: [{text, start}] (start는 원문 줄 안의 위치)
    - 문장 끝(. ! ? ;)에서 나눔. 숫자 사이 점·쉼표(12.5%, 500,000원)는 나누지 않음
    - 연결 어미('아니며', '않고', '지만' 등)에서는 아래를 '모두' 만족할 때만 나눔
        ① 왼쪽에 지원·부정 같은 서술어가 있음  ② 왼쪽에 조건 표시(시·경우·면 등)가 없음 (조건과 결과 분리 방지)
        ③ 양쪽에 각자의 비용 이름이 있음 (서로 다른 비용의 지원 방식이 섞이지 않게 나눌 때만)
      예) '교재비는 지원 대상이 아니며 실습비만 지원합니다' → '교재비는 지원 대상이 아니며' / '실습비만 지원합니다.'
          '교재비는 환급하지 않고 실습비는 지원합니다'     → '교재비는 환급하지 않고' / '실습비는 지원합니다.'
          '출석률 미달 시 교재비는 지원하지 않고 실습비는 지원' → 나누지 않음 (조건이 어디까지인지 모름)
    - 쉼표에서는 나누지 않음 (금액 쉼표·비용 목록·'… 이상 시, …' 조건 보존)
    - 나눈 조각을 이으면 원문 줄과 같아야 하고, 부정·조건·금액·비율 표현 개수도 같아야 함
      (연결 어미 분리가 이를 어기면 문장 끝에서만 나누고, 그래도 어기면 줄 전체를 한 구절로)
    - 목록 기호('- ', '1. ')는 구절에 넣지 않음"""
    if not isinstance(line, str) or not line.strip():
        return []
    body = rules.item_text(line)
    off = len(line) - len(body) if body and line.endswith(body) else 0
    body = line[off:]
    names = [n for n in (cost_names or []) if isinstance(n, str)]
    sent = {m.end() for m in _SENT_CUT.finditer(body)}
    cuts = set(sent)
    for m in _COORD_CUT.finditer(body):
        prev = max([0] + [c for c in cuts if c <= m.start()])
        nxt = min([len(body)] + [c for c in sent if c > m.end()])
        left, right = body[prev:m.end()], body[m.end():nxt]
        if (_PREDICATE.search(left) and not _COND_MARK.search(left)
                and names and _cost_hits(left, names) and _cost_hits(right, names)):
            cuts.add(m.end())
    bounds, parts = [0, len(body)], [body]
    for cand in (cuts, sent):
        b = [0] + sorted(c for c in cand if 0 < c < len(body)) + [len(body)]
        p = [body[x:y] for x, y in zip(b, b[1:])]
        if line[:off] + "".join(p) == line and _keeps_meaning(body, p):
            bounds, parts = b, p
            break
    out = []
    for a, part in zip(bounds, parts):
        if part.strip():
            out.append({"text": part.strip(), "start": off + a + len(part) - len(part.lstrip())})
    return out


# ----- 구절 속 비용 이름과 역할 -----
# 비용 이름 바로 뒤에 올 수 있는 말 ('교재비용'의 '교재비'처럼 다른 낱말의 일부는 비용 이름으로 보지 않음)
_COST_FOLLOW = r"(?=$|[^가-힣]|은|는|이|가|을|를|의|와|과|도|만|에|로|으로|및|중|지원|환급|보조|장려|전액|각)"
# 비용 이름 목록의 연결 ('교재비와 실습비', '교재비, 실습비', '교재비·실습비')
_LIST_JOIN = re.compile(r"^\s*(?:와|과|및|그리고|[,，·/])\s*$")
# 비용 바로 뒤에서 지원 서술어로 이어짐 (verb 묶음 = 지원 서술어, 일치한 끝 = 서술어 끝)
#  '교재비를 지원', '교재비만 지원', '응시료의 50% 환급', '교재비의 30%를 납부 후 환급', '교재비는 30,000원까지 지원'
_DIRECT_TAIL = re.compile(
    r"^\s*(?:은|는|이|가|을|를|의|도|만|에\s*대해서?|에\s*대한|에\s*한해|에\s*한하여)?\s*"
    r"(?:(?:금액|비용|전액|일부|전부|모두|각각|각|전체|합계|총액|최대|최고|까지|이내|이하|의|을|를|은|는|만|도"
    r"|(?:납부|결제)\s*(?:후|뒤|시)"
    r"|[0-9][0-9.,]*\s*(?:%|％|퍼센트)|[0-9][0-9,]*\s*(?:만\s*)?원)\s*)*"
    r"(?P<verb>지원|환급|보조|차감|공제)")
# 비용'에서' 지원금(또는 지원 비율)을 뺌: 선차감 방향이 분명한 형식
#  '수강료에서 지원금을 차감', '수강료에서 지원액 공제', '수강료에서 50%를 차감'
#  ('수강료에서 차감'처럼 무엇을 빼는지 없으면 이 형식이 아님)
_FROM_TAIL = re.compile(
    r"^\s*에서\s*(?:(?:지원금|지원액|보조금|장려금|지원\s*금액|[0-9][0-9.,]*\s*(?:%|％|퍼센트))\s*(?:을|를|만큼)?\s*)+"
    r"(?P<verb>차감|공제)")
# [수정 2단계 B] 지원금이 주어인 차감 '예정' 형식: '수강료 지원금(100,000원)은 (추후) 수강료에서 차감될 예정'
#  바로 앞 주어가 '같은 비용 이름 + 지원금(+금액) + 은·는·이·가'이면 빼는 대상이 그 지원금임이 원문에 분명함
#  - 차감 예정 표현이 바로 뒤에 있을 때만 → 항상 '차감 예정' 조건과 함께 기록되어 확정 금액이 되지 않음
#  - 현재형·완료형·부정형, 이름이 다른 비용, 일반 이름('지원금은…'), '추후' 밖의 시기 말은 해당 없음
_SUPPORT_TOPIC = re.compile(r"\s*(?:지원금|지원액|보조금|장려금)\s*(?:[0-9][0-9,]*\s*(?:만\s*)?원\s*)?"
                            r"(?:은|는|이|가)\s*(?:추후\s*)?")
_FROM_PLANNED = re.compile(r"^\s*에서\s*(?P<verb>차감|공제)(?=\s*(?:처리)?\s*(?:될|할|하실|받을)?\s*예정)")
# 지원 서술어 바로 뒤의 부정: '지원하지 않', '지원 대상이 아니·아닙·아닌', '지원에서 제외', '지원 불가', '환급할 수 없'
_VERB_NEG = re.compile(
    r"^\s*(?:을|를|이|가|은|는)?\s*(?:(?:하|되|해|해\s*드리|받)\s*지\s*(?:않|못)|(?:할|될|받을)\s*수\s*없"
    r"|대상\s*(?:이|가)?\s*(?:아니|아님|아닙|아닌)|(?:대상\s*)?(?:에서\s*)?제외|불가)")
# 지원 서술어 바로 뒤가 신청 안내: '교재비 환급 신청 마감', '환급 접수', '지원 신청 방법' → 대상·방식 근거가 아님
_NOTICE_AFTER = re.compile(r"^\s*(?:금)?\s*(?:신청|접수|마감|기한|서류|방법|절차|안내|계좌)")
# 지원 서술어 바로 뒤가 불확실 표현: '지원 가능 여부', '지원이 가능한지', '지원 대상인지', '지급 여부'
#  → 지원이 확정된 것이 아님 (대상·전액·방식·지급 일정 근거로 쓰지 않음)
_UNSURE_BODY = (r"(?:이|가|은|는|을|를)?\s*(?:(?:가능|대상)\s*(?:이|가)?\s*)?"
                r"(?:여부|가능성|한지|인지|할지|될지|되는지|하는지|받을\s*수\s*있는지)")
_UNSURE_AFTER = re.compile(r"^\s*" + _UNSURE_BODY)
# 부정·제외 표현 바로 뒤의 또 다른 부정 = 이중 부정 ('제외하지 않습니다', '대상이 아닌 것은 아닙니다')
#  → 대상인지 제외인지 단정하지 않음
_DOUBLE_NEG = re.compile(r"^\s*(?:하|되|시키|된|한|인|는|은)?\s*"
                         r"(?:지\s*(?:않|못)|것\s*(?:은|이)?\s*(?:아니|아닙|아님)|수\s*(?:는\s*)?없)")
# 부정된 지원 서술어 '앞'의 범위 표현: 있으면 대상 제외가 아니라 범위 부정 ('교재비는 전액 지원하지 않습니다')
#  금액 단위 '원'은 숫자와 붙은 경우만 ('지원'의 '원'과 구분). 서술어 자체는 검사하지 않음
_SCOPE_WORD = re.compile(r"전액|전부|모두|전체|일부|최대|최고|각각|까지|이내|이하|%|％|퍼센트"
                         r"|[0-9][0-9,]*\s*(?:만\s*)?원")
# 지원 '방식' 서술어 (부정되면 방식 부정인지 대상 제외인지 단정하지 않음)
_METHOD_VERBS = ("차감", "공제", "환급")
# 비용 바로 뒤의 제외 표현: '교재비는 제외', '교재비를 제외한', '교재비는 지원 대상에서 제외'
_EXCL_TAIL = re.compile(r"^\s*(?:은|는|이|가|을|를)?\s*(?:지원\s*)?(?:대상\s*)?(?:에서\s*)?제외")
# 비용이 '때'로만 쓰임 (조사 없이 또는 을·를): '수강료 납부 후', '수강료를 납부하신 후', '수강료 결제 시'
_TIMING_TAIL = re.compile(
    r"^\s*(?:을|를)?\s*(?:납부|결제|납입|완납|지불)\s*(?:을|를)?\s*(?:완료)?\s*(?:한|하신|하고|된|하여)?\s*"
    r"(?:후|뒤|이후|다음|시|때|하면|하시면|되면)")
# '지원 항목: 교재비, 실습비'처럼 지원 대상을 이름·값으로 적은 줄 (값이 비용 이름 목록일 때만 kv 역할)
_KV_TARGET = re.compile(r"^\s*(?:[-•·*▪◦]\s*)?지원\s*(?:대상\s*)?(?:비용|항목|범위)\s*[:：]")
_LIST_SPLIT = re.compile(r"\s*(?:[,，·/]|(?<![가-힣])및(?![가-힣])|그리고)\s*|(?<=[가-힣])(?:와|과)\s+")
# 지원금 이름 끝의 지원 말: '응시료 지원금'의 '지원금'
_SUPPORT_SUFFIX = re.compile(r"\s*(?:지원금|지원액|지원|환급금|환급액|환급|보조금|장려금)\s*$")
# 지원 대상으로 인정하는 역할
_TARGET_ROLES = ("name", "direct", "list", "kv")


def _clean_cost_list(value: str, cost_names: list) -> list | None:
    """글 전체가 '비용 이름 목록'일 때만 그 이름들 ('교재비, 실습비', '교재비와 실습비(전액)')
    다른 말이 섞이면 None ('수강료 납부 후 교재비', '교재비 등', '교재비(본인 부담)')"""
    keys = {rules.compact(n): n for n in cost_names if isinstance(n, str) and rules.compact(n)}
    pieces = [p for p in _LIST_SPLIT.split(value.strip().rstrip(".。")) if p and p.strip()]
    out = []
    for p in pieces:
        k = rules.compact(re.sub(r"\(?\s*전액\s*\)?\s*$", "", p.strip()))
        if k not in keys:
            return None
        out.append(keys[k])
    return out or None


def _name_targets(name, cost_names: list) -> list:
    """지원금 이름 자체가 대상 비용을 밝힌 경우 (name 역할): '응시료 지원금' → ['응시료']
    이름에서 지원 말을 뗀 나머지가 정확히 비용 이름 목록일 때만 ('교육비 지원금'은 교육비가 납부 항목이 아니면 없음)"""
    if not isinstance(name, str):
        return []
    m = _SUPPORT_SUFFIX.search(name)
    if not m or not name[:m.start()].strip():
        return []
    return _clean_cost_list(name[:m.start()], cost_names) or []


def _cost_hits(text: str, cost_names: list) -> list:
    """구절 속 비용 이름 위치 (긴 이름 우선, 낱말 경계 확인): [{name, start, end}]"""
    names = sorted((n for n in _uniq(cost_names) if isinstance(n, str) and rules.compact(n)),
                   key=lambda n: len(rules.compact(n)), reverse=True)
    taken, hits = [], []
    for n in names:
        for m in re.finditer(r"(?<![가-힣])" + _name_pattern(n) + _COST_FOLLOW, text):
            if any(m.start() < e and s < m.end() for s, e in taken):
                continue  # 더 긴 이름에 이미 포함된 자리 ('신청 수수료' 안의 '수수료')
            taken.append((m.start(), m.end()))
            hits.append({"name": n, "start": m.start(), "end": m.end()})
    return sorted(hits, key=lambda h: h["start"])


def _subject_from_planned(text: str, chains: list, ci: int):
    """[수정 2단계 B] '수강료 지원금 100,000원은 수강료에서 차감될 예정' 형식이면 일치 결과(verb 묶음 포함), 아니면 None
    ① 바로 앞 목록과 이 목록이 각각 비용 이름 하나이고 두 이름이 같음
    ② 두 이름 사이가 '지원금(+금액)+은·는·이·가(+추후)'뿐 — 그 지원금이 문장의 주어
    ③ 이 이름 바로 뒤가 '에서 차감·공제' + 차감 예정 표현
    ④ 구절에 부정·불확실·취소·다른 시기 표현이 없음 (줄 전체 검사는 _clause_flags의 planned_unclear가 함께 함)"""
    if ci == 0 or len(chains[ci]) != 1 or len(chains[ci - 1]) != 1:
        return None
    prev, cur = chains[ci - 1][0], chains[ci][0]
    if prev["name"] != cur["name"] or not _SUPPORT_TOPIC.fullmatch(text[prev["end"]:cur["start"]]):
        return None
    if _plan_doubt(text, text):
        return None
    return _FROM_PLANNED.match(text[cur["end"]:])


def _cost_roles(text: str, cost_names: list, kv_from: int | None = None) -> tuple:
    """구절 속 비용 이름마다 역할을 붙입니다. 반환: (역할 목록, kv_unclear)
    역할: [{name, start, role, chain, verb, deduct_from}]
      role : direct / list / kv (지원 대상) / timing (시점) / mention (그냥 언급)
             notice     (신청 안내: '교재비 환급 신청 마감' — 대상·방식 근거가 아님)
             unsure     (불확실 안내: '교재비 지원 여부는 문의', '교재비 전액 지원 가능 여부' — 대상 근거가 아님)
             excluded   (부정이 그 비용에 붙음: '교재비는 지원하지 않', '교재비는 지원 대상이 아닙니다', '교재비를 제외한')
             neg_scope  (범위가 부정됨: '교재비는 전액 지원하지 않습니다' — 일부 지원 가능성 → 제외로 보지 않음)
             method_neg (방식이 부정됨: '교재비는 환급하지 않고' — 방식 부정인지 대상 제외인지 모름)
             double_neg (이중 부정: '교재비를 제외하지 않습니다', '지원 대상이 아닌 것은 아닙니다' — 단정하지 않음)
             deduct_object (그 비용을 차감·공제: '교재비를 차감' — 무엇에서 빼는지 몰라 방향 확인 필요, 대상 아님)
      chain: 같은 목록으로 묶인 이름은 같은 번호
      verb : 지원 대상 역할일 때 그 비용에 붙은 지원 서술어
      deduct_from: '수강료에서 지원금을 차감'처럼 그 비용에서 지원금을 빼는 형식 (선차감 방향이 분명함)
    kv_from   : '지원 항목:' 쌍점 뒤 위치 (구절 기준)
    kv_unclear: kv 값이 비용 이름 목록이 아님 → 그 비용들은 대상으로 보지 않고 확인 필요"""
    chains = []
    for h in _cost_hits(text, cost_names):
        if chains and _LIST_JOIN.match(text[chains[-1][-1]["end"]:h["start"]]):
            chains[-1].append(h)
        else:
            chains.append([h])
    kv_names = _clean_cost_list(text[max(kv_from, 0):], cost_names) if kv_from is not None else None
    kv_unclear, out = False, []
    for ci, ch in enumerate(chains):
        tail = text[ch[-1]["end"]:]  # 목록의 마지막 이름 뒤의 말로 목록 전체의 역할을 정함
        # 비용'에서' 지원금을 뺌 — 목적어 형식(_FROM_TAIL) 또는 지원금이 주어인 차감 예정 형식(수정 2단계 B)
        from_form = _FROM_TAIL.match(tail) or _subject_from_planned(text, chains, ci)
        direct = from_form or _DIRECT_TAIL.match(tail)
        excl = _EXCL_TAIL.match(tail)
        vneg = _VERB_NEG.match(tail[direct.end():]) if direct else None
        verb = None
        if _TIMING_TAIL.match(tail):
            role = "timing"
        elif kv_from is not None and ch[0]["start"] >= kv_from:
            role = "kv" if kv_names else "mention"
            kv_unclear = kv_unclear or not kv_names
        elif excl:
            role = "double_neg" if _DOUBLE_NEG.match(tail[excl.end():]) else "excluded"
        elif vneg:
            pre = tail[:direct.start("verb")]  # 서술어 앞부분만 범위 표현 검사 ('지원'의 '원' 제외)
            if _DOUBLE_NEG.match(tail[direct.end() + vneg.end():]):
                role = "double_neg"
            elif _SCOPE_WORD.search(pre):
                role = "neg_scope"
            elif direct["verb"] in _METHOD_VERBS:
                role = "method_neg"
            else:
                role = "excluded"
        elif direct and _NOTICE_AFTER.match(tail[direct.end():]):
            role = "notice"
        elif direct and _UNSURE_AFTER.match(tail[direct.end():]):
            role = "unsure"
        elif direct and not from_form and direct["verb"] in ("차감", "공제"):
            role = "deduct_object"
        elif direct:
            role, verb = ("list" if len(ch) > 1 else "direct"), direct["verb"]
        else:
            role = "mention"
        out += [{"name": h["name"], "start": h["start"], "role": role, "chain": ci, "verb": verb,
                 "deduct_from": bool(from_form) and role in ("direct", "list")} for h in ch]
    return out, kv_unclear


# ----- 구절 표시 (구절 안에 어떤 관계 표현이 있는지) -----
# 지원 부정: '지원하지 않습니다', '지원되지 않음', '지원 대상이 아닙니다', '제외', '지원 불가', '환급할 수 없'
_NEG = re.compile(
    r"(?:지원|환급|보조|차감|공제|지급|포함|해당)\s*(?:이|가|은|는|에)?\s*(?:하|되|해)?\s*지\s*(?:않|못)"
    r"|(?:지원|환급|보조|차감|공제|지급)\s*(?:할|될|받을)\s*수\s*없"
    r"|(?:대상|해당|포함)\s*(?:이|가|에)?\s*(?:아니|아님|아닙|아닌)"
    r"|제외|미지원|비대상|불가")
# 부정된 지원 서술어 (앞의 범위 말 포함): 긍정 근거를 찾을 때 이 부분을 가림
#  '전액 지원하지 않', '환급하지 않', '차감하지 않', '지원 대상이 아니', '지원에서 제외', '환급할 수 없'
_NEG_PRED = re.compile(
    r"(?:(?:전액|전부|모두|일부)\s*)?(?:지원|환급|보조|차감|공제|지급)\s*(?:이|가|은|는|에)?\s*"
    r"(?:(?:하|되|해|해\s*드리|받)\s*지\s*(?:않|못)|(?:할|될|받을)\s*수\s*없"
    r"|대상\s*(?:이|가)?\s*(?:아니|아님|아닙|아닌)|(?:대상\s*)?(?:에서\s*)?제외|불가)")
# 신청 안내 (실제 지원 방식·지급 일정이 아님): '환급 신청 마감', '지급 신청서', '환급 계좌', '지원금 신청 방법'
#  방식·전액·지급 일정 근거를 찾을 때 이 부분을 가림
_APPLY_NOTICE = re.compile(r"(?:차감|공제|환급|지급|입금|지원)\s*(?:금)?\s*(?:신청|접수|마감|기한|서류|방법|절차|안내|계좌)")
# 불확실한 지원 안내 (앞의 범위 말 포함): '전액 지원 가능 여부', '지원이 가능한지', '지급 여부'
#  긍정 근거(지원 여부·방식·전액·지급 일정)를 찾을 때 이 부분을 가림 → 확정 근거로 쓰지 않고 확인 필요
_UNSURE_PRED = re.compile(r"(?:(?:전액|전부|일부)\s*)?(?:지원|환급|보조|차감|공제|지급)\s*" + _UNSURE_BODY + r"|(?:차감|공제)\s*(?:이|가)?\s*(?:될|할)\s*수\s*(?:도\s*)?있")  # [C-D2 A1-4] '차감될 수 있습니다'처럼 가능성만 말하는 차감 → 확인 필요
# 위 형식이 아닌 부정 표현 ('조건 없이', '실비가 아닌' 등) → 뜻을 단정하지 않고 확인 필요
_NEG_ANY = re.compile(r"않|아니|아님|아닙|아닌|없|불가|(?<![가-힣])못")
# 조건 표시: '…경우', '… 미달 시', '수료 시', '…하면', '…에 한하여', '단,', '다만' ('오후 6시'의 시는 제외)
_COND_MARK = re.compile(
    r"경우|(?:이상|이하|미만|초과|미달|완료|수료|이수|합격|선정|제출|참여|출석)\s*시(?![가-힣])"
    r"|(?<![가-힣0-9])(?:시|때)(?![가-힣])|(?:하|되|이|으|않으)면(?![가-힣])"
    r"|조건|한하여|한해|한함|(?<![가-힣])단(?=[\s,，])|다만")
# 지급 조건 (충족 여부를 알 수 없음): 심사·선정·수료·출석·증빙·정산·예산 소진 등 ('신청 수수료'의 '수료'는 제외)
_PAYOUT_COND = re.compile(r"심사|선정|(?<!수)수료|이수|출석|합격|미달|증빙|(?<![가-힣])정산(?!\s*보험료)"
                          r"|예산\s*(?:소진|범위)|선착순|확인\s*후")
# 필수·한정 조건: '증빙 서류 제출 필수', '수료자에 한함'
_REQUIRED = re.compile(r"필수|반드시|한함|한하여|한해|한정")
# 중복 지원 제한 (충족 여부를 알 수 없음). 바로 뒤의 '불가·되지 않음'까지 한 덩어리로 봄
_DUP = re.compile(
    r"중복\s*(?:지원|수혜|참여|신청|수급)\s*(?:은|는|이|가|을|를)?\s*"
    r"(?:(?:불가|금지|제한|안\s*됨|(?:되|하|받)\s*지\s*않|할\s*수\s*없|없)[가-힣]*)?"
    r"|(?:타|다른)\s*(?:사업|기관|지원)")
# 선택·해당자 조건
_OPTIONAL_COND = re.compile(r"선택\s*(?:사항|신청|항목|시)|희망자|해당자\s*(?:만|에\s*한)|신청자\s*(?:만|에\s*한)"
                            r"|원하는\s*경우")
# 비용 한도 '긍정 근거' 형식: 지원금이 실제 비용을 넘지 않는다는 뜻
#  일치한 부분 '밖'에 부정 표현이 하나라도 있으면 한도로 인정하지 않음 (_make_clause에서 확인)
#  → '실제 납부 금액 범위 내에서 지원하지 않습니다', '실제 납부 금액까지 지원하지 않습니다', '실비로 지원할 수 없습니다'는 불인정
_LIMIT_COST = r"(?:(?:실제\s*)?(?:납부|지출|부담|결제)\s*(?:한\s*)?(?:금액|비용|액)|실제\s*(?:금액|비용))"
_LIMIT_OK = re.compile(
    _LIMIT_COST + r"\s*(?:을|를)?\s*(?:초과|넘)\s*(?:하여|해서|하는|는)?\s*(?:금액|부분)?\s*(?:은|는)?\s*"
    r"(?:지원|환급|지급)\s*(?:하|되)\s*지\s*않"                                   # '…을 초과하여 지원하지 않'
    r"|" + _LIMIT_COST + r"\s*(?:을|를)?\s*(?:초과|넘)\s*(?:할|을)\s*수\s*없"        # '…을 초과할 수 없'
    r"|" + _LIMIT_COST + r"\s*(?:의)?\s*(?:범위|한도)\s*(?:내|안|이내)\s*(?:에서)?\s*(?:지원|환급|지급)"
    r"|" + _LIMIT_COST + r"\s*(?:까지|이내로|이내에서|만큼만?)\s*(?:지원|환급|지급)"
    r"|(?<![가-힣])실비\s*(?:로|만|를|만큼)?\s*(?:지원|환급|지급)")                  # '실비로 지원'
# 비용 한도와 관련된 말 — 인정된 형식 밖에 남아 있으면 한도로 보지 않고 확인 필요
#  ('실제 납부 금액을 초과하여 지원합니다', '실비가 아닌 정액 지원')
_LIMIT_WORD = re.compile(r"실비|실제\s*(?:납부|지출|부담|결제)?\s*(?:한\s*)?(?:금액|비용)"
                         r"|(?:금액|비용)\s*(?:을|를)?\s*(?:초과|넘)|(?:금액|비용)\s*(?:의)?\s*(?:범위|한도)")
# 본인 부담: 지원이 아니라 사용자가 내는 돈
_SELF = re.compile(r"본인\s*(?:이\s*)?(?:부담|납부|지불)|자부담|자비|개인\s*부담")
# 할인·감면: 지원과 관계가 확인되지 않음 (지원으로 계산하지 않음)
_DISCOUNT = re.compile(r"할인|감면")
# 지원 서술어
_POSITIVE = re.compile(r"지원|환급|보조|차감|공제|지급")
# 전액 '지원': '전액'이 지원 서술어에 바로 붙을 때만 ('전액 지원', '전액 환급', '전액 차감')
#  '전액 납부 후 일부 환급'의 '전액'은 납부에 붙은 말 → 전액 지원 아님
#  ('전액 지원 가능 여부'처럼 불확실한 안내는 method_text에서 이미 가려져 있음)
_FULL_SUPPORT = re.compile(r"전액\s*(?:을|를)?\s*(?:지원|환급|보조|차감|공제)")
# 일부 지원: 금액·비율이 함께 없으면 지원 범위를 알 수 없음
_PARTIAL = re.compile(r"일부\s*(?:만|를|을)?\s*(?:지원|환급|보조|차감|공제)")
# 지원 방식 '말' (있다는 것만으로 방식을 정하지 않음 — _apply_clause에서 방향·순서를 확인)
_DEDUCT_CUE = re.compile(r"차감|공제|감액")
_REIMB_CUE = re.compile(r"환급|사후\s*(?:지원|지급|정산)|돌려\s*(?:드|받)")
# 지급 순서가 분명한 표현 (같은 구절에 지원 대상 비용이 있을 때만 방식 근거로 씀)
#  선차감: '납부 시 차감', '결제할 때 공제', '선차감' / 사후 환급: '납부 후 환급', '결제 후 지급', '사후 정산'
_ORDER_DEDUCT = re.compile(r"(?:납부|결제|청구|고지)\s*(?:시|할\s*때|하실\s*때|전)\s*(?:[^\s.]+\s*){0,3}?(?:차감|공제)"
                           r"|선\s*차감")
# 차감 '예정' (아직 적용되지 않은 선차감): '납부 전 차감 예정', '차감될 예정', '공제 처리 예정'
#  → 차감 관계는 원문 근거로 남기되 '조건이 붙은 지원금'으로 기록 (이미 차감된 금액으로 확정하지 않음)
#  차감·공제 말에만 반응 — '환급 예정'·'지급 예정'·'지급 예정일'·'납부 예정일'은 해당 없음
_PLANNED_DEDUCT = re.compile(r"(?:차감|공제)\s*(?:처리)?\s*(?:될|할|하실|받을)?\s*예정")
# [수정 2단계 A] 명사형 어순 '예정된 차감'·'예정된 공제'·'예정인 차감' (T21, a07)
#  '예정'이 '차감·공제'를 바로 꾸밀 때만 ('지급 예정된 지원금'·'환급 예정'은 해당 없음)
_PLANNED_DEDUCT_NOUN = re.compile(r"예정\s*(?:된|인)\s*(?:차감|공제)")
# [수정 2단계 A] 차감 예정을 불확실하게 만드는 말 — 가리기 전 원문 '줄 전체'에서 찾음
#  ('문의'는 넣지 않음: '자세한 사항은 문의' 같은 일반 안내로 정상 서류를 막지 않기 위해, '차감 여부는 문의'는 '여부'로 잡힘)
_PLANNED_UNSURE = re.compile(r"여부|미정|미확정|불확실|가능성|변경될\s*수|변동될\s*수|달라질\s*수|취소|철회|보류")
# [수정 2단계 A·B] 다른 시기 표현
#  _OTHER_PERIOD: 다른 달·회차 ('다음 달', '익월', '다음 학기') — '이번 달'이 함께 있어도 다른 시기로 봄
#  _MONTH_REF   : 특정 달의 고지·청구분 ('1월분', '12월 고지') — 이번 고지 달과 비교하지 않으므로 항상 시기 확인 필요
#  _BILL_REF    : 달 없는 '고지분'·'청구분' — 바로 앞에 '이번 달·당월·금월·이달'이 붙은 경우만 이번 시기
#                 (줄 어딘가의 '이번 달'이라는 말만으로는 통과시키지 않음)
_OTHER_PERIOD = re.compile(r"다음\s*(?:달|월|회차|학기|분기|기수|번)|익월|차월|내년|차기")
_MONTH_REF = re.compile(r"(?<![0-9])[0-9]{1,2}\s*월\s*(?:분|고지|청구)")
_BILL_REF = re.compile(r"고지분|청구분")
_THIS_BILL = re.compile(r"(?:이번\s*달|당월|금월|이달)\s*(?:의\s*)?(?:고지분|청구분)")
# 연결되지 않은 줄의 '적용 시기' 안내 ('다음 달부터 반영됩니다')
_PERIOD_APPLY = re.compile(r"적용|반영")


def _planned_any(text) -> bool:
    """차감 예정 표현(동사형 '차감 예정'·'차감될 예정' / 명사형 '예정된 차감')이 있는지 — 확정 여부와 관계없이"""
    return isinstance(text, str) and bool(_PLANNED_DEDUCT.search(text) or _PLANNED_DEDUCT_NOUN.search(text))


def _period_hit(text):
    """다른 시기이거나 이번 시기로 확인할 수 없는 시기 표현의 첫 위치 (글 안의 위치, 없으면 None)
    다른 달·회차 / 특정 달 고지·청구분 / '이번 달' 등이 바로 앞에 붙지 않은 '고지분·청구분'"""
    if not isinstance(text, str):
        return None
    this = [(m.start(), m.end()) for m in _THIS_BILL.finditer(text)]
    hits = ([m.start() for m in _OTHER_PERIOD.finditer(text)] + [m.start() for m in _MONTH_REF.finditer(text)]
            + [m.start() for m in _BILL_REF.finditer(text) if not any(a <= m.start() < b for a, b in this)])
    return min(hits) if hits else None


def _period_unclear(text) -> bool:
    """다른 달·회차에 적용되거나, 이번 시기로 확인할 수 없는 시기 표현이 있는지 (혼합 표현이면 확인 필요)"""
    return _period_hit(text) is not None


def _plan_doubt(clause_rest, line) -> bool:
    """차감 예정을 '이번 납부의 예정'으로 볼 수 없게 하는 말 (모두 가리기 전 글에서 찾음)
    구절의 부정 표현(비용 한도·중복 제한만 가린 rest) / 줄 전체의 불확실·취소 말 / 줄 전체의 시기 표현"""
    return bool(_NEG_ANY.search(clause_rest or "") or _PLANNED_UNSURE.search(line or "") or _period_unclear(line))
_ORDER_REIMB = re.compile(r"(?:납부|결제)\s*(?:를|을)?\s*(?:완료)?\s*(?:한|하신|된)?\s*(?:후|뒤|이후)\s*"
                          r"(?:[^\s.]+\s*){0,3}?(?:환급|지급|지원)|사후\s*(?:지원|지급|정산|환급)")
# 지원금'에서' 빼는 형식: 방향이 반대 ('지원금에서 수강료를 차감') → 선차감으로 보지 않음
_REVERSE_FROM = re.compile(r"(?:지원금|지원액|보조금|장려금)\s*에서")
# 지급 수단 (방식 근거가 아님): '계좌로 지급', '계좌에 입금', '입금'
_ACCOUNT_PAY = re.compile(r"계좌\s*(?:로|에|를\s*통해)?\s*(?:지급|입금|이체)|(?<![가-힣])입금")
# 사람(대상) 표현: '만 19세', '청년', '수급자' 등
_PERSON = re.compile(r"(?<![0-9])[0-9]{1,3}\s*세|청년|학생|가구|세대|수급자|차상위|대상자|신청자|참여자|수강생|수료자"
                     r"|외국인")
_BOUND = re.compile(r"이상|이하|미만|초과")
# 1인 기준 표현 (구절 단위 — 같은 줄·구절에 있다는 것만으로 지원금 적용 범위를 정하지 않음)
_PER_PERSON = re.compile(r"1\s*인\s*당|(?<![가-힣0-9])인당|1\s*인\s*기준|\(\s*1\s*인\s*\)")
_PAY_ACT = re.compile(r"납부|납입|결제")
# 반복 표시 ('위 지원금', '상기 지원') — 같은 지원금인지는 3단위에서 엄격하게 판단
_REPEAT = re.compile(r"(?<![가-힣])(?:위|상기|앞의)\s*(?:지원|금액)")
# 지원 관계와 관련된 말
_RELATION_WORD = re.compile(r"지원|환급|보조|장려|차감|공제|지급|부담|할인|감면|제외|자비|실비")
# 지원 기관 줄: '지원 기관: ○○구청', '주관: ○○재단'
_PROVIDER = re.compile(r"^\s*(?:[-•·*▪◦]\s*)?(?:지원|지급|주관|시행|운영)\s*(?:기관|처)?\s*[:：]\s*(.+?)\s*$")
# 일반 지원금 이름 (이름만으로 어느 지원금인지 알 수 없음 → 이름으로 연결하지 않음)
_GENERIC_SUPPORT = re.compile(r"^(?:지원금|지원액|지원|환급금|환급액|환급|보조금|장려금|혜택)$")
# 지원금 이름 바로 뒤에 올 수 있는 말 (이름 '전체'가 한 낱말로 쓰였는지 확인)
_NAME_FOLLOW = r"(?=$|[^가-힣]|은|는|이|가|을|를|의|도|만|에|으로|로|과|와)"


def _clause_flags(rest: str, original: str, pos_text: str, method_text: str, line: str = "") -> dict:
    """구절 안의 관계 표현 표시 (판단은 _apply_clause에서 함)
    rest       : 인정된 비용 한도·중복 조건 부분만 공백으로 가린 글 (부정 표현 판단용)
    pos_text   : rest에서 부정된 지원 서술어·불확실한 지원 안내까지 가린 글 (지원 여부 같은 '긍정' 근거는 이 글에서만 찾음)
    method_text: pos_text에서 신청 안내('환급 신청 마감')까지 가린 글 (방식·전액·일부 근거는 이 글에서만 찾음)"""
    neg = bool(_NEG.search(rest))
    return {
        "neg": neg,
        "neg_pred": bool(_NEG_PRED.search(rest)),
        # 이중 부정: 부정·제외 표현 바로 뒤에 또 부정이 옴 ('제외하지 않습니다', '지원하지 않는 것은 아닙니다')
        "double_neg": any(_DOUBLE_NEG.match(rest[m.end():]) for m in _NEG.finditer(rest)),
        "neg_unclear": (not neg) and bool(_NEG_ANY.search(rest)),
        # 불확실한 지원 안내 ('전액 지원 가능 여부를 확인하세요') → 확인 필요
        "unsure": bool(_UNSURE_PRED.search(rest)),
        "cond": bool(_COND_MARK.search(rest)),
        "dup": bool(_DUP.search(original)),
        "optional": bool(_OPTIONAL_COND.search(rest)),
        "payout": bool(_PAYOUT_COND.search(rest)),
        "required": bool(_REQUIRED.search(rest)),
        "self_pay": bool(_SELF.search(rest)),
        "discount": bool(_DISCOUNT.search(rest)),
        "positive": bool(_POSITIVE.search(pos_text)),
        "deduct": bool(_DEDUCT_CUE.search(method_text)),
        "reimburse": bool(_REIMB_CUE.search(method_text)),
        # 차감 예정: 표현은 방식 판단용 글(method_text)에서 찾고, 부정·불확실·취소·시기 말은
        #  가리기 전 글(구절 rest·줄 전체)에서 확인 (수정 2단계 A — 명사형 포함)
        "planned_deduct": _planned_any(method_text) and not _plan_doubt(rest, line),
        # 차감 예정 표현이 있지만 이번 납부의 예정으로 볼 수 없음 (의심 말이 있거나, 가린 뒤 '예정'이 사라짐) → 확인 필요
        "planned_unclear": _planned_any(rest) and (_plan_doubt(rest, line) or not _planned_any(method_text)),
        "full": bool(_FULL_SUPPORT.search(method_text)),
        "partial": bool(_PARTIAL.search(method_text)),
        "person": bool(_PERSON.search(rest)),
        "bound": bool(_BOUND.search(rest)),
        "per_person": bool(_PER_PERSON.search(original)),
        "rate": bool(_RATE_MARK.search(rest)),
        "money": bool(rules.MONEY_RE.search(original)),
        "repeat": bool(_REPEAT.search(original)),
    }


def _mask(text: str, spans: list) -> str:
    """정해진 자리를 같은 길이의 공백으로 가림 (위치가 어긋나지 않음)"""
    chars = list(text)
    for a, b in spans:
        chars[a:b] = " " * (b - a)
    return "".join(chars)


def _make_clause(c: dict, index: int, line: str, si: int, li: int, sec: dict, cost_names: list,
                 kvm, stated_lines: list) -> dict:
    """구절 하나의 판단 재료를 만듭니다. (원문 글·위치는 그대로)
    - 비용 한도: 형식에 맞고, 일치한 부분 밖에 부정 표현이 전혀 없을 때만 인정·가림
                 (아니면 가리지 않음 → 부정 표현이 그대로 남아 판단되고, 한도는 확인 필요)
    - 중복 지원 제한: 조건으로 기록하고 그 부분만 가림 ('중복 지원 불가'의 부정을 제외 항목으로 보지 않기 위해)
    - 긍정 근거용 글(pos_text): 부정된 지원 서술어와 불확실한 지원 안내('지원 가능 여부')를 가림"""
    t = c["text"]
    limit = []
    for m in _LIMIT_OK.finditer(t):
        outside = _mask(t, [(m.start(), m.end())])
        if not (_NEG.search(outside) or _NEG_ANY.search(outside)):
            limit.append((m.start(), m.end(), m[0].strip()))
    dup = [(m.start(), m.end()) for m in _DUP.finditer(t)]
    rest = _mask(t, [(a, b) for a, b, _ in limit] + dup)
    pos_text = _mask(rest, [(m.start(), m.end()) for pat in (_NEG_PRED, _UNSURE_PRED) for m in pat.finditer(rest)])
    method_text = _mask(pos_text, [(m.start(), m.end()) for m in _APPLY_NOTICE.finditer(pos_text)])
    roles, kv_unclear = _cost_roles(rest, cost_names, kvm.end() - c["start"] if kvm else None)
    c.update(index=index, line=line, section=si, line_index=li, supports=[], link=None,
             rest=rest, pos_text=pos_text, method_text=method_text,
             flags=_clause_flags(rest, t, pos_text, method_text, line), roles=roles,
             kv_unclear=kv_unclear, rc=clause_rate_candidate(rest, cost_names),
             limit_ok=[x for _, _, x in limit], limit_unclear=bool(_LIMIT_WORD.search(rest)),
             elig_section=sec["category"] == "eligibility", docs_section=sec["category"] == "docs",
             # 원문 납부액 줄의 그 금액 구절 (지원금에 연결하지 않음 — 4단위 A안에서 따로 판단)
             stated_line=any(si == ssi and line == sev and sam in rules._ws(t) for ssi, sev, sam in stated_lines))
    return c


def _where(c: dict, offset: int | None = None) -> dict:
    """원문 근거 위치: 구절 번호·항목 번호·항목 안 줄 번호·줄 안 시작 위치"""
    return {"clause": c["index"], "section": c["section"], "line_index": c["line_index"],
            "start": c["start"] + (offset or 0)}


# ----- 예상 지급 일정 (원문 근거가 있는 것만 — 실제 지급 여부는 판단하지 않음) -----
_PAYOUT_VERB = re.compile(r"지급|입금|환급")
# 날짜 바로 앞의 지급 일정 라벨: '지급 예정일:', '환급일은', '지급 시기:'
_SCHED_LABEL = re.compile(r"(?:지급|입금|환급)\s*(?:예정)?\s*(?:일|일자|날짜|시기|일정)?\s*(?:은|는|이|가)?\s*[:：]?\s*$")
# 지급 일정이 아닌 날짜의 문맥 (신청 시작·마감, 납부일, 심사일, 결과 발표일, 제출일 등)
_SCHED_NOT = re.compile(r"신청|접수|마감|기한|납부|납입|결제|심사|발표|결과|제출|모집|교육|시작")
# 날짜 바로 뒤의 말로 일정 유형 구분
_SCHED_APPROX_AFTER = re.compile(r"^\s*(?:경|께|무렵|전후|쯤)")      # '12월 30일경'
_SCHED_AFTER = re.compile(r"^\s*(?:이후|부터|후|뒤)")                 # '12월 30일 이후 지급'
_SCHED_BY = re.compile(r"^\s*(?:까지|이내)")                          # '12월 30일까지 지급'
# 일(日) 없이 월만 적은 대략 시기: '12월 말', '2027년 1월 초', '1월 중' ('12월 30일'은 날짜로 따로 읽음)
_SCHED_MONTH = re.compile(r"(?:(?P<y>[0-9]{4})\s*년\s*)?(?<![0-9])(?P<m>[0-9]{1,2})\s*월(?!\s*[0-9]{1,2}\s*일)"
                          r"\s*(?P<part>초순|중순|하순|초|중|말|경)?")
# 상대 지급 기한: '납부 완료 후 14일 이내', '신청일로부터 7영업일 이내', '수료 후 1개월 이내'
#  → 기준 사건만 기록 (기준일이 원문에 없으므로 절대 날짜로 계산하지 않음, 납부 마감일을 납부 완료일로 보지 않음)
_SCHED_RELATIVE = re.compile(
    r"(?P<base>(?:납부|결제|수료|이수|신청|심사|선정|서류\s*제출|제출|접수|확인|승인)\s*(?:완료|일|확인|승인)?)\s*"
    r"(?:후|일\s*로부터|로부터|부터|일\s*기준)\s*(?P<n>[0-9]{1,3})\s*(?P<unit>영업일|근무일|일|주|개월|달)\s*"
    r"(?P<bound>이내|안에|내|후|뒤|이후|만에)?")
# 상대 기한 단위 (영업일과 일반 일수를 구분)
_SCHED_UNIT = {"영업일": "business_day", "근무일": "business_day", "일": "day", "주": "week",
               "개월": "month", "달": "month"}
# 일정 표현 하나가 끝나는 자리: 기존 구절 구분(rules._CLAUSE_SEP — 숫자 사이가 아닌 쉼표·세미콜론·'그리고' 등)과 문장 끝
_SCHED_CUT = re.compile(rules._CLAUSE_SEP.pattern + r"|(?<![0-9])[.。](?=\s|$)")
# 일정 표현 안·앞·뒤의 변경·취소·불확실 표시 (부정은 _NEG_ANY) → 그 날짜·기한은 유효한 예정 일정으로 안내하지 않음
_SCHED_CHANGE = re.compile(r"변경|연기|조정|정정|취소|철회|중단|보류")
_SCHED_UNSURE = re.compile(r"여부|미정|미확정|변동|가능성|불확실|추후\s*(?:안내|공지|결정|통보)"
                           r"|(?:한지|인지|할지|될지|되는지)(?![가-힣])")
# 날짜 없이 지급 일정을 다시 가리키는 말 ('위 지급일', '지급 일정') — 변경·불확실만 적은 구절 판단용
_SCHED_REF = re.compile(r"(?:지급|입금|환급)\s*(?:예정)?\s*(?:일|일자|일정|시기|날짜)")


def _sched_rec(c: dict, text: str, stype: str, **kw) -> dict:
    """예상 지급 일정 하나 (모든 칸을 항상 둠)
    type : exact(명시된 지급일) / planned(지급 예정일) / approx(대략: '…경', '12월 말') / after('…이후')
           / by('…까지') / period('…~…') / relative('납부 완료 후 14일 이내')
    text : 그 일정 표현 범위의 원문 그대로 ('2027년 1월 5일 지급 예정' — '예정'·'경'·'이후' 같은 말을 자르지 않음)
    date·date_end: 원문 날짜 (period는 시작·끝) / month: {year, month, part} (월만 적힌 대략 시기)
    base_event·offset: 상대 기한의 기준 사건과 {value, unit(day/business_day/week/month), bound(within/after/at)}
    year_source: written / inherited / guessed (guessed면 확인 필요)
    needs_check: 확정 지급일이 아니거나 연도를 추정했으면 True"""
    rec = {"text": text, "type": stype, "date": None, "date_end": None, "month": None,
           "base_event": None, "offset": None, "year_source": None, "needs_check": True,
           "evidence": c["line"], "where": None}
    rec.update(kw)
    return rec


def _sched_note(c: dict, text: str, reason: str, **kw) -> dict:
    """유효한 지급 일정으로 보지 않은 일정 표현 (예정 지급일로 안내하지 않고 확인용으로만 보존)
    reason: negated('2026년 12월 30일 지급 불가') / changed('…에서 변경', '지급이 취소된 …', '…, 변경 예정')
            / uncertain('지급 여부 확인', '미정')"""
    rec = {"text": text, "reason": reason, "date": None, "date_end": None, "month": None, "base_event": None,
           "evidence": c["line"], "where": None}
    rec.update(kw)
    return rec


def _sched_judge(t: str, mt: str, a: int, b: int, verb_from: int, label: bool, pre: int, tail_end: int) -> tuple:
    """일정 표현 하나의 판단. 반환: ('ok', None) / ('note', 이유) / ('skip', None)
    pre~a     : 표현 앞 조각 — 앞 구분 표시 뒤부터 (앞 일정 표현과 구분 없이 이어지면 그 표현의 말이므로 없음)
                '지급이 취소된 2026년 12월 30일 지급 예정' → '지급이 취소된'
    a~b       : 표현 범위 (라벨 또는 날짜·기한부터 다음 구분 표시·다음 일정 표현 전까지)
    b~tail_end: 표현 뒤에 이어진 조각 (다음 일정 표현 전까지)
                '지급 예정일: 2026년 12월 30일, 변경 예정' → ', 변경 예정'
    - 지급 서술어가 날짜·기한 바로 뒤(20자 안, 그 사이에 신청·마감·납부·심사 등 다른 일정 말 없음)에 있거나
      앞에 지급 일정 라벨('지급 예정일:')이 있어야 지급 일정 후보 (아니면 skip — 다른 일정의 날짜)
    - 앞 조각+표현 범위에 부정·변경·불확실 표현 → note
    - 뒤 조각에 변경·취소·불확실 표현 → note / 부정 표현 → note (조건 표시가 있으면 지급 조건이므로 제외)
    - 지급 서술어가 신청 안내('환급 신청 마감')로 가려지면 skip"""
    pm = _PAYOUT_VERB.search(t, verb_from, b)
    if pm and (pm.start() - verb_from > 20 or _SCHED_NOT.search(t[verb_from:pm.start()])):
        pm = None
    if not (pm or label):
        return "skip", None
    head, tail = t[pre:b], t[b:tail_end]
    for reason, pat in (("negated", _NEG_ANY), ("changed", _SCHED_CHANGE), ("uncertain", _SCHED_UNSURE)):
        if pat.search(head):
            return "note", reason
    for reason, pat in (("changed", _SCHED_CHANGE), ("uncertain", _SCHED_UNSURE)):
        if pat.search(tail):
            return "note", reason
    if _NEG_ANY.search(tail) and not _COND_MARK.search(tail):
        return "note", "negated"
    if label or _PAYOUT_VERB.search(mt, verb_from, b):
        return "ok", None
    return "skip", None


def _payout_schedule(c: dict, today) -> tuple:
    """구절 속 예상 지급 일정. 반환: (유효한 일정 목록, 제외한 일정 표현 목록)
    - 날짜·기한 '하나마다' 그 표현 범위와 앞·뒤 조각에서 지급 서술어와의 관계·부정·변경·취소·불확실성을 따로 확인
      (구절 어딘가에 '지급 예정'이 있다는 이유만으로 다른 날짜를 지급 일정으로 보지 않음)
        '2026년 12월 30일 지급 불가, 2027년 1월 5일 지급 예정' → 12월 30일은 제외(negated), 1월 5일만 planned
        '지급 예정일: 2026년 12월 30일에서 변경'                → 제외(changed)
        '지급 예정일: 2026년 12월 30일, 변경 예정'              → 제외(changed)
        '지급이 취소된 2026년 12월 30일 지급 예정'              → 제외(changed)
        '2026년 12월 30일 지급 여부 확인'                       → 제외(uncertain)
    - 라벨 형태도 읽음: '지급 예정일: 2026년 12월 30일', '지급 시기: 12월 말'
    - 날짜 없이 변경·불확실만 적은 지급 일정 안내('위 지급일은 변경될 수 있습니다')도 제외 목록에 남김
      → 같은 지원금의 일정 상태가 확인 필요(unclear)가 되어, 변경될 수 있는 날짜를 확정 예정일로 안내하지 않음
    - 신청·마감·납부·심사·발표 날짜, 신청 안내('환급 신청 마감')는 지급 일정이 아님 (기록하지 않음)
    - 기존 날짜 인식(rules.date_spans, 기간 표시 rules._RANGE_BETWEEN, 구절 구분 rules._CLAUSE_SEP)을 그대로 재사용
    - 원문에 일정이 없으면 빈 목록 (날짜를 추측하지 않음)"""
    t, mt = c["text"], c["method_text"]
    if not _PAYOUT_VERB.search(t):
        return [], []
    out, notes, used = [], [], []
    spans = rules.date_spans(t, today)
    rels = [m for m in _SCHED_RELATIVE.finditer(t) if re.match(r"^\s*(?:에\s*)?(?:지급|입금|환급)", t[m.end():])]
    months = [m for m in _SCHED_MONTH.finditer(t)
              if not any(s["start"] <= m.start() < s["end"] for s in spans) and 1 <= int(m["m"]) <= 12]
    # 구절 속 모든 일정 표현의 위치 (앞·뒤 조각이 다른 일정 표현을 넘지 않게)
    bounds = ([(m.start(), m.end()) for m in rels] + [(s["start"], s["end"]) for s in spans]
              + [(m.start(), m.end()) for m in months])

    def next_start(pos):
        """pos 뒤에서 처음 시작하는 일정 표현의 위치 (없으면 구절 끝)"""
        return min([s for s, _ in bounds if s >= pos] + [len(t)])

    def phrase_end(pos):
        """일정 표현 범위의 끝: 다음 구분 표시 또는 다음 일정 표현 전"""
        stop = next_start(pos)
        if t[pos:pos + 1] == ".":
            pos += 1  # 날짜 끝의 점 ('2026. 12. 30.')
        m = _SCHED_CUT.search(t, pos, stop)
        return m.start() if m else stop

    def head_start(pos):
        """표현 앞 조각의 시작 (앞 일정 표현과 구분 표시 없이 이어지면 그 표현의 말이므로 앞 조각 없음)"""
        lo = max([e for _, e in bounds if e <= pos] + [0])
        last = None
        for m in _SCHED_CUT.finditer(t, lo, pos):
            last = m
        return last.end() if last else (pos if lo else 0)

    def emit(verdict, reason, text, stype, **kw):
        if verdict == "note":
            notes.append(_sched_note(c, text, reason, **{k: v for k, v in kw.items()
                                                         if k in ("date", "date_end", "month", "base_event", "where")}))
        elif verdict == "ok":
            out.append(_sched_rec(c, text, stype, **kw))

    # ① 상대 지급 기한 ('납부 완료 후 14일 이내 지급')
    for m in rels:
        used.append((m.start(), m.end()))
        b = phrase_end(m.end())
        verdict, reason = _sched_judge(t, mt, m.start(), b, m.end(), False, head_start(m.start()), next_start(b))
        bound = m["bound"] or ""
        emit(verdict, reason, t[m.start():b].strip(), "relative",
             base_event=re.sub(r"\s+", " ", m["base"]).strip(),
             offset={"value": int(m["n"]), "unit": _SCHED_UNIT[m["unit"]],
                     "bound": "within" if bound in ("이내", "안에", "내") else ("after" if bound else "at")},
             where=_where(c, m.start()))
    # ② 날짜가 있는 일정 (기간은 두 날짜를 함께)
    i = 0
    while i < len(spans):
        sp = spans[i]
        j = i + 1 if i + 1 < len(spans) and rules._RANGE_BETWEEN.match(t[sp["end"]:spans[i + 1]["start"]]) else i
        end_sp = spans[j]
        i = j + 1
        if any(x < end_sp["end"] and sp["start"] < y for x, y in used):
            continue
        hs = head_start(sp["start"])
        before = t[hs:sp["start"]]
        if _SCHED_NOT.search(before[-15:]):
            continue  # '신청 마감: 2026년 12월 30일' 같은 다른 일정의 날짜
        lm = _SCHED_LABEL.search(before)
        a = hs + lm.start() if lm else sp["start"]
        b = phrase_end(end_sp["end"])
        verdict, reason = _sched_judge(t, mt, a, b, end_sp["end"], bool(lm), hs, next_start(b))
        text, after = t[a:b].strip(), t[end_sp["end"]:b]
        if end_sp is not sp:
            stype = "period"
        elif _SCHED_APPROX_AFTER.match(after):
            stype = "approx"
        elif _SCHED_AFTER.match(after):
            stype = "after"
        elif _SCHED_BY.match(after):
            stype = "by"
        elif "예정" in text:
            stype = "planned"
        else:
            stype = "exact"
        guessed = sp["inferred"] or end_sp["inferred"]
        emit(verdict, reason, text, stype,
             date=sp["date"].isoformat(), date_end=end_sp["date"].isoformat() if end_sp is not sp else None,
             year_source="guessed" if guessed else sp["year_src"],
             needs_check=guessed or stype != "exact", where=_where(c, a))
    # ③ 월만 적은 대략 시기 ('12월 말 지급 예정', 라벨 형태 '지급 시기: 12월 말')
    for m in months:
        hs = head_start(m.start())
        before = t[hs:m.start()]
        if _SCHED_NOT.search(before[-15:]):
            continue
        lm = _SCHED_LABEL.search(before)
        a = hs + lm.start() if lm else m.start()
        b = phrase_end(m.end())
        verdict, reason = _sched_judge(t, mt, a, b, m.end(), bool(lm), hs, next_start(b))
        emit(verdict, reason, t[a:b].strip(), "approx",
             month={"year": int(m["y"]) if m["y"] else None, "month": int(m["m"]), "part": m["part"]},
             year_source="written" if m["y"] else None, where=_where(c, a))
    # ④ 날짜 없이 변경·불확실만 적은 지급 일정 안내 ('위 지급일은 변경될 수 있습니다', '지급 일정은 추후 안내')
    #    → 날짜를 만들지 않고 제외 목록에 남겨, 같은 지원금의 일정 상태를 확인 필요(unclear)로 만듦
    if not bounds and _SCHED_REF.search(t):
        for reason, pat in (("changed", _SCHED_CHANGE), ("uncertain", _SCHED_UNSURE)):
            if pat.search(t):
                notes.append(_sched_note(c, t, reason, where=_where(c)))
                break
    return out, notes


def _schedule_status(scheds: list, notes: list) -> str:
    """지급 일정 상태: none(원문에 없음) / stated(하나로 일치) / conflict(서로 다름)
    / unclear(부정·변경·취소·불확실로 제외한 일정 표현이 있음 — 유효한 일정이 함께 있어도 확인 필요)"""
    if notes:
        return "unclear"
    if not scheds:
        return "none"
    keys = {(r["type"], r["date"], r["date_end"], str(r["month"]), r["base_event"], str(r["offset"]))
            for r in scheds}
    return "stated" if len(keys) == 1 else "conflict"


def _has_relation(c: dict) -> bool:
    """지원 관계 정보가 있는 구절인지 (어느 지원금에도 연결되지 않으면 문서 확인 필요가 됨)
    - 조건만 있는 구절('만 19세 이상', '출석률 80% 이상')은 관계 정보가 아니라 조건 (doc_conditions로 보존)
    - 대상 문단에 비용 이름이 있으면 대상 비용인지 사람 조건인지 모르므로 관계 정보로 봄
    - 원문 납부액 구절·제출 서류 문단은 관계 판단에 쓰지 않음
    - 불확실한 지원 안내('지원 여부는 문의')는 관계 정보가 아님 (문서 확인 필요로 따로 보존)"""
    if c["stated_line"] or c["docs_section"]:
        return False
    f, rc = c["flags"], c["rc"]
    rel_roles = [r for r in c["roles"] if r["role"] not in ("timing", "notice", "unsure")]
    if c["elig_section"] and rel_roles:
        return True
    if c["limit_ok"] or c["limit_unclear"] or c["kv_unclear"]:
        return True
    if not _RELATION_WORD.search(c["rest"]):
        return False
    neg_rel = (f["neg"] or f["neg_unclear"]) and not (f["cond"] or f["person"] or rc["conditions"])
    return bool(rel_roles or rc["candidates"] or rc["problems"] or neg_rel
                or any(f[k] for k in ("full", "partial", "deduct", "reimburse", "self_pay", "discount")))


def _clause_conditions(c: dict, linked: bool) -> list:
    """구절의 조건 (지원 관련 말이 없어도 찾음 — 조건 충족 여부는 판단하지 않음)
    비율 조건('출석률 80% 이상', '중위소득 150% 이하') / duplicate / optional / required('필수', '…에 한함')
    / payout('수료', '증빙', '예산 소진 시') / eligibility(대상 문단, '만 19세 이상') / late(연체) / other(그 밖의 조건 표시)
    제출 서류 문단은 필수·증빙·지급·선택 조건만 ('증빙 서류 제출 필수', '지급 신청 시 통장 사본 필수')"""
    t, f, ev, w = c["text"], c["flags"], c["line"], _where(c)
    out = []

    def add(text, ctype, checked=False):
        rec = {"text": text, "type": ctype, "range_checked": checked, "evidence": ev, "where": w}
        if rec not in out:
            out.append(rec)

    if c["docs_section"]:
        if f["required"]:
            add(t, "required")
        if f["payout"]:
            add(t, "payout")
        if f["optional"]:
            add(t, "optional")
        return out
    rate_types = set()
    for info in c["rc"]["conditions"]:
        rec = condition_rate_record(info, ev)
        if rec:
            rate_types.add(rec["type"])
            add(rec["text"], rec["type"], rec["range_checked"])
    if f["dup"]:
        add(t, "duplicate")
    if f["optional"]:
        add(t, "optional")
    if f["required"]:
        add(t, "required")
    # 차감 예정: 이 구절이 '지원금 하나에 연결된' 경우에만 그 지원금의 조건으로 기록
    #  → 지원금이 조건부(conditional_expected)가 되어 기존 조건부 선차감 경로를 그대로 탐 (지금 낼 금액 확정 안 함)
    #  지원 금액·대상·방법·원문 근거는 바꾸지 않음 / 연결되지 않은 구절은 기존 규칙(연결 불명 관계)이 그대로 막음
    if linked and f["planned_deduct"]:
        add(t, "other")
    if c["elig_section"]:  # 대상·자격 문단: 줄마다 대상 조건
        if "eligibility" not in rate_types:
            add(t, "eligibility")
        return out
    if f["payout"] and "payout" not in rate_types:
        add(t, "payout")
    if f["person"] and (f["cond"] or f["bound"]) and "eligibility" not in rate_types:
        add(t, "eligibility")
    if re.search(rules._LATE_COND, t):
        add(t, "late")
    if not out and f["cond"] and (linked or _RELATION_WORD.search(t) or f["money"] or _PAY_ACT.search(t)):
        add(t, "other")
    return out


# ----- 지원금 기록과 구절 연결·적용 -----

def _support(sid: str, source: str, evidence: str, section: int, sections: list) -> dict:
    """지원금 하나의 관계 판단 기록 (금액 계산 결과는 들어 있지 않음)
    source: item(원문 금액 항목) / rate(지원 비율 구절) / full(전액 지원 구절)
    대상·제외·방법·조건·지급 일정·기관은 각각 원문 근거와 위치(where)를 함께 보존"""
    return {
        "id": sid, "source": source, "name": None, "amount": None, "amount_text": None,
        "amount_kind": None,        # fixed(정액) / cap(최대·이하) — 금액 항목만
        "evidence": evidence, "section": section, "line_ref": _line_ref(sections, section, evidence),
        "method": None,             # deduct(납부 전 차감) / reimburse(납부 후 환급) / conflict / None(확인 필요)
        "method_evidence": [],      # [{method, basis(from: 비용에서 지원금 차감 / order: 지급 순서 표현), text, where}]
        "payment_means": [],        # 지급 수단 [{means: 'account', text, where}] — 지원 방식 근거가 아님
        "targets": [], "target_names": [], "target_evidence": [],        # 지원 대상 비용 (납부 항목 id·이름·근거)
        "excluded": [], "excluded_names": [], "excluded_evidence": [],  # 지원하지 않는 비용 (본인 부담 포함)
        "full": False,              # 전액 지원 ('전액'이 부정·불확실하지 않은 지원 서술어에 붙을 때만, 금액 확인은 3단위)
        "rate": None,               # 관계 검증을 통과한 지원 비율 (rate_record 형식) — 통과 전에는 None
        "rate_candidate": None,     # 검증하지 못한 비율의 원문 글자·이유 (계산에 쓰지 않음)
        "per_person": False,        # 1인당 지원 (지원금과 대상 비용 양쪽의 1인 기준 근거가 맞을 때만 True)
        "cost_limit": [],           # 비용 한도 근거 [{text, evidence, where}]
        "conditions": [],           # 지급·대상·중복·선택·필수 조건 (충족 여부는 판단하지 않음)
        "payout_condition": "not_stated",  # conditional(조건 있음) / not_stated(원문에 조건 없음)
        "payout_schedule": [],      # 유효한 예상 지급 일정 (_sched_rec 형식) — 확정 지급일이 아님
        "payout_schedule_notes": [],  # 부정·변경·취소·불확실로 제외한 일정 표현 (_sched_note 형식) — 예정일로 안내하지 않음
        "payout_schedule_status": "none",  # none / stated / conflict / unclear
        "provider": None, "provider_evidence": None,
        "timing": [],               # 시점으로만 나온 비용 ('수강료 납부 후 …')
        "repeat": False,            # '위 지원금'·'상기 지원' 표시
        "overlaps": [],             # 대상 비용이 겹치는 다른 지원금 (독립·중복 판단은 3단위 — 판단 전 합산 금지)
        "clauses": [],              # [{index, link}] link: own / name / section
        "issues": [],
        "relation_verified": False,
        "actual_status": "unknown",  # 심사중·통과·지급완료 같은 실제 진행 상태는 만들지 않음
        # 아래 '_' 칸은 판단 중에만 쓰고 결과에서 지움
        "_own": None, "_targets": [], "_excluded": [], "_mentions": [], "_rates": [], "_per_person": False,
        "_other_period": [],  # 이 지원금에 연결된 구절의 시기 표현 [{text, evidence, where}] (수정 2단계 A·B)
    }


def _issue(bucket: list, code: str, text, evidence) -> None:
    """확인 필요 이유 하나 추가 (같은 것은 한 번만)"""
    rec = {"code": code, "text": text, "evidence": evidence}
    if rec not in bucket:
        bucket.append(rec)


def _issue_at(bucket: list, code: str, text, evidence, where) -> None:
    """확인 필요 이유 하나 + 원문 근거 위치 (수정 2단계: 시기 표현처럼 위치까지 남겨야 하는 경우, 같은 것은 한 번만)"""
    rec = {"code": code, "text": text, "evidence": evidence, "where": where}
    if rec not in bucket:
        bucket.append(rec)


def _period_where(c: dict):
    """구절이 속한 줄의 첫 시기 표현 → 원문 근거 위치 (이 구절 안이면 구절 번호, 같은 줄 다른 구절이면 None)
    start는 원문 줄 안의 위치 (_where와 같은 기준). 시기 표현이 없으면 None"""
    pos = _period_hit(c["line"])
    if pos is None:
        return None
    inside = c["start"] <= pos < c["start"] + len(c["text"])
    return {"clause": c["index"] if inside else None, "section": c["section"], "line_index": c["line_index"],
            "start": pos}


def _support_section(sec: dict) -> bool:
    """지원금 문단인지 ('■ 지원 내용', '■ 지원금') — 제목에 내는 돈 말이 함께 있으면 아님"""
    h = sec.get("heading") or ""
    return bool(h) and (sec.get("category") == "benefit" or bool(_SUPPORT_NAME.search(h))) \
        and not _PAY_NAME.search(h)


def _link(c: dict, supports: list, sections: list, cost_names: list, use_section: bool = True) -> tuple:
    """구절이 어느 지원금의 말인지 (명확한 근거만). 반환: (지원금 목록, 연결 근거)
    ① own    : 비율·전액 구절로 만든 그 지원금 / 지원금 금액이 적힌 그 금액 구절
    ② name   : 지원금 이름 '전체'가 한 낱말로 쓰임 (부분 문자열 불인정: '교육비 지원금' 안의 '지원금'은 따로 세지 않음)
               일반 이름('지원금')·납부 비용과 같은 이름·비율·전액 지원금은 이름으로 연결하지 않음
    ③ section: 지원금 문단 안에 지원금이 하나뿐 (use_section=False면 보지 않음)
    원문 납부액 구절·제출 서류 문단은 연결하지 않음. 지원금이 하나뿐이라는 사실만으로는 연결하지 않음"""
    if c["stated_line"] or c["docs_section"]:
        return [], None
    own = [s for s in supports if s["_own"] == c["index"]]
    if own:
        return own, "own"
    own = [s for s in supports if s["source"] == "item" and s["section"] == c["section"]
           and s["evidence"] == c["line"] and rules._ws(s["amount_text"] or "") in rules._ws(c["text"])]
    if own:
        return own, "own"
    pay_cores = {rules.compact(n) for n in cost_names}
    hits = []
    for s in supports:
        core = rules.compact(s["name"] or "")
        if s["source"] != "item" or len(core) < 2 or _GENERIC_SUPPORT.match(core) or core in pay_cores:
            continue
        pat = r"(?<![가-힣])" + _name_pattern(s["name"]) + _NAME_FOLLOW
        hits += [(m.start(), m.end(), s) for m in re.finditer(pat, c["text"])]
    hits = [h for h in hits if not any(o[0] <= h[0] and h[1] <= o[1] and o[1] - o[0] > h[1] - h[0] for o in hits)]
    named, seen = [], set()
    for _, _, s in hits:
        if s["id"] not in seen:
            seen.add(s["id"])
            named.append(s)
    if named:
        return named, "name"
    if use_section and _support_section(sections[c["section"]]):
        here = [s for s in supports if s["section"] == c["section"]]
        if len(here) == 1:
            return here, "section"
    return [], None


def _apply_clause(s: dict, c: dict, link: str, today) -> None:
    """구절 하나를 그 지원금에 적용합니다. (이 구절 안의 말만 씀 — 다른 구절로 이어 붙이지 않음)
    순서: 조건·지급 일정 → 비용 한도 → 이중 부정 → 긍정·부정 혼합 → 불확실 안내 → 비용에 붙은 부정(제외·범위·방식)
          → 비용에 붙지 않은 부정 → 불명확한 부정 → 본인 부담 → 할인 → 지원(방법·대상·비율)
    지원 여부는 부정·불확실하지 않은 서술어(pos_text), 방식·전액·일부는 신청 안내까지 가린 글(method_text)에서만 기록"""
    t, f, ev, rc, iss = c["text"], c["flags"], c["line"], c["rc"], s["issues"]
    w = _where(c)
    s["clauses"].append({"index": c["index"], "link": link})
    if f["repeat"]:
        s["repeat"] = True
    # ① 조건 (충족 여부는 판단하지 않음)·예상 지급 일정 (날짜·기한마다 따로 판단, 제외한 표현도 이유와 함께 보존)
    conds = _clause_conditions(c, linked=True)
    for rec in conds:
        if rec not in s["conditions"]:
            s["conditions"].append(rec)
    # [수정 2단계 A] 차감 예정이 부정·불확실·취소·시기 말과 함께 있음 → 확인 필요 (기존 확인 필요 코드 사용)
    #  아래의 모든 조기 return보다 앞에서 기록 → '예정' 조건 없이 확정 지원금으로 남는 경로가 없음
    if f["planned_unclear"]:
        _issue(iss, "support_unsure", t, ev)
    # [수정 2단계 A·B] 연결된 구절의 줄에 시기 표현 → 시기 표현이 든 원문·줄·위치를 보존하고,
    #  방식이 정해진 뒤 _finish_support에서 판단 (조기 return보다 앞에서 기록)
    pw = _period_where(c)
    if pw is not None:
        rec = {"text": t, "evidence": ev, "where": pw}
        if rec not in s["_other_period"]:
            s["_other_period"].append(rec)
    scheds, notes = _payout_schedule(c, today)
    for key, recs in (("payout_schedule", scheds), ("payout_schedule_notes", notes)):
        for rec in recs:
            if rec not in s[key]:
                s[key].append(rec)
    # ② 비용 한도: 인정된 긍정 근거만 기록, 한도 관련 말이 남아 있으면 확인 필요
    for txt in c["limit_ok"]:
        rec = {"text": txt, "evidence": ev, "where": w}
        if rec not in s["cost_limit"]:
            s["cost_limit"].append(rec)
    if c["limit_unclear"]:
        _issue(iss, "cost_limit_unclear", t, ev)
    if c["kv_unclear"]:
        _issue(iss, "kv_target_unclear", t, ev)
    # 1인당: 지원금 금액 구절에 붙은 표현만 인정 (그 밖의 구절에 있으면 적용 범위를 단정하지 않음)
    if f["per_person"] and not (link == "own" and s["source"] == "item"):
        _issue(iss, "per_person_scope", t, ev)
    roles = c["roles"]
    excl = [r for r in roles if r["role"] == "excluded"]
    nscope = [r for r in roles if r["role"] == "neg_scope"]
    mneg = [r for r in roles if r["role"] == "method_neg"]
    dobj = [r for r in roles if r["role"] == "deduct_object"]
    targ = [r for r in roles if r["role"] in _TARGET_ROLES]
    ment = [r for r in roles if r["role"] == "mention"]
    rate_any = bool(rc["candidates"] or rc["problems"])
    # ③ 이중 부정 → 대상인지 제외인지 단정하지 않음
    if f["double_neg"] or any(r["role"] == "double_neg" for r in roles):
        _issue(iss, "double_negation", t, ev)
        return
    # ④ 한 구절에 부정된 지원 서술어와 긍정 지원 서술어가 함께 있음 → 어느 비용에 어느 쪽인지 단정하지 않음
    if f["neg_pred"] and f["positive"]:
        _issue(iss, "mixed_polarity", t, ev)
        return
    # ④-2 불확실한 지원 안내 ('전액 지원 가능 여부를 확인하세요') → 확인 필요
    #      (그 부분은 pos_text·method_text에서 가려져 지원·전액·방식·대상 근거로 쓰이지 않음)
    if f["unsure"]:
        _issue(iss, "support_unsure", t, ev)
    # ⑤ 비용에 붙은 부정
    if nscope:
        _issue(iss, "support_scope_unclear", t, ev)  # '교재비는 전액 지원하지 않습니다' → 일부 지원 가능성
    if mneg:
        _issue(iss, "method_negated", t, ev)         # '교재비는 환급하지 않고' → 방식 부정인지 대상 제외인지 모름
    if excl:
        if f["cond"] or f["person"] or conds:
            _issue(iss, "conditional_exclusion", t, ev)  # 조건부 제외 ('수급자는 교재비를 지원하지 않습니다')
        else:
            s["_excluded"] += [{"name": r["name"], "reason": "negation", "section": c["section"],
                                "where": _where(c, r["start"])} for r in excl]
    # ⑥ 비용에 붙지 않은 부정
    if f["neg"] and not (excl or nscope or mneg):
        if f["cond"] or conds:
            if not conds:
                s["conditions"].append({"text": t, "type": "payout", "range_checked": False,
                                        "evidence": ev, "where": w})  # '출석률 미달 시 환급하지 않습니다'
        elif rate_any:
            _issue(iss, "rate_relation", t, ev)          # '50% 지원하지 않습니다'
        elif targ or ment:
            _issue(iss, "negation_scope", t, ev)         # 부정이 어느 비용에 붙는지 모름
        else:
            _issue(iss, "method_negated", t, ev)         # 무엇을 지원하지 않는지 모름
        return
    if nscope or mneg:
        return  # 부정된 서술어는 긍정 근거로 쓰지 않음
    # ⑦ 형식을 알 수 없는 부정 표현 → 뜻을 단정하지 않음
    if f["neg_unclear"]:
        _issue(iss, "negation_unclear", t, ev)
        return
    # ⑧ 본인 부담: 비율·대상 역할이 있으면 관계 불명('응시료의 50%는 본인 부담'), 언급된 비용만 있으면 제외 항목
    if f["self_pay"]:
        if rate_any or f["rate"] or targ:
            _issue(iss, "self_share", t, ev)
        elif ment:
            s["_excluded"] += [{"name": r["name"], "reason": "self_pay", "section": c["section"],
                                "where": _where(c, r["start"])} for r in ment]  # '교재비는 본인 부담입니다'
        elif not f["money"]:
            _issue(iss, "self_pay_unclear", t, ev)
        return
    # ⑨ 할인·감면: 지원 관계로 보지 않음
    if f["discount"]:
        _issue(iss, "discount_relation", t, ev)
        return
    if not f["positive"]:
        s["_mentions"] += [r["name"] for r in ment]
        return
    # ⑩ 지원 방식: 방향·순서가 원문에 분명할 때만
    #    선차감: '수강료에서 지원금을 차감'(from) / 대상 비용이 있는 구절의 '납부 시 차감'(order)
    #    사후 환급: 대상 비용이 있는 구절의 '납부 후 환급'·'사후 지급'(order)
    #    '지원금에서 수강료를 차감'(방향 반대), '교재비를 차감'(무엇에서 빼는지 모름) → 방향 확인 필요
    #    '교재비 환급 신청 마감'(신청 안내), '계좌로 지급'(지급 수단) → 방식 근거가 아님
    mtext = c["method_text"]
    reverse = bool(_REVERSE_FROM.search(mtext)) and f["deduct"]
    if dobj or reverse:
        _issue(iss, "method_direction_unclear", t, ev)
    found = set()
    if targ and not reverse:
        if any(r["deduct_from"] for r in targ):
            found.add(("deduct", "from"))
        elif _ORDER_DEDUCT.search(mtext):
            found.add(("deduct", "order"))
        if _ORDER_REIMB.search(mtext):
            found.add(("reimburse", "order"))
    for method, basis in sorted(found):
        s["method_evidence"].append({"method": method, "basis": basis, "text": t, "where": w})
    if (f["deduct"] or f["reimburse"]) and not found and not (dobj or reverse):
        _issue(iss, "method_unclear", t, ev)  # 방식 말은 있지만 방향·순서가 원문에 분명하지 않음
    m = _ACCOUNT_PAY.search(mtext)
    if m:
        s["payment_means"].append({"means": "account", "text": t, "where": _where(c, m.start())})
    # ⑪ 전액·일부·대상·비율 (각각 원문 위치 보존)
    if f["full"]:
        s["full"] = True
    if f["partial"] and not (rate_any or f["money"]):
        _issue(iss, "partial_support_unclear", t, ev)  # '일부 환급' — 금액·비율이 없어 지원 범위를 모름
    for r in roles:
        if r["role"] in _TARGET_ROLES:
            s["_targets"].append({"name": r["name"], "role": r["role"], "section": c["section"],
                                  "where": _where(c, r["start"])})
        elif r["role"] == "timing":
            s["timing"] = _uniq(s["timing"] + [r["name"]])
        elif r["role"] == "mention":
            s["_mentions"].append(r["name"])
    if rate_any:
        s["_rates"].append(c)


def _resolve_pay(name: str, section: int, pays: list) -> dict | None:
    """원문 비용 이름 → 납부 항목 하나
    같은 이름이 여러 개면 같은 항목(섹션) 안의 것이 하나일 때만 (아니면 None — 어느 비용인지 단정하지 않음)"""
    key = rules.compact(name)
    hits = [p for p in pays if p["cost_ref"] and rules.compact(p["cost_ref"]) == key]
    if len(hits) > 1:
        hits = [p for p in hits if p["section"] == section]
    return hits[0] if len(hits) == 1 else None


def _verify_rate(s: dict) -> tuple | None:
    """지원 비율 후보의 '관계' 검증. 통과하면 (후보, 대상 이름, 근거 줄), 아니면 None (이유는 issues에)
    - 금액 항목 지원금에 비율이 함께 있음 → rate_and_amount / 비율 구절이 둘 이상 → rate_multiple
    - 1단위 후보 판단의 문제 → 그 이유 (rate_invalid 등)
    - 비율 뒤에 지원 서술어가 없거나 부정·본인 부담·할인이 있음 → rate_relation
    - 항목별인데 대상 이름 없음 → 같은 구절의 지원 대상 / 그래도 없으면 rate_targets_missing
    - 전체 기준인데 구성 항목이 원문에 없음('전체 교육비의 50%') → total_scope
    - 비율 대상과 지원 대상이 다름 → rate_target_mismatch"""
    iss = s["issues"]
    if not s["_rates"]:
        if s["source"] == "rate":
            _issue(iss, "rate_missing", None, s["evidence"])
        return None
    first = s["_rates"][0]
    if s["source"] == "item":
        _issue(iss, "rate_and_amount", first["text"], first["line"])
        return None
    if len(s["_rates"]) > 1:
        _issue(iss, "rate_multiple", s["_rates"][1]["text"], s["_rates"][1]["line"])
        return None
    rc, c = first["rc"], first
    cand = rc["candidate"]
    if rc["reason"] or cand is None:
        reason = rc["reason"] or "rate_unlinked"
        _issue(iss, reason, c["text"], c["line"])
        s["rate_candidate"] = {"text": c["text"], "reason": reason}
        return None
    s["rate_candidate"] = {"text": cand["text"], "reason": "relation_unverified"}
    after = c["rest"][cand["start"] + len(cand["text"]):]
    if not _POSITIVE.search(after) or any(p.search(after) for p in (_NEG, _NEG_ANY, _SELF, _DISCOUNT)):
        _issue(iss, "rate_relation", c["text"], c["line"])
        return None
    names = list(cand["targets"])
    if cand["basis"] == "per_item" and not names:
        names = _uniq(r["name"] for r in c["roles"] if r["role"] in _TARGET_ROLES)
    if not names:
        _issue(iss, "rate_targets_missing", c["text"], c["line"])
        return None
    if cand["basis"] == "total" and any(_TOTAL_IN_NAME.search(rules.compact(n)) for n in names):
        _issue(iss, "total_scope", c["text"], c["line"])
        return None
    if {rules.compact(n) for n in names} != {rules.compact(n) for n in s["target_names"]}:
        _issue(iss, "rate_target_mismatch", c["text"], c["line"])
        return None
    return cand, names, c["line"]


def _finish_support(s: dict, pays: list, doc_block: bool) -> None:
    """모은 근거로 지원금 하나의 관계를 마무리합니다. (금액 계산 없음)
    relation_verified = 확인 필요 이유 없음 + 문서 전체 연결 불명 관계 없음 + 방법이 차감·환급 중 하나
                        + 지원 대상이 납부 항목과 정확히 연결 + (금액 항목) 금액을 정확히 읽음
                        + (비율) 비율 관계 검증 통과 + (전액) 전액 지원 표현 있음"""
    iss, ev = s["issues"], s["evidence"]
    # ① 지원 방법 (방향·순서가 확인된 근거만 모여 있음)
    methods = {m["method"] for m in s["method_evidence"]}
    if len(methods) > 1:
        s["method"] = "conflict"
        _issue(iss, "method_conflict", None, ev)  # 차감과 환급이 함께 → 방법을 고르지 않음
    elif methods:
        s["method"] = next(iter(methods))
    else:
        _issue(iss, "method_missing", None, ev)  # 차감인지 환급인지 원문으로 확인되지 않음
    # [수정 2단계 A·B] 이 지원금에 다른 시기(또는 이번 시기로 확인할 수 없는 시기) 표현이 연결됨
    #  → 차감·방식 미정 지원금은 이번 납부 계산(현재 납부액·조건부 예상)에 쓰지 않음 — 기존 확인 필요 코드 사용
    #    시기 표현이 든 원문 구절·줄·위치를 그대로 남김
    #    (환급의 '납부 후 다음 달 지급'은 지급 시기일 뿐 현재 납부액에서 빼는 금액이 아니므로 해당 없음)
    if s["method"] != "reimburse":
        for rec in s["_other_period"]:
            _issue_at(iss, "period_unverified", rec["text"], rec["evidence"], rec["where"])
    # ② 지원 대상·제외 항목: 원문 이름 → 납부 항목 하나 (근거·위치 보존)
    for src, key, names_key, ev_key in (("_targets", "targets", "target_names", "target_evidence"),
                                        ("_excluded", "excluded", "excluded_names", "excluded_evidence")):
        for e in s[src]:
            pay = _resolve_pay(e["name"], e["section"], pays)
            if pay is None:
                _issue(iss, "target_ambiguous", e["name"], ev)
                continue
            rec = {"pay": pay["id"], "name": e["name"], "where": e["where"]}
            rec.update({"role": e["role"]} if src == "_targets" else {"reason": e["reason"]})
            s[ev_key].append(rec)
            if pay["id"] not in s[key]:
                s[key].append(pay["id"])
                s[names_key].append(e["name"])
    if set(s["targets"]) & set(s["excluded"]):
        _issue(iss, "target_conflict", None, ev)  # 같은 비용이 지원 대상이면서 제외 항목
    if not s["targets"]:
        _issue(iss, "target_unclear" if s["_mentions"] else "target_missing", None, ev)
    # ③ 지원 비율 관계 검증
    rate_ok = _verify_rate(s)
    if s["full"] and s["source"] == "rate":
        _issue(iss, "full_and_rate", None, ev)
    # ④ 적용 인원·기간: 지원금과 대상 비용의 1인 기준이 서로 맞아야 함, 기간·횟수 단위 비용은 확인 필요
    tp = [p for p in pays if p["id"] in s["targets"]]
    if s["_per_person"] or any(p["per_person"] for p in tp):
        if s["_per_person"] and tp and all(p["per_person"] for p in tp):
            s["per_person"] = True
        else:
            _issue(iss, "per_person_mismatch", None, ev)
    if any(p["period"] for p in tp):
        _issue(iss, "period_unverified", None, ev)
    # ⑤ 지급 조건·예상 지급 일정 상태 (일정은 안내용 — 관계 검증 조건이 아님)
    s["payout_condition"] = "conditional" if s["conditions"] else "not_stated"
    s["payout_schedule_status"] = _schedule_status(s["payout_schedule"], s["payout_schedule_notes"])
    if doc_block:
        _issue(iss, "doc_unlinked_relation", None, ev)  # 어느 지원금의 말인지 모르는 관계 구절이 문서에 있음
    # ⑥ 관계 검증 결과 (모든 조건을 통과할 때만 True)
    ok = (not iss and s["method"] in ("deduct", "reimburse") and bool(s["targets"])
          and (s["source"] != "item" or _is_won(s["amount"]))
          and (s["source"] != "rate" or rate_ok is not None)
          and (s["source"] != "full" or s["full"]))
    if ok and rate_ok is not None:
        cand, names, line = rate_ok
        rec = rate_record({**cand, "targets": names, "relation_verified": True}, line)
        if rec is None:
            _issue(iss, "rate_record", cand["text"], line)
            ok = False
        else:
            s["rate"], s["rate_candidate"] = rec, None
    s["relation_verified"] = ok


def analyze_relations(text, today) -> dict:
    """원문에서 지원금과 납부 비용의 '관계'를 판단합니다. (금액 계산 없음 — 3단위에서 이 결과로 계산)

    반환 {sections, items, pays, stated, unresolved, supports, clauses, doc_issues, doc_conditions,
          doc_payout_schedules, doc_payout_schedule_notes, confirmed_blocked, providers, recipients}
      pays      : 납부 비용 [{id, name, amount(정확한 정수 또는 None), amount_text, evidence, section, line_ref,
                   cost_ref(구체적인 비용 이름 — 일반 명칭이면 None), per_person, period, dates, conditions}]
      stated    : 원문이 직접 적은 납부할 금액 [{id, kind, name, amount, amount_text, evidence, section, line_ref}]
      unresolved: 성격을 알 수 없는 금액 [{name, amount, amount_text, evidence, section, line_ref, reason}]
                  (support_total: 지원금 합계 — 3단위에서 명시적 합계 근거가 있을 때만 비교)
      supports  : 지원금 관계 판단 (_support 참고)
      clauses   : 판단에 쓴 구절 [{index, text, start, line, section, line_index, flags, roles, link, supports, …}]
      doc_issues: 문서 전체의 확인 필요
                  unlinked_relation      : 어느 지원금의 말인지 모르는 관계 구절 → 모든 지원금의 관계 검증을 막음
                  support_without_amount : 지원 관계 표현은 있는데 지원 금액·비율을 찾지 못함
                  support_unsure         : 어느 지원금에도 연결되지 않은 불확실한 지원 안내 ('지원 여부는 문의')
                                           → 보존만 하고 다른 지원금의 관계 검증은 막지 않음
      doc_conditions   : 지원금에 연결되지 않은 조건 (여러 지원금에 걸친 구절·제출 서류 문단의 조건 포함,
                         근거·위치와 blocks_confirmed 포함)
      doc_payout_schedules     : 지원금에 연결되지 않은 예상 지급 일정 (원문 근거 보존, 어느 지원금 것인지 단정하지 않음)
      doc_payout_schedule_notes: 지원금에 연결되지 않은 구절에서 부정·변경·취소·불확실로 제외한 일정 표현
      confirmed_blocked: 연결되지 않은 자격·지급 조건이 있음 → 3단위에서 확정 선차감 금액으로 계산하지 않음
      providers : 원문의 지원 기관 값 (문서 전체 — 지원금별 기관은 그 지원금만 있는 같은 문단의 줄일 때만)
      recipients: 대상 문단의 원문 내용

    ※ relation_verified는 '원문에서 지원 관계(방법·대상)가 검증되었다'는 뜻일 뿐입니다.
      실제 지원금 지급 확정이나 현재 납부액 확정을 뜻하지 않습니다.
      3단위는 계산 전에 relation_verified, confirmed_blocked, 지원금별 조건, overlaps(중복 여부),
      대상 비용의 금액·범위, 원문 명시 금액과의 충돌, unresolved·doc_issues를 모두 확인해야 합니다.
    ※ payout_schedule은 원문에 적힌 '예상' 지급 일정입니다. 확정 지급일이 아니며 실제 지급 여부는 unknown입니다.
      payout_schedule_notes의 날짜(지급 불가·변경·취소·불확실)는 예정 지급일로 안내하지 않습니다.
    """
    if not isinstance(text, str):
        text = ""
    sections = rules.split_sections(text)
    items = rules.extract_money_items(sections, today)
    groups = classify_items(items)

    pays = []
    for it in groups["pays"]:
        conds = list(it["cond_before"]) + list(it["cond_after"])
        flat = [rules.compact(x) for x in conds]
        pays.append({
            "id": f"p{len(pays) + 1}", "name": it["name"], "amount": _exact_won(it["amount"]),
            "amount_text": it["amount"], "evidence": it["evidence"], "section": it["section"],
            "line_ref": _line_ref(sections, it["section"], it["evidence"]), "cost_ref": _cost_ref(it["name"]),
            # 1인 기준: 그 비용 자신의 이름·금액 구절에 있을 때만 ('수강료(1인)', '1인당 수강료 …원')
            "per_person": bool(_PER_PERSON_TAIL.search(it["name"]) or _PER_PERSON_LEAD.search(it["name"])
                               or any(x in ("1인당", "인당") for x in flat)),
            "period": any(x in _PERIOD_CONDS for x in flat),
            "dates": list(it["dates"]), "conditions": conds,
        })
    cost_names = _uniq(p["cost_ref"] for p in pays)
    stated = [{"id": f"t{k}", "kind": it["stated_kind"], "name": it["name"], "amount": _exact_won(it["amount"]),
               "amount_text": it["amount"], "evidence": it["evidence"], "section": it["section"],
               "line_ref": _line_ref(sections, it["section"], it["evidence"])}
              for k, it in enumerate(groups["stated"], 1)]
    unresolved = [{"name": it["name"], "amount": _exact_won(it["amount"]), "amount_text": it["amount"],
                   "evidence": it["evidence"], "section": it["section"],
                   "line_ref": _line_ref(sections, it["section"], it["evidence"]), "reason": it["reason"]}
                  for it in groups["unresolved"]]

    # 원문 금액 항목 지원금 (금액 구절에 붙은 조건: 최대·이상·약·월·1인당·해당자만 등)
    supports = []
    for it in groups["supports"]:
        s = _support(f"s{len(supports) + 1}", "item", it["evidence"], it["section"], sections)
        s.update(name=it["name"], amount=_exact_won(it["amount"]), amount_text=it["amount"])
        raw = list(it["cond_before"]) + list(it["cond_after"])
        conds = [rules.compact(x) for x in raw]
        if s["amount"] is None:
            _issue(s["issues"], "amount_unreadable", it["amount"], it["evidence"])
        if any(x in ("최소", "이상", "초과", "미만") for x in conds):
            _issue(s["issues"], "amount_bound", it["amount"], it["evidence"])  # 지원금 상한을 알 수 없음
        if "약" in conds:
            _issue(s["issues"], "amount_uncertain", it["amount"], it["evidence"])
        if any(x in _PERIOD_CONDS for x in conds):
            _issue(s["issues"], "amount_period", it["amount"], it["evidence"])  # 기간·횟수 단위 지원금
        s["amount_kind"] = "cap" if any(x in ("최대", "이하") for x in conds) else "fixed"
        s["_per_person"] = any(x in ("1인당", "인당") for x in conds)  # 금액 구절에 붙은 1인당만
        item_where = {"clause": None, "section": it["section"],
                      "line_index": s["line_ref"][1] if s["line_ref"] else None, "start": None}
        if any(x.startswith(("해당자", "해당시", "선택", "희망자")) for x in conds):
            s["conditions"].append({"text": " ".join(raw), "type": "optional", "range_checked": False,
                                    "evidence": it["evidence"], "where": item_where})
        for n in _name_targets(it["name"], cost_names):  # name 역할: '응시료 지원금' → 응시료
            s["_targets"].append({"name": n, "role": "name", "section": it["section"], "where": item_where})
        supports.append(s)

    # 구절 만들기 (문의 항목만 제외 — 제출 서류 문단은 조건만 보존하고 지원금에 연결하지 않음)
    stated_lines = [(it["section"], it["evidence"], rules._ws(it["amount"])) for it in groups["stated"]]
    clauses = []
    for si, sec in enumerate(sections):
        if sec["category"] == "contact":
            continue
        for li, line in enumerate(sec["lines"]):
            if not line:
                continue
            kvm = _KV_TARGET.match(line)
            for c in split_clauses(line, cost_names):
                clauses.append(_make_clause(c, len(clauses), line, si, li, sec, cost_names, kvm, stated_lines))

    # 지원 비율·전액 지원 구절 → 독립 후보 지원금 (금액 지원금이 있어도 만듦 — 같은 지원금인지는 3단위)
    #  단, 금액 지원금의 금액 구절이거나 그 지원금 이름이 적힌 구절이면 그 지원금의 말로 봄
    for c in clauses:
        f, rc = c["flags"], c["rc"]
        if c["stated_line"] or c["docs_section"] or not f["positive"] or f["neg_pred"] or f["double_neg"]:
            continue  # 부정된 지원 서술어·이중 부정이 있는 구절은 지원금으로 만들지 않음
        if f["neg_unclear"] or f["self_pay"] or f["discount"]:
            continue
        if f["neg"] and not any(r["role"] == "excluded" for r in c["roles"]):
            continue
        if _link(c, [s for s in supports if s["source"] == "item"], sections, cost_names, use_section=False)[0]:
            continue
        if rc["candidates"] or rc["problems"]:
            source = "rate"
        elif f["full"] and any(r["role"] in _TARGET_ROLES for r in c["roles"]):
            source = "full"
        else:
            continue
        s = _support(f"s{len(supports) + 1}", source, c["line"], c["section"], sections)
        s["_own"] = c["index"]
        supports.append(s)

    # 구절 → 지원금 연결과 적용 (명확한 근거가 없으면 연결하지 않음)
    doc_issues, doc_conditions, doc_schedules, doc_sched_notes = [], [], [], []

    def keep_unlinked(c):
        """지원금 하나에 연결하지 못한 구절의 조건·예상 지급 일정(제외한 표현 포함)을 원문 근거와 함께 보존"""
        for rec in _clause_conditions(c, linked=False):
            rec = {**rec, "blocks_confirmed": rec["type"] != "late"}
            if rec not in doc_conditions:
                doc_conditions.append(rec)
        if not c["docs_section"]:
            scheds, notes = _payout_schedule(c, today)
            for bucket, recs in ((doc_schedules, scheds), (doc_sched_notes, notes)):
                for rec in recs:
                    if rec not in bucket:
                        bucket.append(rec)

    for c in clauses:
        linked, link = _link(c, supports, sections, cost_names)
        c["supports"], c["link"] = [s["id"] for s in linked], link
        if len(linked) == 1:
            _apply_clause(linked[0], c, link, today)
            continue
        keep_unlinked(c)  # 여러 지원금에 걸친 구절·연결되지 않은 구절의 조건·일정도 버리지 않음
        if len(linked) > 1:
            for s in linked:  # 한 구절이 여러 지원금을 말함 → 어느 쪽 관계인지 단정하지 않음
                _issue(s["issues"], "shared_clause", c["text"], c["line"])
        elif _has_relation(c):
            _issue(doc_issues, "unlinked_relation" if supports else "support_without_amount", c["text"], c["line"])
        # [수정 2단계 A·B] 어느 지원금에도 연결되지 않은 '적용·반영 시기' 안내가 다른 시기를 말함
        #  ('※ 위 금액은 다음 달부터 반영됩니다') → 어느 지원금의 시기인지 몰라 지원금 계산 보류 (기존 연결 불명 관계)
        #  시기 표현이 든 원문 구절·줄·위치를 함께 남김
        elif (supports and _period_unclear(c["text"]) and _PERIOD_APPLY.search(c["text"])
              and not (c["stated_line"] or c["docs_section"])):
            _issue_at(doc_issues, "unlinked_relation", c["text"], c["line"], _period_where(c))
        if not linked and c["flags"]["unsure"] and not (c["stated_line"] or c["docs_section"]):
            _issue(doc_issues, "support_unsure", c["text"], c["line"])  # 보존만 (다른 지원금 검증은 막지 않음)

    doc_block = any(i["code"] == "unlinked_relation" for i in doc_issues)
    for s in supports:
        _finish_support(s, pays, doc_block)
    # 대상 비용이 겹치는 지원금 기록 (독립 지원금인지 중복 안내인지는 3단위의 엄격 기준으로 판단)
    for s in supports:
        s["overlaps"] = [o["id"] for o in supports if o is not s and set(o["targets"]) & set(s["targets"])]

    # 지원 기관: 그 지원금만 있는 같은 문단의 기관 줄일 때만 (지원금이 하나뿐이라는 이유로 문서 전체 값을 쓰지 않음)
    providers = [(si, li, m[1], ln) for si, sec in enumerate(sections) for li, ln in enumerate(sec["lines"]) if ln
                 for m in [_PROVIDER.match(ln)] if m]
    values = _uniq(v for _, _, v, _ in providers)
    for s in supports:
        own = [p for p in providers if p[0] == s["section"]
               and [x["id"] for x in supports if x["section"] == p[0]] == [s["id"]]]
        if len({p[2] for p in own}) == 1:
            si, li, value, ln = own[0]
            s["provider"] = value
            s["provider_evidence"] = {"text": ln, "where": {"clause": None, "section": si, "line_index": li,
                                                            "start": None}}
        for k in [k for k in s if k.startswith("_")]:
            del s[k]  # 판단 중에만 쓴 칸 지우기

    recipients = [rules.item_text(ln) for sec in sections if sec["category"] == "eligibility"
                  for ln in sec["lines"] if ln]
    return {"sections": sections, "items": items, "pays": pays, "stated": stated, "unresolved": unresolved,
            "supports": supports, "clauses": clauses, "doc_issues": doc_issues, "doc_conditions": doc_conditions,
            "doc_payout_schedules": doc_schedules, "doc_payout_schedule_notes": doc_sched_notes,
            "confirmed_blocked": any(r["blocks_confirmed"] for r in doc_conditions),
            "providers": values, "recipients": recipients}


# ==========================================
# 5. (3단위) 항목별 지원금 및 공통 계산
# ==========================================
# 2단위 관계 판단 결과(analyze_relations)만 받아 지원금 금액을 계산합니다. 원문을 다시 해석하지 않고, 결과도 바꾸지 않습니다.
# - 계산은 공통 함수 _apply_to_cost 하나만 씀 (단일 항목·항목별·전체 기준이 모두 같은 규칙)
#     정액·전액·정률 → 확정 근거 금액 / 최대 비율·금액 한도 → 범위(0~최대)
#     정수 분수로 원 단위에 정확히 떨어질 때만 계산 (반올림하지 않음)
# - 항목별 연결: 대상 비용이 하나이거나, 비용마다 계산 근거가 있을 때(여러 비용 전액·항목별 비율)만
#   여러 비용에 대한 정액·금액 한도·전체 기준 비율은 나누지 않고 전체 금액만 계산 (total_only — 임의 배분 금지)
# - 관계 검증(relation_verified)을 통과하지 못한 지원금은 계산하지 않음
# - 대상 비용이 겹치는 지원금은 같은 지원사업의 반복 안내라는 명확한 근거가 있을 때만 하나로 봄.
#   아니면 확인 필요(overlap) — 중복 차감 금지, 합계 계산 차단
# - 지원금 합계 줄은 포함 범위의 실제 근거(비용 목록 / 바로 위에 이어진 지원금 줄)가 있을 때만 대조
# - 조건부·범위 지원금은 '조건 충족 시 계산값(if_met)'과 '받을 수 있는 범위(possible, 최소 0원)'를 구분하고 합산하지 않음
# - confirmed_basis는 '계산 근거가 확인된 금액'일 뿐 실제 지급 보장 금액이 아님 (actual_status는 항상 'unknown')
# - 성격 불명 금액·문서 확인 필요(doc_blocks)가 있으면 합계를 만들지 않고, 이후 단위에서 계산값을 쓸 수 없게 막음
#   (4·5단위는 usable_supports()로만 지원금 계산값을 가져감)
# - 지금 낼 금액·예상 부담금·원문 가림·A안·원문 납부액과의 최종 충돌 검사는 4단위 이후에서 함

# 계산하지 못한 이유 → (확인 필요 종류, 안내 문구)
_CALC_MESSAGES = {
    "rounding": ("rounding", "지원 비율을 적용한 금액이 원 단위로 떨어지지 않아 계산하지 않았어요."),
    "over": ("over", "지원금이 대상 비용보다 커서 계산하지 않았어요."),
    "cap_over_cost": ("over", "지원 한도가 대상 비용보다 크고, 실제 비용까지만 지원한다는 근거가 없어 계산하지 않았어요."),
    "overlap": ("unverified", "같은 비용에 지원금이 여러 개 연결되어 같은 지원금인지 확인이 필요해요."),
    "support_total_mismatch": ("mismatch", "원문의 지원금 합계와 항목별 지원금의 합이 달라 계산하지 않았어요."),
    "support_total_unclear": ("unverified", "지원금 합계가 항목별 지원금의 합계인지 별도 지원금인지 알 수 없어 계산하지 않았어요."),
}
_CALC_DEFAULT = ("unverified", "지원 관계나 금액을 원문으로 확인하지 못해 계산하지 않았어요.")
# 지원금 합계 이름이 '앞에 적힌 지원금'을 가리킴: '위 지원금 합계', '상기 지원금 총액', '항목별 지원금 합계'
#  (서류 전체의 모든 지원금으로 보지 않음 — _preceding_run으로 실제 연결 근거를 확인)
_TOTAL_ALL = re.compile(r"(?<![가-힣])(?:위|상기|앞의)\s*(?:지원|환급)|항목별\s*(?:지원|환급)")
# 반복 참조 말 ('위 청년교육 지원금', '상기 청년교육 지원금') — 바로 뒤에 지원사업 이름 전체가 와야 함 (_same_support)
_REPEAT_LEAD = r"(?<![가-힣])(?:위|상기|앞의)\s*"
# 반복 안내가 아니라 다른 지원임을 뜻하는 말 ('위 지원금과 별도로', '추가 지원', '따로', '이외', '외에')
_SEPARATE = re.compile(r"별도|추가|따로|별개|이외|(?<!제)외(?:에|의|로)|더하여|더해")


def _calc_scope(s: dict) -> tuple:
    """2단위 지원금 기록 → 계산 방식. 반환: (방식, 오류 이유)
    방식 {scope, value, rate, cost_limited, cost_limit_evidence}
      금액 항목: fixed(정액) / cap(금액 한도·최대) — 정확한 원 단위 금액일 때만
      전액 구절: full / 비율 구절: rate (2단위 관계 검증 + 저장 형식 검사를 통과한 비율만, 정률·최대 비율은 rate.kind)
    금액 항목에 전액 표현이 함께 있으면 방식이 하나로 정해지지 않으므로 확인 필요 (full_and_amount)"""
    src = s.get("source")
    if src == "item":
        if s.get("full"):
            return None, "full_and_amount"
        if not _is_won(s.get("amount")) or s.get("amount_kind") not in ("fixed", "cap"):
            return None, "amount"
        scope, value, rate = s["amount_kind"], s["amount"], None
    elif src == "full":
        if s.get("full") is not True:
            return None, "scope"
        scope, value, rate = "full", None, None
    elif src == "rate":
        if not _valid_rate(s.get("rate")):
            return None, "rate_invalid"
        scope, value, rate = "rate", None, s["rate"]
    else:
        return None, "scope"
    limits = [x["text"] for x in s.get("cost_limit") or []]
    return {"scope": scope, "value": value, "rate": rate, "cost_limited": bool(limits),
            "cost_limit_evidence": limits}, None


def _apply_to_cost(sc: dict, cost) -> tuple:
    """비용 하나(또는 전체 대상 비용 합)에 지원 방식을 적용한 (최소, 최대) 지원 금액. 안 되면 (None, 이유)
    단일 항목·항목별·전체 기준 계산이 모두 이 함수만 사용 (서로 다른 기준을 쓰지 않음)
      fixed : (금액, 금액)   — 비용보다 크면 over
      full  : (비용, 비용)
      rate  : 정률 (x, x) / 최대 비율 (0, x)   — 원 단위로 안 떨어지면 rounding (반올림 안 함)
      cap   : (0, 한도)      — 한도가 비용보다 크면 '실제 비용까지만 지원' 근거가 있을 때만 (0, 비용), 없으면 cap_over_cost"""
    if not isinstance(sc, dict) or not _is_won(cost):
        return None, "amount"
    scope = sc.get("scope")
    if scope == "fixed":
        v = sc.get("value")
        if not _is_won(v):
            return None, "amount"
        return ((v, v), None) if v <= cost else (None, "over")
    if scope == "full":
        return (cost, cost), None
    if scope == "rate":
        rate = sc.get("rate")
        if not _valid_rate(rate):
            return None, "rate_invalid"
        x = _rate_amount(cost, rate)
        if x is None:
            return None, "rounding"
        return ((x, x), None) if rate["kind"] == "fixed" else ((0, x), None)
    if scope == "cap":
        v = sc.get("value")
        if not _is_won(v):
            return None, "amount"
        if v <= cost:
            return (0, v), None
        return ((0, cost), None) if sc.get("cost_limited") else (None, "cap_over_cost")
    return None, "scope"


def _amount_type(lo: int, hi: int, conditional: bool) -> str:
    """금액 종류
    max_only            : 범위만 있음 (금액 한도·최대 비율)
    conditional_expected: 지급 조건이 있음 — 조건이 충족될 때의 예상 지원금 (충족 여부는 모름)
    confirmed_basis     : 계산 근거가 원문으로 확인된 금액 — 실제 지급 보장 금액이 아님 (actual_status는 unknown)"""
    if lo != hi:
        return "max_only"
    return "conditional_expected" if conditional else "confirmed_basis"


def _possible(lo: int, hi: int, conditional: bool) -> dict:
    """원문 근거상 받을 수 있는 금액 범위 (실제 지급 여부는 확인하지 않음 — actual_status는 unknown)
    조건부·범위 지원금은 최소 0원: 조건 충족 시 계산값을 '보장된 최소 금액'으로 쓰지 않음
    confirmed_basis도 '계산 근거가 확정'이라는 뜻일 뿐 지급 확정이 아님"""
    return {"min": 0 if (conditional or lo != hi) else lo, "max": hi}


def _invalidate(r: dict, status: str, reason: str) -> None:
    """계산을 무효로 할 때, 확정·유효 계산값으로 오해될 수 있는 값을 모두 지움
    원문 금액(stated_amount·amount_text)·근거 줄(evidence)·실패 이유(reason·issues)는 그대로 보존"""
    r.update(status=status, reason=reason, rows=[], min=None, max=None, base=None,
             amount_type=None, possible=None, usable=False)


def _target_check(sup: dict, pay: dict) -> tuple:
    """대상 비용 하나의 연결 검증. 반환: (대상 근거, 오류 이유)
    - 그 지원금의 대상이고 제외 항목이 아님
    - 대상 역할이 승인된 4종(name·direct·list·kv) 중 하나
    - 비용 원문 줄·지원 근거 줄이 원문에 정확히 한 번 있음 (line_ref가 있음)
    - 비용 금액이 0 이상 정수"""
    if pay["id"] not in sup["targets"] or pay["id"] in sup["excluded"]:
        return None, "target"
    te = next((e for e in sup["target_evidence"] if e["pay"] == pay["id"] and e.get("role") in _TARGET_ROLES), None)
    if te is None:
        return None, "target_role"
    if pay["line_ref"] is None:
        return None, "cost_evidence"
    if sup["line_ref"] is None:
        return None, "basis_evidence"
    if not _is_won(pay["amount"]):
        return None, "amount"
    return te, None


def _item_row(sup: dict, sc: dict, pay: dict, rng: tuple, conditional: bool) -> tuple:
    """항목별 지원금 한 줄과 검증 결과. 반환: (행, 오류 이유) — 하나라도 실패하면 행을 만들지 않음
    검증: 대상 연결(_target_check) / 0 ≤ 최소 ≤ 최대 ≤ 비용 / 비율이면 형식 정상
    min·max = 조건 충족 시 원문 근거 계산값, possible = 받을 수 있는 범위 (조건부·범위는 최소 0원)"""
    te, err = _target_check(sup, pay)
    if err:
        return None, err
    lo, hi = rng
    if not (_is_won(lo) and _is_won(hi) and lo <= hi <= pay["amount"]):
        return None, "range"
    if sc["rate"] is not None and not _valid_rate(sc["rate"]):
        return None, "rate_invalid"
    return {
        "support": sup["id"], "cost": pay["id"], "cost_name": pay["name"], "cost_amount": pay["amount"],
        "min": lo, "max": hi, "possible": _possible(lo, hi, conditional), "calc": sc["scope"],
        "rate": sc["rate"]["text"] if sc["rate"] else None,
        "amount_type": _amount_type(lo, hi, conditional),
        "cost_evidence": {"text": pay["evidence"], "line_ref": list(pay["line_ref"])},      # 납부 항목 원문 줄
        "basis_evidence": {"text": sup["evidence"], "line_ref": list(sup["line_ref"])},    # 지원 금액·비율·전액 원문 줄
        "target_role": te["role"], "target_where": te["where"],
        # 금액 한도를 실제 비용까지로 줄였을 때의 원문 근거
        "cost_limit_evidence": list(sc["cost_limit_evidence"]) if sc["scope"] == "cap" and hi == pay["amount"] else [],
        "per_person": sup["per_person"],
    }, None


def _calc_fail(reason: str) -> dict:
    return {"status": "unverified", "reason": reason, "rows": [], "min": None, "max": None, "base": None}


def _support_amount(sup: dict, sc: dict, pays: list, conditional: bool) -> dict:
    """지원금 하나의 금액 계산. 반환 {status, reason, rows, min, max, base}
    status: itemized(항목별 금액 확인) / total_only(전체 금액만 — 임의 배분 안 함) / unverified(확인 필요)
    대상 검증 (개수만 비교하지 않음 — 한 비용의 중복이 다른 대상의 누락을 숨기지 않게):
      대상 id 중복 없음 / 이름 중복 없음 / id·이름 개수 같음 → 아니면 target_duplicate
      연결된 납부 항목 id 집합 = 대상 id 집합 → 아니면 target_unlinked
      id마다 연결된 이름 = 그 납부 항목의 비용 이름 → 아니면 target_name_mismatch
      비율: single은 대상 1개, per_item은 2개 이상, 비율 대상 이름 = 지원 대상 이름 → 아니면 rate_scope
    - 항목별: 대상 비용이 하나, 또는 전액, 또는 항목별(single·per_item) 비율 → 비용마다 _apply_to_cost
    - 전체만: 여러 비용에 대한 정액·금액 한도·전체 기준 비율 → 대상 비용 합에 _apply_to_cost 한 번
    - 같은 비용 위치가 반복되거나 한 행이라도 검증에 실패하면 지원금 전체를 unverified로 (상위 성공 차단)"""
    ids, names = list(sup["targets"]), list(sup["target_names"])
    keys = [rules.compact(n) if isinstance(n, str) else "" for n in names]
    if (len(set(ids)) != len(ids) or len(names) != len(ids) or "" in keys or len(set(keys)) != len(keys)):
        return _calc_fail("target_duplicate")
    if not ids:
        return _calc_fail("target_missing")
    tp = [p for p in pays if p["id"] in ids]
    if {p["id"] for p in tp} != set(ids) or len(tp) != len(ids):
        return _calc_fail("target_unlinked")  # 대상 일부가 납부 항목과 연결되지 않음
    name_of = dict(zip(ids, keys))
    if any(name_of[p["id"]] != rules.compact(p["cost_ref"] or "") for p in tp):
        return _calc_fail("target_name_mismatch")
    if sc["scope"] == "rate":
        rate, n = sc["rate"], len(tp)
        if (rate["basis"] == "single" and n != 1) or (rate["basis"] == "per_item" and n < 2):
            return _calc_fail("rate_scope")  # 비율 적용 범위와 실제 대상 수가 맞지 않음
        if sorted(rules.compact(t) for t in rate["targets"]) != sorted(keys):
            return _calc_fail("rate_scope")  # 비율 대상과 지원 대상이 다름
    refs = [tuple(p["line_ref"]) if p["line_ref"] else None for p in tp]
    if None in refs or len(set(refs)) != len(refs):
        return _calc_fail("cost_evidence")
    per_item = (len(tp) == 1 or sc["scope"] == "full"
                or (sc["scope"] == "rate" and sc["rate"]["basis"] in ("single", "per_item")))
    if per_item:
        rows = []
        for p in tp:
            rng, why = _apply_to_cost(sc, p["amount"])
            if why:
                return _calc_fail(why)
            row, err = _item_row(sup, sc, p, rng, conditional)
            if err:
                return _calc_fail(err)
            rows.append(row)
        return {"status": "itemized", "reason": None, "rows": rows, "min": sum(r["min"] for r in rows),
                "max": sum(r["max"] for r in rows), "base": sum(p["amount"] for p in tp)}
    for p in tp:
        err = _target_check(sup, p)[1]
        if err:
            return _calc_fail(err)
    base = sum(p["amount"] for p in tp)
    rng, why = _apply_to_cost(sc, base)
    if why:
        return _calc_fail(why)
    return {"status": "total_only", "reason": None, "rows": [], "min": rng[0], "max": rng[1], "base": base}


def _same_support(a: dict, b: dict, sca, scb, sups: list) -> bool:
    """대상 비용이 겹치는 두 지원금이 '같은 지원사업의 반복 안내'인지 — 아래를 모두 만족할 때만 True
    (하나라도 확인되지 않으면 False → 호출한 쪽에서 overlap으로 처리하고 합계 계산을 막음)
    ① 두 지원금 모두 관계 검증 통과, 원문 위치(line_ref)가 확인되고 서로 다른 줄
    ② 지원사업 이름: 둘 다 있고 일반 이름('지원금')이 아니며 같음 (뒤 줄 이름 앞의 '위·상기·앞의'는 빼고 비교)
    ③ 지원 기관: 둘 다 원문 근거가 있고 같음 (기관 정보가 없으면 같은 사업이라는 근거가 없음)
    ④ 반복 안내의 참조 관계 (2단위 _REPEAT·repeat 표시는 쓰지 않고 여기서 직접 확인):
       - 뒤에 적힌 지원금의 '자기 금액 줄'에 '위·상기·앞의' + 앞 지원금의 사업 이름 전체가 붙어 있음
         ('상기 청년교육 지원금' ○ / '위 지원금'처럼 이름이 없거나 다른 이름이면 ×)
       - 그 줄에 별도·추가·따로·이외 같은 '다른 지원'을 뜻하는 말이 없음 ('위 지원금과 별도로' ×)
       - 앞 지원금의 줄에는 그런 참조가 없고, 뒤 줄보다 앞에 같은 이름의 지원금이 정확히 하나(앞 지원금)뿐
    ⑤ 계산 방식(금액·비율·한도 근거)·대상·제외·지원 방법·1인 기준·조건·지급 일정이 모두 같음
    (이름·금액·조건이 같다는 이유만으로 같은 지원금으로 보지 않음)"""
    if not (a["relation_verified"] and b["relation_verified"] and sca and scb):
        return False
    if not (a["line_ref"] and b["line_ref"]) or tuple(a["line_ref"]) == tuple(b["line_ref"]):
        return False
    first, later = (a, b) if tuple(a["line_ref"]) < tuple(b["line_ref"]) else (b, a)

    def core(s):
        n = s["name"] if isinstance(s["name"], str) else ""
        return rules.compact(re.sub(r"^\s*(?:위|상기|앞의)\s*", "", n))

    name = core(first)
    if not name or core(later) != name or _GENERIC_SUPPORT.match(name):
        return False
    if (first["provider"] is None or first["provider"] != later["provider"]
            or first["provider_evidence"] is None or later["provider_evidence"] is None):
        return False
    ref = re.compile(_REPEAT_LEAD + _name_pattern(name) + _NAME_FOLLOW)
    if not ref.search(later["evidence"]) or _SEPARATE.search(later["evidence"]):
        return False
    if ref.search(first["evidence"]) or _SEPARATE.search(first["evidence"]):
        return False
    earlier = [s["id"] for s in sups if s["line_ref"] and tuple(s["line_ref"]) < tuple(later["line_ref"])
               and core(s) == name]
    if earlier != [first["id"]]:
        return False

    def key(s, sc):
        rate = sc["rate"]
        return (sc["scope"], sc["value"], sc["cost_limited"],
                None if rate is None else (rate["numerator"], rate["denominator"], rate["kind"], rate["basis"]),
                tuple(sorted(s["targets"])), tuple(sorted(s["excluded"])), s["method"], s["provider"],
                s["per_person"], tuple(sorted((c["type"], c["text"]) for c in s["conditions"])),
                tuple(sorted(str((r["type"], r["date"], r["date_end"], r["month"], r["base_event"], r["offset"]))
                             for r in s["payout_schedule"])), s["payout_schedule_status"])
    return key(a, sca) == key(b, scb)


def _preceding_run(sections: list, ref, live: list) -> list:
    """'위·항목별 지원금 합계' 줄이 실제로 가리키는 지원금 (같은 문단이라는 이유만으로 정하지 않음)
    - 합계 줄 바로 위에, 빈 줄 외의 다른 줄 없이 이어진 지원금 줄들만 포함 (다른 줄에서 끊기면 그 위는 포함하지 않음)
    - 같은 문단에서 합계 줄보다 앞에 있는 지원금이 이 연속 줄 밖에도 있으면 범위를 단정하지 않음 → 빈 목록
    - 합계 줄 위치(line_ref)가 불분명하면 빈 목록"""
    if not (isinstance(ref, list) and len(ref) == 2):
        return []
    si, li = ref
    lines = sections[si]["lines"]
    by_line = {}
    for s in live:
        if s["line_ref"] and s["line_ref"][0] == si:
            by_line.setdefault(s["line_ref"][1], []).append(s)
    run, k = [], li - 1
    while k >= 0:
        if not (lines[k] or "").strip():
            k -= 1
            continue
        if k not in by_line:
            break
        run = by_line[k] + run
        k -= 1
    before = {s["id"] for k2, ss in by_line.items() if k2 < li for s in ss}
    return run if run and {s["id"] for s in run} == before else []


def _check_support_total(it: dict, rel: dict, results: dict) -> dict:
    """원문의 '지원금 합계·총액·소계' 줄 하나를 항목별 지원금과 대조합니다. (이 줄을 지원금으로 따로 빼지 않음)
    status: matched(포함 지원금의 합과 같음 — 요약으로만 보존) / mismatch(다름 — 포함 지원금 계산 무효)
            / unclear(포함 범위를 알 수 없거나 대조할 수 없음) / standalone(다른 지원금 없이 합계 줄만 있음 —
            지원 방식·대상을 원문으로 확인하지 못해 계산하지 않음)
    포함 범위의 실제 근거:
      이름의 비용 목록('교재비·실습비 지원금 합계', '교재비 지원금 소계') → 그 비용만 대상으로 하는 지원금, 목록 전부가 덮여야 함
      '위·상기·항목별 지원금' → 합계 줄 바로 위에 이어진 지원금 줄만 (_preceding_run)"""
    sups, pays = rel["supports"], rel["pays"]
    rec = {"name": it["name"], "amount": it["amount"], "amount_text": it["amount_text"], "evidence": it["evidence"],
           "line_ref": it["line_ref"], "included": [], "calculated": None, "status": "unclear", "reason": None}
    live = [s for s in sups if results[s["id"]]["status"] != "merged"]
    name = it["name"] if isinstance(it["name"], str) else ""
    core = _SUPPORT_SUFFIX.sub("", _TOTAL_WORD.sub(" ", name).strip()).strip()
    listed = _clean_cost_list(core, [p["cost_ref"] for p in pays if p["cost_ref"]]) if core else None
    if _TOTAL_ALL.search(name):
        included = _preceding_run(rel["sections"], it["line_ref"], live)
        if not included:
            rec["reason"] = "support_total_scope"  # 실제 연결 근거로 포함 범위를 확인하지 못함
            return rec
    elif listed:
        keys = {rules.compact(n) for n in listed}
        included = [s for s in live if s["target_names"] and {rules.compact(n) for n in s["target_names"]} <= keys]
        if {rules.compact(n) for s in included for n in s["target_names"]} != keys:
            rec["reason"] = "support_total_scope"  # 적힌 항목 중 지원금이 확인되지 않은 항목이 있음
            return rec
    elif live:
        rec["reason"] = "support_total_unclear"  # 합계인지 별도 지원금인지 모름 → 지원금 모두 계산 무효 (중복 차감 방지)
        for s in live:
            _invalidate(results[s["id"]], "unclear", "support_total_unclear")
        return rec
    else:
        rec.update(status="standalone", reason="support_total_unverified")
        return rec
    rec["included"] = [s["id"] for s in included]
    vals = [results[s["id"]] for s in included]
    if not _is_won(it["amount"]) or not vals or any(
            r["status"] not in ("itemized", "total_only") or r["min"] != r["max"] for r in vals):
        rec["reason"] = "support_total_uncomparable"  # 금액을 읽지 못했거나 포함 지원금이 범위·미검증
        return rec
    rec["calculated"] = sum(r["max"] for r in vals)
    if rec["calculated"] == it["amount"]:
        rec["status"] = "matched"
    else:
        rec.update(status="mismatch", reason="support_total_mismatch")
        for r in vals:
            _invalidate(r, "unverified", "support_total_mismatch")
    return rec


def item_supports(rel: dict) -> dict:
    """2단위 결과(analyze_relations)로 항목별 지원금과 지원금 합계를 계산합니다. (rel은 바꾸지 않음)

    반환 {supports, costs, total_checks, support_totals, doc_blocks, plan_ready, checks}
      supports: 지원금별 계산 [{id, name, source, scope, rate, status, reason, issues, stated_amount, amount_text,
                amount_type, min, max, possible, base, rows, targets, excluded, merged_from, merged_into, evidence,
                conditional, per_person, method, cost_limit_evidence, doc_blocked, usable, actual_status}]
                status : itemized / total_only / unverified / unclear(겹침·합계 불명) / merged(반복 안내 — 다른 지원금에 포함)
                min·max: 조건이 충족될 때의 원문 근거 계산값 / possible: 받을 수 있는 범위 (조건부·범위는 최소 0원)
                rows   : 항목별 지원금 (_item_row 형식 — 비용·금액·계산 방식·원문 근거 2종·대상 역할)
                usable : 이후 단위가 계산에 쓸 수 있음 (plan_ready이고 계산 성공일 때만 True)
      costs   : 비용별 상태 [{cost, name, amount, status, supports, excluded_by, amount_type, min, max, possible,
                evidence, line_ref}]
                status: supported(항목별 지원금 확인) / total_only(전체 지원금의 대상 — 항목별 금액은 원문에 없음)
                        / excluded(지원 제외) / target_unverified_amount(대상은 확인, 금액 미검증)
                        / unclear(겹침·관계 미검증) / not_mentioned(지원 언급 없음)
                ※ plan_ready가 False이면 여기 남은 개별 계산값을 확정 금액으로 쓰거나 표시하지 않음
      total_checks  : 원문 지원금 합계 줄 대조 결과 (_check_support_total)
      support_totals: {confirmed, conditional, max_possible} — 이후 단위·저장 데이터 검증도 이 형식을 그대로 씀
                confirmed   : 모든 지원금이 confirmed_basis일 때만 합계 (계산 근거 확인 금액 — 지급 보장 아님)
                conditional : 조건부·범위 지원금 목록 [{support, if_met: {min, max}, possible: {min, max}}] — 합산하지 않음
                              (여러 지원금을 함께 받을 수 있는지 원문으로 확인되지 않음)
                max_possible: 모두 confirmed_basis면 confirmed와 같음 / 지원금이 하나면 그 최대값 / 그 밖에는 None
                확인 필요 지원금·합계 줄 불명·doc_blocks가 하나라도 있으면 모두 None·빈 목록
                지원금이 없는 서류도 None·빈 목록 (지원금 정보를 만들지 않음)
      doc_blocks: 지원금 계산에 영향을 주는 문서 전체의 미확인 정보 [{reason, text, evidence}]
                  성격 불명 금액(unresolved 중 support_total 외) / 문서 확인 필요(doc_issues 전체)
      plan_ready: 이후 단위(확정 납부액·예상 부담금)가 지원금 계산값을 쓸 수 있는 상태인지
      checks  : 확인 필요 항목 (_check 형식)
    ※ 2단위 정보 반영: relation_verified(미통과 → 계산 안 함) / overlaps(반복 안내 근거 없으면 확인 필요)
      / 지원금별 conditions·confirmed_blocked(조건부) / unresolved·doc_issues(doc_blocks)
    ※ 실제 지급 여부(actual_status)는 항상 unknown입니다."""
    pays, sups = rel["pays"], rel["supports"]
    doc_conditional = rel.get("confirmed_blocked") is True  # 연결되지 않은 자격·지급 조건 → 조건부로만
    doc_blocks = [{"reason": "unresolved_amount", "text": it["name"], "evidence": it["evidence"]}
                  for it in rel["unresolved"] if it.get("reason") != "support_total"]
    doc_blocks += [{"reason": i["code"], "text": i["text"], "evidence": i["evidence"]} for i in rel["doc_issues"]]
    by_id = {s["id"]: s for s in sups}
    results, scopes = {}, {}
    for s in sups:
        sc, err = _calc_scope(s)
        scopes[s["id"]] = sc
        r = results[s["id"]] = {
            "id": s["id"], "name": s["name"], "source": s["source"], "scope": sc["scope"] if sc else None,
            "rate": sc["rate"]["text"] if sc and sc["rate"] else None, "status": None, "reason": None,
            "issues": [i["code"] for i in s["issues"]],
            "stated_amount": s["amount"], "amount_text": s["amount_text"],  # 원문 금액 (계산이 무효여도 보존)
            "amount_type": None, "min": None, "max": None, "possible": None, "base": None, "rows": [],
            "targets": list(s["targets"]), "excluded": list(s["excluded"]),
            "merged_from": [], "merged_into": None, "evidence": [s["evidence"]],
            "conditional": bool(s["conditions"]) or doc_conditional, "per_person": s["per_person"],
            "method": s["method"], "cost_limit_evidence": list(sc["cost_limit_evidence"]) if sc else [],
            "doc_blocked": bool(doc_blocks), "usable": False, "actual_status": "unknown",
        }
        if not s["relation_verified"]:
            _invalidate(r, "unverified", "relation_unverified")
        elif err:
            _invalidate(r, "unverified", err)

    # ① 대상 비용이 겹치는 지원금: 같은 지원사업의 반복 안내로 확인되면 하나로, 아니면 확인 필요 (중복 차감·임의 선택 금지)
    def primary(sid):
        return results[sid]["merged_into"] or sid

    for i, a in enumerate(sups):
        for b in sups[i + 1:]:
            if b["id"] not in a["overlaps"]:
                continue
            ra, rb = results[a["id"]], results[b["id"]]
            if (ra["merged_into"] is None and rb["merged_into"] is None and ra["status"] is None
                    and rb["status"] is None and _same_support(a, b, scopes[a["id"]], scopes[b["id"]], sups)):
                rb.update(status="merged", merged_into=a["id"])
                ra["merged_from"].append(b["id"])
                if b["evidence"] not in ra["evidence"]:
                    ra["evidence"].append(b["evidence"])
            else:
                for sid in (primary(a["id"]), primary(b["id"])):
                    rr = results[sid]
                    if rr["status"] is None:
                        _invalidate(rr, "unclear", "overlap")
                    elif "overlap" not in rr["issues"]:
                        rr["issues"].append("overlap")  # 이미 확인 필요인 지원금에도 겹침 사실을 남김

    # ② 금액 계산 (공통 계산 함수만 사용)
    for s in sups:
        r = results[s["id"]]
        if r["status"] is not None:
            continue
        out = _support_amount(s, scopes[s["id"]], pays, r["conditional"])
        r.update(out)
        if out["status"] in ("itemized", "total_only"):
            ranged = out["min"] != out["max"] or any(x["amount_type"] == "max_only" for x in out["rows"])
            r["amount_type"] = "max_only" if ranged else _amount_type(out["min"], out["max"], r["conditional"])
            r["possible"] = _possible(out["min"], out["max"], r["conditional"] or ranged)
        else:
            _invalidate(r, out["status"], out["reason"])

    # ③ 원문의 지원금 합계 줄 대조 (포함 범위의 실제 근거가 있을 때만)
    total_checks = [_check_support_total(it, rel, results)
                    for it in rel["unresolved"] if it.get("reason") == "support_total"]

    # ④ 이후 단위에서 쓸 수 있는지·지원금 합계
    live = [r for r in results.values() if r["status"] != "merged"]
    ok = [r for r in live if r["status"] in ("itemized", "total_only")]
    blocked = (bool(doc_blocks)
               or any(r["status"] in ("unverified", "unclear") for r in live)
               or any(t["status"] != "matched" for t in total_checks))
    if ok and sum(r["max"] for r in ok) > sum(r["base"] for r in ok):
        blocked = True  # 지원금 합이 대상 비용 합보다 큼 (있을 수 없는 관계)
    plan_ready = bool(ok) and not blocked
    for r in ok:
        r["usable"] = plan_ready
    totals = {"confirmed": None, "conditional": [], "max_possible": None}
    if plan_ready:
        if all(r["amount_type"] == "confirmed_basis" for r in ok):
            totals["confirmed"] = sum(r["min"] for r in ok)
            totals["max_possible"] = totals["confirmed"]
        elif len(ok) == 1:
            totals["max_possible"] = ok[0]["max"]  # 지원금 하나의 최대값 (합산 아님)
        # 조건부·범위 지원금은 지원금별로만 (조건 충족 시 계산값과 받을 수 있는 범위를 구분, 합산하지 않음)
        totals["conditional"] = [{"support": r["id"], "if_met": {"min": r["min"], "max": r["max"]},
                                  "possible": dict(r["possible"])}
                                 for r in ok if r["amount_type"] != "confirmed_basis"]

    # ⑤ 비용별 상태
    costs = []
    for p in pays:
        tgt = [r for r in live if p["id"] in r["targets"]]
        exc = [r for r in live if p["id"] in r["excluded"]]
        row = {"cost": p["id"], "name": p["name"], "amount": p["amount"], "status": "not_mentioned",
               "supports": [r["id"] for r in tgt], "excluded_by": [r["id"] for r in exc],
               "amount_type": None, "min": None, "max": None, "possible": None,
               "evidence": p["evidence"], "line_ref": p["line_ref"]}
        if len(tgt) > 1 or (tgt and exc):
            row["status"] = "unclear"
        elif tgt:
            r = tgt[0]
            if r["status"] == "itemized":
                item = next(x for x in r["rows"] if x["cost"] == p["id"])
                row.update(status="supported", amount_type=item["amount_type"], min=item["min"], max=item["max"],
                           possible=dict(item["possible"]))
            elif r["status"] == "total_only":
                row["status"] = "total_only"
            elif r["status"] == "unverified" and by_id[r["id"]]["relation_verified"]:
                row["status"] = "target_unverified_amount"
            else:
                row["status"] = "unclear"
        elif exc:
            row["status"] = "excluded"
        costs.append(row)

    # ⑥ 확인 필요 항목 (원문에 정보 없음과 관계·금액 미검증을 구분)
    checks = []
    if doc_blocks:
        checks.append(_check("unverified", "doc_blocks",
                             "서류에 성격을 알 수 없는 금액이나 지원금과 연결되지 않은 안내가 있어 지원금 합계를 확정하지 않았어요."))
    for r in live:
        if r["status"] in ("unverified", "unclear"):
            kind, text = _CALC_MESSAGES.get(r["reason"], _CALC_DEFAULT)
            checks.append(_check(kind, f"supports.{r['id']}", text))
        elif r["amount_type"] != "confirmed_basis":
            checks.append(_check("conditional", f"supports.{r['id']}",
                                 "조건이 충족될 때의 예상 지원금(또는 최대 지원 가능 금액)으로만 계산했어요. "
                                 "실제 지급 여부는 확인되지 않았어요."))
    for t in total_checks:
        if t["status"] == "mismatch":
            checks.append(_check("mismatch", "total_checks", _CALC_MESSAGES["support_total_mismatch"][1]))
        elif t["status"] != "matched":
            checks.append(_check("unverified", "total_checks", _CALC_MESSAGES["support_total_unclear"][1]))

    return {"supports": [results[s["id"]] for s in sups], "costs": costs, "total_checks": total_checks,
            "support_totals": totals, "doc_blocks": doc_blocks, "plan_ready": plan_ready, "checks": checks}


def usable_supports(calc: dict) -> list:
    """이후 단위(확정 납부액·예상 부담금)가 지원금 계산값을 가져가는 유일한 통로
    plan_ready가 True이고, usable이 True이며 doc_blocked가 아닌 계산 성공 지원금만 돌려줌
    (doc_blocks·확인 필요·겹침·합계 줄 불명이 하나라도 있으면 빈 목록 → 계산값이 잘못 쓰이지 않음)
    4·5단위에서 반드시 지킬 기준
      - 돌려받은 지원금 중 confirmed_basis가 아닌 것(conditional_expected·max_only)은 확정 선차감 금액으로 쓰지 않음
      - 조건부·범위 지원금이 여러 개여도 임의로 합산하지 않음
      - plan_ready가 False이면 item_supports 결과의 costs·supports에 남은 개별 값을 확정 금액으로 쓰거나 표시하지 않음
    ※ confirmed_basis도 '계산 근거가 확인된 금액'일 뿐 실제 지급 보장 금액이 아님"""
    if not isinstance(calc, dict) or calc.get("plan_ready") is not True:
        return []
    return [r for r in calc.get("supports") or [] if isinstance(r, dict) and r.get("usable") is True
            and r.get("doc_blocked") is False and r.get("status") in ("itemized", "total_only")]


# ==========================================
# 6. (4단위) 원문 가림 · 단일 납부액 · 원문에 적힌 금액 · A안
# ==========================================
# - 원문과 저장된 원문은 바꾸지 않음. 가린 사본(work)은 이 함수 안에서만 쓰고 저장하지 않음
# - 기존 payment_total은 고치지 않고 그대로 다시 씀 (원래 원문에 대한 결과도 바뀌지 않음)
# - 가린 사본의 값은 '가림 전후 비교'(원문 출처·구조·가림 위치·납부 항목·날짜·기한 연결)를 모두 통과할 때만 씀
# - 단일·복수 항목, 총 납부액, 원문 납부액, A안이 모두 같은 공통 검사(_common_blocks)를 거침
# - 원문 '지금 낼 금액'은 조건·충돌을 확인한 뒤에만 쓰고, 본인 부담금·'차감 후 납부액'으로 확정하지 않음
# - A안: 지원 관계가 불분명해도 지금 낼 금액이 원문에 분명하고 막는 이유가 하나도 없을 때만 그 금액만 확정
# - 계산값과 원문 금액의 최종 비교는 5단위에서 stated_conflict()로 함 (지원금 계산값은 이 단위에서 쓰지 않음)

_BASIS_MESSAGES = {
    "mask_unsafe_line": ("unverified", "지원금 문장에 납부 조건이나 다른 금액이 함께 있어 전체 비용을 계산하지 않았어요."),
    "mask_changed": ("unverified", "지원금 문장을 빼면 납부 항목이나 기한 연결이 달라져 전체 비용을 계산하지 않았어요."),
    "pay_condition": ("conditional", "납부 금액에 조건이 있어 실제로 낼 금액을 하나로 확정하지 않았어요."),
    "other_amount": ("unverified", "읽지 못한 금액 표기가 있어 금액을 확정하지 않았어요."),
    "unknown_amount": ("unverified", "성격을 알 수 없는 금액이 있어 금액을 확정하지 않았어요."),
    "items_only": ("unverified", "납부 항목별 금액만 안내하고 합계는 만들지 않았어요."),
    "total_mismatch": ("mismatch", "원문에 적힌 총 납부액과 항목 합계가 달라 확인이 필요해요."),
    "stated_conflict": ("mismatch", "원문에 적힌 납부액이 서로 달라 확인이 필요해요."),
    "burden_conflict": ("mismatch", "원문에 적힌 본인 부담금이 서로 달라 확인이 필요해요."),
    "stated_over_gross": ("mismatch", "원문에 적힌 납부액이 전체 비용보다 커서 확인이 필요해요."),
    "stated_unconfirmed": ("unverified", "원문에 적힌 납부액에 조건·별도 비용 등 확인할 내용이 있어 확정하지 않았어요."),
    "stated_only": ("unverified", "원문에 적힌 납부액만 안내해요. 지원금과의 관계는 기관에 확인해 주세요."),
    "pay_inclusion_unclear": ("unverified", "전체 비용에 포함되는지 확인되지 않은 납부 항목이 있어 확인이 필요해요."),
}
# 가림 전후 비교 실패 이유 (모두 '지원금 문장을 빼면 달라짐' 안내)
_MASK_COMPARE = ("mask_source", "mask_structure", "mask_position", "mask_pays", "mask_items", "mask_dates",
                 "mask_links", "mask_total")
# splitlines가 줄 끝으로 보는 문자 (CRLF·LF 등) — 가린 사본에서도 원문 줄바꿈 형식을 그대로 둠
# U+2028(줄 구분자)·U+2029(문단 구분자)는 소스 파일에 실제 문자가 들어가지 않도록 chr()로 만듦
_EOL = "\r\n\x0b\x0c\x1c\x1d\x1e\x85" + chr(0x2028) + chr(0x2029)


def _body_lines(text: str, sections: list) -> list:
    """payment_total과 같은 기준의 본문 줄 (필요 서류 목록 줄은 납부 조건이 아니므로 뺌)"""
    skip = rules._doc_lines(sections)
    return [ln for ln in text.splitlines() if ln.strip() and ln.strip() not in skip]


def _mask_candidates(rel: dict) -> tuple:
    """가릴 후보 줄과 방식이 확인된 지원금 id. 반환: (후보 줄 집합, 확인된 지원금 id 집합)
    - 방식이 확인됨 = 2단위 관계 검증 통과 + method가 deduct·reimburse
    - 후보: 그 지원금의 금액 줄 / 원문에 적힌 납부액 줄
            / 모든 구절이 확인된 지원금 하나씩에 연결되고, 비용 이름·관계 말·금액·납부 조건 말이 있는 줄
    관계가 확인되지 않은 지원 문장은 가리지 않음 → 기존 합계 규칙이 그대로 막음 (억지 합계 없음)"""
    confirmed = {s["id"] for s in rel["supports"]
                 if s["relation_verified"] and s["method"] in ("deduct", "reimburse")}
    lines = {s["evidence"] for s in rel["supports"] if s["id"] in confirmed and s["source"] == "item"}
    lines |= {t["evidence"] for t in rel["stated"]}
    groups = {}
    for c in rel["clauses"]:
        groups.setdefault((c["section"], c["line_index"]), []).append(c)
    for cs in groups.values():
        line = cs[0]["line"]
        if not all(len(c["supports"]) == 1 and c["supports"][0] in confirmed for c in cs):
            continue
        if (any(c["roles"] for c in cs) or _RELATION_WORD.search(line) or rules.MONEY_RE.search(line)
                or rules._NO_SUM_TEXT.search(line)):
            lines.add(line)
    return lines, confirmed


# [C-D2 A-1] 비용 이름 바로 뒤의 '에서 차감·공제' (빼는 대상이 적히지 않은 현재형 — 관계 판정에는 쓰지 않음)
_FROM_BARE = re.compile(r"^\s*에서\s*(?P<verb>차감|공제)")


def _deduct_source_mention(c: dict, sup: dict, r: dict, rel: dict) -> bool:
    """가림 검사 전용: 그냥 언급(mention)으로 남은 비용 이름이, 검증된 선차감에서 지원금을 '빼는 곳'임이
    원문 위치로 확인되는지. 하나라도 확인되지 않으면 False → 기존 차단 유지 (관계 판정은 바꾸지 않음)
    ⓪ 조건 없는 지원금·서류에 연결되지 않은 자격·지급 조건 없음 (차감 예정 등 조건부는 기존 차단 유지)
    ① 지원금: 관계 검증 통과 · 방식 deduct · 이 구절의 방식 근거가 순서 표현(order) 정확히 하나 (원문 일치)
    ② 같은 구절에 이 지원금의 대상 근거가 있고, 모두 같은 납부 항목 하나이며, 위치가 이 언급보다 앞
    ③ 언급된 비용 = 그 납부 항목 (_resolve_pay — 다른 비용이면 불가)
    ④ 언급 바로 뒤가 '에서 차감·공제'이고, 그 서술어 위치 = _deduct_verb_spans(C-D1)가 검증한 유일한 위치
       (부정·불확실·차감 예정 불명확 표시, 구절 연결, 원문·가린 글 길이 검사는 _deduct_verb_spans가 함께 함)"""
    name, start = r.get("name"), r.get("start")
    if (r.get("role") != "mention" or not isinstance(name, str)
            or isinstance(start, bool) or not isinstance(start, int)):
        return False
    if sup.get("conditions") or rel.get("confirmed_blocked") is True:
        return False
    if sup.get("relation_verified") is not True or sup.get("method") != "deduct":
        return False
    w = _where(c)
    recs = [m for m in sup.get("method_evidence") or []
            if m.get("method") == "deduct" and m.get("where") == w and m.get("text") == c.get("text")]
    if len(recs) != 1 or recs[0].get("basis") != "order":
        return False
    mine = [e for e in sup.get("target_evidence") or []
            if isinstance(e.get("where"), dict) and e["where"].get("clause") == c["index"]
            and e["where"].get("section") == c["section"] and e["where"].get("line_index") == c["line_index"]]
    pids = {e.get("pay") for e in mine}
    if len(pids) != 1:
        return False
    pid = next(iter(pids))
    if not all(type(e["where"].get("start")) is int and e["where"]["start"] - c["start"] < start for e in mine):
        return False  # 대상(지원금 주어)이 언급보다 앞에 있어야 함 (좌표: 줄 기준 → 구절 기준)
    pay = _resolve_pay(name, c["section"], rel["pays"])
    if pay is None or pay["id"] != pid:
        return False
    spans = _deduct_verb_spans(c, sup, pid, rules.compact(rules._name_core(pay["name"])))
    if not spans or len(spans) != 1:
        return False
    rest = c["rest"]
    hit = [h for h in _cost_hits(rest, [name]) if h["start"] == start]
    if len(hit) != 1:
        return False
    m = _FROM_BARE.match(rest[hit[0]["end"]:])
    if m is None:
        return False
    end = hit[0]["end"]
    return [(end + m.start("verb"), end + m.end("verb"))] == spans


def _mask_line_ok(line: str, rel: dict, confirmed: set, today) -> bool:
    """가리려는 줄 하나의 검사 (하나라도 걸리면 False → 그 서류는 가림 계산을 하지 않음)
    ① 원문에 정확히 한 번 있는 줄 ② 날짜(기한) 없음 ③ 납부 항목·성격 불명 금액·확인 안 된 지원금 금액 없음
    ④ 일반 표기 밖 금액('5천원', '125000') 없음 ⑤ 줄 전체에 납부 조건(선택·분할·해당자만 등) 없음 — 적힌 납부액 줄은 이름을 빼고 검사
    ⑥ 구절마다 역할이 정해짐 (원문 납부액 구절 / 확인된 지원금 하나에 연결된 구절)
    ⑦ 비용 이름이 든 구절에서 지원금 이름·관계 말을 뺀 뒤 납부 조건(최대·1회·포함·추가·별도·가산·연체 등)이 남지 않음
       (대상·제외·시점 역할만 허용 — 그냥 언급된 비용은 역할을 알 수 없으므로 가리지 않음)
       (예외: 조건 없는 검증된 순서형 선차감에서 같은 비용'에서' 빼는 위치가 원문으로 확인된 언급만 — _deduct_source_mention)
    ⑧ 제외 조건은 그 지원금의 제외 근거로 저장되어 있을 때만"""
    hits = [(si, li) for si, s in enumerate(rel["sections"]) for li, ln in enumerate(s["lines"]) if ln == line]
    if len(hits) != 1:
        return False
    si, li = hits[0]
    if rules.date_spans(line, today):
        return False
    if any(p["evidence"] == line for p in rel["pays"]) or any(u["evidence"] == line for u in rel["unresolved"]):
        return False
    if any(s["evidence"] == line and s["source"] == "item" and s["id"] not in confirmed for s in rel["supports"]):
        return False
    if rules._OTHER_AMOUNT.search(line) or rules._BARE_AMOUNT.search(line):
        return False
    rest = line
    for t in rel["stated"]:
        if t["evidence"] == line and t["name"]:
            rest = rest.replace(t["name"], " ", 1)
    if rules._NO_SUM_TEXT.search(rest):
        return False
    cs = [c for c in rel["clauses"] if c["section"] == si and c["line_index"] == li]
    if not cs:
        return False
    by_id = {s["id"]: s for s in rel["supports"]}
    for c in cs:
        if c["stated_line"]:
            continue
        if not (len(c["supports"]) == 1 and c["supports"][0] in confirmed):
            return False
        sup = by_id[c["supports"][0]]
        for r in c["roles"]:
            if r["role"] == "mention" and _deduct_source_mention(c, sup, r, rel):
                continue  # [C-D2 A-1] 검증된 선차감에서 '빼는 곳'으로 원문 위치가 확인된 언급만 (일괄 허용 아님)
            if r["role"] not in _TARGET_ROLES + ("excluded", "timing"):
                return False
            if r["role"] == "excluded" and r["name"] not in sup["excluded_names"]:
                return False
        if c["roles"]:
            t = c["text"]
            if isinstance(sup["name"], str) and rules.compact(sup["name"]):
                t = re.sub(_name_pattern(sup["name"]), " ", t)
            if rules._NO_SUM_LINE.search(_RELATION_WORD.sub(" ", t)):
                return False
    return True


def _eol(raw: str) -> str:
    """원문 한 줄의 줄바꿈 문자 부분 (CRLF·LF 등, 마지막 줄이면 빈 문자열)"""
    return raw[len(raw.rstrip(_EOL)):]


def _line_positions(sections: list, line: str) -> list:
    """원문 줄의 위치 [(항목 번호, 항목 안 줄 번호)] — 2단위 _line_ref와 같은 '정확히 같은 줄' 기준"""
    return [(si, li) for si, s in enumerate(sections) for li, ln in enumerate(s["lines"]) if ln == line]


# 줄바꿈 문자가 없는 마지막 줄을 가릴 때 남기는 자리 표시 (공백 한 칸)
#  - 빈 글자로 바꾸면 사본의 마지막 줄 자체가 사라져 줄 수·위치가 원문과 달라짐
#  - 원문 항목 나누기(split_sections)는 줄 앞뒤 공백을 지우므로, 다른 가린 줄과 똑같이 '빈 줄'로 읽힘
_MASK_LAST = " "


def _mask_fill(raw: str) -> str:
    """원문 한 줄(raw)을 가린 뒤 그 자리에 남는 글자
    줄바꿈 문자가 있으면 줄바꿈 문자만 (기존 그대로), 줄바꿈 문자가 없는 마지막 줄이면 공백 한 칸"""
    return _eol(raw) or _MASK_LAST


def _mask_text(text: str, lines: set) -> str | None:
    """가린 사본: 가릴 줄의 '내용만' 지우고 줄바꿈 문자(CRLF·LF)·마지막 줄바꿈·줄 수·줄 위치는 원문 그대로
    공백만 다른 줄까지 포함해 원문에 정확히 한 줄일 때만 (아니면 None → 가림 계산 안 함)
    줄바꿈 문자가 없는 마지막 줄은 공백 한 칸을 남겨 줄 수를 유지함 (_mask_fill)"""
    raw = text.splitlines(keepends=True)
    out = list(raw)
    for ln in lines:
        idx = [i for i, r in enumerate(raw) if rules._ws(r) == rules._ws(ln)]
        if len(idx) != 1 or raw[idx[0]].strip() != ln:
            return None
        out[idx[0]] = _mask_fill(raw[idx[0]])  # 줄바꿈 문자만 (마지막 줄이면 공백 한 칸)
    return "".join(out)


def _structure(sections: list) -> list:
    """제목 구조: 항목 제목·종류·줄 수"""
    return [(s["heading"], s["category"], len(s["lines"])) for s in sections]


def _item_sig(i: dict) -> tuple:
    """금액 항목 비교 기준: 이름·금액·성격·항목 번호·제목·날짜·원문 줄·조건"""
    return (i["name"], i["amount"], i["kind"], i["section"], i["heading"], tuple(i["dates"]), i["evidence"],
            tuple(i["cond_before"]), tuple(i["cond_after"]))


def _year_state(d: dict) -> tuple:
    """연도 추정·확정 상태: extract_dates의 inferred·year_source·needs_check
    + deadline_confirmed가 보는 year_inferred·verified + 그 판정 결과 자체"""
    return (d.get("inferred"), d.get("year_source"), d.get("needs_check"), d.get("year_inferred"),
            d.get("verified"), rules.deadline_confirmed(d))


def _date_sigs(dates: list) -> list:
    """날짜 비교 기준: 날짜·시각·역할·이름·근거·구절 + 연도 추정·확정 상태"""
    return [(d["date"], d.get("time"), d["role"], d["label"], d["evidence"], d.get("context")) + _year_state(d)
            for d in dates]


def _due_sig(d):
    """연결된 기한 비교 기준 (연도 추정·확정 상태까지)"""
    if d is None:
        return None
    return (d["date"], d.get("time"), d["role"], d["label"], d["evidence"]) + _year_state(d)


def _link_sigs(text: str, sections: list, items: list, today) -> tuple:
    """기한 연결 비교 기준 — 기존 link_payments·attach_payment_links를 '복사본'에 적용 (원래 목록은 바뀌지 않음)
    (납부 항목별 연결 기한·불명확 표시, 실제로 쓰인 기한 목록, 기한마다 applies_to) — 단일 항목에도 적용"""
    pays = [dict(i) for i in items if i["kind"] == "pay"]
    dated = rules.extract_dates(sections, today)
    due_list = sorted((d for d in dated if d.get("role") == "deadline" and d.get("date")),
                      key=lambda d: (bool(d.get("needs_check")), d["date"]))
    used = rules.link_payments(pays, due_list, rules._due_ctx, rules._is_pay_due, sections, items)
    marked = [dict(d) for d in dated]
    rules.attach_payment_links(text, marked, today)
    return ([(p["evidence"], p["name"], p["amount"], p["unclear"], _due_sig(p["due"])) for p in pays],
            [_due_sig(d) for d in used],
            [(_due_sig(d), tuple(d.get("applies_to") or ())) for d in marked])


def _verify_masked(text: str, work: str, today, rel: dict, pos: dict) -> str | None:
    """가린 사본이 원문과 납부 금액 정보가 모두 같은지. 다르면 실패 이유, 같으면 None
    pos: 가릴 줄 → 원문 위치 (항목 번호, 줄 번호)"""
    s0, s1 = rules.split_sections(text), rules.split_sections(work)
    full = lambda ss: [(s["heading"], s["category"], list(s["lines"])) for s in ss]  # noqa: E731
    i0 = rules.extract_money_items(s0, today)
    # ⓪ rel(2단위 결과)이 바로 이 원문에서 나온 것인지
    if full(rel["sections"]) != full(s0) or [_item_sig(i) for i in rel["items"]] != [_item_sig(i) for i in i0]:
        return "mask_source"
    # ① 제목 구조
    if _structure(s0) != _structure(s1):
        return "mask_structure"
    # ② 정확한 가림 위치: 정한 자리만 빈 줄, 나머지는 글자 그대로 / 원문 줄 수·줄바꿈 형식 그대로
    want = set(pos.values())
    for si, (a, b) in enumerate(zip(s0, s1)):
        for li, (x, y) in enumerate(zip(a["lines"], b["lines"])):
            if ((si, li) in want and (not x or y != "")) or ((si, li) not in want and x != y):
                return "mask_position"
    r0, r1 = text.splitlines(keepends=True), work.splitlines(keepends=True)
    changed = [(a, b) for a, b in zip(r0, r1) if a != b]
    # 바뀐 줄은 가리기로 정한 줄뿐이고, 그 자리는 _mask_fill이 정한 글자와 정확히 같아야 함
    # (줄바꿈 문자만 / 줄바꿈 문자가 없는 마지막 줄만 공백 한 칸 — 다른 위치의 공백 대체는 허용하지 않음)
    if (len(r0) != len(r1) or len(changed) != len(want) or any(_eol(a) != _eol(b) for a, b in zip(r0, r1))
            or any(b != _mask_fill(a) or a.strip() not in pos for a, b in changed)):
        return "mask_position"
    # ③ 실제 원문에서 다시 뽑은 납부 항목 = rel.pays (이름·금액·원문 줄·항목 번호·원문 위치)
    if ([(i["name"], i["amount"], i["evidence"], i["section"]) for i in classify_items(i0)["pays"]]
            != [(p["name"], p["amount_text"], p["evidence"], p["section"]) for p in rel["pays"]]):
        return "mask_pays"
    if any(p["line_ref"] is not None and _line_positions(s0, p["evidence"]) != [tuple(p["line_ref"])]
           for p in rel["pays"]):
        return "mask_pays"
    # ④ 금액 항목 전체(가린 줄 제외): 기존 비교 + 원문 위치, 순서까지
    i1 = rules.extract_money_items(s1, today)
    sig0 = [_item_sig(i) + (tuple(_line_positions(s0, i["evidence"])),) for i in i0
            if not set(_line_positions(s0, i["evidence"])) & want]
    sig1 = [_item_sig(i) + (tuple(_line_positions(s1, i["evidence"])),) for i in i1]
    if sig0 != sig1:
        return "mask_items"
    # ⑤ 날짜 (연도 추정·확정 상태 포함)  ⑥ 기한 연결 (applies_to·불명확 표시 포함)
    if _date_sigs(rules.extract_dates(s0, today)) != _date_sigs(rules.extract_dates(s1, today)):
        return "mask_dates"
    if _link_sigs(text, s0, i0, today) != _link_sigs(work, s1, i1, today):
        return "mask_links"
    return None


# 사용자가 '내는' 행동·부담을 뜻하는 말 (지원금의 '지급'은 포함하지 않음)
_PAY_WORD = re.compile(_PAY_ACT.pattern + "|" + _SELF.pattern + r"|전액\s*(?:을|를)?\s*(?:납부|부담|결제)")


def _line_pay_condition(line: str) -> bool:
    """줄 하나에 '내는 돈'을 바꿀 수 있는 조건이 있는지 (예시 문장이 아니라 말의 역할로 판단)
    ① 합계 금지 표현(선택·분할·해당자만 등)·선택 조건
    ② '납부·결제·본인 부담' 말과 같은 줄에: 지급·선정 조건(심사·선정·수료 등)
       / 대상(사람)+범위·조건 표시 / 조건 표시+금액
    (지원금 '지급' 조건만 있는 줄은 해당 없음)"""
    if rules._NO_SUM_TEXT.search(line) or _OPTIONAL_COND.search(line):
        return True
    if not _PAY_WORD.search(line):
        return False
    return bool(_PAYOUT_COND.search(line)
                or (_PERSON.search(line) and (_BOUND.search(line) or _COND_MARK.search(line)))
                or (_COND_MARK.search(line) and rules.MONEY_RE.search(line)))


# ---------- [D안 C-D1] 검증된 차감 관계의 서술어만 가린 본문 (다른 줄 납부 조건 검사용) ----------
# 비용 이름·지원금 이름·다른 말은 그대로 두고, 이 납부 항목에서 지원금을 뺀다는 '검증된' 서술어 글자만 같은 길이 공백으로
_DEDUCT_VERB = re.compile(r"차감|공제")
# 이 표시가 있는 구절은 관계가 단정되지 않은 것 → 가리지 않음
_UNSAFE_FLAGS = ("neg", "neg_pred", "double_neg", "neg_unclear", "unsure", "planned_unclear")


def _deduct_verb_spans(c: dict, s: dict, pay_id, core: str) -> list | None:
    """구절 c에서 '지원금 s가 납부 항목 pay_id에서 차감된다'는 검증된 관계의 서술어 위치 [(시작, 끝)] (구절 기준)
    하나라도 확신할 수 없으면 None → 호출한 쪽은 그 줄을 가리지 않음 (기존 차단 유지, 위치를 보정하지 않음)
    ① 지원금: 관계 검증 통과 · 방식 deduct · 대상에 pay_id
    ② 구절: 이 지원금 하나에만 연결 · 원문·rest·method_text 길이 같음 · 부정·불확실·차감 예정 불명확 표시 없음
    ③ 방식 근거: 이 지원금의 deduct 근거 중 이 구절과 위치·원문이 같은 것이 정확히 하나
    ④ 대상 근거(from·order 공통): 이 구절 안 위치로 기록된 지원 대상 근거가 하나 이상이고, 모두
       대상 역할(_TARGET_ROLES) · 납부 항목 pay_id · 비용 이름이 이 납부 항목 이름과 같음 ·
       기록된 시작 위치에 그 비용 이름이 원문 그대로 정확히 하나
       (지원금 이름에서 얻은 대상은 구절 위치가 없으므로 여기서 쓰지 않음 — 새 대상 연결을 만들지 않음)
    ⑤ 서술어 위치: 방식 근거를 정한 규칙을 다시 적용 (from: 기존 deduct_from 역할 목록의 마지막 이름 끝, 역할 verb와 일치 / order: 순서 표현 안에 단 하나)
       원문 글자가 '차감'·'공제'이고 method_text에서도 같은 글자일 때만. 위치를 하나로 정할 수 없으면 None"""
    if not (s.get("relation_verified") is True and s.get("method") == "deduct"
            and pay_id in (s.get("targets") or [])):
        return None
    t, rest, mtext = c.get("text"), c.get("rest"), c.get("method_text")
    f = c.get("flags") or {}
    if c.get("supports") != [s["id"]] or not all(isinstance(x, str) for x in (t, rest, mtext)):
        return None
    if not (len(t) == len(rest) == len(mtext)) or any(f.get(k) for k in _UNSAFE_FLAGS):
        return None
    w = _where(c)
    recs = [r for r in s.get("method_evidence") or []
            if r.get("method") == "deduct" and r.get("where") == w and r.get("text") == t]
    if len(recs) != 1:
        return None
    mine = [e for e in s.get("target_evidence") or []
            if isinstance(e.get("where"), dict) and e["where"].get("clause") == c["index"]
            and e["where"].get("section") == c["section"] and e["where"].get("line_index") == c["line_index"]]
    if not mine:
        return None
    ends = []  # 대상 비용 이름이 끝나는 위치 (구절 기준)
    for e in mine:
        name, off = e.get("name"), e["where"].get("start")
        if (e.get("pay") != pay_id or e.get("role") not in _TARGET_ROLES or not isinstance(name, str)
                or rules.compact(rules._name_core(name)) != core or not isinstance(off, int)):
            return None
        off -= c["start"]  # 줄 기준 → 구절 기준
        hit = [h for h in _cost_hits(rest, [name]) if h["start"] == off]
        if len(hit) != 1 or rest[hit[0]["start"]:hit[0]["end"]] != t[hit[0]["start"]:hit[0]["end"]]:
            return None  # 기록된 대상 위치가 원문과 맞지 않음
        ends.append(hit[0]["end"])
    spans = []
    if recs[0].get("basis") == "from":
        # [C-D1 보완] 기존 deduct_from 판정(_cost_roles 843·845·874·877~878행)을 그대로 따름
        #  - 차감 대상은 deduct_from인 역할(direct·list)만. 지원금 이름 안의 비용처럼 deduct_from이 아닌 대상 역할에는
        #    서술어를 요구하지 않음 (그 역할들도 위 공통 검증 — 대상 역할·납부 항목·이름·위치·원문 — 은 통과해야 함)
        #  - 목록(chain): 정수 번호가 같은 역할만 한 목록. 목록 안 모든 역할이 같은 role·verb·deduct_from이고
        #    모두 이 납부 항목의 기록된 대상 근거(이름·위치)여야 함 — 새 대상 연결을 만들지 않음
        #  - 서술어 위치: 기존 규칙과 같게 목록의 마지막 이름 끝에서 _FROM_TAIL / _FROM_PLANNED,
        #    찾은 서술어 글자가 역할에 기록된 verb와 같아야 함
        #  - 서술어 위치가 정확히 하나일 때만. 하나라도 맞지 않으면 None (기존 차단 유지)
        roles = c.get("roles")
        if not isinstance(roles, list) or not all(isinstance(x, dict) for x in roles):
            return None
        dfrom = [r for r in roles if r.get("deduct_from") is True and r.get("role") in ("direct", "list")]
        if not dfrom:
            return None
        mine_pos = {(e["name"], e["where"]["start"] - c["start"]) for e in mine}
        found = set()
        for r in dfrom:
            ci = r.get("chain")
            if isinstance(ci, bool) or not isinstance(ci, int):
                return None  # 목록 번호가 불명확 → 서로 다른 역할을 묶지 않음
            chain = [x for x in roles if not isinstance(x.get("chain"), bool) and x.get("chain") == ci]
            if (not chain or any(not isinstance(x.get("start"), int) or not isinstance(x.get("name"), str)
                                 or x.get("deduct_from") is not True or x.get("role") != r["role"]
                                 or x.get("verb") != r.get("verb") or (x["name"], x["start"]) not in mine_pos
                                 for x in chain)):
                return None  # 목록 구성·차감 판정·대상 근거가 기존 기록과 맞지 않음
            if r.get("verb") not in ("차감", "공제"):
                return None
            last = max(chain, key=lambda x: x["start"])
            hit = [h for h in _cost_hits(rest, [last["name"]]) if h["start"] == last["start"]]
            if len(hit) != 1:
                return None
            end = hit[0]["end"]
            m = _FROM_TAIL.match(rest[end:]) or _FROM_PLANNED.match(rest[end:])
            if m is None or m.group("verb") != r["verb"]:
                return None  # 기존 판정과 같은 위치·같은 서술어를 다시 확인할 수 없음
            found.add((end + m.start("verb"), end + m.end("verb")))
        if len(found) != 1:
            return None  # 차감 서술어가 없거나 둘 이상 → 위치를 확정할 수 없음
        spans = list(found)
    elif recs[0].get("basis") == "order":
        ms = list(_ORDER_DEDUCT.finditer(mtext))
        if len(ms) != 1:
            return None
        vs = list(_DEDUCT_VERB.finditer(mtext, ms[0].start(), ms[0].end()))
        if len(vs) != 1:
            return None
        spans.append(vs[0].span())
    else:
        return None
    spans = sorted(set(spans))
    if any(not (0 <= a < b <= len(t)) or t[a:b] not in ("차감", "공제") or mtext[a:b] != t[a:b] for a, b in spans):
        return None
    return spans


def _relation_masked_body(body: list, rel: dict, pay: dict) -> list:
    """_cond_elsewhere에 넘길 본문 줄 '사본' — 이 납부 항목을 대상으로 검증된 차감 관계의 서술어만 같은 길이 공백으로
    원문·body·rel은 바꾸지 않음. 아래 검증이 하나라도 실패한 줄은 원래 글 그대로 (기존 차단 유지)
    ① 이 납부 항목을 대상으로 하는 지원금이 정확히 하나 (같은 비용에 지원금이 여럿이면 예외 없음 — 합산 정책 불변)
    ② 그 지원금의 '차감·공제' 말이 있는 구절마다 _deduct_verb_spans. 같은 줄에 근거가 불명확한 구절이 하나라도
       있으면 그 줄은 부분적으로도 가리지 않음
    ③ 원문 줄 대조: 원문 항목에서 그 줄이 정확히 한 곳(이 구절의 항목·줄) / body에서도 정확히 한 줄
       / 앞쪽 공백 + 구절 시작 위치에 구절 원문이 그대로 있음
    ④ 가린 결과 검증: 범위가 줄 안 · 원래 글자가 '차감'·'공제' · 범위 안은 공백, 범위 밖은 원문과 같음 ·
       새 _NO_SUM_LINE 일치 없음 · 사라진 기존 일치는 가린 서술어 글자 안에 완전히 들어가는 것뿐
       (서술어와 일부만 겹치는 복합 조건 표현이 사라지면 가리지 않음) ·
       _CLAUSE_SEP 구절 수와 구절별 이 비용 이름 포함 여부가 그대로"""
    out = list(body)
    pid = pay.get("id")
    owners = [s for s in rel["supports"] if pid in (s.get("targets") or [])]
    if len(owners) != 1:
        return out
    s = owners[0]
    core = rules.compact(rules._name_core(pay.get("name") or ""))
    if not core:
        return out
    by_index = {c["index"]: c for c in rel["clauses"]}
    edits, failed = {}, set()
    for ref in s.get("clauses") or []:
        c = by_index.get(ref.get("index"))
        if c is None or not _DEDUCT_VERB.search(c.get("text") or ""):
            continue  # 차감·공제 말이 없는 구절은 가릴 것이 없음
        rows = [i for i, raw in enumerate(body) if raw.strip() == c["line"]]
        spans = _deduct_verb_spans(c, s, pid, core)
        if (not spans or len(rows) != 1
                or _line_positions(rel["sections"], c["line"]) != [(c["section"], c["line_index"])]):
            failed.update(rows)  # 근거·위치가 불명확한 구절이 있는 줄 → 그 줄 전체를 가리지 않음
            continue
        raw = body[rows[0]]
        base = len(raw) - len(raw.lstrip()) + c["start"]
        if raw[base:base + len(c["text"])] != c["text"]:
            failed.add(rows[0])
            continue
        edits.setdefault(rows[0], []).extend((base + a, base + b) for a, b in spans)
    for i, spans in edits.items():
        if i in failed:
            continue
        raw = body[i]
        if any(not (0 <= a < b <= len(raw)) or raw[a:b] not in ("차감", "공제") for a, b in spans):
            continue
        inside = {k for a, b in spans for k in range(a, b)}
        masked = "".join(" " if k in inside else ch for k, ch in enumerate(raw))
        if len(masked) != len(raw) or any(masked[k] != raw[k] for k in range(len(raw)) if k not in inside):
            continue
        before = {(m.span(), m.group()) for m in rules._NO_SUM_LINE.finditer(raw)}
        after = {(m.span(), m.group()) for m in rules._NO_SUM_LINE.finditer(masked)}
        if after - before:
            continue  # 가린 뒤 새 조건어가 생김
        if any(not any(a <= st and e <= b for a, b in spans) for (st, e), _ in before - after):
            continue  # 가린 서술어 밖까지 걸친 기존 조건 표현이 사라짐 → 실제 납부 조건일 수 있음
        p0, p1 = rules._CLAUSE_SEP.split(raw), rules._CLAUSE_SEP.split(masked)
        if len(p0) != len(p1) or any((core in rules.compact(x)) != (core in rules.compact(y))
                                     for x, y in zip(p0, p1)):
            continue
        out[i] = masked
    return out


def _common_blocks(text: str, rel: dict, skip: set) -> list:
    """모든 확정 경로가 함께 쓰는 서류 전체 검사. 반환 [{code, evidence}] — 비어 있어야 확정 가능
    unknown_amount: 성격 불명 금액 / other_amount: 일반 표기 밖 금액 / pay_condition: 내는 돈을 바꾸는 조건
    skip: 그 줄 전용 검사를 이미 통과한 줄(원문 납부액 줄·가림 검사를 통과한 지원금 줄)만"""
    out = []

    def add(code, ev):
        if {"code": code, "evidence": ev} not in out:
            out.append({"code": code, "evidence": ev})

    for u in rel["unresolved"]:
        if u["reason"] != "support_total":  # 지원금 합계 줄은 3단위에서 따로 대조
            add("unknown_amount", u["evidence"])
    body = _body_lines(text, rules.split_sections(text))
    for ln in (x.strip() for x in body):
        if ln in skip:
            continue
        if rules._OTHER_AMOUNT.search(ln) or rules._BARE_AMOUNT.search(ln):
            add("other_amount", ln)
        if _line_pay_condition(ln):
            add("pay_condition", ln)
    for p in rel["pays"]:  # payment_total과 같은 납부 항목별 조건 규칙
        # [D안 C-D1] 이 납부 항목에 대해 '검증된 차감 관계'의 서술어(차감·공제)만 가린 사본으로 다른 줄 조건 검사
        #  (원문·body·rel은 바꾸지 않음 / 위치·근거를 확신할 수 없으면 원래 줄 그대로 → 기존 차단 유지)
        cond_body = _relation_masked_body(body, rel, p)
        if (p["conditions"] or rules._NO_SUM_LINE.search(p["evidence"])
                or rules._cond_elsewhere(rules.compact(rules._name_core(p["name"])), p["evidence"], cond_body)):
            add("pay_condition", p["evidence"])
    return out


def _block_reason(blocks: list) -> str:
    """막힌 이유 중 대표 하나 (안내 문구용)"""
    codes = [b["code"] for b in blocks]
    for code in ("unknown_amount", "other_amount", "pay_condition"):
        if code in codes:
            return code
    return "items_only"


# 비용 구성을 밝히는 말: '총 교육비는 수강료와 교재비로 구성', '수강료·교재비를 합산한 금액'
_INCLUDE = re.compile(r"포함|구성|합산|합친|더한|이루어")


def _one_block(rel: dict, pays: list, gaps: frozenset = frozenset()) -> bool:
    """납부 항목이 모두 한 항목(섹션)에 이어서 적혔는지 (원문 항목 구조) — 사이에는 빈 줄만 허용
    [C-D2 A-2] gaps: 사이에 더 허용하는 줄 (amount_basis가 넘기는 '가림 검사를 통과한 확인된 지원금 원문 금액 줄'만,
     기본값은 빈 집합 → 기존 동작)"""
    refs = [p["line_ref"] for p in pays]
    if any(r is None for r in refs) or len({r[0] for r in refs}) != 1:
        return False
    lines = rel["sections"][refs[0][0]]["lines"]
    own = {r[1] for r in refs}
    return all(not lines[i] or i in own or lines[i] in gaps for i in range(min(own), max(own) + 1))


def _pay_roles(rel: dict, totals: list, gaps: frozenset = frozenset()) -> tuple:
    """납부 항목 id → 전체 비용과의 관계와 그 근거. 반환 (roles, basis)
    지원 대상·지원 제외·relation_verified는 쓰지 않음 (지원 대상 여부와 비용 구성 여부는 별개)
    component 근거 (하나 이상 있어야 함):
      single_item   : 납부 항목이 하나뿐이고 성격 불명 금액이 없음 (원문 항목 구조)
      item_structure: 납부 항목이 모두 한 항목(섹션)에 빈 줄 외 다른 줄 없이 이어서 적힘 (원문 항목 구조)
      stated_total  : 조건 없는 원문 총 납부액 하나가 모든 납부 항목 금액의 합과 같음 (검증된 비용 구성)
      explicit      : 합계·전체 말 + 포함·구성 말이 있고 부정·별도·조건 표시가 없는 다른 줄에 그 비용 이름이 있음
    extra  : '별도·추가' 표시 (검증된 총 납부액에 포함되면 component, 명시 포함 표현과 겹치면 unclear)
    listed : 서류에 지원금이 없음 → 안내된 납부 항목 (기존 동작 유지)
    unclear: 근거 부족 → 확인 필요"""
    pays = rel["pays"]
    basis = {p["id"]: [] for p in pays}
    unknown = [u for u in rel["unresolved"] if u["reason"] != "support_total"]
    if len(pays) == 1 and not unknown:
        basis[pays[0]["id"]].append("single_item")
    if len(pays) >= 2 and not unknown and _one_block(rel, pays, gaps):
        for p in pays:
            basis[p["id"]].append("item_structure")
    good = [c for c in totals if not set(c["reasons"]) & _STATED_HARD]
    if (pays and good and len(good) == len(totals) and len({c["amount"] for c in good}) == 1
            and all(_is_won(p["amount"]) for p in pays) and good[0]["amount"] == sum(p["amount"] for p in pays)):
        for p in pays:
            basis[p["id"]].append("stated_total")
    pay_lines = {p["evidence"] for p in pays}
    for sec in rel["sections"]:
        for ln in sec["lines"]:
            if not ln or ln in pay_lines or not ((_TOTAL_WORD.search(ln) or "전체" in ln) and _INCLUDE.search(ln)):
                continue
            if _NEG_ANY.search(ln) or _SEPARATE.search(ln) or _COND_MARK.search(ln):
                continue
            for p in pays:
                if p["cost_ref"] and re.search(_name_pattern(p["cost_ref"]), ln) and "explicit" not in basis[p["id"]]:
                    basis[p["id"]].append("explicit")
    roles = {}
    for p in pays:
        b = basis[p["id"]]
        if _SEPARATE.search(p["evidence"]):
            roles[p["id"]] = "component" if "stated_total" in b else ("unclear" if "explicit" in b else "extra")
        elif not rel["supports"]:
            roles[p["id"]] = "listed"
        else:
            roles[p["id"]] = "component" if b else "unclear"
    return roles, basis


def _gross_from(work: str, today, rel: dict, blocks: list) -> tuple:
    """가린 사본(또는 원문)에서 전체 비용. 반환: (전체 비용, 이유) — 공통 검사(blocks)를 먼저 통과해야 함
    - 납부 항목 2개 이상: 기존 payment_total 그대로 → 합계 항목 이름·금액이 원래 납부 항목과 같아야 함 (mask_total)
    - 납부 항목 1개: 기한이 불명확한 것은 금액 확정과 따로 봄 (할 일의 '기한 확인 필요'는 기존 그대로)"""
    pays = rel["pays"]
    if not pays:
        return None, None
    if not all(_is_won(p["amount"]) for p in pays):
        return None, "items_only"
    if blocks:
        return None, _block_reason(blocks)
    left = classify_items(rules.extract_money_items(rules.split_sections(work), today))
    if left["supports"] or left["stated"] or left["unresolved"]:
        return None, "items_only"  # 가리지 않은 지원금·원문 금액·성격 불명 금액이 남아 있음
    if len(pays) >= 2:
        pt = rules.payment_total(work, today)
        if pt is None:
            return None, "items_only"
        if [(x["name"], x["amount"]) for x in pt["items"]] != [(p["name"], p["amount_text"]) for p in pays]:
            return None, "mask_total"
        total = sum(p["amount"] for p in pays)
        if _exact_won(pt["amount"]) != total:
            return None, "mask_total"
        return {"amount": total, "text": _won(total), "source": "items_sum",
                "items": [{"pay": p["id"], "name": p["name"], "amount": p["amount"], "evidence": p["evidence"],
                           "due_date": x["due_date"]} for p, x in zip(pays, pt["items"])]}, None
    p = pays[0]
    return {"amount": p["amount"], "text": _won(p["amount"]), "source": "single",
            "items": [{"pay": p["id"], "name": p["name"], "amount": p["amount"], "evidence": p["evidence"],
                       "due_date": None}]}, None


# 원문 납부액을 확정하지 못하게 하는 이유 (하나라도 있으면 확정하지 않음)
_STATED_HARD = {"not_exact", "amount_condition", "line_condition", "name_qualified", "value_conflict"}


def _reason(cand: dict, code: str) -> None:
    """후보에 확정하지 못한 이유 추가 (중복 없이)"""
    if code not in cand["reasons"]:
        cand["reasons"].append(code)


def _stated_reasons(t: dict, rel: dict) -> list:
    """원문에 적힌 금액 하나를 확정하지 못하는 이유 목록 (말의 역할로 판단, 예시 문장 고정 없음)
    not_exact        : 정확한 원 단위 금액이 아니거나, 원문 줄이 하나로 정해지지 않음
    amount_condition : 금액 앞뒤에 조건이 붙어 있음
    line_condition   : 이름·금액을 뺀 나머지 줄에 조건·선택·별도·다른 금액 등이 있음
    name_qualified   : '본인 납부액' 등에 다른 말이 덧붙음 ('비대상자 본인 납부액') → 누구의 금액인지 불분명
    relation_dependent: '차감 후 납부액' → 지원 관계가 확인될 때만 비교에 씀 (독립 납부액 아님)
    burden_reference : 본인 부담금 → 참고만 (지금 낼 금액을 확정하는 데 쓰지 않음)
    relation_word    : 같은 줄에 지원 관계 말 → 원문만으로 확정(stated·A안)하지 않음"""
    out = []
    if not _is_won(t["amount"]) or t["line_ref"] is None:
        out.append("not_exact")
    it = next((i for i in rel["items"] if i["evidence"] == t["evidence"] and i["amount"] == t["amount_text"]), None)
    if it is None or it["cond_before"] or it["cond_after"]:
        out.append("amount_condition")
    rest = t["evidence"]
    for part in (t["name"], t["amount_text"]):
        if isinstance(part, str) and part:
            rest = rest.replace(part, " ", 1)
    if (rules._NO_SUM_LINE.search(rest) or rules._NO_SUM_TEXT.search(rest) or _COND_MARK.search(rest)
            or _PAYOUT_COND.search(rest) or _OPTIONAL_COND.search(rest) or _SEPARATE.search(rest)
            or rules.MONEY_RE.search(rest)):
        out.append("line_condition")
    if t["kind"] == "now" and re.search(r"[가-힣A-Za-z0-9]", rules.compact(_STATED_NOW.sub(" ", t["name"] or ""))):
        out.append("name_qualified")
    if t["kind"] == "relation":
        out.append("relation_dependent")
    if t["kind"] == "burden":
        out.append("burden_reference")
    if _RELATION_WORD.search(rest):
        out.append("relation_word")
    return out


def _stated_info(rel: dict) -> dict:
    """원문 금액 후보(이유 포함)와 지금 낼 금액·본인 부담금 상태"""
    cands = [{"id": t["id"], "kind": t["kind"], "name": t["name"], "amount": t["amount"], "text": t["amount_text"],
              "evidence": t["evidence"], "line_ref": t["line_ref"], "reasons": _stated_reasons(t, rel)}
             for t in rel["stated"]]
    out = {"candidates": cands, "stated_now": None, "stated_status": "none",
           "stated_burden": None, "burden_status": "none"}
    nows = [c for c in cands if c["kind"] == "now"]
    after = [c for c in cands if c["kind"] == "relation"]  # '차감 후 납부액': 값 충돌 검사에만 함께 씀
    if len({c["amount"] for c in nows + after}) > 1:
        out["stated_status"] = "conflict"
        for c in nows + after:
            _reason(c, "value_conflict")
    elif nows:
        if any(set(c["reasons"]) & _STATED_HARD for c in nows):
            out["stated_status"] = "conditional"
        else:
            c = nows[0]
            out["stated_status"] = "single"
            out["stated_now"] = {"amount": c["amount"], "text": _won(c["amount"]), "name": c["name"], "kind": "now",
                                 "ids": [x["id"] for x in nows], "evidence": [x["evidence"] for x in nows],
                                 "line_ref": c["line_ref"],
                                 "relation_free": not any("relation_word" in x["reasons"] for x in nows),
                                 "confirmed": False}  # 5단위 비교 전에는 확정값 아님
    elif after:
        out["stated_status"] = "relation_only"  # '차감 후 납부액'만 있음 → 독립 납부액으로 확정하지 않음
    burdens = [c for c in cands if c["kind"] == "burden"]
    if len({c["amount"] for c in burdens}) > 1:
        out["burden_status"] = "conflict"
        for c in burdens:
            _reason(c, "value_conflict")
    elif burdens:
        if any(set(c["reasons"]) & _STATED_HARD for c in burdens):
            out["burden_status"] = "conditional"
        else:
            c = burdens[0]
            out["burden_status"] = "single"
            out["stated_burden"] = {"amount": c["amount"], "text": _won(c["amount"]), "name": c["name"],
                                    "evidence": [x["evidence"] for x in burdens], "line_ref": c["line_ref"]}
    return out


def stated_conflict(stated_now, computed) -> dict | None:
    """원문에 적힌 지금 낼 금액과 계산값의 비교 (5단위에서 호출). 다르면 {stated, computed, diff}, 같거나 비교 불가면 None
    다르면 확정 금액을 표시하지 않고(mismatch) 두 금액과 차이를 함께 저장"""
    if not isinstance(stated_now, dict) or not _is_won(stated_now.get("amount")) or not _is_won(computed):
        return None
    if stated_now["amount"] == computed:
        return None
    return {"stated": stated_now["amount"], "computed": computed, "diff": stated_now["amount"] - computed}


def _late_notice_only(r: dict, conds: list) -> bool:
    """일반 연체 주의사항인지 ('납부기한 경과 시 연체금이 부과됩니다')
    2단위 blocks_confirmed·기존 payment_total과 같이 이런 안내만으로는 확정을 막지 않음
    아래 중 하나라도 있으면 일반 주의사항이 아님 (late 분류만으로 제외하지 않음):
      그 줄의 금액·비율('가산금 10,000원', '3% 가산') / 지급·선택·대상·합계 금지 조건 / 같은 줄의 다른 종류 조건 기록"""
    ev = r.get("evidence")
    if r.get("type") != "late" or not isinstance(ev, str):
        return False
    if (rules.MONEY_RE.search(ev) or rules._OTHER_AMOUNT.search(ev) or rules._BARE_AMOUNT.search(ev)
            or _RATE_MARK.search(ev)):
        return False
    if _PAYOUT_COND.search(ev) or _OPTIONAL_COND.search(ev) or rules._NO_SUM_TEXT.search(ev) or _PERSON.search(ev):
        return False
    return all(x.get("type") == "late" for x in conds if x.get("evidence") == ev)


def _condition_blocks(text: str, rel: dict, skip: set, own: set) -> list:
    """4·5단위가 함께 쓰는 '내는 돈' 조건 검사 (amount_basis ⑥의 검사를 옮긴 공통 함수)
    ① _common_blocks: 성격 불명 금액·일반 표기 밖 금액·내는 돈을 바꾸는 조건 (skip 줄만 제외)
    ② 연결되지 않은 조건·지원금별 조건 중 '내는 돈'에 관한 것 (own 줄만 제외, 일반 연체 주의사항만 제외)"""
    blocks = [b["code"] for b in _common_blocks(text, rel, skip)]
    conds = list(rel["doc_conditions"]) + [r for s in rel["supports"] for r in s["conditions"]]
    if any(isinstance(r.get("evidence"), str) and r["evidence"] not in own and _PAY_WORD.search(r["evidence"])
           and not _late_notice_only(r, conds) for r in conds):
        blocks.append("pay_condition")
    return _uniq(blocks)


def amount_basis(text, today, rel: dict, calc: dict) -> dict:
    """전체 비용·원문에 적힌 금액·A안을 정합니다. (원문·rel·calc는 바꾸지 않음, 가린 사본은 저장하지 않음)

    반환
      gross_cost / gross_status(confirmed·items_only·unverified·conflict·none) / gross_reason / masked_lines
      pay_roles      : 납부 항목 id → component / extra / listed / unclear (_pay_roles), pay_role_basis: 그 근거
      cost_components·extra_pays·unclear_pays : 위 구분별 목록
      stated_now     : 조건 없이 분명한 원문 '지금 낼 금액' (confirmed False — 5단위 비교 전에는 확정값 아님)
      stated_candidates : 확정하지 않은 원문 금액 전부 (reasons 포함)
      now_pay        : 이 단위에서 확정하는 지금 낼 금액 (stated / stated_only 두 경우만)
      now_pay_status : none / stated / stated_only / compare(5단위 비교) / relation_only / unconfirmed / conflict
      now_pay_blocks : 확정하지 못한 이유 코드
    ※ 지원금 계산값은 쓰지 않음 (5단위에서 usable_supports()·plan_ready로만). 실제 지급 여부는 판단하지 않음"""
    if not isinstance(text, str):
        text = ""
    checks = []
    res = {"gross_cost": None, "gross_status": "none", "gross_reason": None, "masked_lines": [],
           "pay_roles": {}, "pay_role_basis": {}, "cost_components": [], "extra_pays": [], "unclear_pays": [],
           "stated_now": None, "stated_status": "none", "stated_burden": None, "burden_status": "none",
           "stated_candidates": [], "now_pay": None, "now_pay_status": "none", "now_pay_blocks": [],
           "checks": None}

    def note(key, field):
        rec = _check(_BASIS_MESSAGES[key][0], field, _BASIS_MESSAGES[key][1])
        if rec not in checks:
            checks.append(rec)

    # ① 전체 비용: 가림 후보 줄 검사 → 가림 전후 비교 → 공통 검사 → 기존 payment_total
    cands, confirmed = _mask_candidates(rel)
    safe = {ln for ln in cands if _mask_line_ok(ln, rel, confirmed, today)}  # 줄 전용 검사를 통과한 줄
    gross, why, masked = None, None, set()
    if rel["pays"]:
        if safe != cands:
            why = "mask_unsafe_line"
        else:
            pos = {ln: _line_positions(rel["sections"], ln)[0] for ln in cands}
            work = _mask_text(text, cands) if cands else text
            why = "mask_unsafe_line" if work is None else _verify_masked(text, work, today, rel, pos)
            if why is None:
                gross, why = _gross_from(work, today, rel, _common_blocks(work, rel, set()))
                masked = set(cands)

    # ② 원문 금액 후보 (이유 포함)
    st = _stated_info(rel)
    cand_of = {c["id"]: c for c in st["candidates"]}
    totals = [c for c in st["candidates"] if c["kind"] == "total"]

    # ③ 납부 항목과 전체 비용의 관계 (원문 항목 구조·명시적 포함 표현·검증된 총 납부액만 근거)
    # [C-D2 A-2] 납부 항목 사이에 허용하는 줄: 가림 검사를 통과한, 확인된 지원금의 '원문 금액 줄'만
    #  (①에서 이미 계산한 safe·confirmed 재사용 — 재검증·순환 없음 / 비율·전액 구절 줄·원문 납부액 줄·안내 줄은 불가)
    gap_lines = frozenset(s["evidence"] for s in rel["supports"]
                          if s["id"] in confirmed and s["source"] == "item"
                          and s["evidence"] in safe and not _SEPARATE.search(s["evidence"]))
    roles, role_basis = _pay_roles(rel, totals, gap_lines)
    res.update(pay_roles=roles, pay_role_basis=role_basis)
    for p in rel["pays"]:
        rec = {"pay": p["id"], "name": p["name"], "amount": p["amount"], "evidence": p["evidence"]}
        if roles[p["id"]] in ("component", "listed"):
            res["cost_components"].append(p["id"])
        elif roles[p["id"]] == "extra":
            res["extra_pays"].append(rec)
        else:
            res["unclear_pays"].append(rec)
    if res["unclear_pays"]:
        note("pay_inclusion_unclear", "pay_roles")

    # ④ 총 납부액 줄
    if totals:
        values = {c["amount"] for c in totals}
        if rel["supports"]:
            for c in totals:
                _reason(c, "needs_compare")  # 지원금 전·후 어느 금액인지 원문만으로 모름 → 5단위 비교용
        elif gross is not None:
            if values != {gross["amount"]}:
                gross, why = None, "total_mismatch"
                for c in totals:
                    _reason(c, "total_mismatch")
        elif not rel["pays"]:
            blocks = _common_blocks(text, rel, {c["evidence"] for c in totals})
            if len(values) > 1:
                why = "stated_conflict"
                for c in totals:
                    _reason(c, "value_conflict")
            elif blocks or any(set(c["reasons"]) & _STATED_HARD for c in totals):
                why = _block_reason(blocks) if blocks else "stated_unconfirmed"
                for c in totals:
                    for b in blocks:
                        _reason(c, b["code"])
            else:
                t = totals[0]
                gross = {"amount": t["amount"], "text": _won(t["amount"]), "source": "stated_total",
                         "items": [], "evidence": [c["evidence"] for c in totals]}

    if gross is not None:
        for it in gross["items"]:
            it["role"] = roles[it["pay"]]  # 전체 비용 항목마다 구성 관계 표시
        res.update(gross_cost=gross, gross_status="confirmed", masked_lines=sorted(masked))
    elif why is not None:
        res.update(gross_status=("conflict" if why in ("total_mismatch", "stated_conflict")
                                 else "unverified" if why in ("mask_unsafe_line",) + _MASK_COMPARE
                                 else "items_only"), gross_reason=why)
        note("mask_changed" if why in _MASK_COMPARE else why, "gross_cost")

    # ⑤ 원문 금액 상태
    res.update(stated_status=st["stated_status"], stated_burden=st["stated_burden"],
               burden_status=st["burden_status"])
    if st["stated_status"] == "conflict":
        res["now_pay_status"] = "conflict"
        note("stated_conflict", "now_pay")
    elif st["stated_status"] == "conditional":
        res["now_pay_status"] = "unconfirmed"
        note("stated_unconfirmed", "now_pay")
    elif st["stated_status"] == "relation_only":  # '차감 후 납부액'만 있음 → 독립 납부액으로 확정하지 않음
        if calc.get("plan_ready") is True:
            res["now_pay_status"] = "relation_only"  # 5단위에서 계산값과 비교만
        else:
            res["now_pay_status"] = "unconfirmed"
            note("stated_unconfirmed", "now_pay")
            for c in st["candidates"]:
                if c["kind"] == "relation":
                    _reason(c, "relation_unclear")
    if st["burden_status"] == "conflict":
        note("burden_conflict", "stated_burden")

    # ⑥ 지금 낼 금액 — 모든 경로가 같은 막는 이유 목록을 씀 (A안도 빠짐없이)
    now = st["stated_now"]
    used = set()
    if now is not None:
        mine = [cand_of[i] for i in now["ids"]]
        own = set(now["evidence"])
        a_plan = bool(rel["supports"]) and calc.get("plan_ready") is not True
        # 성격 불명·다른 금액·납부 조건 + 연결되지 않은 조건·지원금별 조건 중 '내는 돈'에 관한 것 (공통 함수)
        blocks = _condition_blocks(text, rel, own | safe, own)
        if not now["relation_free"]:
            blocks.append("relation_word")
        if st["burden_status"] == "conflict":
            blocks.append("burden_conflict")
        if res["gross_status"] == "conflict":
            blocks.append("gross_conflict")  # 총 납부액과 항목 합계가 다름
        if gross is not None and now["amount"] > gross["amount"]:
            blocks.append("stated_over_gross")
        if rel["supports"] and res["unclear_pays"]:
            blocks.append("pay_inclusion_unclear")
        if a_plan:
            if rel["doc_issues"]:
                blocks.append("doc_issues")  # 문서 전체 확인 필요 사항
            if calc.get("doc_blocks"):
                blocks.append("calc_doc_blocks")  # 3단위가 막은 성격 불명 금액·확인 필요 사항
            if res["extra_pays"]:
                blocks.append("extra_pay")
            if any(t.get("status") != "matched" for t in calc.get("total_checks") or []):
                blocks.append("computed_conflict")  # 3단위 지원금 합계 대조 불일치·불명확
            if any(c.get("type") in ("mismatch", "over") for c in calc.get("checks") or []):
                blocks.append("computed_conflict")  # 3단위 계산 충돌
        blocks = _uniq(blocks)
        res["now_pay_blocks"] = blocks
        if (not a_plan and not rel["pays"] and not rel["supports"] and not rel["unresolved"]
                and not rel["doc_issues"] and len(rel["stated"]) == len(now["ids"]) and not blocks):
            res["now_pay"] = {**now, "source": "stated", "relation_check": False, "expected_burden_allowed": False}
            res["now_pay_status"] = "stated"
            used = set(now["ids"])
        elif a_plan and not blocks:
            # A안: 지원 관계가 불분명하지만 지금 낼 금액이 원문에 분명함 → 그 금액만 (예상 부담금·그래프·계산 과정 없음)
            res["now_pay"] = {**now, "source": "stated_only", "relation_check": True,
                              "expected_burden_allowed": False}
            res["now_pay_status"] = "stated_only"
            used = set(now["ids"])
            note("stated_only", "now_pay")
        elif not a_plan and (rel["pays"] or rel["supports"]) and not (set(blocks) - {"relation_word"}):
            res["now_pay_status"] = "compare"  # 5단위에서 계산값과 비교 (다르면 mismatch, A안으로 우회하지 않음)
            for c in mine:
                _reason(c, "needs_compare")
        else:
            now = None  # 확정하지 않은 값은 stated_now로도 넘기지 않음 (후보에 이유와 함께 보존)
            conflict = {"stated_over_gross", "gross_conflict", "burden_conflict", "computed_conflict"} & set(blocks)
            res["now_pay_status"] = "conflict" if conflict else "unconfirmed"
            note("stated_over_gross" if "stated_over_gross" in blocks else "stated_unconfirmed", "now_pay")
            for c in mine:
                for b in blocks:
                    _reason(c, b)
        res["stated_now"] = now
    res["stated_candidates"] = [c for c in st["candidates"] if c["id"] not in used]
    res["checks"] = checks
    return res


# ==========================================
# 7. (5단위) 금액 계획 · 계산 과정 · 지원금 상세 정보
# ==========================================
# - 1~4단위 결과(analyze_relations·item_supports·usable_supports·amount_basis·stated_conflict)만 다시 씀
#   (지원 관계·금액 판단을 새로 만들지 않음)
# - 지원금 계산값은 usable_supports()로만 가져옴 (plan_ready가 False면 계산값을 쓰거나 표시하지 않음)
# - 조건부·최대 한도 지원금은 확정 선차감에 쓰지 않고, 여러 개를 합산하지 않음 (3단위 support_totals 그대로)
# - 모든 최종 납부액 확정 경로가 같은 차단 사유(_final_blocks)를 거침 — 관계 미검증·금액 충돌을 우회하지 않음
# - 확정할 수 없는 금액은 None (0원을 넣지 않음) / '원문에 정보 없음'과 '관계 미검증'을 구분
# - 최종 금액·계산 과정 검증에 실패하면 그 결과에 의존하는 지원금 계산값·계산 과정·그래프·주요 표시·할 일 안내도 함께 낮춤
#   (독립적으로 검증된 정보와 원문 정보는 유지)
# - 실제 심사·지급 상태는 만들지 않음 (actual_status는 항상 'unknown')

# 화면 안내 문구 기준 (계산 근거가 확인된 금액 ≠ 실제 지급이 확정된 금액)
_PLAN_LABELS = {
    "now": "지금 납부해야 하는 금액",
    "gross": "전체 비용",
    "deducted": "원문에서 차감 관계가 확인된 지원금",
    "refund": "예상 환급금",
    "if_met": "조건 충족 시 예상 지원금",
    "after": "지원금 수령 후 예상 부담금",
    "max_support": "최대 지원 가능 금액",
    "agency": "지원금 지급 여부는 기관 확인 필요",
    "not_stated": "원문에 정보 없음",
    "unverified": "원문에서 관계를 확인하지 못함",
    # 신규 칸 (2-5단계 확정 화면 문구 기준 — 화면 적용은 2-5단계)
    "conditional": "예상 납부액(확인 필요)",
    "later": "별도 지원금",
}
_PLAN_MESSAGES = {
    "mismatch": ("mismatch", "원문에 적힌 금액과 계산한 금액이 달라 금액을 확정하지 않았어요. 기관에 확인해 주세요."),
    "mixed_method": ("unverified", "지급 방식이 서로 다른 지원금이 함께 있어 하나의 계산으로 합치지 않았어요."),
    "method_unclear": ("unverified", "지원금이 미리 빠지는지, 납부 후 돌려받는지 원문으로 확인하지 못했어요."),
    "relation_unclear": ("unverified", "지원금과 납부 금액의 관계를 원문으로 확인하지 못했어요. 기관에 확인해 주세요."),
    "unclassified_amount": ("unverified", "성격을 알 수 없는 금액이 있어 기관 확인이 필요해요."),
    "deduct_conditional": ("conditional", "조건부·최대 한도 지원금은 미리 빠진 금액으로 계산하지 않았어요."),
    "burden_multi": ("conditional", "조건부·범위 지원금이 여러 개라 예상 부담금을 하나로 합쳐 계산하지 않았어요."),
    "negative": ("unverified", "계산 결과가 0원보다 작거나 범위가 맞지 않아 금액을 확정하지 않았어요."),
    "amount_invalid": ("unverified", "계산 결과를 검증하지 못해 금액을 확정하지 않았어요."),
    "now_unconfirmed": ("unverified", "지금 납부해야 하는 금액을 원문으로 확정하지 못했어요."),
}
# 4단위 전체 비용 출처 → 금액 계획의 출처 이름
_GROSS_SOURCE = {"items_sum": "items_sum", "single": "single_item", "stated_total": "stated_total"}
# 조건 종류 → 상세 화면의 조건 묶음 (지원 자격 / 지급 조건 / 선택 조건 / 중복 지원 제한 / 기타)
_COND_GROUPS = {"eligibility": "eligibility", "payout": "payout", "required": "payout", "optional": "optional",
                "duplicate": "duplicate", "late": "other", "other": "other"}
# 계산 경로에서만 차단 사유에서 빼는 4단위 이유 — 같은 줄의 지원 관계 말은 '원문만으로 확정'을 막을 뿐,
#  관계가 검증된 계산값과 비교하는 데에는 문제가 없음 (원문·A안 경로에서는 그대로 차단)
_COMPARE_ONLY = {"relation_word"}
# '납부할 금액 없음'을 직접 밝힌 말 (받는 돈만 있는 서류에서 납부 대상이 없음이 확인되는 경우)
_NO_PAYMENT = re.compile(r"(?:납부|부담|결제)\s*(?:하실|할)?\s*(?:금액|비용|액|금)?\s*(?:은|는|이|가)?\s*"
                         r"없(?:음|습니다|어요|다)")


def _money(value) -> dict:
    """정확한 정수 금액과 표시 문자열 (확정할 수 없으면 둘 다 None — 0원을 넣지 않음)"""
    return {"value": value, "amount": _won(value)} if _is_won(value) else {"value": None, "amount": None}


def _dedupe(xs) -> list:
    """순서를 지키며 같은 기록 제거 (dict 기록용)"""
    out = []
    for x in xs:
        if x not in out:
            out.append(x)
    return out


def _clear(obj: dict, status: str = "check") -> None:
    """금액 칸을 확인 필요(또는 none)로 — 값이 없는데 확정·범위 상태가 남지 않도록 금액 칸을 함께 지움"""
    obj.update(status=status, value=None, amount=None)
    for k in ("min", "max", "if_met"):
        if k in obj:
            obj[k] = None


def _guard_status(obj: dict) -> bool:
    """status와 금액이 맞는지
    confirmed: value가 정수 / range: 최소·최대가 정수이고 최소 ≤ 최대
    (조건 충족 시 범위가 있으면 최소 ≤ 조건 충족 최소 ≤ 조건 충족 최대 ≤ 최대, 범위 지원금 1개면 possible 순서)"""
    if obj["status"] == "confirmed":
        return _is_won(obj.get("value"))
    if obj["status"] != "range":
        return True
    if "min" in obj:
        lo, hi = obj.get("min"), obj.get("max")
        if not (isinstance(lo, dict) and isinstance(hi, dict) and _is_won(lo.get("value")) and _is_won(hi.get("value"))):
            return False
        if lo["value"] > hi["value"]:
            return False
        im = obj.get("if_met")
        if im is None:
            return True
        if not (isinstance(im, dict) and all(isinstance(im.get(k), dict) and _is_won(im[k].get("value"))
                                             for k in ("min", "max"))):
            return False
        return lo["value"] <= im["min"]["value"] <= im["max"]["value"] <= hi["value"]
    items = obj.get("items") or []
    if len(items) != 1:
        return False
    p = items[0]["possible"]
    return _is_won(p["min"]["value"]) and _is_won(p["max"]["value"]) and p["min"]["value"] <= p["max"]["value"]


def _term(ref, label, value, op, evidence=None) -> dict:
    """계산 항목 하나: 실제 비용·지원금·이전 계산 단계의 식별자, 이름, 정확한 금액, 연산(add/subtract)"""
    return {"ref": ref, "label": label, "value": value, "amount": _won(value) if _is_won(value) else None,
            "op": op, "evidence": evidence}


def _step(sid: str, kind: str, label: str, terms: list, conditional: bool = False) -> dict | None:
    """계산 단계 하나 — 결과는 terms의 정수 값으로만 계산하고, 설명 문장도 그 항목·결과로만 만듦
    첫 항목은 add, 값은 모두 0 이상 정수, 결과가 0원보다 작으면 None (단계를 만들지 않음)"""
    if (not terms or terms[0]["op"] != "add"
            or any(not _is_won(t["value"]) or t["op"] not in ("add", "subtract") for t in terms)):
        return None
    result = sum(t["value"] if t["op"] == "add" else -t["value"] for t in terms)
    if result < 0:
        return None
    parts = [f"{t['label']} {t['amount']}" if i == 0 else f"{'+' if t['op'] == 'add' else '-'} {t['label']} {t['amount']}"
             for i, t in enumerate(terms)]
    return {"id": sid, "kind": kind, "label": label, "terms": terms, "result": result, "amount": _won(result),
            "text": " ".join(parts) + f" = {label} {_won(result)}",
            "evidence": _uniq(t["evidence"] for t in terms if isinstance(t["evidence"], str)),
            "conditional": conditional}


def _calc_text(sc: dict) -> str:
    """지원 금액 계산 방식 설명 (3단위 계산 방식 그대로 — 비율은 정수 분수)"""
    if sc["scope"] == "rate":
        r = sc["rate"]
        return f"× {r['numerator']}/{r['denominator']}" + (" (최대 비율)" if r["kind"] == "cap" else "")
    if sc["scope"] == "full":
        return "전액 지원"
    if sc["scope"] == "cap":
        return f"중 최대 {_won(sc['value'])}"
    return "에 대한 원문 지원 금액"


def _support_step_text(terms: list, sc: dict, name: str, lo: int, hi: int) -> str:
    """지원금 계산 단계 설명 문장 — 5단위 생성과 6단위 형식 검증이 같은 함수를 씀 (서로 다른 기준을 쓰지 않음)"""
    shown = _won(hi) if lo == hi else f"{_won(lo)}~{_won(hi)}"
    return " + ".join(f"{t['label']} {t['amount']}" for t in terms) + f" {_calc_text(sc)} = {name} {shown}"


def _support_steps(r: dict, s: dict, pays: dict) -> list | None:
    """지원금 하나의 계산 단계 — 3단위 계산(_calc_scope·_apply_to_cost)을 다시 적용해 결과가 같을 때만
    항목별(itemized)이면 비용마다, 전체만(total_only)이면 대상 비용 합에 한 번 (항목별로 나누지 않음)
    다시 계산한 값이 3단위 결과와 다르면 None → 이 계산에 의존하는 금액을 확정하지 않음"""
    sc, err = _calc_scope(s)
    if err or r["status"] not in ("itemized", "total_only"):
        return None
    name = r["name"] or "지원금"
    groups = [([row["cost"]], row) for row in r["rows"]] if r["status"] == "itemized" else [(list(r["targets"]), None)]
    out = []
    for ids, row in groups:
        if not ids or any(i not in pays for i in ids):
            return None
        tp = [pays[i] for i in ids]
        rng, why = _apply_to_cost(sc, sum(p["amount"] for p in tp))
        if why or rng != ((row["min"], row["max"]) if row else (r["min"], r["max"])):
            return None
        lo, hi = rng
        terms = [_term(p["id"], p["name"], p["amount"], "add", p["evidence"]) for p in tp]
        rate = None if sc["rate"] is None else {k: sc["rate"][k] for k in ("text", "numerator", "denominator", "kind", "basis")}
        out.append({"id": f"support:{r['id']}" + (f":{ids[0]}" if row else ""), "kind": "support", "label": name,
                    "terms": terms, "result": hi, "amount": _won(hi),
                    "range": None if lo == hi else {"min": lo, "max": hi},
                    "calc": {"scope": sc["scope"], "value": sc["value"], "rate": rate, "cost_limited": sc["cost_limited"]},
                    "text": _support_step_text(terms, sc, name, lo, hi),
                    "evidence": _uniq([p["evidence"] for p in tp] + [s["evidence"]]),
                    "conditional": r["amount_type"] != "confirmed_basis"})
    return out


def _support_ref(r: dict) -> dict:
    """계산에 쓸 수 있는 지원금 하나의 금액 정보 (usable_supports를 통과한 것만 — 실제 지급 보장이 아님)
    if_met: 조건 충족 시 계산값 / possible: 받을 수 있는 범위 (조건부·범위는 최소 0원)"""
    t = r["amount_type"]
    if t == "confirmed_basis":
        label = _PLAN_LABELS["deducted"] if r["method"] == "deduct" else _PLAN_LABELS["refund"]
    else:
        label = _PLAN_LABELS["if_met"] if t == "conditional_expected" else _PLAN_LABELS["max_support"]
    return {"support": r["id"], "name": r["name"], "method": r["method"], "amount_type": t,
            "if_met": {"min": _money(r["min"]), "max": _money(r["max"])},
            "possible": {"min": _money(r["possible"]["min"]), "max": _money(r["possible"]["max"])},
            "label": label, "evidence": list(r["evidence"]), "actual_status": "unknown"}


def _at(where, si: int, li: int) -> bool:
    """원문 위치가 정확히 그 줄인지 (위치 정보가 없으면 False — 임의 위치를 만들지 않음)"""
    return isinstance(where, dict) and where.get("section") == si and where.get("line_index") == li


def _recipient_lines(rel: dict, calc: dict) -> list:
    """자격(대상) 문단의 줄과, 그 줄을 자격 조건 근거로 가진 지원사업 id
    같은 원문 문장이고 원문 위치(항목·줄 번호)도 같을 때만 연결 (반복 안내는 원래 지원금 id로)"""
    primary = {r["id"]: r["merged_into"] or r["id"] for r in calc["supports"]}
    out = []
    for si, sec in enumerate(rel["sections"]):
        if sec["category"] != "eligibility":
            continue
        for li, ln in enumerate(sec["lines"]):
            if not ln:
                continue
            owners = _uniq(primary.get(s["id"], s["id"]) for s in rel["supports"]
                           if any(c["type"] == "eligibility" and c["evidence"] == ln and _at(c.get("where"), si, li)
                                  for c in s["conditions"]))
            out.append({"text": rules.item_text(ln), "evidence": ln, "where": {"section": si, "line_index": li},
                        "supports": owners})
    return out


def document_recipients(rel: dict, calc: dict) -> list:
    """특정 지원사업에 연결할 수 없는 서류 단위 지원 대상자 (연결 근거 없음 / 여러 지원사업에 걸침)
    지원금이 하나뿐이라는 이유로 연결하지 않음. 사용자의 실제 자격 충족 여부는 판단하지 않음"""
    return [{"text": r["text"], "evidence": r["evidence"], "where": r["where"],
             "reason": "multiple_supports" if r["supports"] else "unlinked", "supports": r["supports"]}
            for r in _recipient_lines(rel, calc) if len(r["supports"]) != 1]


def support_details(rel: dict, calc: dict, failed=(), unchecked=()) -> list:
    """지원사업별 상세 정보 (2-5단계 화면용 백엔드 데이터). 1~3단위 결과만 모으고 판단을 새로 하지 않음
    - 지원금 id별로 하나 (3단위가 같은 사업의 반복 안내로 확인한 merged만 묶고, 각 원문 근거·위치를 모두 보존)
    - 칸마다 status: stated(원문 그대로) / verified(관계 검증 통과) / unverified(원문은 있으나 관계 미검증)
                     / not_stated(원문에 없음) — 없는 값은 None·빈 목록 (기관·대상자·금액·날짜를 만들지 않음)
    - 항목별 지원 금액은 usable_supports()를 통과한 지원금만 (총지원금만 있으면 항목별로 나누지 않음)
    - failed(계산 과정 재검증 실패)·unchecked(앞 지원금 실패로 재검증하지 못함)는 계산값을 싣지 않음
      (원문 금액·조건·근거는 유지)
    - 지원 대상자(사람)와 지원 대상 비용(items)은 다른 칸
    - 사용자 부담 금액(전체 비용·현재 납부액·차감·환급·예상 부담금·계산 과정)은 금액 계획의 같은 이름 칸에 있음"""
    failed, unchecked = set(failed), set(unchecked)
    by_sup = {s["id"]: s for s in rel["supports"]}
    pays = {p["id"]: p for p in rel["pays"]}
    usable_ids = {r["id"] for r in usable_supports(calc)} - failed - unchecked
    has_doc_recipients = bool(document_recipients(rel, calc))
    out = []
    for r in calc["supports"]:
        if r["status"] == "merged":
            continue
        group = [by_sup[r["id"]]] + [by_sup[m] for m in r["merged_from"] if m in by_sup]
        s, ok, verified = group[0], r["id"] in usable_ids, group[0]["relation_verified"]

        def has(value):
            return value not in (None, "", [], {})

        # 지원 조건 (충족 여부는 판단하지 않음)
        conds = {k: [] for k in ("eligibility", "payout", "optional", "duplicate", "other")}
        for c in _dedupe(c for g in group for c in g["conditions"]):
            conds[_COND_GROUPS.get(c["type"], "other")].append(c)
        recipients = [{"text": c["text"], "evidence": c["evidence"], "where": c["where"], "source": "support_condition"}
                      for c in conds["eligibility"]]
        # 항목별 지원 정보: 대상 / 지원 제외 / 지원 여부 언급 없음을 먼저 나눈 뒤 금액 상태를 정함
        targets = _uniq(x for g in group for x in g["targets"])
        excluded = _uniq(x for g in group for x in g["excluded"])
        items = []
        for pid, p in pays.items():
            role = "target" if pid in targets else "excluded" if pid in excluded else "not_mentioned"
            row = next((x for x in r["rows"] if x["cost"] == pid), None) if ok and role == "target" else None
            ev_key = "target_evidence" if role == "target" else "excluded_evidence"
            items.append({
                "cost": pid, "name": p["name"], "cost_amount": _money(p["amount"]), "role": role,
                "support": None if row is None else {"amount_type": row["amount_type"], "min": _money(row["min"]),
                                                     "max": _money(row["max"]), "calc": row["calc"], "rate": row["rate"],
                                                     "possible": {"min": _money(row["possible"]["min"]),
                                                                  "max": _money(row["possible"]["max"])}},
                "support_status": ("excluded" if role == "excluded" else "not_mentioned" if role == "not_mentioned"
                                   else "calculated" if row else "total_only" if ok and r["status"] == "total_only"
                                   else "unverified"),
                "evidence": [] if role == "not_mentioned" else _dedupe(e for g in group for e in g[ev_key]
                                                                       if isinstance(e, dict) and e.get("pay") == pid),
                "cost_evidence": {"text": p["evidence"], "line_ref": p["line_ref"]},
            })
        rate = s["rate"]
        cand = s["rate_candidate"] if isinstance(s["rate_candidate"], dict) else None
        scheds = _dedupe(x for g in group for x in g["payout_schedule"])
        notes = _dedupe(x for g in group for x in g["payout_schedule_notes"])
        statuses = {g["payout_schedule_status"] for g in group}
        sched_status = ("conflict" if "conflict" in statuses else "unclear" if "unclear" in statuses
                        else s["payout_schedule_status"])
        method = s["method"] if s["method"] in ("deduct", "reimburse") else None
        pe = s["provider_evidence"] or {}
        step_flag = "steps_unverified" if r["id"] in failed else "steps_unchecked" if r["id"] in unchecked else None
        out.append({
            "id": r["id"], "merged_from": list(r["merged_from"]),
            # 기본 정보
            "name": {"value": s["name"], "status": "stated" if has(s["name"]) else "not_stated",
                     "evidence": s["evidence"], "line_ref": s["line_ref"]},
            "provider": {"value": s["provider"], "status": "stated" if has(s["provider"]) else "not_stated",
                         "evidence": pe.get("text"), "where": pe.get("where")},
            "recipients": {"items": recipients,
                           "status": "stated" if recipients else "unverified" if has_doc_recipients else "not_stated"},
            "stated_amount": {**_money(s["amount"]), "text": s["amount_text"], "kind": s["amount_kind"],
                              "status": "stated" if has(s["amount_text"]) else "not_stated",
                              "evidence": s["evidence"] if has(s["amount_text"]) else None, "line_ref": s["line_ref"]},
            "rate": ({"text": rate["text"], "numerator": rate["numerator"], "denominator": rate["denominator"],
                      "kind": rate["kind"], "basis": rate["basis"], "status": "verified", "evidence": rate.get("evidence")}
                     if rate else {"text": cand.get("text"), "reason": cand.get("reason"), "status": "unverified"}
                     if cand else {"text": None, "status": "not_stated"}),
            "limit": {"amount_cap": _money(s["amount"] if s["amount_kind"] == "cap" else None),
                      "rate_cap": rate["text"] if rate and rate["kind"] == "cap" else None,
                      "cost_limit": list(s["cost_limit"]),
                      "status": "stated" if (s["amount_kind"] == "cap" or (rate and rate["kind"] == "cap")
                                             or s["cost_limit"]) else "not_stated"},
            # 항목별 지원 정보
            "items": items,
            "calc": {"scope": r["scope"], "status": r["status"], "reason": r["reason"], "usable": ok},
            "amount": _support_ref(r) if ok else None,
            # 지원 조건
            "conditions": conds, "payout_condition": s["payout_condition"],
            # 지급 정보 (계좌 지급 같은 지급 수단만으로 환급 방식이라고 보지 않음)
            "payout": {
                "method": {"value": method,
                           "status": (("verified" if verified else "unverified") if method else
                                      "unverified" if s["method"] or s["method_evidence"] else "not_stated"),
                           "evidence": list(s["method_evidence"])},
                "pre_deduct": (method == "deduct") if verified and method else None,
                "reimburse": (method == "reimburse") if verified and method else None,
                "direct": {"value": None, "status": "unverified" if s["payment_means"] else "not_stated",
                           "evidence": list(s["payment_means"])},
                "means": list(s["payment_means"]),
                "dates": [x for x in scheds if x["type"] in ("exact", "planned", "approx", "after", "by")],
                "periods": [x for x in scheds if x["type"] == "period"],
                "relative": [x for x in scheds if x["type"] == "relative"],
                "schedule_notes": notes, "schedule_status": sched_status,
                "needs_check": sched_status in ("conflict", "unclear") or any(x["needs_check"] for x in scheds),
            },
            # 원문 및 검증 정보
            "evidence": [{"text": g["evidence"], "line_ref": g["line_ref"], "support": g["id"]} for g in group],
            "relation_status": "verified" if verified else "unverified",
            "amount_status": step_flag or ("usable" if ok else r["status"]),
            "checks": _uniq(list(r["issues"]) + ([r["reason"]] if r["reason"] else []) + ([step_flag] if step_flag else [])),
            "actual_status": "unknown",
        })
    return out


def _support_item(d: dict) -> dict:
    """support_items 한 줄 — support_details와 같은 결과에서만 뽑음 (서로 다른 판단 기준을 쓰지 않음)"""
    return {"id": d["id"], "name": d["name"]["value"], "provider": d["provider"]["value"],
            "targets": [i["cost"] for i in d["items"] if i["role"] == "target"],
            "excluded": [i["cost"] for i in d["items"] if i["role"] == "excluded"],
            "conditions": {k: [c["text"] for c in v] for k, v in d["conditions"].items()},
            "method": d["payout"]["method"]["value"], "schedule_status": d["payout"]["schedule_status"],
            "relation_status": d["relation_status"], "amount_status": d["amount_status"],
            "amount_type": d["amount"]["amount_type"] if d["amount"] else None, "actual_status": "unknown"}


def _plan_mode(rel: dict, calc: dict, usable: list) -> tuple:
    """서류의 금액 처리 유형·지원 관계 상태. 반환 (mode, relation_status, 확인 이유)
    - 성격을 알 수 없는 금액(unresolved)이 남은 서류는 none(금액 정보 없음)으로 보지 않음
    - 선차감·환급은 plan_ready이고 계산에 쓸 지원금의 방식이 모두 같을 때만 (섞이면 하나로 합치지 않음)"""
    has_pay = bool(rel["pays"]) or any(t["kind"] in ("now", "total", "relation", "burden") for t in rel["stated"])
    sups = rel["supports"]
    if not sups:
        if rel["doc_issues"] or any(u["reason"] == "support_total" for u in rel["unresolved"]):
            return "unclear", "unverified", "relation_unclear"  # 금액 없는 지원 안내·지원금 합계 줄만 있음
        if not has_pay and rel["unresolved"]:
            return "unclear", "not_needed", "unclassified_amount"  # 성격을 알 수 없는 금액만 있음
        return ("pay_only" if has_pay else "none"), "not_needed", None
    relation = ("verified" if calc.get("plan_ready") is True
                else "partial" if any(s["relation_verified"] for s in sups) else "unverified")
    if not has_pay:
        return "support_only", relation, None
    if relation != "verified":
        return "unclear", relation, "relation_unclear"
    methods = {r["method"] for r in usable}
    if methods == {"deduct"}:
        return "pre_deducted", relation, None
    if methods == {"reimburse"}:
        return "reimburse", relation, None
    return "unclear", relation, "mixed_method" if {"deduct", "reimburse"} <= methods else "method_unclear"


def _final_blocks(text: str, rel: dict, basis: dict, path: str) -> list:
    """최종 납부액을 확정하기 전 공통 차단 사유 — 계산·원문(stated)·A안 모든 경로에 같은 기준 (4단위 결과 재사용)
    ① 4단위 now_pay_blocks (계산 경로에서만 비교용 relation_word 제외 — 관계 미검증·충돌 사유는 그대로)
    ② 4단위 상태: 원문 납부액 충돌·조건부 / 본인 부담금 충돌·조건부 / 총 납부액과 항목 합계 충돌
    ③ 원문 금액 후보의 확정 불가 이유 (_STATED_HARD — 조건·값 충돌 등)
    ④ 서류 전체 '내는 돈' 조건 (_condition_blocks — 원문 '지금 낼 금액'이 없는 서류도 검사)
    path: calculated(계산값으로 확정) / stated(원문 금액으로 확정)"""
    codes = list(basis["now_pay_blocks"])
    if path == "calculated":
        codes = [c for c in codes if c not in _COMPARE_ONLY]
    for key, prefix in (("stated_status", "stated"), ("burden_status", "burden")):
        if basis[key] in ("conflict", "conditional"):
            codes.append(f"{prefix}_{basis[key]}")
    if basis["gross_status"] == "conflict":
        codes.append("gross_conflict")
    for c in basis["stated_candidates"]:
        codes += [f"{c['kind']}:{r}" for r in c["reasons"] if r in _STATED_HARD]
    own = set()
    for src in (basis["now_pay"], basis["stated_now"]):
        if isinstance(src, dict):
            own |= set(src["evidence"])
    codes += _condition_blocks(text, rel, set(basis["masked_lines"]) | own, own)
    return _uniq(codes)


def _comparable(c: dict) -> bool:
    """원문 금액 후보를 계산값과 '비교'에 쓸 수 있는지 (정확한 금액·조건 없음 — 이것만으로 확정하지 않음)"""
    return _is_won(c.get("amount")) and not (set(c.get("reasons") or []) & _STATED_HARD)


def _compare(kind: str, src: dict, computed, target: str) -> dict | None:
    """원문 금액 하나와 계산값 비교 (stated_conflict 재사용). 다르면 충돌 기록, 같거나 비교할 수 없으면 None"""
    hit = stated_conflict({"amount": src.get("amount")}, computed)
    if hit is None:
        return None
    ev = src.get("evidence")
    return {"kind": kind, "target": target, "name": src.get("name"),
            "stated": hit["stated"], "stated_amount": _won(hit["stated"]),
            "computed": hit["computed"], "computed_amount": _won(hit["computed"]), "diff": hit["diff"],
            "range": None, "evidence": list(ev) if isinstance(ev, list) else [ev]}


# ----- 신규 칸 (수정 1단계): 조건부 예상 납부액 · 원문 명시 납부액 · 별도 지원금 · 안내 코드 -----
# 확정 금액 칸(now_pay·차감·환급·부담금·계산 과정)과 섞지 않음 — 판단은 금액이 같은지가 아니라 상태·ID·근거로만 함
_COND_STATUS = {"none", "conditional"}
_COND_BASIS = {"planned", "condition"}                       # planned: 차감 예정 / condition: 지급·적용 조건
_STATED_KINDS = {"now", "relation", "burden", "total"}
_STATED_COMPARE = {"match", "match_gross", "mismatch", "not_compared"}
# 원문 금액 종류별로 비교할 수 있는 대상 칸
_KIND_TARGETS = {"now": {"now_pay", "conditional_pay", "gross_cost"},
                 "total": {"now_pay", "conditional_pay", "gross_cost"},
                 "relation": {"now_pay", "conditional_pay", "expected_burden"},
                 "burden": {"now_pay", "conditional_pay", "expected_burden"}}
_LATER_STATUS = {"none", "stated", "check"}
_NOTICE_ORDER = ("check_relation", "check_applied", "unlinked_condition")  # 안내 코드 (이 순서로만 저장)
_SUPPORT_ISSUES = {"unlinked_relation", "support_without_amount", "support_unsure"}
_COND_KEYS = frozenset({"status", "kind", "basis", "value", "amount", "supports", "terms", "conditions", "evidence",
                        "label"})
_COND_TERM_KEYS = frozenset({"ref", "label", "op", "value", "amount"})
_COND_COND_KEYS = frozenset({"text", "evidence"})
_STATED_KEYS = frozenset({"id", "kind", "name", "value", "amount", "evidence", "line_ref", "compare", "target"})
_LATER_KEYS = frozenset({"status", "total", "total_basis", "period", "items", "evidence", "label"})
_LATER_ITEM_KEYS = frozenset({"support", "name", "value", "amount", "rate", "period", "evidence"})
_LATER_BASIS_KEYS = frozenset({"type", "evidence", "combinable", "supports"})  # 합산 근거·함께 받음 근거·합산 범위
_LATER_TOTAL_BASIS = {"same_period", "stated_total"}       # 총액 근거: 같은 지급 기간 / 원문 합계
_UNLINKED_BLOCK_TYPES = {"payout", "required", "eligibility", "other"}  # 연결되지 않으면 예상 금액을 막는 조건


def _no_conditional() -> dict:
    """조건부 예상 납부액 없음 (기본값 — 금액은 None, 0원을 넣지 않음)"""
    return {"status": "none", "kind": None, "basis": None, **_money(None), "supports": [], "terms": [],
            "conditions": [], "evidence": [], "label": _PLAN_LABELS["conditional"]}


def _no_later_support() -> dict:
    """별도·다음 기간 지원금 없음 (기본값 — 이번 단계에서는 값을 만들지 않고 구조만 둠)"""
    return {"status": "none", "total": None, "total_basis": None, "period": None, "items": [], "evidence": [],
            "label": _PLAN_LABELS["later"]}


def _pay_way_line(line: str) -> bool:
    """분할·선택·별도·추가처럼 '내는 방법·범위'를 바꾸는 말이 있는지 (지원금 자신의 조건이어도 제외하지 않음)"""
    return bool(rules._NO_SUM_TEXT.search(line) or _OPTIONAL_COND.search(line) or _SEPARATE.search(line))


def _conditional_blocks(text: str, rel: dict, basis: dict, used: set) -> list:
    """조건부 예상 납부액 전용 차단 사유 (비어 있어야 만들 수 있음)
    ① 계산 경로의 공통 차단 사유(_final_blocks)는 pay_condition만 빼고 모두 그대로
       (성격 불명 금액·일반 표기 밖 금액·원문 금액 충돌·조건부 원문 금액·관계 확인 사항 등)
    ② 원문 명시 금액 줄 자체 검사: 그 줄에서 금액 이름·금액을 뺀 나머지에 분할·선택·별도·추가 납부 같은
       납부 방식 말이나 납부 조건이 있으면 pay_condition (원문 금액과 실제 납부 조건이 같은 줄에 있는 경우)
    ③ pay_condition은 원문 줄 단위로 다시 모아, 아래를 모두 만족하는 줄만 제외 / 하나라도 남으면 pay_condition
       - 계산에 쓴 지원금 자신의 조건 기록 근거 줄 (2단위가 그 지원금에 연결한 조건)
       - 연결되지 않은 서류 조건·다른 지원금의 조건·납부 항목 줄이 아님
       - 분할·선택·별도·추가 같은 납부 방식 말이 없음
       - 원문 본문에 정확히 한 번만 나오는 줄 (같은 문장이 반복되면 연결 관계를 구분할 수 없으므로 제외하지 않음)
       원문 금액 줄도 본문에 한 번만 나올 때만 줄 검사에서 건너뜀 (반복되면 모든 위치를 검사)
       4단위가 pay_condition을 찾았는데 다시 모은 줄이 없으면 근거를 확인하지 못한 것이므로 차단
    ④ 연결되지 않은 지원 조건(지급·필수·자격·기타)이 서류에 있으면 unlinked_condition
       (어느 지원금의 조건인지 모르면 예상 금액의 전제가 불확실 — 일반 연체 안내만 있는 경우 제외)"""
    codes = [c for c in _final_blocks(text, rel, basis, "calculated") if c != "pay_condition"]
    body = [x.strip() for x in _body_lines(text, rules.split_sections(text))]

    def once(line: str) -> bool:
        """원문 본문에 정확히 한 번 나오는 줄인지 (반복·없음이면 위치를 하나로 정할 수 없음)"""
        return body.count(line) == 1

    # ② 원문 명시 금액 줄 → 그 금액 이름 (줄 검사에서 이름·금액을 빼고 남은 말만 봄)
    own = {}
    for src in (basis["now_pay"], basis["stated_now"]):
        if isinstance(src, dict):
            for ev in src["evidence"]:
                if isinstance(ev, str):
                    own.setdefault(ev, src.get("name"))
    for ln, name in own.items():
        rest = ln.replace(name, " ", 1) if isinstance(name, str) and name else ln
        rest = rules.MONEY_RE.sub(" ", rest)
        if _pay_way_line(rest) or _line_pay_condition(rest):
            codes.append("pay_condition")  # 원문 금액과 실제 납부 조건이 같은 줄에 있음
    skip = {ln for ln in own if once(ln)}

    # ③ 납부 조건 줄을 원문 줄 단위로 다시 모음
    conds = list(rel["doc_conditions"]) + [r for s in rel["supports"] for r in s["conditions"]]
    lines = [b["evidence"] for b in _common_blocks(text, rel, skip) if b["code"] == "pay_condition"]
    lines += [r["evidence"] for r in conds
              if isinstance(r.get("evidence"), str) and r["evidence"] not in skip
              and _PAY_WORD.search(r["evidence"]) and not _late_notice_only(r, conds)]

    def evidence_of(records) -> set:
        return {r["evidence"] for r in records if isinstance(r.get("evidence"), str)}

    mine = evidence_of(r for s in rel["supports"] if s["id"] in used for r in s["conditions"])
    others = (evidence_of(rel["doc_conditions"])
              | evidence_of(r for s in rel["supports"] if s["id"] not in used for r in s["conditions"])
              | {p["evidence"] for p in rel["pays"]})

    def excusable(line: str) -> bool:
        """계산에 쓴 지원금 자신의 조건 줄로만 확인되는 경우에만 차단 사유에서 제외"""
        return line in mine and line not in others and not _pay_way_line(line) and once(line)

    if any(not excusable(ln) for ln in lines):
        codes.append("pay_condition")
    elif "pay_condition" in basis["now_pay_blocks"] and not lines:
        codes.append("pay_condition")
    # ④ 연결되지 않은 지원 조건
    if any(isinstance(r, dict) and r.get("type") in _UNLINKED_BLOCK_TYPES and not _late_notice_only(r, conds)
           for r in rel["doc_conditions"]):
        codes.append("unlinked_condition")
    return _uniq(codes)


def _conditional_candidate(text, rel, basis, mode, gross, usable, blocked_pays) -> dict | None:
    """조건부 예상 납부액 후보 — 선차감 서류에서 조건부 지원금 때문에 지금 낼 금액을 확정하지 못한 경우만
    값 = 전체 비용 항목 합 − 계산에 쓸 수 있는 지원금 전부 (조건 없는 지원금도 뺌 — T40, 각 지원금은 한 값일 때만)
    None(만들지 않음):
      - 선차감 아님 / 납부 항목으로 근거를 보일 수 없음 / 조건부 지원금이 없음 / 최대 한도·범위 지원금
      - 지원금 id·merged_from 참조가 실제 지원금 목록에 없거나 중복 (빼고 계산하지 않음)
      - 묶인 지원금 기록 중 하나라도 지원 관계가 검증되지 않음 / 차감 방식이 아님
      - 적용 대상 불명확: 대상 없음·항목 밖·반복 안내끼리 대상이 다름·제외 대상과 겹침
      - 두 지원금이 같은 비용을 줄임(중복 차감) / 지원금이 대상 비용 합보다 큼
      - 조건이 확인되지 않은 조건부 지원금 / 결과가 0원 미만·전체 비용 초과 / 지원금 자신의 조건이 아닌 차단 사유
    원문 금액과의 비교(충돌하면 버림)는 build_money_plan ④-2에서 — 이 값은 확정 금액이 아님"""
    if mode != "pre_deducted" or gross is None or blocked_pays or not usable:
        return None
    items = gross["items"]
    if gross["source"] not in ("items_sum", "single") or not items:
        return None
    if all(r["amount_type"] == "confirmed_basis" for r in usable):
        return None
    if any(r["amount_type"] not in ("confirmed_basis", "conditional_expected")
           or not _is_won(r["min"]) or r["min"] != r["max"] for r in usable):
        return None
    by_sup = {s["id"]: s for s in rel["supports"]}
    pay_amt = {it["pay"]: it["amount"] for it in items}
    seen, used, conds = set(), set(), []
    for r in usable:
        refs = [r["id"], *r["merged_from"]]
        if len(set(refs)) != len(refs) or any(x not in by_sup for x in refs) or used & set(refs):
            return None  # 실제 지원금 목록에 없는·중복된·다른 지원금과 겹친 참조 — 빼고 계산하지 않음
        if r["method"] != "deduct":
            return None
        group = [by_sup[x] for x in refs]
        if not all(g["relation_verified"] is True for g in group):
            return None  # 지원 관계가 검증되지 않은 기록이 하나라도 있음
        targets = set(group[0]["targets"])
        if (not targets or not targets <= set(pay_amt) or targets & seen
                or any(g["targets"] and set(g["targets"]) != targets for g in group[1:])
                or any(set(g["excluded"]) & targets for g in group)):
            return None  # 적용 대상 불명확 / 같은 비용을 두 지원금이 함께 줄임
        if r["min"] > sum(pay_amt[t] for t in targets):
            return None  # 지원 대상 비용보다 큰 차감
        seen |= targets
        used |= set(refs)
        if r["amount_type"] != "confirmed_basis":
            mine = _dedupe(c for g in group for c in g["conditions"])
            if not mine:
                return None  # 적용 조건이 확인되지 않은 조건부 지원금
            conds += mine
    value = sum(pay_amt.values()) - sum(r["min"] for r in usable)
    if not 0 <= value <= gross["amount"] or _conditional_blocks(text, rel, basis, used):
        return None
    conds = _dedupe(conds)
    return {"value": value,
            # 명사형 '예정된 차감' 조건도 '차감 예정'으로 표시 (수정 2단계 A — 조건 기록은 2단위가 의심 말 없을 때만 함)
            "basis": "planned" if all(_planned_any(c["text"]) for c in conds) else "condition",
            "supports": [r["id"] for r in usable],
            "terms": ([{"ref": it["pay"], "label": it["name"], "op": "add", **_money(it["amount"])} for it in items]
                      + [{"ref": r["id"], "label": r["name"], "op": "subtract", **_money(r["min"])} for r in usable]),
            "conditions": [{"text": c["text"],
                            "evidence": c["evidence"] if isinstance(c.get("evidence"), str) else None} for c in conds],
            "evidence": _uniq([it["evidence"] for it in items] + [e for r in usable for e in r["evidence"]])}


def _ref_or_none(x):
    """원문 위치 [항목, 줄] (0 이상 정수 2개)만 그대로, 아니면 None (임의 위치를 만들지 않음)"""
    return list(x) if isinstance(x, (list, tuple)) and len(x) == 2 and all(_is_won(v) for v in x) else None


def _burden_rows(basis: dict) -> list:
    """원문 본인 부담금(stated_burden)의 근거 줄마다 (id, 근거 줄)
    같은 근거 줄의 burden 후보 id를 위치 순서대로 하나씩 짝지음 (이미 짝지은 id는 다시 쓰지 않음)
    후보가 없으면(합성 자료) 'b1'·'b2'… — 충돌 기록과 원문 명시 납부액 기록을 id로 연결하기 위한 값"""
    sb = basis["stated_burden"]
    if not isinstance(sb, dict):
        return []
    pool = [c for c in basis["stated_candidates"] if isinstance(c, dict) and c.get("kind") == "burden"]
    taken, out = set(), []
    for k, ev in enumerate(sb.get("evidence") or [], 1):
        hit = next((c for c in pool if c.get("evidence") == ev and c.get("id") not in taken), None)
        rid = hit["id"] if hit else f"b{k}"
        taken.add(rid)
        out.append((rid, ev))
    return out


def _stated_pay(rel: dict, basis: dict, compared: dict) -> list:
    """원문 명시 납부액 기록 — 원문에 적힌 금액 줄마다 하나 (같은 금액·같은 문장이어도 위치마다 따로)
    {id, kind, name, value, amount, evidence: [원문 줄], line_ref, compare, target}
      compare: match(대상 칸 값과 같음) / match_gross(차감 전 전체 비용과 같음) / mismatch / not_compared
      target : 비교한 칸 (now_pay / conditional_pay / expected_burden / gross_cost, 비교하지 않았으면 None)
    정확한 금액·원문 줄이 있는 기록만, 원문 순서대로 (프로그램 계산값을 원문 금액으로 쓰지 않음)"""
    rows, seen = [], set()

    def add(rid, kind, name, value, ev, line_ref):
        if type(rid) is not str or rid in seen or kind not in _STATED_KINDS or not _is_won(value) or type(ev) is not str:
            return
        seen.add(rid)
        cmp, tgt = compared.get(rid, ("not_compared", None))
        rows.append({"id": rid, "kind": kind, "name": name if isinstance(name, str) else None, **_money(value),
                     "evidence": [ev], "line_ref": _ref_or_none(line_ref), "compare": cmp, "target": tgt})

    for c in basis["stated_candidates"]:
        if isinstance(c, dict):
            add(c.get("id"), c.get("kind"), c.get("name"), c.get("amount"), c.get("evidence"), c.get("line_ref"))
    for src in (basis["now_pay"], basis["stated_now"]):
        if isinstance(src, dict):
            ids, evs = list(src.get("ids") or []), list(src.get("evidence") or [])
            for i, rid in enumerate(ids):
                add(rid, src.get("kind") or "now", src.get("name"), src.get("amount"),
                    evs[i] if i < len(evs) else None, src.get("line_ref") if len(ids) == 1 else None)
    sb, brows = basis["stated_burden"], _burden_rows(basis)
    for rid, ev in brows:
        add(rid, "burden", sb.get("name"), sb.get("amount"), ev, sb.get("line_ref") if len(brows) == 1 else None)
    order = {t.get("id"): i for i, t in enumerate(rel["stated"]) if isinstance(t, dict)}
    rows.sort(key=lambda r: order.get(r["id"], len(order)))  # 원문 순서 (같으면 만든 순서 유지)
    return rows


def _notices(rel: dict, relation: str, applied_unclear: bool, now_confirmed: bool) -> list:
    """정해진 안내 코드만 (자유 문장 없음 — 화면 문구는 2-5단계에서 코드별로)
    check_relation     : 지원 관계를 원문으로 확인하지 못함 / 연결되지 않은 지원 관계·금액 없는 지원 안내
    check_applied      : 지원금 반영 여부 확인 (확정 납부액이 없을 때만)
                         - 차감 예정인데 '차감 후 납부액'이 적혀 있음
                         - 조건부 예상 납부액이 원문 금액과 충돌해 버려짐 (원문 금액이 반영 전·후 어느 쪽인지 모름)
    unlinked_condition : 어느 지원금의 것인지 연결되지 않은 지급·필수 조건"""
    codes = set()
    if ((rel["supports"] and relation != "verified")
            or any(isinstance(i, dict) and i.get("code") in _SUPPORT_ISSUES for i in rel["doc_issues"])):
        codes.add("check_relation")
    if applied_unclear and not now_confirmed:
        codes.add("check_applied")
    if rel["supports"] and any(isinstance(r, dict) and r.get("type") in ("payout", "required")
                               for r in rel["doc_conditions"]):
        codes.add("unlinked_condition")
    return [c for c in _NOTICE_ORDER if c in codes]


def _plan_steps(mode: str, gross: dict, now_value, deducted: list, refunds: list, burden: dict, rel: dict) -> dict:
    """계산 과정. 반환 {steps, now_ok, after_ok, failed, unchecked}
    모든 단계는 실제 항목과 정수 결과로만 만들고, 금액 계획 값과 다시 맞춰 봄
    now_ok False  : 현재 납부액에 필요한 단계(전체 비용·선차감 지원금·현재 납부액) 생성·재검증 실패
    after_ok False: 예상 부담금에 필요한 단계(환급 지원금·부담금) 생성·재검증 실패 → 현재 납부액 단계만 보존
    failed        : 재검증에 실패한 지원금 (어느 지원금이 틀렸는지 알 수 없으면 관련 지원금 전부)
    unchecked     : 재검증하지 못한 지원금 (검증 완료로 보지 않음)
                    - 앞 지원금의 실패로 반복이 끝난 경우: 그 뒤 지원금
                    - 전체 비용·현재 납부액 단계에서 먼저 실패해 지원금 재검증을 시작하지 못한 경우: 이번 계산의 지원금 전부"""
    pending = [r["id"] for r in list(deducted) + list(refunds)]  # 이번 계산에서 재검증할 지원금
    fail = {"steps": [], "now_ok": False, "after_ok": False, "failed": [], "unchecked": pending}
    pays = {p["id"]: p for p in rel["pays"]}
    by_sup = {s["id"]: s for s in rel["supports"]}
    steps, g = [], None
    if gross["source"] == "items_sum":
        g = _step("gross", "gross", _PLAN_LABELS["gross"],
                  [_term(it["pay"], it["name"], it["amount"], "add", it["evidence"]) for it in gross["items"]])
        if g is None or g["result"] != gross["amount"]:
            return fail
        steps.append(g)
    if mode == "pay_only":
        return {"steps": steps, "now_ok": now_value == gross["amount"], "after_ok": True, "failed": [], "unchecked": []}
    if not gross["items"]:
        return fail

    def gross_term(op):
        if g:
            return _term("gross", _PLAN_LABELS["gross"], g["result"], op)
        it = gross["items"][0]
        return _term(it["pay"], it["name"], it["amount"], op, it["evidence"])

    sub = lambda r, v: _term(r["id"], r["name"] or "지원금", v, "subtract", r["evidence"][0])  # noqa: E731
    if mode == "pre_deducted":
        for i, r in enumerate(deducted):
            st = _support_steps(r, by_sup[r["id"]], pays)
            if st is None:
                return {**fail, "failed": [r["id"]], "unchecked": [x["id"] for x in deducted[i + 1:]]}
            steps += st
        now = _step("now", "now", _PLAN_LABELS["now"], [gross_term("add")] + [sub(r, r["min"]) for r in deducted])
        if now is None or now["result"] != now_value:
            return {**fail, "failed": [r["id"] for r in deducted], "unchecked": []}  # 어느 지원금이 틀렸는지 모름 → 모두 실패로
        return {"steps": steps + [now], "now_ok": True, "after_ok": True, "failed": [], "unchecked": []}
    now = _step("now", "now", _PLAN_LABELS["now"], [gross_term("add")])
    if now is None or now["result"] != now_value:
        return fail
    base = steps + [now]  # 독립적으로 검증된 전체 비용·현재 납부액 단계 (새 리스트 — 아래 실패 결과와 공유하지 않음)

    def partial(failed, unchecked=()):
        """환급 계산 실패: 현재 납부액 단계만 보존 (지원금·부담금 단계는 하나도 남기지 않음)"""
        return {"steps": list(base), "now_ok": True, "after_ok": False,
                "failed": list(failed), "unchecked": list(unchecked)}

    extra = []
    for i, r in enumerate(refunds):
        st = _support_steps(r, by_sup[r["id"]], pays)
        if st is None:
            return partial([r["id"]], [x["id"] for x in refunds[i + 1:]])
        extra += st
    if burden["status"] == "confirmed":
        after = _step("after", "after", _PLAN_LABELS["after"], [gross_term("add")] + [sub(r, r["min"]) for r in refunds])
        if after is None or after["result"] != burden["value"]:
            return partial([r["id"] for r in refunds])
        extra.append(after)
    elif burden["status"] == "range":
        if len(refunds) != 1:
            return partial([r["id"] for r in refunds])
        r = refunds[0]
        lo = _step("after_min", "after", _PLAN_LABELS["after"] + "(최소)",
                   [gross_term("add"), sub(r, r["possible"]["max"])], conditional=True)
        hi = _step("after_max", "after", _PLAN_LABELS["after"] + "(최대)",
                   [gross_term("add"), sub(r, r["possible"]["min"])], conditional=True)
        if lo is None or hi is None or lo["result"] != burden["min"]["value"] or hi["result"] != burden["max"]["value"]:
            return partial([r["id"]])
        extra += [lo, hi]
    return {"steps": base + extra, "now_ok": True, "after_ok": True, "failed": [], "unchecked": []}


def _states_no_payment(text: str, rel: dict) -> bool:
    """받는 돈만 있는 서류에 '납부할 금액 없음'이 조건·금액·다른 부정 없이 직접 적혀 있는지
    (이런 말이 없으면 '납부 정보가 없음'일 뿐 납부액 0원으로 보지 않음)"""
    lines = [ln.strip() for ln in _body_lines(text, rel["sections"]) if _NO_PAYMENT.search(ln)]
    return bool(lines) and not any(_COND_MARK.search(ln) or _PAYOUT_COND.search(ln) or rules.MONEY_RE.search(ln)
                                   or _NEG_ANY.search(_NO_PAYMENT.sub(" ", ln)) for ln in lines)


def build_money_plan(text, today) -> dict:
    """5단위: 1~4단위 결과로 금액 계획·계산 과정·지원금 상세 정보를 만듭니다. (원문·저장 데이터·할 일은 바꾸지 않음)

    반환 {version, analyzed_on, source_hash, mode, primary, relation_status, pay_items, support_items,
          support_details, document_recipients, cost_table, support_totals, gross_cost, stated_candidates,
          now_pay, deducted_support, future_support, expected_burden, steps, mismatch, chart_allowed,
          checks, task_notice, actual_status, conditional_pay, stated_pay, later_support, notices}
      conditional_pay: 조건부 예상 납부액 (확정 금액 칸과 따로) / stated_pay: 원문 명시 납부액 기록 목록
      later_support  : 별도·다음 기간 지원금 (이번 단계는 구조만) / notices: 정해진 안내 코드 목록
      mode    : pay_only / pre_deducted / reimburse / support_only / unclear / none
      primary : amount / check_agency / no_payment / items_only (금액 정보가 없는 서류는 None)
      now_pay : {status(confirmed·check·none), value, amount, source, evidence, label, reason, blocks}
                source: items_sum / single_item / stated_total / calculated / stated / stated_only
      확정할 수 없는 금액은 value·amount가 None (0원을 넣지 않음). 실제 심사·지급 상태는 항상 unknown"""
    import hashlib
    if not isinstance(text, str):
        text = ""
    rel = analyze_relations(text, today)
    calc = item_supports(rel)
    basis = amount_basis(text, today, rel, calc)
    usable = usable_supports(calc)
    checks = _dedupe(list(basis["checks"]) + list(calc["checks"]))

    def note(key, field):
        rec = _check(_PLAN_MESSAGES[key][0], field, _PLAN_MESSAGES[key][1])
        if rec not in checks:
            checks.append(rec)

    # ① 처리 유형·지원 관계 상태
    mode, relation, why = _plan_mode(rel, calc, usable)
    if why:
        note(why, "mode")
    totals = calc["support_totals"]
    gross = basis["gross_cost"] if basis["gross_status"] == "confirmed" else None
    blocked_pays = bool(rel["supports"]) and bool(basis["unclear_pays"])  # 포함 관계 불명확 → 확정 금액 만들지 않음

    # ② 계산 (4단위 전체 비용 + usable_supports 결과만, 정수로 계산)
    computed, src, deducted, refunds = None, None, [], []
    if gross is not None and not blocked_pays:
        if mode == "pay_only":
            computed, src = gross["amount"], _GROSS_SOURCE[gross["source"]]
        elif mode == "pre_deducted":
            if totals["confirmed"] is not None and all(r["amount_type"] == "confirmed_basis" for r in usable):
                computed, src, deducted = gross["amount"] - totals["confirmed"], "calculated", usable
            else:
                note("deduct_conditional", "now_pay")  # 조건부·최대 한도는 확정 선차감에 쓰지 않음
        elif mode == "reimburse":
            computed, src, refunds = gross["amount"], _GROSS_SOURCE[gross["source"]], usable
    if computed is not None and computed < 0:
        computed, deducted, refunds = None, [], []
        note("negative", "now_pay")

    # ③ 예상 부담금 (납부 후 환급만 — 정수 결과로 음수·범위 순서·전체 비용 초과를 먼저 검사)
    burden = {"status": "none", "value": None, "amount": None, "min": None, "max": None, "if_met": None,
              "label": _PLAN_LABELS["after"]}
    if mode == "reimburse" and computed is not None:
        g = computed
        if totals["confirmed"] is not None:
            v = g - totals["confirmed"]
            if 0 <= v <= g:
                burden.update(status="confirmed", **_money(v))
            else:
                burden["status"] = "check"
                note("negative", "expected_burden")
        elif len(usable) == 1 and len(totals["conditional"]) == 1:
            c = totals["conditional"][0]
            lo, hi = g - c["possible"]["max"], g - c["possible"]["min"]      # 받을 수 있는 범위 기준
            m_lo, m_hi = g - c["if_met"]["max"], g - c["if_met"]["min"]      # 조건 충족 시 기준
            if 0 <= lo <= m_lo <= m_hi <= hi <= g:
                burden.update(status="range", min=_money(lo), max=_money(hi),
                              if_met={"min": _money(m_lo), "max": _money(m_hi)})
            else:
                burden["status"] = "check"
                note("negative", "expected_burden")
        else:
            burden["status"] = "check"
            note("burden_multi", "expected_burden")  # 3단위 합계 규칙: 조건부 여러 개는 합산하지 않음

    # ④ 원문 금액과 계산값의 충돌 (의미에 맞게: 지금 낼 금액 / 차감 후 납부액·본인 부담금 / 총 납부액)
    #    compared: 원문 금액 id → (비교 결과, 비교한 칸) — 원문 명시 납부액 기록(stated_pay)에 씀
    #    충돌 기록에는 그 원문 금액 기록의 id(stated_ids)를 함께 남김 (같은 금액이라는 이유로 연결하지 않음)
    mismatch, compared = [], {}

    def add_mm(m):
        if m and m not in mismatch:
            mismatch.append(m)

    def record(m, ids, target):
        """비교 결과 기록: 충돌이면 충돌 기록(원문 금액 id 포함) + 각 id는 mismatch, 같으면 match"""
        if m:
            m["stated_ids"] = list(ids)
            add_mm(m)
        for i in ids:
            compared[i] = ("mismatch" if m else "match", target)

    cands = basis["stated_candidates"]
    after_cands = [c for c in cands if c["kind"] == "relation" and _comparable(c)]
    burden_stated = basis["stated_burden"]
    burden_ids = [rid for rid, _ in _burden_rows(basis)]
    if computed is not None:
        if basis["stated_now"] is not None:
            record(_compare("now", basis["stated_now"], computed, "now_pay"), basis["stated_now"]["ids"], "now_pay")
        later = [(c, "relation", [c["id"]]) for c in after_cands]
        if burden_stated:
            later.append((burden_stated, "burden", burden_ids))
        if mode in ("pay_only", "pre_deducted"):
            for c, kind, ids in later:  # 지원 후 사용자가 내는 돈 = 현재 납부액
                record(_compare(kind, c, computed, "now_pay"), ids, "now_pay")
            allowed = {gross["amount"], computed}
        else:
            for c, kind, ids in later:  # 납부 후 환급: 지원 후 부담 = 예상 부담금
                if burden["status"] == "confirmed":
                    record(_compare(kind, c, burden["value"], "expected_burden"), ids, "expected_burden")
                elif burden["status"] == "range" and not (burden["min"]["value"] <= c["amount"] <= burden["max"]["value"]):
                    record({"kind": kind, "target": "expected_burden", "name": c.get("name"), "stated": c["amount"],
                            "stated_amount": _won(c["amount"]), "computed": None, "computed_amount": None, "diff": None,
                            "range": {"min": burden["min"]["value"], "max": burden["max"]["value"]},
                            "evidence": c["evidence"] if isinstance(c["evidence"], list) else [c["evidence"]]},
                           ids, "expected_burden")
                # 범위 안이면 충돌은 아니지만 하나의 값과 같은 것도 아님 → 비교하지 않음(not_compared)으로 둠
            allowed = {gross["amount"]}
        for c in cands:  # 지원금 전·후가 불분명한 총 납부액: 어느 계산값과도 같지 않으면 충돌
            if c["kind"] == "total" and "needs_compare" in c["reasons"] and _comparable(c):
                if c["amount"] not in allowed:
                    record({"kind": "total", "target": "now_pay", "name": c["name"], "stated": c["amount"],
                            "stated_amount": _won(c["amount"]), "computed": computed,
                            "computed_amount": _won(computed), "diff": c["amount"] - computed, "range": None,
                            "evidence": [c["evidence"]], "allowed": sorted(allowed)}, [c["id"]], "now_pay")
                elif c["amount"] == computed:
                    compared[c["id"]] = ("match", "now_pay")
                else:
                    compared[c["id"]] = ("match_gross", "gross_cost")  # 차감 전 전체 비용과 같음

    # ④-2 조건부 예상 납부액 후보 (계산값으로 확정하지 못한 선차감 서류만) — 원문 금액과 비교해 충돌하면 버림
    #      원문 금액 = 예상 금액 → match / 지금 낼 금액·총 납부액 = 차감 전 전체 비용 → match_gross
    #      그 밖에는 충돌 기록 (reference: conditional — 예상 금액은 확정 금액이 아니므로 계산값 칸은 모두 None)
    #      충돌이 하나라도 있으면: 예상 금액을 버리고, 예상 금액과 '일치'로 적었던 결과도 비교하지 않음으로 되돌림
    #        (충돌 기록·stated_ids·원문 금액·근거와 전체 비용 비교 결과(match_gross)는 그대로 유지)
    #        지원금 반영 여부 확인 안내(check_applied)는 남김 — 원문 금액이 지원금 반영 전·후 어느 쪽인지 모름
    cond, cond_conflict = None, False
    if computed is None:
        cond = _conditional_candidate(text, rel, basis, mode, gross, usable, blocked_pays)
    if cond is not None:
        for c in cands:
            if c["kind"] not in _STATED_KINDS or not _comparable(c):
                continue
            if c["amount"] == cond["value"]:
                compared[c["id"]] = ("match", "conditional_pay")
            elif c["kind"] in ("now", "total") and c["amount"] == gross["amount"]:
                compared[c["id"]] = ("match_gross", "gross_cost")
            else:
                record({"kind": c["kind"], "target": "now_pay", "name": c.get("name"), "stated": c["amount"],
                        "stated_amount": _won(c["amount"]), "computed": None, "computed_amount": None,
                        "diff": None, "range": None, "evidence": [c["evidence"]], "reference": "conditional"},
                       [c["id"]], "conditional_pay")
                cond_conflict = True
        if cond_conflict:
            cond = None  # 원문 금액과 다르면 예상 금액을 표시하지 않음 (예상 금액은 어디에도 저장하지 않음)
            for i, (cmp, tgt) in list(compared.items()):
                if cmp == "match" and tgt == "conditional_pay":
                    compared[i] = ("not_compared", None)  # 버린 예상 금액과의 일치 결과는 남기지 않음
    # 지원금 반영 여부 확인: 차감 예정 + '차감 후 납부액' 기록 / 예상 금액이 원문 금액과 충돌해 버려진 경우
    applied_unclear = cond_conflict or (cond is not None and cond["basis"] == "planned"
                                        and any(c["kind"] == "relation" for c in cands))
    now_mm = any(m["target"] == "now_pay" for m in mismatch)
    if mismatch:
        note("mismatch", "mismatch")
    if burden["status"] != "none" and (now_mm or any(m["target"] == "expected_burden" for m in mismatch)):
        _clear(burden)

    # ⑤ 지금 납부해야 하는 금액 — 모든 확정 경로에 같은 최종 차단 사유 적용
    now = {"status": "none", "value": None, "amount": None, "source": None, "evidence": [],
           "label": _PLAN_LABELS["now"], "reason": None, "blocks": []}
    has_pay = bool(rel["pays"]) or bool(rel["stated"]) or bool(rel["unresolved"])  # 성격 불명 금액도 'check'
    hard = _final_blocks(text, rel, basis, "calculated" if computed is not None else "stated")
    if computed is not None and not now_mm and not hard:
        ev = [it["evidence"] for it in gross["items"]] or list(gross.get("evidence") or [])
        ev += [e for r in deducted for e in r["evidence"]]
        now.update(status="confirmed", source=src, evidence=_uniq(ev), **_money(computed))
    elif computed is None and basis["now_pay"] is not None and not mismatch and not hard:
        b = basis["now_pay"]  # 4단위 stated(지원금 없는 원문 납부액) / stated_only(A안)
        now.update(status="confirmed", source=b["source"], evidence=list(b["evidence"]), **_money(b["amount"]))
    elif has_pay:
        now.update(status="check", blocks=hard)
        now["reason"] = ("mismatch" if now_mm else "blocked" if hard else "pay_inclusion_unclear" if blocked_pays
                         else "relation_unclear" if mode == "unclear"
                         else f"gross_{basis['gross_status']}" if gross is None else "support_conditional")
        note("now_unconfirmed", "now_pay")

    steps, failed, unchecked = [], set(), set()

    def drop_now(reason: str) -> None:
        """현재 납부액 최종 검증 실패 → 이에 의존하는 지원금 계산값·예상 부담금·계산 과정도 함께 확정하지 않음"""
        nonlocal steps, deducted, refunds
        now.update(status="check", value=None, amount=None, source=None, reason=reason)
        steps, deducted, refunds = [], [], []
        if burden["status"] != "none":
            _clear(burden)
        note("amount_invalid", "now_pay")

    calc_path = lambda: now["status"] == "confirmed" and now["source"] not in ("stated", "stated_only")  # noqa: E731
    if not calc_path() and burden["status"] != "none":
        _clear(burden)  # 계산값으로 확정한 현재 납부액이 없으면 예상 부담금도 만들지 않음 (A안 포함)

    # ⑤-2 계산 과정 — 필수 단계 생성·재검증에 실패하면 그 단계에 의존하는 금액을 확정하지 않음
    if calc_path() and not mismatch:
        sp = _plan_steps(mode, gross, now["value"], deducted, refunds, burden, rel)
        steps, failed, unchecked = sp["steps"], set(sp["failed"]), set(sp["unchecked"])
        if not sp["now_ok"]:
            drop_now("steps_unverified")
        elif not sp["after_ok"]:
            if burden["status"] != "none":
                _clear(burden)  # 실패한 환급금에 의존하는 예상 부담금
            note("amount_invalid", "future_support")
    not_verified = failed | unchecked  # 재검증 실패 + 재검증하지 못한 지원금 (검증 완료로 보지 않음)
    # 상태와 금액이 맞는지 마지막 확인 (confirmed·range인데 금액이 없거나 범위 순서가 틀린 결과를 내보내지 않음)
    if not _guard_status(now):
        drop_now("amount_invalid")
    if not _guard_status(burden):
        _clear(burden)
        note("amount_invalid", "expected_burden")
    if burden["status"] not in ("confirmed", "range"):
        steps = [s for s in steps if s["kind"] != "after"]
    if not calc_path():
        steps = []

    # ⑥ 차감·환급 지원금 — 최종 현재 납부액이 계산 경로로 확정된 경우에만 금액을 실음 (실제 지급 보장 아님)
    ded = {"status": "none", **_money(None), "items": [], "label": _PLAN_LABELS["deducted"]}
    fut = {"status": "none", **_money(None), "items": [], "label": _PLAN_LABELS["refund"]}
    if mode == "pre_deducted":
        if calc_path() and deducted and not not_verified:
            ded.update(status="confirmed", items=[_support_ref(r) for r in deducted], **_money(totals["confirmed"]))
        else:
            ded["status"] = "check"
    elif mode == "reimburse":
        if calc_path() and refunds and not mismatch:
            fut["items"] = [_support_ref(r) for r in refunds if r["id"] not in not_verified]
            if not_verified:
                fut["status"] = "check"
            elif totals["confirmed"] is not None:
                fut.update(status="confirmed", **_money(totals["confirmed"]))
            else:
                fut["status"] = "range" if len(refunds) == 1 else "check"
        else:
            fut["status"] = "check"
    elif rel["supports"]:
        fut.update(status="check", label=_PLAN_LABELS["agency"])  # 관계 미검증·받는 돈만: 금액 없이 안내 (상세는 support_details)
    for field, obj in (("deducted_support", ded), ("future_support", fut)):
        if not _guard_status(obj):
            _clear(obj)
            obj["items"] = []
            note("amount_invalid", field)
    if mode == "pre_deducted" and calc_path() and ded["status"] != "confirmed":
        drop_now("support_unverified")  # 차감 지원금이 확정되지 않으면 그 계산에 의존하는 현재 납부액도 확정하지 않음
        _clear(ded)
        ded["items"] = []

    # ⑦ 그래프 (지원 관계·현재 납부액·예상 부담금·계산 근거가 모두 검증된 경우만)
    chart = (mode in ("pre_deducted", "reimburse") and relation == "verified" and calc_path() and not mismatch
             and not not_verified and totals["confirmed"] is not None and bool(steps)
             and (ded["status"] == "confirmed" if mode == "pre_deducted"
                  else fut["status"] == "confirmed" and burden["status"] == "confirmed"))

    # ⑧ 주요 표시 유형 (최종 현재 납부액 기준)
    if now["status"] == "confirmed":
        primary = "amount"
    elif mode == "support_only" and _states_no_payment(text, rel):
        primary = "no_payment"
    elif mode == "pay_only" and rel["pays"] and not mismatch and not now["blocks"]:
        primary = "items_only"
    elif mode == "none":
        primary = None
    else:
        primary = "check_agency"

    # ⑨ 할 일 안내 (최종 현재 납부액 기준 — 할 일 제목·기한·완료 여부·저장 데이터는 바꾸지 않음)
    task_notice = None
    if rel["pays"]:
        task_amounts = [{"pay": p["id"], "name": p["name"], **_money(p["amount"])} for p in rel["pays"]]
        items_total = (sum(p["amount"] for p in rel["pays"]) if all(_is_won(p["amount"]) for p in rel["pays"])
                       else None)
        if now["status"] == "confirmed" and now["value"] != items_total:
            task_notice = {"type": "amount_differs", "now_pay": _money(now["value"]), "task_amounts": task_amounts,
                           "text": "할 일에는 원문 항목 금액이 표시돼요. 지금 납부해야 하는 금액은 금액 분석을 확인해 주세요.",
                           "changes_tasks": False}
        elif now["status"] == "check" and (rel["supports"] or mismatch or now["blocks"]):
            task_notice = {"type": "amount_unconfirmed", "now_pay": _money(None), "task_amounts": task_amounts,
                           "text": "할 일에는 원문 항목 금액이 표시돼요. 실제로 낼 금액은 기관에 확인해 주세요.",
                           "changes_tasks": False}

    # ⑩ 표 정보 (plan_ready가 False이거나 재검증되지 않은 지원금이면 항목별 지원 계산값을 싣지 않음)
    roles, role_basis = basis["pay_roles"], basis["pay_role_basis"]
    pay_items = [{"id": p["id"], "name": p["name"], **_money(p["amount"]), "amount_text": p["amount_text"],
                  "role": roles.get(p["id"]), "role_basis": list(role_basis.get(p["id"], [])),
                  "conditions": list(p["conditions"]), "per_person": p["per_person"], "period": p["period"],
                  "dates": list(p["dates"]), "evidence": p["evidence"], "line_ref": p["line_ref"]} for p in rel["pays"]]
    shown = calc["plan_ready"] is True
    cost_table = []
    for row in calc["costs"]:
        hit = bool(set(row["supports"]) & not_verified)
        sup = None
        if shown and row["status"] == "supported" and not hit:
            sup = {"amount_type": row["amount_type"], "min": _money(row["min"]), "max": _money(row["max"]),
                   "possible": {"min": _money(row["possible"]["min"]), "max": _money(row["possible"]["max"])}}
        cost_table.append({"cost": row["cost"], "name": row["name"], "cost_amount": _money(row["amount"]),
                           "role": roles.get(row["cost"]), "supports": list(row["supports"]),
                           "excluded_by": list(row["excluded_by"]), "support": sup,
                           "support_status": ("unverified" if hit else row["status"]
                                              if shown or row["status"] in ("excluded", "not_mentioned")
                                              else "unverified"),
                           "evidence": row["evidence"], "line_ref": row["line_ref"]})
    support_totals = {"confirmed": totals["confirmed"], "max_possible": totals["max_possible"],
                      "conditional": [{"support": c["support"], "if_met": dict(c["if_met"]),
                                       "possible": dict(c["possible"])} for c in totals["conditional"]]}
    if not_verified:  # 재검증되지 않은 지원금이 들어간 합계는 쓰지 않음 (3단위 형식은 유지)
        support_totals.update(confirmed=None, max_possible=None)
        support_totals["conditional"] = [c for c in support_totals["conditional"] if c["support"] not in not_verified]
    details = support_details(rel, calc, failed, unchecked)
    gross_out = {"status": "confirmed" if gross else "check" if rel["pays"] or basis["gross_status"] != "none" else "none",
                 **_money(gross["amount"] if gross else None),
                 "source": _GROSS_SOURCE.get(gross["source"]) if gross else None,
                 "items": [dict(it) for it in gross["items"]] if gross else [],
                 "evidence": list(gross.get("evidence") or []) if gross else [],
                 "reason": basis["gross_reason"], "masked_lines": list(basis["masked_lines"]),
                 "label": _PLAN_LABELS["gross"]}

    # ⑪ 신규 칸 — 확정 금액 칸과 섞지 않음
    #    조건부 예상 납부액: 확정 납부액·확정 차감·계산 과정·그래프가 하나도 없고,
    #                        계산에 쓴 지원금이 상세 정보의 계산 가능 지원금 전부와 같을 때만
    conditional = _no_conditional()
    if (cond is not None and now["status"] != "confirmed" and ded["status"] != "confirmed" and not steps
            and not chart and set(cond["supports"]) == {d["id"] for d in details if d["amount"] is not None}):
        conditional = {"status": "conditional", "kind": "now", "basis": cond["basis"], **_money(cond["value"]),
                       "supports": list(cond["supports"]), "terms": [dict(t) for t in cond["terms"]],
                       "conditions": [dict(c) for c in cond["conditions"]], "evidence": list(cond["evidence"]),
                       "label": _PLAN_LABELS["conditional"]}
    # 원문 금액의 '일치'는 비교한 칸의 값이 최종까지 남은 경우에만 (나중에 확정이 취소되면 비교하지 않음으로)
    verified_ref = {"now_pay": calc_path(), "expected_burden": burden["status"] == "confirmed",
                    "conditional_pay": conditional["status"] == "conditional",
                    "gross_cost": mode == "pre_deducted" and gross_out["status"] == "confirmed"}
    for i, (cmp, tgt) in list(compared.items()):
        if cmp in ("match", "match_gross") and not verified_ref.get(tgt):
            compared[i] = ("not_compared", None)
    stated_pay = _stated_pay(rel, basis, compared)
    notices = _notices(rel, relation, applied_unclear, now["status"] == "confirmed")

    return {
        "version": VERSION,
        "analyzed_on": today.isoformat() if hasattr(today, "isoformat") else None,
        "source_hash": hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest(),
        "mode": mode, "primary": primary, "relation_status": relation,
        "pay_items": pay_items,
        "support_items": [_support_item(d) for d in details],
        "support_details": details,
        "document_recipients": document_recipients(rel, calc),
        "cost_table": cost_table,
        "support_totals": support_totals,
        "gross_cost": gross_out,
        "stated_candidates": [dict(c, reasons=list(c["reasons"])) for c in basis["stated_candidates"]],
        "now_pay": now,
        "deducted_support": ded,
        "future_support": fut,
        "expected_burden": burden,
        "steps": steps,
        "mismatch": mismatch,
        "chart_allowed": chart,
        "checks": checks,
        "task_notice": task_notice,
        "actual_status": "unknown",
        "conditional_pay": conditional,
        "stated_pay": stated_pay,
        "later_support": _no_later_support(),  # 이번 단계는 구조만 (값 생성은 2단위 보완 후 별도 승인)
        "notices": notices,
    }


# ==========================================
# 8. (6단위) 금액 계획 형식 검증 · 원문 재검증
# ==========================================
# - money_plan_shape_errors(plan): 구조·자료형·내부 일관성만 검사 (통과해도 '원문 검증 완료'가 아님)
# - verify_money_plan(analysis, text, analyzed_on): 실제 원문과 신뢰할 수 있는 분석 기준일로 build_money_plan()을
#   다시 실행해 저장 결과와 자료형까지 엄격하게 비교 (저장된 계산값을 믿고 그 값으로 다시 계산하지 않음)
# - safe_money_plan(...): 원문 재검증까지 통과한 금액 계획만 돌려줌 (아니면 None)
# - 검증 결과·로그에는 코드와 '알려진 칸 이름'·번호만 남기고 원문·금액·이름·개인정보는 남기지 않음
# - 기존 payment_total·safe_payment_total은 이 검증과 관계없이 기존 기준 그대로 (서로 섞지 않음)

_PLAN_KEYS = ("version", "analyzed_on", "source_hash", "mode", "primary", "relation_status", "pay_items",
              "support_items", "support_details", "document_recipients", "cost_table", "support_totals",
              "gross_cost", "stated_candidates", "now_pay", "deducted_support", "future_support",
              "expected_burden", "steps", "mismatch", "chart_allowed", "checks", "task_notice", "actual_status",
              "conditional_pay", "stated_pay", "later_support", "notices")
_PLAN_LISTS = ("pay_items", "support_items", "support_details", "document_recipients", "cost_table",
               "stated_candidates", "steps", "mismatch", "checks", "stated_pay")
_PLAN_DICTS = ("support_totals", "gross_cost", "now_pay", "deducted_support", "future_support", "expected_burden",
               "conditional_pay", "later_support")
_PLAN_MODES = {"pay_only", "pre_deducted", "reimburse", "support_only", "unclear", "none"}
_PLAN_PRIMARY = {"amount", "check_agency", "no_payment", "items_only"}
_PLAN_RELATIONS = {"verified", "partial", "unverified", "not_needed"}
_BASIC_STATUS = {"confirmed", "check", "none"}            # 현재 납부액·전체 비용·차감 지원금
_RANGE_STATUS = {"confirmed", "range", "check", "none"}   # 환급금·예상 부담금
_NOW_SOURCES = {"items_sum", "single_item", "stated_total", "calculated", "stated", "stated_only"}
_GROSS_SOURCES = {"items_sum", "single_item", "stated_total"}
_STEP_KINDS = {"gross", "support", "now", "after"}
_MISMATCH_KINDS = {"now", "relation", "burden", "total"}
_ITEM_ROLES = {"target", "excluded", "not_mentioned"}
_UNVERIFIED_STEPS = {"steps_unverified", "steps_unchecked"}
_SHA256 = re.compile(r"[0-9a-f]{64}")
# (숫자 칸, 표시 문자열 칸, None 불가 여부) — 숫자와 표시 문자열이 항상 함께 맞아야 하는 칸
_MONEY_PAIRS = (("value", "amount", False), ("result", "amount", True),
                ("stated", "stated_amount", True), ("computed", "computed_amount", False))
# 계산 단계에서 빼는 지원금 금액이 지원금의 어느 값인지 (5단위 _plan_steps와 같은 기준)
_SUB_TERM = {"now": ("if_met", "min"), "after": ("if_met", "min"),
             "after_min": ("possible", "max"), "after_max": ("possible", "min")}


# ----- 중첩 형식 정의에 쓰는 자료형 검사 (bool은 정수·금액으로 인정하지 않음) -----
def _t_str(x) -> bool:
    return type(x) is str


def _t_str_n(x) -> bool:
    return x is None or type(x) is str


def _t_won_n(x) -> bool:
    return x is None or _is_won(x)


def _t_int_n(x) -> bool:
    return x is None or _is_int(x)


def _t_bool(x) -> bool:
    return type(x) is bool


def _t_list(x) -> bool:
    return isinstance(x, list)


def _t_dict(x) -> bool:
    return isinstance(x, dict)


def _t_line_ref(x) -> bool:
    """원문 위치: None 또는 [항목 번호, 줄 번호] (0 이상 정수 2개)"""
    return x is None or (isinstance(x, list) and len(x) == 2 and all(_is_won(v) for v in x))


# 중첩 형식: dict = 필수 칸 / [형식] = 모든 원소가 그 형식 / (None, 형식) = None 또는 그 형식 / 함수 = 값 검사
_S_MONEY = {"value": _t_won_n, "amount": _t_str_n}       # 금액 쌍 (확정 전이면 둘 다 None)
_S_MONEY_REQ = {"value": _is_won, "amount": _t_str}      # 값이 반드시 있는 금액 쌍
_S_MONEY_RANGE = {"min": _S_MONEY_REQ, "max": _S_MONEY_REQ}
_S_INT_RANGE = {"min": _is_won, "max": _is_won}
_S_SUPPORT_REF = {"support": _t_str, "method": _t_str_n, "amount_type": _t_str, "if_met": _S_MONEY_RANGE,
                  "possible": _S_MONEY_RANGE, "actual_status": _t_str}
_S_ROW_SUPPORT = {"amount_type": _t_str, "min": _S_MONEY_REQ, "max": _S_MONEY_REQ, "possible": _S_MONEY_RANGE}
_PLAN_SCHEMA = {
    "pay_items": [{"id": _t_str, **_S_MONEY}],
    "support_items": [_t_dict],
    "support_details": [{
        "id": _t_str, "amount": (None, _S_SUPPORT_REF), "amount_status": _t_str, "relation_status": _t_str,
        "calc": {"status": _t_str, "usable": _t_bool, "scope": _t_str_n},
        "items": [{"cost": _t_str, "role": _t_str, "support_status": _t_str, "cost_amount": _S_MONEY,
                   "support": (None, _S_ROW_SUPPORT)}],
        "name": {"value": _t_str_n}, "provider": {"value": _t_str_n}, "conditions": _t_dict,
        "stated_amount": {**_S_MONEY, "kind": _t_str_n}, "rate": {"status": _t_str},
        "limit": {"amount_cap": _S_MONEY, "cost_limit": _t_list},
        "payout": {"method": {"value": _t_str_n}, "schedule_status": _t_str_n}, "actual_status": _t_str}],
    "document_recipients": [_t_dict],
    "cost_table": [{"cost": _t_str, "cost_amount": _S_MONEY, "supports": [_t_str],
                    "support": (None, _S_ROW_SUPPORT), "support_status": _t_str}],
    "support_totals": {"confirmed": _t_won_n, "max_possible": _t_won_n,
                       "conditional": [{"support": _t_str, "if_met": _S_INT_RANGE, "possible": _S_INT_RANGE}]},
    "gross_cost": {"status": _t_str, **_S_MONEY, "source": _t_str_n,
                   "items": [{"pay": _t_str, "amount": _is_won}], "evidence": _t_list},
    "stated_candidates": [_t_dict],
    "now_pay": {"status": _t_str, **_S_MONEY, "source": _t_str_n, "evidence": [_t_str], "blocks": [_t_str]},
    "deducted_support": {"status": _t_str, **_S_MONEY, "items": [_S_SUPPORT_REF]},
    "future_support": {"status": _t_str, **_S_MONEY, "items": [_S_SUPPORT_REF]},
    "expected_burden": {"status": _t_str, **_S_MONEY, "min": (None, _S_MONEY_REQ), "max": (None, _S_MONEY_REQ),
                        "if_met": (None, _S_MONEY_RANGE)},
    "steps": [{"id": _t_str, "kind": _t_str, "label": _t_str, "result": _is_won, "amount": _t_str,
               "text": _t_str, "conditional": _t_bool, "evidence": _t_list,
               "terms": [{"ref": _t_str, "label": _t_str_n, "op": _t_str, "value": _is_won, "amount": _t_str,
                          "evidence": _t_str_n}]}],
    "mismatch": [{"kind": _t_str, "target": _t_str, "stated": _is_won, "stated_amount": _t_str,
                  "computed": _t_won_n, "computed_amount": _t_str_n, "diff": _t_int_n,
                  "range": (None, _S_INT_RANGE), "stated_ids": [_t_str]}],
    "checks": [{"type": _t_str, "field": _t_str, "text": _t_str}],
    "task_notice": (None, {"type": _t_str, "now_pay": _S_MONEY, "changes_tasks": _t_bool,
                           "task_amounts": [{"pay": _t_str, **_S_MONEY}]}),
    # 신규 칸 (수정 1단계)
    "conditional_pay": {"status": _t_str, "kind": _t_str_n, "basis": _t_str_n, **_S_MONEY, "supports": [_t_str],
                        "terms": [{"ref": _t_str, "label": _t_str_n, "op": _t_str, "value": _is_won,
                                   "amount": _t_str}],
                        "conditions": [{"text": _t_str, "evidence": _t_str_n}], "evidence": [_t_str],
                        "label": _t_str},
    "stated_pay": [{"id": _t_str, "kind": _t_str, "name": _t_str_n, "value": _is_won, "amount": _t_str,
                    "evidence": [_t_str], "line_ref": _t_line_ref, "compare": _t_str, "target": _t_str_n}],
    "later_support": {"status": _t_str, "total": (None, _S_MONEY_REQ),
                      "total_basis": (None, {"type": _t_str, "evidence": [_t_str], "combinable": [_t_str],
                                             "supports": [_t_str]}), "period": _t_str_n,
                      "items": [{"support": _t_str, "name": _t_str_n, **_S_MONEY, "rate": _t_str_n,
                                 "period": _t_str_n, "evidence": [_t_str]}],
                      "evidence": [_t_str], "label": _t_str},
}


def _schema_keys(spec) -> set:
    """형식 정의에 나오는 칸 이름 (오류 경로에 써도 되는 이름 목록을 만들 때만 사용)"""
    if isinstance(spec, dict):
        return set(spec) | {k for v in spec.values() for k in _schema_keys(v)}
    if isinstance(spec, (list, tuple)):
        return {k for v in spec if v is not None for k in _schema_keys(v)}
    return set()


# 오류 경로에 그대로 써도 되는 칸 이름: 코드가 정한 데이터 필드 이름만 (그 밖의 키는 저장값일 수 있어 '?'로)
_EXTRA_KEYS = {"label", "text", "evidence", "line_ref", "where", "section", "line_index", "reason", "reasons",
               "name", "role", "role_basis", "conditions", "per_person", "period", "dates", "amount_text",
               "due_date", "masked_lines", "excluded_by", "merged_from", "recipients", "rate", "numerator",
               "denominator", "basis", "scope", "cost_limited", "cost_evidence", "rate_cap", "cost_limit",
               "payout_condition", "pre_deduct", "reimburse", "direct", "means", "periods", "relative",
               "schedule_notes", "needs_check", "eligibility", "payout", "optional", "duplicate", "other",
               "allowed", "conditional", "excluded", "targets", "provider", "kind", "range", "calc", "reference"}
_KNOWN_KEYS = frozenset(_PLAN_KEYS) | frozenset(_schema_keys(_PLAN_SCHEMA)) | frozenset(_EXTRA_KEYS)


def _schema_errors(obj, spec, path: str, errs: list) -> None:
    """중첩 칸의 필수 항목·자료형 검사 (오류 경로에는 형식 정의의 칸 이름만 씀)"""
    if callable(spec):
        if not spec(obj):
            errs.append(f"type:{path}")
    elif isinstance(spec, tuple):  # (None, 형식): None이 아니면 그 형식
        if obj is not None:
            _schema_errors(obj, spec[1], path, errs)
    elif isinstance(spec, list):
        if not isinstance(obj, list):
            errs.append(f"type:{path}")
        else:
            for i, x in enumerate(obj):
                _schema_errors(x, spec[0], f"{path}[{i}]", errs)
    elif not isinstance(obj, dict):
        errs.append(f"type:{path}")
    else:
        for k, sub in spec.items():
            if k not in obj:
                errs.append(f"missing:{path}.{k}")
            else:
                _schema_errors(obj[k], sub, f"{path}.{k}", errs)


def _one_of(x, choices) -> bool:
    """문자열 값이 정해진 목록 안에 있는지 (리스트·dict 같은 값이 와도 오류 없이 False)"""
    return type(x) is str and x in choices


def _iso_day(s) -> bool:
    """'YYYY-MM-DD' 형식의 실제 날짜인지 (다른 표기·시각 포함은 불가)"""
    from datetime import date
    if type(s) is not str:
        return False
    try:
        return date.fromisoformat(s).isoformat() == s
    except ValueError:
        return False


def _num(x):
    """금액 쌍({value, amount})이면 그 값, 금액이면 그대로, 그 밖에는 None (음수·bool은 금액이 아님)"""
    if isinstance(x, dict):
        x = x.get("value")
    return x if _is_won(x) else None


def _safe_path(path: str, key) -> str:
    """오류 경로 한 칸 — 알려진 데이터 필드 이름만 그대로, 나머지는 '?' (키에 들어온 개인정보를 기록하지 않음)"""
    return f"{path}.{key if type(key) is str and key in _KNOWN_KEYS else '?'}"


def _range_part(x) -> tuple:
    """최소·최대 한 칸 → (정상 여부, 값)
    None = 범위가 없는 칸(예: 범위가 아닌 예상 부담금)이라 허용
    그 밖에는 0 이상 정수 또는 값이 있는 완전한 금액 쌍만 허용
    (값이 None인 금액 쌍, value나 amount가 빠진 쌍, 음수, bool은 잘못된 범위 구조)"""
    if x is None:
        return True, None
    if isinstance(x, dict):
        ok = "value" in x and "amount" in x and _is_won(x["value"])
        return ok, (x["value"] if ok else None)
    return (True, x) if _is_won(x) else (False, None)


def _shape_walk(obj, path: str, errs: list) -> None:
    """모든 칸 공통 규칙 — 실수(소수)·NaN 없음 / 키는 문자열 / actual_status는 항상 unknown
    / 금액 숫자와 표시 문자열 일치 (0 이상 정수만, True/False·음수·소수 불가)
    / 최소·최대: 둘 다 있어야 함, 각각 None·0 이상 정수·값이 있는 완전한 금액 쌍, 한쪽만 None이면 오류, 최소 ≤ 최대
      (금액 쌍은 아래 재귀에서 값·표시 문자열까지 다시 검사)"""
    if isinstance(obj, float):
        errs.append(f"float:{path}")
    elif isinstance(obj, list):
        for i, x in enumerate(obj):
            _shape_walk(x, f"{path}[{i}]", errs)
    elif isinstance(obj, dict):
        if not all(type(k) is str for k in obj):
            errs.append(f"key:{path}")
            return
        if "actual_status" in obj and obj["actual_status"] != "unknown":
            errs.append(f"actual_status:{path}")  # 실제 심사·지급 상태를 만들지 않음
        for num, shown, required in _MONEY_PAIRS:
            if num in obj and shown in obj:
                v, a = obj[num], obj[shown]
                if not ((v is None and a is None and not required) or (_is_won(v) and a == _won(v))):
                    errs.append(f"money:{_safe_path(path, num)}")
        if "min" in obj or "max" in obj:
            if "min" not in obj or "max" not in obj:
                errs.append(f"range:{path}")  # 한쪽만 있는 범위
            else:
                (ok_lo, lo), (ok_hi, hi) = _range_part(obj["min"]), _range_part(obj["max"])
                if not (ok_lo and ok_hi) or (lo is None) != (hi is None) or (lo is not None and lo > hi):
                    errs.append(f"range:{path}")  # 불완전한 쌍·한쪽만 None·최소 > 최대
        for k, x in obj.items():
            _shape_walk(x, _safe_path(path, k), errs)


def _step_owner(step_id, details: list, pay_ids: list) -> tuple:
    """지원금 계산 단계 ID → (그 지원금의 상세 정보, 항목별 비용 ID 또는 None). 정확히 일치할 때만 (없으면 (None, None))
    5단위 ID 형식: 전체 'support:<지원금>' / 항목별 'support:<지원금>:<비용>'"""
    for d in details:
        if step_id == f"support:{d['id']}":
            return d, None
        for c in pay_ids:
            if step_id == f"support:{d['id']}:{c}":
                return d, c
    return None, None


def _support_step_ok(s: dict, d: dict, cost) -> bool:
    """지원금 계산 단계 하나가 그 지원금의 상세 정보(검증된 정보)와 기존 계산·설명 기준에 맞는지
    (계산 단계 안의 값끼리만 맞는 것으로는 통과시키지 않음)
    ① 계산 방식 = 상세 정보: 계산 가능 지원금, 같은 방식, 정액·한도 금액 = 원문 금액, 비율 = 검증된 비율,
       실제 비용 제한 근거 유무 같음
    ② 계산 범위: 항목별(itemized)은 대상 비용 하나씩, 그 항목 지원 금액과 같음
                 / 전체(total_only)는 대상 비용 전체에 한 번, 지원금 계산값과 같음 (항목별로 나누지 않음)
    ③ 금액: 정액·전액·한도는 _apply_to_cost (한도가 비용보다 크면 실제 비용 제한 근거가 있을 때만 (0, 비용)),
            비율은 _rate_amount (정률 (x, x), 최대 비율 (0, x)) — 3단위와 같은 계산
    ④ 결과 = 최대값, 범위 칸은 최소 ≠ 최대일 때만, 이름·조건부 여부 = 상세 정보,
       설명 문장 = _support_step_text (5단위 생성과 같은 함수)"""
    amt, sc, terms = d["amount"], s["calc"], s["terms"]
    if amt is None or d["calc"]["scope"] != sc["scope"]:
        return False
    # ① 계산 방식
    stated, rate, dr = d["stated_amount"], sc["rate"], d["rate"]
    if sc["scope"] in ("fixed", "cap"):
        if stated["kind"] != sc["scope"] or stated["value"] != sc["value"] or rate is not None:
            return False
    elif sc["scope"] == "rate":
        if (sc["value"] is not None or rate is None or dr["status"] != "verified"
                or any(dr[k] != rate[k] for k in ("text", "numerator", "denominator", "kind", "basis"))):
            return False
    elif sc["scope"] != "full" or sc["value"] is not None or rate is not None:
        return False
    if sc["cost_limited"] is not bool(d["limit"]["cost_limit"]):
        return False
    # ② 계산 범위
    refs = [t["ref"] for t in terms]
    targets = [it for it in d["items"] if it["role"] == "target"]
    if d["calc"]["status"] == "itemized" and cost is not None:
        it = next((x for x in targets if x["cost"] == cost), None)
        if it is None or it["support"] is None or refs != [cost]:
            return False
        want = (it["support"]["min"]["value"], it["support"]["max"]["value"])
    elif d["calc"]["status"] == "total_only" and cost is None:
        if len(set(refs)) != len(refs) or sorted(refs) != sorted(x["cost"] for x in targets):
            return False
        want = (amt["if_met"]["min"]["value"], amt["if_met"]["max"]["value"])
    else:
        return False
    # ③ 금액
    total = sum(t["value"] for t in terms)
    if sc["scope"] == "rate":
        x = _rate_amount(total, rate)  # 원 단위로 떨어지지 않으면 None (반올림하지 않음)
        expect = (None if x is None or rate["kind"] not in ("fixed", "cap")
                  else (x, x) if rate["kind"] == "fixed" else (0, x))
    else:
        rng, why = _apply_to_cost(sc, total)
        expect = None if why else tuple(rng)
    if expect is None or expect != want:
        return False
    # ④ 결과·범위·이름·조건부 여부·설명 문장
    lo, hi = expect
    return (s["result"] == hi and s["range"] == (None if lo == hi else {"min": lo, "max": hi})
            and s["conditional"] is (amt["amount_type"] != "confirmed_basis")
            and s["label"] == (d["name"]["value"] or "지원금")
            and s["text"] == _support_step_text(terms, sc, s["label"], lo, hi))


def _steps_cover(d, costs: list) -> bool:
    """검증된 지원금의 계산 단계가 계산 범위대로 빠짐없이 있는지
    항목별: 대상 비용마다 하나씩 / 전체: 대상 비용 전체에 한 번"""
    if d is None or d["amount"] is None:
        return False
    if d["calc"]["status"] == "itemized":
        return sorted(costs) == sorted(it["cost"] for it in d["items"] if it["role"] == "target")
    return costs == [None]


def _notices_ok(x) -> bool:
    """안내 코드 목록: 문자열 목록이고, 정해진 코드만 정해진 순서로 한 번씩"""
    return isinstance(x, list) and all(type(c) is str for c in x) and x == [c for c in _NOTICE_ORDER if c in x]


def money_plan_shape_errors(plan) -> list:
    """저장된 금액 계획의 형식·내부 일관성 오류 코드 목록 ('종류:칸 경로' — 원문·금액·이름은 넣지 않음)
    빈 목록 = 형식이 정상이라는 뜻일 뿐 원문 검증 통과가 아님 (원문 검증은 verify_money_plan)"""
    if not isinstance(plan, dict):
        return ["type:plan"]
    errs = [f"missing:{k}" for k in _PLAN_KEYS if k not in plan]
    if any(k not in _PLAN_KEYS for k in plan):
        errs.append("extra_keys")  # 알 수 없는 칸 (키 이름은 기록하지 않음)
    if errs:
        return errs
    p = plan
    top = (("version", _is_int(p["version"]) and p["version"] >= 1),
           ("analyzed_on", _iso_day(p["analyzed_on"])),
           ("source_hash", type(p["source_hash"]) is str and bool(_SHA256.fullmatch(p["source_hash"]))),
           ("mode", _one_of(p["mode"], _PLAN_MODES)),
           ("primary", p["primary"] is None or _one_of(p["primary"], _PLAN_PRIMARY)),
           ("relation_status", _one_of(p["relation_status"], _PLAN_RELATIONS)),
           ("chart_allowed", type(p["chart_allowed"]) is bool),
           ("task_notice", p["task_notice"] is None or isinstance(p["task_notice"], dict)),
           ("actual_status", p["actual_status"] == "unknown"))
    errs = [f"type:{k}" for k, ok in top if not ok]
    errs += [f"type:{k}" for k in _PLAN_LISTS if not isinstance(p[k], list)]
    errs += [f"type:{k}" for k in _PLAN_DICTS if not isinstance(p[k], dict)]
    if not _notices_ok(p["notices"]):
        errs.append("notices")  # 정해진 안내 코드만, 정해진 순서·중복 없이 (자유 문장·다른 자료형 불가)
    if errs:
        return errs
    try:
        _schema_errors(p, _PLAN_SCHEMA, "plan", errs)  # 중첩 칸의 필수 항목·자료형 (금액 쌍 포함)
        if errs:
            return _uniq(errs)  # 구조가 틀리면 관계 검사를 하지 않음
        _shape_walk(p, "plan", errs)
        errs += _plan_rule_errors(p)
    except (KeyError, TypeError, AttributeError, IndexError, ValueError, RecursionError):
        errs.append("structure")  # 칸이 없거나 자료형이 달라 관계를 확인할 수 없음 → 형식 오류
    return _uniq(errs)


def _plan_rule_errors(p: dict) -> list:
    """금액 계획 안의 값들이 5단위 규칙대로 서로 맞는지 (저장값끼리의 관계만 확인 — 원문 재계산은 verify에서)"""
    e = []
    mode, primary, rel, mm, steps = p["mode"], p["primary"], p["relation_status"], p["mismatch"], p["steps"]
    now, gross, totals, details = p["now_pay"], p["gross_cost"], p["support_totals"], p["support_details"]
    ded, fut, burden = p["deducted_support"], p["future_support"], p["expected_burden"]
    pay_ids = [x["id"] for x in p["pay_items"]]
    pay_val = {x["id"]: x["value"] for x in p["pay_items"]}  # 납부 항목별 실제 금액
    by_id = {d["id"]: d for d in details}
    if len(set(pay_ids)) != len(pay_ids) or len(by_id) != len(details):
        e.append("duplicate_id")

    # ① 상태 값과 금액 칸 (확정이 아닌데 금액이 남거나, 확정인데 금액이 없으면 오류)
    for name, obj, allowed in (("now_pay", now, _BASIC_STATUS), ("gross_cost", gross, _BASIC_STATUS),
                               ("deducted_support", ded, _BASIC_STATUS), ("future_support", fut, _RANGE_STATUS),
                               ("expected_burden", burden, _RANGE_STATUS)):
        if not _one_of(obj["status"], allowed) or not _guard_status(obj):
            e.append(f"status:{name}")
        elif obj["status"] != "confirmed" and obj["value"] is not None:
            e.append(f"value_without_confirmed:{name}")
    if burden["status"] != "range" and any(burden[k] is not None for k in ("min", "max", "if_met")):
        e.append("range_without_status:expected_burden")
    conf = now["status"] == "confirmed"
    calc = conf and now["source"] not in ("stated", "stated_only")  # 계산 경로로 확정한 현재 납부액
    if conf != (now["source"] is not None) or (conf and not _one_of(now["source"], _NOW_SOURCES)):
        e.append("source:now_pay")
    if conf and (not now["evidence"] or now["blocks"]):
        e.append("evidence:now_pay")

    # ② 처리 유형 · 주요 표시 · 지원 관계 상태
    if (primary == "amount") != conf:
        e.append("primary:amount")
    if (primary is None) != (mode == "none"):
        e.append("primary:none")
    if (primary == "no_payment" and mode != "support_only") or (primary == "items_only" and mode != "pay_only"):
        e.append("primary:mode")
    if mode in ("pre_deducted", "reimburse") and rel != "verified":
        e.append("relation:mode")
    if mode in ("pay_only", "none") and (rel != "not_needed" or details):
        e.append("relation:no_support")
    if rel == "not_needed" and details:
        e.append("relation:details")
    if mode in ("none", "support_only") and pay_ids:
        e.append("mode:pay_items")

    # ③ 전체 비용 · 현재 납부액 · 차감 지원금 · 환급금 · 예상 부담금 관계
    g = gross["value"]
    if gross["status"] == "confirmed":
        items = gross["items"]
        if not _one_of(gross["source"], _GROSS_SOURCES) or any(
                it["pay"] not in pay_val or it["amount"] != pay_val[it["pay"]] for it in items):
            e.append("item:gross_cost")  # 전체 비용 항목 금액 = 실제 납부 항목 금액
        elif gross["source"] == "items_sum" and (not items or sum(it["amount"] for it in items) != g):
            e.append("sum:gross_cost")
        elif gross["source"] == "single_item" and (len(items) != 1 or items[0]["amount"] != g):
            e.append("sum:gross_cost")
        elif gross["source"] == "stated_total" and items:
            e.append("item:gross_cost")
    elif gross["source"] is not None or gross["items"]:
        e.append("source:gross_cost")
    if calc:
        if gross["status"] != "confirmed":
            e.append("gross:now_pay")
        elif mode == "pre_deducted":
            if now["source"] != "calculated" or ded["status"] != "confirmed" or now["value"] != g - ded["value"]:
                e.append("relation:now_pay")
        elif mode in ("pay_only", "reimburse"):
            if now["source"] != gross["source"] or now["value"] != g:
                e.append("relation:now_pay")
        else:
            e.append("source:now_pay")  # 계산값 확정은 납부·선차감·환급 서류에서만
    for name, obj, method in (("deducted_support", ded, "deduct"), ("future_support", fut, "reimburse")):
        for it in obj["items"]:
            d = by_id.get(it["support"])
            if d is None or d["amount"] != it or it["method"] != method:
                e.append(f"item:{name}")  # 상세 정보에 있는 검증된 금액과 같은 지원금이어야 함
    if ded["status"] == "confirmed":
        if (mode != "pre_deducted" or not calc or not ded["items"]
                or any(it["amount_type"] != "confirmed_basis"
                       or it["if_met"]["min"]["value"] != it["if_met"]["max"]["value"] for it in ded["items"])
                or sum(it["if_met"]["min"]["value"] for it in ded["items"]) != ded["value"]):
            e.append("relation:deducted_support")
    elif ded["items"]:
        e.append("items_without_confirmed:deducted_support")
    if mode != "pre_deducted" and ded["status"] != "none":
        e.append("mode:deducted_support")
    if fut["status"] in ("confirmed", "range"):
        if mode != "reimburse" or not calc or mm or not fut["items"]:
            e.append("relation:future_support")
        elif fut["status"] == "confirmed" and (
                any(it["amount_type"] != "confirmed_basis" for it in fut["items"])
                or sum(it["if_met"]["min"]["value"] for it in fut["items"]) != fut["value"]):
            e.append("sum:future_support")
    if mode in ("pre_deducted", "pay_only", "none") and (fut["status"] != "none" or fut["items"]):
        e.append("mode:future_support")
    if burden["status"] != "none" and mode != "reimburse":
        e.append("mode:expected_burden")
    if burden["status"] in ("confirmed", "range"):
        if not calc or mm or burden["status"] != fut["status"] or g is None:
            e.append("relation:expected_burden")
        elif burden["status"] == "confirmed":
            v = burden["value"]
            if not (0 <= v <= g and v == g - fut["value"]):
                e.append("sum:expected_burden")
        else:  # 범위: 환급 지원금 하나의 받을 수 있는 범위·조건 충족 시 값으로만
            r = fut["items"][0]
            pos, im = r["possible"], r["if_met"]
            want = (g - pos["max"]["value"], g - im["max"]["value"], g - im["min"]["value"], g - pos["min"]["value"])
            got = (burden["min"]["value"], burden["if_met"]["min"]["value"],
                   burden["if_met"]["max"]["value"], burden["max"]["value"])
            if got != want or want[0] < 0 or want[3] > g:
                e.append("sum:expected_burden")

    # ④ 원문 금액 충돌 — 충돌에 의존하는 계산값(환급금·예상 부담금·계산 과정·그래프)은 남지 않아야 함
    for m in mm:
        if not (_one_of(m["kind"], _MISMATCH_KINDS) and _one_of(m["target"], {"now_pay", "expected_burden"})):
            e.append("kind:mismatch")
        elif "reference" in m:
            # 조건부 예상 납부액과의 충돌: 계산값 칸은 모두 None, 검증된 선차감 서류에서만, 예상 금액은 버려져 있어야 함
            # (차감 전 전체 비용과 같은 지금 낼 금액·총 납부액은 충돌이 아님)
            if not (m["reference"] == "conditional" and m["target"] == "now_pay"
                    and all(m[k] is None for k in ("computed", "computed_amount", "diff", "range"))
                    and mode == "pre_deducted" and rel == "verified" and gross["status"] == "confirmed"
                    and p["conditional_pay"]["status"] == "none"
                    and not (m["kind"] in ("now", "total") and m["stated"] == g)):
                e.append("reference:mismatch")
        elif m["computed"] is not None and m["diff"] != m["stated"] - m["computed"]:
            e.append("diff:mismatch")
        elif m["computed"] is None and (m["range"] is None
                                        or m["range"]["min"] <= m["stated"] <= m["range"]["max"]):
            e.append("range:mismatch")
        if m["target"] == "now_pay" and conf:
            e.append("confirmed_with_mismatch:now_pay")
    if mm and (steps or p["chart_allowed"] or fut["status"] in ("confirmed", "range")
               or burden["status"] in ("confirmed", "range")):
        e.append("mismatch:dependent")

    # ⑤ 계산 과정: 참조 ID·항목 금액·연산·결과·설명 문장 (지원금 단계는 상세 정보의 검증된 정보와 대조)
    refs = {it["support"]: it for it in ded["items"] + fut["items"]}  # 계산에 쓰인 지원금 (빼는 항목 후보)
    if steps and (not calc or mm):
        e.append("steps:not_allowed")
    ids = [s["id"] for s in steps]
    if len(set(ids)) != len(ids):
        e.append("duplicate_id:steps")
    seen, kinds, stepped = set(), set(), {}
    for i, s in enumerate(steps):
        at, terms = f"steps[{i}]", s["terms"]
        if (not _one_of(s["kind"], _STEP_KINDS) or not terms or terms[0]["op"] != "add"
                or any(not _one_of(t["op"], {"add", "subtract"}) for t in terms)):
            e.append(f"terms:{at}")
            continue
        kinds.add(s["kind"])
        for t in terms:  # 각 항목 금액 = 실제 참조 항목의 금액 (참조 ID만 맞고 금액이 바뀐 경우 차단)
            if t["op"] == "add":
                want_v = (g if t["ref"] == "gross" and s["kind"] != "support" and "gross" in seen
                          else pay_val.get(t["ref"]))
            elif s["kind"] != "support" and t["ref"] in refs and s["id"] in _SUB_TERM:
                part, end = _SUB_TERM[s["id"]]
                want_v = refs[t["ref"]][part][end]["value"]
            else:
                want_v = None  # 지원금 계산 단계에는 빼기 항목이 없음
            if want_v is None or t["value"] != want_v:
                e.append(f"ref:{at}")
        if s["kind"] == "support":
            d, cost = _step_owner(s["id"], details, pay_ids)
            if d is None or d["id"] not in refs or not _support_step_ok(s, d, cost):
                e.append(f"support:{at}")
            else:
                stepped.setdefault(d["id"], []).append(cost)
        elif _step(s["id"], s["kind"], s["label"], terms, s["conditional"]) != s:
            e.append(f"result:{at}")  # 결과·표시 금액·설명 문장·근거를 5단위 생성 함수(_step)로 다시 만들어 비교
        seen.add(s["id"])
    want = {"gross": g, "now": now["value"], "after": burden["value"],
            "after_min": _num(burden["min"]), "after_max": _num(burden["max"])}
    for i, s in enumerate(steps):
        if s["id"] in want and s["result"] != want[s["id"]]:
            e.append(f"plan_value:steps[{i}]")
    if calc and not mm:
        need = {"now"} if mode in ("pre_deducted", "reimburse") else set()
        if gross["source"] == "items_sum":
            need.add("gross")
        if burden["status"] in ("confirmed", "range"):
            need.add("after")
        shown_sups = ({it["support"] for it in ded["items"]} if ded["status"] == "confirmed" else set()) | (
            {it["support"] for it in fut["items"]} if fut["status"] in ("confirmed", "range") else set())
        if not need <= kinds or any(not _steps_cover(by_id.get(sid), stepped.get(sid, [])) for sid in shown_sups):
            e.append("steps:missing")  # 표시하는 지원금은 계산 범위대로 단계가 빠짐없이 있어야 함
    if "after" in kinds and burden["status"] not in ("confirmed", "range"):
        e.append("steps:after")

    # ⑥ 지원금 상세 정보: 대상·제외·배분, 실패·미검증 지원금의 계산값 차단
    unver = set()
    for i, d in enumerate(details):
        at, amt = f"support_details[{i}]", d["amount"]
        if d["amount_status"] in _UNVERIFIED_STEPS:
            unver.add(d["id"])
        if (amt is not None) != (d["amount_status"] == "usable") or (amt is not None) != d["calc"]["usable"]:
            e.append(f"amount_status:{at}")
        if amt is not None and (amt["support"] != d["id"] or d["relation_status"] != "verified" or rel != "verified"):
            e.append(f"amount:{at}")
        if [it["cost"] for it in d["items"]] != pay_ids:
            e.append(f"items:{at}")
        sums = [0, 0]
        for k, it in enumerate(d["items"]):
            role, sup, ss = it["role"], it["support"], it["support_status"]
            ok = _one_of(role, _ITEM_ROLES) and (
                ss == role if role != "target" else _one_of(ss, {"calculated", "total_only", "unverified"}))
            ok = ok and (sup is not None) == (ss == "calculated")
            ok = ok and (ss != "calculated" or (amt is not None and d["calc"]["status"] == "itemized"))
            ok = ok and (ss != "total_only" or (amt is not None and d["calc"]["status"] == "total_only"))
            if ok and sup is not None:
                ok = it["cost_amount"]["value"] is not None and sup["max"]["value"] <= it["cost_amount"]["value"]
                sums[0] += sup["min"]["value"]
                sums[1] += sup["max"]["value"]
            if not ok:
                e.append(f"item:{at}.items[{k}]")
        if amt is not None:
            im = amt["if_met"]
            targets = [it for it in d["items"] if it["role"] == "target"]
            if d["calc"]["status"] == "itemized":
                if any(it["support"] is None for it in targets) or sums != [im["min"]["value"], im["max"]["value"]]:
                    e.append(f"allocation:{at}")
            elif (d["calc"]["status"] != "total_only" or not targets
                  or any(it["cost_amount"]["value"] is None for it in targets)
                  or im["max"]["value"] > sum(it["cost_amount"]["value"] for it in targets)):
                e.append(f"allocation:{at}")
    if p["support_items"] != [_support_item(d) for d in details]:
        e.append("support_items")  # 요약 목록은 상세 정보와 같은 결과에서만 만들어짐
    if [r["cost"] for r in p["cost_table"]] != pay_ids:
        e.append("cost_table")
    for k, row in enumerate(p["cost_table"]):
        sup = row["support"]
        if (sup is not None) != (row["support_status"] == "supported"):
            e.append(f"status:cost_table[{k}]")
        elif sup is not None:
            d = by_id.get(row["supports"][0]) if len(row["supports"]) == 1 else None
            it = next((x for x in d["items"] if x["cost"] == row["cost"]), None) if d else None
            if (rel != "verified" or it is None or it["support"] is None
                    or any(it["support"][key] != sup[key] for key in ("amount_type", "min", "max", "possible"))):
                e.append(f"support:cost_table[{k}]")  # 실패·미검증 지원금의 항목 계산값도 여기서 걸림

    # ⑦ 지원금 합계 = 상세 정보의 검증된 금액
    with_amt = [d for d in details if d["amount"] is not None]
    conf_t, maxp, conds = totals["confirmed"], totals["max_possible"], totals["conditional"]
    if (rel != "verified" or unver) and (conf_t is not None or maxp is not None):
        e.append("support_totals:unverified")
    if rel != "verified" and conds:
        e.append("support_totals:unverified")
    if conf_t is not None:
        if (not with_amt or conds or maxp != conf_t
                or any(d["amount"]["amount_type"] != "confirmed_basis" for d in with_amt)
                or sum(d["amount"]["if_met"]["min"]["value"] for d in with_amt) != conf_t):
            e.append("sum:support_totals")
    elif maxp is not None and (len(with_amt) != 1 or maxp != with_amt[0]["amount"]["if_met"]["max"]["value"]):
        e.append("max:support_totals")
    for c in conds:
        a = by_id[c["support"]]["amount"] if c["support"] in by_id else None
        if (a is None or a["amount_type"] == "confirmed_basis"
                or c["if_met"] != {"min": a["if_met"]["min"]["value"], "max": a["if_met"]["max"]["value"]}
                or c["possible"] != {"min": a["possible"]["min"]["value"], "max": a["possible"]["max"]["value"]}):
            e.append("conditional:support_totals")
    if rel == "verified" and not unver and [c["support"] for c in conds] != [
            d["id"] for d in with_amt if d["amount"]["amount_type"] != "confirmed_basis"]:
        e.append("conditional:support_totals")

    # ⑧ 그래프 (5단위와 같은 조건이 모두 맞을 때만)
    if p["chart_allowed"] and not (
            mode in ("pre_deducted", "reimburse") and rel == "verified" and calc and not mm and steps and not unver
            and conf_t is not None
            and (ded["status"] == "confirmed" if mode == "pre_deducted"
                 else fut["status"] == "confirmed" and burden["status"] == "confirmed")):
        e.append("chart_allowed")

    # ⑨ 할 일 안내 (할 일 데이터를 바꾸지 않음)
    tn = p["task_notice"]
    if tn is not None:
        ok = (bool(pay_ids) and tn["changes_tasks"] is False
              and [x["pay"] for x in tn["task_amounts"]] == pay_ids
              and [x["value"] for x in tn["task_amounts"]] == [x["value"] for x in p["pay_items"]])
        if tn["type"] == "amount_differs":
            ok = ok and conf and tn["now_pay"]["value"] == now["value"]
        elif tn["type"] == "amount_unconfirmed":
            ok = ok and now["status"] == "check" and tn["now_pay"]["value"] is None
        else:
            ok = False
        if not ok:
            e.append("task_notice")
    e += _new_field_errors(p)
    return e


def _new_field_errors(p: dict) -> list:
    """신규 칸(조건부 예상 납부액·원문 명시 납부액·안내 코드·별도 지원금)이 다른 저장값과 맞는지
    (저장값끼리의 관계만 — 원문 재계산은 verify에서. 키가 없거나 자료형이 다르면 호출한 쪽에서 structure 오류)"""
    e = []
    mode, rel, mm, steps = p["mode"], p["relation_status"], p["mismatch"], p["steps"]
    now, gross, details = p["now_pay"], p["gross_cost"], p["support_details"]
    ded, fut, burden = p["deducted_support"], p["future_support"], p["expected_burden"]
    by_id = {d["id"]: d for d in details}
    pay_ids = [x["id"] for x in p["pay_items"]]
    g = gross["value"]
    gross_ok = gross["status"] == "confirmed" and _is_won(g)  # 검증된 전체 비용
    conf = now["status"] == "confirmed"
    calc = conf and now["source"] not in ("stated", "stated_only")

    # ⑩ 조건부 예상 납부액
    c = p["conditional_pay"]
    if (set(c) != _COND_KEYS or any(set(t) != _COND_TERM_KEYS for t in c["terms"])
            or any(set(x) != _COND_COND_KEYS for x in c["conditions"])):
        e.append("keys:conditional_pay")
    if c["status"] != "none" and (conf or ded["status"] == "confirmed" or steps or p["chart_allowed"]):
        e.append("mixed:conditional_pay")  # 확정 금액·계산 과정·그래프와 함께 있으면 안 됨
    if c["status"] == "none":
        if (any(c[k] is not None for k in ("kind", "basis", "value", "amount"))
                or c["supports"] or c["terms"] or c["conditions"] or c["evidence"]):
            e.append("status:conditional_pay")
    elif not (c["status"] == "conditional" and c["kind"] == "now" and _one_of(c["basis"], _COND_BASIS)
              and _is_won(c["value"]) and c["conditions"] and c["evidence"]
              and all(type(x["text"]) is str and x["text"] for x in c["conditions"])):
        e.append("status:conditional_pay")
    else:
        if not (mode == "pre_deducted" and rel == "verified" and gross_ok
                and gross["source"] in ("items_sum", "single_item") and gross["items"]):
            e.append("mode:conditional_pay")
        terms = c["terms"]
        adds = [t for t in terms if t["op"] == "add"]
        subs = [t for t in terms if t["op"] == "subtract"]
        # 계산 근거: 전체 비용 항목을 원래 순서대로 더하고, 계산에 쓴 지원금을 순서대로 뺌
        if ([t["op"] for t in terms] != ["add"] * len(adds) + ["subtract"] * len(subs)
                or [(t["ref"], t["value"]) for t in adds] != [(it["pay"], it["amount"]) for it in gross["items"]]
                or [t["ref"] for t in subs] != c["supports"] or len(set(c["supports"])) != len(c["supports"])
                or c["value"] != sum(t["value"] for t in adds) - sum(t["value"] for t in subs)
                or not gross_ok or not 0 <= c["value"] <= g):
            e.append("terms:conditional_pay")
        # 빼는 지원금: 관계가 검증된 차감 지원금, 조건 충족 시 한 값 = 빼는 금액, 조건부 하나 이상, 빠진 지원금 없음
        sub_ds = [by_id.get(t["ref"]) for t in subs]
        usable_ids = {d["id"] for d in details if d["amount"] is not None}
        if not subs or any(d is None or d["amount"] is None for d in sub_ds) or set(c["supports"]) != usable_ids:
            e.append("support:conditional_pay")
        elif not all(d["relation_status"] == "verified" and d["amount"]["method"] == "deduct"
                     and d["amount"]["amount_type"] in ("confirmed_basis", "conditional_expected")
                     and d["amount"]["if_met"]["min"]["value"] == d["amount"]["if_met"]["max"]["value"] == t["value"]
                     for t, d in zip(subs, sub_ds)) or all(
                d["amount"]["amount_type"] == "confirmed_basis" for d in sub_ds):
            e.append("support:conditional_pay")
        # 지원금별 대상 비용: 대상이 더한 항목 안에 있고, 다른 지원금과 겹치지 않고, 빼는 금액 ≤ 대상 비용 합
        add_refs, seen, over = {t["ref"] for t in adds}, set(), False
        for t, d in zip(subs, sub_ds):
            if d is None:
                continue
            tg = [it for it in d["items"] if it["role"] == "target"]
            ids_ = {it["cost"] for it in tg}
            if (not tg or not ids_ <= add_refs or ids_ & seen
                    or any(it["cost_amount"]["value"] is None for it in tg)
                    or t["value"] > sum(it["cost_amount"]["value"] for it in tg)):
                over = True
            seen |= ids_
        if over:
            e.append("over:conditional_pay")
        if not all(it.get("evidence") in c["evidence"] for it in gross["items"]):
            e.append("evidence:conditional_pay")

    # ⑪ 원문 명시 납부액: 비교 결과는 비교한 칸의 최종 값과 맞아야 함 (검증된 칸과만 match)
    sp = p["stated_pay"]
    sp_ids = [x["id"] for x in sp]
    if len(set(sp_ids)) != len(sp_ids):
        e.append("duplicate_id:stated_pay")
    for k, x in enumerate(sp):
        at = f"stated_pay[{k}]"
        if set(x) != _STATED_KEYS:
            e.append(f"keys:{at}")
        if not x["evidence"]:
            e.append(f"evidence:{at}")
        kind, cmp, tgt, v = x["kind"], x["compare"], x["target"], x["value"]
        if not _one_of(kind, _STATED_KINDS):
            e.append(f"kind:{at}")
            continue
        if (not _one_of(cmp, _STATED_COMPARE) or (cmp == "not_compared") != (tgt is None)
                or (tgt is not None and not _one_of(tgt, _KIND_TARGETS[kind]))
                or (cmp == "match_gross") != (tgt == "gross_cost")):
            e.append(f"compare:{at}")
            continue
        if cmp == "match_gross":
            # 차감 전 전체 비용과 같음: 검증된(confirmed) 전체 비용이 있는 선차감 서류에서만
            if not (mode == "pre_deducted" and gross_ok and v == g and not (kind == "now" and calc)):
                e.append(f"match_gross:{at}")
        elif tgt == "conditional_pay":
            if not ((c["status"] == "conditional" and v == c["value"]) if cmp == "match" else c["status"] == "none"):
                e.append(f"target:{at}")
        elif tgt == "expected_burden":
            if not ((burden["status"] == "confirmed" and v == burden["value"]) if cmp == "match"
                    else burden["status"] != "confirmed"):
                e.append(f"target:{at}")
        elif tgt == "now_pay":
            if not ((calc and v == now["value"]) if cmp == "match" else not conf):
                e.append(f"target:{at}")

    # ⑪-2 충돌 기록 ↔ 원문 명시 납부액 기록: id·종류·금액·대상 칸·근거 줄이 서로 맞아야 함 (금액만 같은 연결 불가)
    by_sp = {x["id"]: x for x in sp}
    linked = []
    for k, m in enumerate(mm):
        sids = m["stated_ids"]
        ents = [by_sp.get(i) for i in sids]
        want_t = "conditional_pay" if "reference" in m else m["target"]
        if (not sids or len(set(sids)) != len(sids) or any(x is None for x in ents)
                or any(x["compare"] != "mismatch" or x["kind"] != m["kind"] or x["value"] != m["stated"]
                       or x["target"] != want_t for x in ents)
                or m.get("evidence") != [x["evidence"][0] if x["evidence"] else None for x in ents]):
            e.append(f"link:mismatch[{k}]")
        linked += [i for i in sids if type(i) is str]
    if len(set(linked)) != len(linked) or set(linked) != {x["id"] for x in sp if x["compare"] == "mismatch"}:
        e.append("link:stated_pay")

    # ⑫ 안내 코드
    if "check_applied" in p["notices"] and conf:
        e.append("notices:check_applied")  # 확정 납부액이 있으면 반영 여부 확인 안내를 두지 않음
    if any("reference" in m for m in mm) and not conf and "check_applied" not in p["notices"]:
        e.append("notices:check_applied_missing")  # 예상 금액이 원문 금액과 충돌해 버려졌는데 확인 안내가 없음

    # ⑬ 별도·다음 기간 지원금 (이번 단계는 구조·관계 검사만 — 값은 만들지 않음)
    ls = p["later_support"]
    items, tb, tot = ls["items"], ls["total_basis"], ls["total"]
    if (set(ls) != _LATER_KEYS or any(set(it) != _LATER_ITEM_KEYS for it in items)
            or (tb is not None and set(tb) != _LATER_BASIS_KEYS)):
        e.append("keys:later_support")
    sup_ids = [it["support"] for it in items]
    if len(set(sup_ids)) != len(sup_ids):
        e.append("duplicate_id:later_support")  # 같은 지원금을 두 번 넣으면 총액에 두 번 더해짐
    st = ls["status"]
    if not _one_of(st, _LATER_STATUS):
        e.append("status:later_support")
    elif st == "none":
        if items or ls["evidence"] or any(ls[k] is not None for k in ("total", "total_basis", "period")):
            e.append("status:later_support")
    else:
        if not items or not ls["evidence"]:
            e.append("status:later_support")
        pers = [it["period"] for it in items]
        # 같은 지급 기간: 모든 항목의 기간이 원문에 있고 서로 같을 때만 (None 두 개는 같은 기간이 아님)
        one_period = bool(items) and all(x is not None for x in pers) and len(set(pers)) == 1
        if ls["period"] != (pers[0] if one_period else None):
            e.append("period:later_support")
        if (tot is None) != (tb is None):
            e.append("total_basis:later_support")  # 총액과 합산 근거는 함께 있거나 함께 없어야 함
        elif tb is not None:
            scope = tb["supports"]  # 합산 범위 (원문 근거로 정한 지원금 id)
            in_scope = [it for it in items if it["support"] in scope]
            sp_pers = [it["period"] for it in in_scope]
            same = bool(in_scope) and all(x is not None for x in sp_pers) and len(set(sp_pers)) == 1
            top_ev = set(ls["evidence"])
            # 합산 근거: 근거 종류 + 원문 근거 줄 + '함께 받을 수 있음' 원문 근거 + 합산 범위가 모두 있어야 함
            #            (지급 기간이 같다는 것만으로는 합산하지 않음)
            if (not _one_of(tb["type"], _LATER_TOTAL_BASIS)
                    or not tb["evidence"] or not set(tb["evidence"]) <= top_ev
                    or not tb["combinable"] or not set(tb["combinable"]) <= top_ev
                    or not scope or len(set(scope)) != len(scope) or not set(scope) <= set(sup_ids)
                    or (tb["type"] == "same_period" and not same)):
                e.append("total_basis:later_support")
            # 총액 = 합산 범위 안 항목 금액의 합 (범위 밖 항목·금액 없는 항목을 더하지 않음)
            if (not in_scope or any(it["value"] is None for it in in_scope)
                    or sum(it["value"] for it in in_scope) != tot["value"]):
                e.append("sum:later_support")
        if any(it["support"] not in by_id or not it["evidence"] or not set(it["evidence"]) <= set(ls["evidence"])
               for it in items):
            e.append("item:later_support")
    used = ({it["support"] for it in ded["items"] + fut["items"]} | set(c["supports"])
            | {t["ref"] for s in steps for t in s["terms"]})
    for s in steps:
        d, _ = _step_owner(s["id"], details, pay_ids)
        if d is not None:
            used.add(d["id"])
    if any(it["support"] in used for it in items):
        e.append("mixed:later_support")  # 이번 납부액 계산에 쓴 지원금을 별도 지원금으로 다시 넣지 않음
    return e


def _source_hash(text: str) -> str:
    """원문 지문 (build_money_plan의 source_hash와 같은 계산)"""
    import hashlib
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _trusted_day(value):
    """호출한 쪽이 넘긴 신뢰할 수 있는 분석 기준일 (date 또는 'YYYY-MM-DD'). 아니면 None
    저장된 금액 계획 안의 analyzed_on은 비교 대상일 뿐 기준일로 쓰지 않음 (자기 자신을 근거로 검증하지 않음)"""
    from datetime import date
    if type(value) is date:  # datetime(시각 포함)은 받지 않음
        return value
    return date.fromisoformat(value) if _iso_day(value) else None


def _as_stored(plan: dict):
    """저장 형식(JSON)으로 바꾼 사본 — db.py와 같은 json.dumps(ensure_ascii=False) 왕복
    (튜플→리스트 등 저장 후 모양에 맞춰 비교. NaN 같은 JSON에 없는 값이 있으면 오류)"""
    import json
    return json.loads(json.dumps(plan, ensure_ascii=False, allow_nan=False))


def _strict_diff(a, b, path: str = "plan"):
    """두 값이 자료형까지 같은지. 같으면 None, 다르면 처음 다른 칸 경로 (알려진 칸 이름·번호만 — 값은 넣지 않음)
    True와 1, 1과 1.0, '1000'과 1000을 같은 값으로 보지 않음"""
    if type(a) is not type(b):
        return path
    if isinstance(a, dict):
        if set(a) != set(b):
            return path
        for k in b:
            d = _strict_diff(a[k], b[k], _safe_path(path, k))
            if d:
                return d
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return path
        for i, (x, y) in enumerate(zip(a, b)):
            d = _strict_diff(x, y, f"{path}[{i}]")
            if d:
                return d
        return None
    return None if a == b else path


def _verify(analysis, text, analyzed_on) -> tuple:
    """원문 재검증 본체. 반환 (결과 {status, reasons}, 원문으로 다시 만든 금액 계획 또는 None)
    status: verified    — 실제 원문·기준일로 다시 만든 결과와 자료형까지 완전히 같음
            invalid     — 저장된 금액 계획의 형식·내부 일관성 오류
            mismatch    — 기준일·원문 지문·재분석 결과가 저장 결과와 다름
            unavailable — 금액 계획·원문·기준일이 없거나 다른 규칙 버전 (다시 분석 필요)
            error       — 재분석 자체가 실패했거나 새 결과가 형식 검증을 통과하지 못함
    reasons: 코드·알려진 칸 경로만 (원문·금액·이름·개인정보 없음), 최대 20개"""
    def result(status, reasons=(), plan=None):
        return {"status": status, "reasons": list(reasons)[:20]}, plan

    stored = analysis.get("money_plan") if isinstance(analysis, dict) else None
    if stored is None:
        return result("unavailable", ["no_plan"])  # 금액 계획이 없는 예전 분석 결과
    errs = money_plan_shape_errors(stored)
    if errs:
        return result("invalid", errs)
    if stored["version"] != VERSION:
        return result("unavailable", ["version"])  # 다른 규칙 버전 — 지금 규칙으로 덮어 판단하지 않음
    if type(text) is not str or not text.strip():
        return result("unavailable", ["no_text"])
    day = _trusted_day(analyzed_on)
    if day is None:
        return result("unavailable", ["no_trusted_date"])
    why = [k for k, same in (("analyzed_on", stored["analyzed_on"] == day.isoformat()),
                             ("source_hash", stored["source_hash"] == _source_hash(text))) if not same]
    if why:
        return result("mismatch", why)  # 지문이 같아도 검증 완료가 아님 — 아래 재분석 비교를 반드시 거침
    try:
        fresh = _as_stored(build_money_plan(text, day))
    except Exception as e:  # noqa: BLE001 — 재분석 실패: 오류 종류만 기록하고 확정 금액을 내보내지 않음
        from . import safe_log
        safe_log.warn("money_plan.verify", e)
        return result("error", ["rebuild"])
    if money_plan_shape_errors(fresh):
        return result("error", ["rebuild_shape"])  # 새로 만든 결과도 형식 검증을 통과해야 함
    diff = _strict_diff(stored, fresh)
    if diff is not None:
        return result("mismatch", [f"diff:{diff}"])
    return result("verified", [], fresh)


def verify_money_plan(analysis, text, analyzed_on=None) -> dict:
    """저장된 금액 계획을 실제 서류 원문과 신뢰할 수 있는 분석 기준일로 다시 검증합니다.
    반환 {status: verified/invalid/mismatch/unavailable/error, reasons: [코드·칸 경로]}
    형식이 정상이라는 이유만으로 verified가 되지 않음 (원문 재분석 결과와 같아야 함)
    analyzed_on: 서버가 정한 신뢰할 수 있는 분석 기준일 (전달 방식은 분석기 연결 단계에서 결정 — 없으면 unavailable)"""
    try:
        return _verify(analysis, text, analyzed_on)[0]
    except Exception as e:  # noqa: BLE001 — 예상하지 못한 오류도 확정 금액 없이 error로 (원문·메시지 미기록)
        from . import safe_log
        safe_log.warn("money_plan.verify", e)
        return {"status": "error", "reasons": ["internal"]}


def safe_money_plan(analysis, text, analyzed_on=None) -> dict | None:
    """원문 재검증까지 통과한 금액 계획만 돌려줍니다. (아니면 None — 화면·챗봇은 금액을 확정하지 않고 확인 안내)
    돌려주는 값은 원문으로 다시 만든 결과(저장 결과와 자료형까지 같음)라 저장된 객체를 그대로 넘기지 않음
    기존 payment_total·safe_payment_total의 판단에는 영향을 주지 않음"""
    try:
        res, fresh = _verify(analysis, text, analyzed_on)
    except Exception as e:  # noqa: BLE001
        from . import safe_log
        safe_log.warn("money_plan.safe", e)
        return None
    return fresh if res["status"] == "verified" else None
