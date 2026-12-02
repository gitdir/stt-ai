import json
import time
import urllib.request


class QwenService:
    def __init__(self):
        self.url = "http://127.0.0.1:11434/api/chat"
        self.model = "qwen3.5:9b"

    # ============================================================
    # Ollama 기본 요청
    # ============================================================
    def _request_ollama(
        self,
        payload: dict,
    ) -> dict:
        request_data = json.dumps(
            payload,
            ensure_ascii=False,
        ).encode("utf-8")

        request = urllib.request.Request(
            self.url,
            data=request_data,
            headers={
                "Content-Type": "application/json",
            },
            method="POST",
        )

        with urllib.request.urlopen(
            request,
            timeout=300,
        ) as response:
            raw_response = (
                response.read().decode("utf-8")
            )

        try:
            response_data = json.loads(
                raw_response
            )

        except json.JSONDecodeError as error:
            raise RuntimeError(
                "Ollama 응답 JSON 파싱 실패: "
                f"{error}"
            )

        return response_data

    # ============================================================
    # JSON 응답 요청
    #
    # 상담 내용 분석에서만 사용한다.
    # 화자 판별에서는 사용하지 않는다.
    # ============================================================
    def _request_json(
        self,
        system_prompt: str,
        user_prompt: str,
        output_schema: dict,
    ) -> dict:
        payload = {
            "model": self.model,
            "stream": False,
            "think": False,
            "format": output_schema,
            "options": {
                "temperature": 0,
            },
            "messages": [
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": user_prompt,
                },
            ],
        }

        last_error = None

        for attempt in range(1, 4):
            try:
                response_data = (
                    self._request_ollama(
                        payload
                    )
                )

                content = (
                    response_data
                    .get("message", {})
                    .get("content", "")
                    .strip()
                )

                if not content:
                    raise RuntimeError(
                        "Qwen 응답 내용이 "
                        "비어 있습니다."
                    )

                try:
                    result = json.loads(
                        content
                    )

                except json.JSONDecodeError as error:
                    raise RuntimeError(
                        "Qwen content JSON "
                        "파싱 실패: "
                        f"{error} / "
                        f"content="
                        f"{content[:500]!r}"
                    )

                if not isinstance(
                    result,
                    dict,
                ):
                    raise RuntimeError(
                        "Qwen 분석 결과가 "
                        "JSON 객체가 아닙니다."
                    )

                return result

            except Exception as error:
                last_error = error

                print(
                    "[QWEN] 상담 분석 요청 실패 "
                    f"({attempt}/3): "
                    f"{error}"
                )

                if attempt < 3:
                    time.sleep(2)

        raise RuntimeError(
            "Qwen 상담 분석 요청 실패: "
            f"{last_error}"
        )

    # ============================================================
    # 화자 역할 판별
    # ============================================================
    def detect_speakers(
        self,
        dialogue: list,
    ) -> dict:
        """
        Pyannote가 분리한 화자의 역할을 판별한다.

        1화자는 Qwen 역할 판별을 생략한다.
        2화자는 Qwen으로 agent/customer를 판별한다.
        응답 형식 오류는 재시도하고, 최종 실패해도 전체 분석은 계속한다.
        """

        speakers = []
        for item in dialogue:
            speaker = str(
                item.get("speaker", "UNKNOWN")
            ).strip()
            if (
                speaker
                and speaker != "UNKNOWN"
                and speaker not in speakers
            ):
                speakers.append(speaker)

        if len(speakers) == 1:
            print(
                "[QWEN] 단일 화자 감지: "
                f"{speakers[0]}"
            )
            return {
                speakers[0]: "unknown",
            }

        if len(speakers) < 2:
            print("[QWEN] 유효한 화자를 찾지 못했습니다.")
            return {}

        speaker_0 = speakers[0]
        speaker_1 = speakers[1]

        dialogue_text = self.build_dialogue_text(dialogue)

        first_pattern = (
            f"{speaker_0}=agent,"
            f"{speaker_1}=customer"
        )
        second_pattern = (
            f"{speaker_0}=customer,"
            f"{speaker_1}=agent"
        )

        system_prompt = f"""
당신의 임무는 고객 상담 통화에서 두 화자의 역할만 판별하는 것입니다.

화자는 다음 두 명입니다.
{speaker_0}
{speaker_1}

역할:
agent = 상담원
customer = 고객

상담원은 일반적으로 상담 인사, 상품 설명, 고객 정보 확인,
가격 및 조건 안내, 주문/계약 절차 안내, 고객 질문에 대한 답변을 합니다.

고객은 일반적으로 상품 문의, 질문, 요구사항 전달,
동의 또는 거절, 구매 의사 표현, 불만 또는 요청을 합니다.

두 화자는 반드시 서로 다른 역할이어야 합니다.

응답은 반드시 다음 두 형식 중 하나만 사용하세요.

{first_pattern}

또는

{second_pattern}

설명하지 마세요.
상담 내용을 요약하지 마세요.
JSON을 사용하지 마세요.
Markdown을 사용하지 마세요.
다른 문장을 추가하지 마세요.
""".strip()

        user_prompt = f"""
다음 고객 상담 대화를 읽고 두 화자의 역할만 판별하세요.

{dialogue_text}

상담 내용을 요약하지 말고 반드시 지정된 한 줄 형식으로만 답하세요.
""".strip()

        payload = {
            "model": self.model,
            "stream": False,
            "think": False,
            "options": {
                "temperature": 0,
            },
            "messages": [
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": user_prompt,
                },
            ],
        }

        last_error = None

        for attempt in range(1, 4):
            content = ""

            try:
                response_data = self._request_ollama(payload)

                content = (
                    response_data
                    .get("message", {})
                    .get("content", "")
                    .strip()
                )

                if not content:
                    raise RuntimeError(
                        "화자 판별 응답이 비어 있습니다."
                    )

                print(
                    "[QWEN] 화자 판별 응답:",
                    repr(content),
                )

                normalized = (
                    content
                    .replace(" ", "")
                    .replace("\n", "")
                    .replace("\r", "")
                    .replace("`", "")
                )

                if first_pattern in normalized:
                    return {
                        speaker_0: "agent",
                        speaker_1: "customer",
                    }

                if second_pattern in normalized:
                    return {
                        speaker_0: "customer",
                        speaker_1: "agent",
                    }

                raise RuntimeError(
                    "화자 판별 응답 형식 오류: "
                    f"{content!r}"
                )

            except Exception as error:
                last_error = error

                print(
                    "[QWEN] 화자 판별 실패 "
                    f"({attempt}/3): {error}"
                )

                if attempt < 3:
                    if content:
                        payload["messages"].append({
                            "role": "assistant",
                            "content": content,
                        })

                    payload["messages"].append({
                        "role": "user",
                        "content": (
                            "방금 응답은 형식이 잘못되었습니다. "
                            "상담 내용을 요약하지 마세요. "
                            "반드시 아래 두 형식 중 하나만 "
                            "한 줄로 출력하세요.\n"
                            f"{first_pattern}\n"
                            f"{second_pattern}"
                        ),
                    })

                    time.sleep(2)

        print(
            "[QWEN] 화자 역할 판별 최종 실패. "
            "unknown으로 계속 진행합니다: "
            f"{last_error}"
        )

        return {
            speaker_0: "unknown",
            speaker_1: "unknown",
        }


    # ============================================================
    # 화자 대화 보정
    # ============================================================
    def refine_dialogue(
        self,
        dialogue: list,
        mapping: dict,
    ) -> list:
        """
        Pyannote의 화자 분리 결과를 Qwen이 문맥으로 2차 보정한다.

        중요한 원칙:
        - 원문 텍스트를 수정/요약/추가하지 않는다.
        - 대화 블록의 순서를 변경하지 않는다.
        - 각 블록의 speaker/role만 필요할 때 교정한다.
        - Qwen 응답이 이상하면 원본 dialogue를 그대로 반환한다.
        """

        if not dialogue:
            return dialogue

        speakers = []
        for item in dialogue:
            speaker = str(
                item.get("speaker", "UNKNOWN")
            ).strip()
            if (
                speaker
                and speaker != "UNKNOWN"
                and speaker not in speakers
            ):
                speakers.append(speaker)

        if len(speakers) != 2:
            return self.apply_speaker_mapping(
                dialogue,
                mapping,
            )

        speaker_0 = speakers[0]
        speaker_1 = speakers[1]

        numbered_lines = []
        for index, item in enumerate(dialogue):
            text = str(
                item.get("text", "")
            ).strip()

            if not text:
                continue

            speaker = str(
                item.get("speaker", "UNKNOWN")
            ).strip()

            role = mapping.get(
                speaker,
                "unknown",
            )

            numbered_lines.append(
                f"{index}|{speaker}|{role}|{text}"
            )

        if not numbered_lines:
            return self.apply_speaker_mapping(
                dialogue,
                mapping,
            )

        system_prompt = f"""
당신은 고객 상담 통화의 화자 배정 오류만 교정하는 AI입니다.

화자는 정확히 두 명입니다.
{speaker_0}
{speaker_1}

역할:
agent = 상담원
customer = 고객

입력은 다음 형식입니다.
번호|현재 화자|현재 역할|원문

Pyannote 음성 화자분리 결과가 기본 기준입니다.
대부분의 화자 배정은 그대로 유지하세요.

전화 상담에서는 예/네/아/음 같은 짧은 맞장구와
화자 전환 직후의 짧은 발화가 앞뒤 화자에게 잘못 붙을 수 있습니다.
이런 '화자 경계' 주변을 특히 주의해서 확인하세요.

예를 들어 다음처럼 보일 수 있습니다.
고객: 이전 제품을 오래 사용했어요.
상담원: 예. 근데
고객: 그게 요즘 문제가 있어서요.

이 경우 '근데'가 다음 고객 발화의 시작일 가능성이 있지만,
현재 입력 블록의 원문을 분할하거나 이동할 수는 없습니다.
따라서 블록 전체 화자가 명백히 잘못된 경우에만 speaker를 변경하세요.
블록 안에 서로 다른 두 화자의 말이 섞였다고 판단되더라도
블록 전체를 억지로 다른 화자로 바꾸지 말고 현재 화자를 유지하세요.

문맥만으로 확신할 수 없는 예/네/아/음 등의 짧은 발화도
현재 화자를 그대로 유지하세요.
단순히 문장이 더 자연스럽다는 이유만으로 화자를 변경하지 마세요.

절대 원문을 수정하지 마세요.
절대 원문을 요약하지 마세요.
절대 문장을 추가하거나 삭제하지 마세요.
대화 순서를 변경하지 마세요.

각 입력 번호에 대해 화자만 출력하세요.
출력 형식은 반드시 아래와 같습니다.

0={speaker_0}
1={speaker_1}
2={speaker_0}

실제 번호와 화자는 입력에 맞게 출력하세요.
모든 입력 번호를 정확히 한 번씩 출력하세요.
설명, JSON, Markdown, 역할명(agent/customer)은 출력하지 마세요.
""".strip()

        user_prompt = (
            "다음 대화의 화자 배정만 보정하세요.\n\n"
            + "\n".join(numbered_lines)
        )

        payload = {
            "model": self.model,
            "stream": False,
            "think": False,
            "options": {
                "temperature": 0,
            },
            "messages": [
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": user_prompt,
                },
            ],
        }

        try:
            response_data = self._request_ollama(
                payload
            )

            content = (
                response_data
                .get("message", {})
                .get("content", "")
                .strip()
            )

            if not content:
                raise RuntimeError(
                    "화자 보정 응답이 비어 있습니다."
                )

            print(
                "[QWEN] 화자 보정 응답:",
                repr(content[:2000]),
            )

            assignments = {}

            for line in content.splitlines():
                line = line.strip()

                if not line or "=" not in line:
                    continue

                index_text, speaker = line.split(
                    "=",
                    1,
                )

                index_text = index_text.strip()
                speaker = speaker.strip()

                if not index_text.isdigit():
                    continue

                index = int(index_text)

                if speaker not in {
                    speaker_0,
                    speaker_1,
                }:
                    continue

                assignments[index] = speaker

            expected_indexes = {
                index
                for index, item in enumerate(dialogue)
                if str(item.get("text", "")).strip()
            }

            if set(assignments.keys()) != expected_indexes:
                raise RuntimeError(
                    "화자 보정 응답의 번호가 "
                    "입력 대화와 일치하지 않습니다."
                )

            refined = []

            for index, item in enumerate(dialogue):
                original_speaker = str(
                    item.get(
                        "speaker",
                        "UNKNOWN",
                    )
                )

                speaker = assignments.get(
                    index,
                    original_speaker,
                )

                refined.append({
                    "speaker": speaker,
                    "role": mapping.get(
                        speaker,
                        "unknown",
                    ),
                    "start": item.get(
                        "start",
                        0,
                    ),
                    "end": item.get(
                        "end",
                        0,
                    ),
                    "text": item.get(
                        "text",
                        "",
                    ),
                })

            return refined

        except Exception as error:
            print(
                "[QWEN] 화자 보정 실패. "
                "기존 화자 분리 결과를 사용합니다: "
                f"{error}"
            )

            return self.apply_speaker_mapping(
                dialogue,
                mapping,
            )


    # ============================================================
    # 상담 내용 분석
    # ============================================================
    def analyze(self, transcript: str, dialogue: list) -> dict:
        dialogue_text = self.build_dialogue_text(dialogue)

        system_prompt = """
당신은 고객 상담 통화 분석 AI입니다.

화자 역할:
agent = 상담원
customer = 고객

상담 내용을 분석하여 반드시 아래 7개 항목만 출력하세요.

SUMMARY=상담 핵심 요약
CATEGORY=상담 분류
SENTIMENT=고객 감정
KEYWORDS=키워드1|키워드2|키워드3
ISSUES=이슈1|이슈2|이슈3
FOLLOW_UP_REQUIRED=true 또는 false
FOLLOW_UP_REASON=후속 조치가 필요한 이유

중요 규칙:

1. 위 형식을 반드시 그대로 사용하세요.
2. 각 항목은 한 줄로 작성하세요.
3. 항목 이름을 변경하지 마세요.
4. Markdown을 사용하지 마세요.
5. 제목이나 설명을 추가하지 마세요.
6. JSON을 사용하지 마세요.
7. 상담 성공/실패 여부를 판단하지 마세요.
8. 계약 성공/실패 여부는 별도의 DB 데이터가 최종 기준입니다.
9. 현재 단계에서는 상담 내용 자체만 분석하세요.
10. 한국어로 작성하세요.
11. KEYWORDS와 ISSUES의 여러 값은 | 문자로 구분하세요.
12. FOLLOW_UP_REQUIRED는 반드시 true 또는 false만 사용하세요.
""".strip()

        user_prompt = f"""
다음 고객 상담 내용을 분석하세요.

[전체 상담 녹취]

{transcript}

[화자별 상담 대화]

{dialogue_text}

지정된 7개 항목만 출력하세요.
""".strip()

        payload = {
            "model": self.model,
            "stream": False,
            "think": False,
            "options": {
                "temperature": 0,
            },
            "messages": [
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": user_prompt,
                },
            ],
        }

        last_error = None

        for attempt in range(1, 4):
            try:
                response_data = self._request_ollama(
                    payload
                )

                content = (
                    response_data
                    .get("message", {})
                    .get("content", "")
                    .strip()
                )

                if not content:
                    raise RuntimeError(
                        "Qwen 상담 분석 응답이 비어 있습니다."
                    )

                print(
                    "[QWEN] 상담 분석 응답:",
                    repr(content[:1000]),
                )

                result = self._parse_analysis_text(
                    content
                )

                # 1차 분석문에서 구조화 필드가 제대로 나오지 않은 경우
                # 짧은 2차 Qwen 호출로 필요한 값만 추출한다.
                if (
                    not result.get("category")
                    or not result.get("keywords")
                ):
                    print(
                        "[QWEN] 구조화 필드 추가 추출 중..."
                    )

                    extracted = self.extract_analysis_fields(
                        result.get("summary", content)
                    )

                    result.update(
                        extracted
                    )

                return result

            except Exception as error:
                last_error = error

                print(
                    "[QWEN] 상담 분석 실패 "
                    f"({attempt}/3): {error}"
                )

                if attempt < 3:
                    time.sleep(2)

        raise RuntimeError(
            "Qwen 상담 분석 요청 실패: "
            f"{last_error}"
        )

    @staticmethod
    def _parse_analysis_text(content: str) -> dict:
        fields = {}

        valid_keys = {
            "SUMMARY",
            "CATEGORY",
            "SENTIMENT",
            "KEYWORDS",
            "ISSUES",
            "FOLLOW_UP_REQUIRED",
            "FOLLOW_UP_REASON",
        }

        for line in content.splitlines():
            line = line.strip()

            if not line or "=" not in line:
                continue

            key, value = line.split("=", 1)

            key = key.strip().upper()
            value = value.strip()

            if key in valid_keys:
                fields[key] = value

        # 지정한 형식을 Qwen이 정상적으로 지킨 경우
        if "SUMMARY" in fields:
            keywords = [
                item.strip()
                for item in fields.get(
                    "KEYWORDS",
                    ""
                ).split("|")
                if item.strip()
            ]

            issues = [
                item.strip()
                for item in fields.get(
                    "ISSUES",
                    ""
                ).split("|")
                if item.strip()
            ]

            follow_up_value = (
                fields.get(
                    "FOLLOW_UP_REQUIRED",
                    "false"
                )
                .strip()
                .lower()
            )

            return {
                "summary": fields.get(
                    "SUMMARY",
                    ""
                ),
                "category": fields.get(
                    "CATEGORY",
                    ""
                ),
                "sentiment": fields.get(
                    "SENTIMENT",
                    ""
                ),
                "keywords": keywords,
                "issues": issues,
                "follow_up_required": (
                    follow_up_value == "true"
                ),
                "follow_up_reason": fields.get(
                    "FOLLOW_UP_REASON",
                    ""
                ),
            }

        # Qwen이 지정 형식을 무시하고 일반 문장/Markdown으로
        # 응답하더라도 분석 결과 자체는 버리지 않는다.
        return {
            "summary": content.strip(),
            "category": "",
            "sentiment": "",
            "keywords": [],
            "issues": [],
            "follow_up_required": False,
            "follow_up_reason": "",
        }




    def extract_analysis_fields(
        self,
        analysis_text: str,
    ) -> dict:
        """
        1차 상담 분석문에서 검색/통계용 필드를 추출한다.
        """

        system_prompt = """
당신은 고객 상담 분석 결과에서 핵심 정보를 추출하는 AI입니다.

입력된 상담 분석문을 읽고 반드시 아래 형식으로만 답하세요.

CATEGORY=상담 분류
SENTIMENT=고객 감정
KEYWORDS=키워드1|키워드2|키워드3
ISSUES=이슈1|이슈2|이슈3
FOLLOW_UP_REQUIRED=true 또는 false
FOLLOW_UP_REASON=후속 조치 이유

규칙:

1. 반드시 6줄만 출력하세요.
2. 항목 이름을 변경하지 마세요.
3. Markdown을 사용하지 마세요.
4. JSON을 사용하지 마세요.
5. 설명이나 인사말을 추가하지 마세요.
6. 여러 키워드와 이슈는 | 문자로 구분하세요.
7. FOLLOW_UP_REQUIRED는 true 또는 false만 사용하세요.
8. 상담 성공/실패 여부는 판단하지 마세요.
9. 한국어로 작성하세요.
""".strip()

        user_prompt = f"""
다음 상담 분석문에서 정보를 추출하세요.

{analysis_text}
""".strip()

        payload = {
            "model": self.model,
            "stream": False,
            "think": False,
            "options": {
                "temperature": 0,
            },
            "messages": [
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": user_prompt,
                },
            ],
        }

        response_data = self._request_ollama(
            payload
        )

        content = (
            response_data
            .get("message", {})
            .get("content", "")
            .strip()
        )

        if not content:
            raise RuntimeError(
                "Qwen 구조화 분석 응답이 비어 있습니다."
            )

        print(
            "[QWEN] 구조화 분석 응답:",
            repr(content),
        )

        fields = {}

        valid_keys = {
            "CATEGORY",
            "SENTIMENT",
            "KEYWORDS",
            "ISSUES",
            "FOLLOW_UP_REQUIRED",
            "FOLLOW_UP_REASON",
        }

        for line in content.splitlines():
            line = line.strip()

            if not line or "=" not in line:
                continue

            key, value = line.split("=", 1)

            key = key.strip().upper()
            value = value.strip()

            if key in valid_keys:
                fields[key] = value

        return {
            "category": fields.get(
                "CATEGORY",
                ""
            ),
            "sentiment": fields.get(
                "SENTIMENT",
                ""
            ),
            "keywords": [
                item.strip()
                for item in fields.get(
                    "KEYWORDS",
                    ""
                ).split("|")
                if item.strip()
            ],
            "issues": [
                item.strip()
                for item in fields.get(
                    "ISSUES",
                    ""
                ).split("|")
                if item.strip()
            ],
            "follow_up_required": (
                fields.get(
                    "FOLLOW_UP_REQUIRED",
                    "false"
                ).lower() == "true"
            ),
            "follow_up_reason": fields.get(
                "FOLLOW_UP_REASON",
                ""
            ),
        }



    # ============================================================
    # 화자 역할을 dialogue에 적용
    # ============================================================
    @staticmethod
    def apply_speaker_mapping(
        dialogue: list,
        mapping: dict,
    ) -> list:
        mapped_dialogue = []

        for item in dialogue:
            speaker = str(
                item.get(
                    "speaker",
                    "UNKNOWN",
                )
            )

            mapped_dialogue.append({
                "speaker":
                    speaker,

                "role":
                    mapping.get(
                        speaker,
                        "unknown",
                    ),

                "start":
                    item.get(
                        "start",
                        0,
                    ),

                "end":
                    item.get(
                        "end",
                        0,
                    ),

                "text":
                    item.get(
                        "text",
                        "",
                    ),
            })

        return mapped_dialogue

    # ============================================================
    # dialogue -> Qwen 전달용 텍스트
    # ============================================================
    @staticmethod
    def build_dialogue_text(
        dialogue: list,
    ) -> str:
        lines = []

        for item in dialogue:
            speaker = str(
                item.get(
                    "speaker",
                    "UNKNOWN",
                )
            )

            role = str(
                item.get(
                    "role",
                    "",
                )
            ).strip()

            text = str(
                item.get(
                    "text",
                    "",
                )
            ).strip()

            if not text:
                continue

            if role == "agent":
                lines.append(
                    f"{speaker} (상담원): "
                    f"{text}"
                )

            elif role == "customer":
                lines.append(
                    f"{speaker} (고객): "
                    f"{text}"
                )

            else:
                lines.append(
                    f"{speaker}: {text}"
                )

        return "\n".join(lines)