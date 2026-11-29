const boardEl = document.querySelector("#board");
const tabsEl = document.querySelector("#tabs");
const metaEl = document.querySelector("#meta");
const bannerEl = document.querySelector("#banner");
const refreshBtn = document.querySelector("#refresh");
const filterEl = document.querySelector("#filter");

let board = null;
let activeGroup = "1";
const colorIndex = {};
let swipe = null;

function swatch(a, b) {
  const top = a || "#6d7c73";
  const bottom = b || top;
  return `<i class="swatch" style="background: linear-gradient(${top} 50%, ${bottom} 50%)"></i>`;
}

function teamLabel(team) {
  if (!team) return `<span class="name">TBD</span>`;
  const name = escapeHtml(team.name);
  return `${swatch(team.colour_a, team.colour_b)}<span class="name" title="${name}">${name}</span>`;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function formatDate(iso) {
  if (!iso) return "";
  const [year, month, day] = iso.split("-").map(Number);
  return new Date(year, month - 1, day).toLocaleDateString("en-CA", {
    weekday: "short",
    month: "short",
    day: "numeric",
  });
}

function formatTime(value) {
  if (!value) return "";
  const [hourRaw, minute] = value.split(":");
  const hour = Number(hourRaw);
  const suffix = hour >= 12 ? "PM" : "AM";
  return `${hour % 12 || 12}:${minute} ${suffix}`;
}

function formatUpdated(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  return date.toLocaleString("en-CA", {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

function gdClass(value) {
  if (value > 0) return "gd pos";
  if (value < 0) return "gd neg";
  return "gd";
}

function formatGd(value) {
  if (value > 0) return `+${value}`;
  return String(value);
}

function tagClass(label) {
  const name = (label || "").toLowerCase();
  if (name.includes("pending")) return "tag pending";
  if (name === "final") return "tag final";
  return "tag";
}

function matches(query, ...parts) {
  if (!query) return false;
  const haystack = parts.filter(Boolean).join(" ").toLowerCase();
  return haystack.includes(query);
}

function isJuventus(...parts) {
  return parts.filter(Boolean).join(" ").toLowerCase().includes("juventus");
}

function formatCardWhen(iso, time) {
  let date = "";
  if (iso) {
    const [year, month, day] = iso.split("-").map(Number);
    date = new Date(year, month - 1, day).toLocaleDateString("en-CA", {
      month: "short",
      day: "numeric",
    });
  }
  const clock = formatTime(time).replace(" AM", "a").replace(" PM", "p");
  return [date, clock].filter(Boolean).join(" · ");
}

function gameTags(game) {
  const bits = [];
  const label = game.score?.label || "";
  const routineScore = ["", "final", "score", "pending"].includes(label.toLowerCase());
  if (game.score && !routineScore) {
    bits.push(`<span class="${tagClass(label)}">${escapeHtml(label)}</span>`);
  }
  const status = game.status_label || "";
  if (!game.score && status && status.toLowerCase() !== "scheduled" && status.toLowerCase() !== "completed") {
    bits.push(`<span class="tag">${escapeHtml(status)}</span>`);
  }
  return bits.join("");
}

function renderGame(game, query) {
  const home = game.home?.name || "TBD";
  const away = game.away?.name || "TBD";
  const hit = matches(query, home, away) ? " is-match" : "";
  const featured = isJuventus(home, away) ? " is-juve" : "";
  const exhibit = game.exhibition ? " is-ex" : "";
  const pending = game.score?.status === "pending_approval" ? " pending" : "";
  const scoreText = game.score ? `${game.score.home}–${game.score.away}` : "vs";
  const score = game.score
    ? `<b class="score${pending}">${scoreText}</b>`
    : `<b class="score vs">vs</b>`;
  const tags = gameTags(game);
  const when = formatCardWhen(game.date, game.time);
  const whenFull = [formatDate(game.date), formatTime(game.time)].filter(Boolean).join(" · ");
  const title = escapeHtml([
    whenFull,
    `${home} ${scoreText} ${away}`,
    game.score?.label,
    game.exhibition ? "Exhibition" : "",
    !game.score ? game.status_label : "",
    game.venue,
  ].filter(Boolean).join(" · "));
  return `<article class="game${hit}${featured}${exhibit}" title="${title}">
    <span class="when">${when}</span>
    <span class="side">${teamLabel(game.home)}</span>
    ${score}
    <span class="side">${teamLabel(game.away)}</span>
    ${tags ? `<span class="tags">${tags}</span>` : ""}
  </article>`;
}

function tierTitle(division, tier) {
  if (!division.is_club && /^[0-9]/.test(tier.name)) return `Division ${tier.name}`;
  return tier.name;
}

const RESULT_VIEWS = [
  { tier: /^tier 2 orange$/i, team: /kaplinsky/i, label: "Kaplinsky" },
  { tier: /^tier 2 red$/i, team: /bosch/i, label: "Bosch" },
  { tier: /^tier 2 green$/i, team: /tadic/i, label: "Tadic" },
  { tier: /^tier 1\b/i, team: /zebie/i, label: "Zebie" },
];

function referenceTeams(tier) {
  const refs = [];
  for (const view of RESULT_VIEWS) {
    if (!view.tier.test(tier.name || "")) continue;
    for (const row of tier.standings) {
      if (view.team.test(row.team || "")) refs.push({ name: row.team, label: view.label });
    }
  }
  return refs;
}

function resultAgainst(fixtures, us, them) {
  const league = (fixtures || []).filter(
    (game) =>
      !game.exhibition &&
      ((game.home === us && game.away === them) || (game.home === them && game.away === us))
  );
  const game = league.find((item) => item.played) || league[0];
  if (!game || !game.played || game.status === "approved_double_forfeit") {
    const note = game?.status === "approved_double_forfeit" ? "Double forfeit" : "Not played yet";
    return { kind: "unplayed", title: note };
  }
  const weAreHome = game.home === us;
  const ours = weAreHome ? game.home_goals : game.away_goals;
  const theirs = weAreHome ? game.away_goals : game.home_goals;
  const score = `${ours}–${theirs}`;
  if (ours > theirs) return { kind: "win", title: `Beat ${score}` };
  if (ours < theirs) return { kind: "loss", title: `Lost ${score}` };
  return { kind: "draw", title: `Drew ${score}` };
}

function resultMark(tier, teamName) {
  const marks = referenceTeams(tier)
    .filter((ref) => ref.name !== teamName)
    .map((ref) => {
      const result = resultAgainst(tier.fixtures, ref.name, teamName);
      const title = escapeHtml(`${ref.label}: ${result.title}`);
      return `<i class="result-dot ${result.kind}" title="${title}" role="img" aria-label="${title}"></i>`;
    });
  return marks.join("");
}

function renderTier(division, tier, query) {
  const standings = tier.standings.map((row, index) => {
    const hit = matches(query, row.team) ? " is-match" : "";
    const featured = isJuventus(row.team) ? " is-juve" : "";
    return `<tr class="${`${hit}${featured}`.trim()}">
      <td>
        <div class="team-top">
          <span class="team-name" title="${escapeHtml(row.team)}">${swatch(row.colour_a, row.colour_b)}<span>${index + 1}. ${escapeHtml(row.team)}</span>${resultMark(tier, row.team)}</span>
          <span class="pts">${row.pts}<small> ${row.pts === 1 ? "pt" : "pts"}</small></span>
        </div>
        <div class="record">${row.gp} GP · ${row.w}-${row.t}-${row.l} · GA ${row.ga} · GD <span class="${gdClass(row.gd)}">${formatGd(row.gd)}</span></div>
      </td>
    </tr>`;
  }).join("");

  const recent = tier.recent_games.length
    ? tier.recent_games.map((game) => renderGame(game, query)).join("")
    : `<p class="empty">No scores entered yet.</p>`;
  const upcoming = tier.upcoming.length
    ? tier.upcoming.map((game) => renderGame(game, query)).join("")
    : `<p class="empty">Nothing left on the schedule.</p>`;

  const visible = !query || standings.includes("is-match") || recent.includes("is-match") || upcoming.includes("is-match");
  const color = String(tier.name || "").replace(/^tier\s*\d+\s*/i, "").trim() || tier.name;
  return `<article class="tier${visible ? "" : " hidden"}" data-visible="${visible ? "yes" : "no"}" data-color="${escapeHtml(color)}">
    <header>
      <h3>${escapeHtml(tierTitle(division, tier))}</h3>
      <div class="count">${tier.standings.length || tier.team_count} teams · ${tier.games_scored} scored · ${tier.games_scheduled} scheduled</div>
    </header>
    <section class="block standings">
      <h4>Standings</h4>
      ${tier.standings.length ? `<table><tbody>${standings}</tbody></table>` : `<p class="empty">Standings are hidden for this division.</p>`}
    </section>
    <section class="block">
      <h4>Recent scores</h4>
      <div class="games">${recent}</div>
    </section>
    <section class="block">
      <h4>Up next</h4>
      <div class="games">${upcoming}</div>
    </section>
  </article>`;
}

function tierGroup(name) {
  const match = String(name || "").match(/tier\s*(\d+)/i);
  return match ? match[1] : "Other";
}

function groupLabel(key) {
  return /^\d+$/.test(key) ? `Tier ${key}` : key;
}

function visibleCards(boardNode) {
  return [...boardNode.querySelectorAll(":scope > .tier")].filter((card) => card.dataset.visible !== "no");
}

function showColor(boardNode, index) {
  const panel = boardNode.closest(".division");
  const key = panel?.id.replace("panel-", "") || activeGroup;
  const cards = visibleCards(boardNode);
  if (!cards.length) return;
  const next = Math.max(0, Math.min(index, cards.length - 1));
  colorIndex[key] = next;
  cards.forEach((card, i) => card.classList.toggle("is-color", i === next));
  const colors = panel?.querySelector(".colors");
  if (!colors) return;
  colors.innerHTML = cards.length < 2 ? "" : cards.map((card, i) => {
    const label = escapeHtml(card.dataset.color || "");
    const on = i === next;
    return `<button type="button" class="color${on ? " is-on" : ""}" data-index="${i}" aria-pressed="${on}">${label}</button>`;
  }).join("");
}

function applyColors() {
  document.querySelectorAll(".board").forEach((boardNode) => {
    const key = boardNode.closest(".division")?.id.replace("panel-", "") || "";
    showColor(boardNode, colorIndex[key] || 0);
  });
}

function render() {
  const query = filterEl.value.trim().toLowerCase();
  if (!board) return;
  bannerEl.classList.toggle("hidden", !board.errors?.length);
  bannerEl.textContent = board.errors?.length ? board.errors.join(" ") : "";
  metaEl.innerHTML = `
    <span>Updated ${formatUpdated(board.updated_at)}${board.cached ? " · cached" : ""}</span>
    <span>Indoor tie-break: head-to-head for two teams, then fewest goals against, then goal difference. Exhibition games are listed and are not in the table.</span>
    <a href="${escapeHtml(board.source)}" target="_blank" rel="noreferrer">Source schedules</a>`;

  const grouped = new Map();
  for (const division of board.divisions) {
    for (const tier of division.tiers) {
      const key = tierGroup(tier.name);
      if (!grouped.has(key)) grouped.set(key, { division, tiers: [] });
      grouped.get(key).tiers.push(tier);
    }
  }
  const keys = [...grouped.keys()].sort((a, b) => (Number(a) || 99) - (Number(b) || 99));
  const panels = keys.map((key) => {
    const group = grouped.get(key);
    const tiers = group.tiers.map((tier) => renderTier(group.division, tier, query)).join("");
    const anyVisible = !query || tiers.includes('data-visible="yes"');
    return { key, anyVisible, division: group.division, tiers };
  });
  if (query) {
    const hits = panels.filter((panel) => panel.anyVisible);
    if (hits.length && !hits.some((panel) => panel.key === activeGroup)) activeGroup = hits[0].key;
  }
  if (!panels.some((panel) => panel.key === activeGroup) && panels[0]) activeGroup = panels[0].key;

  tabsEl.innerHTML = panels.map((panel) => {
    const selected = panel.key === activeGroup;
    return `<button type="button" role="tab" id="tab-${panel.key}" aria-selected="${selected ? "true" : "false"}" aria-controls="panel-${panel.key}" tabindex="${selected ? "0" : "-1"}">${groupLabel(panel.key)}</button>`;
  }).join("");

  boardEl.innerHTML = panels.map((panel) => {
    const selected = panel.key === activeGroup;
    const shown = selected && panel.anyVisible;
    return `<section id="panel-${panel.key}" class="division${shown ? "" : " hidden"}" role="tabpanel" aria-labelledby="tab-${panel.key}">
      <div class="division-head">
        <h2>${escapeHtml(groupLabel(panel.key))}</h2>
        <div class="season">${escapeHtml(panel.division.season)} · ${escapeHtml(panel.division.round)}</div>
      </div>
      <div class="colors" aria-label="Colour"></div>
      <div class="board">${panel.tiers || `<p class="empty">No tiers published.</p>`}</div>
    </section>`;
  }).join("");
  applyColors();
}

async function load(refresh) {
  refreshBtn.disabled = true;
  refreshBtn.textContent = "Loading…";
  const snapshot = window.BOARD_URL || "";
  if (!board) {
    boardEl.innerHTML = snapshot
      ? `<p class="status">Loading the saved Saturday snapshot.</p>`
      : `<p class="status">Pulling U15 Boys club tiers from EMSA.</p>`;
  }
  try {
    const url = snapshot || (refresh ? "/api/board?refresh=1" : "/api/board");
    const response = await fetch(url);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "Could not load schedules");
    board = payload;
    render();
  } catch (error) {
    boardEl.innerHTML = `<p class="banner">${escapeHtml(error.message)}</p>`;
  } finally {
    refreshBtn.disabled = false;
    refreshBtn.textContent = "Refresh";
  }
}

refreshBtn.addEventListener("click", () => load(true));
filterEl.addEventListener("input", render);
tabsEl.addEventListener("click", (event) => {
  const button = event.target.closest("button[role='tab']");
  if (!button) return;
  activeGroup = button.id.slice(4);
  render();
});
boardEl.addEventListener("click", (event) => {
  const button = event.target.closest(".colors button");
  if (!button) return;
  const boardNode = button.closest(".division")?.querySelector(".board");
  if (boardNode) showColor(boardNode, Number(button.dataset.index));
});
boardEl.addEventListener("touchstart", (event) => {
  if (event.touches.length !== 1) return;
  const touch = event.touches[0];
  swipe = { x: touch.clientX, y: touch.clientY, id: touch.identifier };
}, { passive: true });
boardEl.addEventListener("touchend", (event) => {
  if (!swipe || !window.matchMedia("(max-width: 720px)").matches) {
    swipe = null;
    return;
  }
  const touch = [...event.changedTouches].find((item) => item.identifier === swipe.id);
  const start = swipe;
  swipe = null;
  if (!touch) return;
  const dx = touch.clientX - start.x;
  const dy = touch.clientY - start.y;
  if (Math.abs(dx) < 48 || Math.abs(dx) < Math.abs(dy)) return;
  const boardNode = event.target.closest(".board");
  if (!boardNode) return;
  const key = boardNode.closest(".division")?.id.replace("panel-", "") || activeGroup;
  showColor(boardNode, (colorIndex[key] || 0) + (dx < 0 ? 1 : -1));
}, { passive: true });
load(false);
