"""Imperfect-Information Heuristic Bot (strictly public info + own hand) for Mighty Arena."""

from __future__ import annotations

import random
from typing import Any

from .evaluator import _norm_cdf, analyze_declarer_contract
from .table_talk import talk_bid, talk_deal_miss, talk_friend, talk_kitty, talk_play
from .rules import (
    BID_SUITS,
    JOKER,
    RANKS,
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
    is_valid_revision,
    joker_call_card,
    legal_plays,
    mighty_card,
    min_bid_for_suit,
    resolve_trick_winner,
    valid_joker_lead_suits,
)


def choose_kitty_discard(hand13: list[str], cand_suit: str, min_contract: int) -> list[str]:
    """Select the optimal 3 cards to discard from a 13-card hand for a candidate trump/NT suit."""
    mighty = mighty_card(cand_suit)
    jc = joker_call_card(cand_suit)
    suit_cnt = {s: sum(1 for c in hand13 if card_suit(c) == s and c != mighty) for s in SUITS}
    has_ace = {s: (f"{s}A" in hand13 and f"{s}A" != mighty) for s in SUITS}
    keep_jc = (JOKER not in hand13) and (jc in hand13)

    def _discard_key(c: str) -> tuple[int, int, int, int]:
        if c == mighty or c == JOKER:
            return (5, 99, 99, 99)
        s = card_suit(c)
        r = card_rank(c)
        if cand_suit in SUITS and s == cand_suit:
            return (4, 99, 1 if is_point_card(c) else 0, RANK_VALUE.get(r or "2", 2))
        if r == "A":
            return (4, 99, 1, 14)
        if r == "K" and has_ace.get(s or "", False):
            return (3, 99, 1, 13)
        if c == jc and keep_jc:
            return (2, suit_cnt.get(s or "", 9), 0, 15)
        is_vuln_pt = (
            cand_suit in SUITS
            and min_contract <= 16
            and r in ("10", "J", "Q", "K")
            and suit_cnt.get(s or "", 9) <= 2
            and not has_ace.get(s or "", False)
        )
        pt_pen = 0 if (not is_point_card(c) or is_vuln_pt) else 2
        return (pt_pen, suit_cnt.get(s or "", 9), 1 if is_point_card(c) else 0, RANK_VALUE.get(r or "2", 2))

    return sorted(hand13, key=_discard_key)[:3]


def _seen_cards(state: GameState, seat: int) -> set[str]:
    seen = set(state.hands[seat])
    if seat == state.declarer:
        seen.update(state.discarded)
    for t in state.trick_history:
        for p in t.plays:
            seen.add(p.card)
    for p in state.current_trick:
        seen.add(p.card)
    return seen


def _public_voids(state: GameState) -> dict[int, set[str]]:
    voids: dict[int, set[str]] = {i: set() for i in range(5)}
    mighty = mighty_card(state.trump)
    all_tricks = [(t.lead_suit, t.plays) for t in state.trick_history]
    if state.current_trick:
        all_tricks.append((effective_lead_suit(state), state.current_trick))
    for lead_s, plays in all_tricks:
        if lead_s not in SUITS:
            continue
        for p in plays[1:]:
            if p.card in (mighty, JOKER):
                continue
            if card_suit(p.card) != lead_s:
                voids[p.seat].add(lead_s)
    return voids


def _known_ruling_seats(state: GameState, seat: int) -> set[int]:
    ruling = set()
    if state.declarer is not None:
        ruling.add(state.declarer)
    if state.friend_revealed and state.friend_seat is not None:
        ruling.add(state.friend_seat)
    spec = state.friend_spec or {}
    if spec.get("type") == "card" and spec.get("card") in state.hands[seat]:
        ruling.add(seat)
    return ruling


def _is_known_teammate(state: GameState, seat: int, other: int) -> bool:
    if seat == other:
        return True
    ruling = _known_ruling_seats(state, seat)
    if seat in ruling:
        return other in ruling
    if state.friend_revealed and other not in ruling:
        return True
    return False


def _card_cost(card: str, trump: str | None, trick_num: int = 2) -> float:
    if card == mighty_card(trump):
        return 100.0
    if card == JOKER:
        return 0.5 if trick_num >= 9 else 85.0
    s = card_suit(card)
    r = card_rank(card)
    val = float(RANK_VALUE.get(r or "2", 2))
    if s == trump:
        val += 20.0
    if is_point_card(card):
        val += 3.0
    return val


def _extract_chat_signals(
    state: GameState, seat: int, chat_log: list[dict[str, Any]] | None
) -> dict[str, Any]:
    """Parse current-game table talk for claimed Friend, Joker hints, and suit voids."""
    joker_suspects: set[int] = set()
    friend_claimants: set[int] = set()
    claimed_void_suits: set[str] = set()
    if not chat_log:
        return {
            "joker_suspects": joker_suspects,
            "friend_claimants": friend_claimants,
            "claimed_void_suits": claimed_void_suits,
        }
    for entry in chat_log:
        if entry.get("game") != state.game_num:
            continue
        s_idx = entry.get("seat")
        if s_idx == seat:
            continue
        msg = entry.get("chat", "")
        if "조커" in msg and "없" not in msg:
            joker_suspects.add(s_idx)
        if any(k in msg for k in ("프렌드", "파트너", "도와")):
            friend_claimants.add(s_idx)
        if "없" in msg or "비었" in msg:
            for suit, sym in (("S", "스페이드"), ("D", "다이아"), ("H", "하트"), ("C", "클로버")):
                if sym in msg:
                    claimed_void_suits.add(suit)
    return {
        "joker_suspects": joker_suspects,
        "friend_claimants": friend_claimants,
        "claimed_void_suits": claimed_void_suits,
    }


def _craft_strategic_chat(
    state: GameState, seat: int, default_chat: str, default_thought: str
) -> tuple[str, str]:
    """Kept only as legacy helper shim; trick banter uses table_talk.talk_play."""
    del state, seat
    return default_chat, default_thought


def _auction_rivals(state: GameState, seat: int) -> tuple[int, int]:
    """Return (distinct rival bidder count, highest rival bid contract) from auction history."""
    rival_seats = {
        b.get("seat")
        for b in state.bid_history
        if b.get("action") == "bid" and b.get("seat") != seat
    }
    rival_max = max(
        (
            int(b.get("contract") or 0)
            for b in state.bid_history
            if b.get("action") == "bid" and b.get("seat") != seat
        ),
        default=0,
    )
    return len(rival_seats), rival_max


def _unit_payout_expectation(mu: float, sig: float, opp_c: int, opp_s: str) -> tuple[float, float]:
    """Return (expected_1S_ally_score_delta, opp_win_prob) under N(mu, sig) via Mighty payout rules."""
    base_min = 12 if opp_s == "NT" else 13
    nt_m = 2 if opp_s == "NT" else 1
    wp = 0.0
    exp_u = 0.0
    for pts in range(0, 21):
        lo = -1e9 if pts == 0 else (pts - 0.5 - mu) / sig
        hi = 1e9 if pts == 20 else (pts + 0.5 - mu) / sig
        p = max(0.0, _norm_cdf(hi) - _norm_cdf(lo))
        if pts >= opp_c:
            wp += p
            base_s = (pts - opp_c + 1) + 2 * (opp_c - base_min)
            run_m = 1.60 if pts == 20 else 1.0
            exp_u += p * base_s * nt_m * run_m
        else:
            base_s = opp_c - pts
            back_m = 2.0 if pts <= 9 else (1.59 if pts == 10 else 1.0)
            exp_u -= p * base_s * nt_m * back_m
    return exp_u, wp


def estimate_pass_profile(hand: list[str], state: GameState, seat: int) -> dict[str, float]:
    """Estimate Pass EV, Opponent conditional win probability, and Friend chance given our hand."""
    if state.contract is None:
        rem_after = sum(1 for i in range(5) if i != seat and not state.passed[i])
        if rem_after == 0:
            return {"pass_ev": 0.0, "opp_win_prob": 0.0, "p_friend": 0.0}
        p_open = 1.0 - (0.70 ** rem_after)
        has_sa = "SA" in hand
        has_j = JOKER in hand
        aces = sum(1 for s in ("D", "H", "C") if f"{s}A" in hand)
        max_len = max(sum(1 for c in hand if card_suit(c) == s) for s in SUITS)
        vuln_pen = 0.25 * max(0, max_len - 4)
        cond_ev = (
            0.30
            if has_sa
            else (0.10 if has_j else (0.05 if aces >= 2 else (-0.50 if aces == 1 else -0.95)))
        ) - vuln_pen
        return {"pass_ev": round(p_open * cond_ev, 2), "opp_win_prob": 0.0, "p_friend": 0.0}

    opp_s = state.trump or "S"
    opp_c = state.contract
    base_min = 12 if opp_s == "NT" else 13
    opp_m = mighty_card(opp_s)
    has_opp_m = opp_m in hand
    has_j = JOKER in hand
    has_opp_ta = (opp_s in SUITS) and (f"{opp_s}A" in hand) and (f"{opp_s}A" != opp_m)
    off_aces = sum(1 for s in SUITS if s != opp_s and f"{s}A" in hand and f"{s}A" != opp_m)
    off_prot_k = sum(
        1 for s in SUITS if s != opp_s and f"{s}A" in hand and f"{s}K" in hand and f"{s}A" != opp_m
    )

    if has_opp_m:
        p_friend = 0.85 if opp_c <= 16 else 0.65
    elif has_j:
        p_friend = 0.42 if opp_c <= 16 else 0.30
    elif has_opp_ta:
        p_friend = min(0.32, 0.16 + 0.06 * off_aces)
    else:
        p_friend = min(0.24, 0.03 + 0.07 * off_aces)

    opp_t_cards = [c for c in hand if card_suit(c) == opp_s and c != opp_m] if opp_s in SUITS else []
    opp_t_len = len(opp_t_cards)
    opp_t_hon = sum(
        w
        for r, w in (("A", 0.75), ("K", 0.50), ("Q", 0.30))
        if any(card_rank(c) == r for c in opp_t_cards)
    )
    has_jc = (joker_call_card(opp_s) in hand) and (not has_j)
    max_side_len = max(
        (sum(1 for c in hand if card_suit(c) == s and c != opp_m) for s in SUITS if s != opp_s),
        default=0,
    )

    prior_mu = base_min + 0.60 + 0.82 * (opp_c - base_min)
    sig = 2.95 if opp_s != "NT" else 3.25

    extra_ally = (1.05 if (has_opp_m and has_j) else 0.0) + 0.45 * off_aces + 0.25 * max(0, opp_t_len - 1)
    mu_friend = min(19.0, prior_mu + 0.25 * (extra_ally - 0.45))
    u_friend, wp_friend = _unit_payout_expectation(mu_friend, sig, opp_c, opp_s)

    def_stoppers = (
        (1.35 if has_opp_m else 0.0)
        + (1.15 if has_j else 0.0)
        + 0.65 * off_aces
        + 0.30 * off_prot_k
        + (0.25 if has_jc else 0.0)
        + opp_t_hon
        + 0.32 * max(0, opp_t_len - 2)
    )
    def_vuln = 0.38 * max(0, max_side_len - 4) + (
        0.42 if (opp_s in SUITS and opp_t_len == 0) else (0.18 if (opp_s in SUITS and opp_t_len == 1) else 0.0)
    )
    mu_opp = max(7.0, min(19.0, prior_mu + 0.75 * (0.85 - def_stoppers) + def_vuln))
    u_opp, wp_opp = _unit_payout_expectation(mu_opp, sig, opp_c, opp_s)

    pass_ev = p_friend * u_friend + (1.0 - p_friend) * (-u_opp)
    opp_wp = p_friend * wp_friend + (1.0 - p_friend) * wp_opp
    return {
        "pass_ev": round(pass_ev, 2),
        "opp_win_prob": round(opp_wp, 3),
        "p_friend": round(p_friend, 2),
    }


def _estimate_pass_ev(hand: list[str], state: GameState, seat: int) -> float:
    """Estimate expected score delta of passing given Friend-draft probability and opponent conditional EV."""
    return estimate_pass_profile(hand, state, seat)["pass_ev"]


class HeuristicBot:
    """Imperfect-information heuristic bot using only public history + own hand."""

    @staticmethod
    def choose_deal_miss(state: GameState, seat: int) -> dict[str, Any]:
        best_ev = max(
            analyze_declarer_contract(state.hands[seat], s, min_bid_for_suit(s))["best_ev"]
            for s in BID_SUITS
        )
        do_dm = best_ev < 1.0
        return {
            "deal_miss": do_dm,
            "chat": talk_deal_miss(seat, do_dm),
            "thought": f"휴리스틱 딜미스 판단: best_ev={best_ev:+.1f}",
        }

    @staticmethod
    def choose_bid(
        state: GameState, seat: int, chat_log: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        hand = state.hands[seat]
        rivals, rmax = _auction_rivals(state, seat)
        prof = estimate_pass_profile(hand, state, seat)
        pass_ev = prof["pass_ev"]
        opp_wp = prof["opp_win_prob"]
        min_wp_gate = 0.34 if state.contract is None else 0.18

        best_suit: str | None = None
        best_contract = 0
        best_option_ev = -9999.0
        best_wp = 0.0
        raw_best_suit: str | None = None
        raw_best_c = 0
        raw_best_ev = -9999.0
        raw_best_wp = 0.0

        for suit in BID_SUITS:
            res = analyze_declarer_contract(
                hand,
                suit,
                min_bid_for_suit(suit),
                rival_bidders=rivals,
                rival_max_contract=rmax,
            )
            valid_entries = [
                e for e in res["curve"]
                if is_valid_bid(suit, e["contract"], state.trump, state.contract)
            ]
            if not valid_entries:
                continue
            min_e = valid_entries[0]
            peak_e = max(valid_entries, key=lambda e: e["ev"])
            # Step-bid minimum legal increment, valuing post-kitty revision/suit-switch optionality
            kitty_opt = 0.45 if min_e["contract"] <= 13 else (0.25 if min_e["contract"] == 14 else 0.0)
            option_ev = round(0.55 * min_e["ev"] + 0.45 * peak_e["ev"] + kitty_opt, 2)
            if option_ev > raw_best_ev:
                raw_best_ev = option_ev
                raw_best_suit = suit
                raw_best_c = min_e["contract"]
                raw_best_wp = min_e["win_prob"]
            if min_e["win_prob"] >= min_wp_gate and option_ev > best_option_ev:
                best_option_ev = option_ev
                best_suit = suit
                best_contract = min_e["contract"]
                best_wp = min_e["win_prob"]

        suit_syms = {"S": "♠", "D": "◆", "H": "♥", "C": "♣", "NT": "NT"}
        if state.contract is None:
            threshold = pass_ev
        else:
            threshold = pass_ev + (0.35 if best_option_ev < 0.0 else 0.05)

        if best_suit and best_option_ev > threshold:
            sym = suit_syms[best_suit]
            if state.contract is not None and best_option_ev < 0.0:
                thought = (
                    f"방어적 주공 탈취 {best_contract}{sym} "
                    f"(내 승률 {best_wp*100:.0f}%·EV {best_option_ev:+.1f} > 상대 승률 {opp_wp*100:.0f}%·패스 {pass_ev:+.1f})"
                )
            else:
                thought = (
                    f"기대값 우위 입찰 {best_contract}{sym} "
                    f"(승률 {best_wp*100:.0f}%·EV {best_option_ev:+.1f} > 패스 {pass_ev:+.1f})"
                )
            return {
                "action": "bid",
                "suit": best_suit,
                "contract": best_contract,
                "chat": talk_bid(state, seat, "bid", best_suit, best_contract, chat_log=chat_log),
                "thought": thought,
            }

        opp_note = f", 상대 승률 {opp_wp*100:.0f}%" if state.contract is not None else ""
        if best_suit:
            pass_thought = (
                f"패스 기대값 우위로 패스 (최고 {best_contract}{suit_syms[best_suit]}: "
                f"승률 {best_wp*100:.0f}%, EV {best_option_ev:+.1f} <= 기준 {threshold:+.1f}{opp_note})"
            )
        elif raw_best_suit:
            pass_thought = (
                f"백런 위험(최저 승률 {min_wp_gate*100:.0f}% 미달)으로 패스 (최고 {raw_best_c}{suit_syms[raw_best_suit]}: "
                f"승률 {raw_best_wp*100:.0f}%, EV {raw_best_ev:+.1f}, 패스 {pass_ev:+.1f}{opp_note})"
            )
        else:
            pass_thought = f"추가 입찰 불가 (최고 공약 도달, 패스 {pass_ev:+.1f})"

        return {
            "action": "pass",
            "chat": talk_bid(state, seat, "pass", chat_log=chat_log),
            "thought": pass_thought,
        }

    @staticmethod
    def choose_kitty(
        state: GameState, seat: int, chat_log: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        hand13 = list(state.hands[seat])
        old_t = state.trump or "S"
        old_c = state.contract or 13
        rivals, rmax = _auction_rivals(state, seat)
        cands = [old_t]
        if old_t != "NT" and old_c + 1 <= 20:
            cands.append("NT")
        for s in SUITS:
            if s != old_t and old_c + 2 <= 20:
                cands.append(s)

        best_plan: tuple[list[str], str, int] | None = None
        best_eff_ev = -9999.0
        for cs in cands:
            min_c = old_c if cs == old_t else (old_c + 1 if cs == "NT" else old_c + 2)
            disc = choose_kitty_discard(hand13, cs, min_c)
            rem10 = [c for c in hand13 if c not in disc]
            disc_pts = sum(1 for c in disc if is_point_card(c))
            res = analyze_declarer_contract(
                rem10,
                cs,
                min_c,
                discarded_pts=disc_pts,
                post_kitty=True,
                rival_bidders=rivals,
                rival_max_contract=rmax,
            )
            for e in res["curve"]:
                c = e["contract"]
                if not is_valid_revision(old_t, old_c, cs, c):
                    continue
                if c > min_c and e["win_prob"] < 0.36:
                    continue
                eff_ev = e["ev"] - (1.0 if cs != old_t else 0.0)
                if eff_ev > best_eff_ev:
                    best_eff_ev = eff_ev
                    best_plan = (disc, cs, c)

        if not best_plan:
            best_plan = (choose_kitty_discard(hand13, old_t, old_c), old_t, old_c)
        disc_out, suit_out, cont_out = best_plan
        return {
            "discard": disc_out,
            "new_suit": suit_out,
            "new_contract": cont_out,
            "chat": talk_kitty(old_t, old_c, suit_out, cont_out, state=state, seat=seat, chat_log=chat_log),
            "thought": f"버린 패: {[format_card_symbol(c) for c in disc_out]} -> {cont_out}{suit_out}",
        }

    @staticmethod
    def choose_friend(
        state: GameState, seat: int, chat_log: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        hand = state.hands[seat]
        excluded = set(hand) | set(state.discarded)
        trump = state.trump
        mighty = mighty_card(trump)

        if mighty not in excluded:
            spec = {"type": "card", "card": mighty}
            return {**spec, "chat": talk_friend(trump, spec, state=state, seat=seat, chat_log=chat_log), "thought": "마이티 보유자 프렌드 지정"}
        if JOKER not in excluded:
            spec = {"type": "card", "card": JOKER}
            return {**spec, "chat": talk_friend(trump, spec, state=state, seat=seat, chat_log=chat_log), "thought": "조커 보유자 프렌드 지정"}

        # Check Solo No-Friend when holding both Mighty & Joker
        disc_pts = sum(1 for c in state.discarded if is_point_card(c))
        c_val = state.contract or 13
        nf_res = analyze_declarer_contract(hand, trump or "S", c_val, is_no_friend=True, discarded_pts=disc_pts, post_kitty=True)
        wf_res = analyze_declarer_contract(hand, trump or "S", c_val, is_no_friend=False, discarded_pts=disc_pts, post_kitty=True)
        if nf_res["actual_win_prob"] >= 0.82 and nf_res["actual_ev"] > wf_res["actual_ev"] + 4.0:
            spec = {"type": "none"}
            return {**spec, "chat": talk_friend(trump, spec, state=state, seat=seat, chat_log=chat_log), "thought": "마이티·조커 독점 + 압도적 승률로 노프렌드 x2"}

        # Call highest missing Trump/off-suit honor not in hand or discarded kitty
        candidates: list[str] = []
        if trump in SUITS:
            candidates.extend([f"{trump}A", f"{trump}K"])
        candidates.extend(f"{s}A" for s in SUITS)
        candidates.extend(f"{s}K" for s in SUITS)
        for card in candidates:
            if card != mighty and card not in excluded:
                spec = {"type": "card", "card": card}
                return {**spec, "chat": talk_friend(trump, spec, state=state, seat=seat, chat_log=chat_log), "thought": f"핵심 승수 {format_card_symbol(card)} 보유자 프렌드 지정"}
        spec = {"type": "first_trick"}
        return {**spec, "chat": talk_friend(trump, spec, state=state, seat=seat, chat_log=chat_log), "thought": "초구 승자 프렌드"}

    @staticmethod
    def choose_play(
        state: GameState, seat: int, chat_log: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        move = HeuristicBot._choose_play_core(state, seat)
        chat, bluff_tag = talk_play(
            state, seat, move["card"], bool(move.get("joker_call", False)), chat_log=chat_log
        )
        thought = move["thought"]
        if bluff_tag:
            thought = f"{thought} | [{bluff_tag}]"
        return {**move, "chat": chat, "thought": thought}

    @staticmethod
    def _choose_play_core(
        state: GameState, seat: int, chat_log: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        del chat_log  # Table talk is purely for fun; card decisions ignore opponents' chat claims
        legal = legal_plays(state, seat)
        if len(legal) == 1:
            js_def = valid_joker_lead_suits(state)[0]
            return {"card": legal[0], "joker_suit": js_def, "joker_call": False, "chat": "", "thought": "외통 선택"}

        hand = state.hands[seat]
        seen = _seen_cards(state, seat)
        voids = _public_voids(state)
        ruling = _known_ruling_seats(state, seat)
        mighty = mighty_card(state.trump)
        jc_card = joker_call_card(state.trump)
        f_spec = state.friend_spec or {}
        f_card = f_spec.get("card") if f_spec.get("type") == "card" else None
        is_hidden_friend = (
            f_card is not None
            and f_card in hand
            and not state.friend_revealed
            and seat != state.declarer
        )
        is_confirmed_opp = (seat not in ruling) and (not is_hidden_friend)
        unseen_trumps = (
            sum(1 for r in RANKS if f"{state.trump}{r}" not in seen and f"{state.trump}{r}" != mighty)
            if state.trump in SUITS
            else 0
        )
        mighty_safe_for_me = (
            mighty in seen
            or mighty in hand
            or (seat in ruling and f_card == mighty)
        )
        allowed_js = valid_joker_lead_suits(state)

        if not state.current_trick:
            # Trick 9: MUST spend JOKER before Trick 10 powerlessness
            if state.trick_num == 9 and JOKER in legal:
                js = state.trump if (seat in ruling and state.trump in allowed_js) else max(
                    allowed_js, key=lambda s: sum(1 for c in hand if card_suit(c) == s)
                )
                return {
                    "card": JOKER,
                    "joker_suit": js,
                    "joker_call": False,
                    "chat": f"9트릭 조커({js}) 나갑니다.",
                    "thought": "10트릭 무력화 전 조커 필승 사용",
                }

            is_ft = f_spec.get("type") == "first_trick"
            if state.trick_num == 1 and seat == state.declarer:
                if is_ft:
                    safe = [c for c in legal if c not in (mighty, JOKER) and card_rank(c) not in ("A", "K")]
                    pool = [c for c in safe if not is_point_card(c)] or safe or legal
                    pick = min(pool, key=lambda c: _card_cost(c, state.trump, 1))
                    return {
                        "card": pick,
                        "joker_suit": allowed_js[0],
                        "joker_call": False,
                        "chat": f"{format_card_symbol(pick)}로 초구 프렌드 찾습니다.",
                        "thought": "초구 프렌드: 고패 아끼고 파트너 영입",
                    }
                off_aces = [
                    c for c in legal
                    if card_rank(c) == "A" and card_suit(c) != state.trump and c != mighty
                ]
                if off_aces:
                    pick = min(off_aces, key=lambda c: sum(1 for x in hand if card_suit(x) == card_suit(c)))
                    return {
                        "card": pick,
                        "joker_suit": allowed_js[0],
                        "joker_call": False,
                        "chat": f"{format_card_symbol(pick)}로 초구 선공합니다.",
                        "thought": "초구 비기루다 A로 선권 유지",
                    }

            # Tricks 2..7: Ruling party draws enemy trumps
            if seat in ruling and state.trump in SUITS and 2 <= state.trick_num <= 7 and unseen_trumps > 0:
                my_trumps = [c for c in legal if card_suit(c) == state.trump and c != mighty]
                if my_trumps:
                    if not state.friend_revealed and f_card in (f"{state.trump}A", f"{state.trump}K"):
                        low_non_pt = [c for c in my_trumps if not is_point_card(c)]
                        if low_non_pt:
                            pick = min(low_non_pt, key=lambda c: RANK_VALUE[card_rank(c)])
                            return {
                                "card": pick,
                                "joker_suit": allowed_js[0],
                                "joker_call": False,
                                "chat": f"{format_card_symbol(pick)} 기루다 돌립니다.",
                                "thought": "프렌드 기루다 A/K 합류 유도 리드",
                            }
                    top_t = max(my_trumps, key=lambda c: RANK_VALUE[card_rank(c)])
                    higher_t_unseen = any(
                        RANK_VALUE[hr] > RANK_VALUE[card_rank(top_t)]
                        and f"{state.trump}{hr}" not in seen
                        and f"{state.trump}{hr}" != mighty
                        for hr in RANKS
                    )
                    if not higher_t_unseen or mighty in hand or JOKER in hand or len(my_trumps) >= 3:
                        pick = top_t if not higher_t_unseen else min(my_trumps, key=lambda c: RANK_VALUE[card_rank(c)])
                        return {
                            "card": pick,
                            "joker_suit": allowed_js[0],
                            "joker_call": False,
                            "chat": f"{format_card_symbol(pick)} 기루다 돌립니다.",
                            "thought": "초중반 기루다 회수 플랜",
                        }

            # Lead JOKER in tricks 2..9 once Mighty is safe (or trick >= 8)
            if JOKER in legal and 2 <= state.trick_num <= 9 and (mighty_safe_for_me or state.trick_num >= 8):
                if seat in ruling and state.trump in allowed_js and unseen_trumps > 0:
                    js = state.trump
                else:
                    non_t = [s for s in allowed_js if s != state.trump] or list(allowed_js)
                    js = max(non_t, key=lambda s: sum(1 for c in hand if card_suit(c) == s and is_point_card(c)))
                return {
                    "card": JOKER,
                    "joker_suit": js,
                    "joker_call": False,
                    "chat": f"조커({js}) 나갑니다.",
                    "thought": "마이티 안전 확인 후 조커 리드",
                }

            # Trigger JokerCall if enemy might hold JOKER
            joker_held_by_ally = seat in ruling and f_card == JOKER
            if jc_card in legal and state.trick_num >= 2 and JOKER not in seen and not joker_held_by_ally:
                return {
                    "card": jc_card,
                    "joker_suit": allowed_js[0],
                    "joker_call": True,
                    "chat": "조커콜!",
                    "thought": "미출현 조커 견제",
                }

            # Boss card leads (checking enemy void / ruff risk when enemy trumps remain)
            if not (state.trick_num == 1 and seat == state.declarer and is_ft):
                enemies = [i for i in range(5) if not _is_known_teammate(state, seat, i)]
                for c in sorted(legal, key=lambda x: -_card_cost(x, state.trump, state.trick_num)):
                    if c == mighty:
                        if state.trick_num >= 6 or (
                            seat in ruling and unseen_trumps > 0 and state.trick_num >= 4
                            and not any(card_suit(x) == state.trump for x in hand)
                        ):
                            return {
                                "card": c,
                                "joker_suit": allowed_js[0],
                                "joker_call": False,
                                "chat": f"{format_card_symbol(c)} 냅니다.",
                                "thought": "마이티 확정승 리드",
                            }
                        continue
                    if c == JOKER:
                        continue
                    s = card_suit(c)
                    r = card_rank(c)
                    higher_unseen = any(
                        RANK_VALUE[hr] > RANK_VALUE[r] and f"{s}{hr}" not in seen and f"{s}{hr}" != mighty
                        for hr in RANKS
                    )
                    if higher_unseen:
                        continue
                    if state.trump == "NT" or s == state.trump or unseen_trumps == 0:
                        if s == state.trump and seat not in ruling:
                            continue
                        return {
                            "card": c,
                            "joker_suit": allowed_js[0],
                            "joker_call": False,
                            "chat": f"{format_card_symbol(c)} 냅니다.",
                            "thought": "해당 무늬 최고패(보스) 리드",
                        }
                    enemy_void = any(s in voids[e] for e in enemies)
                    seen_in_s = sum(1 for hr in RANKS if f"{s}{hr}" in seen)
                    if not enemy_void and seen_in_s <= 6:
                        return {
                            "card": c,
                            "joker_suit": allowed_js[0],
                            "joker_call": False,
                            "chat": f"{format_card_symbol(c)} 냅니다.",
                            "thought": "보이드 위험 없는 비기루다 보스 리드",
                        }

            # Safe low non-point lead (Opposition avoids trump & declarer voids; hidden friend protects Friend card)
            pool = [c for c in legal if not is_point_card(c) and c not in (mighty, JOKER)]
            if is_hidden_friend and f_card in pool and len(pool) > 1:
                pool = [c for c in pool if c != f_card]
            if seat not in ruling and state.trump in SUITS:
                nt_pool = [c for c in pool if card_suit(c) != state.trump]
                if nt_pool:
                    pool = nt_pool
            if is_confirmed_opp and state.declarer is not None and unseen_trumps > 0 and pool:
                no_decl_void = [c for c in pool if card_suit(c) not in voids[state.declarer]]
                if no_decl_void:
                    pool = no_decl_void
                other_defs = [
                    i
                    for i in range(5)
                    if i not in (seat, state.declarer)
                    and (not state.friend_revealed or i != state.friend_seat)
                ]
                ally_void = [c for c in pool if any(card_suit(c) in voids[od] for od in other_defs)]
                if ally_void:
                    pool = ally_void
            pick = min(pool or legal, key=lambda c: _card_cost(c, state.trump, state.trick_num))
            c_out, t_out = _craft_strategic_chat(
                state, seat, f"{format_card_symbol(pick)} 냅니다.", "선공 안전 카드 리드"
            )
            return {
                "card": pick,
                "joker_suit": allowed_js[0],
                "joker_call": False,
                "chat": c_out,
                "thought": t_out,
            }

        # Following
        lead_s = effective_lead_suit(state)
        jc_active = is_joker_call_active(state)
        cur_win = resolve_trick_winner(state.current_trick, state.trump, state.trick_num, lead_s, jc_active)
        cur_win_card = next(p.card for p in state.current_trick if p.seat == cur_win)
        trick_pts = sum(1 for p in state.current_trick if is_point_card(p.card))
        is_last = len(state.current_trick) == 4

        def _ally_win_is_safe() -> bool:
            if is_last or cur_win_card == mighty:
                return True
            if cur_win_card == JOKER and state.trick_num not in (1, 10) and not jc_active and mighty_safe_for_me:
                return True
            cw_s = card_suit(cur_win_card)
            cw_r = card_rank(cur_win_card)
            if state.trump in SUITS and cw_s == state.trump:
                higher_t = any(
                    RANK_VALUE[hr] > RANK_VALUE[cw_r] and f"{state.trump}{hr}" not in seen and f"{state.trump}{hr}" != mighty
                    for hr in RANKS
                )
                return not higher_t and (mighty_safe_for_me or state.trick_num >= 7)
            if cw_s == lead_s and cw_r == "A":
                rem_seats = [(seat + k) % 5 for k in range(1, 5 - len(state.current_trick) + 1)]
                if state.trump in SUITS and unseen_trumps > 0 and any(lead_s in voids[rs] for rs in rem_seats):
                    return False
                seen_in_ls = sum(1 for hr in RANKS if f"{lead_s}{hr}" in seen)
                return seen_in_ls <= 7
            return False

        if _is_known_teammate(state, seat, cur_win):
            if _ally_win_is_safe():
                feed_pts = [
                    c for c in legal
                    if is_point_card(c) and c != mighty
                    and (card_rank(c) != "A" or state.trick_num >= 8 or card_suit(c) == lead_s)
                    and not (card_suit(c) == state.trump and card_rank(c) in ("A", "K") and state.trick_num < 8)
                ]
                if feed_pts:
                    pick = f_card if (is_hidden_friend and f_card in feed_pts) else min(
                        feed_pts, key=lambda c: _card_cost(c, state.trump, state.trick_num)
                    )
                    return {
                        "card": pick,
                        "joker_suit": allowed_js[0],
                        "joker_call": False,
                        "chat": f"{format_card_symbol(pick)} 보탭니다.",
                        "thought": f"아군 S{cur_win} 확정 우세 — 점수 지원",
                    }
            else:
                if state.trick_num == 9 and JOKER in legal and resolve_trick_winner(
                    state.current_trick + [TrickPlay(seat=seat, card=JOKER)],
                    state.trump, state.trick_num, lead_s, jc_active
                ) == seat:
                    return {
                        "card": JOKER,
                        "joker_suit": allowed_js[0],
                        "joker_call": False,
                        "chat": "9트릭 조커로 확실히 잡습니다!",
                        "thought": "10트릭 무력화 전 조커로 아군 트릭 보호",
                    }
                if trick_pts >= 2:
                    wins = [
                        c for c in legal
                        if c not in (mighty, JOKER)
                        and resolve_trick_winner(
                            state.current_trick + [TrickPlay(seat=seat, card=c)],
                            state.trump, state.trick_num, lead_s, jc_active
                        ) == seat
                    ]
                    boss_wins = [c for c in wins if card_rank(c) == "A" or card_suit(c) == state.trump]
                    if boss_wins:
                        pick = min(boss_wins, key=lambda c: _card_cost(c, state.trump, state.trick_num))
                        return {
                            "card": pick,
                            "joker_suit": allowed_js[0],
                            "joker_call": False,
                            "chat": f"{format_card_symbol(pick)}로 트릭 보호합니다.",
                            "thought": "고점 트릭 역전 방지용 아군 덮어쓰기",
                        }

            if state.trick_num >= 9 and JOKER in legal:
                return {
                    "card": JOKER,
                    "joker_suit": allowed_js[0],
                    "joker_call": False,
                    "chat": "조커 버립니다.",
                    "thought": "10트릭 무력화 예정 조커 미리 소진",
                }
            non_pts = [c for c in legal if not is_point_card(c) and c not in (mighty, JOKER)]
            if is_hidden_friend and f_card in non_pts and not _ally_win_is_safe() and len(non_pts) > 1:
                non_pts = [c for c in non_pts if c != f_card]
            pick = min(non_pts or legal, key=lambda c: _card_cost(c, state.trump, state.trick_num))
            return {
                "card": pick,
                "joker_suit": allowed_js[0],
                "joker_call": False,
                "chat": f"{format_card_symbol(pick)} 보탭니다.",
                "thought": f"아군 S{cur_win} 우세 — 저패 처리",
            }

        # Opponent currently winning
        winning_cards = [
            c for c in legal
            if resolve_trick_winner(
                state.current_trick + [TrickPlay(seat=seat, card=c)],
                state.trump, state.trick_num, lead_s, jc_active
            ) == seat
        ]
        if state.trick_num == 9 and JOKER in winning_cards:
            return {
                "card": JOKER,
                "joker_suit": allowed_js[0],
                "joker_call": False,
                "chat": "9트릭 조커로 회수합니다!",
                "thought": "10트릭 무력화 전 조커 필승 회수",
            }

        skip_overtake = False
        if (
            is_confirmed_opp
            and not state.friend_revealed
            and cur_win != state.declarer
            and winning_cards
        ):
            rem_seats = [(seat + k) % 5 for k in range(1, 5 - len(state.current_trick) + 1)]
            decl_behind = state.declarer in rem_seats
            if not decl_behind:
                lead_ace = f"{lead_s}A" if lead_s in SUITS else None
                if trick_pts >= 2 and lead_ace and lead_ace in winning_cards and lead_ace != mighty:
                    return {
                        "card": lead_ace,
                        "joker_suit": allowed_js[0],
                        "joker_call": False,
                        "chat": f"{format_card_symbol(lead_ace)}로 점수 회수합니다.",
                        "thought": "주공 후순위 아님 — 고점 트릭 A 회수",
                    }
                skip_overtake = True
            elif (
                cur_win_card in (mighty, JOKER)
                or card_rank(cur_win_card) == "A"
                or (state.trump in SUITS and card_suit(cur_win_card) == state.trump)
            ):
                skip_overtake = True

        if winning_cards and not skip_overtake:
            cw_known_ruling = (cur_win == state.declarer) or (
                state.friend_revealed and cur_win == state.friend_seat
            )
            if cw_known_ruling and trick_pts >= 3:
                pick = min(winning_cards, key=lambda c: _card_cost(c, state.trump, state.trick_num))
                return {
                    "card": pick,
                    "joker_suit": allowed_js[0],
                    "joker_call": False,
                    "chat": f"{format_card_symbol(pick)}로 막습니다!",
                    "thought": f"여당 3+점 수비 차단 {format_card_symbol(pick)}",
                }
            filtered = list(winning_cards)
            if JOKER in filtered and not mighty_safe_for_me and not is_last and trick_pts <= 1 and state.trick_num < 8:
                filtered = [c for c in filtered if c != JOKER]
            if mighty in filtered and trick_pts <= 1 and state.trick_num < 6 and not (is_last and trick_pts >= 1):
                filtered = [c for c in filtered if c != mighty]
            if filtered:
                cheapest = min(filtered, key=lambda c: _card_cost(c, state.trump, state.trick_num))
                if not (cheapest in (mighty, JOKER) and trick_pts == 0 and state.trick_num < 8):
                    return {
                        "card": cheapest,
                        "joker_suit": allowed_js[0],
                        "joker_call": False,
                        "chat": f"{format_card_symbol(cheapest)}로 잡습니다.",
                        "thought": f"최소 비용 승리 카드 {format_card_symbol(cheapest)} 선택",
                    }

        # Cannot or choose not to win
        if state.trick_num >= 9 and JOKER in legal:
            return {
                "card": JOKER,
                "joker_suit": allowed_js[0],
                "joker_call": False,
                "chat": "조커 버립니다.",
                "thought": "무력화 예정 조커 처리",
            }
        non_pts = [c for c in legal if not is_point_card(c) and c not in (mighty, JOKER)]
        if is_hidden_friend and f_card in non_pts and len(non_pts) > 1:
            non_pts = [c for c in non_pts if c != f_card]
        pick = min(non_pts or legal, key=lambda c: _card_cost(c, state.trump, state.trick_num))
        c_out, t_out = _craft_strategic_chat(
            state, seat, f"{format_card_symbol(pick)} 버립니다.", "승리 불가 — 최소 패 버림"
        )
        return {
            "card": pick,
            "joker_suit": allowed_js[0],
            "joker_call": False,
            "chat": c_out,
            "thought": t_out,
        }
