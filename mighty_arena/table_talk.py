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
            "이건 사람 패가 아니죠ㅋㅋ 딜미스!",
            "점수 가출했네요... 다시 섞죠!",
            "노답 패네요, 딜미스 갑니다ㅠㅠ",
        ])
    return ""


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
        if random.random() > 0.18:
            return ""
        pool = [
            "패가 시베리아네요, 구경갑니다~",
            "이번 판 야당에서 꿀 빨게요ㅋㅋ",
            "조용히 발 뺍니다ㅎㅎ",
        ]
        if prev is not None:
            pool.append(f"{seat_kor(prev)} 공약 살벌하네요~")
        return random.choice(pool)

    if random.random() > 0.55:
        return ""
    if is_preempt:
        return random.choice([
            "그냥 못 보내죠~ 13 찔러봅니다!",
            "일단 13으로 간 볼게요ㅎㅎ",
        ])
    if suit == "NT" or contract >= 15:
        pool = [
            "판 크게 갑니다, 꽉 잡으세요!",
            "노기루다 각! 정면승부 가시죠ㅋㅋ" if suit == "NT" else "질러봅니다, 프렌드 믿습니다!",
        ]
        if prev is not None:
            pool.append(f"{seat_kor(prev)} 거기서 멈추면 섭하죠!")
        return random.choice(pool)

    pool = [
        "바닥 3장 믿고 가봅니다!",
        "이 무늬 제가 좀 잡았죠~",
    ]
    if prev is not None:
        pool.append(f"{seat_kor(prev)} 독주는 못 보죠ㅎㅎ")
    return random.choice(pool)


def talk_kitty(old_suit: str | None, old_c: int, new_suit: str | None, new_c: int) -> str:
    if random.random() > 0.45:
        return ""
    if new_suit != old_suit or new_c > old_c:
        return random.choice([
            "바닥 대박이네요! 공약 올립니다ㅋㅋ",
            "바닥 효자네요, 노선 변경!",
        ])
    return random.choice([
        "바닥이 슴슴하네요... 프렌드 믿습니다!",
        "살림 정리 끝, 가보시죠ㅎㅎ",
    ])


def talk_friend(trump: str | None, spec: dict[str, Any]) -> str:
    ftype = spec.get("type")
    if ftype == "none":
        return random.choice([
            "노프렌드 1대4 독고다이 가시죠ㅋㅋ",
            "프렌드 없이 갑니다, 다 덤비세요!",
        ])
    if ftype == "first_trick":
        return random.choice([
            "초구 드시는 분이 의형제입니다!",
            "초구 프렌드! 시원하게 드세요~",
        ])
    if ftype == "last_trick":
        return "막구 프렌드 갑니다ㅎㅎ"
    if ftype == "player":
        return f"{seat_kor(spec.get('seat'))}, 한배 타시죠ㅋㅋ"

    card = str(spec.get("card") or "")
    if card == mighty_card(trump):
        return random.choice([
            "마이티님, 조용히 탑승하세요~",
            "마이티 프렌드! 배신 없기예요ㅋㅋ",
        ])
    if card == JOKER:
        return random.choice([
            "조커 프렌드! 결정적일 때 등판하세요~",
            "조커 숨기신 분 한 방 부탁드려요!",
        ])
    sym = format_card_symbol(card)
    return random.choice([
        f"{sym} 들고 계신 분, 파트너입니다!",
        f"{sym} 프렌드 갑니다ㅎㅎ",
    ])


def talk_play(
    state: GameState,
    seat: int,
    card: str,
    joker_call: bool,
    event: str | None = None,
) -> tuple[str, str]:
    """Return (chat_text, optional_bluff_tag) with crisp club-room pacing."""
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
            f"짜잔~ 제가 프렌드였습니다! {seat_kor(decl)} 가즈아ㅋㅋ",
            f"연기 힘들었네요ㅎㅎ {seat_kor(decl)} 이제 씁시다!",
            "서프라이즈~ 여당 합류합니다!",
        ]), ""
    if ev == "joker_call":
        return random.choice([
            "조커 자수하시죠! 조커콜ㅋㅋ",
            "조커 냄새 나는데 나오시죠!",
        ]), ""
    if ev == "mighty":
        if random.random() > 0.80:
            return "", ""
        return random.choice([
            "마이티 행차십니다~",
            "이건 내 트릭! 마이티 등판!",
        ]), ""
    if ev == "joker":
        if random.random() > 0.70:
            return "", ""
        return random.choice([
            "조커 출격! 깔끔히 걷어갑니다~",
            "아껴둔 조커 지금 씁니다ㅎㅎ",
        ]), ""
    if ev == "trump_draw":
        if random.random() > 0.22:
            return "", ""
        return random.choice([
            "기루다 청소 시작합니다~",
            "기루다 몇 장 남았나요ㅎㅎ",
        ]), ""
    if ev == "ally_feed":
        if random.random() > 0.25:
            return "", ""
        return random.choice([
            f"{seat_kor(cur_win)} 점수 한 장 얹어드려요~",
            "파트너 믿고 밀어드립니다!",
        ]), ""
    if ev == "steal_big":
        if random.random() > 0.35:
            return "", ""
        pool = [
            "점수 달달하네요, 잘 먹겠습니다ㅋㅋ",
            "어딜 그냥 가려고요~ 싹둑!",
        ]
        if cur_win is not None:
            pool.append(f"{seat_kor(cur_win)} 거기까지ㅎㅎ 제가 먹어요!")
        return random.choice(pool), ""
    if ev == "lost_pt":
        if random.random() > 0.20:
            return "", ""
        return random.choice([
            "아 내 피 같은 점수가ㅠㅠ",
            "으악 거기서 먹히나요...",
        ]), ""

    # Routine trick play: stay silent 90% of the time; bluff/banter 10%
    if random.random() > 0.10:
        return "", ""

    if seat == decl:
        bluffs = [
            ("기루다 창고에 한가득입니다ㅎㅎ", "블러핑: 기루다 여유 과시"),
            ("야당 10점 어림없죠~ 런 각!", "블러핑: 강패 허세 압박"),
        ]
    elif seat in ruling and not state.friend_revealed:
        bluffs = [
            (f"{seat_kor(decl)} 너무 무리하셨네, 백런 각ㅋㅋ", "블러핑: 비공개 프렌드 정체 숨기며 야당인 척 연기"),
            ("야당 집중합시다, 막을 수 있어요!", "블러핑: 프렌드 은폐용 야당 응원 연기"),
        ]
    else:
        others = [s for s in range(5) if s != seat and s != decl]
        suspect = random.choice(others) if others else (seat + 1) % 5
        bluffs = [
            (f"{seat_kor(decl)} 걱정 마세요, 뒤에서 받칩니다~", "블러핑: 프렌드 사칭으로 주공 교란"),
            (f"방금 {seat_kor(suspect)} 패 수상한데 스파이?", "블러핑: 야당 이간질 및 혼란 유도"),
            ("조커 조심하세요, 콜 대기 중ㅎㅎ", "블러핑: 조커콜 보유 암시"),
            ("아 스페이드 다 말랐네요 큰일~", "블러핑: 무늬 보이드 거짓 정보"),
        ]
    chat, tag = random.choice(bluffs)
    return chat, tag
