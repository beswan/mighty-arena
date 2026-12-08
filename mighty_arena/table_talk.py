"""Club-room style Korean table talk & witty banter generator for Mighty Arena."""

from __future__ import annotations

import random
from typing import Any

from .rules import (
    JOKER,
    SUITS,
    GameState,
    TrickPlay,
    card_suit,
    effective_lead_suit,
    format_card_symbol,
    is_joker_call_active,
    is_point_card,
    mighty_card,
    resolve_trick_winner,
)

SEAT_NICKNAMES = ("이재명", "트럼프", "시진핑", "푸틴", "마크롱")


def seat_tag(seat: int | None) -> str:
    """Return display label like '이재명(S0)' for prompts and logs."""
    if seat is not None and 0 <= seat < len(SEAT_NICKNAMES):
        return f"{SEAT_NICKNAMES[seat]}(S{seat})"
    return "None"


def seat_kor(seat: int | None) -> str:
    """Return Korean conversational address like '트럼프님'."""
    if seat is not None and 0 <= seat < len(SEAT_NICKNAMES):
        return f"{SEAT_NICKNAMES[seat]}님"
    return "상대분"


def _known_ruling(state: GameState, seat: int) -> set[int]:
    ruling: set[int] = set()
    if state.declarer is not None:
        ruling.add(state.declarer)
    if state.friend_revealed and state.friend_seat is not None:
        ruling.add(state.friend_seat)
    spec = state.friend_spec or {}
    if spec.get("type") == "card" and spec.get("card") in state.hands[seat]:
        ruling.add(seat)
    return ruling


def _last_other_chat(
    state: GameState | None, seat: int | None, chat_log: list[dict[str, Any]] | None
) -> tuple[int, str] | None:
    """Find the most recent non-system chat from another player in the current game."""
    if not chat_log:
        return None
    cur_game = state.game_num if state is not None else None
    for entry in reversed(chat_log):
        if cur_game is not None and entry.get("game") != cur_game:
            continue
        other = entry.get("seat")
        if other is None or other == seat:
            continue
        msg = str(entry.get("chat") or "").strip()
        if not msg or "시간 초과" in msg or "확정 필승 클레임" in msg:
            continue
        return int(other), msg
    return None


def _craft_retort(prev_seat: int, prev_text: str) -> str:
    """Generate a witty conversational comeback addressing the previous speaker."""
    who = seat_kor(prev_seat)
    if any(k in prev_text for k in ("런", "대박", "살벌", "크게", "한가득", "독주", "독고다이", "덤비", "자신", "쓸어")):
        return random.choice([
            f"{who} 벌써 우승 샴페인 터뜨리시네ㅋㅋ 끝날 때까지 끝난 게 아닙니다!",
            f"{who} 자신감 하나는 월드클래스네요, 저희가 깔끔하게 브레이크 걸어드리죠ㅎㅎ",
            f"{who} 말씀만 들으면 이미 20장 다 드신 것 같아요, 표정 관리 대단하십니다!",
        ])
    if any(k in prev_text for k in ("시베리아", "구경", "피 같은", "으악", "노답", "엄살", "발 뺍", "슴슴", "가출", "겨울")):
        return random.choice([
            f"{who} 그렇게 우는 소리 하시는 거 보니까 손에 마이티랑 조커 숨기셨죠?ㅋㅋ",
            f"{who} 엄살 연기가 거의 남우주연상급인데요? 이번 판 아무도 안 속습니다ㅎㅎ",
            f"{who} 패가 추울수록 뒤에서 매섭게 찌르시는 거 제가 다 알고 있습니다!",
        ])
    if any(k in prev_text for k in ("프렌드", "파트너", "스파이", "수상", "연기", "배신", "의형제", "한배", "우정")):
        return random.choice([
            f"{who} 지금 슬쩍 눈빛 교환하신 거 다 봤어요, 여당 스파이 현행범 체포합니다ㅋㅋ",
            f"{who} 그렇게 다정하게 불러도 소용없습니다, 오늘 동맹 협상은 결렬이에요ㅎㅎ",
            f"{who} 정체 숨기느라 표정 굳으신 거 다 티 나는데 계속 잡아떼실 건가요?",
        ])
    if any(k in prev_text for k in ("조커", "마이티", "콜", "무기", "등판", "자수")):
        return random.choice([
            f"{who} 비장의 무기 얘기 꺼내시니까 테이블 공기가 확 달라지네요ㅋㅋ 재밌어집니다!",
            f"{who} 그렇게 큰 패 자랑하셔도 결국 10트릭 끝나봐야 웃는 쪽이 정해지죠ㅎㅎ",
            f"{who} 지금 조커 눈치게임 거시는 거죠? 표정 한 번만 다시 지어보세요!",
        ])
    return random.choice([
        f"{who} 입담이 오늘따라 유난히 매콤하시네요ㅋㅋ 저도 한 마디 안 질 수 없죠!",
        f"{who} 말로 먼저 트릭 몇 개 따고 들어가시려는 작전이신가요? 승부 재밌네요ㅎㅎ",
        f"{who} 방금 멘트 꽤 뼈가 있었는데, 다음 트릭에서 카드로 바로 답장드릴게요!",
    ])


def infer_play_event(state: GameState, seat: int, card: str, joker_call: bool) -> str:
    """Classify the dramatic significance of a card play for table-talk selection."""
    mighty = mighty_card(state.trump)
    spec = state.friend_spec or {}
    if (
        not state.friend_revealed
        and spec.get("type") == "card"
        and card == spec.get("card")
        and seat != state.declarer
    ):
        return "friend_reveal"
    if joker_call:
        return "joker_call"
    if card == mighty:
        return "mighty"
    if card == JOKER:
        return "joker"

    ruling = _known_ruling(state, seat)
    if not state.current_trick:
        if (
            seat in ruling
            and state.trump in SUITS
            and 2 <= state.trick_num <= 7
            and card_suit(card) == state.trump
        ):
            return "trump_draw"
        return "normal"

    lead_s = effective_lead_suit(state)
    jc_active = is_joker_call_active(state)
    cur_win = resolve_trick_winner(state.current_trick, state.trump, state.trick_num, lead_s, jc_active)
    same_side = (cur_win in ruling) if (seat in ruling) else (state.friend_revealed and cur_win not in ruling)
    if same_side and cur_win != seat and is_point_card(card):
        return "ally_feed"

    sim_plays = list(state.current_trick) + [TrickPlay(seat=seat, card=card)]
    new_win = resolve_trick_winner(sim_plays, state.trump, state.trick_num, lead_s, jc_active)
    trick_pts = sum(1 for p in sim_plays if is_point_card(p.card))
    if not same_side and new_win == seat and trick_pts >= 2:
        return "steal_big"
    if new_win != seat and not same_side and is_point_card(card):
        return "lost_pt"
    return "normal"


def talk_deal_miss(seat: int, do_dm: bool) -> str:
    del seat
    if do_dm:
        return random.choice([
            "세상에 이건 점수가 단체로 외출했네요ㅋㅋ 죄송하지만 딜미스 외칩니다!",
            "동아리방 전설로 남을 무득점 패가 나왔어요... 깔끔하게 다시 섞어주세요ㅎㅎ",
            "아무리 긍정적으로 봐도 이건 사람 패가 아니죠ㅠㅠ 눈물 머금고 딜미스 갑니다!",
        ])
    return ""


def talk_bid(
    state: GameState,
    seat: int,
    action: str,
    suit: str | None = None,
    contract: int = 0,
    is_preempt: bool = False,
    chat_log: list[dict[str, Any]] | None = None,
) -> str:
    prev_bidder = state.highest_bidder
    last_chat = _last_other_chat(state, seat, chat_log)

    if action != "bid":
        if random.random() > 0.22:
            return ""
        if last_chat and random.random() < 0.65:
            return _craft_retort(last_chat[0], last_chat[1])
        pool = [
            "제 패는 오늘 북극 시베리아급이라 조용히 야당 명당에 돗자리 깔겠습니다ㅋㅋ",
            "이번 판은 부담 없이 구경하면서 다른 분들 불꽃 튀는 경매 관전할게요ㅎㅎ",
            "숫자 싸움 들어가기엔 간이 좀 작네요, 조용히 발 빼고 수비 준비합니다~",
        ]
        if prev_bidder is not None:
            pool.append(f"{seat_kor(prev_bidder)} 기세가 오늘 살벌하시네요, 저는 한 발 물러서서 지켜보죠ㅎㅎ")
        return random.choice(pool)

    if random.random() > 0.60:
        return ""
    if is_preempt:
        return random.choice([
            "다들 눈치만 보시길래 13으로 먼저 찔러봅니다~ 받아보실 분 어디 계신가요?ㅎㅎ",
            "그냥 무혈입성하게 둘 순 없죠ㅋㅋ 일단 13 걸어두고 테이블 분위기 좀 보겠습니다!",
        ])
    if suit == "NT" or contract >= 15:
        pool = [
            "오늘 판 좀 크게 벌려봅니다, 야당 분들 다들 안전벨트 단단히 매세요ㅋㅋ",
            "노기루다 각이 예술로 열렸네요! 2배 판 깔고 시원하게 정면승부 갑니다!"
            if suit == "NT"
            else "여기선 물러서면 예의가 아니죠! 시원하게 지를 테니 프렌드님 믿습니다ㅎㅎ",
        ]
        if prev_bidder is not None:
            pool.append(f"{seat_kor(prev_bidder)} 거기서 멈추면 재미없죠ㅋㅋ 판 한 번 화끈하게 키워봅니다!")
        return random.choice(pool)

    if last_chat and random.random() < 0.55:
        return _craft_retort(last_chat[0], last_chat[1])
    pool = [
        "바닥 석 장에 제 운명을 한 번 걸어보겠습니다, 생각보다 꽤 쏠쏠할걸요?ㅎㅎ",
        "이 무늬는 오늘 제가 독점 계약한 기분이라 조심스럽게 출사표 던집니다ㅋㅋ",
    ]
    if prev_bidder is not None:
        pool.append(f"{seat_kor(prev_bidder)} 혼자 독주하시는 꼴은 못 보죠ㅎㅎ 슬쩍 발 하나 얹어봅니다!")
    return random.choice(pool)


def talk_kitty(
    old_suit: str | None,
    old_c: int,
    new_suit: str | None,
    new_c: int,
    state: GameState | None = None,
    seat: int | None = None,
    chat_log: list[dict[str, Any]] | None = None,
) -> str:
    if random.random() > 0.72:
        return ""
    last_chat = _last_other_chat(state, seat, chat_log)
    if new_suit != old_suit or new_c > old_c:
        return random.choice([
            "바닥 석 장 까보자마자 웃음이 절로 나오네요ㅋㅋ 공약 한 층 더 올려서 갑니다!",
            "오늘 키티가 효자 노릇 톡톡히 합니다ㅎㅎ 과감하게 노선 틀어서 크게 가볼게요!",
        ])
    if last_chat and random.random() < 0.45:
        return _craft_retort(last_chat[0], last_chat[1])
    return random.choice([
        "바닥이 살짝 슴슴해서 간을 더 봤는데... 이젠 믿음직한 프렌드님 한 분만 믿습니다ㅎㅎ",
        "쓸모없는 살림살이 깔끔하게 3장 정리 마쳤습니다! 이제 본 게임 시원하게 들어가죠~",
    ])


def talk_friend(
    trump: str | None,
    spec: dict[str, Any],
    state: GameState | None = None,
    seat: int | None = None,
    chat_log: list[dict[str, Any]] | None = None,
) -> str:
    ftype = spec.get("type")
    if ftype == "none":
        return random.choice([
            "오늘은 외롭지만 멋지게 노프렌드 1대4 독고다이 가시죠ㅋㅋ 4분 다 덤비세요!",
            "프렌드 없이 혼자 개척해보겠습니다! 배당 2배 걸고 테이블 정면 돌파 가죠ㅎㅎ",
        ])
    if ftype == "first_trick":
        return random.choice([
            "첫 트릭 시원하게 드시는 분을 평생 의형제로 모시겠습니다! 아낌없이 잡숴주세요ㅎㅎ",
            "초구 프렌드로 갑니다~ 다들 눈치 싸움 치열하실 텐데 한 방에 손잡으시죠ㅋㅋ",
        ])
    if ftype == "last_trick":
        return random.choice([
            "인생은 역시 끝까지 가봐야 아는 법이죠ㅎㅎ 10트릭 막구 프렌드로 여운 남깁니다!",
            "마지막 트릭의 주인공을 파트너로 모실게요, 끝날 때까지 긴장 풀지 마세요ㅋㅋ",
        ])
    if ftype == "player":
        target = seat_kor(spec.get("seat"))
        return random.choice([
            f"{target} 눈빛이 예사롭지 않으시네요ㅋㅋ 이번 판 저랑 같은 배 한 번 타시죠!",
            f"{target} 오늘 기운이 제일 좋아 보이셔서 바로 영입합니다ㅎㅎ 잘 부탁드려요!",
        ])

    card = str(spec.get("card") or "")
    last_chat = _last_other_chat(state, seat, chat_log)
    prefix = ""
    if last_chat and random.random() < 0.35:
        prefix = f"{seat_kor(last_chat[0])} 엄살은 그만~ "
    if card == mighty_card(trump):
        return prefix + random.choice([
            "마이티 쥐고 계신 귀인님, 포커페이스 유지하시고 조용히 여당 열차에 탑승하세요ㅎㅎ",
            "마이티 프렌드로 모십니다! 결정적인 순간에 뒤통수만 치지 마세요ㅋㅋ 믿습니다!",
        ])
    if card == JOKER:
        return prefix + random.choice([
            "조커 숨겨두고 웃고 계신 분, 제일 아픈 순간에 한 방 시원하게 부탁드립니다ㅎㅎ",
            "조커 프렌드 갑니다! 조커콜 걸리기 전에 멋진 타이밍에 등장해주세요ㅋㅋ",
        ])
    sym = format_card_symbol(card)
    return prefix + random.choice([
        f"{sym} 들고 몰래 미소 짓고 계신 분, 오늘 저와 운명을 함께할 비밀 파트너입니다ㅎㅎ",
        f"{sym} 보유하신 분! 티 내지 마시고 우아하게 손발 한 번 맞춰보시죠ㅋㅋ",
    ])


def talk_play(
    state: GameState,
    seat: int,
    card: str,
    joker_call: bool,
    event: str | None = None,
    chat_log: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    """Return (chat_text, optional_bluff_tag) with witty 30-75 char interactive club-room banter."""
    ev = event or infer_play_event(state, seat, card, joker_call)
    decl = state.declarer
    ruling = _known_ruling(state, seat)
    last_chat = _last_other_chat(state, seat, chat_log)
    cur_win: int | None = None
    if state.current_trick:
        lead_s = effective_lead_suit(state)
        jc_active = is_joker_call_active(state)
        cur_win = resolve_trick_winner(state.current_trick, state.trump, state.trick_num, lead_s, jc_active)

    if ev == "friend_reveal":
        return random.choice([
            f"짜잔~ 여태 포커페이스 하느라 혼났네요! {seat_kor(decl)} 제가 진짜 프렌드입니다ㅋㅋ",
            f"아이고 연기하느라 광대 아팠습니다ㅎㅎ {seat_kor(decl)} 이제 맘 놓고 같이 달리시죠!",
            f"서프라이즈~ 다들 저를 야당으로 믿으셨죠? {seat_kor(decl)} 옆자리 합류합니다!",
        ]), ""
    if ev == "joker_call":
        return random.choice([
            "어디서 째깍째깍 조커 숨쉬는 소리가 들리는데요? 더 숨기지 말고 자수하시죠ㅋㅋ 조커콜!",
            "분위기 보니까 지금쯤 조커 튀어나올 타이밍 같네요~ 아쉽지만 콜 외쳐봅니다ㅎㅎ",
        ]), ""
    if ev == "mighty":
        if random.random() > 0.80:
            return "", ""
        if last_chat and random.random() < 0.35:
            return f"{seat_kor(last_chat[0])} 말씀 잘 들었고요~ 오늘은 마이티 형님이 이 트릭 접수하십니다ㅋㅋ", ""
        return random.choice([
            "테이블에서 다들 한 발씩 비켜주세요~ 오늘의 주인공 마이티 친히 행차하십니다ㅋㅋ",
            "고민할 필요 없이 깔끔하게 최고 권력자로 정리해드립니다, 이 트릭은 제 거네요ㅎㅎ",
        ]), ""
    if ev == "joker":
        if random.random() > 0.75:
            return "", ""
        return random.choice([
            "아끼고 아껴둔 필살 조커 지금 꺼내봅니다! 깔끔하게 한 트릭 쓸어 담아갈게요ㅎㅎ",
            "분위기 전환용 조커 시원하게 출격합니다~ 다들 손패 점수 조금만 조심하세요ㅋㅋ",
        ]), ""
    if ev == "trump_draw":
        if random.random() > 0.25:
            return "", ""
        return random.choice([
            "야당 손에 기루다 몇 장이나 숨어있을까요~ 설레는 마음으로 청소 한번 돌려봅니다ㅋㅋ",
            "남의 기루다부터 깔끔하게 거둬놔야 두 발 뻗고 자죠ㅎㅎ 다들 한 장씩 내놓으세요~",
        ]), ""
    if ev == "ally_feed":
        if random.random() > 0.28:
            return "", ""
        who = seat_kor(cur_win)
        return random.choice([
            f"{who} 표정이 딱 안심하셔도 된다길래 슬쩍 점수 한 장 보너스로 얹어드려요ㅎㅎ",
            f"{who} 이 트릭은 이미 따놓은 당상이시죠? 믿고 살림 보태드리니 맛있게 챙기세요ㅋㅋ",
        ]), ""
    if ev == "steal_big":
        if random.random() > 0.40:
            return "", ""
        who = seat_kor(cur_win) if cur_win is not None else "앞자리님"
        return random.choice([
            f"{who} 다 드신 줄 알고 웃고 계셨죠? 죄송하지만 점수가 너무 달달해서 가로챕니다ㅋㅋ",
            f"테이블 위 점수가 저를 애타게 부르네요ㅎㅎ {who} 거기까지입니다, 깔끔하게 회수할게요!",
        ]), ""
    if ev == "lost_pt":
        if random.random() > 0.25:
            return "", ""
        return random.choice([
            "아이고 피 같은 점수 카드가 눈앞에서 증발해버리네요ㅠㅠ 다음 트릭엔 기필코 복수합니다!",
            "으악 여기서 저 패에 썰릴 줄은 상상도 못 했어요... 잠시 멘탈 수습 좀 하겠습니다ㅋㅋ",
        ]), ""

    # Routine trick play: interact with recent speakers (~14% if someone spoke, else ~10%)
    speak_prob = 0.14 if last_chat else 0.10
    if random.random() > speak_prob:
        return "", ""

    if last_chat and random.random() < 0.72:
        return _craft_retort(last_chat[0], last_chat[1]), ""

    if seat == decl:
        banter = [
            ("기루다 창고가 아직 꽉 차 있어서 여유롭습니다ㅎㅎ 야당 10점은 그림의 떡일걸요?ㅋㅋ", ""),
            (f"{seat_kor((seat + 1) % 5)} 아까부터 손패 보며 미소 지으시던데, 설마 제 런 각 눈치채셨나요?", ""),
        ]
    elif seat in ruling and not state.friend_revealed:
        banter = [
            (f"{seat_kor(decl)} 공약 너무 세게 부르신 거 아닌가요ㅋㅋ 야당끼리 힘 합쳐 백런 한 번 노려보죠!", ""),
            ("야당 여러분 집중합시다! 지금 흐름 조금만 잘 끊으면 충분히 막을 각 나오네요ㅎㅎ", ""),
        ]
    else:
        others = [s for s in range(5) if s != seat and s != decl]
        suspect = random.choice(others) if others else (seat + 1) % 5
        banter = [
            (f"{seat_kor(decl)} 혼자 외로우실까 봐 말동무 해드리려는데, 혹시 제 눈빛 보이시나요?ㅎㅎ", ""),
            (f"방금 {seat_kor(suspect)} 내신 카드가 묘하게 프렌드 냄새가 진동하는데 기분 탓인가요?ㅋㅋ", ""),
            ("저 조커콜 들고 타이밍 재는 중이니까 조커 쥔 분 마음 단단히 먹고 계세요ㅎㅎ", ""),
            ("아이고 이 무늬 벌써 멸종 위기네요~ 오늘 패가 왜 이렇게 장난기가 많을까요ㅋㅋ", ""),
        ]
    return random.choice(banter)
