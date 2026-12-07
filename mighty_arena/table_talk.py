"""Club-room style Korean table talk & psychological bluffing generator for Mighty Arena."""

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
            "와 이건 사람 패가 아니네요ㅋㅋ 딜미스 갈게요!",
            "점수 카드가 가출했습니다... 다시 섞어주세요!",
            "마이티 신이 날 버렸네, 딜미스 선언합니다ㅠㅠ",
        ])
    if random.random() > 0.70:
        return ""
    return random.choice([
        "패가 좀 험하긴 한데 그냥 비벼볼게요!",
        "딜미스 치기엔 아까운 구석이 있어서 갑니다ㅎㅎ",
    ])


def talk_bid(
    state: GameState,
    seat: int,
    action: str,
    suit: str | None = None,
    contract: int = 0,
    is_preempt: bool = False,
) -> str:
    del seat
    prev = state.highest_bidder
    if action != "bid":
        if random.random() > 0.35:
            return ""
        pool = [
            "에이 손패가 시베리아네요, 구경갑니다~",
            "이번 판은 야당에서 꿀 좀 빨아야겠네요ㅋㅋ",
            "조용히 숨죽이고 있겠습니다ㅎㅎ",
        ]
        if prev is not None:
            pool.append(f"{seat_kor(prev)} 공약 살벌하네, 전 발 뺍니다~")
        return random.choice(pool)

    if random.random() > 0.85:
        return ""
    if is_preempt:
        return random.choice([
            "패는 별론데 그냥 못 보내드리죠~ 선제 13 찔러봅니다!",
            "일단 13으로 간 좀 볼게요ㅎㅎ",
        ])
    if suit == "NT" or contract >= 15:
        pool = [
            "오늘 판 크게 갑니다, 다들 꽉 잡으세요!",
            "노기루다 각 보입니다! 정면승부 가시죠ㅋㅋ" if suit == "NT" else "화끈하게 질러봅니다, 프렌드만 잘 붙어주세요!",
        ]
        if prev is not None:
            pool.append(f"{seat_kor(prev)} 거기서 멈추시면 섭섭하죠, 더 올립니다!")
        return random.choice(pool)

    pool = [
        "바닥 3장 믿고 한번 질러봅니다!",
        "이 무늬는 제가 좀 잡고 있어서요~",
    ]
    if prev is not None:
        pool.append(f"{seat_kor(prev)} 독주는 못 보죠, 살짝 얹어봅니다ㅎㅎ")
    return random.choice(pool)


def talk_kitty(old_suit: str | None, old_c: int, new_suit: str | None, new_c: int) -> str:
    if random.random() > 0.85:
        return ""
    if new_suit != old_suit or new_c > old_c:
        return random.choice([
            "오 바닥 열었더니 대박인데요?! 노선 변경 갑니다ㅋㅋ",
            "바닥 3장이 아주 효자네요, 공약 좀 올릴게요!",
        ])
    return random.choice([
        "음 바닥이 생각보단 슴슴하네요... 프렌드님만 믿습니다!",
        "불필요한 살림살이 싹 정리했습니다, 가보시죠ㅎㅎ",
        "바닥 보니까 딱 견적 나오네요!",
    ])


def talk_friend(trump: str | None, spec: dict[str, Any]) -> str:
    ftype = spec.get("type")
    if ftype == "none":
        return random.choice([
            "프렌드 필요 없습니다! 1 대 4 독고다이로 다 상대해 드리죠ㅋㅋ",
            "오늘 노프렌드 갑니다, 야당 네 분 다 덤비세요!",
        ])
    if ftype == "first_trick":
        return random.choice([
            "초구 드시는 분이 오늘 제 의형제입니다!",
            "초구 프렌드 갑니다! 첫 판 시원하게 가져가 주세요~",
        ])
    if ftype == "last_trick":
        return "끝까지 가봐야 알겠죠? 막구 프렌드 갑니다ㅎㅎ"
    if ftype == "player":
        return f"{seat_kor(spec.get('seat'))}, 오늘 저랑 한배 타시죠! 믿습니다ㅋㅋ"

    card = str(spec.get("card") or "")
    if card == mighty_card(trump):
        return random.choice([
            "마이티 드신 분! 조용히 제 등에 탑승하세요~",
            "마이티 프렌드 부릅니다! 배신 없기예요ㅋㅋ",
        ])
    if card == JOKER:
        return random.choice([
            "조커 숨겨두신 분, 결정적일 때 한 방 부탁드립니다!",
            "조커 프렌드 갑니다! 타이밍 맞춰 등판해 주세요~",
        ])
    sym = format_card_symbol(card)
    return random.choice([
        f"{sym} 들고 계신 분이 오늘 제 영혼의 파트너입니다!",
        f"{sym} 프렌드 갑니다, 눈치껏 도와주세요ㅎㅎ",
    ])


def talk_play(
    state: GameState,
    seat: int,
    card: str,
    joker_call: bool,
    event: str | None = None,
) -> tuple[str, str]:
    """Return (chat_text, optional_bluff_tag) with natural club-room pacing."""
    ev = event or infer_play_event(state, seat, card, joker_call)
    decl = state.declarer
    ruling = _known_ruling(state, seat)
    cur_win: int | None = None
    if state.current_trick:
        lead_s = effective_lead_suit(state)
        jc_active = is_joker_call_active(state)
        cur_win = resolve_trick_winner(state.current_trick, state.trump, state.trick_num, lead_s, jc_active)

    if ev == "friend_reveal":
        return random.choice([
            f"짜잔~ 사실 제가 프렌드였습니다! {seat_kor(decl)} 탑승 완료ㅋㅋ",
            f"연기하느라 힘들었네요ㅎㅎ {seat_kor(decl)} 이제 쓸어담읍시다!",
            "서프라이즈~ 야당 분들 놀라셨죠? 여당 합류합니다!",
        ]), ""
    if ev == "joker_call":
        return random.choice([
            "조커 숨겨두신 분 자수하시죠! 조커콜 나갑니다ㅋㅋ",
            "어허 조커 냄새가 진동을 하는데요? 이리 나오시죠!",
        ]), ""
    if ev == "mighty":
        if random.random() > 0.95:
            return "", ""
        return random.choice([
            "비켜주세요~ 마이티 행차십니다!",
            "이 트릭은 무조건 제 겁니다! 마이티 등판!",
        ]), ""
    if ev == "joker":
        if random.random() > 0.85:
            return "", ""
        return random.choice([
            "아껴둔 조커 지금 씁니다ㅎㅎ 점수 내놓으세요!",
            "조커 출격! 깔끔하게 걷어갑니다~",
        ]), ""
    if ev == "trump_draw":
        if random.random() > 0.45:
            return "", ""
        return random.choice([
            "기루다 청소 좀 시작해 볼까요~ 다들 기루다 내시죠!",
            "야당 기루다 몇 장 남았나 확인 들어갑니다ㅎㅎ",
        ]), ""
    if ev == "ally_feed":
        if random.random() > 0.45:
            return "", ""
        return random.choice([
            f"{seat_kor(cur_win)} 맛있는 점수 한 장 얹어드립니다~",
            "파트너 믿고 점수 시원하게 밀어드립니다!",
        ]), ""
    if ev == "steal_big":
        if random.random() > 0.60:
            return "", ""
        pool = [
            "점수 트릭 달달하네요, 잘 먹겠습니다ㅋㅋ",
            "어딜 그냥 통과하려고요~ 싹둑 자릅니다!",
        ]
        if cur_win is not None:
            pool.append(f"{seat_kor(cur_win)} 거기까집니다ㅎㅎ 제가 접수할게요!")
        return random.choice(pool), ""
    if ev == "lost_pt":
        if random.random() > 0.45:
            return "", ""
        return random.choice([
            "아 내 피 같은 점수가 저기로 들어가네ㅠㅠ",
            "으악 거기서 먹히나요... 마음이 쓰립니다",
        ]), ""

    # Routine trick play: stay silent 80% of the time; bluff/banter 20%
    if random.random() > 0.20:
        return "", ""

    if seat == decl:
        bluffs = [
            ("기루다 아직 창고에 한가득입니다, 포기하시죠ㅎㅎ", "블러핑: 기루다 여유 과시"),
            ("야당 10점은 어림도 없죠~ 런 각 보입니다!", "블러핑: 강패 허세 압박"),
        ]
    elif seat in ruling and not state.friend_revealed:
        bluffs = [
            (f"{seat_kor(decl)} 공약 너무 무리하신 거 아니에요? 백런 각인데ㅋㅋ", "블러핑: 비공개 프렌드 정체 숨기며 야당인 척 연기"),
            ("야당 분들 집중합시다, 이번 판 충분히 막을 수 있어요!", "블러핑: 프렌드 은폐용 야당 응원 연기"),
        ]
    else:
        others = [s for s in range(5) if s != seat and s != decl]
        suspect = random.choice(others) if others else (seat + 1) % 5
        bluffs = [
            (f"{seat_kor(decl)} 걱정 마세요, 뒤에서 제가 다 받쳐드릴게요~", "블러핑: 프렌드 사칭으로 주공 교란"),
            (f"어? 방금 {seat_kor(suspect)} 패 내는 거 수상한데 스파이 아니에요?", "블러핑: 야당 이간질 및 혼란 유도"),
            ("조커 드신 분 긴장하세요, 조커콜 대기 중입니다ㅎㅎ", "블러핑: 조커콜 보유 암시"),
            ("아 스페이드가 완전히 말랐네요 큰일이다~", "블러핑: 무늬 보이드 거짓 정보"),
        ]
    chat, tag = random.choice(bluffs)
    return chat, tag
