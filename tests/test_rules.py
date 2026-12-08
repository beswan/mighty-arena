"""Unit and integration tests for Mighty Arena rules, bots, evaluator, and orchestrator."""

import asyncio
import json
import os
import tempfile
import unittest

from mighty_arena.evaluator import analyze_declarer_contract, build_prior_games_briefing, evaluate_game
from mighty_arena.heuristic_bot import HeuristicBot
from mighty_arena.models import AGY_LINE_RE, ModelRunner, extract_json
from mighty_arena.omniscient_bot import OmniscientBot
from mighty_arena.orchestrator import MatchOrchestrator
from mighty_arena.prompts import build_bidding_prompt, build_friend_prompt, build_trick_prompt
from mighty_arena.table_talk import SEAT_NICKNAMES
from mighty_arena.rules import (
    JOKER,
    TrickPlay,
    TrickRecord,
    apply_auto_claim,
    apply_play,
    can_claim_remaining_tricks,
    can_deal_miss,
    compute_score,
    deal_game,
    format_card_symbol,
    format_cards_in_text,
    is_valid_bid,
    is_valid_revision,
    legal_plays,
    mighty_card,
    normalize_card_id,
    resolve_trick_winner,
    valid_joker_lead_suits,
)


class TestMightyRules(unittest.TestCase):
    def test_deal_miss(self):
        hand_zero = ["S2", "S3", "D2", "D3", "H2", "H3", "C2", "C3", "C4", "C5"]
        self.assertTrue(can_deal_miss(hand_zero))
        hand_sa_only = ["SA", "S3", "D2", "D3", "H2", "H3", "C2", "C3", "C4", "C5"]
        self.assertTrue(can_deal_miss(hand_sa_only))
        hand_joker_cancel = ["SK", JOKER, "D2", "D3", "H2", "H3", "C2", "C3", "C4", "C5"]
        self.assertTrue(can_deal_miss(hand_joker_cancel))
        hand_two = ["SK", "SQ", "D2", "D3", "H2", "H3", "C2", "C3", "C4", "C5"]
        self.assertFalse(can_deal_miss(hand_two))

    def test_bidding_and_revision(self):
        self.assertTrue(is_valid_bid("S", 13, None, None))
        self.assertFalse(is_valid_bid("S", 12, None, None))
        self.assertTrue(is_valid_bid("NT", 12, None, None))
        self.assertTrue(is_valid_bid("NT", 13, "S", 13))
        self.assertFalse(is_valid_bid("H", 13, "NT", 13))

        self.assertTrue(is_valid_revision("S", 14, "NT", 15))
        self.assertFalse(is_valid_revision("S", 14, "H", 15))
        self.assertTrue(is_valid_revision("S", 14, "H", 16))

    def test_trick_winner_and_joker_exceptions(self):
        plays = [
            TrickPlay(seat=0, card="H10"),
            TrickPlay(seat=1, card=JOKER),
            TrickPlay(seat=2, card="SA"),
            TrickPlay(seat=3, card="H2"),
            TrickPlay(seat=4, card="D5"),
        ]
        self.assertEqual(resolve_trick_winner(plays, "H", 3, "H", False), 2)
        plays_no_mighty = [
            TrickPlay(seat=0, card="H10"),
            TrickPlay(seat=1, card=JOKER),
            TrickPlay(seat=2, card="HK"),
            TrickPlay(seat=3, card="H2"),
            TrickPlay(seat=4, card="C5"),
        ]
        self.assertEqual(resolve_trick_winner(plays_no_mighty, "D", 1, "H", False), 2)
        self.assertEqual(resolve_trick_winner(plays_no_mighty, "D", 5, "H", True), 2)
        self.assertEqual(resolve_trick_winner(plays_no_mighty, "D", 5, "H", False), 1)

    def test_trick1_joker_lead_rejects_trump_suit(self):
        st = deal_game(1, 0, seed=11)
        st.phase = "trick_play"
        st.declarer = 0
        st.trump = "S"
        st.contract = 14
        st.trick_num = 1
        st.lead_seat = 0
        st.current_turn = 0
        st.hands[0] = [JOKER, "DK", "D9", "H8", "H4", "C7", "C5", "C2", "S9", "S4"]

        allowed = valid_joker_lead_suits(st)
        self.assertNotIn("S", allowed)
        self.assertEqual(set(allowed), {"D", "H", "C"})

        apply_play(st, 0, JOKER, joker_suit="S")
        self.assertEqual(st.current_trick[0].joker_suit, "D")

    def test_legal_plays_joker_call_with_mighty(self):
        st = deal_game(1, 0, seed=42)
        st.trump = "H"
        st.hands[1] = ["SA", JOKER, "C5", "D2"]
        st.current_trick = [TrickPlay(seat=0, card="C3", joker_call=True)]
        leg = legal_plays(st, 1)
        self.assertEqual(set(leg), {JOKER, "SA"})
        self.assertEqual(mighty_card("S"), "DA")

    def test_scoring_multipliers_zero_sum(self):
        st = deal_game(1, 0, seed=1)
        st.declarer = 0
        st.trump = "NT"
        st.contract = 15
        st.friend_spec = {"type": "none"}
        st.friend_seat = None
        st.won_cards[0] = [f"{s}{r}" for s in ("S", "D", "H", "C") for r in ("10", "J", "Q", "K", "A")]
        res = compute_score(st)
        self.assertTrue(res["ruling_won"])
        self.assertEqual(res["multiplier"], 8)
        self.assertEqual(sum(res["deltas"]), 0)
        self.assertEqual(res["deltas"][0], 4 * res["unit_score"])

    def test_extract_json(self):
        self.assertEqual(extract_json('```json\n{"card": "SA"}\n```'), {"card": "SA"})
        self.assertEqual(extract_json('Here is my move: {"action": "pass"} thanks'), {"action": "pass"})

    def test_card_symbols_and_agy_regex(self):
        self.assertEqual(format_card_symbol("SA"), "♠A")
        self.assertEqual(format_card_symbol("DK"), "◆K")
        self.assertEqual(format_card_symbol("H10"), "♥10")
        self.assertEqual(format_card_symbol("C3"), "♧3")
        self.assertEqual(format_card_symbol("S9"), "♤9")
        self.assertEqual(format_cards_in_text("Play SA or C3 now"), "Play ♠A or ♧3 now")
        self.assertIsNotNone(AGY_LINE_RE.match("gemini-4-neon-high\tGemini 4 Neon (High)"))

    def test_contract_ev_and_evaluate_game(self):
        hand = ["SJ", "DK", "DQ", "D9", "HK", "H10", "H8", "H3", "CK", JOKER]
        res = analyze_declarer_contract(hand, "NT", 12, is_no_friend=False)
        self.assertEqual(res["actual_contract"], 12)
        self.assertEqual(len(res["curve"]), 9)
        # Exact CDF must be deterministic and monotonically lower at higher contracts
        self.assertGreaterEqual(res["curve"][0]["win_prob"], res["curve"][-1]["win_prob"])

        st = deal_game(1, 0, seed=1)
        st.declarer = 1
        st.trump = "NT"
        st.contract = 12
        st.friend_seat = 0
        fb = evaluate_game(st, [list(h) for h in st.hands], [], [], {0: 0, 1: 0, 2: 0, 3: 0, 4: 0})
        for s in range(5):
            self.assertGreaterEqual(fb["seats"][s]["score"], -10.0)
            self.assertLessEqual(fb["seats"][s]["score"], 10.0)

    def test_evaluate_game_teammate_ace_feed_and_buried_friend_penalty(self):
        st = deal_game(1, 0, seed=2)
        st.declarer = 0
        st.trump = "S"
        st.contract = 14
        st.friend_spec = {"type": "card", "card": "C3"}
        st.friend_seat = None  # Buried C3 forced 1 vs 4 Solo without No-Friend bonus
        st.friend_revealed = False
        st.trick_history = [
            TrickRecord(
                trick_num=10,
                lead_seat=1,
                lead_suit="H",
                joker_call_active=False,
                plays=[
                    TrickPlay(seat=1, card="HK"),
                    TrickPlay(seat=2, card="HA"),  # Opp teammate wins
                    TrickPlay(seat=3, card="CA"),  # Teammate feeds Ace to Opp S2!
                    TrickPlay(seat=4, card="H2"),
                    TrickPlay(seat=0, card=JOKER),  # Declarer stranded JOKER to T10 and lost
                ],
                winner=2,
                points=3,
                point_cards=["HK", "HA", "CA"],
            )
        ]
        st.result = {"ruling_won": False}
        fb = evaluate_game(st, [list(h) for h in st.hands], [], [], {i: 0 for i in range(5)})
        self.assertNotIn("A 헌납", fb["seats"][3]["summary"])
        self.assertIn("무배수 독박", fb["seats"][0]["summary"])
        self.assertIn("10트릭", fb["seats"][0]["summary"])

    def test_provider_bucket_and_prior_briefing(self):
        self.assertEqual(MatchOrchestrator._provider_bucket("opencode:alibaba-token-plan/qwen3.8-flash"), "alibaba-token-plan")
        self.assertEqual(MatchOrchestrator._provider_bucket("agy:gemini-4-hydrogen-low"), "antigravity")
        self.assertEqual(MatchOrchestrator._provider_bucket("mock:heuristic"), "mock")

        with tempfile.TemporaryDirectory() as tmpdir:
            sample = {
                "names": ["P0", "P1", "P2", "P3", "P4"],
                "games": [
                    {
                        "game_num": 1,
                        "trump": "S",
                        "contract": 13,
                        "declarer": 0,
                        "friend_seat": 2,
                        "ruling_points": 14,
                        "opp_points": 6,
                        "unit_score": 4,
                        "multipliers": [],
                        "deltas": [8, -4, 4, -4, -4],
                    }
                ],
            }
            with open(os.path.join(tmpdir, "match_test.json"), "w", encoding="utf-8") as f:
                json.dump(sample, f)
            brief = build_prior_games_briefing(tmpdir, limit=2)
            self.assertIn("PRIOR GAMES SCORING & LOG BRIEFING", brief)
            st = deal_game(1, 0, seed=1)
            prompt = build_bidding_prompt(st, 1, [], prior_games_briefing=brief)
            self.assertIn("PRIOR GAMES SCORING & LOG BRIEFING", prompt)


class TestOrchestratorMockGame(unittest.TestCase):
    def test_full_mock_game(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmpdir:
                orch = MatchOrchestrator(runs_dir=tmpdir)
                orch.simulate_bot_delay = False
                orch.seat_models = ["mock:heuristic"] * 5
                orch.seat_names = [f"Mock{i}" for i in range(5)]
                orch.game_num = 1
                await orch._play_single_game()
                self.assertIsNotNone(orch.state)
                self.assertEqual(orch.state.phase, "finished")
                self.assertIsNotNone(orch.state.result)
                self.assertEqual(sum(orch.state.result["deltas"]), 0)

        asyncio.run(_run())

    def test_xiao_bot_full_game(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmpdir:
                orch = MatchOrchestrator(runs_dir=tmpdir)
                orch.simulate_bot_delay = False
                orch.seat_models = ["mock:xiao", "mock:heuristic", "mock:xiao", "mock:heuristic", "mock:heuristic"]
                orch.seat_names = [f"Bot{i}" for i in range(5)]
                orch.game_num = 1
                await orch._play_single_game()
                self.assertEqual(orch.state.phase, "finished")
                self.assertEqual(sum(orch.state.result["deltas"]), 0)

        asyncio.run(_run())

    def test_omniscient_bot_full_game(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmpdir:
                orch = MatchOrchestrator(runs_dir=tmpdir)
                orch.simulate_bot_delay = False
                orch.seat_models = ["mock:omniscient", "mock:omniscient", "mock:heuristic", "mock:heuristic", "mock:heuristic"]
                orch.seat_names = [f"Bot{i}" for i in range(5)]
                orch.game_num = 1
                await orch._play_single_game()
                self.assertIsNotNone(orch.state)
                self.assertEqual(orch.state.phase, "finished")
                self.assertEqual(sum(orch.state.result["deltas"]), 0)

        asyncio.run(_run())

    def test_auto_claim_remaining_tricks(self):
        st = deal_game(1, 0, seed=7)
        st.phase = "trick_play"
        st.declarer = 0
        st.trump = "S"
        st.contract = 13
        st.friend_spec = {"type": "player", "seat": 1}
        st.friend_seat = 1
        st.trick_num = 9
        st.lead_seat = 0
        st.current_turn = 0
        st.hands = [
            ["SK", "SQ"],
            ["H2", "H3"],
            ["D2", "D3"],
            ["C2", "C3"],
            ["H4", "C4"],
        ]
        self.assertTrue(can_claim_remaining_tricks(st, 0))
        st.hands[2] = ["DA", "D3"]
        self.assertFalse(can_claim_remaining_tricks(st, 0))
        st.hands[2] = ["D2", "D3"]

        # Trick 10 should not trigger pause-claim
        st.trick_num = 10
        self.assertFalse(can_claim_remaining_tricks(st, 0))
        st.trick_num = 9

        claimed = apply_auto_claim(st, 0)
        self.assertEqual(claimed, 2)
        self.assertEqual(st.phase, "finished")
        self.assertEqual(st.claimed_by, 0)
        self.assertEqual(st.claimed_tricks, 2)
        self.assertTrue(bool(st.claim_reason))
        # Hands & trick_history remain in exact pre-claim state
        self.assertTrue(all(len(h) == 2 for h in st.hands))
        self.assertEqual(len(st.trick_history), 0)
        self.assertEqual(st.result["ruling_points"], 2)
        self.assertEqual(sum(st.result["deltas"]), 0)

    def test_auto_claim_pauses_before_next_game_even_with_auto_next(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmpdir:
                orch = MatchOrchestrator(runs_dir=tmpdir)
                orch.status = "running"
                orch.auto_next_game = True
                orch.seat_models = ["mock:heuristic"] * 5
                orch.seat_names = [f"Bot{i}" for i in range(5)]

                async def _fake_play_single():
                    if orch.game_num == 1:
                        st = deal_game(1, 0, seed=7)
                        st.phase = "trick_play"
                        st.declarer = 0
                        st.trump = "S"
                        st.contract = 13
                        st.friend_spec = {"type": "player", "seat": 1}
                        st.friend_seat = 1
                        st.trick_num = 9
                        st.hands = [
                            ["SK", "SQ"],
                            ["H2", "H3"],
                            ["D2", "D3"],
                            ["C2", "C3"],
                            ["H4", "C4"],
                        ]
                        orch.state = st
                        orch.initial_hands = [list(h) for h in st.hands]
                        apply_auto_claim(st, 0)
                    else:
                        orch.state = None
                        orch.status = "stopped"

                orch._play_single_game = _fake_play_single
                loop_task = asyncio.create_task(orch._run_match_loop())
                for _ in range(20):
                    await asyncio.sleep(0.02)
                    if orch.waiting_for_next_game:
                        break
                self.assertTrue(orch.waiting_for_next_game)
                self.assertEqual(orch.game_num, 1)
                pub = orch.get_public_state()
                self.assertTrue(pub["waiting_for_next_game"])
                self.assertEqual(pub["claimed_by"], 0)
                self.assertTrue(all(len(s["hand"]) == 2 for s in pub["seats"]))

                orch.trigger_next_game()
                await asyncio.wait_for(loop_task, timeout=2.0)
                self.assertGreaterEqual(orch.game_num, 2)

        asyncio.run(_run())

    def test_session_id_extraction(self):
        ndjson = '{"type":"step_start","sessionID":"ses_123"}\n{"type":"text","sessionID":"ses_123","part":{"text":"hello"}}'
        txt, sid = ModelRunner._parse_opencode_ndjson_with_sid(ndjson)
        self.assertEqual(txt, "hello")
        self.assertEqual(sid, "ses_123")

        agy_json = '{"conversation_id":"conv_456","response":"world"}'
        txt2, cid = ModelRunner._parse_agy_json_with_cid(agy_json)
        self.assertEqual(txt2, "world")
        self.assertEqual(cid, "conv_456")

    def test_bot_delay_gaussian_means(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            orch = MatchOrchestrator(runs_dir=tmpdir)
            orch.state = deal_game(1, 0, seed=1)
            orch.state.phase = "bidding"
            samples_bid = [orch._sample_bot_delay() for _ in range(200)]
            self.assertGreater(sum(samples_bid) / len(samples_bid), 4.0)
            self.assertLess(sum(samples_bid) / len(samples_bid), 6.0)

            orch.state.phase = "trick_play"
            samples_t1 = [orch._sample_bot_delay() for _ in range(200)]
            self.assertGreater(sum(samples_t1) / len(samples_t1), 8.5)
            self.assertLess(sum(samples_t1) / len(samples_t1), 11.5)

    def test_first_trick_friend_no_mighty_lead_and_eval_penalty(self):
        st = deal_game(1, 0, seed=1)
        st.phase = "trick_play"
        st.declarer = 0
        st.trump = "C"
        st.contract = 14
        st.friend_spec = {"type": "first_trick"}
        st.trick_num = 1
        st.lead_seat = 0
        st.current_turn = 0
        st.hands[0] = ["SA", JOKER, "CK", "CQ", "D5", "S4", "H3", "D2", "C4", "C5"]
        play = HeuristicBot.choose_play(st, 0)
        self.assertNotEqual(play["card"], "SA")
        self.assertNotEqual(play["card"], JOKER)

        st.friend_seat = 0
        fb = evaluate_game(st, [list(h) for h in st.hands], [], [], {0: 0, 1: 0, 2: 0, 3: 0, 4: 0})
        self.assertIn("초구 프렌드 자폭", fb["seats"][0]["summary"])

    def test_table_talk_reasoning_and_bluffing(self):
        st = deal_game(1, 0, seed=3)
        st.phase = "trick_play"
        st.declarer = 0
        st.trump = "S"
        st.contract = 13
        prompt = build_trick_prompt(st, 1, [])
        self.assertIn("Witty Tiki-Taka", prompt)
        self.assertNotIn("TABLE TALK REASONING", prompt)
        self.assertIn("KNOWN PUBLIC VOIDS:", prompt)

        # Card play choice must be 100% invariant to deceptive table-talk claims
        fake_chat = [{"seat": 2, "name": "Bot2", "chat": "스페이드 없어요 조커 들고 있어요", "game": 1}]
        res_chat = HeuristicBot.choose_play(st, 1, fake_chat)
        res_mute = HeuristicBot.choose_play(st, 1, [])
        self.assertIn(res_chat["card"], legal_plays(st, 1))
        self.assertEqual(res_chat["card"], res_mute["card"])

        st.result = {"ruling_won": True}
        st.hands[0] = ["SA", "SK", "SQ", "SJ", "S10", "H2", "H3", "D2", "D3", "C2"]
        fb_talk = evaluate_game(
            st,
            [list(h) for h in st.hands],
            [
                {"seat": 0, "chat": "기루다 넉넉합니다~ 오늘 크게 갑니다ㅋㅋ", "game": 1},
                {"seat": 2, "chat": "이재명님 벌써 김칫국 드시네요ㅎㅎ", "game": 1},
            ],
            [{"seat": 0, "thought": "블러핑: 기루다 과시"}],
            {0: 0, 1: 0, 2: 0, 3: 0, 4: 0},
        )
        fb_quiet = evaluate_game(
            st,
            [list(h) for h in st.hands],
            [],
            [],
            {0: 0, 1: 0, 2: 0, 3: 0, 4: 0},
        )
        self.assertEqual(fb_talk["seats"][0]["table_talk_impact"], "재미")
        self.assertEqual(fb_talk["seats"][0]["score"], fb_quiet["seats"][0]["score"])

    def test_kitty_discard_vulnerable_singleton_point_card(self):
        st = deal_game(1, 0, seed=1)
        st.declarer = 0
        st.trump = "S"
        st.contract = 14
        st.hands[0] = ["SA", JOKER, "SK", "SQ", "SJ", "S10", "HJ", "C2", "C3", "D4", "D5", "D6", "D7"]
        res = HeuristicBot.choose_kitty(st, 0)
        self.assertIn("HJ", res["discard"])

    def test_friend_never_calls_discarded_or_owned_card(self):
        st = deal_game(1, 0, seed=1)
        st.declarer = 0
        st.trump = "H"
        st.contract = 14
        st.hands[0] = ["SA", JOKER, "HK", "HQ", "HJ", "H9", "H4", "D2", "C4", "S3"]
        st.discarded = ["C3", "D5", "S2"]  # Discarded C3 JokerCall card
        f = HeuristicBot.choose_friend(st, 0)
        if f.get("type") == "card":
            self.assertNotIn(f["card"], st.discarded)
            self.assertNotIn(f["card"], st.hands[0])
        prompt = build_friend_prompt(st, 0, [])
        self.assertIn("Discarded in kitty", prompt)
        self.assertNotIn('{"type": "card", "card": "SA"}', prompt)

    def test_trick9_plays_joker_instead_of_stranding_until_t10(self):
        st = deal_game(1, 0, seed=5)
        st.phase = "trick_play"
        st.declarer = 0
        st.trump = "S"
        st.contract = 13
        st.friend_spec = {"type": "player", "seat": 2}
        st.friend_seat = 2
        st.friend_revealed = True
        st.trick_num = 9
        st.lead_seat = 0
        st.current_turn = 2
        st.current_trick = [TrickPlay(seat=0, card="SK"), TrickPlay(seat=1, card="D4")]
        st.hands[2] = [JOKER, "D9"]  # Seat 2 is Revealed Friend following Declarer's safe win
        play = HeuristicBot.choose_play(st, 2)
        self.assertEqual(play["card"], JOKER)

    def test_omniscient_kitty_rollout_raises_on_run_hand(self):
        st = deal_game(1, 0, seed=1)
        st.declarer = 0
        st.trump = "H"
        st.contract = 13
        st.hands = [
            ["SA", JOKER, "HA", "HK", "HQ", "HJ", "H10", "H9", "DA", "CA", "D2", "C2", "S2"],
            ["D3", "D4", "D5", "D6", "D7", "D8", "D9", "C3", "C4", "C5"],
            ["S3", "S4", "S5", "S6", "S7", "S8", "S9", "H2", "H3", "H4"],
            ["DK", "DQ", "DJ", "D10", "CK", "CQ", "CJ", "C10", "SK", "SQ"],
            ["H5", "H6", "H7", "H8", "C6", "C7", "C8", "C9", "SJ", "S10"],
        ]
        res = OmniscientBot.choose_kitty(st, 0)
        self.assertGreaterEqual(res["new_contract"], 18)

    def test_bidding_discipline_and_borderline_13_bid(self):
        st = deal_game(1, 0, seed=5)
        st.phase = "bidding"
        st.contract = None
        st.trump = None
        # 0-honor trash must NOT bid reckless 13, and thought must show real stats (never -9999)
        st.hands[1] = ["S9", "S8", "S7", "S6", "D2", "D3", "H2", "H3", "C2", "C4"]
        b_trash = HeuristicBot.choose_bid(st, 1)
        self.assertEqual(b_trash["action"], "pass")
        self.assertNotIn("-9999", b_trash["thought"])
        self.assertIn("승률", b_trash["thought"])
        self.assertIn("EV", b_trash["thought"])

        # Playable 5-card suit with honors + side Ace -> opens 13S
        st.hands[1] = ["SK", "SJ", "S9", "S8", "S6", "DA", "D3", "H4", "C5", "C2"]
        b_good = HeuristicBot.choose_bid(st, 1)
        self.assertEqual(b_good["action"], "bid")
        self.assertEqual(b_good["contract"], 13)
        self.assertEqual(b_good["suit"], "S")

    def test_v08_normalize_backrun_and_tactical_prompt(self):
        self.assertEqual(normalize_card_id("♠A"), "SA")
        self.assertEqual(normalize_card_id("♧3"), "C3")
        self.assertEqual(normalize_card_id("◆10"), "D10")
        self.assertEqual(normalize_card_id("joker"), "JOKER")

        st = deal_game(1, 0, seed=1)
        st.declarer = 0
        st.trump = "S"
        st.contract = 13
        st.friend_spec = {"type": "player", "seat": 1}
        st.friend_seat = 1
        st.won_cards[0] = ["SA", "SK", "SQ", "SJ", "S10", "HA", "HK", "HQ", "HJ"]
        st.won_cards[2] = ["CA", "CK", "CQ", "CJ", "C10", "DA", "DK", "DQ", "DJ"]
        res = compute_score(st)
        self.assertFalse(res["ruling_won"])
        self.assertEqual(res["opp_points"], 9)
        self.assertEqual(res["multiplier"], 1)

        prompt = build_trick_prompt(st, 2, [], time_bank=85.5)
        self.assertIn("YOUR ROLE & GOAL:", prompt)
        self.assertIn("TRICK HIERARCHY:", prompt)
        self.assertIn("UNPLAYED CARDS", prompt)
        self.assertIn("85.5s bank", prompt)

    def test_club_room_table_talk_and_pacing(self):
        st = deal_game(1, 0, seed=7)
        b_prompt = build_bidding_prompt(st, 1, [])
        t_prompt = build_trick_prompt(st, 1, [])
        for nick in SEAT_NICKNAMES:
            self.assertIn(nick, b_prompt)
            self.assertIn(nick, t_prompt)
        self.assertIn("NEVER write dry move narration", b_prompt)
        self.assertIn("단순 행동 중계 금지", t_prompt)

        async def _run():
            with tempfile.TemporaryDirectory() as tmpdir:
                orch = MatchOrchestrator(runs_dir=tmpdir)
                orch.simulate_bot_delay = False
                orch.seat_models = [
                    "mock:heuristic",
                    "mock:omniscient",
                    "mock:xiao",
                    "mock:heuristic",
                    "mock:heuristic",
                ]
                orch.seat_names = [f"Bot{i}" for i in range(5)]
                orch.game_num = 1
                await orch._play_single_game()
                self.assertGreaterEqual(len(orch.chat_log), 3)
                self.assertLessEqual(len(orch.chat_log), 40)
                for entry in orch.chat_log:
                    msg = entry["chat"]
                    self.assertNotEqual(msg, "패스합니다.")
                    self.assertFalse(msg.endswith("냅니다."))
                    self.assertFalse(msg.endswith("보탭니다."))
                    self.assertFalse(msg.endswith("버립니다."))

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
