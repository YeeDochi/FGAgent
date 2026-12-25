// What is done between games: the account, mock battles and settings. Runs start from the button over the game
// (harness/overlay.py). Everything the screens show and do goes through the JSON API of harness/app.py.
//
// The Android app shows the same pages. There, LaplaceApi.kt answers the calls, and `state.phone` has what only a phone
// needs: permissions, and the switch for the button over the game. After a change: python -m harness.port_ui

// -- helpers ------------------------------------------------------------------------------------
const $ = (id) => document.getElementById(id);
const screen = $("screen"), sheet = $("sheet"), toast = $("toast");

const key = new URLSearchParams(location.search).get("key") ?? "";

// In the Android app
const phone = window.Laplace, calls = new Map();
let lastCall = 0;
const askPhone = (path, body) => new Promise((done) => {
  calls.set(++lastCall, done);
  phone.call(lastCall, path, body === undefined ? null : JSON.stringify(body));
});
window.laplaceAnswers = (id, answer) => { calls.get(id)?.(answer); calls.delete(id); };

async function api(path, body) {
  let answer;
  if (phone) answer = await askPhone(path, body);
  else try {
    const response = await fetch(`api/${path}`, {
      method: body === undefined ? "GET" : "POST",
      headers: { "X-Key": key, ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    answer = await response.json();
  } catch {
    throw new Error("PC의 라플라스에 연결하지 못했습니다. 프로그램이 켜져 있는지 확인하세요");
  }
  if (answer.error && !("decision" in answer)) throw new Error(answer.error);
  return answer;
}

/** h("p", { class: "x", onclick: f }, "text", child, null). Text is never read as HTML. */
function h(tag, props = {}, ...children) {
  const svg = tag === "svg" || tag === "path";
  const el = svg ? document.createElementNS("http://www.w3.org/2000/svg", tag) : document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value == null || value === false) continue;
    if (name.startsWith("on")) el.addEventListener(name.slice(2), value);
    else if (name in el && !svg && !["list", "style"].includes(name)) el[name === "class" ? "className" : name] = value;
    else el.setAttribute(name, value === true ? "" : value);
  }
  el.append(...children.flat(9).filter((c) => c != null && c !== false).map((c) => (c instanceof Node ? c : String(c))));
  return el;
}

let toastTimer;
function say(text) {
  toast.textContent = text;
  toast.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("show"), 3200);
}

/** Runs what a tap asks for, and says why if it did not work. */
const attempt = (action) => async (...args) => {
  try { return await action(...args); } catch (error) { say(error.message); }
};

const top_ = (title, text) => h("header", { class: "top" }, h("h1", {}, title), text && h("p", {}, text));
const fill = (view, ...parts) => view.replaceChildren(...parts.filter(Boolean));
const group = (title, ...rows) => h("section", { class: "group" }, title && h("h2", {}, title), ...rows);
const what = (label, summary) => h("span", { class: "what" }, label, summary && h("small", {}, summary));

function stepper({ value, min = 0, max = 999, step = 1, label, onchange }) {
  let now = value;
  const whole = Number.isInteger(step), tidy = (n) => (whole ? Math.round(n) : Math.round(n * 100) / 100);
  const input = h("input", { type: "number", inputMode: whole ? "numeric" : "decimal", enterKeyHint: "done", min, max, value,
    step: whole ? 1 : "any", "aria-label": label });
  const less = h("button", { type: "button", "aria-label": `${label} 줄이기`, onclick: () => set(now - step) }, "−");
  const more = h("button", { type: "button", "aria-label": `${label} 늘리기`, onclick: () => set(now + step) }, "+");
  const show = () => { input.value = now; less.disabled = now <= min; more.disabled = now >= max; };
  async function set(next) {
    const before = now;
    now = Math.min(max, Math.max(min, Number.isFinite(next) ? tidy(next) : before));
    show();
    if (now !== before && (await onchange(now)) === false) { now = before; show(); }
  }
  input.addEventListener("change", () => set(input.value === "" ? NaN : Number(input.value)));
  show();
  return Object.assign(h("span", { class: "stepper" }, less, input, more), { set });
}

const APPLE = { bronze: "#b5723f", silver: "#aebac2", gold: "#e3b024", cobalt: "#3f7fd0" };
const appleIcon = (kind) => APPLE[kind] && h("svg", { viewBox: "0 0 24 24", class: "apple", "aria-hidden": "true" },
  h("path", { fill: APPLE[kind], d: "M12 8c-3-2.4-8-1.4-8 4.6C4 17.6 7.4 22 9.8 22c1 0 1.4-.6 2.2-.6s1.200.6 2.200.6C16.600 22 20 17.600 20 12.600 20 6.600 15 5.600 12 8z" }),
  h("path", { fill: "none", stroke: APPLE[kind], "stroke-width": 2, "stroke-linecap": "round", d: "M12 7c0-2.200.8-4 3-5" }));

/** One of several, or some of them. `picked` is a value or a list. */
function chips({ options, picked, many, label, scroll, onpick }) {
  let now = picked;
  const isOn = (v) => (many ? now.includes(v) : now === v);
  const attr = many ? "aria-pressed" : "aria-checked";
  const buttons = options.map((o) => h("button", {
    type: "button", class: "chip", role: many ? null : "radio", [attr]: String(isOn(o.value)),
    onclick: async () => {
      const before = now;
      if (many) now = isOn(o.value) ? now.filter((v) => v !== o.value) : [...now, o.value];
      else if (now === o.value) return;
      else now = o.value;
      show();
      if ((await onpick(now)) === false) { now = before; show(); }
    },
  }, o.icon, o.label));
  const show = () => buttons.forEach((b, i) => b.setAttribute(attr, String(isOn(options[i].value))));
  return h("div", { class: `chips${scroll ? " scroll" : ""}`, role: many ? "group" : "radiogroup", "aria-label": label }, buttons);
}

const CLASSES = {
  saber: "세이버", archer: "아처", lancer: "랜서", rider: "라이더", caster: "캐스터", assassin: "어새신", berserker: "버서커",
  shielder: "실더", ruler: "룰러", avenger: "어벤저", mooncancer: "문캔서", alterego: "얼터에고", foreigner: "포리너",
  pretender: "프리텐더", beast: "비스트",
};
const MAIN = ["saber", "archer", "lancer", "rider", "caster", "assassin", "berserker"];
const className = (c) => CLASSES[c.toLowerCase().replace(/[^a-z]/g, "")] ?? c;
const faceUrl = (file) => `api/face/${file}${key ? `?key=${encodeURIComponent(key)}` : ""}`;
const itemUrl = (name) => `api/item/${name}.png${key ? `?key=${encodeURIComponent(key)}` : ""}`;
const art = (item, band) => h("span", { class: `art m${item.rarity ?? 0}` },
  item.face || item.key ? h("img", { src: item.face ? faceUrl(item.face) : itemUrl(item.key), alt: "", loading: "lazy", decoding: "async" }) : null, h("b", {}, band));
const itemCard = (i) => h("div", { class: "card" }, art({ key: i.key, rarity: 3 }, number(i.count)), h("span", { class: "name" }, i.name || "이름 모름"));
const number = (n) => n.toLocaleString("ko-KR");
const percent = (x) => `${Math.round(x * 100)}%`;

function openSheet(title, ...content) {
  sheet.replaceChildren(...content, h("button", { type: "button", class: "close", onclick: () => sheet.close() }, "닫기"));
  title.id = "sheet-title";
  sheet.showModal();
}
sheet.addEventListener("click", (e) => { if (e.target === sheet) sheet.close(); });

const facts = (pairs) => h("dl", { class: "facts" }, pairs.filter(([, v]) => v || v === 0)
  .map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));

// -- settings that several screens change -------------------------------------------------------
async function saveSetting(name, value) {
  try {
    await api("settings", { changes: { [name]: value } });
    return true;
  } catch (error) {
    say(error.message);
    return false;
  }
}

// What players look for most: bond, QP, drops and the usual damage ones, by collection number
const WANTED = [910, 988, 1410, 330, 80, 1121, 2020, 34, 48, 1458, 2233];
let everyCe = null;

/** The chosen craft essences, and a sheet to search for more of them. */
function cePicker(item, save) {
  let now = item.chosen;
  const list = h("div", { class: "chips picks" });
  async function set(next) {
    const before = now;
    now = next;
    show();
    if (!(await save(now.map((c) => c.collection_no)))) { now = before; show(); }
  }
  const thumb = (c) => c.face && h("img", { class: "thumb", src: faceUrl(c.face), alt: "", loading: "lazy", decoding: "async" });
  function show() {
    list.replaceChildren(...now.map((c) => h("button", { type: "button", class: "chip", "aria-label": `${c.name} 빼기`,
      onclick: () => set(now.filter((o) => o !== c)) }, thumb(c), c.name, h("span", { class: "x", "aria-hidden": "true" }, "×"))),
    h("button", { type: "button", class: "chip add", onclick: attempt(search) }, "예장 추가"));
  }
  async function search() {
    everyCe ??= (await api("ces")).ces;
    if (!everyCe.length) return say("예장 그림이 없습니다. PC에서 python -m harness.face_cache 를 실행하세요");
    const title = h("h2", {}, "예장 추가"), found = h("ul", { class: "found" });
    const plain = (text) => text.toLowerCase().replace(/\s/g, "");
    const input = h("input", { type: "search", class: "search", placeholder: "이름으로 찾기", "aria-label": "예장 이름", enterKeyHint: "search",
      autocomplete: "off", oninput: () => fill() });
    function fill() {
      const text = plain(input.value);
      const hits = (text ? everyCe.filter((c) => plain(c.name).includes(text))
        : WANTED.map((n) => everyCe.find((c) => c.collection_no === n)).filter(Boolean));
      found.replaceChildren(...hits.slice(0, 40).map((c) => {
        const has = now.some((o) => o.collection_no === c.collection_no);
        return h("li", {}, h("button", { type: "button", class: "row", "aria-pressed": String(has), onclick: async () => {
          await set(has ? now.filter((o) => o.collection_no !== c.collection_no) : [...now, c]);
          fill();
        } }, thumb(c), what(c.name, `${"★".repeat(c.rarity)} No.${c.collection_no}`), h("span", { class: "tick", "aria-hidden": "true" }, has ? "✓" : "")));
      }));
      if (!hits.length) found.replaceChildren(h("li", { class: "empty" }, "그런 이름의 예장이 없습니다"));
      else if (hits.length > 40) found.append(h("li", { class: "empty" }, `${number(hits.length - 40)}종이 더 있습니다. 이름을 더 입력하세요`));
    }
    fill();
    openSheet(title, title, input, found);
  }
  show();
  return h("div", { class: "row stack" }, what(item.label, item.summary), list);
}

function confirmSheet(item, action) {
  const title = h("h2", {}, item.label);
  openSheet(title, title, h("p", {}, item.confirm), h("div", { class: "pair" },
    h("button", { type: "button", class: "small stop", onclick: attempt(action) }, item.button),
    h("button", { type: "button", class: "small quiet", onclick: () => sheet.close() }, "그만두기")));
}

function settingRow(item) {
  const save = (value) => saveSetting(item.key, value);
  if (item.kind === "switch") {
    const box = h("input", { type: "checkbox", class: "switch", role: "switch", checked: item.value,
      onchange: async () => { if (!(await save(box.checked))) box.checked = !box.checked; } });
    return h("label", { class: "row" }, what(item.label, item.summary), box);
  }
  if (item.kind === "number") {
    return h("div", { class: "row" }, what(item.label, item.summary),
      stepper({ value: item.value, min: item.min, max: item.max, label: item.label, onchange: save }));
  }
  if (item.kind === "decimal") {
    const usual = h("button", { type: "button", class: "usual", onclick: () => box.set(item.default) }, `기본값 ${item.default}${item.unit}`);
    const mark = (value) => { usual.disabled = value === item.default; };
    const box = stepper({ value: item.value, min: item.min, max: item.max, step: item.step, label: `${item.label} (${item.unit})`,
      onchange: async (value) => { const ok = await save(value); if (ok) mark(value); return ok; } });
    mark(item.value);
    return h("div", { class: "row" }, h("span", { class: "what" }, item.label, item.summary && h("small", {}, item.summary), usual), box);
  }
  if (item.kind === "action") {
    const act = async () => { if ((await api("action", { key: item.key })).done) await open(); };
    return h("div", { class: "row" }, what(item.label, item.summary), h("button", { type: "button", class: "small quiet",
      onclick: attempt(async () => (item.confirm ? confirmSheet(item, act) : act())) }, item.button));
  }
  if (item.kind === "ces") return cePicker(item, save);
  if (item.kind === "counts") {
    const now = { ...item.value };
    return h("div", { class: "row stack" }, what(item.label, item.summary),
      h("div", { class: "counts" }, ...item.options.map((o) => h("div", {}, h("span", {}, appleIcon(o.value), o.label),
        stepper({ value: now[o.value] ?? 0, min: item.min, max: item.max, label: `${item.label}: ${o.label}`,
          onchange: async (n) => { const before = now[o.value]; now[o.value] = n; const ok = await save(now); if (!ok) now[o.value] = before; return ok; } })))));
  }
  const options = item.options.map((o) => ({ ...o, icon: appleIcon(o.value) }));
  return h("div", { class: "row stack" }, what(item.label, item.summary),
    chips({ options, picked: item.value, many: item.kind === "choices", label: item.label, onpick: save }));
}

// -- 1. my account ------------------------------------------------------------------------------
/** Reads the account from the game. `reload` shows the new one. `updatable`: it was read before, so that reading what
 *  changed is enough. */
async function scanRow(summary, reload, updatable) {
  let state = await api("state");
  const SCANS = ["scan", "update"], busy = (b) => { b.disabled = true; };
  const button = (mode, look) => h("button", { type: "button", class: look, onclick: attempt(async () => {
    [go, all].forEach(busy);
    try { state = state.running ? await api("stop", {}) : await api("run", { mode }); } finally { show(); }
  }) });
  const text = h("small"), go = button(updatable ? "update" : "scan", "small"), all = button("scan", "small quiet");
  const scanning = () => state.running && SCANS.includes(state.mode);
  function show() {
    const last = state.lines.findLast((line) => line.startsWith("[스캔]"));
    text.textContent = scanning() ? last?.slice(5) ?? "게임 화면을 찾는 중" : state.running ? "지금은 게임을 진행하는 중이라 읽을 수 없습니다"
      : SCANS.includes(state.last_mode) && !/끝났습니다/.test(state.progress?.result ?? "") ? state.progress?.result ?? summary : summary;
    go.textContent = scanning() ? "멈추기" : updatable ? "바뀐 서번트 읽기" : "계정 읽기";
    go.classList.toggle("stop", scanning());
    all.textContent = "전부 다시 읽기";
    all.hidden = !updatable || scanning();
    go.disabled = all.disabled = state.running && !scanning();
  }
  show();
  return {
    row: h("div", { class: updatable ? "row stack" : "row" }, h("span", { class: "what" }, "게임에서 계정 읽기", text), h("div", { class: "pair" }, go, all)),
    every: () => (state.running ? 1500 : 5000),
    refresh: async () => {
      const before = scanning();
      state = await api("state");
      if (before && !scanning()) return reload();
      show();
    },
  };
}

/** Instead of `scanRow` on the phone: what the app still needs, its main button, and reading the account. That starts with
 *  the button over the game too, so what is chosen here only waits there. */
async function phoneRows(reload, updatable) {
  let state = await api("state");
  const act = (label, action, look = "small") => h("button", { type: "button", class: look, onclick: attempt(action) }, label);
  const steps = h("div"), dock = h("div", { class: "dock" });
  let show = () => {
    const { service, steps: list } = state.phone, left = list.filter((s) => !s.done);
    steps.replaceChildren(group(left.length ? "시작하기 전에" : null, ...(left.length ? list.map((s) => h("div", { class: "row" },
      what(s.label, s.summary), s.done ? h("span", { class: "done" }, "켜짐")
        : act(s.action, async () => {
          state = await api("step", { key: s.key });
          show();
        })))
      : [h("div", { class: "row" }, h("span", { class: "what", role: "status" }, service ? "게임 위에 ▶ 버튼을 띄웠습니다" : "시작할 준비가 끝났습니다",
        h("small", {}, service ? "게임에서 누르고 ‘스토리’나 ‘지금 전투’를 고르면 라플라스가 이어서 합니다"
          : "시작하면 화면 공유를 묻습니다. ‘앱 하나 공유’에서 Fate/Grand Order를 고르세요")))])));
    dock.replaceChildren(act(service ? "라플라스 중지" : "라플라스 시작",
      async () => { state = await api(service ? "stop" : "start", {}); show(); }, service ? "go stop" : "go"));
  };
  const text = h("small"), help = updatable ? "새로 생겼거나 레벨, 스킬, 보구가 오른 서번트만 읽습니다. 1분 이상 걸립니다"
    : "서번트, 예장, 아이템을 게임의 목록에서 읽어 옵니다. 4분 이상 걸립니다";
  const read = (scan, label, look) => act(label, async () => {
    state = await api("scan", { scan });
    show();
  }, look);
  function showScan() {
    const { reading, asked } = state.phone;
    const start = state.phone.service ? "" : "아래의 ‘라플라스 시작’을 누른 뒤, ";
    text.textContent = reading != null ? `읽는 중: ${reading || "게임 화면을 찾는 중"}`
      : asked ? `${start}게임에서 터미널을 열고 ▶를 누르세요. ‘계정 읽기’가 골라져 있습니다` : help;
  }
  const showSteps = show;
  show = () => { showSteps(); showScan(); };
  show();
  return {
    steps, dock, every: () => (state.phone.reading != null ? 1500 : 5000),
    row: h("div", { class: "row stack" }, h("span", { class: "what", role: "status" }, "게임에서 계정 읽기", text), h("div", { class: "pair" },
      ...(updatable ? [read("Changes", "바뀐 서번트 읽기"), read("Everything", "전부 다시 읽기", "small quiet")] : [read("Everything", "계정 읽기")]))),
    refresh: async () => {
      const before = state.phone.read;
      state = await api("state");
      if (state.phone.read !== before) return reload();
      show();
    },
  };
}

const UPDATE_HELP = "새로 생겼거나 레벨, 스킬, 보구가 오른 서번트만 읽습니다. 약 2분 걸립니다. 터미널 화면을 띄우고 누르세요";
const SCAN_HELP = "서번트, 예장, 아이템을 목록에서 읽어 옵니다. 약 15분 걸립니다. 터미널이나 편성 화면을 띄우고 누르세요";

const seen = { kind: "servants", cls: "all", stars: "all", sort: "level" };
const SKILL = (levels, locked = []) => levels?.map((n, i) => (locked.includes(i + 1) || !n ? "잠김" : n)).join(" / ");

function servantSheet(s) {
  const title = h("h2", {}, s.name);
  openSheet(title,
    h("div", { class: "who" }, art(s, `Lv.${s.level ?? "?"}`),
      h("div", {}, title, h("p", {}, className(s.class)), s.rarity ? h("p", { class: "stars", "aria-label": `${s.rarity}성` }, "★".repeat(s.rarity)) : null)),
    facts([
      ["레벨", s.level && (s.max_level ? `${s.level} / ${s.max_level}` : s.level)],
      ["보구", s.np_level && `${s.np_level}단계`],
      ["스킬", SKILL(s.skill_levels, s.locked_skills)],
      ["어펜드 스킬", SKILL(s.append_skills)],
      ["보유 수", s.cards > 1 && `${s.cards}기`],
      ["모의전", s.simulated ? null : "아직 쓸 수 없습니다"],
    ]));
}

function ceSheet(c) {
  const title = h("h2", {}, c.name);
  openSheet(title,
    h("div", { class: "who" }, art(c, `Lv.${c.level}`),
      h("div", {}, title, h("p", { class: "stars", "aria-label": `${c.rarity}성` }, "★".repeat(c.rarity)))),
    facts([["레벨", c.level], ["한계돌파", c.limit_breaks === 4 ? "최대 (4회)" : `${c.limit_breaks}회`], ["보유 수", `${c.copies}장`],
      ["최대 돌파한 것", c.copies > 1 && c.mlb_copies ? `${c.mlb_copies}장` : null]]));
}

const EMBERS = { embers: "종화", fous: "포우 카드", np_up: "보구 강화용 카드", ce_exp: "개념예장 EXP 카드" };
const count = (value) => (typeof value === "number" ? value : Object.values(value ?? {}).reduce((a, b) => a + count(b), 0));

async function accountScreen(view) {
  const account = await api("account");
  const scan = phone ? await phoneRows(open, account.updatable) : await scanRow(account.updatable ? UPDATE_HELP : SCAN_HELP, open, account.updatable);
  if (!account.exists) {
    fill(view, top_("내 계정"), scan.steps, group(null, h("div", { class: "empty" }, h("strong", {}, "아직 읽어 온 계정이 없습니다"),
      h("p", {}, "모의전과 덱 추천에 쓸 서번트와 예장을 게임에서 읽어 옵니다.")), scan.row), scan.dock);
    return scan;
  }
  const stacks = new Map();  // the game splits an item by the date it expires
  account.items.forEach((i, n) => {
    const id = i.key || `?${n}`, same = stacks.get(id);
    stacks.set(id, same ? { ...same, count: same.count + i.count } : { ...i, order: -n });
  });
  account.items = [...stacks.values()];
  const list = h("ul", { class: "cards" }), found = h("span"), classLine = h("div"), starLine = h("div");
  const isCe = () => seen.kind === "ces";
  const SORTS = {
    servants: { level: ["레벨순", (s) => [s.level ?? 0, s.rarity ?? 0]], np: ["보구 단계순", (s) => [s.np_level ?? 0, s.level ?? 0]],
      rarity: ["등급순", (s) => [s.rarity ?? 0, s.level ?? 0]], skill: ["스킬 합계순", (s) => [count(s.skill_levels), s.level ?? 0]] },
    ces: { rarity: ["등급순", (c) => [c.rarity, c.limit_breaks, c.level]], level: ["레벨순", (c) => [c.level, c.rarity]],
      breaks: ["돌파순", (c) => [c.limit_breaks, c.rarity]], copies: ["보유 수순", (c) => [c.copies, c.rarity]] },
    items: { order: ["게임 순서", (i) => [i.order]], count: ["많은 순", (i) => [i.count, i.order]], least: ["적은 순", (i) => [-i.count, i.order]] },
  };
  const sort = h("select", { "aria-label": "정렬", onchange: () => { seen.sort = sort.value; show(); } });

  function show() {
    const sorts = SORTS[seen.kind];
    if (!(seen.sort in sorts)) seen.sort = Object.keys(sorts)[0];
    sort.replaceChildren(...Object.entries(sorts).map(([v, [label]]) => h("option", { value: v, selected: v === seen.sort }, label)));
    const plain = seen.kind === "items";
    classLine.hidden = isCe() || plain;
    starLine.hidden = plain;
    const by = sorts[seen.sort][1];
    const items = account[seen.kind].filter((i) => plain || (seen.stars === "all" || String(i.rarity) === seen.stars)
      && (isCe() || seen.cls === "all" || i.class === seen.cls || (seen.cls === "extra" && !MAIN.includes(i.class))))
      .map((i) => [by(i), i])
      .sort(([a, x], [b, y]) => { const n = a.findIndex((v, i) => v !== b[i]); return n < 0 ? x.collection_no - y.collection_no : b[n] - a[n]; })
      .map(([, i]) => i);
    found.textContent = plain ? `${number(items.length)}종` : isCe() ? `${number(items.length)}종 ${number(items.reduce((n, c) => n + c.copies, 0))}장` : `${number(items.length)}기`;
    list.replaceChildren(...items.map((i) => h("li", {}, plain ? itemCard(i) : h("button", { type: "button", class: "card", onclick: () => (isCe() ? ceSheet(i) : servantSheet(i)) },
      art(i, isCe() ? (i.limit_breaks === 4 ? "풀돌" : `${i.limit_breaks}돌`) : `Lv.${i.level ?? "?"}`), h("span", { class: "name" }, i.name)))));
    if (!items.length) list.replaceChildren(h("li", { class: "empty", style: "grid-column: 1 / -1" }, account[seen.kind].length ? "고른 조건에 맞는 것이 없습니다" : "아직 읽어 오지 않았습니다. 계정 스캔을 하면 채워집니다"));
  }
  const pick = (name) => (v) => { seen[name] = v; show(); };
  classLine.append(chips({ label: "클래스", scroll: true, picked: seen.cls, onpick: pick("cls"),
    options: [["all", "전체"], ...MAIN.map((c) => [c, CLASSES[c]]), ["extra", "엑스트라"]].map(([value, label]) => ({ value, label })) }));
  starLine.append(chips({ label: "등급", scroll: true, picked: seen.stars, onpick: pick("stars"),
    options: [["all", "모든 등급"], ...["5", "4", "3", "2", "1"].map((n) => [n, `${n}성`])].map(([value, label]) => ({ value, label })) }));
  const have = [...Object.entries(EMBERS).map(([k, label]) => [label, account.materials[k] && `${number(count(account.materials[k]))}장`]),
    ["QP", account.resources.qp && number(account.resources.qp)]].filter(([, v]) => v);
  fill(view,
    top_("내 계정", `${new Date(account.updated * 1000).toLocaleString("ko-KR", { month: "long", day: "numeric", hour: "numeric", minute: "2-digit" })}에 읽음`),
    scan.steps,
    group(null, have.length ? h("div", { class: "row" }, h("div", { class: "what" }, facts(have))) : null, scan.row),
    h("div", { class: "filters" },
      chips({ label: "종류", scroll: true, picked: seen.kind, onpick: pick("kind"), options: [
        { value: "servants", label: `서번트 ${account.servants.length}` }, { value: "ces", label: `개념예장 ${account.ces.length}` },
        { value: "items", label: `아이템 ${account.items.length}` }] }),
      classLine, starLine, h("div", { class: "line" }, found, sort)),
    list, scan.dock);
  show();
  return scan;
}

// -- 2. mock battle -----------------------------------------------------------------------------
const plan = { quest: null, effort: "normal" };
const EFFORTS = { quick: "빠르게", normal: "보통", thorough: "꼼꼼하게" };

const partyList = (party) => h("ol", { class: "party", "aria-label": "추천 파티" }, party.map((m) => h("li", {},
  h("button", { type: "button", class: "card", onclick: () => {
    const title = h("h2", {}, m.label);
    openSheet(title, h("div", { class: "who" }, art(m, `Lv.${m.level ?? "?"}`), h("div", {}, title, h("p", {}, className(m.class_name)))),
      facts([["자리", m.position === "front" ? "선발" : "후열"], ["개념예장", m.ce ? `${m.ce.label}${m.ce.mlb ? " (풀돌)" : ""}` : "없음"],
        ["보구", `${m.np_level}단계`], ["스킬", SKILL(m.skill_levels, m.locked_skills)]]));
  } }, art(m, m.position === "front" ? "선발" : "후열"), h("span", { class: "name" }, m.label)))));

const upgradeRow = (u, effect) => h("div", { class: "row" }, h("span", { style: "width: 56px; flex: none" }, art(u, `Lv.${u.from_level}`)),
  what(u.label, [upgradeText(u), effect].join(", ")));
const STEPS = { FIGHT: "지금 싸우기", FARM_EMBER: "종화 모으기", FARM_QP: "QP 모으기", FARM_MAT: "재료 모으기" };
const RAISE = (s) => (s.action === "SKILL_UP" ? "스킬 올리기" : s.ascend ? "영기재림" : "레벨 올리기");

/** What Trismegistus would do next. It is only told, and nothing in the game is changed by it. */
const stepGroup = (s) => s && group("트리스메기스투스가 고른 다음 할 일", STEPS[s.action] ? h("div", { class: "row" }, what(STEPS[s.action]))
  : h("div", { class: "row" }, h("span", { style: "width: 56px; flex: none" }, art(s, `Lv.${s.level}`)),
    what(`${s.label} ${RAISE(s)}`, s.gain >= 0.01 ? `끝까지 키우면 시바의 예상 승률이 ${percent(s.gain)}p 오릅니다` : "시바의 예상 승률은 거의 그대로입니다")));
const NO_UPGRADES = "한 명만 키워서 달라지는 경우는 찾지 못했습니다.";
const costLine = (r) => (r.cost ? h("p", { class: "hint" }, r.max_cost ? `파티 코스트 ${r.cost}/${r.max_cost}`
  : `파티 코스트 ${r.cost}. 게임의 한도는 파티를 넣을 때 확인합니다`) : null);

/** Puts the recommended party into the game. On the phone the button over the game does it, so there it only waits here. */
function putRow({ put, result }, onput) {
  const own = result.best_party.filter((m) => !m.friend);
  const note = `지금 파티 ${put.party}에 있는 편성은 지워집니다. ${own.length > 5 ? `서포트가 함께 가서 마지막 ${own.at(-1).label} 자리는 빠집니다. ` : ""}`
    + "자리는 설정에서 바꿉니다";
  return h("div", { class: "row" }, h("span", { class: "what", role: "status" }, `게임의 파티 ${put.party}에 넣기`, h("small", {}, put.status || note)),
    h("button", { type: "button", class: "small", disabled: put.running, onclick: attempt(async () => onput(await api("mock/party", {}))) }, "넣기"));
}

/** On the phone nothing is fought: the party model says what it expects. */
function estimateView(r, quest, put) {
  const fight = r.decision === "FIGHT", rate = fight ? r.win_rate : r.current_win_rate;
  return h("div", {},
    group(null, h("div", { class: "verdict", role: "status" },
      h("strong", {}, `예상 승률 ${percent(rate)}`),
      h("p", {}, `${quest.title}: ${fight ? "이 파티로 해 볼 만합니다" : "먼저 키우는 게 좋습니다"}`),
      h("div", { class: "meter", role: "img", "aria-label": `예상 승률 ${percent(rate)}` }, h("i", { style: `width: ${percent(rate)}` })),
      h("p", { class: "hint" }, "시바가 싸워 보지 않고 어림한 값입니다. 파티끼리 비교하는 데 쓰세요"),
      costLine(r),
      r.unknown ? h("p", { class: "hint" }, `새 서번트 ${r.unknown}기는 아직 몰라서 뺐습니다`) : null),
    partyList(r.best_party), put),
    stepGroup(r.next_step),
    !fight && group("먼저 키울 서번트", r.upgrade_plan.length
      ? r.upgrade_plan.map((u) => upgradeRow(u, percent(u.projected_win_rate) === percent(rate) ? "승률은 비슷하지만 더 잘 싸웁니다"
        : `키우면 예상 승률 ${percent(u.projected_win_rate)}`))
      : h("p", { class: "row hint" }, `${NO_UPGRADES} 여러 명을 함께 키우거나 앞선 전투부터 하세요.`)));
}

/** `put`: the row that puts the party into the game */
function resultView(r, quest, put) {
  if (r.error) return group(null, h("div", { class: "verdict" }, h("strong", {}, "모의전을 끝내지 못했습니다"), h("p", {}, r.error)));
  if (r.estimate) return estimateView(r, quest, put);
  const fight = r.decision === "FIGHT", rate = fight ? r.win_rate : r.current_win_rate;
  const progress = fight ? r.avg_progress : r.current_progress;
  const wins = (share) => `${r.battles}판 중 ${Math.round(share * r.battles)}판 승리`; // a few battles are no percentage
  return h("div", {},
    group(null, h("div", { class: "verdict", role: "status" },
      h("strong", {}, fight ? "지금 도전해도 됩니다" : "먼저 키우는 게 좋습니다"),
      h("p", {}, `${quest.title}: ${wins(rate)}${fight && r.avg_turns ? `, 평균 ${r.avg_turns}턴` : ""}`),
      h("div", { class: "meter", role: "img", "aria-label": `적 HP를 평균 ${percent(progress)} 깎음` }, h("i", { style: `width: ${percent(progress)}` })),
      h("p", { class: "hint" }, `적 HP를 평균 ${percent(progress)} 깎았습니다`), costLine(r)),
    partyList(r.best_party), put),
    stepGroup(r.next_step),
    !fight && group("먼저 키울 서번트", r.upgrade_plan.length
      ? r.upgrade_plan.map((u) => upgradeRow(u, u.delta_win_rate ? `키우면 ${wins(u.projected_win_rate)}` : `적 HP를 ${percent(u.delta_progress)} 더 깎음`))
      : h("p", { class: "row hint" }, `${NO_UPGRADES} 더 꼼꼼하게 다시 해 보거나 다른 전투를 먼저 도전하세요.`)));
}

function upgradeText(u) {
  const parts = [];
  if (u.to_level !== u.from_level) parts.push(`레벨 ${u.from_level}에서 ${u.to_level}까지`);
  if (String(u.to_skill_levels) !== String(u.from_skill_levels)) parts.push(`스킬 ${u.to_skill_levels.join("/")}까지`);
  if (u.to_append2 !== u.from_append2) parts.push(`어펜드 2를 ${u.to_append2}까지`);
  if (u.grails) parts.push(`성배 ${u.grails}개 필요`);
  return parts.join(", ");
}

async function mockScreen(view) {
  const [first, { wars }] = await Promise.all([api("mock"), api("mock/battles")]);
  let state = first;
  const find = (key) => state.quests.find((q) => q.key === key) ?? wars.flatMap((w) => w.battles).find((b) => b.key === key);
  const warOf = (key) => wars.find((w) => w.battles.some((b) => b.key === key));
  plan.quest ??= state.quest || state.quests[0].key;
  const about = h("div", { class: "row" }), result = h("div"), go = h("button", { type: "button", class: "go" });
  const option = (q) => h("option", { value: q.key, selected: q.key === plan.quest }, q.title);
  const select = h("select", { "aria-label": "전투", onchange: () => { plan.quest = select.value; show(); } });
  // The bosses of the simulator, or all battles of a chapter
  const chapter = h("select", { "aria-label": "챕터", onchange: () => {
    plan.quest = (wars.find((w) => String(w.id) === chapter.value)?.battles ?? state.quests)[0].key;
    fillBattles();
    show();
  } }, h("option", { value: "" }, "챕터 보스"), h("optgroup", { label: "메인 스토리" },
    wars.map((w) => h("option", { value: String(w.id), selected: w === warOf(plan.quest) }, w.name))));
  function fillBattles() {
    const war = warOf(plan.quest);
    select.replaceChildren(...(war ? war.battles.map(option) : [...new Set(state.quests.map((q) => q.chapter))].map((name) =>
      h("optgroup", { label: name }, state.quests.filter((q) => q.chapter === name).map(option)))));
  }
  fillBattles();
  let shown = null;

  const aboutBoss = (q) => [q.notes, h("small", {}, `유리한 클래스: ${q.classes.map(className).join(", ")}`),
    q.order_change ? null : h("small", {}, "오더 체인지를 쓸 수 없습니다"),
    q.left_out && h("small", {}, `모의전에 없는 것: ${q.left_out}. 실제는 더 어렵습니다`)];
  const aboutBattle = (b) => [b.level ? `추천 레벨 ${b.level}` : "추천 레벨이 없는 전투입니다",
    b.guest && h("small", {}, "이야기의 서번트가 함께 싸우는데, 모의전에서는 빼고 봅니다"),
    b.restricted && h("small", {}, "데려갈 수 있는 서번트나 서포트가 정해진 전투라 추천 파티를 그대로 못 쓸 수 있습니다")];

  function show() {
    const quest = find(plan.quest);
    about.replaceChildren(h("div", { class: "what" }, ...(quest.classes ? aboutBoss(quest) : aboutBattle(quest)).filter(Boolean)));
    select.disabled = chapter.disabled = state.running;
    go.textContent = state.running ? "모의전 그만하기" : state.estimate ? "파티 추천받기" : "모의전 시작";
    go.classList.toggle("stop", state.running);
    const stamp = JSON.stringify([state.running, state.quest, state.result, state.put]);
    if (stamp === shown) return;
    shown = stamp;
    const fought = find(state.quest);
    result.replaceChildren(...(state.running ? [group(null, h("div", { class: "empty", role: "status" }, h("strong", {}, "덱을 바꿔 가며 싸워 보는 중"),
      h("p", {}, "이 화면을 떠나도 계속됩니다.")))] : state.result ? [resultView(state.result, fought, state.result.best_party && putRow(state, (now) => { state = now; show(); }))] : []));
  }
  go.addEventListener("click", attempt(async () => {
    go.disabled = true;
    try {
      state = state.running ? await api("mock/stop", {}) : await api("mock", { quest: plan.quest, effort: plan.effort });
    } finally { go.disabled = false; show(); }
    // It is below what is seen on a small screen. There, `result` itself has no box (display: contents)
    if (state.result) result.querySelector(".group").scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }));
  view.replaceChildren(top_("모의전", state.estimate ? "내 서번트 중에서 누구를 데려갈지 시바가 고릅니다" : "내 서번트로 스토리 전투를 미리 싸워 봅니다"),
    h("div", { class: "split" },
      h("div", {}, group("전투", h("div", { class: "row pick" }, chapter), h("div", { class: "row pick" }, select), about,
        state.estimate ? null : h("div", { class: "row stack" }, what("계산", "꼼꼼할수록 오래 걸립니다"),
          chips({ label: "계산", picked: plan.effort, onpick: (v) => { plan.effort = v; }, options: Object.entries(EFFORTS).map(([value, label]) => ({ value, label })) }))),
      h("div", { class: "dock" }, go)),
      result));
  show();
  return { every: () => (state.running || state.put.running ? 2000 : state.put.asked ? 4000 : 0), refresh: async () => { state = await api("mock"); show(); } };
}

// -- 3. settings --------------------------------------------------------------------------------
let advancedOpen = false;

function logSheet({ lines }) {
  const title = h("h2", {}, "실행 기록");
  const log = h("ul", { class: "log" }, lines.map((line) => h("li", {
    class: /error|실패|\[!\]/i.test(line) ? "bad" : /^\$|^\[대시보드\]/.test(line) ? "end" : "" }, line)));
  openSheet(title, title, lines.length ? log : h("p", { class: "empty" }, "아직 실행한 것이 없습니다"));
  log.scrollTop = log.scrollHeight;
}

async function settingsScreen(view) {
  const { groups, locked, about } = await api("settings");
  const at = (place) => groups.filter((g) => g.place === place).map((g) => group(g.title, g.items.map(settingRow)));
  view.replaceChildren(top_("설정", about),
    h("div", { class: "columns" }, at("app"),
      group("항상 막혀 있는 것", h("div", { class: "row" }, h("p", { class: "what" }, `${locked.join(", ")}`,
        h("small", {}, "어떤 설정으로도 풀 수 없습니다. 필요하면 게임에서 직접 하세요"))))),
    h("details", { class: "advanced", open: advancedOpen, ontoggle: (e) => { advancedOpen = e.target.open; } },
      h("summary", {}, h("span", { class: "what" }, "고급", h("small", {},
        [...groups.filter((g) => g.place === "advanced").map((g) => g.title), "실행 기록"].join(", ")))),
      h("div", { class: "columns" }, at("advanced"),
        group("문제 찾기", h("button", { type: "button", class: "row", onclick: attempt(async () => logSheet(await api("state"))) },
          what("실행 기록", "라플라스가 남긴 마지막 기록 120줄"))))));
  return {};
}

// -- frame --------------------------------------------------------------------------------------
const SCREENS = { account: accountScreen, mock: mockScreen, settings: settingsScreen };
let turn = 0, current = {};

async function open() {
  const name = location.hash.slice(1) in SCREENS ? location.hash.slice(1) : "account", mine = ++turn;
  if (sheet.open) sheet.close();
  document.querySelectorAll(".tabs a").forEach((a) => (a.hash === `#${name}` ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  const view = h("div");
  let live = {};
  try {
    live = await SCREENS[name](view);
  } catch (error) {
    view.replaceChildren(top_("열지 못했습니다"), h("p", { class: "notice", role: "alert" }, error.message),
      h("div", { class: "dock" }, h("button", { type: "button", class: "go", onclick: open }, "다시 시도")));
  }
  if (mine !== turn) return; // another tab was opened meanwhile
  current = live;
  screen.replaceChildren(view);
  scrollTo(0, 0);
  const log = view.querySelector(".log");
  if (log) log.scrollTop = log.scrollHeight;
  (async () => {
    while (mine === turn && live.refresh) {
      await new Promise((done) => setTimeout(done, live.every() || 1000));
      if (mine !== turn || document.hidden || !live.every()) continue;
      await live.refresh().catch(() => {});
    }
  })();
}

// What the Android app asks for: its state has changed; something that took longer is done; the back button (true if there
// was something to go back from); and how much of each edge the system covers
window.laplaceRefresh = () => { current.refresh?.().catch(() => {}); };
window.laplaceTells = (text) => { say(text); open(); };
window.laplaceBack = () => {
  if (sheet.open) sheet.close();
  else if (!["", "#account"].includes(location.hash)) location.hash = "#account";
  else return false;
  return true;
};
window.laplaceEdges = (...edges) => ["top", "right", "bottom", "left"].forEach((side, i) =>
  document.documentElement.style.setProperty(`--edge-${side}`, `${edges[i]}px`));

addEventListener("hashchange", open);
open();
