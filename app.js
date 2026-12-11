const state = {
  data: null,
  period: null,
  sortKey: "leaders",
  sortDir: -1,
  rankSortKey: "avg",
  rankSortDir: 1,
  rankScope: "week",
  rankWeek: null
};

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, ch => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#039;",
  })[ch]);
}

function fmt(value, format) {
  if (value === null || value === undefined || Number.isNaN(value)) return "–";

  if (format === "ratio2") {
    if (!Number.isFinite(Number(value))) return "∞";
    return Number(value).toFixed(2);
  }

  if (format === "ratio3") {
    if (!Number.isFinite(Number(value))) return "–";
    return Number(value).toFixed(3).replace(/^0/, "");
  }

  if (format === "time") {
    const seconds = Math.round(Number(value));
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);

    return `${hours}:${String(minutes).padStart(2, "0")}`;
  }

  return String(Math.round(Number(value)));
}

function better(cat, a, b) {
  if (
    a === null ||
    a === undefined ||
    b === null ||
    b === undefined ||
    a === b
  ) {
    return 0;
  }

  return cat.lower
    ? (a < b ? 1 : -1)
    : (a > b ? 1 : -1);
}

function heat(cat, value, values) {
  const nums = values
    .filter(v => v !== null && v !== undefined && Number.isFinite(Number(v)))
    .map(Number);

  if (
    value === null ||
    value === undefined ||
    !Number.isFinite(Number(value)) ||
    nums.length < 2
  ) {
    return "";
  }

  const min = Math.min(...nums);
  const max = Math.max(...nums);

  let rank = max === min
    ? 0.5
    : (Number(value) - min) / (max - min);

  if (cat.lower) {
    rank = 1 - rank;
  }

  const light = 97 - rank * 57;
  const sat = 18 + rank * 42;
  const text = rank > 0.64 ? "#fff" : "#172033";

  return `background:hsl(148 ${sat}% ${light}%);color:${text}`;
}

function buildSeasonView(includeCurrent = true, throughWeek = Infinity) {
  const cats = state.data.categories;

  const selectedWeeks = Object.entries(
    state.data.weeks
  )
    .filter(([weekNumber]) =>
      Number(weekNumber) <= throughWeek && (includeCurrent ||
      Number(weekNumber) < Number(state.data.current_week))
    )
    .map(([, week]) => week);

  const baseTeams = [
    ...new Map(
      Object.values(state.data.weeks)
        .flatMap(w => w.teams)
        .map(team => [
          Number(team.id),
          {
            id: Number(team.id),
            name: team.name
          }
        ])
    ).values()
  ].sort(
    (a, b) =>
      a.name.localeCompare(b.name)
  );

  const teams = baseTeams.map(baseTeam => {
    const stats = Object.fromEntries(
      cats.map(cat => [cat.key, 0])
    );

    const raw = {};
    let hasData = false;

    selectedWeeks.forEach(week => {
      const team = week.teams.find(
        item =>
          Number(item.id) ===
          Number(baseTeam.id)
      );

      if (!team) return;

      cats.forEach(cat => {
        const value =
          team.stats[cat.key];

        if (
          value !== null &&
          value !== undefined &&
          Number.isFinite(
            Number(value)
          ) &&
          !["GAA", "SV%"].includes(
            cat.key
          )
        ) {
          stats[cat.key] +=
            Number(value);

          hasData = true;
        }
      });

      Object.entries(
        team.raw || {}
      ).forEach(([key, value]) => {
        if (
          value !== null &&
          value !== undefined &&
          Number.isFinite(
            Number(value)
          )
        ) {
          raw[key] =
            (raw[key] || 0) +
            Number(value);
        }
      });
    });

    stats.GAA = raw[8]
      ? (raw[4] || 0) *
        3600 /
        raw[8]
      : null;

    stats["SV%"] =
      (raw[6] || raw[4])
        ? (raw[6] || 0) /
          (
            (raw[6] || 0) +
            (raw[4] || 0)
          )
        : null;

    if (!hasData) {
      cats.forEach(cat => {
        stats[cat.key] = null;
      });
    }

    return {
      id: baseTeam.id,
      name: baseTeam.name,
      stats,
      raw,
      ineligible_goalies: false
    };
  });

  return {
    teams,
    pairs: [],
    included_weeks:
      selectedWeeks.map(
        week => Number(week.week)
      )
  };
}

function currentView() {
  if (state.period !== "season") {
    return state.data.weeks[
      state.period
    ];
  }

  return buildSeasonView(true);
}

function rankView() {
  if (state.rankScope === "week") {
    return state.data.weeks[state.rankWeek || String(state.data.current_week)];
  }

  return buildSeasonView(
    state.rankScope !== "completed"
  );
}

function leaderCounts(teams) {
  const out = Object.fromEntries(
    teams.map(t => [t.name, 0])
  );

  state.data.categories.forEach(cat => {
    const vals = teams
      .map(t => t.stats[cat.key])
      .filter(
        v =>
          v !== null &&
          v !== undefined &&
          Number.isFinite(Number(v))
      );

    if (!vals.length) return;

    const best = cat.lower
      ? Math.min(...vals)
      : Math.max(...vals);

    teams.forEach(t => {
      if (Number(t.stats[cat.key]) === best) {
        out[t.name] += 1;
      }
    });
  });

  return out;
}

function teamRankKey(team) {
  return String(
    team.id !== null && team.id !== undefined
      ? team.id
      : team.name
  );
}

function categoryPlaces(teams) {
  const cats = state.data.categories;

  const places = Object.fromEntries(
    teams.map(team => [
      teamRankKey(team),
      {}
    ])
  );

  cats.forEach(cat => {
    const ranked = [...teams].sort((a, b) => {
      const av = a.stats[cat.key];
      const bv = b.stats[cat.key];

      const aMissing =
        av === null ||
        av === undefined ||
        Number.isNaN(Number(av));

      const bMissing =
        bv === null ||
        bv === undefined ||
        Number.isNaN(Number(bv));

      if (aMissing && bMissing) return 0;
      if (aMissing) return 1;
      if (bMissing) return -1;

      const an = Number(av);
      const bn = Number(bv);

      if (an === bn) return 0;

      return cat.lower
        ? an - bn
        : bn - an;
    });

    let place = 0;
    let lastValue;
    let hasLastValue = false;

    ranked.forEach((team, index) => {
      const value = team.stats[cat.key];

      const missing =
        value === null ||
        value === undefined ||
        Number.isNaN(Number(value));

      const key = teamRankKey(team);

      if (missing) {
        places[key][cat.key] = null;
        return;
      }

      const number = Number(value);

      if (
        !hasLastValue ||
        number !== lastValue
      ) {
        place = index + 1;
      }

      lastValue = number;
      hasLastValue = true;
      places[key][cat.key] = place;
    });
  });

  teams.forEach(team => {
    const key = teamRankKey(team);

    const nums = cats
      .map(cat => places[key][cat.key])
      .filter(
        value =>
          value !== null &&
          value !== undefined
      );

    places[key].avg = nums.length
      ? nums.reduce(
          (sum, value) => sum + value,
          0
        ) / nums.length
      : null;
  });

  return places;
}

function placeHeat(place, teamCount) {
  if (
    place === null ||
    place === undefined ||
    !Number.isFinite(Number(place))
  ) {
    return "";
  }

  const maxPlace = Math.max(
    Number(teamCount),
    2
  );

  const strength = Math.max(
    0,
    Math.min(
      1,
      1 -
        (Number(place) - 1) /
          (maxPlace - 1)
    )
  );

  const light = 97 - strength * 57;
  const sat = 18 + strength * 42;
  const text =
    strength > 0.64
      ? "#fff"
      : "#172033";

  return (
    `background:hsl(148 ${sat}% ${light}%);` +
    `color:${text}`
  );
}

function weekTabLabel(week) {
  return Number(week) === Number(state.data.current_week)
    ? `${week} неделя`
    : String(week);
}

function renderRankTabs() {
  const el =
    document.getElementById(
      "rank-tabs"
    );

  const buttons = [
    {
      key: "season",
      label: "Сезон ESPN"
    },
    {
      key: "completed",
      label: "Только завершённые"
    },
    ...Object.keys(state.data.weeks)
      .sort((a, b) => Number(a) - Number(b))
      .map(w => ({
        key: `week:${w}`,
        label: weekTabLabel(w)
      }))
  ];

  el.innerHTML = buttons
    .map(
      item =>
        `<button data-rank-scope="${item.key}" ` +
        `class="${(state.rankScope === "week" ? `week:${state.rankWeek || state.data.current_week}` : state.rankScope) === item.key ? "active" : ""}">` +
        `${item.label}</button>`
    )
    .join("");

  el
    .querySelectorAll("button")
    .forEach(button => {
      button.addEventListener(
        "click",
        () => {
          const scope = button.dataset.rankScope;
          if (scope.startsWith("week:")) {
            state.rankScope = "week";
            state.rankWeek = scope.slice(5);
          } else {
            state.rankScope = scope;
          }
          state.rankSortKey = "avg";
          state.rankSortDir = 1;
          renderRanks();
        }
      );
    });
}

function renderRanks() {
  renderRankTabs();

  const view = rankView();
  const cats = state.data.categories;
  const places = categoryPlaces(view.teams);

  const rows = [...view.teams].sort((a, b) => {
    const aKey = teamRankKey(a);
    const bKey = teamRankKey(b);

    let av;
    let bv;

    if (state.rankSortKey === "name") {
      [av, bv] = [a.name, b.name];
    } else if (state.rankSortKey === "avg") {
      [av, bv] = [
        places[aKey].avg,
        places[bKey].avg
      ];
    } else {
      [av, bv] = [
        places[aKey][state.rankSortKey],
        places[bKey][state.rankSortKey]
      ];
    }

    if (av === null || av === undefined) return 1;
    if (bv === null || bv === undefined) return -1;

    const result =
      typeof av === "string"
        ? av.localeCompare(bv)
        : Number(av) - Number(bv);

    if (result !== 0) {
      return result * state.rankSortDir;
    }

    return a.name.localeCompare(b.name);
  });

  const table =
    document.getElementById("ranks-table");

  table.innerHTML =
    `<thead><tr>` +
    `<th data-rank-key="name">Команда</th>` +
    cats
      .map(
        cat =>
          `<th data-rank-key="${cat.key}">` +
          `${cat.label}${cat.lower ? " ↓" : ""}` +
          `</th>`
      )
      .join("") +
    `<th data-rank-key="avg">Среднее</th>` +
    `</tr></thead><tbody>` +
    rows
      .map(team => {
        const key = teamRankKey(team);

        const warning = team.ineligible_goalies
          ? `<span class="goalie-warning" ` +
            `title="Не выполнен недельный минимум выходов вратарей"> ⚠</span>`
          : "";

        return (
          `<tr>` +
          `<td>` +
          `<span class="team-name">${esc(team.name)}</span>` +
          `${warning}` +
          `</td>` +
          cats
            .map(cat => {
              const place =
                places[key][cat.key];

              return (
                `<td style="${placeHeat(place, view.teams.length)}">` +
                `${place ?? "–"}` +
                `</td>`
              );
            })
            .join("") +
          `<td class="rank-average" style="${placeHeat(places[key].avg, view.teams.length)}">` +
          `${places[key].avg === null
            ? "–"
            : places[key].avg.toFixed(1)}` +
          `</td>` +
          `</tr>`
        );
      })
      .join("") +
    `</tbody>`;

  table
    .querySelectorAll("th")
    .forEach(th => {
      th.addEventListener("click", () => {
        const key =
          th.dataset.rankKey;

        if (
          state.rankSortKey === key
        ) {
          state.rankSortDir *= -1;
        } else {
          state.rankSortKey = key;
          state.rankSortDir =
            key === "name"
              ? 1
              : 1;
        }

        renderRanks();
      });
    });

  const weeksText = view.included_weeks?.join(", ") || "—";
  const isWeek = state.rankScope === "week";
  const rankWeek = state.rankWeek || String(state.data.current_week);
  const periodNote = isWeek
    ? `Неделя ${rankWeek}: ${Number(rankWeek) === state.data.current_week
        ? "текущий срез матчапа"
        : "итоги завершённой недели"}.`
    : state.rankScope === "completed"
      ? `Только завершённые недели: ${weeksText}. Текущий матчап не учитывается.`
      : `Сезон ESPN: недели ${weeksText}, включая текущий матчап.`;

  document.getElementById("ranks-note").textContent =
    periodNote + " 1 — лучшее место, GAA ранжируется наоборот. " +
    "Среднее рассчитывается по доступным категориям; пропуски не учитываются.";
}

function renderTabs() {
  const el = document.getElementById("week-tabs");

  const weeks = Object.keys(state.data.weeks)
    .sort((a, b) => Number(a) - Number(b));

  const buttons = [
    {
      key: "season",
      label: "Сезон"
    },
    ...weeks.map(w => ({
      key: w,
      label: weekTabLabel(w)
    }))
  ];

  el.innerHTML = buttons
    .map(
      x =>
        `<button data-period="${x.key}" ` +
        `class="${state.period === x.key ? "active" : ""}">` +
        `${x.label}</button>`
    )
    .join("");

  el.querySelectorAll("button").forEach(button => {
    button.addEventListener("click", () => {
      state.period = button.dataset.period;
      state.rankScope = state.period === "season" ? "season" : "week";
      if (state.period !== "season") state.rankWeek = state.period;
      state.rankSortKey = "avg";
      state.rankSortDir = 1;
      renderAll();
    });
  });
}

function renderTable() {
  const view = currentView();
  const cats = state.data.categories;
  const leaders = leaderCounts(view.teams);

  const rows = [...view.teams].sort((a, b) => {
    let av;
    let bv;

    if (state.sortKey === "name") {
      [av, bv] = [a.name, b.name];
    } else if (state.sortKey === "leaders") {
      [av, bv] = [
        leaders[a.name],
        leaders[b.name]
      ];
    } else {
      [av, bv] = [
        a.stats[state.sortKey],
        b.stats[state.sortKey]
      ];
    }

    if (av === null || av === undefined) return 1;
    if (bv === null || bv === undefined) return -1;

    if (typeof av === "string") {
      return av.localeCompare(bv) * state.sortDir;
    }

    return (
      (Number(av) - Number(bv)) *
      state.sortDir
    );
  });

  const table = document.getElementById("league-table");

  table.innerHTML =
    `<thead><tr>` +
    `<th data-key="name">Команда</th>` +
    cats
      .map(
        c =>
          `<th data-key="${c.key}">` +
          `${c.label}${c.lower ? " ↓" : ""}` +
          `</th>`
      )
      .join("") +
    `<th data-key="leaders">Лучший</th>` +
    `</tr></thead><tbody>` +
    rows
      .map(team => {
        const warning = team.ineligible_goalies
          ? `<span class="goalie-warning" ` +
            `title="Не выполнен недельный минимум выходов вратарей"> ⚠</span>`
          : "";

        return (
          `<tr>` +
          `<td>` +
          `<span class="team-name">${esc(team.name)}</span>` +
          `${warning}` +
          `</td>` +
          cats
            .map(cat => {
              const values = view.teams.map(
                t => t.stats[cat.key]
              );

              const value = team.stats[cat.key];

              return (
                `<td style="${heat(cat, value, values)}">` +
                `${fmt(value, cat.format)}` +
                `</td>`
              );
            })
            .join("") +
          `<td class="leader-count">${leaders[team.name]}</td>` +
          `</tr>`
        );
      })
      .join("") +
    `</tbody>`;

  table.querySelectorAll("th").forEach(th => {
    th.addEventListener("click", () => {
      const key = th.dataset.key;

      if (state.sortKey === key) {
        state.sortDir *= -1;
      } else {
        state.sortKey = key;
        state.sortDir = key === "name" ? 1 : -1;
      }

      renderTable();
    });
  });

  const hasValues = view.teams.some(
    t =>
      t.stats.G !== null &&
      t.stats.G !== undefined
  );

  document.getElementById("week-note").textContent =
    state.period === "season"
      ? "Сумма всех доступных недель; GAA и SV% пересчитаны по общим GA, SV и минутам."
      : hasValues
        ? "Текущий срез или окончательный результат матчапа."
        : "ESPN ещё не насчитал статистику этой недели.";
}

function teamOptions() {
  const view = currentView();

  const teams = [...view.teams]
    .sort((a, b) => a.name.localeCompare(b.name));

  const a = document.getElementById("team-a");
  const b = document.getElementById("team-b");

  const oldA = a.value;
  const oldB = b.value;

  const html = teams
    .map(
      team =>
        `<option value="${team.id}">` +
        `${esc(team.name)}` +
        `</option>`
    )
    .join("");

  a.innerHTML = html;
  b.innerHTML = html;

  const ids = teams.map(team => String(team.id));

  const mighty = teams.find(
    team => /mighty ducks/i.test(team.name)
  );

  if (ids.includes(oldA)) {
    a.value = oldA;
  } else if (mighty) {
    a.value = String(mighty.id);
  } else if (teams.length) {
    a.value = String(teams[0].id);
  }

  if (
    ids.includes(oldB) &&
    oldB !== a.value
  ) {
    b.value = oldB;
  } else {
    const other = teams.find(
      team => String(team.id) !== a.value
    );

    if (other) {
      b.value = String(other.id);
    }
  }
}

function renderCompare() {
  const view = currentView();

  const aId = Number(
    document.getElementById("team-a").value
  );

  const bId = Number(
    document.getElementById("team-b").value
  );

  const a = view.teams.find(
    t => Number(t.id) === aId
  );

  const b = view.teams.find(
    t => Number(t.id) === bId
  );

  if (!a || !b) {
    document.getElementById("compare").innerHTML =
      `<div class="error">` +
      `Не удалось найти выбранную команду.` +
      `</div>`;

    return;
  }

  let winsA = 0;
  let winsB = 0;
  let ties = 0;

  const rows = state.data.categories
    .map(cat => {
      const result = better(
        cat,
        a.stats[cat.key],
        b.stats[cat.key]
      );

      if (result > 0) {
        winsA++;
      } else if (result < 0) {
        winsB++;
      } else {
        ties++;
      }

      const rawA = Number(a.stats[cat.key]);
      const rawB = Number(b.stats[cat.key]);

      const av = Number.isFinite(rawA) ? rawA : 0;
      const bv = Number.isFinite(rawB) ? rawB : 0;

      const max = Math.max(
        Math.abs(av),
        Math.abs(bv),
        1
      );

      return (
        `<div class="compare-row">` +

        `<div class="value ${result > 0 ? "win" : ""}">` +
        `${fmt(a.stats[cat.key], cat.format)}` +
        `</div>` +

        `<div class="bar">` +
        `<div class="fill ${result > 0 ? "win" : ""}" ` +
        `style="width:${Math.abs(av) / max * 100}%">` +
        `</div>` +
        `</div>` +

        `<div class="cat">` +
        `${cat.label}${cat.lower ? " ↓" : ""}` +
        `</div>` +

        `<div class="bar right">` +
        `<div class="fill ${result < 0 ? "win" : ""}" ` +
        `style="width:${Math.abs(bv) / max * 100}%">` +
        `</div>` +
        `</div>` +

        `<div class="value right ${result < 0 ? "win" : ""}">` +
        `${fmt(b.stats[cat.key], cat.format)}` +
        `</div>` +

        `</div>`
      );
    })
    .join("");

  document.getElementById("compare").innerHTML =
    `<div class="scoreline">` +

    `<div class="side">` +
    `<strong>${esc(a.name)}</strong>` +
    `<b>${winsA}</b>` +
    `</div>` +

    `<span>${ties ? `${ties} нич.` : "—"}</span>` +

    `<div class="side">` +
    `<strong>${esc(b.name)}</strong>` +
    `<b>${winsB}</b>` +
    `</div>` +

    `</div>` +

    rows;
}

function setOpponent() {
  if (state.period === "season") {
    state.period = String(
      state.data.current_week
    );

    state.rankScope = "week";
    state.rankWeek = state.period;
    state.rankSortKey = "avg";
    state.rankSortDir = 1;
    renderTabs();
    renderTable();
    renderRanks();
    teamOptions();
  }

  const view = currentView();

  const aId = Number(
    document.getElementById("team-a").value
  );

  const aTeam = view.teams.find(
    team => Number(team.id) === aId
  );

  if (!aTeam) {
    renderCompare();
    return;
  }

  const pair = (view.pairs || []).find(
    pair => pair.includes(aTeam.name)
  );

  if (pair) {
    const opponentName = pair.find(
      name => name !== aTeam.name
    );

    const opponent = view.teams.find(
      team => team.name === opponentName
    );

    if (opponent) {
      document.getElementById("team-b").value =
        String(opponent.id);
    }
  }

  renderCompare();
}

function renderAll(refreshOptions = true) {
  renderTabs();
  renderTable();
  renderRanks();

  if (refreshOptions) {
    teamOptions();
  }

  renderCompare();
}


const trend = {
  mode: "h2h",
  selected: new Set(),
  includeCurrent: false,
  teams: [],
  weeks: [],
  series: {}
};
const trendColors = ["#2563eb","#dc2626","#059669","#9333ea","#c2410c","#0891b2","#a21caf","#475569","#ff7900","#0f766e","#db2777","#4f46e5","#65a30d","#0369a1","#9f1239","#7c3aed"];

function rankAverages(places) {
  const values = Object.values(places).map(p=>p.avg).filter(v=>v!==null);
  return Object.fromEntries(Object.entries(places).map(([id,p])=>[
    id, p.avg===null ? null : 1+values.filter(v=>v<p.avg).length
  ]));
}


// 2026/27 DCC division membership, verified against the ESPN standings.
const dccDivisions = [["6","12","15","3","17","11","1","9"],["19","18","14","2","13","16","4","8"]];

function h2hStandingsRanks(snapshot) {
  const valid=Object.entries(snapshot).filter(([,r])=>r.pct!==null);
  const known=new Set(dccDivisions.flat());
  const divisionComplete=valid.length===known.size && valid.every(([id])=>known.has(id));
  // ESPN lists division winners before the remaining teams. In a division
  // lead tie, the historical ESPN tie-break is not present in the snapshot.
  // Return null rather than assign an unverified division winner.
  if(!divisionComplete)return null;
  const leaders=[];
  for(const division of dccDivisions){
    const sorted=division.slice().sort((a,b)=>snapshot[b].pct-snapshot[a].pct);
    if(snapshot[sorted[0]].pct===snapshot[sorted[1]].pct)return null;
    leaders.push(sorted[0]);
  }
  const leadersSet=new Set(leaders);
  const groupRank=(id,group,offset)=>offset+1+group.filter(other=>snapshot[other].pct>snapshot[id].pct).length;
  const others=valid.map(([id])=>id).filter(id=>!leadersSet.has(id));
  return Object.fromEntries(valid.map(([id])=>[id,leadersSet.has(id)?groupRank(id,leaders,0):groupRank(id,others,leaders.length)]));
}

function buildH2hHistory(weeks, teams) {
  const records = Object.fromEntries(teams.map(t=>[t.id,{wins:0,losses:0,ties:0}]));
  const history = {};
  for(const w of weeks) {
    const week=state.data.weeks[w];
    const byName=new Map(week.teams.map(t=>[t.name,t]));
    const pairs=week.pairs||[];
    // Only calculate a week when all teams have a matchup and usable stats.
    const ready=pairs.length*2===teams.length && new Set(pairs.flat()).size===teams.length &&
      pairs.every(pair=>pair.length===2 && pair.every(name=>{
        const team=byName.get(name);
        return team && Object.values(team.stats).some(v=>v!==null&&v!==undefined);
      }));
    if(!ready){history[w]=null;continue;}
    for(const [a,b] of pairs) {
      const x=byName.get(a),y=byName.get(b);
      for(const cat of state.data.categories){
        let diff=0;
        const av=x.stats[cat.key],bv=y.stats[cat.key];
        // ESPN minimum applies to ratio categories only, not W/SV/SO.
        if(["GAA","SV%"].includes(cat.key)&&(x.ineligible_goalies||y.ineligible_goalies)){
          diff=Number(!x.ineligible_goalies)-Number(!y.ineligible_goalies);
        }else if(av!=null&&bv!=null){
          diff=Math.sign(Number(av)-Number(bv))*(cat.lower?-1:1);
        }else if(av!=null||bv!=null){
          diff=av!=null?1:-1;
        }
        records[x.id][diff>0?"wins":diff<0?"losses":"ties"]++;
        records[y.id][diff<0?"wins":diff>0?"losses":"ties"]++;
      }
    }
    const snapshot=Object.fromEntries(Object.entries(records).map(([id,r])=>{
      const total=r.wins+r.losses+r.ties;
      return [id,{...r,pct:total?(r.wins+r.ties/2)/total:null}];
    }));
    const ranks=h2hStandingsRanks(snapshot);
    Object.entries(snapshot).forEach(([id,r])=>{r.rank=ranks?.[id]??null;});
    history[w]=snapshot;
  }
  return history;
}

function buildTrendData() {
  trend.weeks = Object.keys(state.data.weeks).sort((a,b)=>Number(a)-Number(b));
  const allTeams = new Map();
  trend.weeks.forEach(w=>state.data.weeks[w].teams.forEach(t=>allTeams.set(String(t.id),t.name)));
  trend.teams = [...allTeams.entries()].sort((a,b)=>Number(a[0])-Number(b[0])).map(([id,name],i)=>({id,name,color:id==="12"?"#ff7900":trendColors[i%trendColors.length]}));
  trend.series = Object.fromEntries(trend.teams.map(t=>[t.id,[]]));
  const h2hHistory=buildH2hHistory(trend.weeks,trend.teams);
  for (const w of trend.weeks) {
    const weekly = categoryPlaces(state.data.weeks[w].teams);
    const weeklyRanks = rankAverages(weekly);
    const cumulative = categoryPlaces(buildSeasonView(true,Number(w)).teams);
    const cumulativeRanks = rankAverages(cumulative);
    for(const t of trend.teams) {
      const avg=weekly[t.id]?.avg ?? null;
      trend.series[t.id].push({
        week:w,
        h2h:h2hHistory[w]?.[t.id]?.rank ?? null,
        h2hRecord:h2hHistory[w]?.[t.id] ?? null,
        "weekly-average":avg,
        "weekly-rank":weeklyRanks[t.id] ?? null,
        cumulative:avg===null ? null : cumulativeRanks[t.id] ?? null
      });
    }
  }
}

function trendFormat(v) {
  return v===null || v===undefined ? "–" : trend.mode==="weekly-average" ? v.toFixed(2).replace(".",",") : String(v);
}

function renderTrend() {
  const weeks=trend.weeks.filter(w=>trend.includeCurrent || Number(w)<Number(state.data.current_week));
  const lastWeek=weeks[weeks.length-1];
  const teams=trend.teams.filter(t=>trend.selected.has(t.id));
  const labels={
    h2h:"Турнирная динамика H2H: лидеры дивизионов занимают первые два места, остальные — по накопленному PCT (победы + половина ничьих). При равном PCT — одинаковое место, при ничьей за лидерство дивизиона точка пропускается: исторические тай-брейки ESPN недоступны. Текущая неделя при включении — предварительная проекция.",
    cumulative:"Накопленное место среди команд по среднему месту в 16 категориях. Не турнирная таблица H2H ESPN.",
    "weekly-rank":"Место среди 16 команд по среднему месту в категориях за каждую отдельную неделю.",
    "weekly-average":"Среднее арифметическое мест по доступным категориям за каждую отдельную неделю."
  };
  document.getElementById("trend-note").textContent=labels[trend.mode]+" Чем выше линия, тем лучше.";
  document.querySelectorAll("[data-trend-mode]").forEach(b=>b.classList.toggle("active",b.dataset.trendMode===trend.mode));
  const list=document.getElementById("trend-teams");
  list.innerHTML=[...trend.teams].sort((a,b)=>a.name.localeCompare(b.name)).map(t=>{
    const checked=trend.selected.has(t.id);
    const v=trend.series[t.id].find(p=>p.week===lastWeek)?.[trend.mode]??null;
    return '<label class="trend-team '+(checked?'is-selected':'')+'"><input type="checkbox" data-trend-team="'+t.id+'" '+(checked?'checked':'')+'><span class="trend-swatch" style="background:'+t.color+'"></span><span class="trend-name" title="'+esc(t.name)+'">'+esc(t.name)+'</span><span class="trend-last">'+trendFormat(v)+'</span></label>';
  }).join("");
  list.querySelectorAll("input").forEach(input=>input.addEventListener("change",()=>{
    if(input.checked) trend.selected.add(input.dataset.trendTeam);else trend.selected.delete(input.dataset.trendTeam);
    renderTrend();
    list.querySelector('[data-trend-team="'+input.dataset.trendTeam+'"]')?.focus();
  }));
  const detail=document.getElementById("trend-detail");
  detail.textContent=teams.length+" из "+trend.teams.length+" команд · "+weeks.length+" нед.";
  const host=document.getElementById("trend-chart");
  if(!teams.length||!weeks.length){host.innerHTML='<div class="trend-empty">Выберите команды и доступные недели для отображения графика.</div>';return;}
  const W=1120,H=440,L=48,R=25,T=23,B=47, N=Math.max(2,trend.teams.length);
  const x=i=>L+(W-L-R)*(weeks.length===1?.5:i/(weeks.length-1));
  const y=v=>T+(H-T-B)*(v-1)/(N-1);
  let svg='<svg viewBox="0 0 '+W+' '+H+'" role="group" aria-label="Динамика мест команд по неделям">';
  const grid=[1,4,7,10,13,N].filter((v,i,a)=>v<=N&&a.indexOf(v)===i);
  grid.forEach(v=>{svg+='<line x1="'+L+'" x2="'+(W-R)+'" y1="'+y(v)+'" y2="'+y(v)+'" stroke="#e4e7ec"/><text x="'+(L-12)+'" y="'+(y(v)+4)+'" text-anchor="end" fill="#667085" font-size="12">'+v+'</text>';});
  weeks.forEach((w,i)=>{
    const xx=x(i),current=Number(w)===Number(state.data.current_week);
    svg+='<line x1="'+xx+'" x2="'+xx+'" y1="'+T+'" y2="'+(H-B)+'" stroke="'+(current?'#aab5c5':'#f0f2f5')+'" '+(current?'stroke-dasharray="4 4"':'')+'/><text x="'+xx+'" y="'+(H-B+23)+'" text-anchor="middle" fill="'+(current?'#111b2e':'#667085')+'" font-size="12" font-weight="'+(current?'700':'400')+'">'+w+(current?'*':'')+'</text>';
  });
  svg+='<text x="'+((L+W-R)/2)+'" y="'+(H-5)+'" text-anchor="middle" fill="#667085" font-size="12">Неделя</text>';
  // Draw the selected series with stable colors; draw Mighty Ducks last.
  const ordered=[...teams].sort((a,b)=>Number(a.id==="12")-Number(b.id==="12"));
  ordered.forEach(t=>{
    const vals=weeks.map(w=>trend.series[t.id].find(p=>p.week===w)?.[trend.mode]??null);
    const thick=teams.length<=3||t.id==="12"?3:1.9;
    for(let i=1;i<vals.length;i++){
      if(vals[i]===null||vals[i-1]===null)continue;
      const pending=Number(weeks[i])===Number(state.data.current_week);
      svg+='<line x1="'+x(i-1)+'" y1="'+y(vals[i-1])+'" x2="'+x(i)+'" y2="'+y(vals[i])+'" stroke="'+t.color+'" stroke-width="'+thick+'" stroke-linecap="round" '+(pending?'stroke-dasharray="7 5"':'')+'/>';
    }
    vals.forEach((v,i)=>{
      if(v===null)return;
      const pending=Number(weeks[i])===Number(state.data.current_week);
      const rec=trend.series[t.id].find(p=>p.week===weeks[i])?.h2hRecord;
      const recordText=trend.mode==='h2h'&&rec?' · '+rec.wins+'–'+rec.losses+'–'+rec.ties+' · PCT '+rec.pct.toFixed(3):'';
      const caption=t.name+' · неделя '+weeks[i]+': '+trendFormat(v)+recordText+(pending?' (предварительно)':'');
      svg+='<circle class="trend-point" tabindex="0" role="button" aria-label="'+esc(caption)+'" data-caption="'+esc(caption)+'" cx="'+x(i)+'" cy="'+y(v)+'" r="'+(teams.length<=3?4.8:3.3)+'" fill="'+(pending?'white':t.color)+'" stroke="'+t.color+'" stroke-width="1.8"><title>'+esc(caption)+'</title></circle>';
    });
  });
  host.innerHTML=svg+'</svg>';
  host.querySelectorAll(".trend-point").forEach(p=>{
    const show=()=>{detail.textContent=p.dataset.caption;};
    p.addEventListener("mouseenter",show);p.addEventListener("focus",show);p.addEventListener("click",show);
    p.addEventListener("keydown",e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();show();}});
  });
}

function initTrend() {
  buildTrendData();
  const ducks=trend.teams.find(t=>t.id==="12")||trend.teams[0];
  if(ducks)trend.selected.add(ducks.id);
  document.getElementById("trend-all").addEventListener("click",()=>{trend.selected=new Set(trend.teams.map(t=>t.id));renderTrend();});
  document.getElementById("trend-none").addEventListener("click",()=>{trend.selected.clear();renderTrend();});
  document.getElementById("trend-ducks").addEventListener("click",()=>{trend.selected=new Set(ducks?[ducks.id]:[]);renderTrend();});
  document.getElementById("trend-current").addEventListener("change",e=>{trend.includeCurrent=e.target.checked;renderTrend();});
  document.querySelectorAll("[data-trend-mode]").forEach(b=>b.addEventListener("click",()=>{trend.mode=b.dataset.trendMode;renderTrend();}));
  renderTrend();
}

async function init() {
  try {
    const response = await fetch(
      `data.json?v=${Date.now()}`,
      {
        cache: "no-store"
      }
    );

    if (!response.ok) {
      throw new Error(
        `HTTP ${response.status}`
      );
    }

    state.data = await response.json();

    state.period = String(
      state.data.current_week
    );
    state.rankWeek = state.period;

    document.title =
      `${state.data.league} — категорийная таблица`;

    document.getElementById("updated").textContent =
      state.data.updated
        ? `Обновлено ${state.data.updated}`
        : "Данные будут доступны после первой синхронизации ESPN";

    document
      .getElementById("team-a")
      .addEventListener(
        "change",
        renderCompare
      );

    document
      .getElementById("team-b")
      .addEventListener(
        "change",
        renderCompare
      );

    document
      .getElementById("current-opponent")
      .addEventListener(
        "click",
        setOpponent
      );

    renderAll();
    initTrend();

  } catch (error) {
    document.querySelector("main").innerHTML =
      `<div class="error">` +
      `<strong>Не удалось загрузить данные.</strong>` +
      `<br>${esc(error.message)}` +
      `</div>`;
  }
}

init();
