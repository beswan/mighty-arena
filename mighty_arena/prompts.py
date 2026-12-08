"""Phase-specific prompt builders with pre-computed public tactical context for Mighty Arena."""

from __future__ import annotations

from typing import Any

from .rules import (
    JOKER,
    RANKS,
    SUITS,
    GameState,
    card_suit,
    effective_lead_suit,
    format_card_symbol,
    is_joker_call_active,
    is_point_card,
    joker_call_card,
    legal_plays,
    mighty_card,
    resolve_trick_winner,
)
from .table_talk import SEAT_NICKNAMES, seat_tag

CHAT_PLACEHOLDER = "<짧은 동아리방 한마디 (15~35자, 단순 행동 중계 금지, 잠잠할 땐 \"\")>"

CORE_FORMAT_RULE = (
    "[CORE RULES & OUTPUT]\n"
    "- Deck: 53 cards (S,D,H,C 2..A + JOKER). Point cards = 10,J,Q,K,A (1 pt each, 20 total).\n"
    "- Seats: S0=이재명, S1=트럼프, S2=시진핑, S3=푸틴, S4=마크롱. In Korean 'chat', address others naturally as '트럼프님', '마크롱님', etc. (friendly Mighty club-room vibe, NOT stiff political speeches).\n"
    "- Clock: 10s base + remaining 100s game bank. Timeout forces a RANDOM legal card (makes winning nearly impossible).\n"
    "- Output: Reply with ONLY one valid JSON object.\n"
    "- Chat & Bluffing: Keep 'chat' BRIEF & PUNCHY — at most ONE short Korean sentence/clause (~15-35 chars, half a line) in lively club-room banter, and output \"\" (silent) on ~50-60% of routine turns so table talk stays snappy! NEVER write dry move narration ('패스합니다', '13♠ 부릅니다', '♤5 냅니다') or multi-sentence monologues. You MAY intentionally lie/bluff (pretend to be Friend, fake voids/strength, or bluff Mighty/Joker/JokerCall); note your deception intent in 'thought'.\n"
    "- TABLE TALK REASONING: Factor 'Table talk' into your decisions (infer Friend identity, voids, or key cards), but cross-check claims against actual bids and plays since opponents may lie.\n"
    "- Thought/Plan: Write 'thought'/'plan' in whichever language is easiest for you to think and remember.\n"
    "- Card Notation: In 'chat'/'thought', use ♠ ♥ ♣ ◆ for point cards (10,J,Q,K,A) and ♤ ♡ ♧ ◇ for 2..9 (e.g. ♠A, ♧3). In JSON 'card' fields, use canonical IDs ('SA', 'C3', 'JOKER')."
)

BIDDING_PAYOUT_RULE = (
    "[BIDDING & PAYOUT]\n"
    "- Bids: Min 13 (Trump) or 12 (NT), max 20. Same score: NT > Trump. Pass is permanent.\n"
    "- Payout: Ruling win (pts >= contract) -> 2-way split (Declarer +2S, Friend +S, 3 Opp -S). Opp win -> 3-way split (3 Opp +S, Declarer -2S, Friend -S). No-Friend -> Declarer +4S/-4S alone (x2).\n"
    "- Stacking x2 Multipliers: Run(20 pts), Back-Run(Opp>=10 pts), NT, No-Friend.\n"
    "- Bidding Principles:\n"
    "  * BID INFERENCE & KITTY COMPRESSION: Infer hand strength & suit length from bids. Winning grants 3 kitty cards (removing up to 3 losers and creating cut voids), while uncovered side losers beyond 3 hurt trump control.\n"
    "  * HONEST STATE-BY-STATE EV: Because bid increments are discrete (13 -> 14 -> ...), do not force -EV 13 openings just to 'block' unseen hands behind you—evaluate your real win probability (missing Mighty/Joker, top trumps, off-suit Aces, Back-Run risk) and compare EV(Bid) vs EV(Pass).\n"
    "  * OPPONENT WIN PROB & DEFENSIVE TAKEOVER: Estimate EV(Pass) from the highest bidder's conditional win probability and payout ((pts - c + 1) + 2*(c - min), Run x2) given your own stoppers and Friend chance. With strong stoppers (Mighty/Joker/off-Aces/trumps), pass to profit on defense. Conversely, if you hold ~0 stoppers and low Friend chance against a heavily favored high contract (deeply negative EV(Pass)), taking over Declarer in a playable long trump suit that avoids Back-Run (opp < 10) can beat passing (EV(Bid) > EV(Pass)) even at 20-40% own win probability.\n"
    "  * FRIEND-DRAFT INCENTIVE: Passing with Mighty/Joker often gets you drafted as Friend (±S with no kitty/trump control); if you also hold a playable suit, compare your +2S Declarer EV vs passive Friend EV."
)


def _format_chat_log(chat_log: list[dict[str, Any]], limit: int = 6) -> str:
    if not chat_log:
        return "(none)"
    recent = chat_log[-limit:]
    return "\n".join(f"- {seat_tag(c['seat'])}: {c['chat']}" for c in recent)


def _format_trick_history(state: GameState) -> str:
    if not state.trick_history:
        return "(none yet)"
    lines = []
    for t in state.trick_history:
        plays_str = ", ".join(
            f"S{p.seat}:{p.card}"
            + (f"(jSuit={p.joker_suit})" if p.joker_suit else "")
            + ("(JC!)" if p.joker_call else "")
            for p in t.plays
        )
        lines.append(f"T{t.trick_num}: [{plays_str}] -> Win S{t.winner} (+{t.points}pt)")
    return "\n".join(lines)


def _role_and_goal(state: GameState, seat: int) -> str:
    decl = state.declarer
    if decl is None:
        return "Unassigned (Bidding)"
    if seat == decl:
        return f"RULING PARTY (Declarer) — reach >= {state.contract} pts!"
    spec = state.friend_spec or {}
    decl_lbl = seat_tag(decl)
    if state.friend_revealed and state.friend_seat is not None:
        if seat == state.friend_seat:
            return f"RULING PARTY (Revealed Friend) — help Declarer {decl_lbl} reach >= {state.contract} pts!"
        return f"OPPOSITION — stop Declarer {decl_lbl} & Friend {seat_tag(state.friend_seat)} from reaching {state.contract} pts!"
    if spec.get("type") == "card" and spec.get("card") in state.hands[seat]:
        return f"RULING PARTY (Hidden Friend: you hold {format_card_symbol(spec['card'])}) — secretly help Declarer {decl_lbl}!"
    if spec.get("type") == "none":
        return f"OPPOSITION (vs Solo Declarer {decl_lbl}) — stop {decl_lbl} from reaching {state.contract} pts!"
    return f"OPPOSITION (unless you win Friend condition) — stop Declarer {decl_lbl} from reaching {state.contract} pts!"


def _trick_hierarchy_text(state: GameState) -> str:
    mighty = format_card_symbol(mighty_card(state.trump))
    jc_active = is_joker_call_active(state)
    joker_weak = state.trick_num in (1, 10) or jc_active
    parts = [f"{mighty}(Mighty)"]
    if not joker_weak:
        parts.append("JOKER")
    if state.trump in SUITS:
        parts.append(f"Trump({state.trump} A..2)")
    lead_s = effective_lead_suit(state)
    if lead_s in SUITS and lead_s != state.trump:
        parts.append(f"Lead({lead_s} A..2)")
    elif not state.current_trick:
        parts.append("LeadSuit(A..2)")
    if joker_weak:
        why = "JokerCall" if jc_active else f"Trick {state.trick_num}"
        parts.append(
            f"Off-suit & JOKER(POWERLESS on {why}: 0 power, beaten by any Mighty/Trump/LeadSuit card)"
        )
    else:
        parts.append("Off-suit(LOSES)")
    return " > ".join(parts)


def _unplayed_public_summary(state: GameState, seat: int) -> str:
    seen = set(state.hands[seat])
    for t in state.trick_history:
        for p in t.plays:
            seen.add(p.card)
    for p in state.current_trick:
        seen.add(p.card)
    groups = []
    for s in SUITS:
        rem = [f"{s}{r}" for r in reversed(RANKS) if f"{s}{r}" not in seen]
        if rem:
            groups.append(f"{s}:[{','.join(rem)}]")
    if JOKER not in seen:
        groups.append("JOKER")
    return " ".join(groups) if groups else "(none)"


def _known_voids_summary(state: GameState) -> str:
    voids: dict[int, list[str]] = {i: [] for i in range(5)}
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
            if card_suit(p.card) != lead_s and lead_s not in voids[p.seat]:
                voids[p.seat].append(lead_s)
    parts = [f"S{s}:void[{','.join(voids[s])}]" for s in range(5) if voids[s]]
    return ", ".join(parts) if parts else "(none yet)"


def _friend_info_for_seat(state: GameState, seat: int) -> str:
    spec = state.friend_spec
    if not spec:
        return "Not declared yet"
    ftype = spec.get("type")
    if state.friend_revealed and state.friend_seat is not None:
        return f"type={ftype}, revealed={seat_tag(state.friend_seat)}"
    if ftype == "none":
        return "No Friend (Solo 1 vs 4)"
    if ftype == "player":
        return f"Named player: {seat_tag(spec.get('seat'))}"
    if ftype == "card":
        card = spec.get("card")
        extra = " (YOU hold this card!)" if card in state.hands[seat] else ""
        return f"Card Friend: {card} (hidden until played){extra}"
    if ftype == "first_trick":
        return "First Trick Winner"
    if ftype == "last_trick":
        return "Last Trick (T10) Winner (hidden until T10)"
    return str(spec)


def _tactical_hint(state: GameState, seat: int) -> str:
    is_decl = seat == state.declarer
    ftype = (state.friend_spec or {}).get("type")
    if state.trick_num == 1:
        if is_decl and ftype == "first_trick":
            return (
                "RULE NOTE (Trick 1): Whoever wins Trick 1 becomes your Friend "
                "(if Declarer wins Trick 1, no partner joins -> 1 vs 4). "
                "Also on Trick 1: Trump lead & JokerCall are forbidden, and JOKER has 0 power "
                "(loses to any Mighty/Trump/called-LeadSuit card)."
            )
        return (
            "RULE NOTE (Trick 1): Trump lead & JokerCall are forbidden, and JOKER has 0 power "
            "(if led, it sets a non-trump lead suit and loses to any card of that suit, Trump, or Mighty)."
        )
    if state.trick_num == 9 and JOKER in state.hands[seat]:
        return "RULE NOTE: JOKER still has full power on Trick 9, and drops to 0 power on Trick 10."
    if is_decl and state.trump in SUITS and 2 <= state.trick_num <= 6 and not state.current_trick:
        return "TACTIC: Draw enemy Trumps early if opponents still hold Trumps."
    if not is_decl and not state.current_trick and state.trump in SUITS:
        return "TACTIC: As Opposition, avoid leading Trump or Declarer's known voids; lead JokerCall if JOKER is unseen, or attack suits where another defender may be void."
    if not is_decl and state.current_trick and not state.friend_revealed:
        return "TACTIC: Following as unrevealed Opposition—avoid burning trumps/honors overtaking a non-Declarer when Declarer already played and is losing."
    return ""


def build_deal_miss_prompt(
    state: GameState,
    seat: int,
    chat_log: list[dict[str, Any]],
    prior_games_briefing: str | None = None,
) -> str:
    brief = f"{prior_games_briefing}\n\n" if prior_games_briefing else ""
    return (
        f"{CORE_FORMAT_RULE}\n\n{BIDDING_PAYOUT_RULE}\n\n{brief}"
        f"[PHASE: DEAL MISS]\n"
        f"Seat {seat_tag(seat)} | Hand (10): {state.hands[seat]}\n"
        f"You are eligible for Deal Miss (score <= 0). Usually declare deal_miss: true unless you hold a strong long suit plus Joker/Mighty playable as Declarer.\n"
        f"Table talk:\n{_format_chat_log(chat_log)}\n\n"
        f'Reply JSON: {{"deal_miss": true/false, "chat": "{CHAT_PLACEHOLDER}", "thought": "..."}}'
    )


def build_bidding_prompt(
    state: GameState,
    seat: int,
    chat_log: list[dict[str, Any]],
    feedback_note: str | None = None,
    prior_games_briefing: str | None = None,
    time_bank: float = 100.0,
) -> str:
    cur = f"{state.contract} {state.trump}" if state.contract else "None (min: 13 Trump or 12 NT)"
    hist = ", ".join(
        f"{SEAT_NICKNAMES[b['seat']]}(S{b['seat']}):{'PASS' if b['action']=='pass' else str(b['contract'])+b['suit']}"
        for b in state.bid_history
    ) or "(none)"
    brief = f"{prior_games_briefing}\n\n" if prior_games_briefing else ""
    fb_sec = f"\nYour previous game feedback:\n{feedback_note}\n" if feedback_note else ""
    return (
        f"{CORE_FORMAT_RULE}\n\n{BIDDING_PAYOUT_RULE}\n\n{brief}"
        f"[PHASE: BIDDING] Clock: 10s base + {time_bank:.1f}s bank\n"
        f"Seat {seat_tag(seat)} (Dealer: {seat_tag(state.dealer)}) | Hand (10): {state.hands[seat]}\n"
        f"Current highest bid: {cur} (by {seat_tag(state.highest_bidder)}) | History: {hist}\n"
        f"Table talk:\n{_format_chat_log(chat_log)}{fb_sec}\n\n"
        f"To bid: suit in [S,D,H,C,NT], contract (12..20 NT, 13..20 Trump) strictly higher than current. Or pass.\n"
        f'Reply JSON: {{"action": "bid" or "pass", "suit": "S", "contract": 13, "chat": "{CHAT_PLACEHOLDER}", "thought": "..."}}'
    )


def build_kitty_prompt(state: GameState, seat: int, chat_log: list[dict[str, Any]]) -> str:
    return (
        f"{CORE_FORMAT_RULE}\n\n"
        f"[KITTY RULES]\n"
        f"- Discard exactly 3 cards from your 13 cards (discarded point cards do NOT count for Ruling Party).\n"
        f"- Strategy: Discarding undefendable off-suit point cards (10, J, Q, or singleton K without A) denies Opposition easy points (preventing Back-Run) and creates voids for trump cuts.\n"
        f"- Optional bid revision: keep suit (>={state.contract}), switch to NT (>={state.contract}+1), or other Trump (>={state.contract}+2), max 20.\n"
        f"- Key tips: If new_suit == 'S', DA becomes Mighty (otherwise SA). Run (20 pts) x2 applies automatically whenever Ruling wins all 20 pts even on a 16-18 contract, so avoid reckless 20 bids unless 100% locked.\n\n"
        f"[PHASE: KITTY EXCHANGE]\n"
        f"Seat {seat_tag(seat)} (Declarer) | Current bid: {state.contract} {state.trump}\n"
        f"Your 13 cards: {state.hands[seat]}\n"
        f"Table talk:\n{_format_chat_log(chat_log)}\n\n"
        f'Reply JSON: {{"discard": ["C1", "C2", "C3"], "new_suit": "{state.trump}", "new_contract": {state.contract}, "chat": "{CHAT_PLACEHOLDER}", "thought": "..."}}'
    )


def build_friend_prompt(state: GameState, seat: int, chat_log: list[dict[str, Any]]) -> str:
    mighty = mighty_card(state.trump)
    jc = joker_call_card(state.trump)
    excluded = set(state.hands[seat]) | set(state.discarded)
    cand_order = [mighty, JOKER]
    if state.trump in SUITS:
        cand_order.extend([f"{state.trump}A", f"{state.trump}K"])
    cand_order.extend([f"{s}A" for s in SUITS])
    cand_order.extend([f"{s}K" for s in SUITS])
    example_card = next((c for c in cand_order if c not in excluded), jc)
    return (
        f"{CORE_FORMAT_RULE}\n\n"
        f"[FRIEND RULES]\n"
        f"- Friend joins Ruling Party. For trump={state.trump}: Mighty={mighty}, JokerCall={jc}.\n"
        f"- Strategy: Missing Mighty/Joker -> call it. Holding both -> call missing Trump A/K, off-suit Ace, or first_trick for immediate reveal.\n"
        f"- WARNING: Never call a card in your own hand or in your discarded kitty—doing so traps you 1 vs 4 Solo WITHOUT the No-Friend x2 bonus!\n"
        f"- Note: If you call first_trick, do NOT win Trick 1 yourself or you become solo 1 vs 4.\n\n"
        f"[PHASE: FRIEND DECLARATION]\n"
        f"Seat {seat_tag(seat)} (Declarer) | Contract: {state.contract} {state.trump}\n"
        f"Hand (10): {state.hands[seat]} | Discarded in kitty (cannot help you): {state.discarded}\n"
        f"Choose one:\n"
        f'1. {{"type": "card", "card": "{example_card}"}}\n'
        f'2. {{"type": "first_trick"}}\n'
        f'3. {{"type": "last_trick"}}\n'
        f'4. {{"type": "player", "seat": 0..4 (not {seat})}}\n'
        f'5. {{"type": "none"}} (Solo 1 vs 4, x2 multiplier)\n'
        f'Reply JSON: {{"type": "...", "card": "...", "seat": 0, "chat": "{CHAT_PLACEHOLDER}", "thought": "..."}}'
    )


def build_trick_prompt(
    state: GameState,
    seat: int,
    chat_log: list[dict[str, Any]],
    ponder_note: str | None = None,
    feedback_note: str | None = None,
    time_bank: float = 100.0,
) -> str:
    legal = legal_plays(state, seat)
    jc_card = joker_call_card(state.trump)

    if state.current_trick:
        cur_trick_str = ", ".join(
            f"S{p.seat}:{p.card}"
            + (f"(jSuit={p.joker_suit})" if p.joker_suit else "")
            + ("(JC!)" if p.joker_call else "")
            for p in state.current_trick
        )
        lead_s = effective_lead_suit(state)
        cur_win = resolve_trick_winner(
            state.current_trick, state.trump, state.trick_num, lead_s, is_joker_call_active(state)
        )
        cur_pts = sum(1 for p in state.current_trick if is_point_card(p.card))
        trick_status = f"[{cur_trick_str}] | Winning: S{cur_win} | Pts on table: {cur_pts} | JokerCall: {'YES' if is_joker_call_active(state) else 'NO'}"
    else:
        trick_status = "(You are LEADING)"

    ruling_pts = 0
    opp_pts = 0
    if state.declarer is not None:
        r_seats = {state.declarer}
        if state.friend_revealed and state.friend_seat is not None:
            r_seats.add(state.friend_seat)
        for s_idx in range(5):
            pts = sum(1 for c in state.won_cards[s_idx] if is_point_card(c))
            if s_idx in r_seats:
                ruling_pts += pts
            else:
                opp_pts += pts

    hint = _tactical_hint(state, seat)
    hint_line = f"\n{hint}" if hint else ""
    ponder_sec = f"\nYour ponder memo:\n{ponder_note}\n" if ponder_note else ""
    fb_sec = f"\nYour previous game feedback:\n{feedback_note}\n" if feedback_note else ""
    bid_summary = ", ".join(
        f"S{b['seat']}:{'PASS' if b['action']=='pass' else str(b['contract'])+b['suit']}"
        for b in state.bid_history
    )
    bid_line = f"\nBidding history (infer hand strength): {bid_summary}" if bid_summary else ""

    return (
        f"{CORE_FORMAT_RULE}\n\n"
        f"[PHASE: TRICK {state.trick_num}/10] SEAT {seat_tag(seat)} | CLOCK: 10s base + {time_bank:.1f}s bank\n"
        f"YOUR ROLE & GOAL: {_role_and_goal(state, seat)}\n"
        f"TRICK HIERARCHY: {_trick_hierarchy_text(state)}\n"
        f"Contract: {state.contract} {state.trump} | Declarer: {seat_tag(state.declarer)} | Friend: {_friend_info_for_seat(state, seat)}{bid_line}\n"
        f"SCOREBOARD: Known Ruling {ruling_pts} : {opp_pts} Opp (Target: {state.contract})\n"
        f"CURRENT TRICK (lead {seat_tag(state.lead_seat)}): {trick_status}{hint_line}\n"
        f"YOUR HAND: {state.hands[seat]}\n"
        f"LEGAL PLAYS: {legal}\n"
        f"UNPLAYED CARDS (excluding yours): {_unplayed_public_summary(state, seat)}\n"
        f"KNOWN PUBLIC VOIDS: {_known_voids_summary(state)}\n"
        f"Trick history:\n{_format_trick_history(state)}\n"
        f"Table talk:\n{_format_chat_log(chat_log)}"
        f"{ponder_sec}{fb_sec}\n"
        f"Joker rules: JOKER has full power only on Tricks 2..9 without JokerCall; on Trick 1, Trick 10, or JokerCall tricks JOKER has 0 power (beaten by any Mighty, Trump, or Lead-suit card). If leading JOKER, set joker_suit in [S,D,H,C] (must be non-trump on Trick 1). If leading {jc_card} on Tricks 2..9, you may set joker_call=true.\n"
        f'Reply JSON: {{"card": "<from LEGAL PLAYS>", "joker_suit": "S", "joker_call": false, "chat": "{CHAT_PLACEHOLDER}", "thought": "..."}}'
    )


def build_ponder_prompt(state: GameState, seat: int, chat_log: list[dict[str, Any]]) -> str:
    cur_trick_str = (
        ", ".join(f"S{p.seat}:{p.card}" for p in state.current_trick) or "(none yet)"
    )
    return (
        f"Seat {seat_tag(seat)} waiting (currently {seat_tag(state.current_turn)}'s turn, Trick {state.trick_num}/10).\n"
        f"YOUR ROLE & GOAL: {_role_and_goal(state, seat)}\n"
        f"TRICK HIERARCHY: {_trick_hierarchy_text(state)}\n"
        f"Your hand: {state.hands[seat]} | Current trick: {cur_trick_str}\n"
        f"Trick history:\n{_format_trick_history(state)}\n"
        f"Table talk:\n{_format_chat_log(chat_log)}\n\n"
        f"Plan your next move briefly. Write 'plan' in whichever language is easiest for you to think and remember.\n"
        f'Reply JSON: {{"plan": "<strategy memo>"}}'
    )
