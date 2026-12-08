"""Classic Mighty Network 3.2 <Xiao> AI reimplementation (rule-based GetKirudable/GetWinner style)."""

from __future__ import annotations

from typing import Any

from .table_talk import talk_bid, talk_deal_miss, talk_friend, talk_kitty, talk_play

from .rules import (
    JOKER,
    RANK_VALUE,
    SUITS,
    GameState,
    TrickPlay,
    card_rank,
    card_suit,
    effective_lead_suit,
    format_card_symbol,
    is_joker_call_active,
    is_point_card,
    is_valid_bid,
    joker_call_card,
    legal_plays,
    mighty_card,
    min_bid_for_suit,
    resolve_trick_winner,
)


def _known_ruling(state: GameState, seat: int) -> set[int]:
    ruling = set()
    if state.declarer is not None:
        ruling.add(state.declarer)
    if state.friend_revealed and state.friend_seat is not None:
        ruling.add(state.friend_seat)
    spec = state.friend_spec or {}
    if spec.get("type") == "card" and spec.get("card") in state.hands[seat]:
        ruling.add(seat)
    return ruling


def _is_teammate(state: GameState, seat: int, other: int) -> bool:
    if seat == other:
        return True
    ruling = _known_ruling(state, seat)
    if seat in ruling:
        return other in ruling
    if state.friend_revealed and other not in ruling:
        return True
    return False


def _card_val(card: str, trump: str | None) -> float:
    if card == mighty_card(trump):
        return 100.0
    if card == JOKER:
        return 85.0
    s = card_suit(card)
    r = card_rank(card)
    val = float(RANK_VALUE.get(r or "2", 2))
    if s == trump:
        val += 20.0
    if is_point_card(card):
        val += 2.0
    return val


class XiaoBot:
    """Reimplementation of Mighty Network 3.2 <Xiao> AI."""

    @staticmethod
    def choose_deal_miss(state: GameState, seat: int) -> dict[str, Any]:
        return {"deal_miss": True, "chat": talk_deal_miss(seat, True), "thought": "Xiao: eligible deal miss"}

    @staticmethod
    def choose_bid(
        state: GameState, seat: int, chat_log: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        hand = state.hands[seat]
        has_joker = JOKER in hand
        best_suit = None
        best_cap = 0

        for s in SUITS:
            s_cards = [c for c in hand if card_suit(c) == s]
            honors = sum(1 for c in s_cards if card_rank(c) in ("A", "K", "Q"))
            side_aces = sum(1 for c in hand if card_suit(c) != s and card_rank(c) == "A")
            has_m = mighty_card(s) in hand
            score = len(s_cards) + honors * 0.8 + side_aces * 0.9 + (2.0 if has_m else 0.0) + (1.5 if has_joker else 0.0)
            cap = int(9 + score)
            if len(s_cards) >= 4 and cap >= 13 and cap > best_cap:
                best_cap = min(17, cap)
                best_suit = s

        # Check NT if 3+ Aces + Joker/Mighty
        aces = sum(1 for c in hand if card_rank(c) == "A")
        if aces >= 3 and (has_joker or "SA" in hand):
            nt_cap = min(15, 10 + aces + (1 if has_joker else 0))
            if nt_cap >= best_cap:
                best_cap = nt_cap
                best_suit = "NT"

        if best_suit:
            cur_c = state.contract or (min_bid_for_suit(best_suit) - 1)
            next_c = max(min_bid_for_suit(best_suit), cur_c + (0 if state.contract is None else 1))
            if next_c <= best_cap and is_valid_bid(best_suit, next_c, state.trump, state.contract):
                sym = {"S": "♠", "D": "◆", "H": "♥", "C": "♣", "NT": "NT"}[best_suit]
                return {
                    "action": "bid",
                    "suit": best_suit,
                    "contract": next_c,
                    "chat": talk_bid(state, seat, "bid", best_suit, next_c, chat_log=chat_log),
                    "thought": f"Xiao GetKirudable: cap={best_cap}{sym}",
                }
        return {"action": "pass", "chat": talk_bid(state, seat, "pass", chat_log=chat_log), "thought": "Xiao: pass"}

    @staticmethod
    def choose_kitty(
        state: GameState, seat: int, chat_log: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        hand = list(state.hands[seat])
        trump = state.trump or "S"
        mighty = mighty_card(trump)
        suit_cnt = {s: sum(1 for c in hand if card_suit(c) == s) for s in SUITS}
        ranked = sorted(
            hand,
            key=lambda c: (
                1 if c in (mighty, JOKER) else 0,
                1 if is_point_card(c) else 0,
                1 if card_suit(c) == trump else 0,
                suit_cnt.get(card_suit(c) or "S", 0),
                RANK_VALUE.get(card_rank(c) or "2", 2),
            ),
        )
        discard = ranked[:3]
        c_val = state.contract or 13
        return {
            "discard": discard,
            "new_suit": trump,
            "new_contract": c_val,
            "chat": talk_kitty(trump, c_val, trump, c_val, state=state, seat=seat, chat_log=chat_log),
            "thought": f"Xiao discard: {[format_card_symbol(c) for c in discard]}",
        }

    @staticmethod
    def choose_friend(
        state: GameState, seat: int, chat_log: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        hand = state.hands[seat]
        mighty = mighty_card(state.trump)
        if mighty not in hand:
            spec = {"type": "card", "card": mighty}
            return {**spec, "chat": talk_friend(state.trump, spec, state=state, seat=seat, chat_log=chat_log), "thought": "Xiao: Mighty friend"}
        if JOKER not in hand:
            spec = {"type": "card", "card": JOKER}
            return {**spec, "chat": talk_friend(state.trump, spec, state=state, seat=seat, chat_log=chat_log), "thought": "Xiao: Joker friend"}
        if state.trump in SUITS:
            ta = f"{state.trump}A"
            if ta not in hand:
                spec = {"type": "card", "card": ta}
                return {**spec, "chat": talk_friend(state.trump, spec, state=state, seat=seat, chat_log=chat_log), "thought": "Xiao: Trump A friend"}
        spec = {"type": "first_trick"}
        return {**spec, "chat": talk_friend(state.trump, spec, state=state, seat=seat, chat_log=chat_log), "thought": "Xiao: first_trick friend"}

    @staticmethod
    def choose_play(
        state: GameState, seat: int, chat_log: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        move = XiaoBot._choose_play_core(state, seat)
        chat, bluff_tag = talk_play(
            state, seat, move["card"], bool(move.get("joker_call", False)), chat_log=chat_log
        )
        thought = f"{move['thought']} | [{bluff_tag}]" if bluff_tag else move["thought"]
        return {**move, "chat": chat, "thought": thought}

    @staticmethod
    def _choose_play_core(state: GameState, seat: int) -> dict[str, Any]:
        legal = legal_plays(state, seat)
        hand = state.hands[seat]
        mighty = mighty_card(state.trump)
        jc_card = joker_call_card(state.trump)
        ruling = _known_ruling(state, seat)
        is_lead = len(state.current_trick) == 0

        if is_lead:
            if state.trick_num == 1 and seat == state.declarer:
                is_ft = bool(state.friend_spec and state.friend_spec.get("type") == "first_trick")
                if not is_ft:
                    off_aces = [
                        c for c in legal
                        if card_rank(c) == "A" and card_suit(c) != state.trump and c != mighty
                    ]
                    if off_aces:
                        return {"card": off_aces[0], "joker_suit": "S", "joker_call": False, "chat": f"{format_card_symbol(off_aces[0])} 선공.", "thought": "Xiao T1 Ace"}
            if JOKER in legal and 2 <= state.trick_num <= 9:
                weak_s = min(SUITS, key=lambda s: sum(1 for c in hand if card_suit(c) == s))
                return {"card": JOKER, "joker_suit": weak_s, "joker_call": False, "chat": f"조커({weak_s})!", "thought": "Xiao Joker lead"}
            if jc_card in legal and state.trick_num >= 2:
                return {"card": jc_card, "joker_suit": "S", "joker_call": True, "chat": "조커콜!", "thought": "Xiao JokerCall"}
            if seat == state.declarer and state.trump in SUITS and state.trick_num <= 5:
                trumps = [c for c in legal if card_suit(c) == state.trump]
                if len(trumps) >= 2:
                    pick = max(trumps, key=lambda c: RANK_VALUE.get(card_rank(c) or "2", 2))
                    return {"card": pick, "joker_suit": "S", "joker_call": False, "chat": f"{format_card_symbol(pick)}!", "thought": "Xiao draw trump"}
            non_pts = [c for c in legal if not is_point_card(c) and c != JOKER]
            if seat not in ruling and state.trump in SUITS:
                nt_np = [c for c in non_pts if card_suit(c) != state.trump]
                if nt_np:
                    non_pts = nt_np
            pick = min(non_pts, key=lambda c: _card_val(c, state.trump)) if non_pts else min(legal, key=lambda c: _card_val(c, state.trump))
            return {"card": pick, "joker_suit": "S", "joker_call": False, "chat": f"{format_card_symbol(pick)}.", "thought": "Xiao lead"}

        # Follow
        lead_s = effective_lead_suit(state)
        jc_active = is_joker_call_active(state)
        cur_win = resolve_trick_winner(state.current_trick, state.trump, state.trick_num, lead_s, jc_active)
        trick_pts = sum(1 for p in state.current_trick if is_point_card(p.card))

        if _is_teammate(state, seat, cur_win):
            pts = [c for c in legal if is_point_card(c) and c != mighty]
            pick = min(pts, key=lambda c: _card_val(c, state.trump)) if pts else min(legal, key=lambda c: _card_val(c, state.trump))
            return {"card": pick, "joker_suit": "S", "joker_call": False, "chat": f"{format_card_symbol(pick)}.", "thought": "Xiao feed teammate"}

        wins = [
            c for c in legal
            if resolve_trick_winner(state.current_trick + [TrickPlay(seat=seat, card=c)], state.trump, state.trick_num, lead_s, jc_active) == seat
        ]
        if wins:
            cheapest = min(wins, key=lambda c: _card_val(c, state.trump))
            if cheapest in (mighty, JOKER) and trick_pts < 2 and state.trick_num < 8:
                non_pts = [c for c in legal if not is_point_card(c) and c not in (mighty, JOKER)]
                if non_pts:
                    pick = min(non_pts, key=lambda c: _card_val(c, state.trump))
                    return {"card": pick, "joker_suit": "S", "joker_call": False, "chat": f"{format_card_symbol(pick)}.", "thought": "Xiao save special"}
            return {"card": cheapest, "joker_suit": "S", "joker_call": False, "chat": f"{format_card_symbol(cheapest)}!", "thought": "Xiao win trick"}

        non_pts = [c for c in legal if not is_point_card(c) and c != JOKER]
        pick = min(non_pts, key=lambda c: _card_val(c, state.trump)) if non_pts else min(legal, key=lambda c: _card_val(c, state.trump))
        return {"card": pick, "joker_suit": "S", "joker_call": False, "chat": f"{format_card_symbol(pick)}.", "thought": "Xiao dump"}
