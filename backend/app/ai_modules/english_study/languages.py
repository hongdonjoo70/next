"""Language profiles for the real-life conversation study apps.

The English study app (app-11) is the reference implementation. French (app-13),
Japanese (app-14) and Spanish (app-15) reuse the exact same locations, situations,
scene pictures and flow; only the conversation language changes.

Note: recommended/alternative expression objects keep the key ``"en"`` for the
target-language sentence so the frontend and stored review notes stay compatible.
"""

from typing import Any

LANGUAGE_PROFILES: dict[str, dict[str, Any]] = {
    "en": {
        "code": "en",
        "name_ko": "영어",
        "name_en": "English",
        "service_name_ko": "영어 공부",
        "db_filename": "english_study.db",
        "db_env": "ENGLISH_STUDY_DATABASE_URL",
        "mock": None,  # English keeps its dedicated, richer mock implementation
    },
    "fr": {
        "code": "fr",
        "name_ko": "프랑스어",
        "name_en": "French",
        "service_name_ko": "프랑스어 공부",
        "db_filename": "french_study.db",
        "db_env": "FRENCH_STUDY_DATABASE_URL",
        "mock": {
            "opening": "Bonjour{name}, bienvenue ! Je suis {role} ici, à {place}. Comment puis-je vous aider aujourd'hui ?",
            "opening_exprs": [
                ("Bonjour ! Excusez-moi, pourriez-vous m'aider ?", "안녕하세요! 실례지만 좀 도와주실 수 있나요?", "기본 정중 표현"),
                ("Bonjour, j'aurais une petite question, s'il vous plaît.", "안녕하세요, 간단한 질문이 하나 있어요.", "부드러운 요청"),
                ("Est-ce que c'est bien ici qu'on peut se renseigner ?", "여기서 문의하면 되는 게 맞나요?", "원어민 회화체"),
                ("Désolé de vous déranger, j'ai besoin d'un renseignement.", "번거롭게 해 드려 죄송한데, 안내가 좀 필요해요.", "말문 열기 팁"),
            ],
            "turn1": "Bien sûr, avec plaisir ! Pourriez-vous me donner quelques détails de plus ?",
            "turn1_exprs": [
                ("Oui, je préférerais l'option la plus rapide, si possible.", "네, 가능하면 가장 빠른 방법으로 부탁드려요.", "선호 표현하기"),
                ("Pourriez-vous aussi me dire combien ça coûte ?", "비용이 얼마인지도 알려주실 수 있나요?", "정중한 추가 질문"),
                ("Qu'est-ce que vous me conseillez ?", "무엇을 추천해 주시겠어요?", "추천 요청하기"),
            ],
            "turn2": "Très bien, merci pour ces précisions ! Aucun problème. Vous désirez autre chose ?",
            "turn2_exprs": [
                ("Non, ce sera tout. Merci beaucoup !", "아니요, 그게 전부예요. 정말 감사합니다!", "깔끔한 마무리"),
                ("Est-ce que je pourrais avoir un reçu, s'il vous plaît ?", "영수증을 받을 수 있을까요?", "추가 요청하기"),
                ("Ça prendra combien de temps environ ?", "시간이 대략 얼마나 걸릴까요?", "시간 확인하기"),
            ],
            "turn3": "C'est fait ! Tout est réglé. N'hésitez pas si vous avez besoin d'autre chose !",
            "turn3_exprs": [
                ("Merci beaucoup pour votre aide ! Bonne journée.", "도와주셔서 정말 감사합니다! 좋은 하루 보내세요.", "따뜻한 감사 인사"),
                ("C'est très gentil, vous m'avez beaucoup aidé !", "정말 친절하세요, 큰 도움이 되었어요!", "원어민 감사 표현"),
                ("Une dernière question : où est la sortie ?", "마지막으로 하나만요, 출구가 어디인가요?", "마지막 질문"),
            ],
            "special": "Je suis vraiment désolé, mais il y a un imprévu ({cond}). Voulez-vous voir une autre option ?",
            "special_exprs": [
                ("Ah, je vois ! Quelles sont les autres options ?", "아, 그렇군요! 다른 선택지는 뭐가 있나요?", "대안 문의하기"),
                ("C'est dommage… Il y a un autre horaire ou une autre place ?", "아쉽네요… 다른 시간이나 자리는 있나요?", "시간/자리 변경 요청"),
                ("Pas de problème, que me conseillez-vous à la place ?", "괜찮아요, 대신 무엇을 추천하시나요?", "부드러운 대처"),
            ],
            "korean_input_examples": [
                "Excusez-moi, pourriez-vous m'aider, s'il vous plaît ?",
                "Bonjour ! J'aurais une petite question.",
            ],
            "short_examples": [
                "Excusez-moi, pourriez-vous m'aider avec {word} ?",
                "Je voudrais me renseigner sur {word}, s'il vous plaît.",
            ],
            "alt_prefixes": [
                ("En fait, {s}", "문장 앞에 'En fait'를 붙여 회화감을 살린 표현이에요.", "자연스러운 회화체"),
                ("Je voulais juste vous dire : {s}", "같은 뜻을 부드럽게 전달하는 표현이에요.", "부드러운 전달"),
            ],
        },
    },
    "ja": {
        "code": "ja",
        "name_ko": "일본어",
        "name_en": "Japanese",
        "service_name_ko": "일본어 공부",
        "db_filename": "japanese_study.db",
        "db_env": "JAPANESE_STUDY_DATABASE_URL",
        "mock": {
            "opening": "いらっしゃいませ{name}！{place}の{role}です。本日はどのようなご用件でしょうか？",
            "opening_exprs": [
                ("すみません、ちょっとお聞きしてもいいですか？", "실례합니다, 좀 여쭤봐도 될까요?", "기본 정중 표현"),
                ("こんにちは、少し手伝っていただけますか？", "안녕하세요, 조금 도와주실 수 있나요?", "부드러운 요청"),
                ("ここで聞けばいいですか？", "여기서 물어보면 되나요?", "원어민 회화체"),
                ("お忙しいところすみません、質問があります。", "바쁘신데 죄송해요, 질문이 있어요.", "말문 열기 팁"),
            ],
            "turn1": "かしこまりました、喜んでお手伝いします！もう少し詳しく教えていただけますか？",
            "turn1_exprs": [
                ("できれば一番早い方法でお願いします。", "가능하면 가장 빠른 방법으로 부탁드려요.", "선호 표현하기"),
                ("料金はいくらぐらいかかりますか？", "요금은 얼마 정도 드나요?", "정중한 추가 질문"),
                ("おすすめはどれですか？", "추천하시는 건 어느 거예요?", "추천 요청하기"),
            ],
            "turn2": "承知しました、教えていただきありがとうございます！問題ありません。ほかに何かございますか？",
            "turn2_exprs": [
                ("いいえ、それで大丈夫です。ありがとうございます！", "아니요, 그거면 됐어요. 감사합니다!", "깔끔한 마무리"),
                ("領収書もいただけますか？", "영수증도 받을 수 있을까요?", "추가 요청하기"),
                ("どのくらい時間がかかりますか？", "시간이 얼마나 걸리나요?", "시간 확인하기"),
            ],
            "turn3": "すべて完了しました！ほかにお手伝いできることがあれば、いつでもお声がけください。",
            "turn3_exprs": [
                ("助かりました、ありがとうございます！良い一日を。", "도움이 됐어요, 감사합니다! 좋은 하루 되세요.", "따뜻한 감사 인사"),
                ("本当に親切にしていただいて、ありがとうございました。", "정말 친절하게 대해 주셔서 감사했습니다.", "원어민 감사 표현"),
                ("最後に一つだけ、出口はどこですか？", "마지막으로 하나만요, 출구는 어디예요?", "마지막 질문"),
            ],
            "special": "大変申し訳ございません、ただいま予想外の問題が発生しました（{cond}）。ほかの方法をご案内しましょうか？",
            "special_exprs": [
                ("そうなんですね。ほかにどんな選択肢がありますか？", "그렇군요. 다른 선택지는 뭐가 있나요?", "대안 문의하기"),
                ("残念ですね…別の時間や席はありますか？", "아쉽네요… 다른 시간이나 자리는 있나요?", "시간/자리 변경 요청"),
                ("大丈夫です。代わりにおすすめはありますか？", "괜찮아요. 대신 추천해 주실 게 있나요?", "부드러운 대처"),
            ],
            "korean_input_examples": [
                "すみません、ちょっと手伝っていただけますか？",
                "こんにちは！少しお聞きしたいことがあります。",
            ],
            "short_examples": [
                "すみません、{word}について教えていただけますか？",
                "{word}のことでお聞きしたいのですが。",
            ],
            "alt_prefixes": [
                ("実は、{s}", "문장 앞에 '実は'를 붙여 회화감을 살린 표현이에요.", "자연스러운 회화체"),
                ("ちなみに、{s}", "같은 뜻을 부드럽게 덧붙여 전달하는 표현이에요.", "부드러운 전달"),
            ],
        },
    },
    "es": {
        "code": "es",
        "name_ko": "스페인어",
        "name_en": "Spanish",
        "service_name_ko": "스페인어 공부",
        "db_filename": "spanish_study.db",
        "db_env": "SPANISH_STUDY_DATABASE_URL",
        "mock": {
            "opening": "¡Hola{name}, bienvenido! Soy {role} aquí en {place}. ¿En qué puedo ayudarle hoy?",
            "opening_exprs": [
                ("¡Hola! Disculpe, ¿me podría ayudar?", "안녕하세요! 실례지만 좀 도와주실 수 있나요?", "기본 정중 표현"),
                ("Hola, quería hacerle una pregunta, por favor.", "안녕하세요, 질문 하나 드리고 싶어요.", "부드러운 요청"),
                ("¿Es aquí donde puedo preguntar sobre esto?", "이건 여기서 물어보면 되나요?", "원어민 회화체"),
                ("Perdone la molestia, necesito un poco de información.", "번거롭게 해 드려 죄송한데, 안내가 좀 필요해요.", "말문 열기 팁"),
            ],
            "turn1": "¡Claro, con mucho gusto! ¿Me podría dar algunos detalles más?",
            "turn1_exprs": [
                ("Sí, preferiría la opción más rápida, si es posible.", "네, 가능하면 가장 빠른 방법으로 부탁드려요.", "선호 표현하기"),
                ("¿Me podría decir también cuánto cuesta?", "비용이 얼마인지도 알려주실 수 있나요?", "정중한 추가 질문"),
                ("¿Qué me recomienda?", "무엇을 추천해 주시겠어요?", "추천 요청하기"),
            ],
            "turn2": "Perfecto, ¡gracias por avisarme! No hay ningún problema. ¿Necesita algo más?",
            "turn2_exprs": [
                ("No, eso es todo. ¡Muchas gracias!", "아니요, 그게 전부예요. 정말 감사합니다!", "깔끔한 마무리"),
                ("¿Me podría dar un recibo, por favor?", "영수증을 받을 수 있을까요?", "추가 요청하기"),
                ("¿Cuánto tiempo tardará más o menos?", "시간이 대략 얼마나 걸릴까요?", "시간 확인하기"),
            ],
            "turn3": "¡Listo! Todo está arreglado. Si necesita algo más, no dude en decírmelo.",
            "turn3_exprs": [
                ("¡Muchas gracias por su ayuda! Que tenga un buen día.", "도와주셔서 정말 감사합니다! 좋은 하루 보내세요.", "따뜻한 감사 인사"),
                ("Muy amable, ¡me ha ayudado mucho!", "정말 친절하세요, 큰 도움이 되었어요!", "원어민 감사 표현"),
                ("Una última pregunta: ¿dónde está la salida?", "마지막으로 하나만요, 출구가 어디인가요?", "마지막 질문"),
            ],
            "special": "Lo siento mucho, pero acaba de surgir un imprevisto ({cond}). ¿Le gustaría ver otra opción?",
            "special_exprs": [
                ("Ah, ya veo. ¿Qué otras opciones hay?", "아, 그렇군요. 다른 선택지는 뭐가 있나요?", "대안 문의하기"),
                ("Qué pena… ¿Hay otro horario u otro sitio?", "아쉽네요… 다른 시간이나 자리는 있나요?", "시간/자리 변경 요청"),
                ("No pasa nada, ¿qué me recomienda en su lugar?", "괜찮아요, 대신 무엇을 추천하시나요?", "부드러운 대처"),
            ],
            "korean_input_examples": [
                "Disculpe, ¿me podría ayudar, por favor?",
                "¡Hola! Tengo una pregunta rápida.",
            ],
            "short_examples": [
                "Disculpe, ¿me podría ayudar con {word}?",
                "Quería preguntar sobre {word}, por favor.",
            ],
            "alt_prefixes": [
                ("En realidad, {s}", "문장 앞에 'En realidad'를 붙여 회화감을 살린 표현이에요.", "자연스러운 회화체"),
                ("Solo quería comentarle que {s}", "같은 뜻을 부드럽게 전달하는 표현이에요.", "부드러운 전달"),
            ],
        },
    },
}


def get_language_profile(lang: str) -> dict[str, Any]:
    return LANGUAGE_PROFILES.get((lang or "en").strip().lower(), LANGUAGE_PROFILES["en"])


def _expr_list(items: list[tuple[str, str, str]]) -> list[dict[str, str]]:
    return [{"en": t, "ko": ko, "nuance": n} for t, ko, n in items]


def localize_situation_text(value: Any, profile: dict[str, Any]) -> Any:
    """Replace '영어' in Korean scenario descriptions with the target language name."""
    if profile["code"] == "en" or not isinstance(value, str):
        return value
    return value.replace("영어", profile["name_ko"])


def localize_locations(locations: list[dict[str, Any]], profile: dict[str, Any]) -> list[dict[str, Any]]:
    if profile["code"] == "en":
        return locations
    out: list[dict[str, Any]] = []
    for loc in locations:
        new_loc = dict(loc)
        new_loc["situations"] = [
            {k: localize_situation_text(v, profile) for k, v in sit.items()}
            for sit in loc.get("situations", [])
        ]
        out.append(new_loc)
    return out


def build_mock_opening_localized(
    profile: dict[str, Any], location_name_en: str, partner_role: str, learner_name: str = ""
) -> dict[str, Any]:
    m = profile["mock"]
    name_part = f" {learner_name}" if learner_name else ""
    if profile["code"] == "ja":
        name_part = f"、{learner_name}様" if learner_name else ""
    reply = m["opening"].format(name=name_part, role=partner_role, place=location_name_en)
    ko = (
        f"안녕하세요{f' {learner_name}님' if learner_name else ''}, 어서 오세요! "
        f"{location_name_en}의 {partner_role}입니다. 오늘 어떤 도움이 필요하신가요?"
    )
    exprs = _expr_list(m["opening_exprs"])
    return {
        "reply": reply,
        "korean_translation": ko,
        "suggested_replies": [e["en"] for e in exprs[:3]],
        "recommended_expressions": exprs,
    }


def build_mock_turn_reply_localized(
    profile: dict[str, Any], turn_number: int, special_condition: str = ""
) -> dict[str, Any]:
    m = profile["mock"]
    if special_condition:
        reply = m["special"].format(cond=special_condition)
        ko = f"정말 죄송하지만 예상치 못한 상황이 생겼습니다({special_condition}). 대신 다른 대안을 살펴보실래요?"
        exprs = _expr_list(m["special_exprs"])
    elif turn_number <= 1:
        reply, exprs = m["turn1"], _expr_list(m["turn1_exprs"])
        ko = "물론이죠, 기꺼이 도와드리겠습니다! 조금만 더 자세히 말씀해 주시겠어요?"
    elif turn_number == 2:
        reply, exprs = m["turn2"], _expr_list(m["turn2_exprs"])
        ko = "알겠습니다, 말씀해 주셔서 감사해요! 전혀 문제없습니다. 추가로 필요하신 게 있으신가요?"
    else:
        reply, exprs = m["turn3"], _expr_list(m["turn3_exprs"])
        ko = "모두 완료되었습니다! 추가로 도와드릴 일이 있으면 언제든 말씀해 주세요!"
    return {
        "reply": reply,
        "korean_translation": ko,
        "suggested_replies": [e["en"] for e in exprs[:3]],
        "recommended_expressions": exprs,
    }


def evaluate_mock_localized(
    profile: dict[str, Any], user_message: str, location_name_en: str, contains_korean: bool
) -> dict[str, Any]:
    m = profile["mock"]
    lang_ko = profile["name_ko"]
    raw = (user_message or "").strip()
    if contains_korean:
        return {
            "is_natural": False,
            "detected_issue_ko": f"한국어 입력 → 자연스러운 {lang_ko} 회화 예시",
            "natural_examples": list(m["korean_input_examples"]),
            "explanation_ko": f"한국어로 입력해 주셨어요! 위 {lang_ko} 예시문처럼 정중하게 말문을 열면 현지에서 바로 통합니다.",
            "praise_ko": "",
        }

    tokens = raw.split()
    is_spaced_language = profile["code"] != "ja"
    too_short = (len(tokens) <= 1 and len(raw) <= 12) if is_spaced_language else len(raw) <= 2
    if raw and too_short:
        word = raw.rstrip(".!?。！？")
        return {
            "is_natural": False,
            "detected_issue_ko": "완전한 문장으로 말해 보기",
            "natural_examples": [tpl.format(word=word) for tpl in m["short_examples"]],
            "explanation_ko": f"단어만 짧게 말하기보다 완전한 {lang_ko} 문장으로 말하면 훨씬 자연스럽습니다.",
            "praise_ko": "",
        }

    core = raw.rstrip(".!?。！？").strip()
    if is_spaced_language and len(core) > 1:
        core_lower = core[0].lower() + core[1:]
    else:
        core_lower = core
    end_mark = "。" if profile["code"] == "ja" else "."
    alt_exprs = [
        {"en": f"{tpl.format(s=core_lower)}{end_mark}", "ko": ko, "nuance": nuance}
        for tpl, ko, nuance in m["alt_prefixes"]
    ]
    return {
        "is_natural": True,
        "detected_issue_ko": "",
        "natural_examples": [],
        "explanation_ko": "",
        "praise_ko": f"{location_name_en} 상황에 딱 맞는 자연스러운 {lang_ko} 문장입니다!",
        "alternative_expressions": alt_exprs,
    }
