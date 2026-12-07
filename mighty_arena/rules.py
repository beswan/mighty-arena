"""Complete Mighty (5-player Korean trick-taking) rules engine."""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from typing import Any

SUITS = ("S", "D", "H", "C")
BID_SUITS = ("S", "D", "H", "C", "NT")
RANKS = ("2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A")
RANK_VALUE = {r: i for i, r in enumerate(RANKS, start=2)}
POINT_RANKS = {"10", "J", "Q", "K", "A"}
JOKER = "JOKER"

POINT_SUIT_SYM = {"S": "♠", "H": "♥", "C": "♣", "D": "◆"}
NON_POINT_SUIT_SYM = {"S": "♤", "H": "♡", "C": "♧", "D": "◇"}
_CARD_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])([SDHC])(10|[2-9JQKA])(?![A-Za-z0-9])")


def format_card_symbol(card: str) -> str:
    """Format card ID with filled suit (♠♥♣◆) for point cards and hollow (♤♡♧◇) for non-point cards."""
    if card == JOKER:
        return JOKER
    if len(card) >= 2 and card[0] in POINT_SUIT_SYM:
        suit, rank = card[0], card[1:]
        sym = POINT_SUIT_SYM[suit] if rank in POINT_RANKS else NON_POINT_SUIT_SYM[suit]
        return f"{sym}{rank}"
    return card


def format_cards_in_text(text: str) -> str:
    """Replace raw card tokens (SA, DK, H10, C3) in chat/thought text with ♠♥♣◆ / ♤♡♧◇."""
    if not text:
        return text
    return _CARD_TOKEN_RE.sub(lambda m: format_card_symbol(m.group(0)), text)


def make_deck() -> list[str]:
    """Return all 53 cards (52 standard + JOKER)."""
    deck = [f"{s}{r}" for s in SUITS for r in RANKS]
    deck.append(JOKER)
    return deck


VALID_CARDS = set(make_deck())
_SYM_TO_SUIT = {
    "♠": "S", "♤": "S",
    "♥": "H", "♡": "H",
    "♣": "C", "♧": "C",
    "◆": "D", "◇": "D", "♦": "D",
}


def normalize_card_id(raw: Any) -> str:
    """Normalize symbol notation (♠A, ♧3) or lowercase card IDs to canonical IDs (SA, C3, JOKER)."""
    if not isinstance(raw, str):
        return ""
    s = raw.strip().upper()
    if s == JOKER:
        return JOKER
    if s and s[0] in _SYM_TO_SUIT:
        s = _SYM_TO_SUIT[s[0]] + s[1:]
    return s


def card_suit(card: str) -> str | None:
    if card == JOKER:
        return None
    return card[0]


def card_rank(card: str) -> str | None:
    if card == JOKER:
        return None
    return card[1:]


def is_point_card(card: str) -> bool:
    return card != JOKER and card_rank(card) in POINT_RANKS


def mighty_card(trump: str | None) -> str:
    """Return Mighty card: DA if trump is S, else SA."""
    return "DA" if trump == "S" else "SA"


def joker_call_card(trump: str | None) -> str:
    """Return Joker Call card: S3 if trump is C, else C3."""
    return "S3" if trump == "C" else "C3"


def sort_hand(hand: list[str], trump: str | None = None) -> list[str]:
    suit_order = {"S": 0, "D": 1, "H": 2, "C": 3}
    if trump in suit_order:
        suit_order[trump] = -1

    def key(c: str) -> tuple[int, int]:
        if c == JOKER:
            return (-2, 99)
        return (suit_order.get(c[0], 9), -RANK_VALUE[c[1:]])

    return sorted(hand, key=key)


def can_deal_miss(hand: list[str], trump: str | None = None) -> bool:
    """Check Deal Miss eligibility: point(+1), Mighty(0), JOKER(-1) <= 0, or only point card is SA."""
    mighty = mighty_card(trump)
    score = 0
    point_cards = []
    for c in hand:
        if c == JOKER:
            score -= 1
        elif is_point_card(c):
            point_cards.append(c)
            if c != mighty:
                score += 1
    if score <= 0:
        return True
    if len(point_cards) == 1 and point_cards[0] == mighty:
        return True
    return False


def min_bid_for_suit(suit: str) -> int:
    return 12 if suit == "NT" else 13


def bid_rank(suit: str, contract: int) -> tuple[int, int]:
    return (contract, 1 if suit == "NT" else 0)


def is_valid_bid(
    suit: str,
    contract: int,
    current_suit: str | None,
    current_contract: int | None,
) -> bool:
    if suit not in BID_SUITS:
        return False
    if contract < min_bid_for_suit(suit) or contract > 20:
        return False
    if current_suit is None or current_contract is None:
        return True
    return bid_rank(suit, contract) > bid_rank(current_suit, current_contract)


def is_valid_revision(
    old_suit: str,
    old_contract: int,
    new_suit: str,
    new_contract: int,
) -> bool:
    if new_suit not in BID_SUITS or new_contract > 20:
        return False
    if new_suit == old_suit:
        return new_contract >= old_contract
    if new_suit == "NT":
        return new_contract >= old_contract + 1
    return new_contract >= old_contract + 2


@dataclass
class TrickPlay:
    seat: int
    card: str
    joker_suit: str | None = None
    joker_call: bool = False


@dataclass
class TrickRecord:
    trick_num: int
    lead_seat: int
    lead_suit: str | None
    joker_call_active: bool
    plays: list[TrickPlay]
    winner: int
    points: int
    point_cards: list[str]


@dataclass
class GameState:
    game_num: int
    dealer: int
    hands: list[list[str]]
    kitty: list[str]
    phase: str = "deal_miss"  # deal_miss, bidding, kitty, friend, trick_play, finished
    deal_miss_by: int | None = None

    # Bidding
    current_turn: int = 0
    passed: list[bool] = field(default_factory=lambda: [False] * 5)
    highest_bidder: int | None = None
    trump: str | None = None
    contract: int | None = None
    bid_history: list[dict[str, Any]] = field(default_factory=list)

    # Declarer & Kitty
    declarer: int | None = None
    discarded: list[str] = field(default_factory=list)

    # Friend
    friend_spec: dict[str, Any] | None = None
    friend_seat: int | None = None
    friend_revealed: bool = False

    # Trick play
    trick_num: int = 1
    lead_seat: int = 0
    current_trick: list[TrickPlay] = field(default_factory=list)
    trick_history: list[TrickRecord] = field(default_factory=list)
    won_cards: list[list[str]] = field(default_factory=lambda: [[] for _ in range(5)])

    # Result
    result: dict[str, Any] | None = None
    claimed_by: int | None = None
    claimed_tricks: int = 0
    claim_reason: str = ""


def deal_game(game_num: int, dealer: int, seed: int | None = None) -> GameState:
    rng = random.Random(seed)
    deck = make_deck()
    rng.shuffle(deck)
    hands = [sort_hand(deck[i * 10 : (i + 1) * 10]) for i in range(5)]
    kitty = deck[50:53]
    first_seat = (dealer + 1) % 5
    return GameState(
        game_num=game_num,
        dealer=dealer,
        hands=hands,
        kitty=kitty,
        phase="deal_miss",
        current_turn=first_seat,
    )


def effective_lead_suit(state: GameState) -> str | None:
    if not state.current_trick:
        return None
    first = state.current_trick[0]
    if first.card == JOKER:
        return first.joker_suit
    return card_suit(first.card)


def is_joker_call_active(state: GameState) -> bool:
    if not state.current_trick:
        return False
    return state.current_trick[0].joker_call


def valid_joker_lead_suits(state: GameState) -> tuple[str, ...]:
    """Return valid suits when leading JOKER (cannot call trump on Trick 1)."""
    if state.trick_num == 1 and state.trump in SUITS:
        return tuple(s for s in SUITS if s != state.trump)
    return SUITS


def legal_plays(state: GameState, seat: int) -> list[str]:
    """Return list of legal card IDs for `seat` in current trick."""
    hand = state.hands[seat]
    mighty = mighty_card(state.trump)

    # Leading
    if not state.current_trick:
        if state.trick_num == 1 and state.trump in SUITS:
            non_trump = [c for c in hand if card_suit(c) != state.trump]
            if non_trump:
                return list(non_trump)
        return list(hand)

    # Following
    if is_joker_call_active(state) and JOKER in hand:
        opts = [JOKER]
        if mighty in hand:
            opts.append(mighty)
        return opts

    lead_suit = effective_lead_suit(state)
    if lead_suit is None:
        return list(hand)

    suit_cards = [c for c in hand if card_suit(c) == lead_suit and c != mighty]
    if suit_cards:
        opts = list(suit_cards)
        if mighty in hand:
            opts.append(mighty)
        if JOKER in hand:
            opts.append(JOKER)
        return opts

    return list(hand)


def resolve_trick_winner(
    plays: list[TrickPlay],
    trump: str | None,
    trick_num: int,
    lead_suit: str | None,
    joker_call_active: bool,
) -> int:
    mighty = mighty_card(trump)
    for p in plays:
        if p.card == mighty:
            return p.seat

    if trick_num not in (1, 10) and not joker_call_active:
        for p in plays:
            if p.card == JOKER:
                return p.seat

    if trump in SUITS:
        trump_plays = [p for p in plays if card_suit(p.card) == trump]
        if trump_plays:
            return max(trump_plays, key=lambda p: RANK_VALUE[card_rank(p.card)]).seat

    if lead_suit in SUITS:
        lead_plays = [p for p in plays if card_suit(p.card) == lead_suit]
        if lead_plays:
            return max(lead_plays, key=lambda p: RANK_VALUE[card_rank(p.card)]).seat

    return plays[0].seat


def apply_play(
    state: GameState,
    seat: int,
    card: str,
    joker_suit: str | None = None,
    joker_call: bool = False,
) -> TrickRecord | None:
    """Apply a card play. Returns TrickRecord if the trick just completed."""
    legal = legal_plays(state, seat)
    if card not in legal:
        raise ValueError(f"Illegal card {card} for seat {seat}. Legal: {legal}")

    is_lead = len(state.current_trick) == 0
    if is_lead:
        if card == JOKER:
            allowed = valid_joker_lead_suits(state)
            if joker_suit not in allowed:
                joker_suit = state.trump if state.trump in allowed else allowed[0]
            joker_call = False
        else:
            joker_suit = None
            jc_card = joker_call_card(state.trump)
            if state.trick_num == 1 or card != jc_card:
                joker_call = False
    else:
        joker_suit = None
        joker_call = False

    state.hands[seat].remove(card)
    state.current_trick.append(
        TrickPlay(seat=seat, card=card, joker_suit=joker_suit, joker_call=joker_call)
    )

    # Reveal card friend if played
    if (
        state.friend_spec
        and state.friend_spec.get("type") == "card"
        and card == state.friend_spec.get("card")
    ):
        state.friend_seat = seat
        state.friend_revealed = True

    if len(state.current_trick) < 5:
        state.current_turn = (seat + 1) % 5
        return None

    # Complete trick
    lead_s = effective_lead_suit(state)
    jc_active = is_joker_call_active(state)
    winner = resolve_trick_winner(
        state.current_trick, state.trump, state.trick_num, lead_s, jc_active
    )
    trick_cards = [p.card for p in state.current_trick]
    pt_cards = [c for c in trick_cards if is_point_card(c)]
    state.won_cards[winner].extend(trick_cards)

    rec = TrickRecord(
        trick_num=state.trick_num,
        lead_seat=state.lead_seat,
        lead_suit=lead_s,
        joker_call_active=jc_active,
        plays=list(state.current_trick),
        winner=winner,
        points=len(pt_cards),
        point_cards=pt_cards,
    )
    state.trick_history.append(rec)

    if state.trick_num == 1 and state.friend_spec and state.friend_spec.get("type") == "first_trick":
        state.friend_seat = winner
        state.friend_revealed = True
    if state.trick_num == 10 and state.friend_spec and state.friend_spec.get("type") == "last_trick":
        state.friend_seat = winner
        state.friend_revealed = True

    state.current_trick = []
    if state.trick_num >= 10:
        state.phase = "finished"
        state.result = compute_score(state)
    else:
        state.trick_num += 1
        state.lead_seat = winner
        state.current_turn = winner

    return rec


def compute_score(state: GameState) -> dict[str, Any]:
    """Compute final zero-sum scores for all 5 seats."""
    declarer = state.declarer
    assert declarer is not None and state.contract is not None and state.trump is not None

    friend_seat = state.friend_seat
    is_solo = friend_seat is None or friend_seat == declarer
    declared_no_friend = bool(state.friend_spec and state.friend_spec.get("type") == "none")

    seat_points = [sum(1 for c in state.won_cards[s] if is_point_card(c)) for s in range(5)]
    if state.claimed_by is not None:
        seat_points[state.claimed_by] += sum(
            1 for s in range(5) for c in state.hands[s] if is_point_card(c)
        )
    ruling_seats = [declarer] if is_solo else [declarer, friend_seat]
    ruling_points = sum(seat_points[s] for s in ruling_seats)
    opp_points = sum(seat_points[s] for s in range(5) if s not in ruling_seats)

    ruling_won = ruling_points >= state.contract
    base_min = 12 if state.trump == "NT" else 13

    multipliers: list[str] = []
    mult = 1
    if state.trump == "NT":
        mult *= 2
        multipliers.append("노기루다 x2")
    if declared_no_friend:
        mult *= 2
        multipliers.append("노프렌드 x2")

    if ruling_won:
        base_score = (ruling_points - state.contract + 1) + 2 * (state.contract - base_min)
        if ruling_points == 20:
            mult *= 2
            multipliers.append("런(20점) x2")
        unit = base_score * mult
        deltas = [0] * 5
        if is_solo:
            for s in range(5):
                deltas[s] = 4 * unit if s == declarer else -unit
        else:
            for s in range(5):
                if s == declarer:
                    deltas[s] = 2 * unit
                elif s == friend_seat:
                    deltas[s] = unit
                else:
                    deltas[s] = -unit
    else:
        base_score = state.contract - ruling_points
        if opp_points >= 10:
            mult *= 2
            multipliers.append("백런(야당10+) x2")
        unit = base_score * mult
        deltas = [0] * 5
        if is_solo:
            for s in range(5):
                deltas[s] = -4 * unit if s == declarer else unit
        else:
            for s in range(5):
                if s == declarer:
                    deltas[s] = -2 * unit
                elif s == friend_seat:
                    deltas[s] = -unit
                else:
                    deltas[s] = unit

    return {
        "ruling_won": ruling_won,
        "declarer": declarer,
        "friend_seat": friend_seat,
        "is_solo": is_solo,
        "trump": state.trump,
        "contract": state.contract,
        "ruling_points": ruling_points,
        "opp_points": opp_points,
        "seat_points": seat_points,
        "base_score": base_score,
        "multiplier": mult,
        "multipliers": multipliers,
        "unit_score": unit,
        "deltas": deltas,
    }


def can_claim_remaining_tricks(state: GameState, lead_seat: int) -> bool:
    """Return True iff `lead_seat` is mathematically guaranteed to win all remaining tricks."""
    if state.phase != "trick_play" or state.current_trick or state.trick_num < 2 or state.trick_num > 9:
        return False
    my_hand = state.hands[lead_seat]
    if not my_hand:
        return False

    mighty = mighty_card(state.trump)
    other_cards = [c for s in range(5) if s != lead_seat for c in state.hands[s]]
    if mighty in other_cards:
        return False
    if state.trick_num < 10 and JOKER in other_cards:
        return False
    if len(my_hand) == 1 and my_hand[0] == JOKER and state.trick_num == 10:
        return False

    other_trumps = (
        [RANK_VALUE[card_rank(c)] for c in other_cards if card_suit(c) == state.trump]
        if state.trump in SUITS
        else []
    )
    max_other_trump = max(other_trumps) if other_trumps else 0

    for c in my_hand:
        if c == mighty or c == JOKER:
            continue
        s = card_suit(c)
        r_val = RANK_VALUE[card_rank(c)]
        if state.trump in SUITS and s == state.trump:
            if r_val <= max_other_trump:
                return False
        else:
            if other_trumps:
                return False
            other_same = [
                RANK_VALUE[card_rank(oc)] for oc in other_cards if card_suit(oc) == s
            ]
            if other_same and r_val <= max(other_same):
                return False

    return True


def explain_auto_claim(state: GameState, lead_seat: int) -> str:
    """Return a concise Korean explanation of why `lead_seat` guarantees all remaining tricks."""
    my_hand = state.hands[lead_seat]
    mighty = mighty_card(state.trump)
    other_cards = [c for s in range(5) if s != lead_seat for c in state.hands[s]]

    parts: list[str] = [f"보유패 [{', '.join(format_card_symbol(c) for c in my_hand)}]"]
    parts.append("마이티 보유" if mighty in my_hand else "마이티 기소진")
    if JOKER in my_hand:
        parts.append("조커 보유(9트릭 이전 선공)")
    elif state.trick_num == 10:
        parts.append("10트릭 조커 무효")
    else:
        parts.append("조커 기소진")

    if state.trump in SUITS:
        other_trumps = [c for c in other_cards if card_suit(c) == state.trump]
        if not other_trumps:
            parts.append("타가 기루다 0장")
        else:
            top_other = max(other_trumps, key=lambda c: RANK_VALUE[card_rank(c)])
            parts.append(f"보유 기루다가 타가 최고 기루다({format_card_symbol(top_other)})보다 모두 우위")

    has_side = any(
        c not in (mighty, JOKER) and (state.trump not in SUITS or card_suit(c) != state.trump)
        for c in my_hand
    )
    if has_side:
        parts.append("비기루다 패도 각 무늬 남은 최고패")
    return " · ".join(parts)


def apply_auto_claim(state: GameState, lead_seat: int) -> int:
    """Freeze board right before claim, resolve friend & final score, and return claimed trick count."""
    claimed = len(state.hands[lead_seat])
    state.claimed_by = lead_seat
    state.claimed_tricks = claimed
    state.claim_reason = explain_auto_claim(state, lead_seat)

    if state.friend_spec:
        ftype = state.friend_spec.get("type")
        if not state.friend_revealed and ftype == "card":
            target = state.friend_spec.get("card")
            for s in range(5):
                if target in state.hands[s]:
                    state.friend_seat = s
                    state.friend_revealed = True
                    break
        elif ftype == "last_trick":
            state.friend_seat = lead_seat
            state.friend_revealed = True

    state.phase = "finished"
    state.result = compute_score(state)
    return claimed
