let modelsCatalog = [];
let currentState = null;
let revealHands = true;
let holdTrickPlays = null;
let holdTrickWinner = null;
let holdTrickNum = null;
let holdTrickTimer = null;
let lastTrickHistoryLen = 0;

const SEAT_NAMES = ["이재명", "트럼프", "시진핑", "푸틴", "마크롱"];
function seatName(i) {
  return SEAT_NAMES[i] ?? `Seat ${i}`;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[ch]);
}

const POINT_SYM = { S: "♠", H: "♥", C: "♣", D: "◆", NT: "NT" };
const NON_POINT_SYM = { S: "♤", H: "♡", C: "♧", D: "◇" };
const POINT_RANKS = new Set(["10", "J", "Q", "K", "A"]);
const FULL_RANKS = ["A", "K", "Q", "J", "10", "9", "8", "7", "6", "5", "4", "3", "2"];

function formatCardPlain(c) {
  if (c === "JOKER") return "JOKER";
  const s = c[0];
  const r = c.slice(1);
  const sym = POINT_RANKS.has(r) ? (POINT_SYM[s] || s) : (NON_POINT_SYM[s] || s);
  return `${sym}${r}`;
}

function inferDeveloper(name) {
  const n = (name || "").toLowerCase();
  if (n.includes("gemini") || n.includes("orchestrator")) return "Google";
  if (n.includes("claude")) return "Anthropic";
  if (n.includes("gpt")) return "OpenAI";
  if (n.includes("grok")) return "xAI";
  if (n.includes("deepseek")) return "DeepSeek";
  if (n.includes("qwen")) return "Alibaba (Qwen)";
  if (n.includes("glm")) return "Zhipu (GLM)";
  if (n.includes("kimi")) return "Moonshot (Kimi)";
  if (n.includes("minimax")) return "MiniMax";
  if (n.includes("mimo")) return "Xiaomi (MiMo)";
  if (n.includes("hy4")) return "Tencent (Hunyuan)";
  if (n.includes("step")) return "StepFun";
  if (n.includes("longcat")) return "Meituan (LongCat)";
  return "Other";
}

function parseModelMeta(modelId, label) {
  const mid = modelId || "";
  if (mid === "mock:omniscient") {
    return { developer: "Built-in Bot", modelName: "Omniscient Optimal Bot", plan: "Local" };
  }
  if (mid === "mock:xiao") {
    return { developer: "Built-in Bot", modelName: "Mighty Network Xiao Bot", plan: "Local" };
  }
  if (mid.startsWith("mock:")) {
    return { developer: "Built-in Bot", modelName: "Heuristic Bot", plan: "Local" };
  }
  if (mid.startsWith("opencode:")) {
    const raw = mid.slice("opencode:".length);
    const idx = raw.indexOf("/");
    const plan = idx !== -1 ? raw.slice(0, idx) : "opencode";
    const modelName = idx !== -1 ? raw.slice(idx + 1) : raw;
    return { developer: inferDeveloper(modelName), modelName, plan };
  }
  if (mid.startsWith("agy:")) {
    const modelName = label || mid.slice(4);
    return { developer: inferDeveloper(modelName), modelName, plan: "Antigravity" };
  }
  return { developer: inferDeveloper(label || mid), modelName: label || mid, plan: "" };
}

function renderSuitOrder(st, displayTrick = 0) {
  const el = document.getElementById("suit-order");
  if (!el) return;
  if (!st || (!st.trump && displayTrick <= 0)) {
    el.textContent = "트릭: -  |  기루다: -  |  선공: -";
    return;
  }
  const trickStr = displayTrick > 0 ? `${displayTrick}/10` : "-";
  const trumpStr = st && st.trump ? (POINT_SYM[st.trump] || st.trump) : "-";
  const firstPlay =
    (st.current_trick && st.current_trick[0]) ||
    (holdTrickPlays && holdTrickPlays[0]) ||
    null;
  let leadStr = "-";
  if (firstPlay) {
    const leadSuit = firstPlay.card === "JOKER" ? firstPlay.joker_suit : firstPlay.card[0];
    leadStr = POINT_SYM[leadSuit] || leadSuit || "-";
  }
  el.textContent = `트릭: ${trickStr}  |  기루다: ${trumpStr}  |  선공: ${leadStr}`;
}

function renderUnplayedCards(st) {
  const el = document.getElementById("unplayed-list");
  if (!el) return;
  const played = new Set();
  for (const t of st.trick_history || []) {
    for (const p of t.plays || []) played.add(p.card);
  }
  for (const p of st.current_trick || []) played.add(p.card);

  // Order suits left-to-right by current trick hierarchy
  const suitOrder = [];
  if (st.trump && ["S", "D", "H", "C"].includes(st.trump)) {
    suitOrder.push(st.trump);
  }
  const firstPlay = (st.current_trick && st.current_trick[0]) || null;
  if (firstPlay) {
    const leadSuit = firstPlay.card === "JOKER" ? firstPlay.joker_suit : firstPlay.card[0];
    if (leadSuit && ["S", "D", "H", "C"].includes(leadSuit) && !suitOrder.includes(leadSuit)) {
      suitOrder.push(leadSuit);
    }
  }
  for (const s of ["S", "D", "H", "C"]) {
    if (!suitOrder.includes(s)) suitOrder.push(s);
  }

  const cols = [];
  for (const suit of suitOrder) {
    const cards = FULL_RANKS.map((r) => `${suit}${r}`).filter((c) => !played.has(c));
    if (cards.length) {
      cols.push(`<div class="unplayed-col">${cards.map(formatCard).join("")}</div>`);
    }
  }
  const jokerTop = !played.has("JOKER")
    ? `<div class="unplayed-joker-top">${formatCard("JOKER")}</div>`
    : "";
  el.innerHTML = `${jokerTop}<div class="unplayed-cols">${cols.join("")}</div>`;
}

function formatCard(c) {
  if (c === "JOKER") return `<span class="card-chip joker">JOKER</span>`;
  const s = c[0];
  const r = c.slice(1);
  const isRed = s === "D" || s === "H";
  const sym = POINT_RANKS.has(r) ? (POINT_SYM[s] || s) : (NON_POINT_SYM[s] || s);
  return `<span class="card-chip ${isRed ? "red" : ""}">${escapeHtml(sym)}${escapeHtml(r)}</span>`;
}

async function fetchModels() {
  const res = await fetch("/api/models");
  const data = await res.json();
  modelsCatalog = data.models || [];
  renderModelSelectors();
}

function renderModelSelectors() {
  const container = document.getElementById("seat-selectors");
  const countEl = document.getElementById("model-count");
  countEl.textContent = `총 ${modelsCatalog.length}개 모델 사용 가능`;

  const prev = [0, 1, 2, 3, 4].map((i) => {
    const el = document.getElementById(`select-seat-${i}`);
    return el ? el.value : null;
  });

  container.innerHTML = "";
  const groups = {};
  for (const m of modelsCatalog) {
    const meta = parseModelMeta(m.id, m.label);
    if (!groups[meta.developer]) groups[meta.developer] = [];
    groups[meta.developer].push({ ...m, meta });
  }
  const devOrder = Object.keys(groups).sort((a, b) => {
    if (a === "Built-in Bot") return 1;
    if (b === "Built-in Bot") return -1;
    if (a === "Other") return 1;
    if (b === "Other") return -1;
    return a.localeCompare(b);
  });

  for (let i = 0; i < 5; i++) {
    const row = document.createElement("div");
    row.className = "seat-row";
    const lbl = document.createElement("label");
    lbl.textContent = seatName(i);
    const sel = document.createElement("select");
    sel.id = `select-seat-${i}`;

    for (const dev of devOrder) {
      const list = groups[dev];
      if (!list || !list.length) continue;
      const og = document.createElement("optgroup");
      og.label = dev;
      for (const m of list) {
        const opt = document.createElement("option");
        opt.value = m.id;
        opt.textContent = m.meta.plan ? `${m.meta.modelName} (${m.meta.plan})` : m.meta.modelName;
        og.appendChild(opt);
      }
      sel.appendChild(og);
    }

    if (prev[i]) {
      sel.value = prev[i];
    } else if (modelsCatalog.length > 1) {
      const realModels = modelsCatalog.filter((m) => m.provider !== "mock");
      if (realModels.length >= 5) {
        sel.value = realModels[i % realModels.length].id;
      }
    }
    row.appendChild(lbl);
    row.appendChild(sel);
    container.appendChild(row);
  }
}

function renderState(st) {
  currentState = st;
  if (st.version) {
    const vEl = document.getElementById("app-version");
    if (vEl) vEl.textContent = `v${st.version}`;
    document.title = `Mighty Arena v${st.version} — 5-AI 관전 테이블`;
  }
  const isClaimed = st.claimed_by !== null && st.claimed_by !== undefined;
  const metaGameEl = document.getElementById("meta-game");
  metaGameEl.textContent =
    st.game_num > 0 ? `제 ${st.game_num}판\n(딜러: ${seatName(st.dealer)})` : "대기 중";
  metaGameEl.title =
    st.match_seed !== null && st.match_seed !== undefined
      ? `매치 시드: ${st.match_seed}${st.deal_seed != null ? ` / 현재 딜 시드: ${st.deal_seed}` : ""}`
      : "";
  // Current trick in 5-seat geometry (hold completed trick for 3s unless next lead plays)
  const hist = st.trick_history || [];
  const cur = st.current_trick || [];
  if (cur.length > 0 || hist.length < lastTrickHistoryLen) {
    holdTrickPlays = null;
    holdTrickWinner = null;
    holdTrickNum = null;
    if (holdTrickTimer) {
      clearTimeout(holdTrickTimer);
      holdTrickTimer = null;
    }
  } else if (hist.length > lastTrickHistoryLen && cur.length === 0) {
    const lastT = hist[hist.length - 1];
    holdTrickPlays = lastT ? lastT.plays : null;
    holdTrickWinner = lastT ? lastT.winner : null;
    holdTrickNum = lastT ? lastT.trick_num : null;
    if (holdTrickTimer) clearTimeout(holdTrickTimer);
    holdTrickTimer = setTimeout(() => {
      holdTrickPlays = null;
      holdTrickWinner = null;
      holdTrickNum = null;
      holdTrickTimer = null;
      if (currentState) renderState(currentState);
    }, 3000);
  }
  lastTrickHistoryLen = hist.length;

  const displayTrick =
    cur.length === 0 && holdTrickNum !== null ? holdTrickNum : (st.trick_num || 0);
  const phaseUpper = (st.phase || "idle").toUpperCase();
  let phaseLabel = phaseUpper;
  if (isClaimed) {
    phaseLabel = `CLAIM 대기 (${st.trick_num}/10 트릭)`;
  } else if (st.phase === "trick_play" || (cur.length === 0 && holdTrickNum !== null)) {
    phaseLabel = `${displayTrick} / 10 트릭`;
  } else if (st.phase === "finished" && displayTrick > 0) {
    phaseLabel = "종료 (10/10 트릭)";
  }
  document.getElementById("meta-phase").textContent = phaseLabel;

  const declSeat = st.declarer ?? st.highest_bidder;
  const contractText = st.contract
    ? `공약: ${st.contract} ${POINT_SYM[st.trump] || st.trump} (주공: ${seatName(declSeat)})`
    : "공약: -";
  document.getElementById("contract-text").textContent = contractText;

  let friendText = "프렌드: -";
  if (st.friend_spec) {
    const t = st.friend_spec.type;
    const revStr = st.friend_revealed ? ` (${seatName(st.friend_seat)})` : "";
    if (t === "none") {
      friendText = "프렌드: 노프렌드 (1 vs 4)";
    } else if (t === "first_trick") {
      friendText = `프렌드: 초구 프렌드${revStr}`;
    } else if (t === "last_trick") {
      friendText = `프렌드: 막구 프렌드${revStr}`;
    } else if (t === "player") {
      friendText = `프렌드: ${seatName(st.friend_spec.seat)} 지명`;
    } else if (t === "card") {
      const fc = st.friend_spec.card;
      const mightyC = st.trump === "S" ? "DA" : "SA";
      const jcC = st.trump === "C" ? "S3" : "C3";
      let fLabel = `${formatCardPlain(fc)} 프렌드`;
      if (fc === mightyC) fLabel = "마이티 프렌드";
      else if (fc === "JOKER") fLabel = "조커 프렌드";
      else if (fc === jcC) fLabel = "조커 콜 프렌드";
      friendText = `프렌드: ${fLabel}${st.friend_revealed ? revStr : " (비공개)"}`;
    }
  }
  document.getElementById("friend-text").textContent = friendText;
  const lr = st.last_result;
  document.getElementById("score-bar").textContent =
    isClaimed && lr
      ? `여당 ${st.ruling_points} : ${st.opp_points} 야당 (클레임 확정 → ${lr.ruling_points} : ${lr.opp_points})`
      : `여당 ${st.ruling_points} : ${st.opp_points} 야당`;
  const claimEl = document.getElementById("claim-banner");
  if (claimEl) {
    if (isClaimed) {
      claimEl.classList.remove("hidden");
      claimEl.textContent = `🎯 ${seatName(st.claimed_by)} 자동 클레임 (남은 ${st.claimed_tricks}트릭 전승) — ${st.claim_reason || ""}`;
    } else {
      claimEl.classList.add("hidden");
      claimEl.textContent = "";
    }
  }
  const rulingListEl = document.getElementById("ruling-cards-list");
  if (rulingListEl) {
    const rCards = st.ruling_won_point_cards || [];
    rulingListEl.innerHTML = rCards.length ? rCards.map(formatCard).join("") : `<span class="muted">-</span>`;
  }
  const discListEl = document.getElementById("discarded-cards-list");
  if (discListEl) {
    const dCards = st.discarded || [];
    if (!dCards.length) {
      discListEl.innerHTML = `<span class="muted">-</span>`;
    } else {
      discListEl.innerHTML = revealHands ? dCards.map(formatCard).join("") : `<span class="muted">비공개 3장</span>`;
    }
  }
  renderSuitOrder(st, displayTrick);
  renderUnplayedCards(st);

  const trickEl = document.getElementById("current-trick");
  const playBySeat = {};
  for (const p of (cur.length > 0 ? cur : (holdTrickPlays || []))) {
    playBySeat[p.seat] = p;
  }
  trickEl.innerHTML = [2, 3, 1, 4, 0]
    .map((seat) => {
      const p = playBySeat[seat];
      const winCls = cur.length === 0 && holdTrickWinner === seat ? " trick-winner" : "";
      const sLabel = escapeHtml(seatName(seat));
      if (p) {
        return `<div class="trick-slot trick-slot-${seat}${winCls}">${sLabel}: ${formatCard(p.card)}</div>`;
      }
      return `<div class="trick-slot trick-slot-${seat} empty">${sLabel}</div>`;
    })
    .join("");

  // Seats
  for (const s of st.seats || []) {
    const el = document.getElementById(`seat-${s.seat}`);
    if (!el) continue;
    const isActive = st.active_seat === s.seat;
    el.className = `seat-card seat-pos-${s.seat} ${isActive ? "active" : ""}`;

    const specFriend = st.friend_revealed ? st.friend_seat : st.spectator_friend_seat;
    let roleHtml = `<span class="role-badge">대기</span>`;
    if (st.declarer !== null && st.declarer !== undefined) {
      if (st.declarer === s.seat) {
        roleHtml = `<span class="role-badge role-declarer">주공</span>`;
      } else if (specFriend === s.seat) {
        roleHtml = `<span class="role-badge role-friend">프렌드</span>`;
      } else {
        roleHtml = `<span class="role-badge role-opp">야당</span>`;
      }
    }

    const isRevealedRuling =
      st.declarer !== null &&
      st.declarer !== undefined &&
      (s.seat === st.declarer || (st.friend_revealed && st.friend_seat === s.seat));
    const wonPtCards = s.won_point_cards || [];
    const wonPtsHtml =
      !isRevealedRuling && wonPtCards.length > 0
        ? `<div class="won-pts-row"><span class="won-pts-label">획득:</span>${wonPtCards.map(formatCard).join("")}</div>`
        : "";

    const ponderText =
      s.ponder_status === "pondering"
        ? `<span class="ponder-tag pondering">💭 고민 중...</span>`
        : s.ponder_status === "ready"
        ? `<span class="ponder-tag">✓ 메모 준비</span>`
        : "";

    const cardsHtml = revealHands
      ? (s.hand || []).map(formatCard).join("")
      : `<span class="muted">카드 ${escapeHtml(s.hand_count)}장</span>`;

    const meta = parseModelMeta(s.model_id, s.name);
    const turnRem = s.turn_base_remaining !== undefined ? s.turn_base_remaining : 10.0;
    const safeDev = escapeHtml(meta.developer);
    const safeModel = escapeHtml(meta.modelName);
    const safeSeatName = escapeHtml(seatName(s.seat));
    el.innerHTML = `
      <div class="seat-header">
        <div class="seat-title-wrap" title="${safeDev} · ${safeModel}">
          <span class="seat-dev">${safeSeatName} · ${safeDev}</span>
          <span class="seat-name">${safeModel}</span>
        </div>
        ${roleHtml}
      </div>
      <div class="seat-stats">
        <span>점수: <b>${escapeHtml(s.score)}</b></span>
        <span>턴 <b id="turn-${s.seat}">${escapeHtml(turnRem)}s</b> | 게임 <b id="bank-${s.seat}">${escapeHtml(s.time_bank)}s</b></span>
      </div>
      ${ponderText}
      <div class="hand-cards">${cardsHtml}</div>
      ${wonPtsHtml}
    `;
  }

  // Buttons
  document.getElementById("btn-pause").classList.toggle("hidden", st.status !== "running");
  document.getElementById("btn-resume").classList.toggle("hidden", st.status !== "paused");
  const btnNext = document.getElementById("btn-next");
  const showNext = Boolean(st.waiting_for_next_game) || (!st.auto_next_game && st.status === "running");
  btnNext.classList.toggle("hidden", !showNext);
  btnNext.classList.toggle("primary", Boolean(st.waiting_for_next_game));

  // Simultaneous Live Logs: Table Talk + Thoughts/Ponder (newline after speaker & elapsed time)
  document.getElementById("live-chat").innerHTML = (st.chat_log || [])
    .slice().reverse()
    .map((c) => {
      const elStr = c.elapsed !== undefined ? ` (${c.elapsed}s)` : "";
      const cName = String(c.name || "").split("/").pop();
      return `<div class="log-item"><div class="log-header"><strong>${escapeHtml(seatName(c.seat))}</strong> <span class="muted">${escapeHtml(cName)}${escapeHtml(elStr)}</span></div><div class="log-body">${escapeHtml(c.chat)}</div></div>`;
    })
    .join("");

  const ponderItems = (st.seats || [])
    .filter((s) => s.ponder_note)
    .map((s) => `<div class="log-item"><div class="log-header"><strong>[Ponder ${escapeHtml(seatName(s.seat))}]</strong></div><div class="log-body">${escapeHtml(s.ponder_note)}</div></div>`);
  const thoughtItems = (st.thought_log || [])
    .slice().reverse()
    .map((t) => {
      const elStr = t.elapsed !== undefined ? ` (${t.elapsed}s)` : "";
      const tName = String(t.name || "").split("/").pop();
      return `<div class="log-item"><div class="log-header"><strong>${escapeHtml(seatName(t.seat))}</strong> <span class="muted">${escapeHtml(tName)}${t.timed_out ? " ⏰" : ""}${escapeHtml(elStr)}</span></div><div class="log-body">${escapeHtml(t.thought)}</div></div>`;
    });
  document.getElementById("live-thoughts").innerHTML = [...ponderItems, ...thoughtItems].join("");

  document.getElementById("tab-tricks").innerHTML = (st.trick_history || [])
    .slice().reverse()
    .map((t) => {
      const plays = t.plays.map((p) => `${escapeHtml(seatName(p.seat))}:${formatCard(p.card)}`).join(" ");
      return `<div class="log-item"><strong>T${escapeHtml(t.trick_num)}</strong> (승: ${escapeHtml(seatName(t.winner))}, +${escapeHtml(t.points)}점) <span class="cum-score">[누적 여당 ${escapeHtml(t.ruling_cum ?? 0)} : ${escapeHtml(t.opp_cum ?? 0)} 야당]</span><br/>${plays}</div>`;
    })
    .join("");

  document.getElementById("tab-scores").innerHTML = (st.game_results || [])
    .slice().reverse()
    .map((g) => {
      const fb = g.feedback || {};
      const ca = fb.contract_analysis ? `<div class="muted">${escapeHtml(fb.contract_analysis.summary)}</div>` : "";
      const seatFbs = fb.seats
        ? Object.values(fb.seats).map((sf) => `<div>• ${escapeHtml(seatName(sf.seat))}: ${escapeHtml(sf.summary)}</div>`).join("")
        : "";
      const seedInfo =
        g.deal_seed !== null && g.deal_seed !== undefined
          ? ` <span class="muted">(seed: ${escapeHtml(g.deal_seed)})</span>`
          : "";
      const multStr = (g.multipliers || []).map(escapeHtml).join(", ");
      const deltaStr = (g.deltas || []).map(escapeHtml).join(", ");
      return `<div class="log-item"><strong>제 ${escapeHtml(g.game_num)}판</strong> ${g.ruling_won ? "여당 승" : "야당 승"} (${escapeHtml(g.ruling_points)}/${escapeHtml(g.contract)} ${escapeHtml(g.trump)}) ${multStr}${seedInfo}<br/>변동: [${deltaStr}]${ca}${seatFbs}</div>`;
    })
    .join("");
}

function connectSSE() {
  const evtSource = new EventSource("/api/events");
  evtSource.addEventListener("state_update", (e) => {
    renderState(JSON.parse(e.data));
  });
  evtSource.addEventListener("timer_tick", (e) => {
    const d = JSON.parse(e.data);
    const turnEl = document.getElementById(`turn-${d.seat}`);
    if (turnEl && d.turn_base_remaining !== undefined) turnEl.textContent = `${d.turn_base_remaining}s`;
    const bankEl = document.getElementById(`bank-${d.seat}`);
    if (bankEl) bankEl.textContent = `${d.time_bank}s`;
  });
  evtSource.addEventListener("ponder_update", (e) => {
    if (currentState) {
      const d = JSON.parse(e.data);
      const seat = currentState.seats[d.seat];
      if (seat) {
        seat.ponder_status = d.status;
        seat.ponder_note = d.note;
        renderState(currentState);
      }
    }
  });
}

// UI Bindings
document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab, .tab-panel").forEach((el) => el.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
  });
});

document.getElementById("chk-reveal-hands").addEventListener("change", (e) => {
  revealHands = e.target.checked;
  if (currentState) renderState(currentState);
});

document.getElementById("btn-setup").addEventListener("click", () => {
  document.getElementById("setup-modal").classList.remove("hidden");
});
document.getElementById("btn-close-setup").addEventListener("click", () => {
  document.getElementById("setup-modal").classList.add("hidden");
});
document.getElementById("btn-refresh-models").addEventListener("click", async () => {
  const res = await fetch("/api/models/refresh", { method: "POST" });
  const data = await res.json();
  modelsCatalog = data.models || [];
  renderModelSelectors();
});
document.getElementById("btn-random-5").addEventListener("click", () => {
  const pool = modelsCatalog.filter((m) => m.provider !== "mock");
  const src = pool.length >= 5 ? pool : modelsCatalog;
  const shuffled = [...src].sort(() => Math.random() - 0.5);
  for (let i = 0; i < 5; i++) {
    const sel = document.getElementById(`select-seat-${i}`);
    if (sel && shuffled[i % shuffled.length]) sel.value = shuffled[i % shuffled.length].id;
  }
});
document.getElementById("btn-start-match").addEventListener("click", async () => {
  const seats = [0, 1, 2, 3, 4].map((i) => document.getElementById(`select-seat-${i}`).value);
  const ponder_enabled = document.getElementById("opt-ponder").checked;
  const auto_next_game = document.getElementById("opt-auto-next").checked;
  const seedRaw = (document.getElementById("opt-seed")?.value || "").trim();
  const payload = { seats, ponder_enabled, auto_next_game };
  if (seedRaw !== "") {
    const parsedSeed = Number.parseInt(seedRaw, 10);
    if (!Number.isNaN(parsedSeed)) {
      payload.seed = parsedSeed;
    }
  }
  await fetch("/api/game/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  document.getElementById("setup-modal").classList.add("hidden");
});

document.getElementById("btn-pause").addEventListener("click", () => fetch("/api/game/pause", { method: "POST" }));
document.getElementById("btn-resume").addEventListener("click", () => fetch("/api/game/resume", { method: "POST" }));
document.getElementById("btn-stop").addEventListener("click", () => fetch("/api/game/stop", { method: "POST" }));
document.getElementById("btn-next").addEventListener("click", () => fetch("/api/game/next", { method: "POST" }));

fetchModels();
connectSSE();
