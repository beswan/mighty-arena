"""Perfect-Information Optimal Bot (전패열람 최선 휴리스틱) for Mighty Arena."""

from __future__ import annotations

from typing import Any

from .evaluator import analyze_declarer_contract
from .heuristic_bot import choose_kitty_discard
from .table_talk import talk_bid, talk_deal_miss, talk_friend, talk_kitty, talk_play
from .rules import (
    BID_SUITS,
    JOKER,
    RANK_VALUE,
    SUITS,
    GameState,
    TrickPlay,
    apply_play,
    card_rank,
    card_suit,
    format_card_symbol,
    is_point_card,
    is_valid_bid,
    is_valid_revision,
    joker_call_card,
    legal_plays,
    mighty_card,
    min_bid_for_suit,
    resolve_trick_winner,
    sort_hand,
    valid_joker_lead_suits,
)


def _true_friend_seat(state: GameState) -> int | None:
    if state.friend_seat is not None:
        return state.friend_seat
    spec = state.friend_spec or {}
    if spec.get("type") == "card":
        target = spec.get("card")
        for s in range(5):
            if target in state.hands[s]:
                return s
        if target in state.discarded:
            return state.declarer
    elif spec.get("type") == "player":
        return spec.get("seat")
    return None


def _is_teammate(state: GameState, seat_a: int, seat_b: int) -> bool:
    if seat_a == seat_b:
        return True
    decl = state.declarer
    if decl is None:
        return False
    friend = _true_friend_seat(state)
    ruling = {decl}
    if friend is not None:
        ruling.add(friend)
    return (seat_a in ruling) == (seat_b in ruling)


def _card_power(card: str, trump: str | None, trick_num: int = 2) -> float:
    if card == mighty_card(trump):
        return 100.0
    if card == JOKER:
        if trick_num >= 9:
            return 0.5
        return 85.0
    s = card_suit(card)
    r = card_rank(card)
    val = float(RANK_VALUE.get(r or "2", 2))
    if s == trump:
        val += 20.0
    if is_point_card(card):
        val += 1.5
    return val


class OmniscientBot:
    """Perfect-information solver that inspects all 5 hands and picks the optimal move."""

    @staticmethod
    def _best_partner_friend(
        state: GameState, seat: int, chat_log: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        mighty = mighty_card(state.trump)
        for s in range(5):
            if s != seat and mighty in state.hands[s]:
                spec = {"type": "card", "card": mighty}
                return {**spec, "chat": talk_friend(state.trump, spec, state=state, seat=seat, chat_log=chat_log), "thought": f"전패열람: S{s}가 마이티 보유"}
        for s in range(5):
            if s != seat and JOKER in state.hands[s]:
                spec = {"type": "card", "card": JOKER}
                return {**spec, "chat": talk_friend(state.trump, spec, state=state, seat=seat, chat_log=chat_log), "thought": f"전패열람: S{s}가 조커 보유"}
        best_s = max(
            (s for s in range(5) if s != seat),
            key=lambda s: sum(_card_power(c, state.trump, 2) for c in state.hands[s]),
        )
        spec = {"type": "player", "seat": best_s}
        return {**spec, "chat": talk_friend(state.trump, spec, state=state, seat=seat, chat_log=chat_log), "thought": f"전패열람 최강 파트너 S{best_s}"}

    @staticmethod
    def _rollout_ruling_points(
        state: GameState,
        declarer: int,
        trump: str,
        post_kitty_hand: list[str],
        discarded: list[str],
        friend_spec: dict[str, Any] | None = None,
    ) -> tuple[int, int]:
        """Simulate all 10 tricks with perfect info and return (ruling_points, opp_points)."""
        sim = GameState(
            game_num=state.game_num,
            dealer=state.dealer,
            hands=[list(h) for h in state.hands],
            kitty=list(state.kitty),
            phase="trick_play",
            declarer=declarer,
            trump=trump,
            contract=12 if trump == "NT" else 13,
            discarded=list(discarded),
        )
        sim.hands[declarer] = sort_hand(list(post_kitty_hand), trump)
        f_spec = dict(friend_spec) if friend_spec is not None else OmniscientBot._best_partner_friend(sim, declarer)
        sim.friend_spec = f_spec
        if f_spec.get("type") == "player":
            sim.friend_seat = f_spec["seat"]
            sim.friend_revealed = True
        sim.trick_num = 1
        sim.lead_seat = declarer
        sim.current_turn = declarer

        while sim.phase == "trick_play":
            s = sim.current_turn
            p = OmniscientBot.choose_play(sim, s, quiet=True)
            c = p["card"]
            leg = legal_plays(sim, s)
            if c not in leg:
                c = leg[0]
            apply_play(sim, s, c, joker_suit=p.get("joker_suit"), joker_call=bool(p.get("joker_call")))

        if sim.result:
            return sim.result["ruling_points"], sim.result["opp_points"]
        return 0, 20

    @staticmethod
    def choose_deal_miss(state: GameState, seat: int) -> dict[str, Any]:
        hand13 = state.hands[seat] + state.kitty
        best_ev = -9999.0
        for s in BID_SUITS:
            mc = min_bid_for_suit(s)
            disc = choose_kitty_discard(hand13, s, mc)
            rem = [c for c in hand13 if c not in disc]
            res = analyze_declarer_contract(
                rem, s, mc, discarded_pts=sum(1 for c in disc if is_point_card(c)), post_kitty=True
            )
            if res["best_ev"] > best_ev:
                best_ev = res["best_ev"]
        do_dm = best_ev < 2.0
        return {
            "deal_miss": do_dm,
            "chat": talk_deal_miss(seat, do_dm),
            "thought": f"전패열람 바닥포함 평가: best_ev={best_ev:+.1f}",
        }

    @staticmethod
    def choose_bid(
        state: GameState, seat: int, chat_log: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        hand13 = state.hands[seat] + state.kitty
        rivals = len(
            {b.get("seat") for b in state.bid_history if b.get("action") == "bid" and b.get("seat") != seat}
        )
        rmax = max(
            (int(b.get("contract") or 0) for b in state.bid_history if b.get("action") == "bid" and b.get("seat") != seat),
            default=0,
        )

        pass_ev = 0.0
        opp_wp = 0.0
        if state.contract is not None and state.highest_bidder is not None and state.highest_bidder != seat:
            opp = state.highest_bidder
            opp_s = state.trump or "S"
            opp_c = state.contract
            opp_h13 = list(state.hands[opp]) + list(state.kitty)
            opp_disc = choose_kitty_discard(opp_h13, opp_s, opp_c)
            opp_rem = [c for c in opp_h13 if c not in opp_disc]
            tmp = GameState(
                state.game_num, state.dealer, [list(h) for h in state.hands], list(state.kitty), trump=opp_s
            )
            tmp.declarer = opp
            tmp.hands[opp] = opp_rem
            tmp.discarded = list(opp_disc)
            opp_f = OmniscientBot._best_partner_friend(tmp, opp)
            tmp.friend_spec = {k: v for k, v in opp_f.items() if k in ("type", "card", "seat")}
            is_nf = tmp.friend_spec.get("type") == "none"
            opp_res = analyze_declarer_contract(
                opp_rem,
                opp_s,
                opp_c,
                is_no_friend=is_nf,
                discarded_pts=sum(1 for c in opp_disc if is_point_card(c)),
                post_kitty=True,
            )
            opp_wp = opp_res["actual_win_prob"]
            opp_unit_ev = opp_res["actual_ev"] / (4.0 if is_nf else 2.0)
            pass_ev = round(opp_unit_ev if _true_friend_seat(tmp) == seat else -opp_unit_ev, 2)

        min_wp = 0.34 if state.contract is None else 0.18
        best_suit = None
        best_contract = 0
        best_ev = -9999.0
        best_wp = 0.0

        for suit in BID_SUITS:
            mc = min_bid_for_suit(suit)
            disc = choose_kitty_discard(hand13, suit, mc)
            rem = [c for c in hand13 if c not in disc]
            res = analyze_declarer_contract(
                rem,
                suit,
                mc,
                discarded_pts=sum(1 for c in disc if is_point_card(c)),
                post_kitty=True,
                rival_bidders=rivals,
                rival_max_contract=rmax,
            )
            valid_entries = [
                e for e in res["curve"]
                if is_valid_bid(suit, e["contract"], state.trump, state.contract) and e["win_prob"] >= min_wp
            ]
            if not valid_entries:
                continue
            min_e = valid_entries[0]
            peak_e = max(valid_entries, key=lambda e: e["ev"])
            if peak_e["ev"] > best_ev:
                best_ev = peak_e["ev"]
                best_suit = suit
                best_contract = min_e["contract"]
                best_wp = min_e["win_prob"]

        threshold = 0.0 if state.contract is None else pass_ev + (0.35 if best_ev < 0.0 else 0.05)
        if best_suit and best_ev > threshold:
            sym = {"S": "♠", "D": "◆", "H": "♥", "C": "♣", "NT": "NT"}[best_suit]
            if state.contract is not None and best_ev < 0.0:
                th = f"전패열람 방어적 주공 탈취 {best_contract}{sym} (승률 {best_wp*100:.0f}%·EV {best_ev:+.1f} > 상대 {opp_wp*100:.0f}%·패스 {pass_ev:+.1f})"
            else:
                th = f"전패열람 바닥포함 최적 입찰 {best_contract}{sym} (기대값 {best_ev:+.1f} > 패스 {pass_ev:+.1f})"
            return {
                "action": "bid",
                "suit": best_suit,
                "contract": best_contract,
                "chat": talk_bid(state, seat, "bid", best_suit, best_contract, chat_log=chat_log),
                "thought": th,
            }
        return {
            "action": "pass",
            "chat": talk_bid(state, seat, "pass", chat_log=chat_log),
            "thought": f"수익성·탈취 우위 입찰 없음 (패스 EV {pass_ev:+.1f})",
        }

    @staticmethod
    def choose_kitty(
        state: GameState, seat: int, chat_log: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        hand13 = list(state.hands[seat])
        old_t = state.trump or "S"
        old_c = state.contract or 13
        suit_cnt = {s: sum(1 for c in hand13 if card_suit(c) == s) for s in SUITS}

        cands = [old_t]
        if old_t != "NT" and old_c + 1 <= 20:
            cands.append("NT")
        for s in SUITS:
            if s != old_t and suit_cnt[s] >= 5 and old_c + 2 <= 20:
                cands.append(s)

        best_suit = old_t
        best_c = old_c
        best_disc = choose_kitty_discard(hand13, old_t, old_c)
        best_payout = -9999.0
        best_sim_pts = 0

        for cs in cands:
            min_c = old_c if cs == old_t else (old_c + 1 if cs == "NT" else old_c + 2)
            disc = choose_kitty_discard(hand13, cs, min_c)
            rem = [c for c in hand13 if c not in disc]
            tmp = GameState(
                state.game_num, state.dealer, [list(h) for h in state.hands], list(state.kitty), trump=cs
            )
            tmp.hands[seat] = rem
            tmp.discarded = disc
            friend_options = [
                (False, OmniscientBot._best_partner_friend(tmp, seat)),
                (True, {"type": "none"}),
            ]
            for is_nf, f_spec in friend_options:
                sim_pts, opp_pts = OmniscientBot._rollout_ruling_points(state, seat, cs, rem, disc, f_spec)
                # Solo controls every lead (1-pt buffer); Partner hand can slip (3-pt buffer, keep raises conservative)
                if is_nf:
                    cand_c = max(min_c, min(19, sim_pts - 1))
                    eff_pts = max(0, sim_pts - 1)
                else:
                    cand_c = max(min_c, min(16, sim_pts - 3))
                    eff_pts = max(0, sim_pts - 3)
                if not is_valid_revision(old_t, old_c, cs, cand_c):
                    continue
                base_min = 12 if cs == "NT" else 13
                nt_m = 2 if cs == "NT" else 1
                nf_m = 2 if is_nf else 1
                share = 4 if is_nf else 2
                if eff_pts >= cand_c:
                    b_s = (eff_pts - cand_c + 1) + 2 * (cand_c - base_min)
                    run_m = 2 if eff_pts == 20 else 1
                    payout = float(share * b_s * nt_m * nf_m * run_m)
                else:
                    b_s = cand_c - eff_pts
                    br_m = 2 if opp_pts >= 10 else 1
                    payout = -float(share * b_s * nt_m * nf_m * br_m)

                if payout > best_payout:
                    best_payout = payout
                    best_suit = cs
                    best_c = cand_c
                    best_disc = disc
                    best_sim_pts = sim_pts

        return {
            "discard": best_disc,
            "new_suit": best_suit,
            "new_contract": best_c,
            "chat": talk_kitty(old_t, old_c, best_suit, best_c, state=state, seat=seat, chat_log=chat_log),
            "thought": f"전패열람 바닥 버리기: {[format_card_symbol(c) for c in best_disc]} (롤아웃 {best_sim_pts}점 -> {best_c}{best_suit})",
        }

    @staticmethod
    def choose_friend(
        state: GameState, seat: int, chat_log: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        partner_spec = OmniscientBot._best_partner_friend(state, seat, chat_log=chat_log)
        p_pts, _ = OmniscientBot._rollout_ruling_points(
            state, seat, state.trump or "S", state.hands[seat], state.discarded, partner_spec
        )
        nf_pts, _ = OmniscientBot._rollout_ruling_points(
            state, seat, state.trump or "S", state.hands[seat], state.discarded, {"type": "none"}
        )
        c = state.contract or 13
        base_min = 12 if state.trump == "NT" else 13
        if nf_pts >= c + 1:
            nf_pay = 4 * ((nf_pts - c + 1) + 2 * (c - base_min)) * 2 * (2 if nf_pts == 20 else 1)
            p_pay = (
                2 * (((p_pts - c + 1) + 2 * (c - base_min)) * (2 if p_pts == 20 else 1))
                if p_pts >= c
                else -1
            )
            if nf_pay > p_pay:
                spec = {"type": "none"}
                return {
                    **spec,
                    "chat": talk_friend(state.trump, spec, state=state, seat=seat, chat_log=chat_log),
                    "thought": f"전패열람: 노프렌드 롤아웃 {nf_pts}점 (기대수익 {nf_pay} > {p_pay})",
                }
        return partner_spec

    @staticmethod
    def choose_play(
        state: GameState,
        seat: int,
        quiet: bool = False,
        chat_log: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        legal = legal_plays(state, seat)
        allowed_js = valid_joker_lead_suits(state)
        if len(legal) == 1:
            chat_out, btag = ("", "") if quiet else talk_play(state, seat, legal[0], False, chat_log=chat_log)
            th = f"외통 선택 | [{btag}]" if btag else "외통 선택"
            return {
                "card": legal[0],
                "joker_suit": allowed_js[0],
                "joker_call": False,
                "chat": chat_out,
                "thought": th,
            }
        is_lead = len(state.current_trick) == 0
        jc_card = joker_call_card(state.trump)
        mighty = mighty_card(state.trump)

        candidates: list[tuple[str, str | None, bool]] = []
        for c in legal:
            if is_lead and c == JOKER:
                for js in allowed_js:
                    candidates.append((c, js, False))
            elif is_lead and c == jc_card and state.trick_num >= 2:
                opp_has_joker = any(
                    JOKER in state.hands[s] and not _is_teammate(state, seat, s)
                    for s in range(5)
                )
                candidates.append((c, None, opp_has_joker))
            else:
                candidates.append((c, None, False))

        best_cand = candidates[0]
        best_val = -1e9
        for card, j_suit, j_call in candidates:
            val = OmniscientBot._evaluate_candidate(state, seat, card, j_suit, j_call, mighty)
            if val > best_val:
                best_val = val
                best_cand = (card, j_suit, j_call)

        c_out, js_out, jc_out = best_cand
        chat_out, btag = ("", "") if quiet else talk_play(state, seat, c_out, jc_out, chat_log=chat_log)
        thought = f"전패열람 최적 수: {format_card_symbol(c_out)} (평가치 {best_val:+.2f})"
        if btag:
            thought = f"{thought} | [{btag}]"
        return {
            "card": c_out,
            "joker_suit": js_out or allowed_js[0],
            "joker_call": jc_out,
            "chat": chat_out,
            "thought": thought,
        }

    @staticmethod
    def _evaluate_candidate(
        state: GameState,
        seat: int,
        card: str,
        j_suit: str | None,
        j_call: bool,
        mighty: str,
    ) -> float:
        sim_plays = list(state.current_trick) + [
            TrickPlay(seat=seat, card=card, joker_suit=j_suit, joker_call=j_call)
        ]
        lead_s = j_suit if sim_plays[0].card == JOKER else card_suit(sim_plays[0].card)
        jc_active = sim_plays[0].joker_call

        played_seats = {p.seat for p in sim_plays}
        rem_order: list[int] = []
        cur = (seat + 1) % 5
        while len(played_seats) + len(rem_order) < 5:
            if cur not in played_seats:
                rem_order.append(cur)
            cur = (cur + 1) % 5

        def _pool_for(s_idx: int) -> list[str]:
            rem_hand = state.hands[s_idx]
            if jc_active and JOKER in rem_hand:
                return [JOKER, mighty] if mighty in rem_hand else [JOKER]
            suit_cards = [c for c in rem_hand if card_suit(c) == lead_s and c != mighty]
            if suit_cards:
                res = list(suit_cards)
                if mighty in rem_hand:
                    res.append(mighty)
                if JOKER in rem_hand:
                    res.append(JOKER)
                return res
            return list(rem_hand)

        for idx, r_seat in enumerate(rem_order):
            pool = _pool_for(r_seat)
            cur_win = resolve_trick_winner(sim_plays, state.trump, state.trick_num, lead_s, jc_active)
            later_seats = rem_order[idx + 1 :]

            if _is_teammate(state, r_seat, cur_win):
                enemy_can_beat = False
                for ls in later_seats:
                    if not _is_teammate(state, r_seat, ls):
                        if any(
                            resolve_trick_winner(
                                sim_plays + [TrickPlay(seat=ls, card=ec)],
                                state.trump, state.trick_num, lead_s, jc_active
                            ) == ls
                            for ec in _pool_for(ls)
                        ):
                            enemy_can_beat = True
                            break
                if not enemy_can_beat:
                    pts = [
                        c for c in pool
                        if is_point_card(c) and c != mighty and (card_rank(c) != "A" or state.trick_num >= 8)
                    ]
                    non_pts = [c for c in pool if not is_point_card(c) and c != JOKER]
                    pick = (
                        min(pts, key=lambda c: _card_power(c, state.trump, state.trick_num))
                        if pts
                        else min(non_pts or pool, key=lambda c: _card_power(c, state.trump, state.trick_num))
                    )
                else:
                    wins = [
                        c for c in pool
                        if resolve_trick_winner(
                            sim_plays + [TrickPlay(seat=r_seat, card=c)],
                            state.trump, state.trick_num, lead_s, jc_active
                        ) == r_seat
                    ]
                    non_pts = [c for c in pool if not is_point_card(c) and c != JOKER]
                    pick = (
                        min(wins, key=lambda c: _card_power(c, state.trump, state.trick_num))
                        if wins
                        else min(non_pts or pool, key=lambda c: _card_power(c, state.trump, state.trick_num))
                    )
            else:
                wins = [
                    c for c in pool
                    if resolve_trick_winner(
                        sim_plays + [TrickPlay(seat=r_seat, card=c)],
                        state.trump, state.trick_num, lead_s, jc_active
                    ) == r_seat
                ]
                non_pts = [c for c in pool if not is_point_card(c) and c != JOKER]
                pick = (
                    min(wins, key=lambda c: _card_power(c, state.trump, state.trick_num))
                    if wins
                    else min(non_pts or pool, key=lambda c: _card_power(c, state.trump, state.trick_num))
                )
            sim_plays.append(TrickPlay(seat=r_seat, card=pick))

        winner = resolve_trick_winner(sim_plays, state.trump, state.trick_num, lead_s, jc_active)
        trick_pts = sum(1 for p in sim_plays if is_point_card(p.card))
        team_won = _is_teammate(state, seat, winner)

        if state.trick_num == 1 and seat == state.declarer and (state.friend_spec or {}).get("type") == "first_trick" and winner == seat:
            return -50.0

        score = (2.6 * trick_pts + 1.2) if team_won else (-2.6 * trick_pts - 0.6)

        if j_call and any(JOKER in state.hands[s] and not _is_teammate(state, seat, s) for s in range(5)):
            score += 6.5

        if state.trump in SUITS and 2 <= state.trick_num <= 7 and state.declarer is not None and _is_teammate(state, seat, state.declarer):
            enemy_trumps_pulled = sum(
                1 for p in sim_plays
                if not _is_teammate(state, seat, p.seat) and card_suit(p.card) == state.trump
            )
            score += enemy_trumps_pulled * 0.9

        score -= _card_power(card, state.trump, state.trick_num) * 0.03
        if not team_won and is_point_card(card):
            score -= 3.0
        return score
