// What is done between games: the account, mock battles and settings. Runs start from the button over the game
// of the app. LaplaceApi.kt answers the calls of the screens, and `state.phone` has what only a phone needs: permissions, and
// the switch for the button over the game.
//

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

/** Every sentence begins a line, and what belongs together stays on one: "80 → 90", "오후 3:53", "(서번트)을". `Typeset.kt` is the same. */
const typeset = (text) => text.replace(/(?<=[가-힣%]\.) (?=\S)/g, "\n").replace(/ → /g, "\u00a0→\u00a0").replace(/ · /g, "\u00a0· ")
  .replace(/(오전|오후|Lv\.|\d월|(?<![가-힣])[못안]) (?=[\d가-힣])/g, "$1\u00a0").replace(/(?<=[가-힣])=/g, "\u2060=").replace(/([)’”⋮▶])(?=[가-힣])/g, "$1\u2060");

/** h("p", { class: "x", onclick: f }, "text", child, null). Text is never read as HTML. */
function h(tag, props = {}, ...children) {
  const svg = ["svg", "path"].includes(tag);
  const el = svg ? document.createElementNS("http://www.w3.org/2000/svg", tag) : document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value == null || value === false) continue;
    if (name.startsWith("on")) el.addEventListener(name.slice(2), value);
    else if (name in el && !svg && !["list", "style"].includes(name)) el[name === "class" ? "className" : name] = value;
    else el.setAttribute(name, value === true ? "" : value);
  }
  el.append(...children.flat(9).filter((c) => c != null && c !== false).map((c) => (c instanceof Node ? c : typeset(String(c)))));
  return el;
}

let toastTimer;
function say(text) {
  toast.textContent = typeset(text);
  toast.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("show"), 3200);
}

/** Asks only once, unless it goes wrong or somebody forgets the answer. */
function once(path) {
  let answer = null;
  return { get: () => (answer ??= api(path).catch((error) => { answer = null; throw error; })), forget: () => { answer = null; } };
}

/** Puts the `items` on the `list` bit by bit, before they are scrolled to: a phone needs long for hundreds of portraits. */
function fillSlowly(list, items, make) {
  let shown = 0;
  const end = h("li", { "aria-hidden": "true" });
  const more = () => {
    end.before(...items.slice(shown, shown += 32).map(make));
    watch.unobserve(end);
    if (shown < items.length) watch.observe(end); // tells again if that was not enough
    else end.remove();
  };
  const watch = new IntersectionObserver((seen) => { if (end.parentNode && seen.some((e) => e.isIntersecting)) more(); }, { rootMargin: "1200px" });
  list.replaceChildren(end);
  more();
}

/** Runs what a tap asks for, and says why if it did not work. */
const attempt = (action) => async (...args) => {
  try { return await action(...args); } catch (error) { say(error.message); }
};

const top_ = (title, text) => h("header", { class: "top" }, h("h1", {}, title), text && h("p", {}, text));
const fill = (view, ...parts) => view.replaceChildren(...parts.filter(Boolean));
const group = (title, ...rows) => h("section", { class: "plate" }, title && h("h2", { class: "ribbon" }, title), ...rows);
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
  h("path", { fill: APPLE[kind], d: "M12 8c-3-2.4-8-1.4-8 4.6C4 17.6 7.4 22 9.8 22c1 0 1.4-.6 2.2-.6s1.2.6 2.2.6C16.6 22 20 17.6 20 12.6 20 6.6 15 5.6 12 8z" }),
  h("path", { fill: "none", stroke: APPLE[kind], "stroke-width": 2, "stroke-linecap": "round", d: "M12 7c0-2.2.8-4 3-5" }));

/** One of several, or some of them. `picked` is a value or a list. `look`: "kinds" for tabs, "gems" for icons only */
function chips({ options, picked, many, label, look = "chips", onpick }) {
  let now = picked;
  const isOn = (v) => (many ? now.includes(v) : now === v);
  const attr = many ? "aria-pressed" : "aria-checked";
  const buttons = options.map((o) => h("button", {
    type: "button", class: look === "gems" ? "gem" : "chip", role: many ? null : "radio", [attr]: String(isOn(o.value)),
    ...(look === "gems" ? { "aria-label": o.label, title: o.label } : {}),
    onclick: async () => {
      const before = now;
      if (many) now = isOn(o.value) ? now.filter((v) => v !== o.value) : [...now, o.value];
      else if (now === o.value) return;
      else now = o.value;
      show();
      if ((await onpick(now)) === false) { now = before; show(); }
    },
  }, o.icon, look === "gems" ? null : o.label, o.count == null ? null : h("span", { class: "roman" }, o.count)));
  const show = () => buttons.forEach((b, i) => b.setAttribute(attr, String(isOn(options[i].value))));
  return h("div", { class: look, role: many ? "group" : "radiogroup", "aria-label": label }, buttons);
}

const CLASSES = {
  saber: "세이버", archer: "아처", lancer: "랜서", rider: "라이더", caster: "캐스터", assassin: "어새신", berserker: "버서커",
  shielder: "실더", ruler: "룰러", avenger: "어벤저", mooncancer: "문캔서", alterego: "얼터에고", foreigner: "포리너",
  pretender: "프리텐더", beast: "비스트",
};
const MAIN = ["saber", "archer", "lancer", "rider", "caster", "assassin", "berserker"];
/** Some Beasts have a class of their own */
const classKey = (c) => (c ?? "").toLowerCase().replace(/[^a-z]/g, "").replace(/^beast.*/, "beast");
const className = (c) => CLASSES[classKey(c)] ?? c;
/** The icons of the game, those of the rarer classes from Atlas Academy. `all` and `extra` are for choosing. */
const classIcon = (c) => h("img", { class: "class-icon", src: `class-${c === "all" || c in CLASSES ? c : "extra"}.png`, alt: "", decoding: "async" });
const faceUrl = (file) => `api/face/${file}${key ? `?key=${encodeURIComponent(key)}` : ""}`;
const itemUrl = (name) => `api/item/${name}.png${key ? `?key=${encodeURIComponent(key)}` : ""}`;
const picture = (item) => h("img", { src: item.face ? faceUrl(item.face) : itemUrl(item.key), alt: "", loading: "lazy", decoding: "async" });
/** A card of the game: the metal tells the stars, a servant has the class at the corner, and `grown` (0 to 1) is a line at the foot */
const art = (item, band, { cls, grown } = {}) => h("span", { class: `art m${item.rarity ?? 0}` },
  item.face || item.key ? picture(item) : h("span", { class: "bare" }, item.name ?? item.label), h("span", { class: "trim" }),
  item.rarity && !item.key ? h("span", { class: "stars", style: `--stars: ${item.rarity}` }) : null, h("b", {}, band),
  grown == null ? null : h("span", { class: "grown", style: `--grown: ${percent(grown)}` }), cls && classIcon(classKey(cls)));
const servantArt = (s) => art(s, `Lv.${s.level ?? "?"}`, { cls: s.class ?? s.class_name, grown: s.level && s.max_level ? s.level / s.max_level : null });
/** Only the face, in a diamond */
const face = (item) => h("span", { class: `face m${item.rarity ?? 0}` }, item.face ? picture(item) : null);
const stars = (n) => n && h("span", { class: "stars-row", role: "img", "aria-label": `${n}성`, style: `width: ${n * 15}px` });
const itemCard = (i) => h("div", { class: "card" }, art({ key: i.key, rarity: 3 }, number(i.count)), h("span", { class: "name" }, i.name || "이름 모름"));
const number = (n) => n.toLocaleString("ko-KR");
const percent = (x) => `${Math.round(x * 100)}%`;

function openSheet(title, ...content) {
  sheet.replaceChildren(h("div", {}, ...content, h("button", { type: "button", class: "close", onclick: () => sheet.close() }, "닫기")));
  title.id = "sheet-title";
  // Older browsers complain if one sheet follows another
  if (!sheet.open) sheet.showModal();
  // It goes to the first button, which can be far below on a wide screen
  sheet.firstChild.scrollTop = 0;
}
sheet.addEventListener("click", (e) => { if (e.target === sheet) sheet.close(); });

const facts = (pairs) => h("dl", { class: "facts" }, pairs.filter(([, v]) => v || v === 0)
  .map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));

// -- motion ------------------------------------------------------------------------------------
// The user can turn it off in the settings here, or in those of the system
function letMove(isOn) {
  document.documentElement.classList.toggle("still", !isOn || matchMedia("(prefers-reduced-motion: reduce)").matches);
}
letMove(true);
const isStill = () => document.documentElement.classList.contains("still");

// -- settings that several screens change -------------------------------------------------------
async function saveSetting(name, value) {
  try {
    await api("settings", { changes: { [name]: value } });
    if (name === "animations") letMove(value);
    // The versions are shown above
    if (name.startsWith("model.")) await open();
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

/** The name of a setting. What it does is folded away behind a "?". */
function helped({ label, help }, ...below) {
  if (!help) return h("span", { class: "what" }, label, ...below);
  const text = h("small", { hidden: true, class: "help-text", onclick: (e) => e.preventDefault() }, help); // not the switch of the row
  const button = h("button", { type: "button", class: "help", "aria-label": `${label} 설명`, "aria-expanded": "false", onclick: () => {
    text.hidden = !text.hidden;
    button.setAttribute("aria-expanded", String(!text.hidden));
  } }, h("i", { "aria-hidden": "true" }, "?"));
  return [h("span", { class: "what" }, label, button, ...below), text];
}

function settingRow(item) {
  const save = (value) => saveSetting(item.key, value);
  if (item.kind === "switch") {
    const box = h("input", { type: "checkbox", class: "switch", role: "switch", checked: item.value,
      onchange: async () => { if (!(await save(box.checked))) box.checked = !box.checked; } });
    return h("label", { class: "row" }, helped(item), box);
  }
  if (item.kind === "number") {
    return h("div", { class: "row" }, helped(item),
      stepper({ value: item.value, min: item.min, max: item.max, label: item.label, onchange: save }));
  }
  if (item.kind === "decimal") {
    const usual = h("button", { type: "button", class: "usual", onclick: () => box.set(item.default) }, `기본값 ${item.default}${item.unit}`);
    const mark = (value) => { usual.disabled = value === item.default; };
    const box = stepper({ value: item.value, min: item.min, max: item.max, step: item.step, label: `${item.label} (${item.unit})`,
      onchange: async (value) => { const ok = await save(value); if (ok) mark(value); return ok; } });
    mark(item.value);
    return h("div", { class: "row" }, helped(item, usual), box);
  }
  if (item.kind === "info") return h("div", { class: "row" }, what(item.label, item.summary), h("span", { class: "version" }, item.value));
  if (item.kind === "text") {
    const read = async () => {
      const texts = await Promise.all(item.files.map(async (file) => (await fetch(file)).text()));
      const title = h("h2", {}, item.label);
      openSheet(title, title, texts.map((text) => h("pre", { class: "long" }, text)));
    };
    return h("div", { class: "row" }, what(item.label, item.summary), h("button", { type: "button", class: "small quiet", onclick: attempt(read) }, item.button));
  }
  if (item.kind === "action") {
    const act = async () => {
      const answer = await api("action", { key: item.key });
      if (answer.done) await open();
      if (answer.say) say(answer.say);
    };
    return h("div", { class: "row" }, item.help ? helped(item) : what(item.label, item.summary), h("button", { type: "button", class: "small quiet",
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
    row: h("div", { class: "row stack" }, h("span", { class: "what" }, "게임에서 계정 읽기", text), h("div", { class: "pair" }, go, all)),
    every: () => (state.running ? 1500 : 5000),
    refresh: async () => {
      const before = scanning();
      state = await api("state");
      if (before && !scanning()) return reload();
      show();
    },
  };
}

/** A newer app. It is not downloaded here: the button opens its page in the browser. */
const appRow = ({ data }) => data.app && h("div", { class: "row news", role: "status" }, what("새 버전의 앱이 나왔습니다", `${data.app}. 받는 곳을 인터넷에서 엽니다`),
  h("button", { type: "button", class: "small", onclick: attempt(() => api("action", { key: "app_page" })) }, "보기"));

/** Newer servants and quests. The page only tells that there are some: nothing is downloaded until the button is tapped. */
function dataRow({ data }, onget) {
  const size = `${Math.round(data.size / 1e6)}MB`, get = h("button", { type: "button", class: "small", onclick: attempt(onget) }, "받기");
  const text = {
    offered: ["새 게임 데이터가 있습니다", { Internet: "받지 못했습니다. 인터넷 연결을 확인하고 다시 누르세요", Files: "받은 파일을 쓸 수 없어 지금 데이터를 그대로 씁니다" }[data.problem] ?? `${data.summary} · ${size}`],
    loading: ["게임 데이터 받는 중", `${data.percent}%, ${size}`],
    waiting: ["게임 데이터를 받았습니다", "게임에서 지금 하는 일이 끝나면 넣습니다"],
    needsApp: ["새 게임 데이터가 나왔습니다", "새 버전의 앱을 설치해야 쓸 수 있습니다"],
  }[data.state];
  return text && h("div", { class: "row news", role: "status" }, what(...text), data.state === "offered" && get,
    data.state === "loading" && h("progress", { max: 100, value: data.percent, "aria-label": text[0] }));
}

/** Instead of `scanRow` on the phone: what the app still needs, and its main button. The account is read with the button over
 *  the game, and shown here as soon as there is something new. */
function phoneRows(state, reload) {
  const act = (label, action, look = "small") => h("button", { type: "button", class: look, onclick: attempt(action) }, look.startsWith("go") && h("i"), label);
  const news = h("div"), steps = h("div"), dock = h("div", { class: "dock" });
  let show = () => {
    const { service, steps: list } = state.phone, left = list.filter((s) => !s.done);
    steps.replaceChildren(...(left.length ? [h("h2", { class: "ribbon" }, "시작하기 전에"), ...list.map((s) => h("div", { class: "row" },
      what(s.label, s.summary), s.done ? h("span", { class: "done" }, "켜짐")
        : act(s.action, async () => {
          state = await api("step", { key: s.key });
          show();
        })))]
      : service ? [] : [h("p", { role: "status" }, h("strong", { class: "title" }, "시작할 준비가 끝났습니다"),
        h("small", { class: "hint" }, "시작하면 화면 공유를 묻습니다. ‘앱 하나 공유’에서 Fate/Grand Order를 고르세요"))]));
    dock.replaceChildren(act(service ? "라플라스 중지" : "라플라스 시작",
      async () => { state = await api(service ? "stop" : "start", {}); show(); }, service ? "go first stop" : "go first"));
  };
  const showSteps = show;
  const showNews = () => news.replaceChildren(...[appRow(state.phone), dataRow(state.phone, async () => { state = await api("data", {}); show(); })].filter(Boolean));
  show = () => { showSteps(); showNews(); };
  show();
  return {
    steps, dock, news, every: () => (state.phone.data.state === "loading" ? 700 : state.phone.reading != null ? 1500 : 5000),
    refresh: async () => {
      const { read: before, data } = state.phone;
      state = await api("state");
      if (state.phone.data.version !== data.version) say("새 게임 데이터를 넣었습니다");
      else if (state.phone.read === before) return show();
      return reload();
    },
  };
}

const UPDATE_HELP = "새로 생겼거나 레벨, 스킬, 보구가 오른 서번트만 읽습니다. 약 2분 걸립니다. 터미널 화면을 띄우고 누르세요";
const SCAN_HELP = "서번트, 예장, 아이템을 목록에서 읽어 옵니다. 약 15분 걸립니다. 터미널이나 편성 화면을 띄우고 누르세요";

const seen = { kind: "servants", cls: "all", stars: "all", sort: "level" };
const SKILL = (levels, locked = []) => levels?.map((n, i) => (locked.includes(i + 1) || !n ? "잠김" : n)).join(" / ");

/** Those of the account that the mock battle can't use. On a phone it takes a while until that is known. */
const unusable = once("mock/unknown"), battles = once("mock/battles");

/** `correct`: opens the sheet to change what was read */
function servantSheet(s, correct) {
  const title = h("h2", {}, s.name), known = (name, text) => (s.unread?.includes(name) ? "안 읽음" : text);
  const about = facts([
      ["레벨", s.level && (s.max_level ? `${s.level} / ${s.max_level}` : s.level)],
      ["보구", known("np_level", s.np_level && `${s.np_level}단계`)],
      ["스킬", known("skill_levels", SKILL(s.skill_levels, s.locked_skills))],
      ["어펜드 스킬", known("append_skills", SKILL(s.append_skills))],
      ["강화퀘스트", s.skill_upgrades && ([...s.skill_upgrades.map((n, i) => n > 0 && `스킬 ${i + 1}${n > 1 ? ` ${n}번` : ""}`), s.np_upgrades > 0 && "보구"].filter(Boolean).join(", ") || "없음")],
      ["포우", s.fou_hp != null && `HP ${number(s.fou_hp)} / ATK ${number(s.fou_atk)}`],
      ["각인", s.command_codes?.length > 0 && (s.command_codes.some(Boolean) ? s.command_codes.map((c) => c || "-").join(" / ") : "없음")],
      ["보유 수", s.cards > 1 && `${s.cards}기`],
      ["다른 장", s.others?.length > 0 && s.others.map((o) => `Lv.${o.level} 보구 ${o.np_level} 스킬 ${o.skill_levels.join("/")}`).join(", ")],
    ]);
  openSheet(title, h("div", { class: "who" }, servantArt(s), h("div", {}, title, h("p", {}, className(s.class)), stars(s.rarity))), about,
    correct && h("div", { class: "pair" }, h("button", { type: "button", class: "small quiet", onclick: correct }, "고치기")));
  unusable.get().then(({ servants }) => {
    if (servants.includes(s.collection_no)) about.append(h("dt", {}, "모의전"), h("dd", {}, "아직 쓸 수 없습니다"));
  }, () => {});
}

function ceSheet(c) {
  const title = h("h2", {}, c.name);
  openSheet(title,
    h("div", { class: "who" }, art(c, `Lv.${c.level}`),
      h("div", {}, title, stars(c.rarity))),
    facts([["레벨", c.level], ["한계돌파", c.limit_breaks === 4 ? "최대 (4회)" : `${c.limit_breaks}회`], ["보유 수", `${c.copies}장`],
      ["최대 돌파한 것", c.copies > 1 && c.mlb_copies ? `${c.mlb_copies}장` : null]]));
}

// -- cards that the scan could not read for certain ----------------------------------------------
// Only the app asks about them. The PC still stops at the first one
const VALUES = {
  servants: { level: "레벨", max_level: "최대 레벨", np_level: "보구", skill_levels: "스킬", append_skills: "어펜드 스킬" },
  ces: { limit_breaks: "한계돌파", level: "레벨" },
};
/** The highest levels that a servant can have, the first ones by ascension and the others with Grails */
function highestLevels(rarity) {
  const first = { 5: 50, 4: 40, 3: 30, 1: 20 }[rarity] ?? 25, all = [0, 10, 20, 30, 40].map((n) => first + n);
  while (all.at(-1) < 120) all.push(all.at(-1) + (all.at(-1) < 90 ? 5 : 2));
  return all;
}
const CE_LEVELS = { 5: [20, 40, 60, 80, 100], 4: [20, 35, 50, 65, 80], 3: [20, 30, 40, 50, 60], 2: [15, 25, 35, 45, 55], 1: [10, 20, 30, 40, 50] };

/**
 * What the page fills in if the card is `who`: what was read, and otherwise what the account has, or a card that is new.
 * What it shows is saved just like that, so it is the best that is known of a servant, and not a second card that is weaker.
 * `lost`: what the user has to look up, because nobody knows it.
 */
function filled(card, who, account) {
  const isCe = card.part === "ces", own = !isCe && account.servants.find((o) => o.collection_no === who.collection_no);
  // The levels of a servant who was certain are not those of somebody else
  let read = !isCe && card.known && who.collection_no !== card.guess ? {} : card;
  const shown = own && { ...own, skill_levels: own.skill_levels.map((n, i) => (own.locked_skills.includes(i + 1) ? 0 : n)) };
  const other = (account.unclear ?? []).find((o) => o !== card && o.part === card.part && o.known && o.guess === who.collection_no);
  const usual = isCe ? { limit_breaks: 0, level: 1 } : { level: 1, max_level: highestLevels(who.rarity)[0], np_level: 1, skill_levels: [1, 0, 0], append_skills: [0, 0, 0, 0, 0] };
  const names = Object.keys(VALUES[card.part]), some = (o) => Object.fromEntries(names.filter((k) => o?.[k] != null).map((k) => [k, o[k]]));
  const known = { ...usual, ...some(shown), ...some(other) };
  if (!isCe && !read.known && (own || other)) {
    const growth = (o) => [o.level, o.max_level, ...o.skill_levels, ...o.append_skills], now = growth({ ...known, ...some(read) });
    const before = growth(known), i = now.findIndex((n, j) => n !== before[j]);
    const np_level = read.np_level && Math.max(read.np_level, known.np_level);
    read = now[i] < before[i] ? { np_level } : { ...read, np_level };
  }
  // Of a card that may be anybody's, only a part is on the picture. The account knows the rest, unless the level has changed
  const isAsked = read.known || other, knowsRest = shown && !isAsked && (read.level ?? shown.level) === shown.level;
  return { values: Object.fromEntries(names.map((k) => [k, read[k] ?? known[k]])),
    lost: names.filter((k) => read[k] == null && other?.[k] == null && !knowsRest && !account.left_out?.includes(k)) };
}

const lookArt = (card) => (card.look ? h("img", { class: "look", src: `api/unclear/${card.look}`, alt: "게임에 나온 카드" })
  : h("span", { class: "look" }, "그림 없음"));
const guessArt = (card, info = card) => (card.part === "ces" ? art(info, card.limit_breaks == null ? "" : `${card.limit_breaks}돌`)
  : servantArt({ ...info, level: card.level, max_level: card.max_level }));

/** What the user says goes to the account, and the next scan knows it. `reload` shows the account again. */
async function answerCard(card, values, reload) {
  await api("card", { part: card.part, guess: card.guess, ...values });
  say(values.number == null ? "카드를 뺐습니다" : card.known ? "저장했습니다" : "저장했습니다. 다음에 읽을 때는 알아봅니다");
  const at = scrollY;
  await reload();
  scrollTo(0, at);
}

function unclearCards(account, reload) {
  const cards = account.unclear ?? [];
  if (!cards.length) return null;
  const row = (card) => {
    const { values, lost } = card.guess ? filled(card, card, account) : { lost: [] }, who = card.part === "ces" ? "예장" : "서번트";
    const fix = (label, look) => h("button", { type: "button", class: look, onclick: attempt(() => cardSheet(card, account, reload)) }, label);
    const about = !card.guess ? `어떤 ${who}인지 모르겠습니다` : [!card.known && `이 ${who}가 맞나요?`.replace("예장가", "예장이"),
      !card.known && card.level == null && card.np_level && `보구 ${card.np_level}인 카드입니다.`,
      lost.length && `못 읽은 것: ${lost.filter((k) => k !== "max_level" || !lost.includes("level")).map((k) => VALUES[card.part][k]).join(", ")}`].filter(Boolean).join(" ");
    return h("li", {}, lookArt(card), h("div", {}, h("strong", {}, card.guess ? card.name : "모르는 카드"),
      h("small", {}, about),
      h("div", { class: "pair" }, card.guess && !lost.length
        ? [h("button", { type: "button", class: "small", onclick: attempt(() => answerCard(card, { ...values, number: card.guess }, reload)) }, "맞아요"), fix("고치기", "small quiet")]
        : fix(card.guess ? "채우기" : "고르기", "small"))),
    card.guess ? guessArt(card) : null);
  };
  return h("section", { class: "plate" }, h("h2", { class: "ribbon" }, `확인할 카드 ${cards.length}`),
    h("p", { class: "hint" }, "확실하지 않아 빼고 저장한 카드입니다. 왼쪽이 게임에 나온 모습입니다"), h("ul", { class: "doubts" }, cards.map(row)));
}

const KINDS = { Level: "Lv.", Np: "보구", Skills: "스킬", Appends: "어펜드" };
/** Who is new or has grown since the user looked last */
function changedServants(account) {
  const all = account.changes ?? [];
  if (!all.length) return null;
  const list = h("ul", { class: "changed" }), text = (s) => `${KINDS[s.kind]} ${s.before} → ${s.now}`;
  const row = (c) => h("li", { class: "row" }, face(c), h("span", { class: "what" }, c.name, c.steps.length > 1 && h("small", {}, c.steps.slice(1).map(text).join(" · "))),
    h("b", {}, c.steps.length ? text(c.steps[0]) : "새로 얻음"));
  const more = h("button", { type: "button", class: "small quiet", onclick: () => { list.append(...all.slice(SHOWN_CHANGES).map(row)); more.remove(); } }, `${all.length - SHOWN_CHANGES}기 더 보기`);
  const seen = h("button", { type: "button", class: "small", onclick: attempt(async () => {
    await api("account/seen", {});
    account.changes = [];
    plate.remove();
  }) }, "확인");
  list.append(...all.slice(0, SHOWN_CHANGES).map(row));
  const plate = h("section", { class: "plate" }, h("h2", { class: "ribbon" }, `바뀐 서번트 ${all.length}`), list,
    h("div", { class: "pair" }, seen, all.length > SHOWN_CHANGES && more));
  return plate;
}
const SHOWN_CHANGES = 5;

const valueRow = (part, name, lost, input) => h("div", { class: "row stack" },
  what(VALUES[part][name], lost.includes(name) && h("span", { class: "wrong" }, "못 읽었습니다. 게임에서 보고 골라 주세요")), input);

/** One of the numbers from 0 to `most`, which is written into the list `values[name]`. `none`: what 0 means */
const picks = (values, name, labels, most, none) => h("div", { class: "levels" }, values[name].map((now, i) => h("select", { "aria-label": labels[i],
  onchange: (e) => { values[name] = values[name].with(i, Number(e.target.value)); } },
Array.from({ length: most + 1 }, (_, n) => h("option", { value: n, selected: n === now }, n || none)))));

/** What the lists of the game say about a servant. A change goes into `values`. `lost`: what could not be read */
function servantRows(rarity, values, account, lost = []) {
  const most = h("select", { "aria-label": "최대 레벨", onchange: () => { values.max_level = Number(most.value); showLevel(); } },
    [...new Set([...highestLevels(rarity), values.max_level])].sort((a, b) => a - b).map((n) => h("option", { value: n, selected: n === values.max_level }, `/ ${n}`)));
  const level = h("span", { class: "level" });
  const showLevel = () => {
    values.level = Math.min(values.level, values.max_level);
    level.replaceChildren(stepper({ value: values.level, min: 1, max: values.max_level, label: "레벨", onchange: (n) => { values.level = n; } }), most);
  };
  showLevel();
  const isRead = (name) => !account.left_out?.includes(name);
  return [h("div", { class: "row" }, what("레벨", lost.includes("level") && h("span", { class: "wrong" }, "못 읽었습니다")), level),
    isRead("np_level") && valueRow("servants", "np_level", lost, chips({ label: "보구", picked: values.np_level, options: [1, 2, 3, 4, 5].map((n) => ({ value: n, label: `${n}` })), onpick: (n) => { values.np_level = n; } })),
    ...["skill_levels", "append_skills"].filter(isRead).map((name) => valueRow("servants", name, lost,
      picks(values, name, values[name].map((_, i) => `${VALUES.servants[name]} ${i + 1}`), 10, "잠김")))].filter(Boolean);
}

/** To correct a servant of the account. What only the game knows, like the command codes, stays as it is. */
function correctSheet(s, account, reload) {
  const title = h("h2", {}, s.name), isRead = (name) => !account.left_out?.includes(name);
  const values = { level: s.level, max_level: s.max_level, np_level: s.np_level, append_skills: s.append_skills,
    skill_levels: s.skill_levels.map((n, i) => (s.locked_skills.includes(i + 1) ? 0 : n)),
    fou_hp: s.fou_hp ?? 0, fou_atk: s.fou_atk ?? 0, upgrades: [...(s.skill_upgrades ?? [0, 0, 0]), s.np_upgrades ?? 0] };
  // A golden Fou adds 20
  const fou = (name, label) => h("div", { class: "row fou" }, what(label), stepper({ value: values[name], max: 2000, step: 20, label, onchange: (n) => { values[name] = n; } }));
  const save = async () => {
    const { upgrades, ...said } = values;
    await api("servant", { ...said, number: s.collection_no, skill_upgrades: upgrades.slice(0, 3), np_upgrades: upgrades[3] });
    say("저장했습니다");
    const at = scrollY;
    await reload();
    scrollTo(0, at);
  };
  openSheet(title, h("div", { class: "who" }, servantArt(s), h("div", {}, title, h("p", {}, className(s.class)), stars(s.rarity))),
    h("p", { class: "hint" }, "앱에 저장한 정보만 바뀝니다. 다음에 계정을 읽을 때는 게임에서 읽은 값이 우선합니다"),
    ...servantRows(s.rarity, values, account),
    ...(isRead("fous") ? [fou("fou_hp", "포우 HP"), fou("fou_atk", "포우 ATK")] : []),
    isRead("upgrades") && h("div", { class: "row stack" }, what("강화 퀘스트", "깬 횟수입니다. 차례로 스킬 1, 스킬 2, 스킬 3, 보구"),
      picks(values, "upgrades", ["스킬 1 강화 횟수", "스킬 2 강화 횟수", "스킬 3 강화 횟수", "보구 강화 횟수"], 4, "0")),
    h("div", { class: "pair" }, h("button", { type: "button", class: "small", onclick: attempt(save) }, "저장"),
      h("button", { type: "button", class: "small quiet", onclick: () => servantSheet(s, () => correctSheet(s, account, reload)) }, "그만두기")));
}

/** To say which card it is and what it has. What was read is filled in already. */
async function cardSheet(card, account, reload) {
  const isCe = card.part === "ces", title = h("h2", {}), body = h("div");
  let chosen = card.guess ? card : null, values = {}, lost = [];

  function start() { ({ values, lost } = filled(card, chosen, account)); }

  const leaveOut = () => h("button", { type: "button", class: "small quiet", onclick: attempt(() => answerCard(card, { number: null }, reload)) }, "이 카드 빼기");

  function show() {
    title.textContent = chosen.name;
    const parts = [h("div", { class: "who" }, lookArt(card), isCe ? art(chosen, "") : servantArt({ ...chosen, ...values }),
      h("div", {}, title, stars(chosen.rarity))),
    h("div", { class: "pair" }, h("button", { type: "button", class: "small quiet", onclick: attempt(choose) }, `다른 ${isCe ? "예장이에요" : "서번트예요"}`))];
    if (isCe) {
      const most = () => CE_LEVELS[chosen.rarity]?.[values.limit_breaks] ?? 100;
      const level = h("div");
      const showLevel = () => {
        values.level = Math.min(values.level, most());
        level.replaceChildren(stepper({ value: values.level, min: 1, max: most(), label: "레벨", onchange: (n) => { values.level = n; } }));
      };
      showLevel();
      parts.push(valueRow("ces", "limit_breaks", lost, chips({ label: "한계돌파", picked: values.limit_breaks, options: [0, 1, 2, 3, 4].map((n) => ({ value: n, label: n === 4 ? "풀돌" : `${n}돌` })),
        onpick: (n) => { values.limit_breaks = n; showLevel(); } })), h("div", { class: "row" }, what("레벨"), level));
    } else {
      parts.push(...servantRows(chosen.rarity, values, account, lost));
    }
    parts.push(h("div", { class: "pair" }, h("button", { type: "button", class: "small", onclick: attempt(() => answerCard(card, { ...values, number: chosen.collection_no }, reload)) }, "저장"),
      leaveOut()));
    body.replaceChildren(...parts.filter(Boolean));
  }

  async function choose() {
    const { cards } = await api("cards", { part: card.part }), found = h("ul", { class: "found" });
    const plain = (text) => text.toLowerCase().replace(/\s/g, "");
    const input = h("input", { type: "search", class: "search", placeholder: "이름으로 찾기", "aria-label": "이름", enterKeyHint: "search", autocomplete: "off", oninput: () => list() });
    function list() {
      const text = plain(input.value), hits = cards.filter((c) => plain(c.name).includes(text) || String(c.collection_no) === text);
      found.replaceChildren(...hits.slice(0, 40).map((c) => h("li", {}, h("button", { type: "button", class: "row", onclick: () => { chosen = c; start(); show(); } },
        c.face && h("img", { class: "thumb", src: faceUrl(c.face), alt: "", loading: "lazy", decoding: "async" }),
        what(c.name, [c.class && className(c.class), `${"★".repeat(c.rarity)} No.${c.collection_no}`].filter(Boolean).join(" "))))));
      if (!hits.length) found.replaceChildren(h("li", { class: "empty" }, "그런 이름의 카드가 없습니다"));
      else if (hits.length > 40) found.append(h("li", { class: "empty" }, `${number(hits.length - 40)}장이 더 있습니다. 이름을 더 입력하세요`));
    }
    list();
    title.textContent = "어떤 카드인가요?";
    body.replaceChildren(h("div", { class: "who" }, lookArt(card), title), input, found, chosen ? "" : h("div", { class: "pair" }, leaveOut()));
  }

  if (chosen) { start(); show(); } else await choose();
  openSheet(title, body);
}

const EMBERS = { embers: "종화", fous: "포우 카드", np_up: "보구 강화", ce_exp: "예장 EXP" };
const count = (value) => (typeof value === "number" ? value : Object.values(value ?? {}).reduce((a, b) => a + count(b), 0));

// -- several accounts ---------------------------------------------------------------------------
// Only the app has them. What is saved is apart for each, and nothing here touches an account in the game
const day = (time) => new Date(time).toLocaleString("ko-KR", { month: "long", day: "numeric", hour: "numeric", minute: "2-digit" });

/** The name of the chosen account in the place of the title, which opens the others */
const accountTitle = (name, text) => h("header", { class: "top" }, h("h1", { class: "whose" },
  h("button", { type: "button", "aria-haspopup": "dialog", "aria-label": `${name}, 계정 바꾸기`, onclick: attempt(accountsSheet) }, h("span", { class: name.length > 8 && "long" }, name))),
h("p", {}, text));

const closeAndOpen = async () => { sheet.close(); await open(); };

async function accountsSheet() {
  const { chosen, accounts } = await api("accounts"), title = h("h2", {}, "계정");
  const choose = (a) => attempt(async () => {
    if (a.id !== chosen) await api("accounts/choose", { id: a.id });
    await closeAndOpen();
  });
  openSheet(title, title, h("p", { class: "hint" }, "앱에 저장한 정보만 바뀝니다. 게임의 계정은 게임에서 직접 바꾸세요"),
    h("ul", { class: "accounts" }, accounts.map((a) => h("li", {},
      h("button", { type: "button", class: "row", "aria-pressed": String(a.id === chosen), onclick: choose(a) }, h("i", { "aria-hidden": "true" }),
        what(a.name, a.read ? `서번트 ${number(a.servants)}기, ${day(a.read * 1000)}에 읽음` : a.unreadable ? "저장된 계정을 읽지 못했습니다" : "아직 읽지 않았습니다")),
      h("button", { type: "button", class: "small quiet", "aria-label": `${a.name} 관리`, onclick: () => manageSheet(a) }, "관리")))),
    h("div", { class: "pair" }, h("button", { type: "button", class: "small", onclick: () => nameSheet("새 계정", "", "만들기", async (name) => {
      await api("accounts/add", { name });
      await api("scan", { scan: "Everything" });
      await closeAndOpen();
      say("새 계정을 만들었습니다. 이어서 게임에서 계정을 읽어 주세요");
    }) }, "새 계정")));
}

function nameSheet(label, name, button, save) {
  const title = h("h2", {}, label);
  const input = h("input", { type: "text", class: "search", value: name, maxLength: 20, "aria-label": "계정 이름", placeholder: "비워 두면 ‘계정 1’처럼 짓습니다",
    enterKeyHint: "done", autocomplete: "off" });
  openSheet(title, title, h("form", { onsubmit: (e) => { e.preventDefault(); attempt(save)(input.value); } }, input,
    h("div", { class: "pair" }, h("button", { type: "submit", class: "small" }, button),
      h("button", { type: "button", class: "small quiet", onclick: attempt(accountsSheet) }, "그만두기"))));
}

function manageSheet(a) {
  const title = h("h2", {}, a.name);
  const row = (label, summary, button, onclick, look = "quiet") => h("div", { class: "row" }, what(label, summary),
    h("button", { type: "button", class: `small ${look}`, onclick }, button));
  openSheet(title, title,
    row("이름", null, "이름 바꾸기", () => nameSheet("이름 바꾸기", a.name, "저장", async (name) => {
      await api("accounts/rename", { id: a.id, name });
      await open();
      await accountsSheet();
    })),
    row("진행도 처음부터 다시 보기", "프리퀘스트 진척도를 초기화합니다", "다시 보기", attempt(async () => {
      await api("accounts/progress", { id: a.id });
      await closeAndOpen();
      say(`‘${a.name}’의 진행도를 처음부터 다시 봅니다`);
    })),
    row("계정 지우기", "앱에 저장한 것만 지웁니다", "지우기", () => confirmSheet({ label: `‘${a.name}’을(를) 지울까요?`, button: "지우기",
      confirm: `읽어 온 서번트 ${number(a.servants)}기와 예장, 아이템, 진행도, 이 계정의 설정을 앱에서 지웁니다. 되돌릴 수 없고, 다시 보려면 게임에서 새로 읽어야 합니다` },
    async () => { await api("accounts/delete", { id: a.id }); await closeAndOpen(); say(`‘${a.name}’을(를) 지웠습니다`); }), "stop"));
}

/** What was read last. On the phone `state` says whether it is still the same, so coming back takes no time. */
let owned = null;

async function accountScreen(view) {
  const state = phone && await api("state"), read = state && `${state.phone.read}/${state.phone.data.version}`;
  if (!phone || owned?.read !== read) {
    owned = { read, account: await api("account") };
    unusable.forget();
  }
  const { account } = owned;
  // The mock battle is probably next
  setTimeout(() => { unusable.get().then(battles.get).catch(() => {}); }, 800);
  const scan = phone ? phoneRows(state, open) : await scanRow(account.updatable ? UPDATE_HELP : SCAN_HELP, open, account.updatable);
  const top = (text) => (phone ? accountTitle(state.phone.account, text) : top_("내 계정", text));
  if (!account.exists) {
    const [title, text] = account.unreadable ? ["저장된 계정을 읽지 못했습니다", "라플라스가 최신 버전이 아니면 먼저 업데이트해 보세요. 그래도 그대로면 게임에서 계정을 다시 읽어 주세요. 읽지 못한 파일은 지우지 않고 앱 안에 따로 남겨 둡니다."]
      : ["아직 읽어 온 계정이 없습니다"];
    fill(view, top(phone ? (account.unreadable ? "저장된 계정을 읽지 못했습니다" : "아직 읽지 않았습니다") : undefined), scan.dock, group(null, scan.news, scan.steps,
      h("div", { class: "empty", role: account.unreadable && "alert" }, h("strong", {}, title), text && h("p", {}, text)), scan.row));
    return scan;
  }
  const stacks = new Map();  // the game splits an item by the date it expires
  account.items.forEach((i, n) => {
    const id = i.key || `?${n}`, same = stacks.get(id);
    stacks.set(id, same ? { ...same, count: same.count + i.count } : { ...i, order: -n });
  });
  account.items = [...stacks.values()];
  const list = h("ul", { class: "cards" }), found = h("span"), classLine = h("div");
  const isCe = () => seen.kind === "ces";
  const SORTS = {
    servants: { level: ["레벨순", (s) => [s.level ?? 0, s.rarity ?? 0]], np: ["보구 단계순", (s) => [s.np_level ?? 0, s.level ?? 0]],
      rarity: ["등급순", (s) => [s.rarity ?? 0, s.level ?? 0]], skill: ["스킬 합계순", (s) => [count(s.skill_levels), s.level ?? 0]] },
    ces: { rarity: ["등급순", (c) => [c.rarity, c.limit_breaks, c.level]], level: ["레벨순", (c) => [c.level, c.rarity]],
      breaks: ["돌파순", (c) => [c.limit_breaks, c.rarity]], copies: ["보유 수순", (c) => [c.copies, c.rarity]] },
    items: { order: ["게임 순서", (i) => [i.order]], count: ["많은 순", (i) => [i.count, i.order]], least: ["적은 순", (i) => [-i.count, i.order]] },
  };
  const sort = h("select", { "aria-label": "정렬", onchange: () => { seen.sort = sort.value; show(); } });
  const rarity = h("select", { "aria-label": "등급", onchange: () => { seen.stars = rarity.value; show(); } },
    [["all", "모든 등급"], ...["5", "4", "3", "2", "1"].map((n) => [n, `${n}성`])].map(([value, label]) => h("option", { value, selected: value === seen.stars }, label)));

  function show() {
    const sorts = SORTS[seen.kind];
    if (!(seen.sort in sorts)) seen.sort = Object.keys(sorts)[0];
    sort.replaceChildren(...Object.entries(sorts).map(([v, [label]]) => h("option", { value: v, selected: v === seen.sort }, label)));
    const plain = seen.kind === "items";
    classLine.hidden = isCe() || plain;
    rarity.hidden = plain;
    const by = sorts[seen.sort][1];
    const items = account[seen.kind].filter((i) => plain || (seen.stars === "all" || String(i.rarity) === seen.stars)
      && (isCe() || seen.cls === "all" || i.class === seen.cls || (seen.cls === "extra" && !MAIN.includes(i.class))))
      .map((i) => [by(i), i])
      .sort(([a, x], [b, y]) => { const n = a.findIndex((v, i) => v !== b[i]); return n < 0 ? x.collection_no - y.collection_no : b[n] - a[n]; })
      .map(([, i]) => i);
    const kind = { all: "", extra: "엑스트라 " }[seen.cls] ?? `${CLASSES[seen.cls]} `;
    found.textContent = plain ? `${number(items.length)}종` : isCe() ? `${number(items.length)}종 ${number(items.reduce((n, c) => n + c.copies, 0))}장` : `${kind}${number(items.length)}기`;
    fillSlowly(list, items, (i) => h("li", {}, plain ? itemCard(i) : h("button", { type: "button", class: "card", title: i.name, onclick: () => (isCe() ? ceSheet(i) : servantSheet(i, phone && (() => correctSheet(i, account, open)))),
      "aria-label": isCe() ? null : `${i.name}, 레벨 ${i.level ?? "모름"}` },
    isCe() ? [art(i, i.limit_breaks === 4 ? "풀돌" : `${i.limit_breaks}돌`), h("span", { class: "name" }, i.name)] : servantArt(i))));
    if (!items.length) list.replaceChildren(h("li", { class: "empty", style: "grid-column: 1 / -1" }, account[seen.kind].length ? "고른 조건에 맞는 것이 없습니다" : "아직 읽어 오지 않았습니다. 계정 스캔을 하면 채워집니다"));
  }
  const pick = (name) => (v) => { seen[name] = v; show(); };
  classLine.append(chips({ label: "클래스", look: "gems", picked: seen.cls, onpick: pick("cls"),
    options: [["all", "전체"], ...MAIN.map((c) => [c, CLASSES[c]]), ["extra", "엑스트라"]].map(([value, label]) => ({ value, label, icon: classIcon(value) })) }));
  const have = [...Object.entries(EMBERS).map(([k, label]) => [label, account.materials[k] && number(count(account.materials[k]))]),
    ["QP", account.resources.qp && number(account.resources.qp)], ["마스터 예장", account.mystic_codes.join(", ")]].filter(([, v]) => v);
  fill(view,
    top(`${day(account.updated * 1000)}에 읽음`),
    scan.dock,
    changedServants(account),
    unclearCards(account, open),
    group(null, account.unreadable && h("p", { class: "notice", role: "alert" }, "전에 저장한 계정 파일을 읽지 못해, 지우지 않고 앱 안에 따로 남겨 두었습니다. 지금 보이는 것은 새로 읽은 계정입니다"),
      scan.news, scan.steps,
      have.length ? h("dl", { class: "stock" }, have.map(([label, n]) => h("div", { class: label === "QP" ? "wide" : label === "마스터 예장" ? "wide words" : "" }, h("dt", {}, label), h("dd", {}, n)))) : null,
      scan.row,
      h("div", { class: "filters" },
        chips({ label: "종류", look: "kinds", picked: seen.kind, onpick: pick("kind"), options: [
          { value: "servants", label: "서번트", count: account.servants.length }, { value: "ces", label: "개념예장", count: account.ces.length },
          { value: "items", label: "아이템", count: account.items.length }] }),
        classLine, h("div", { class: "line" }, found, rarity, sort)),
      list));
  show();
  return scan;
}

// -- 2. mock battle -----------------------------------------------------------------------------
const plan = { quest: null, effort: "normal", isAwaited: false };
// When the chapters take place
const YEARS = { 100: "A.D. 2004", 101: "A.D. 1431", 102: "A.D. 0060", 103: "A.D. 1573", 104: "A.D. 1888", 105: "A.D. 1783", 106: "A.D. 1273", 107: "B.C. 2655" };
/** "제1특이점 사룡백년전쟁 오를레앙": which chapter it is, and its name */
const chapterName = (name) => /^(Lostbelt No\S+|\S*(?:특이점|평행세계)\S*) (.+)$/.exec(name)?.slice(1) ?? ["메인 스토리", name];
const EFFORTS = { quick: "빠르게", normal: "보통", thorough: "꼼꼼하게" };

const memberSheet = (m) => () => {
  const title = h("h2", {}, m.label);
  openSheet(title, h("div", { class: "who" }, servantArt(m), h("div", {}, title, h("p", {}, className(m.class_name)), stars(m.rarity))),
    facts([["자리", m.position === "front" ? "선발" : "후열"], ["개념예장", m.ce ? `${m.ce.label}${m.ce.mlb ? " (풀돌)" : ""}` : "없음"],
      ["보구", `${m.np_level}단계`], ["스킬", SKILL(m.skill_levels, m.locked_skills)]]));
};
/** The whole party as the game shows it: who starts, then who follows, each with the craft essence below */
const deckView = (party) => h("div", { class: "deck" }, [["선발", (m) => m.position === "front"], ["후열", (m) => m.position !== "front"]].map(([name, isHere]) =>
  h("section", {}, h("h3", {}, name), h("ol", {}, party.map((m, i) => isHere(m) && h("li", { style: `--n: ${i}` },
    h("button", { type: "button", class: "card", onclick: memberSheet(m) }, servantArt(m), m.friend && h("span", { class: "friend" }, "프렌드"),
      h("span", { class: `essence m${m.ce?.rarity ?? 0}` }, m.ce?.face && picture(m.ce), m.ce?.mlb && h("i", {}, "풀돌")),
      h("strong", {}, m.label), h("small", {}, m.ce?.label ?? "예장 없음"))))))));

/** Calls `step` for every frame with how much of the way is done, from 0 to 1 */
function climb(node, step) {
  const start = performance.now(), frame = (now) => {
    const part = Math.min(Math.max(now - start, 0) / 700, 1);
    step(1 - (1 - part) ** 3);
    if (part < 1) requestAnimationFrame(frame);
    else node.removeAttribute("aria-busy");
  };
  node.setAttribute("aria-busy", "true"); // nobody wants to hear every number on the way
  step(0);
  requestAnimationFrame(frame);
}

/** The expected share of wins, or what else `text` says, inside of a ring of 100 marks. `isNew`: it climbs there */
function gauge(label, share, text, isNew = false) {
  const marks = (from, to) => Array.from({ length: to - from }, (_, i) => {
    const a = ((from + i) / 100) * 2 * Math.PI - Math.PI / 2, x = Math.cos(a), y = Math.sin(a), inner = (from + i) % 5 ? 72 : 67.5;
    return `M${(115 + 80 * x).toFixed(1)} ${(86 + 80 * y).toFixed(1)}L${(115 + inner * x).toFixed(1)} ${(86 + inner * y).toFixed(1)}`;
  }).join("");
  const unlit = h("path", { class: "unlit" }), lit = h("path", { class: "lit" }), number = h("b", {}, text);
  const light = (part) => {
    const count = Math.round((share ?? 0) * part * 100);
    unlit.setAttribute("d", marks(count, 100));
    lit.setAttribute("d", marks(0, count));
  };
  light(1);
  const view = h("div", { class: "gauge", role: "status" }, h("svg", { viewBox: "0 0 230 172", "aria-hidden": "true" }, unlit, lit), h("small", {}, label), number);
  if (isNew && !isStill()) {
    const digits = number.firstChild, end = Number(digits.data);
    climb(view, (part) => { light(part); digits.data = Math.round(end * part); });
  }
  return view;
}

const upgradeRow = (u, effect) => h("div", { class: "row" }, face(u),
  h("span", { class: "what" }, u.label, h("small", {}, upgradeText(u)), h("small", {}, effect)));
const STEPS = { FIGHT: "지금 싸우기", FARM_EMBER: "종화 모으기", FARM_QP: "QP 모으기", FARM_MAT: "재료 모으기" };
const RAISE = (s) => (s.action === "SKILL_UP" ? "스킬 올리기" : s.ascend ? "영기재림" : "레벨 올리기");

/** What Trismegistus would do next. It is only told, and nothing in the game is changed by it. */
const stepRow = (s) => s && [h("h2", { class: "ribbon" }, "다음 할 일"), STEPS[s.action] ? h("div", { class: "row" }, what(STEPS[s.action]))
  : h("div", { class: "row" }, face(s),
    what(`${s.label} ${RAISE(s)}`, s.gain >= 0.01 ? `끝까지 키우면 시바의 예상 승률이 ${percent(s.gain)}p 오릅니다` : "시바의 예상 승률은 거의 그대로입니다"))];
const NO_UPGRADES = "한 명만 키워서 달라지는 경우는 찾지 못했습니다.";
const costLine = (r) => (r.cost ? h("span", { class: "hint" }, "코스트 ", h("span", { class: "roman" }, r.max_cost ? `${r.cost} / ${r.max_cost}` : r.cost)) : null);
const costHint = (r) => r.cost && !r.max_cost && h("p", { class: "hint" }, "코스트의 한도는 파티를 넣을 때 게임에서 확인합니다");

/** Puts the recommended party into the game. On the phone the button over the game does it, so there it only waits here. */
function putRow({ put, result }, onput, again) {
  const own = result.best_party.filter((m) => !m.friend);
  const note = `지금 파티 ${put.party}에 있는 편성은 지워집니다. ${own.length > 5 ? `서포트가 함께 가서 마지막 ${own.at(-1).label} 자리는 빠집니다. ` : ""}`
    + "자리는 설정에서 바꿉니다";
  return [h("div", { class: "action" },
    h("button", { type: "button", class: "small", disabled: put.running, onclick: attempt(async () => onput(await api("mock/party", {}))) }, `파티 ${put.party}에 넣기`), again),
  h("p", { class: "hint", role: "status" }, put.status || note)];
}

/** What the party model expects on the phone, where nothing is fought, or how the fights on the PC went. `put`: what goes on
 *  from here. `isNew`: it was just worked out, so the cards are dealt. */
function resultView(r, quest, put, isNew) {
  if (r.error) return h("div", {}, group(null, h("div", { class: "empty", role: "status" }, h("strong", {}, "모의전을 끝내지 못했습니다"), h("p", {}, r.error)), put));
  const fight = r.decision === "FIGHT", rate = fight ? r.win_rate : r.current_win_rate, progress = fight ? r.avg_progress : r.current_progress;
  const won = (share) => Math.round(share * r.battles), wins = (share) => `${r.battles}판 중 ${won(share)}판 승리`; // a few battles are no percentage
  const effect = (u) => (!r.estimate ? (u.delta_win_rate ? `키우면 ${wins(u.projected_win_rate)}` : `적 HP를 ${percent(u.delta_progress)} 더 깎음`)
    : percent(u.projected_win_rate) === percent(rate) ? "승률은 비슷하지만 더 잘 싸웁니다" : `키우면 예상 승률 ${percent(u.projected_win_rate)}`);
  return h("div", { class: isNew ? "dealt" : "" },
    h("section", { class: "plate" },
      h("div", { class: "verdict" },
        r.estimate ? gauge("예상 승률", rate, [Math.round(rate * 100), h("i", {}, "%")], isNew) : gauge("이긴 판", rate, [won(rate), h("i", {}, ` / ${r.battles}`)], isNew),
        h("div", {}, h("strong", {}, fight ? "해 볼 만합니다" : "먼저 키우세요"), costLine(r),
          !r.estimate && h("p", { class: "hint" }, `적 HP를 평균 ${percent(progress)} 깎았습니다${fight && r.avg_turns ? `. 평균 ${r.avg_turns}턴` : ""}`))),
      deckView(r.best_party),
      put,
      costHint(r),
      r.unknown ? h("p", { class: "hint" }, `새 서번트 ${r.unknown}기는 아직 몰라서 뺐습니다`) : null),
    r.next_step && group(null, stepRow(r.next_step)),
    !fight && group("먼저 키울 서번트", r.upgrade_plan.length ? r.upgrade_plan.map((u) => upgradeRow(u, effect(u)))
      : h("p", { class: "hint" }, `${NO_UPGRADES} ${r.estimate ? "여러 명을 함께 키우거나 앞선 전투부터 하세요." : "더 꼼꼼하게 다시 해 보거나 다른 전투를 먼저 도전하세요."}`)));
}

function upgradeText(u) {
  const parts = [], change = (name, from, to) => String(from) !== String(to) && parts.push(`${name} ${from} → ${to}`);
  change("Lv.", u.from_level, u.to_level);
  change("스킬", u.from_skill_levels.join("/"), u.to_skill_levels.join("/"));
  change("어펜드 2번", u.from_append2, u.to_append2);
  if (u.grails) parts.push(`성배 ${u.grails}개`);
  return parts.join(" · ");
}

async function mockScreen(view) {
  const [first, { wars }] = await Promise.all([api("mock"), battles.get()]);
  let state = first;
  const find = (key) => state.quests.find((q) => q.key === key) ?? wars.flatMap((w) => w.battles).find((b) => b.key === key);
  const warOf = (key) => wars.find((w) => w.battles.some((b) => b.key === key));
  plan.quest ??= state.quest || state.quests[0].key;
  const about = h("div"), result = h("div"), stand = h("div", { class: "stage" });
  const chapterText = h("span", { class: "what" }), year = h("span", { class: "roman" }), battleText = h("span", { class: "what" }), level = h("small");
  const go = h("button", { type: "button" });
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

  const aboutBoss = (q) => [q.notes, `유리한 클래스: ${q.classes.map(className).join(", ")}`, q.order_change ? null : "오더 체인지를 쓸 수 없습니다",
    q.left_out && `모의전에 없는 것: ${q.left_out}. 실제는 더 어렵습니다`];
  const aboutBattle = (b) => [b.guest && "이야기의 서번트가 함께 싸우는데, 모의전에서는 빼고 봅니다",
    b.restricted && "데려갈 수 있는 서번트나 서포트가 정해진 전투라 추천 파티를 그대로 못 쓸 수 있습니다"];

  const effort = state.estimate ? null : h("div", { class: "row stack" }, what("계산", "꼼꼼할수록 오래 걸립니다"),
    chips({ label: "계산", picked: plan.effort, onpick: (v) => { plan.effort = v; }, options: Object.entries(EFFORTS).map(([value, label]) => ({ value, label })) }));

  function show(waiting = false) {
    const quest = find(plan.quest), war = warOf(plan.quest), when = YEARS[war?.id], [part, name] = war ? chapterName(war.name) : ["챕터 보스", quest.chapter];
    chapterText.replaceChildren(h("small", {}, part), h("strong", {}, name));
    year.replaceChildren(...(when ? [h("small", {}, `${when.slice(0, 4)} `), when.slice(5)] : []));
    battleText.textContent = quest.title;
    level.textContent = quest.level ? `추천 레벨 ${quest.level}` : "";
    about.replaceChildren(...(quest.classes ? aboutBoss(quest) : aboutBattle(quest)).filter(Boolean).map((text) => h("p", { class: "hint" }, text)));
    select.disabled = chapter.disabled = state.running || waiting;
    const isDone = !state.running && state.result && state.quest === plan.quest;
    go.disabled = waiting;
    go.textContent = waiting ? "파티 고르는 중" : state.running ? "모의전 그만하기" : isDone ? (state.estimate ? "다시 추천받기" : "다시 싸워 보기") : state.estimate ? "파티 추천받기" : "모의전 시작";
    go.className = isDone ? "small quiet" : state.running ? "go stop" : "go";
    const stamp = JSON.stringify([state.running, isDone && [state.result, state.put], plan.quest, waiting]);
    if (stamp === shown) return;
    shown = stamp;
    const isNew = isDone && !waiting && plan.isAwaited;
    plan.isAwaited = waiting || state.running;
    const fought = isDone && resultView(state.result, quest, state.result.best_party ? putRow(state, (now) => { state = now; show(); }, go) : h("div", { class: "action" }, go), isNew);
    stand.replaceChildren(...(fought ? [] : [gauge(state.running ? "싸워 보는 중" : state.estimate ? "예상 승률" : "모의전", 0, "?"),
      group(null, h("p", { class: "empty", role: "status" }, state.running ? "덱을 바꿔 가며 싸워 보고 있습니다. 이 화면을 떠나도 계속됩니다"
        : state.estimate ? "내 서번트 중에서 누구를 데려갈지 시바가 고릅니다" : "내 서번트로 이 전투를 미리 싸워 봅니다"), effort, h("div", { class: "action" }, go))]));
    result.replaceChildren(...(fought ? [fought] : []));
  }
  go.addEventListener("click", attempt(async () => {
    const wasRunning = state.running;
    if (!wasRunning) show(true);
    try {
      state = wasRunning ? await api("mock/stop", {}) : await api("mock", { quest: plan.quest, effort: plan.effort });
    } catch (error) {
      plan.isAwaited = false;
      throw error;
    } finally { show(); }
  }));
  view.replaceChildren(top_("모의전"),
    h("div", { class: "veil bare" }, h("label", { class: "pick" }, chapterText, year, chapter), h("label", { class: "pick" }, battleText, level, select), about),
    stand, result);
  show();
  return { every: () => (state.running || state.put.running ? 2000 : state.put.asked ? 4000 : 0), refresh: async () => { state = await api("mock"); show(); } };
}

// -- 3. FGA ------------------------------------------------------------------------------------
/** What was brought over: a table of the lines like "name: value", and the others as they are */
function cameView(text) {
  const lines = text.split("\n").map((line) => line.split(": ")), rows = lines.filter((l) => l.length === 2);
  return h("div", { role: "status" }, lines.filter((l) => l.length !== 2).map((l) => h("p", {}, l.join(": "))), rows.length > 0 && facts(rows));
}

/** The functions of FGA itself, and how to bring over what was made in an FGA that is on the phone already. */
let sought = "", scrolledTo = null; // stay while the screen is drawn again

async function fgaScreen(view) {
  const state = await api("fga"), { scripts } = state;
  const act = (key) => attempt(async () => { sheet.close(); await api("action", { key }); });
  const chip = (label, onclick, isFirst) => h("button", { type: "button", class: isFirst ? "chip first" : "chip", onclick }, label);
  const row = (s) => h("li", {}, h("button", { type: "button", class: "row script", "data-id": s.id, onclick: attempt(() => api("fga/open", { id: s.id })) },
    h("span", { class: "what" }, s.server && h("i", {}, s.server), s.name, s.note && h("small", {}, s.note),
      s.missing && h("small", { class: "notice" }, `서포트 사진 없음: ${s.missing}`)),
    s.materials.length > 0 && h("span", { class: "drops" }, s.materials.map((m) => h("img", { src: `api/material/${m.key}.png`, alt: m.name, loading: "lazy", decoding: "async" })))));

  function guide(now) {
    const title = h("h2", {}, "쓰던 FGA에서 가져오기");
    const step = (n, label, summary, end) => h("li", { class: "row" }, h("span", { class: "roman", "aria-hidden": "true" }, n), what(label, summary), end);
    openSheet(title, title, h("ol", { class: "steps" },
      step(1, "FGA에서 모두 내보내기", "FGA 아래쪽의 ‘오토 스킬’에서 ⋮를 누르고 ‘모두 내보내기’를 고르세요. 폴더는 FGA가 쓰는 폴더로 고르세요"),
      step(2, "그 폴더를 여기서 고르기", "배틀 스크립트와 서포트 사진(서번트, 예장, 친구)을 한 번에 등록합니다. 이미 있는 것은 그대로 둡니다",
        h("button", { type: "button", class: "small", disabled: now.busy, onclick: act("fga_import") }, "폴더 고르기")),
      step(3, "FGA의 접근성 끄기", "두 앱이 함께 켜져 있으면 터치가 서로 취소됩니다", now.fgaOn ? turnOff() : h("span", { class: "done" }, "꺼짐")),
      step(4, "나머지 설정 맞추기", "FGA가 내보내지 않는 것들입니다. 대기 시간과 화면 인식은 ‘더 보기’의 ‘FGA 설정’에서, 사과는 전투를 시작할 때 고르세요")));
  }
  let guided; // what the guide shows
  const turnOff = () => h("button", { type: "button", class: "small quiet", onclick: attempt(() => api("step", { key: "accessibility" })) }, "끄러 가기");

  function more() {
    const title = h("h2", {}, "더 보기");
    const to = (label, summary, key) => h("button", { type: "button", class: "row", onclick: act(key) }, what(label, summary));
    openSheet(title, title, to("FGA 설정", "게임 서버, 화면 인식, 언어, Shizuku", "fga_settings"),
      to("여러 개 지우기, 내보내기", "FGA의 목록에서 길게 눌러 고릅니다", "fga_scripts"), to("도움말", "FGA 위키의 문제 해결 문서", "fga_help"));
  }

  const list = h("ul", { class: "scripts" }), none = h("p", { class: "empty", role: "status" });
  function show() {
    const wanted = sought.trim().toLowerCase();
    const found = scripts.filter((s) => `${s.name}\n${s.notes}`.toLowerCase().includes(wanted));
    list.replaceChildren(...found.map(row));
    none.hidden = found.length > 0;
    none.textContent = typeset(scripts.length ? "찾는 스크립트가 없습니다" : state.busy ? "" : "아직 없습니다. 새로 만들거나 쓰던 FGA에서 가져오세요");
  }
  // Fewer can be seen at a glance
  const search = scripts.length > 8 && h("input", { type: "search", class: "search", placeholder: "이름, 메모로 찾기", "aria-label": "배틀 스크립트 찾기", value: sought,
    enterKeyHint: "search", oninput: () => { sought = search.value; show(); }, onkeydown: (e) => { if (e.key === "Enter") search.blur(); } });
  if (!search) sought = "";
  show();

  view.replaceChildren(top_("FGA"), group("배틀 스크립트",
    h("div", { class: "chips" }, chip("새로 만들기", attempt(() => api("fga/new", {})), true), chip("가져오기", () => { guided = state; guide(state); }), chip("더 보기", more)),
    state.fgaOn && h("div", { class: "row" }, h("span", { class: "what notice" }, "FGA의 접근성이 켜져 있습니다", h("small", {}, "두 앱이 함께 켜져 있으면 터치가 서로 취소됩니다")), turnOff()),
    state.busy ? h("p", { class: "came", role: "status" }, "가져오는 중입니다") : state.result && h("div", { class: "came" }, cameView(state.result),
      h("button", { type: "button", "aria-label": "가져온 결과 닫기", onclick: attempt(async (e) => { const came = e.currentTarget.parentNode; await api("fga/seen", {}); state.result = null; came.remove(); }) }, "×")),
    search, list, none));
  return {
    // The one that was just edited, which may be far down. Only once
    shown: () => {
      if (state.opened === scrolledTo) return;
      scrolledTo = state.opened;
      view.querySelector(`[data-id="${CSS.escape(state.opened ?? "")}"]`)?.scrollIntoView({ block: "center" });
    },
    every: () => (state.busy ? 800 : 3000),
    refresh: async () => {
      const mine = turn, now = await api("fga", {});
      const isSame = (before, ...names) => names.every((name) => now[name] === before[name]);
      // Every script of an import would draw all of it again
      if (mine !== turn || isSame(state, "busy", "fgaOn", "imports", ...(state.busy ? [] : ["mark"]))) return;
      if (sheet.open) { // it would be closed. The guide can go on, and the rest follows later
        if (guided && sheet.querySelector(".steps") && !isSame(guided, "busy", "fgaOn")) {
          const at = sheet.firstChild.scrollTop;
          guide(guided = now);
          sheet.firstChild.scrollTop = at;
        }
        return;
      }
      const at = scrollY, caret = document.activeElement === search ? search.selectionStart : null;
      await open();
      if (mine + 1 !== turn) return; // another tab was opened meanwhile
      scrollTo(0, at);
      const next = caret !== null && screen.querySelector(".search");
      if (next) { next.focus({ preventScroll: true }); next.setSelectionRange(caret, caret); }
    },
  };
}

// -- 4. settings --------------------------------------------------------------------------------
let advancedOpen = false;

function logSheet({ lines }) {
  const title = h("h2", {}, "실행 기록");
  const log = h("ul", { class: "log" }, lines.map((line) => h("li", {
    class: /error|실패|\[!\]/i.test(line) ? "bad" : /^\$|^\[대시보드\]/.test(line) ? "end" : "" }, line)));
  openSheet(title, title, lines.length ? log : h("p", { class: "empty" }, "아직 실행한 것이 없습니다"));
  log.scrollTop = log.scrollHeight;
}

async function settingsScreen(view) {
  const { groups } = await api("settings");
  const at = (place) => groups.filter((g) => g.place === place).map((g) => group(g.title, g.items.map(settingRow)));
  view.replaceChildren(top_("설정"),
    h("div", { class: "columns" }, at("app")),
    h("details", { class: "advanced", open: advancedOpen, ontoggle: (e) => { advancedOpen = e.target.open; } },
      h("summary", { class: "plate bare" }, h("span", { class: "what" }, "고급", h("small", {},
        [...groups.filter((g) => g.place === "advanced").map((g) => g.title), "실행 기록"].join(", ")))),
      h("div", { class: "columns" }, at("advanced"),
        group("문제 찾기", h("button", { type: "button", class: "row", onclick: attempt(async () => logSheet(await api("state"))) },
          what("실행 기록", "라플라스가 남긴 마지막 기록 120줄"))))));
  return {};
}

// -- frame --------------------------------------------------------------------------------------
// The globe of the account, and the summoning circles of the settings. They go on turning from where they were when the screen
// is opened again
const TURNING = {
  "under-lens": ["lens", ["marks", "wide-back", "narrow-back", "globe", "narrow-front", "wide-front"]],
  "under-circles": ["circles", ["great", "heart", "left", "right"]],
};
const turning = ([name, parts]) => h("div", { class: name, "aria-hidden": "true", style: `--since: -${performance.now() | 0}ms` },
  parts.map((part) => h("i", { class: part })));

const SCREENS = { account: ["내 계정", accountScreen], mock: ["모의전", mockScreen], fga: ["FGA", fgaScreen], settings: ["설정", settingsScreen] };
let turn = 0, current = {}, opened = "";

async function open() {
  const name = location.hash.slice(1) in SCREENS ? location.hash.slice(1) : "account", mine = ++turn;
  if (sheet.open) sheet.close();
  document.querySelectorAll(".tabs a").forEach((a) => (a.hash === `#${name}` ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  const view = h("div", { class: { account: "under-lens", settings: "under-circles" }[name] ?? "" }), [title, fillScreen] = SCREENS[name];
  let live = {};
  // Something has to happen on a tap. What is there already can stay until there is something new
  const waiting = setTimeout(() => {
    if (mine === turn && opened && name !== opened) screen.replaceChildren(h("div", { class: view.className }, top_(title), group(null, h("p", { class: "empty", role: "status" }, "불러오는 중입니다"))));
  }, 120);
  try {
    live = await fillScreen(view);
  } catch (error) {
    view.className = "";
    view.replaceChildren(top_("열지 못했습니다"), group(null, h("p", { class: "notice", role: "alert" }, error.message),
      h("div", { class: "action" }, h("button", { type: "button", class: "go", onclick: open }, "다시 시도"))));
  } finally { clearTimeout(waiting); }
  if (mine !== turn) return; // another tab was opened meanwhile
  current = live;
  opened = name;
  if (TURNING[view.className]) view.prepend(turning(TURNING[view.className]));
  screen.replaceChildren(view);
  scrollTo(0, 0);
  live.shown?.();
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
window.laplaceShows = (name) => { if (location.hash === `#${name}`) open(); else location.hash = `#${name}`; };
window.laplaceTells = (text) => { say(text); open(); };
window.laplaceBack = () => {
  if (sheet.open) sheet.close();
  else if (!["", "#account"].includes(location.hash)) location.hash = "#account";
  else return false;
  return true;
};
window.laplaceEdges = (...edges) => ["top", "right", "bottom", "left"].forEach((side, i) =>
  document.documentElement.style.setProperty(`--edge-${side}`, `${edges[i]}px`));

// What scrolls by must not mix with the clock of the phone
addEventListener("scroll", () => document.body.classList.toggle("scrolled", scrollY > 6), { passive: true });
addEventListener("hashchange", open);

/** Takes the cover off when all of the first screen has been drawn behind it, so that it comes at once and not piece by piece. */
async function uncover() {
  const cover = $("cover"), frame = () => new Promise(requestAnimationFrame), last = performance.now() + 2000;
  const isThere = (img) => img.complete || img.getBoundingClientRect().top > innerHeight;
  await Promise.race([document.fonts.ready, new Promise((done) => setTimeout(done, 1000))]);
  // The pictures of the style sheet come without a word, so it is over when a few frames bring nothing more
  for (let calm = 0, before = -1; calm < 3 && performance.now() < last;) {
    await frame();
    const now = performance.getEntriesByType("resource").length;
    calm = now === before && [...screen.querySelectorAll("img")].every(isThere) ? calm + 1 : 0;
    before = now;
  }
  document.documentElement.classList.remove("covered");
  cover.classList.add("done");
  setTimeout(() => cover.remove(), 400);
}

try { await open(); } finally { uncover(); }
// Only now, because nothing moves on its own before
api("settings").then(({ groups }) => letMove(groups.flatMap((g) => g.items).find((i) => i.key === "animations")?.value ?? true), () => {});
