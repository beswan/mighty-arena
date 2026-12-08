"""Async match orchestrator: 10s+100s timer, background pondering, SSE broadcast, and logging."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import random
import time
from dataclasses import asdict
from datetime import datetime
from typing import Any

logger = logging.getLogger(__name__)

from . import __version__
from .evaluator import build_prior_games_briefing, evaluate_game
from .heuristic_bot import HeuristicBot
from .models import ModelInfo, ModelRunner, extract_json
from .omniscient_bot import OmniscientBot
from .xiao_bot import XiaoBot
from .prompts import (
    build_bidding_prompt,
    build_deal_miss_prompt,
    build_friend_prompt,
    build_kitty_prompt,
    build_ponder_prompt,
    build_trick_prompt,
)
from .rules import (
    SUITS,
    VALID_CARDS,
    GameState,
    apply_auto_claim,
    apply_play,
    can_claim_remaining_tricks,
    can_deal_miss,
    deal_game,
    format_cards_in_text,
    is_point_card,
    is_valid_bid,
    is_valid_revision,
    legal_plays,
    mighty_card,
    normalize_card_id,
    sort_hand,
)

BASE_TURN_TIME = 10.0
GAME_TIME_BANK = 100.0
PONDER_TIMEOUT = 25.0
DEFAULT_RUNS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runs")


class MatchOrchestrator:
    def __init__(self, runs_dir: str = DEFAULT_RUNS_DIR) -> None:
        self.runs_dir = runs_dir
        os.makedirs(self.runs_dir, exist_ok=True)
        self.runner = ModelRunner()
        self.models_catalog: list[ModelInfo] = []

        # Match state
        self.status: str = "idle"  # idle, running, paused, stopped
        self.seat_models: list[str] = ["mock:heuristic"] * 5
        self.seat_names: list[str] = [f"Bot {i}" for i in range(5)]
        self.ponder_enabled: bool = True
        self.auto_next_game: bool = True

        self.game_num: int = 0
        self.dealer: int = 0
        self.match_seed: int | None = None
        self.current_deal_seed: int | None = None
        self._delay_rng = random.Random()
        self._game_rng = random.Random()
        self.cumulative_scores: list[int] = [0] * 5
        self.game_results: list[dict[str, Any]] = []

        self.state: GameState | None = None
        self.state_version: int = 0
        self.time_bank: list[float] = [GAME_TIME_BANK] * 5
        self.active_seat: int | None = None
        self.turn_elapsed: float = 0.0
        self.turn_total_allowed: float = BASE_TURN_TIME

        self.chat_log: list[dict[str, Any]] = []
        self.thought_log: list[dict[str, Any]] = []
        self.ponder_notes: dict[int, str] = {}
        self.ponder_status: list[str] = ["idle"] * 5  # idle, pondering, ready
        self._ponder_tasks: dict[int, asyncio.Task[None]] = {}
        self.initial_hands: list[list[str]] = [[] for _ in range(5)]
        self.timeout_counts: dict[int, int] = {i: 0 for i in range(5)}
        self.last_feedback: dict[int, str] = {}
        self.prior_games_briefing: str = ""
        self.seat_sessions: dict[int, str] = {}
        self.simulate_bot_delay: bool = True
        self.waiting_for_next_game: bool = False

        self._subscribers: set[asyncio.Queue[str]] = set()
        self._match_task: asyncio.Task[None] | None = None
        self._pause_event = asyncio.Event()
        self._pause_event.set()
        self._next_game_event = asyncio.Event()
        self._match_file: str | None = None

    def subscribe(self) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=200)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[str]) -> None:
        self._subscribers.discard(q)

    def _emit(self, event_type: str, data: dict[str, Any]) -> None:
        payload = f"event: {event_type}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
        for q in list(self._subscribers):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                pass

    def _label_for(self, model_id: str) -> str:
        for m in self.models_catalog:
            if m.id == model_id:
                return m.label
        return model_id

    def get_public_state(self) -> dict[str, Any]:
        st = self.state
        seats_data = []
        for s in range(5):
            is_act = s == self.active_seat
            turn_base_rem = (
                round(max(0.0, BASE_TURN_TIME - self.turn_elapsed), 1)
                if is_act
                else BASE_TURN_TIME
            )
            live_bank = (
                round(max(0.0, self.time_bank[s] - max(0.0, self.turn_elapsed - BASE_TURN_TIME)), 1)
                if is_act
                else round(self.time_bank[s], 1)
            )
            seats_data.append(
                {
                    "seat": s,
                    "model_id": self.seat_models[s],
                    "name": self.seat_names[s],
                    "score": self.cumulative_scores[s],
                    "turn_base_remaining": turn_base_rem,
                    "time_bank": live_bank,
                    "hand": st.hands[s] if st else [],
                    "hand_count": len(st.hands[s]) if st else 0,
                    "passed": st.passed[s] if st else False,
                    "ponder_status": self.ponder_status[s],
                    "ponder_note": self.ponder_notes.get(s, ""),
                    "won_points": (
                        sum(1 for c in st.won_cards[s] if is_point_card(c)) if st else 0
                    ),
                    "won_point_cards": (
                        sort_hand([c for c in st.won_cards[s] if is_point_card(c)], st.trump)
                        if st
                        else []
                    ),
                }
            )

        spectator_friend_seat = None
        if st:
            if st.friend_seat is not None:
                spectator_friend_seat = st.friend_seat
            elif st.friend_spec and st.friend_spec.get("type") == "card":
                target_card = st.friend_spec.get("card")
                for idx in range(5):
                    if target_card in st.hands[idx]:
                        spectator_friend_seat = idx
                        break
                if spectator_friend_seat is None and target_card in st.discarded:
                    spectator_friend_seat = st.declarer

        ruling_pts = 0
        opp_pts = 0
        ruling_won_point_cards: list[str] = []
        if st and st.declarer is not None:
            ruling_seats = [st.declarer]
            if st.friend_revealed and st.friend_seat is not None and st.friend_seat != st.declarer:
                ruling_seats.append(st.friend_seat)
            ruling_pts = sum(seats_data[s]["won_points"] for s in ruling_seats)
            opp_pts = sum(
                seats_data[s]["won_points"] for s in range(5) if s not in ruling_seats
            )
            for s in ruling_seats:
                ruling_won_point_cards.extend(seats_data[s]["won_point_cards"])
            ruling_won_point_cards = sort_hand(ruling_won_point_cards, st.trump)

        return {
            "version": __version__,
            "status": self.status,
            "game_num": self.game_num,
            "dealer": self.dealer,
            "match_seed": self.match_seed,
            "deal_seed": self.current_deal_seed,
            "ponder_enabled": self.ponder_enabled,
            "auto_next_game": self.auto_next_game,
            "active_seat": self.active_seat,
            "turn_elapsed": round(self.turn_elapsed, 1),
            "turn_total_allowed": round(self.turn_total_allowed, 1),
            "seats": seats_data,
            "phase": st.phase if st else "idle",
            "trump": st.trump if st else None,
            "contract": st.contract if st else None,
            "declarer": st.declarer if st else None,
            "highest_bidder": st.highest_bidder if st else None,
            "friend_spec": st.friend_spec if st else None,
            "friend_seat": st.friend_seat if st else None,
            "friend_revealed": st.friend_revealed if st else False,
            "spectator_friend_seat": spectator_friend_seat,
            "ruling_won_point_cards": ruling_won_point_cards,
            "discarded": list(st.discarded) if st else [],
            "trick_num": st.trick_num if st else 0,
            "lead_seat": st.lead_seat if st else 0,
            "current_trick": [asdict(p) for p in st.current_trick] if st else [],
            "ruling_points": ruling_pts,
            "opp_points": opp_pts,
            "trick_history": self._build_trick_history_with_cum(st),
            "chat_log": self.chat_log[-50:],
            "thought_log": self.thought_log[-50:],
            "game_results": self.game_results,
            "last_result": st.result if st else None,
            "waiting_for_next_game": self.waiting_for_next_game,
            "claimed_by": st.claimed_by if st else None,
            "claimed_tricks": st.claimed_tricks if st else 0,
            "claim_reason": st.claim_reason if st else "",
        }

    @staticmethod
    def _build_trick_history_with_cum(st: GameState | None) -> list[dict[str, Any]]:
        if not st:
            return []
        ruling_cum = 0
        opp_cum = 0
        ruling_seats = set()
        if st.declarer is not None:
            ruling_seats.add(st.declarer)
            if st.friend_revealed and st.friend_seat is not None:
                ruling_seats.add(st.friend_seat)
        out = []
        for t in st.trick_history:
            if st.declarer is not None:
                if t.winner in ruling_seats:
                    ruling_cum += t.points
                else:
                    opp_cum += t.points
            out.append(
                {
                    "trick_num": t.trick_num,
                    "lead_seat": t.lead_seat,
                    "lead_suit": t.lead_suit,
                    "joker_call_active": t.joker_call_active,
                    "plays": [asdict(p) for p in t.plays],
                    "winner": t.winner,
                    "points": t.points,
                    "ruling_cum": ruling_cum,
                    "opp_cum": opp_cum,
                }
            )
        return out

    def _derive_deal_seed(self, game_num: int, attempt: int) -> int:
        """Derive a deterministic per-deal seed from `match_seed`, game number, and redeal attempt."""
        if self.match_seed is None:
            return random.SystemRandom().randint(1, 2_147_483_647)
        digest = hashlib.sha256(f"{self.match_seed}:{game_num}:{attempt}".encode("utf-8")).digest()
        return int.from_bytes(digest[:4], "big") & 0x7FFFFFFF

    async def start_match(
        self,
        seats: list[str],
        ponder_enabled: bool = True,
        auto_next_game: bool = True,
        seed: int | None = None,
    ) -> None:
        if len(seats) != 5:
            raise ValueError("Exactly 5 seats required")
        seed_val = int(seed) if seed is not None else random.SystemRandom().randint(1, 2_147_483_647)
        await self.stop_match()
        self.match_seed = seed_val
        self.current_deal_seed = None
        self.seat_models = list(seats)
        self.seat_names = [self._label_for(m) for m in seats]
        self.ponder_enabled = ponder_enabled
        self.auto_next_game = auto_next_game
        self.game_num = 0
        self.dealer = 0
        self.cumulative_scores = [0] * 5
        self.game_results = []
        self.chat_log = []
        self.thought_log = []
        self.waiting_for_next_game = False
        self.status = "running"
        self._pause_event.set()
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        self._match_file = os.path.join(self.runs_dir, f"match_{ts}.json")
        logger.info("Match started: seed=%d seats=%s", self.match_seed, self.seat_models)
        self._match_task = asyncio.create_task(self._run_match_loop())
        self._emit("state_update", self.get_public_state())

    def pause(self) -> None:
        if self.status == "running":
            self.status = "paused"
            self._pause_event.clear()
            self._emit("state_update", self.get_public_state())

    def resume(self) -> None:
        if self.status == "paused":
            self.status = "running"
            self._pause_event.set()
            self._emit("state_update", self.get_public_state())

    def trigger_next_game(self) -> None:
        self.waiting_for_next_game = False
        self._next_game_event.set()

    async def stop_match(self) -> None:
        await self._cancel_all_ponders()
        if self._match_task and not self._match_task.done():
            self._match_task.cancel()
            try:
                await self._match_task
            except asyncio.CancelledError:
                pass
        self.status = "stopped" if self.game_num > 0 else "idle"
        self.active_seat = None
        self.waiting_for_next_game = False
        self._pause_event.set()
        self._emit("state_update", self.get_public_state())

    async def _cancel_all_ponders(self) -> None:
        tasks = [t for t in self._ponder_tasks.values() if not t.done()]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._ponder_tasks.clear()
        self.ponder_status = ["idle"] * 5

    @staticmethod
    def _provider_bucket(model_id: str) -> str:
        if model_id.startswith("opencode:"):
            raw = model_id.split(":", 1)[1]
            return raw.split("/", 1)[0] if "/" in raw else "opencode"
        if model_id.startswith("agy:"):
            return "antigravity"
        return "mock"

    async def _cancel_ponder(self, seat: int) -> None:
        task = self._ponder_tasks.pop(seat, None)
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self.ponder_status[seat] = "ready" if seat in self.ponder_notes else "idle"

    def _launch_background_ponders(self, active_seat: int) -> None:
        if not self.ponder_enabled or not self.state or self.state.phase != "trick_play":
            return
        st = self.state
        ver = self.state_version
        active_bucket = self._provider_bucket(self.seat_models[active_seat])
        used_buckets = {active_bucket}
        running_count = sum(1 for t in self._ponder_tasks.values() if not t.done())

        for offset in (1, 2, 3, 4):
            if running_count >= 2:
                break
            s = (active_seat + offset) % 5
            if not st.hands[s]:
                continue
            bucket = self._provider_bucket(self.seat_models[s])
            if bucket != "mock" and bucket in used_buckets:
                continue
            if s in self._ponder_tasks and not self._ponder_tasks[s].done():
                used_buckets.add(bucket)
                continue
            used_buckets.add(bucket)
            running_count += 1
            self.ponder_status[s] = "pondering"
            self._ponder_tasks[s] = asyncio.create_task(self._run_ponder(s, ver))

    async def _run_ponder(self, seat: int, state_ver: int) -> None:
        try:
            if not self.state:
                return
            model_id = self.seat_models[seat]
            if model_id.startswith("mock:"):
                await asyncio.sleep(0.05)
                note = f"Trick {self.state.trick_num}: holding {len(self.state.hands[seat])} cards."
            else:
                prompt = build_ponder_prompt(self.state, seat, self.chat_log)
                raw, new_sid = await self.runner.call(
                    model_id,
                    prompt,
                    timeout_sec=PONDER_TIMEOUT,
                    session_id=self.seat_sessions.get(seat),
                )
                if new_sid:
                    self.seat_sessions[seat] = new_sid
                obj = extract_json(raw)
                note = str((obj or {}).get("plan") or raw[:140]).strip()
            if self.state_version >= state_ver:
                self.ponder_notes[seat] = note[:200]
                self.ponder_status[seat] = "ready"
                self._emit(
                    "ponder_update",
                    {"seat": seat, "status": "ready", "note": self.ponder_notes[seat]},
                )
        except asyncio.CancelledError:
            self.ponder_status[seat] = "ready" if seat in self.ponder_notes else "idle"
            raise
        except Exception as exc:
            logger.warning(
                "Background ponder failed on seat %d (%s): %s",
                seat,
                self.seat_models[seat],
                exc,
            )
            self.ponder_status[seat] = "ready" if seat in self.ponder_notes else "idle"

    def _sample_bot_delay(self) -> float:
        if not self.simulate_bot_delay:
            return 0.02
        if self.state and self.state.phase == "trick_play":
            mean = max(1.0, 10.0 - len(self.state.trick_history))
        else:
            mean = 5.0
        std = max(0.5, mean * 0.25)
        return max(0.5, self._delay_rng.gauss(mean, std))

    async def _call_seat(
        self, seat: int, prompt: str, fallback_fn: Any
    ) -> tuple[dict[str, Any], bool]:
        """Execute a seat's turn with 10s base + time_bank[seat] limit."""
        await self._pause_event.wait()
        await self._cancel_ponder(seat)
        active_bucket = self._provider_bucket(self.seat_models[seat])
        for other_s in range(5):
            if other_s != seat and self._provider_bucket(self.seat_models[other_s]) == active_bucket:
                await self._cancel_ponder(other_s)
        self.active_seat = seat
        self.turn_elapsed = 0.0
        allowed = BASE_TURN_TIME + self.time_bank[seat]
        self.turn_total_allowed = allowed
        self._launch_background_ponders(seat)
        self._emit("state_update", self.get_public_state())

        model_id = self.seat_models[seat]
        start = time.monotonic()
        timed_out = False
        result_obj: dict[str, Any] | None = None
        fallback_reason: str | None = None

        async def _tick_loop() -> None:
            while True:
                await asyncio.sleep(1.0)
                self.turn_elapsed = time.monotonic() - start
                self._emit(
                    "timer_tick",
                    {
                        "seat": seat,
                        "elapsed": round(self.turn_elapsed, 1),
                        "allowed": round(allowed, 1),
                        "turn_base_remaining": round(max(0.0, BASE_TURN_TIME - self.turn_elapsed), 1),
                        "time_bank": round(
                            max(0.0, self.time_bank[seat] - max(0.0, self.turn_elapsed - BASE_TURN_TIME)),
                            1,
                        ),
                    },
                )

        tick_task = asyncio.create_task(_tick_loop())
        try:
            if model_id.startswith("mock:"):
                await asyncio.wait_for(asyncio.sleep(self._sample_bot_delay()), timeout=allowed)
                result_obj = fallback_fn()
            else:
                raw, new_sid = await self.runner.call(
                    model_id,
                    prompt,
                    timeout_sec=allowed,
                    session_id=self.seat_sessions.get(seat),
                )
                if new_sid:
                    self.seat_sessions[seat] = new_sid
                result_obj = extract_json(raw)
                if result_obj is None:
                    fallback_reason = "JSON 응답 파싱 실패"
                    logger.warning(
                        "Seat %d (%s) output failed JSON extraction: %r",
                        seat,
                        model_id,
                        (raw or "")[:200],
                    )
        except asyncio.TimeoutError:
            timed_out = True
            self.time_bank[seat] = 0.0
            fallback_reason = f"시간 초과 ({allowed:.1f}s)"
            logger.warning("Seat %d (%s) timed out after %.1fs", seat, model_id, allowed)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            result_obj = None
            fallback_reason = f"{type(exc).__name__}: {exc}"
            logger.warning("Seat %d (%s) call error: %s", seat, model_id, fallback_reason)
        finally:
            tick_task.cancel()
            try:
                await tick_task
            except asyncio.CancelledError:
                pass

        elapsed = time.monotonic() - start
        if not timed_out and elapsed > BASE_TURN_TIME:
            self.time_bank[seat] = max(0.0, self.time_bank[seat] - (elapsed - BASE_TURN_TIME))

        if timed_out:
            self.timeout_counts[seat] = self.timeout_counts.get(seat, 0) + 1

        if not result_obj:
            result_obj = dict(fallback_fn())
            if timed_out:
                result_obj["chat"] = result_obj.get("chat") or "⏰ 시간 초과! 폴백 선택"
            if fallback_reason:
                orig_thought = str(result_obj.get("thought") or "").strip()
                prefix = f"[폴백: {fallback_reason[:90]}]"
                result_obj["thought"] = f"{prefix} {orig_thought}".strip()

        chat = format_cards_in_text(str(result_obj.get("chat") or "").strip()[:120])
        thought = format_cards_in_text(str(result_obj.get("thought") or "").strip()[:300])
        if chat:
            self.chat_log.append(
                {
                    "seat": seat,
                    "name": self.seat_names[seat],
                    "chat": chat,
                    "game": self.game_num,
                    "elapsed": round(elapsed, 1),
                }
            )
        if thought:
            self.thought_log.append(
                {
                    "seat": seat,
                    "name": self.seat_names[seat],
                    "thought": thought,
                    "game": self.game_num,
                    "timed_out": timed_out,
                    "elapsed": round(elapsed, 1),
                }
            )

        self.state_version += 1
        return result_obj, timed_out

    async def _run_match_loop(self) -> None:
        try:
            while self.status in ("running", "paused"):
                await self._pause_event.wait()
                self.waiting_for_next_game = False
                self.game_num += 1
                self.time_bank = [GAME_TIME_BANK] * 5  # Reset 100s bank every new game
                self.ponder_notes.clear()
                self.seat_sessions.clear()
                await self._cancel_all_ponders()
                self.prior_games_briefing = build_prior_games_briefing(self.runs_dir, limit=2)

                await self._play_single_game()
                if self.state and self.state.result:
                    res = self.state.result
                    fb = evaluate_game(
                        self.state,
                        self.initial_hands,
                        self.chat_log,
                        self.thought_log,
                        self.timeout_counts,
                    )
                    res["feedback"] = fb
                    for s_idx, s_fb in fb["seats"].items():
                        self.last_feedback[s_idx] = s_fb["summary"]
                    for s in range(5):
                        self.cumulative_scores[s] += res["deltas"][s]
                    summary = {
                        "game_num": self.game_num,
                        "dealer": self.dealer,
                        "deal_seed": self.current_deal_seed,
                        **res,
                        "cumulative_scores": list(self.cumulative_scores),
                    }
                    self.game_results.append(summary)
                    self._save_match_file()

                self.dealer = (self.dealer + 1) % 5
                was_claimed = bool(self.state and self.state.claimed_by is not None)
                self.active_seat = self.state.claimed_by if was_claimed else None
                await self._cancel_all_ponders()

                if self.status in ("running", "paused"):
                    if not self.auto_next_game or was_claimed:
                        self.waiting_for_next_game = True
                        self._next_game_event.clear()
                        self._emit("state_update", self.get_public_state())
                        await self._next_game_event.wait()
                        self.waiting_for_next_game = False
                    else:
                        self._emit("state_update", self.get_public_state())
                        await asyncio.sleep(2.0)
        except asyncio.CancelledError:
            await self._cancel_all_ponders()
            raise

    def _save_match_file(self) -> None:
        if not self._match_file:
            return
        data = {
            "match_seed": self.match_seed,
            "seats": self.seat_models,
            "names": self.seat_names,
            "cumulative_scores": self.cumulative_scores,
            "games": self.game_results,
        }
        try:
            with open(self._match_file, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except OSError as exc:
            logger.error("Failed to save match file %s: %s", self._match_file, exc)

    async def _play_single_game(self) -> None:
        attempt = 0
        while True:
            deal_seed = self._derive_deal_seed(self.game_num, attempt)
            attempt += 1
            self.current_deal_seed = deal_seed
            self._game_rng = random.Random(deal_seed)
            self.state = deal_game(self.game_num, self.dealer, seed=deal_seed)
            self.initial_hands = [list(h) for h in self.state.hands]
            self.timeout_counts = {i: 0 for i in range(5)}
            self.state_version += 1
            self._emit("state_update", self.get_public_state())

            # 1. Deal Miss phase
            redeal = False
            for offset in range(1, 6):
                seat = (self.dealer + offset) % 5
                if can_deal_miss(self.state.hands[seat]):
                    prompt = build_deal_miss_prompt(
                        self.state, seat, self.chat_log, self.prior_games_briefing
                    )
                    obj, _ = await self._call_seat(
                        seat,
                        prompt,
                        (lambda s=seat: OmniscientBot.choose_deal_miss(self.state, s))
                        if self.seat_models[seat] == "mock:omniscient"
                        else (lambda s=seat: XiaoBot.choose_deal_miss(self.state, s))
                        if self.seat_models[seat] == "mock:xiao"
                        else (lambda s=seat: HeuristicBot.choose_deal_miss(self.state, s)),
                    )
                    if obj.get("deal_miss") is True:
                        self.state.deal_miss_by = seat
                        redeal = True
                        break
            if redeal:
                continue

            # 2. Bidding phase
            self.state.phase = "bidding"
            turn = (self.dealer + 1) % 5
            while True:
                if self.state.passed[turn]:
                    turn = (turn + 1) % 5
                    continue
                active_bidders = [s for s in range(5) if not self.state.passed[s]]
                if len(active_bidders) == 1 and self.state.highest_bidder is not None:
                    break
                if self.state.contract == 20 and self.state.trump == "NT":
                    break

                self.state.current_turn = turn
                prompt = build_bidding_prompt(
                    self.state,
                    turn,
                    self.chat_log,
                    self.last_feedback.get(turn),
                    None if turn in self.seat_sessions else self.prior_games_briefing,
                    time_bank=self.time_bank[turn],
                )

                def _bid_fallback(s: int = turn) -> dict[str, Any]:
                    if self.seat_models[s] == "mock:omniscient":
                        return OmniscientBot.choose_bid(self.state, s, self.chat_log)
                    if self.seat_models[s] == "mock:xiao":
                        return XiaoBot.choose_bid(self.state, s, self.chat_log)
                    return HeuristicBot.choose_bid(self.state, s, self.chat_log)

                obj, _ = await self._call_seat(turn, prompt, _bid_fallback)
                action = obj.get("action")
                suit = str(obj.get("suit") or "")
                try:
                    contract = int(obj.get("contract") or 0)
                except (TypeError, ValueError):
                    contract = 0

                if action == "bid" and is_valid_bid(
                    suit, contract, self.state.trump, self.state.contract
                ):
                    self.state.trump = suit
                    self.state.contract = contract
                    self.state.highest_bidder = turn
                    self.state.bid_history.append(
                        {"seat": turn, "action": "bid", "suit": suit, "contract": contract}
                    )
                else:
                    self.state.passed[turn] = True
                    self.state.bid_history.append({"seat": turn, "action": "pass"})

                if all(self.state.passed):
                    break
                turn = (turn + 1) % 5

            if self.state.highest_bidder is None:
                continue  # All passed -> redeal
            break

        # 3. Kitty Exchange & Bid Revision
        declarer = self.state.highest_bidder
        assert declarer is not None
        self.state.declarer = declarer
        self.state.phase = "kitty"
        self.state.hands[declarer] = sort_hand(
            self.state.hands[declarer] + self.state.kitty, self.state.trump
        )

        def _kitty_fallback() -> dict[str, Any]:
            if self.seat_models[declarer] == "mock:omniscient":
                return OmniscientBot.choose_kitty(self.state, declarer, self.chat_log)
            if self.seat_models[declarer] == "mock:xiao":
                return XiaoBot.choose_kitty(self.state, declarer, self.chat_log)
            return HeuristicBot.choose_kitty(self.state, declarer, self.chat_log)

        k_obj, _ = await self._call_seat(
            declarer, build_kitty_prompt(self.state, declarer, self.chat_log), _kitty_fallback
        )
        disc_raw = k_obj.get("discard")
        disc = [normalize_card_id(c) for c in disc_raw] if isinstance(disc_raw, list) else []
        if (
            len(disc) == 3
            and len(set(disc)) == 3
            and all(c in self.state.hands[declarer] for c in disc)
        ):
            self.state.discarded = list(disc)
        else:
            self.state.discarded = _kitty_fallback()["discard"]

        for c in self.state.discarded:
            self.state.hands[declarer].remove(c)

        new_suit = str(k_obj.get("new_suit") or self.state.trump)
        try:
            new_contract = int(k_obj.get("new_contract") or self.state.contract)
        except (TypeError, ValueError):
            new_contract = self.state.contract or 13
        if is_valid_revision(
            self.state.trump or "S", self.state.contract or 13, new_suit, new_contract
        ):
            self.state.trump = new_suit
            self.state.contract = new_contract
        self.state.hands[declarer] = sort_hand(self.state.hands[declarer], self.state.trump)

        # 4. Friend Declaration
        self.state.phase = "friend"

        def _friend_fallback() -> dict[str, Any]:
            if self.seat_models[declarer] == "mock:omniscient":
                return OmniscientBot.choose_friend(self.state, declarer, self.chat_log)
            if self.seat_models[declarer] == "mock:xiao":
                return XiaoBot.choose_friend(self.state, declarer, self.chat_log)
            return HeuristicBot.choose_friend(self.state, declarer, self.chat_log)

        f_obj, _ = await self._call_seat(
            declarer, build_friend_prompt(self.state, declarer, self.chat_log), _friend_fallback
        )
        ftype = f_obj.get("type")
        f_card = normalize_card_id(f_obj.get("card"))
        if ftype == "card" and f_card in VALID_CARDS:
            self.state.friend_spec = {"type": "card", "card": f_card}
        elif ftype in ("first_trick", "last_trick", "none"):
            self.state.friend_spec = {"type": ftype}
        elif ftype == "player" and isinstance(f_obj.get("seat"), int) and 0 <= f_obj["seat"] < 5 and f_obj["seat"] != declarer:
            self.state.friend_spec = {"type": "player", "seat": f_obj["seat"]}
            self.state.friend_seat = f_obj["seat"]
            self.state.friend_revealed = True
        else:
            self.state.friend_spec = _friend_fallback()

        # 5. Trick Play (10 tricks)
        self.state.phase = "trick_play"
        self.state.trick_num = 1
        self.state.lead_seat = declarer
        self.state.current_turn = declarer

        while self.state.phase == "trick_play":
            if not self.state.current_trick and can_claim_remaining_tricks(
                self.state, self.state.lead_seat
            ):
                ls = self.state.lead_seat
                claimed = apply_auto_claim(self.state, ls)
                self.chat_log.append(
                    {
                        "seat": ls,
                        "name": self.seat_names[ls],
                        "chat": f"🎉 확정 필승 클레임! 남은 {claimed}트릭 전승 확정 — 패를 확인하시고 [다음 판]을 눌러주세요.",
                        "game": self.game_num,
                        "elapsed": 0.0,
                    }
                )
                self.thought_log.append(
                    {
                        "seat": ls,
                        "name": self.seat_names[ls],
                        "thought": f"[자동 클레임 근거] {self.state.claim_reason}",
                        "game": self.game_num,
                        "timed_out": False,
                        "elapsed": 0.0,
                    }
                )
                self._emit("state_update", self.get_public_state())
                break

            seat = self.state.current_turn
            legal = legal_plays(self.state, seat)

            if self.state.trick_num == 10 and len(legal) == 1:
                apply_play(self.state, seat, legal[0])
                self._emit("state_update", self.get_public_state())
                continue

            def _play_fallback(leg: list[str] = legal, s: int = seat) -> dict[str, Any]:
                if self.seat_models[s] == "mock:omniscient":
                    return OmniscientBot.choose_play(self.state, s, chat_log=self.chat_log)
                if self.seat_models[s] == "mock:xiao":
                    return XiaoBot.choose_play(self.state, s, self.chat_log)
                return HeuristicBot.choose_play(self.state, s, self.chat_log)

            prompt = build_trick_prompt(
                self.state,
                seat,
                self.chat_log,
                self.ponder_notes.get(seat),
                self.last_feedback.get(seat),
                time_bank=self.time_bank[seat],
            )
            p_obj, _ = await self._call_seat(seat, prompt, _play_fallback)
            card = normalize_card_id(p_obj.get("card"))
            if card not in legal:
                logger.warning(
                    "Seat %d (%s) returned illegal card %r; choosing deterministic legal fallback",
                    seat,
                    self.seat_models[seat],
                    p_obj.get("card"),
                )
                card = self._game_rng.choice(legal)
            j_suit = p_obj.get("joker_suit")
            j_call = bool(p_obj.get("joker_call", False))

            apply_play(self.state, seat, card, joker_suit=j_suit, joker_call=j_call)
            self._emit("state_update", self.get_public_state())
