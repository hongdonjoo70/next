"""[임시 진단 — C-D2] A군(t02·t04·t05·N2_deduct_now)과 보호 대조 T06의 '지금 낼 금액' 확정 차단 경로

- 출력은 코드·이름·참거짓·번호·금액 상태만 (서류 원문 전체 미출력)
- 단언 없이 출력만 하고, 대상 5건의 개별 완료·예외 없음만 검사 (진단 누락을 성공으로 처리하지 않음)
- 실제 DB·.env·네트워크 미사용 (test_money_plan의 가상 서류·상수만 사용, 테스트 클래스는 가져오지 않음)
- 기존 53개 기준선에 포함하지 않는 승인된 임시 파일 — C-D2 종료 후 별도 승인으로 삭제
"""
import unittest
import contextlib, hashlib, os, re, sys

from app import money_plan as mp
import test_money_plan as T  # 가상 서류·상수만 사용 (테스트 클래스를 가져오지 않음)

P = "[C-D2진단]"
DROP = ("steps_unverified", "amount_invalid", "support_unverified")  # 확정 뒤 검증 실패 사유 (drop_now)
FLAG_KEYS = ("cond", "planned_deduct", "payout", "optional", "required", "dup", "person", "bound", "repeat")
MISSING = "(키 없음)"


def cases():
    return [("t02", T.PLAN_DOCS["T02"]), ("t04", T.PLAN_DOCS["T04"]), ("t05", T.PLAN_DOCS["T05"]),
            ("N2_deduct_now", T.doc(T.T05_DEDUCT, T.PAY_LINE)), ("T06_보호대조", T.PLAN_DOCS["T06"])]


def show(d, key):
    """키가 없는 경우와 값이 None인 경우를 구분해 표시"""
    if not isinstance(d, dict):
        return "(사전 아님: %s)" % type(d).__name__
    return MISSING if key not in d else repr(d[key])


def str_set(values):
    """문자열 또는 문자열 목록만 모음 (리스트·사전 등이 섞여도 TypeError 없이 무시)"""
    out = set()
    for v in values:
        if isinstance(v, str):
            out.add(v)
        elif isinstance(v, (list, tuple)):
            out |= {x for x in v if isinstance(x, str)}
    return out


def report(name, text):
    rel = mp.analyze_relations(text, T.TODAY)
    calc = mp.item_supports(rel)
    basis = mp.amount_basis(text, T.TODAY, rel, calc)
    plan = mp.build_money_plan(text, T.TODAY)
    mode, relation, _ = mp._plan_mode(rel, calc, mp.usable_supports(calc))
    now = plan.get("now_pay")
    ded = plan.get("deducted_support")
    print(P, "===", name, "===")
    print(P, "mode:", mode, "/ relation:", relation)
    print(P, "전체 비용(basis): gross_status", show(basis, "gross_status"), "/ gross_cost", show(basis, "gross_cost"),
          "/ gross_reason", show(basis, "gross_reason"))
    print(P, "차감 지원금: status", show(ded, "status"), "/ value", show(ded, "value"))
    print(P, "지금 낼 금액: status", show(now, "status"), "/ value", show(now, "value"),
          "/ reason", show(now, "reason"), "/ blocks", show(now, "blocks"))
    reason = now.get("reason") if isinstance(now, dict) else None
    print(P, "확정 뒤 검증 실패 사유 여부:", reason in DROP)

    # _final_blocks(3849~3864행 — C-D2 A-1·A-2 이동 규칙 계산값, 원문 미대조)를 같은 순서로 재구성 — 출처별 구분
    f1 = [c for c in basis["now_pay_blocks"] if c not in mp._COMPARE_ONLY]
    f2 = []
    for key, prefix in (("stated_status", "stated"), ("burden_status", "burden")):
        if basis[key] in ("conflict", "conditional"):
            f2.append(f"{prefix}_{basis[key]}")
    if basis["gross_status"] == "conflict":
        f2.append("gross_conflict")
    f3 = [f"{c['kind']}:{r}" for c in basis["stated_candidates"] for r in c["reasons"] if r in mp._STATED_HARD]
    own = set()
    for src in (basis["now_pay"], basis["stated_now"]):
        if isinstance(src, dict):
            own |= set(src["evidence"])
    skip = set(basis["masked_lines"]) | own
    f4a = [b["code"] for b in mp._common_blocks(text, rel, skip)]  # _condition_blocks ① (3274행 — 이동 계산값)

    # _condition_blocks ② (3275~3278행 — 이동 계산값) — 같은 조건·같은 짧은 평가 순서
    conds = list(rel["doc_conditions"]) + [r for s in rel["supports"] for r in s["conditions"]]
    sup_ev = str_set(s.get("evidence") for s in rel["supports"])
    f4b_hit = False
    for i, r in enumerate(conds):
        ev = r.get("evidence")
        is_str = isinstance(ev, str)
        not_own = is_str and ev not in own
        pay = bool(not_own and mp._PAY_WORD.search(ev))
        if pay:
            late = mp._late_notice_only(r, conds)  # 앞 조건이 모두 참일 때만 호출 (원래 코드와 같음)
            late_txt = repr(late)
        else:
            late, late_txt = None, "미호출"
        hit = bool(pay and not late)
        f4b_hit = f4b_hit or hit
        print(P, "④-b 조건", i, "type:", r.get("type"), "/ 근거 문자열:", is_str, "/ 원문납부액 근거:",
              bool(is_str and ev in own), "/ 납부어:", pay, "/ 연체만:", late_txt, "/ 차단 해당:", hit,
              "/ 근거=지원금 줄:", bool(is_str and ev in sup_ev))
    f4 = list(dict.fromkeys(f4a + (["pay_condition"] if f4b_hit else [])))
    recon = list(dict.fromkeys(f1 + f2 + f3 + f4))
    actual = mp._final_blocks(text, rel, basis, "calculated")
    print(P, "재구성: ①now_pay_blocks", f1, "/ ②상태", f2, "/ ③원문후보", f3, "/ ④-a 공통", f4a,
          "/ ④-b 조건경로 pay_condition", f4b_hit)
    print(P, "재구성 합계:", recon, "/ 실제 _final_blocks(calculated):", actual, "/ 일치:", recon == list(actual))

    # 지원금에 연결된 구절의 표시 (참인 표시 이름만, 구절 원문 미출력)
    for c in rel["clauses"]:
        if c.get("supports"):
            flags = c.get("flags") or {}
            print(P, "구절", c.get("index"), "지원금:", c.get("supports"),
                  "/ 표시:", [k for k in FLAG_KEYS if flags.get(k)])


# ── [D2-A 추적] 기존 사례 실행의 실제 분기 관찰 ──────────────────────────────
# 읽기 전용 관찰 · 원문은 해시로만 출력 · 파일 출력 없음 · 기존 trace가 있으면 추적하지 않음
# 끝 줄의 '기록 완전'은 추적 기록이 빠짐없다는 뜻이며 근본 원인 확정을 뜻하지 않음
_D2A_TARGET = os.path.normcase(os.path.realpath(mp.__file__))
# [확인] C-D2 A-1·A-2 수정 후 Read로 재확인한 행 (2026-12-14) — 이전 D2-A-R4~R7 행에서 +53·+55·+57·+62 이동
_D2A_OK_FALSE = {2664: "F1", 2667: "F2", 2669: "F3", 2671: "F4", 2673: "F5", 2679: "F6",
                 2682: "F7", 2688: "F8", 2694: "F9", 2696: "F10", 2702: "F11"}
_D2A_OK_TRUE = 2703
_D2A_F9_EXEMPT = 2692  # [C-D2 A-1] _deduct_source_mention 통과 → continue (F9 예외 통과 · 선택 분기라 미도달은 오류 아님)
_D2A_PAY_BRANCH = {3118: "separate", 3120: "listed", 3122: "normal"}
_D2A_BRANCH_ROLES = {"separate": ("component", "unclear", "extra"), "listed": ("listed",),
                     "normal": ("component", "unclear")}  # R6 3117~3122행
_D2A_ROLES = ("component", "unclear", "extra", "listed")
_D2A_BASIS = ("single_item", "item_structure", "stated_total", "explicit")  # _pay_roles 근거 이름 (3080행 설명문)
_D2A_CALC = (4251, 4252, 4253, 4255, 4256, 4257, 4259, 4262, 4263)
_D2A_CALC_REQ = (4251, 4252, 4262)  # R7: 분기 없이 이어지는 행 (4253 이후 분기는 필수로 보지 않음)
_D2A_CALC_RANGE = range(4248, 4278)
# 행 → (근거, 읽을 지역 변수). '기록' 행은 PM 기록 기준이라 값만 출력하고 분기 판정에 쓰지 않음
_D2A_PROBE = {3314: ("확인", ("cands", "safe")), 3345: ("확인", ()),
              4251: ("확인", ("blocked_pays",)), 4262: ("확인", ("computed", "src", "mode")),
              4389: ("확인", ("computed", "now_mm", "hard"))}
# 자동 출력하지 않는 지역 변수 (probe()에서 형식 확인 후 개수·id·정해진 이름만 기록)
_D2A_PROBE_EXTRA = {4251: ("basis", "rel", "gross"),  # R7 4248·4252행에서 쓰는 지역 변수
                    3345: ("res", "gap_lines", "roles", "role_basis")}  # [C-D2 A-2·R8] unclear_pays는 res 안
# [C-D2] probe 행이 속한 함수 — 다른 프레임(제너레이터 등)의 같은 행은 probe로 쓰지 않고 미확정 기록
_D2A_PROBE_FUNC = {3314: "amount_basis", 3345: "amount_basis",
                   4251: "build_money_plan", 4262: "build_money_plan", 4389: "build_money_plan"}


def _d2a_pid_ok(x) -> bool:
    """[C-D2] 납부 항목 id 형식 확인 ('p' + ASCII 숫자) — 형식이 확인된 id만 출력"""
    return isinstance(x, str) and x[:1] == "p" and x[1:].isascii() and x[1:].isdigit()
_D2A_TEXT_VARS = ("cands", "safe")  # 원문 줄 → 항상 해시
_D2A_FUNCS = ("_mask_line_ok", "_mask_text", "_verify_masked", "_pay_roles", "_one_block")
# report()가 조건 없이 직접 부르는 mp 함수 (이 파일 43~47·74·97행)
_D2A_ENTRIES = ("analyze_relations", "item_supports", "amount_basis", "build_money_plan",
                "usable_supports", "_plan_mode", "_common_blocks", "_final_blocks")
_D2A_CODE = re.compile(r"[A-Za-z0-9_:.\-]{1,40}")
_D2A_MAX = 30
_D2A_NONE = "<없음>"
_D2A_MISSING = object()


class _D2ATrace:
    def __init__(self, case):
        self.case, self.out, self.err, self.other_exc = case, [], 0, 0
        self.seq, self.entry, self.entry_name, self.entries = 0, 0, None, []
        self.ids, self.pend, self.calc, self.br, self.fc = {}, {}, {}, {}, {}
        self.bad, self.calls, self.rets, self.nprobe, self.ncalc = {}, {}, {}, {}, 0
        self.call_of, self.done, self.hits, self.probed = {}, set(), {}, {}
        self.calc_seen, self.calc_done = set(), set()
        self.entry_calls, self.calc_entry, self.calc_hist = {}, {}, {}
        self.req, self.outside = [], []
        try:  # money_plan.py에 실제로 정의된 진입 함수만 필수로 봄 (다른 파일 정의는 추적 범위 밖)
            for n in _D2A_ENTRIES:
                code = getattr(getattr(mp, n, None), "__code__", None)
                same = code is not None and os.path.normcase(os.path.realpath(code.co_filename)) == _D2A_TARGET
                (self.req if same else self.outside).append(n)
        except Exception:
            self.flag("필수 진입 확인 실패")

    def flag(self, why):
        self.bad[why] = self.bad.get(why, 0) + 1

    def v(self, x, text=False, d=0):
        """출력용 요약 복사본: 원문(text=True)은 항상 해시, 그 밖의 문자열은 코드형만 그대로"""
        if d > 3:
            self.flag("깊이초과")
            return "<깊이초과>"
        if x is None or isinstance(x, (bool, int, float)):
            return x
        if isinstance(x, str):
            if not text and _D2A_CODE.fullmatch(x):
                return x
            return "#%s(%d자)" % (hashlib.sha256(x.encode("utf-8")).hexdigest()[:16], len(x))
        if isinstance(x, dict):
            items = list(x.items())
            if len(items) > _D2A_MAX:
                self.flag("잘림")
            return {(self.v(k, text) if isinstance(k, str) else str(k)): self.v(y, text, d + 1)
                    for k, y in items[:_D2A_MAX]}
        if isinstance(x, (list, tuple, set, frozenset)):
            seq = sorted(x, key=str) if isinstance(x, (set, frozenset)) else list(x)
            if len(seq) > _D2A_MAX:
                self.flag("잘림")
            return [self.v(y, text, d + 1) for y in seq[:_D2A_MAX]]
        self.flag("예상 밖 형태")  # 요약 문자열로 대체한 값은 기록 완전으로 보지 않음
        return "<%s>" % type(x).__name__

    def need(self, L, names, where):
        """필수 지역 변수: 없으면 _D2A_MISSING + 미확정 (빈 목록·None은 실제 값 그대로)"""
        out = {}
        for n in names:
            if n in L:
                out[n] = L[n]
            else:
                out[n] = _D2A_MISSING
                self.flag("필수 지역 변수 없음(%s:%s)" % (where, n))
        return out

    def kv(self, d, k, text=False):
        """필수 키 값: 없으면 <없음> + 미확정"""
        if isinstance(d, dict) and k in d:
            return self.v(d[k], text)
        self.flag("필수 키 없음(%s)" % k)
        return _D2A_NONE

    def dicts(self, xs):
        """사전 원소만 최대 _D2A_MAX개 (다른 형태가 섞이거나 넘치면 미확정)"""
        if not isinstance(xs, (list, tuple)):
            self.flag("예상 밖 형태")
            return []
        ds = [x for x in xs if isinstance(x, dict)]
        if len(ds) != len(xs):
            self.flag("예상 밖 형태")
        if len(ds) > _D2A_MAX:
            self.flag("잘림")
        return ds[:_D2A_MAX]

    def emit(self, *parts):
        try:
            self.out.append(" ".join(str(p) for p in parts))
        except Exception:
            self.err += 1

    def tag(self, key, name):
        cid, _, entry, entry_name = self.ids.get(key, (None, None, None, None))
        return "[진입%s:%s] %s#%s" % (entry, entry_name, name, cid)

    def gtrace(self, frame, event, arg):
        try:
            fn = frame.f_code.co_filename
            hit = self.fc.get(fn)
            if hit is None:
                hit = self.fc[fn] = os.path.normcase(os.path.realpath(fn)) == _D2A_TARGET
            if not hit:
                return None
            back, name = frame.f_back, frame.f_code.co_name
            if back is not None and back.f_code is report.__code__:  # report()가 직접 부른 mp 호출 = 새 진입
                self.entry, self.entry_name = self.entry + 1, name
                self.entries.append(name)
                self.entry_calls[self.entry] = name
            self.seq += 1
            parent = self.ids.get(id(back), (None,))[0] if back is not None else None
            self.ids[id(frame)] = (self.seq, parent, self.entry, self.entry_name)
            if name in _D2A_FUNCS:
                self.calls[name] = self.calls.get(name, 0) + 1
                self.call_of[self.seq] = name
            return self.ltrace
        except Exception:
            self.err += 1
            return None

    def ltrace(self, frame, event, arg):
        try:
            self.handle(frame, event, arg)
        except Exception:
            try:
                self.err += 1
            except Exception:
                pass
        return self.ltrace

    def handle(self, frame, event, arg):
        key, name, ln = id(frame), frame.f_code.co_name, frame.f_lineno
        cid = self.ids.get(key, (None,))[0]
        if event == "line":
            if ln in _D2A_CALC and name == "build_money_plan":  # [C-D2] 실제 계산 프레임만 계산 경로로 집계
                self.calc_seen.add(cid)
                if cid not in self.calc_entry:
                    self.calc_entry[cid] = self.ids.get(key, (None, None, None))[2]
                h = self.calc.setdefault(cid, {})
                h[ln] = h.get(ln, 0) + 1
            elif ln in _D2A_CALC and not (name == "<genexpr>" and ln == 4256 and frame.f_back is not None
                                          and frame.f_back.f_code.co_name == "build_money_plan"):
                self.flag("계산 행 예상 밖 프레임(%s)" % name)  # 4256행 build_money_plan 안 제너레이터만 정상 제외
            if ln in _D2A_PROBE and name != _D2A_PROBE_FUNC[ln]:
                self.flag("probe 대상 함수 불일치(행%d:%s)" % (ln, name))
            elif ln in _D2A_PROBE:
                self.hits[(cid, ln)] = self.hits.get((cid, ln), 0) + 1
                self.probe(frame, key, cid, name, ln)
            elif name == "_pay_roles" and ln in _D2A_PAY_BRANCH:
                p = frame.f_locals.get("p", _D2A_MISSING)
                pid = p.get("id", _D2A_MISSING) if isinstance(p, dict) else _D2A_MISSING
                if pid is _D2A_MISSING:
                    self.flag("필수 지역 변수 없음(_pay_roles:p.id)")
                self.br.setdefault(cid, []).append((pid, _D2A_PAY_BRANCH[ln]))
            elif name == "_mask_line_ok" and ln == _D2A_F9_EXEMPT:  # [C-D2 A-1] F9 예외 통과 — 이름은 해시
                r = self.need(frame.f_locals, ("r",), "F9 예외")["r"]
                self.emit(name, self.tag(key, name), "F9 예외 통과(행%d)" % ln,
                          "role=%s" % self.kv(r, "role"), "role_name=%s" % self.kv(r, "name", True))
        elif event == "exception":  # 처리·전파·finally 여부를 단정하지 않고 관찰 사실만 기록
            en = getattr(arg[0], "__name__", "?")
            self.pend[key] = (ln, en)
            if name in _D2A_FUNCS:
                self.emit(name, self.tag(key, name), "예외 관찰", "행%d" % ln, en)
                self.flag("대상 함수 예외")
            elif cid in self.calc and ln in _D2A_CALC_RANGE:
                self.emit("calc", self.tag(key, name), "예외 관찰", "행%d" % ln, en)
                self.flag("계산 구간 예외")
            else:
                self.other_exc += 1
        elif event == "return":
            exc = self.pend.pop(key, None)
            if name in _D2A_FUNCS:
                self.on_return(frame, key, cid, name, ln, arg, exc)
                self.done.add(cid)  # 이 호출의 반환 기록 완료 (중간 실패 시 추가되지 않아 누락으로 잡힘)
            self.calc_summary(key, cid, name)
            self.ids.pop(key, None)

    def probe(self, frame, key, cid, name, ln):
        src, keys = _D2A_PROBE[ln]
        self.nprobe[ln] = self.nprobe.get(ln, 0) + 1
        got = self.need(frame.f_locals, keys + _D2A_PROBE_EXTRA.get(ln, ()), "행%d" % ln)
        vals = {k: (_D2A_NONE if got[k] is _D2A_MISSING else self.v(got[k], k in _D2A_TEXT_VARS)) for k in keys}
        if ln == 3345:  # [C-D2 A-2·R8] res["unclear_pays"] 참조 · 3337~3344 반복 종료 뒤 시점 · 원문·evidence 없이
            res, gl, ro, rb = got["res"], got["gap_lines"], got["roles"], got["role_basis"]
            up = res.get("unclear_pays", _D2A_MISSING) if isinstance(res, dict) else _D2A_MISSING
            if isinstance(up, list) and all(isinstance(u, dict) and _d2a_pid_ok(u.get("pay")) for u in up):
                vals["res.unclear_pays.pay"] = [u["pay"] for u in up]
            else:
                vals["res.unclear_pays.pay"] = "미확정(%s)" % ("없음" if up is _D2A_MISSING else "형태 다름")
                self.flag("기록 미확정(res.unclear_pays)")
            if isinstance(gl, frozenset):
                vals["gap_lines.len"] = len(gl)
            else:
                vals["gap_lines.len"] = "미확정(%s)" % ("없음" if gl is _D2A_MISSING else "형태 다름")
                self.flag("기록 미확정(gap_lines)")
            if isinstance(ro, dict) and all(_d2a_pid_ok(k) and v in _D2A_ROLES for k, v in ro.items()):
                vals["roles"] = {k: ro[k] for k in sorted(ro)}
            else:
                vals["roles"] = "미확정(%s)" % ("없음" if ro is _D2A_MISSING else "형태 다름")
                self.flag("기록 미확정(roles)")
            if isinstance(rb, dict) and all(_d2a_pid_ok(k) and isinstance(v, list)
                                            and all(b in _D2A_BASIS for b in v) for k, v in rb.items()):
                vals["role_basis"] = {k: list(rb[k]) for k in sorted(rb)}
            else:
                vals["role_basis"] = "미확정(%s)" % ("없음" if rb is _D2A_MISSING else "형태 다름")
                self.flag("기록 미확정(role_basis)")
        if ln == 4251:  # unclear_pays 전달 값과 gross 상태를 함께 기록
            b, rel, g = got["basis"], got["rel"], got["gross"]
            vals["basis.unclear_pays"] = self.kv(b, "unclear_pays")
            vals["supports"] = (bool(rel["supports"]) if isinstance(rel, dict) and "supports" in rel
                                else self.kv(rel, "supports"))
            if g is _D2A_MISSING:
                vals["gross"] = _D2A_NONE
            elif g is None:
                vals["gross"] = None
            elif isinstance(g, dict):
                vals["gross"] = {"amount": self.kv(g, "amount"), "source": self.kv(g, "source")}
            else:
                vals["gross"] = self.v(g)
                self.flag("예상 밖 형태")
        self.emit("probe", self.tag(key, name), "행%d" % ln, "근거=%s" % src, vals)
        self.probed[(cid, ln)] = self.probed.get((cid, ln), 0) + 1

    def on_return(self, frame, key, cid, name, ln, arg, exc):
        self.rets[name] = self.rets.get(name, 0) + 1
        t = self.tag(key, name)
        if exc is not None:  # 예외 관찰 뒤 종료: 처리·전파를 단정하지 않음 (이미 미확정 표시됨)
            self.emit(name, t, "예외 관찰 후 종료(처리·전파 미확정)", "행%s" % ln)
            return
        L = frame.f_locals
        if name == "_mask_line_ok":
            line = self.need(L, ("line",), name)["line"]
            if ln in _D2A_OK_FALSE and arg is False:
                br = _D2A_OK_FALSE[ln]
            elif ln == _D2A_OK_TRUE and arg is True:
                br = "PASS"
            else:
                br = "미확정(행%s·반환 %s)" % (ln, type(arg).__name__)
                self.flag("반환 행·값 불일치")
            ex = {}
            if br == "F1":
                hits = self.need(L, ("hits",), "F1")["hits"]
                if isinstance(hits, list):
                    ex["hits"] = len(hits)
                else:
                    ex["hits"] = _D2A_NONE
                    if hits is not _D2A_MISSING:
                        self.flag("예상 밖 형태")
            if br in ("F8", "F9", "F10", "F11"):
                g2 = self.need(L, ("c", "confirmed"), br)
                ex["clause_supports"] = self.kv(g2["c"], "supports")
                ex["confirmed"] = _D2A_NONE if g2["confirmed"] is _D2A_MISSING else self.v(g2["confirmed"])
            if br in ("F9", "F10"):
                r = self.need(L, ("r",), br)["r"]
                ex["role"] = self.kv(r, "role")
                ex["role_name"] = self.kv(r, "name", True)
                if br == "F9":  # [C-D2 A-1] mention이 이 행에 왔다면 2691 예외 검사가 거짓이었다는 뜻
                    if not isinstance(r, dict) or not isinstance(r.get("role"), str):
                        ex["mention_exception"] = "미확정(r 없음 또는 형태 다름)"
                    elif r["role"] == "mention":
                        ex["mention_exception"] = "불성립"
                    else:
                        ex["mention_exception"] = "해당 없음"
            self.emit(name, t, "line=%s" % (_D2A_NONE if line is _D2A_MISSING else self.v(line, True)),
                      "→", arg, br, ex)
        elif name == "_mask_text":  # N1·N2는 같은 행(2736)이라 관찰값만 출력하고 판정은 사람이 함
            if ln == 2737 and arg is None:
                g2 = self.need(L, ("idx", "raw", "ln"), name)
                idx, raw, s = g2["idx"], g2["raw"], g2["ln"]
                if (isinstance(idx, list) and isinstance(raw, list) and isinstance(s, str)
                        and all(isinstance(i, int) and 0 <= i < len(raw) and isinstance(raw[i], str) for i in idx)):
                    if len(idx) > 5:
                        self.flag("잘림")
                    self.emit(name, t, "→ None(정상반환·행2737)", "ln=%s" % self.v(s, True), "idx_len=%d" % len(idx),
                              "raw_strip=%s" % [self.v(raw[i].strip(), True) for i in idx[:5]])
                else:
                    self.emit(name, t, "→ None(정상반환·행2737)", "N1·N2 관찰값 미확정(지역 변수 없음 또는 형태 다름)")
                    if _D2A_MISSING not in (idx, raw, s):
                        self.flag("예상 밖 형태")
            elif ln == 2739 and isinstance(arg, str):
                self.emit(name, t, "→ str(정상반환·행2739)")
            else:
                self.emit(name, t, "→ 미확정(행%s·반환 %s)" % (ln, type(arg).__name__))
                self.flag("반환 행·값 불일치")
        elif name in ("_verify_masked", "_one_block"):  # 반환 형태 미확인 → 값만 기록, 판정하지 않음
            self.emit(name, t, "부모#%s" % self.ids.get(key, (None, None))[1], "→", self.v(arg),
                      "(%s · 형태 미확인 — 판정 안 함)" % type(arg).__name__)
        elif name == "_pay_roles":
            g2 = self.need(L, ("rel", "pays", "unknown", "totals", "good"), name)
            rel, pays = g2["rel"], g2["pays"]
            if not (isinstance(rel, dict) and "unresolved" in rel and "supports" in rel):
                self.flag("예상 밖 형태")
            pids = [p.get("id") for p in pays if isinstance(p, dict)] if isinstance(pays, list) else None
            ok = (isinstance(arg, tuple) and len(arg) == 2 and all(isinstance(a, dict) for a in arg)
                  and pids is not None and len(pids) == len(pays) and len(set(pids)) == len(pids)
                  and set(arg[0]) == set(pids) and set(arg[1]) == set(pids))
            if not ok:
                self.emit(name, t, "→ 반환 형태 미확정(%s)" % type(arg).__name__)
                self.flag("반환 형태")
                self.br.pop(cid, None)
                return
            roles, basis = arg
            if any(r not in _D2A_ROLES for r in roles.values()):
                self.flag("역할 값 예상 밖")
            per = {}
            for pid, b in self.br.pop(cid, []):
                per.setdefault(pid, []).append(b)
            if set(per) - set(roles):
                self.flag("역할 분기 기록 누락·중복")
            u = {}
            for pid, role in roles.items():
                bs = per.get(pid, [])
                if len(bs) != 1:
                    u[self.v(pid)] = "미확정(분기 기록 %d개)" % len(bs)
                    self.flag("역할 분기 기록 누락·중복")
                elif role not in _D2A_BRANCH_ROLES[bs[0]]:
                    u[self.v(pid)] = "미확정(분기 %s·역할 %s 불일치)" % (bs[0], self.v(role))
                    self.flag("분기·역할 불일치")
                elif role == "unclear":
                    u[self.v(pid)] = "U1" if bs[0] == "separate" else "U2"
                else:
                    u[self.v(pid)] = "해당없음(%s)" % role

            def ev(xs):
                if xs is _D2A_MISSING:
                    return _D2A_NONE
                return [{"reason": self.kv(x, "reason"), "evidence": self.kv(x, "evidence", True)}
                        for x in self.dicts(xs)]
            good = g2["good"]
            self.emit(name, t, "roles=%s" % self.v(roles), "basis=%s" % self.v(basis), "U=%s" % u)
            self.emit(name, t, "unresolved_all=%s" % (ev(rel["unresolved"]) if isinstance(rel, dict) and "unresolved" in rel
                                                       else _D2A_NONE),
                      "unknown=%s" % ev(g2["unknown"]),
                      "supports=%s" % (bool(rel["supports"]) if isinstance(rel, dict) and "supports" in rel else _D2A_NONE))
            self.emit(name, t, "pays=%s" % [{"id": self.kv(p, "id"), "amount": self.kv(p, "amount"),
                                             "evidence": self.kv(p, "evidence", True),
                                             "cost_ref": self.kv(p, "cost_ref", True)} for p in self.dicts(pays)],
                      "totals=%s" % (_D2A_NONE if g2["totals"] is _D2A_MISSING else
                                     [{"amount": self.kv(c, "amount"), "reasons": self.kv(c, "reasons")}
                                      for c in self.dicts(g2["totals"])]),
                      "good=%s" % (len(good) if isinstance(good, list) else _D2A_NONE))
            if good is not _D2A_MISSING and not isinstance(good, list):
                self.flag("예상 밖 형태")

    def calc_summary(self, key, cid, name):
        h = self.calc.pop(cid, None)
        if h is None:
            return
        self.ncalc += 1
        self.calc_hist[cid] = h
        if not h.get(4252):
            g, c = "4252 미도달", "평가 안 됨"
        elif not h.get(4253):
            g, c = "4252 차단", "평가 안 됨"
        elif not h.get(4255):
            g, c = "통과", "pre_deducted 분기 아님"
        elif h.get(4256) and h.get(4257):
            g, c = "통과", "평가됨 → 참(4257 선차감 계산)"
        elif h.get(4256) and h.get(4259):
            g, c = "통과", "평가됨 → 거짓(4259 deduct_conditional)"
        else:
            g, c = "통과", "미확정(4256 평가·분기 미관찰)"
            self.flag("계산 분기 미확정")
        self.emit("calc", self.tag(key, name), "4252:", g, "/ 4256:", c,
                  "/ 음수초기화:", bool(h.get(4263)), "/ 행별도달:", h)
        self.calc_done.add(cid)

    def check_calc_paths(self):
        """build_money_plan 진입 호출별 계산 경로 확인 (미관찰은 조기 반환·추적 누락을 단정하지 않고 미확정)"""
        if "build_money_plan" in self.outside:
            self.flag("계산 경로 확인 불가(build_money_plan 추적 범위 밖)")
            return
        for e, n in self.entry_calls.items():
            if n != "build_money_plan":
                continue
            cs = [c for c, en in self.calc_entry.items() if en == e]
            if not cs:
                self.emit("계산경로", "[진입%s:%s]" % (e, n), "미관찰 — 조기 반환인지 추적 누락인지 확정 불가")
                self.flag("계산 경로 도달 미확정")
            for c in cs:
                h = self.calc_hist.get(c, {})
                miss = ["행%d" % x for x in _D2A_CALC_REQ if not h.get(x)]
                miss += ["probe 행%d" % x for x in (4251, 4262) if not self.probed.get((c, x))]
                self.emit("계산경로", "[진입%s:%s] #%s" % (e, n, c),
                          ("필수 행·probe 누락: %s" % miss) if miss else "필수 행·probe 관찰 완료")
                if miss:
                    self.flag("계산 경로 행 누락")

    def report(self):
        lost = ["%s#%s" % (n, c) for c, n in self.call_of.items() if c not in self.done]
        lost_probe = ["행%s#%s" % (ln, c) for (c, ln), n in self.hits.items() if self.probed.get((c, ln), 0) != n]
        lost_calc = ["#%s" % c for c in self.calc_seen - self.calc_done]
        unseen = [n for n in self.req if n not in self.entries]
        if lost:
            self.flag("대상 함수 기록 누락")
        if lost_probe:
            self.flag("probe 기록 누락")
        if lost_calc:
            self.flag("계산 경로 기록 누락")
        if unseen:
            self.flag("필수 진입 미관찰")
        if self.seq == 0:
            self.flag("대상 프레임 없음")
        if self.ids:
            self.flag("미종료 프레임")
        self.check_calc_paths()
        self.emit("진입", list(dict.fromkeys(self.entries)), "/ 필수 미관찰:", unseen, "/ 추적 범위 밖:", self.outside)
        self.emit("기록수(기록/호출)", {n: "%d/%d" % (self.rets.get(n, 0), self.calls.get(n, 0)) for n in _D2A_FUNCS},
                  "/ 미호출(추적 정상일 때만 분기상 미호출):", [n for n in _D2A_FUNCS if not self.calls.get(n)],
                  "/ calc=%d" % self.ncalc, "/ probe=%s" % self.nprobe, "/ 기타 예외 관찰=%d" % self.other_exc)
        if lost or lost_probe or lost_calc:
            self.emit("누락", lost[:_D2A_MAX], lost_probe[:_D2A_MAX], lost_calc[:_D2A_MAX])
        if self.err:
            self.flag("tracer오류")
        for line in self.out:
            print(P, "D2A", self.case, line)
        state = ("기록 완전(근본 원인 확정 아님)" if not self.bad else
                 "기록 미확정(%s)" % ", ".join("%s %d" % kv for kv in self.bad.items()))
        print(P, "D2A", self.case, "끝: 기록 %d줄 / 상태: %s" % (len(self.out), state), flush=True)


@contextlib.contextmanager
def d2a_trace(case):
    t, own = _D2ATrace(case), sys.gettrace() is None
    if own:  # 기존 trace가 있으면 덮어쓰지 않고 추적을 생략
        sys.settrace(t.gtrace)
    try:
        yield
    except BaseException:
        try:
            t.flag("사례 실행 예외")
        except Exception:
            pass
        raise  # 기존 예외를 그대로 전파
    finally:
        if own:
            sys.settrace(None)  # 정상 종료·예외와 관계없이 추적 전 상태(None)로 복원
        try:  # 보고 실패가 기존 예외를 가리지 않도록 모두 내부에서 처리
            if own:
                t.report()
            else:
                print(P, "D2A", case, "끝: 기록 0줄 / 상태: 기록 미확정(기존 trace 활성 — 추적 생략)", flush=True)
        except Exception as e:
            try:
                print(P, "D2A", case, "끝: 보고 실패", type(e).__name__, flush=True)
            except Exception:
                pass


class DiagCD2Tests(unittest.TestCase):
    def test_diag_cd2_trace(self):
        status = {}
        for name, text in cases():
            with self.subTest(case=name):
                try:
                    with d2a_trace(name):
                        report(name, text)
                    status[name] = "완료"
                except Exception as e:  # 진단 누락을 성공으로 처리하지 않음 — 그 사례만 오류로 기록
                    status[name] = "예외:" + type(e).__name__
                    print(P, name, "오류:", type(e).__name__)
                    raise
        done = sum(1 for v in status.values() if v == "완료")
        print(P, "사례별:", status)
        print(P, "진단 완료: %d/5건 출력" % done)
        self.assertEqual(done, 5)


if __name__ == "__main__":
    unittest.main()
