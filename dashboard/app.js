// Social: the drafted posts by project and account, from the week written by the model to publication.
// Approval stays in the approval hub or the terminal. Routes: #/ home, #/projects, #/project/<id>, #/accounts, #/account/<id>, #/posts?status=&project=&account=
"use strict";
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

// One colour per role: orange = you must act, blue = on its way, green = done, red = error, grey = idle.
const STATUS = {
  review: ["warn", "To review", "Waiting for your approval in the review queue"],
  approved: ["run", "Approved", "Goes out at its slot: into Buffer, or typed into X by Browsie"],
  to_click: ["warn", "Click Post", "Typed in by Browsie: click the button there yourself"],
  scheduled: ["run", "Scheduled", "In Buffer, posts on its own at this time"],
  paused: ["idle", "Paused", "Draft in Buffer, will not post on its own"],
  published: ["ok", "Published", "Posted"],
  failed: ["bad", "Failed", "Buffer could not post it"],
  rejected: ["idle", "Rejected", "Rejected in the review queue, will not be posted"],
  replaced: ["idle", "Replaced", "Older version of a rewritten post: stays a draft in Buffer, will not post"],
  written: ["idle", "Written", "Written, no draft found in the review queue"],
  missing: ["bad", "Not in Buffer", "Sent to Buffer, but Buffer no longer has it (deleted there?)"],
};
const onX = a => a.via === "browsie" || a.via === "x-api";
const FORMAT = {carousel: "Carousel", video: "Video", text: "Text post", image: "Image post", meme: "Meme"};
const SHOW = [["upcoming", "Upcoming"], ["needs", "Needs you"], ["published", "Published"], ["paused", "Paused"], ["all", "All"]];
const NEEDS = ["review", "to_click", "failed", "missing"];   // the one definition of "Needs you" for posts
const OVER = ["published", "rejected", "replaced", "paused"];   // nothing left to go out
const open = new Set();   // folds opened on Home, kept across re-renders
const SERVICE = {linkedin: "LinkedIn", instagram: "Instagram", facebook: "Facebook", twitter: "X", tiktok: "TikTok", youtube: "YouTube", threads: "Threads"};
const DAYS = {mon: "Mon", tue: "Tue", wed: "Wed", thu: "Thu", fri: "Fri", sat: "Sat", sun: "Sun"};
const ICON = {
  overview: '<path d="M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z"/>',
  projects: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  accounts: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0M16 4.5a3.5 3.5 0 0 1 0 7M18 14a6 6 0 0 1 3.5 6"/>',
  posts: '<path d="M22 2 11 13M22 2l-7 20-4-9-9-4z"/>',
};

let DATA = null;
const PARIS = {timeZone: "Europe/Paris"};
const fmtDue = iso => iso ? new Date(iso).toLocaleString("en-GB", {...PARIS, weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}) : "No date";
const fmtDay = iso => iso ? new Date(iso).toLocaleDateString("en-GB", {...PARIS, day: "numeric", month: "short", year: "numeric"}) : "Never";
const weekOf = iso => { const d = new Date(new Date(iso).toLocaleString("en-US", PARIS)); d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); d.setHours(12); return d.toISOString().slice(0, 10); };
const ago = iso => { const s = (Date.now() - new Date(iso)) / 1000; return s < 90 ? "just now" : s < 3600 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`; };
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const proj = id => DATA.projects.find(p => p.id === id) || {id, name: id, color: "#8e8e93", accounts: []};
const acct = id => DATA.accounts.find(a => a.id === id) || {id, name: "Unknown account", project: "other"};
const dot = p => `<span class="pdot" style="background:${esc(p.color)}"></span>`;
const avatar = (a, size = 28) => a.avatar ? `<img class="av" src="${esc(a.avatar)}" alt="" width="${size}" height="${size}" loading="lazy">` : `<span class="av ini" style="width:${size}px;height:${size}px">${esc((a.name || "?")[0])}</span>`;
const slotsTxt = a => a.slots?.length ? a.slots.map(([d, h]) => `${DAYS[d] || d} ${h}`).join(", ") : "";

/* ---------- routing ---------- */
function route() {
  const [path, qs] = location.hash.replace(/^#\/?/, "").split("?");
  const [view, id] = path.split("/").map(decodeURIComponent);
  return {view: view || "", id, q: Object.fromEntries(new URLSearchParams(qs || ""))};
}
const href = (view, q = {}, id) => `#/${view}${id ? "/" + encodeURIComponent(id) : ""}${Object.keys(q).length ? "?" + new URLSearchParams(Object.entries(q).filter(([, v]) => v)) : ""}`;

/* ---------- pieces ---------- */
function stats(posts, accounts) {
  const n = s => posts.filter(p => p.status === s).length;
  const now = new Date().toISOString(), week = new Date(Date.now() - 7 * 864e5).toISOString();
  const next = posts.filter(p => p.status === "scheduled" && p.due && p.due >= now).sort((x, y) => x.due.localeCompare(y.due))[0];
  const buf = accounts.filter(a => a.free_slots);   // X accounts go through Browsie, not Buffer
  const used = buf.reduce((s, a) => s + a.scheduled, 0), cap = buf.reduce((s, a) => s + a.free_slots, 0);
  return {needs: posts.filter(p => NEEDS.includes(p.status)).length, sched: n("scheduled") + n("approved"), failed: n("failed"), next, nbuf: buf.length,
    pub7: posts.filter(p => p.status === "published" && p.due >= week).length, pub: n("published"), used, cap};
}

function tiles(posts, accounts, scope = {}) {
  const s = stats(posts, accounts);
  const t = (label, num, cls, sub, to) => `<a class="tile ${cls}" href="${to}"><span class="t-lab">${label}</span><span class="t-num">${num}</span><span class="t-sub">${sub || "&nbsp;"}</span></a>`;
  return `<div class="tiles">
    ${scope.project || scope.account ? (s.needs ? t("Needs you", s.needs, "warn act", "Approve, click or fix", href("posts", {...scope, status: "needs"})) : "") : ""}
    ${t("Scheduled", s.sched, "run", s.next ? `Next: ${fmtDue(s.next.due)}` : "Nothing coming up", href("posts", {...scope, status: "upcoming"}))}
    ${t("Published (7 d)", s.pub7, "ok", `${s.pub} in total`, href("posts", {...scope, status: "published"}))}
    ${s.cap ? t("Buffer slots", `${s.used}<small> / ${s.cap}</small>`, s.used >= s.cap ? "bad" : "", `<span title="${plural(s.nbuf, "account")}, 10 each (free plan)">${plural(s.nbuf, "account")} × 10</span>`, href("accounts")) : ""}
  </div>`;
}

function alertsBlock(alerts) {
  if (!alerts.length) return DATA.errors?.length ? `<div class="empty soft">Could not check everything: see the message above.</div>`
    : `<div class="okbox" title="No failed post, no draft waiting, every running automation has its week scheduled.">Nothing needs you</div>`;
  return `<div class="card list">${alerts.map(x => `<div class="alert"><span class="sev ${x.sev}"></span><div><b>${esc(x.text)}</b><div class="muted small">${esc(x.fix || "")}</div></div>
    ${x.link ? `<a class="btn mini" href="${esc(x.link)}" target="_blank" rel="noopener">${esc(x.act || "Open")}</a>` : `<a class="btn mini" href="${href("account", {}, x.account)}">Open</a>`}</div>`).join("")}</div>`;
}

const autoPill = (auto, paused, title = "") => !auto ? `<span class="pill idle">Manual</span>`
  : paused ? `<span class="pill idle" title="Automation paused: nothing is written or sent. ${esc(title)}">Paused</span>`
  : `<span class="pill ok" title="${esc(title)}">Automated</span>`;

function accountsTable(accounts) {
  if (!accounts.length) return `<div class="empty soft">No account in this project yet. Connect it in Buffer, then add its channel to projects.json.</div>`;
  return `<div class="card table"><table><thead><tr><th>Account</th><th class="hide-s">Automation</th><th class="num">Scheduled</th><th class="hide-s">Next post</th><th class="hide-s">Last published</th></tr></thead><tbody>
  ${accounts.map(a => `<tr data-go="${href("account", {}, a.id)}" tabindex="0">
    <td><a class="acc" href="${href("account", {}, a.id)}">${avatar(a)}<span><b>${esc(a.name)}</b><span class="muted small">${SERVICE[a.service] || a.service}${a.type ? ` ${esc(a.type)}` : ""}, ${esc(proj(a.project).name)}</span></span></a></td>
    <td class="hide-s">${a.disconnected ? `<span class="pill bad">Disconnected</span>` : autoPill(a.automated, a.paused, slotsTxt(a))}</td>
    <td class="num">${a.scheduled}${a.free_slots ? `<span class="muted"> / ${a.free_slots}</span>` : ""}</td>
    <td class="hide-s">${a.next_due ? esc(fmtDue(a.next_due)) : `<span class="muted">Nothing</span>`}</td>
    <td class="hide-s">${esc(fmtDay(a.last_published))}</td></tr>`).join("")}</tbody></table></div>`;
}

function postCard(p, showAccount = true) {
  const [cls, label, hint] = STATUS[p.status] || STATUS.written;
  const a = acct(p.account);
  const vis = p.video && !p.cover ? `<video src="${esc(p.video)}#t=1" preload="metadata" muted playsinline aria-label="Video preview"></video><span class="play" aria-hidden="true"><svg class="i" viewBox="0 0 24 24"><path d="M7 5l12 7-12 7z"/></svg></span>`
    : p.cover ? `<img src="${esc(p.cover)}" alt="" loading="lazy">` : `<div class="novis">${FORMAT[p.format] || "Post"}<br><small>no visual</small></div>`;
  const [head, ...rest] = (p.text || "").split("\n");
  const acts = [];
  if (p.file) acts.push(`<a class="btn mini" href="${esc(p.file)}" target="_blank" rel="noopener">Open ${p.format === "carousel" ? "PDF" : p.format === "video" ? "video" : "image"}</a>`);
  if (p.status === "review") acts.push(`<a class="btn mini" href="${esc(DATA.links.review)}" target="_blank" rel="noopener">Review</a>`);
  if (p.status === "to_click") acts.push(`<a class="btn mini" href="${esc(DATA.links.agents)}" target="_blank" rel="noopener">Click ${esc(p.click || "Post")} in Browsie${p.task ? ` (#${p.task})` : ""}</a>`);
  if (onX(a) && p.status === "published" && !p.cast_only) acts.push(`<a class="btn mini" href="https://x.com/${esc(a.handle)}" target="_blank" rel="noopener">Open on X</a>`);
  if (!onX(a) && ["scheduled", "paused", "failed", "published"].includes(p.status)) acts.push(`<a class="btn mini" href="${esc(DATA.links.buffer)}" target="_blank" rel="noopener">Open Buffer</a>`);
  const late = p.due && new Date(p.due) < new Date() && !["published", "rejected", "replaced"].includes(p.status);
  return `<article class="post ${cls}">
    <a class="vis" ${p.file ? `href="${esc(p.file)}" target="_blank" rel="noopener"` : ""} aria-label="Open the visual">${vis}</a>
    <div class="body">
      <div class="meta"><b class="when${late ? " late" : ""}">${esc(fmtDue(p.due))}</b>
        <span class="pill ${cls}" title="${esc(hint)}">${p.status === "to_click" && p.click ? `Click ${esc(p.click)}` : label}</span><span class="pill kind">${FORMAT[p.format] || esc(p.format)}</span>
        ${p.edited ? `<span class="pill kind" title="You changed the text in the review queue">Edited</span>` : ""}</div>
      ${showAccount ? `<a class="by" href="${href("account", {}, a.id)}">${avatar(a, 18)}<span>${esc(a.name)}<span class="muted">, ${esc(proj(p.project).name)}</span></span></a>` : ""}
      ${p.title || p.topic ? `<div class="topic">${esc(p.title || p.topic)}</div>` : ""}
      ${p.error ? `<div class="err" role="alert">${onX(a) ? "" : "Buffer: "}${esc(p.error)}</div>` : ""}
      <p class="hook">${esc(head)}</p>
      ${rest.join("\n").trim() ? `<details class="full"><summary>Full text<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg></summary><div class="txt">${esc(rest.join("\n").trim())}</div></details>` : ""}
      <div class="acts">${acts.join("")}</div>
    </div></article>`;
}

function filterPosts(posts, status) {
  if (status === "needs") return posts.filter(p => NEEDS.includes(p.status));
  if (status === "paused") return posts.filter(p => p.status === "paused");
  if (status === "published") return posts.filter(p => p.status === "published");
  if (status === "all") return posts;
  return posts.filter(p => !OVER.includes(p.status));
}

function postList(posts, status, base, showAccount = true) {
  if (status === "review") status = "needs";   // old bookmarks
  if (!SHOW.some(([v]) => v === status)) status = "upcoming";
  const list = filterPosts(posts, status).slice().sort((x, y) => status === "published" || status === "all" ? (y.due || "").localeCompare(x.due || "") : (x.due || "").localeCompare(y.due || ""));
  const groups = new Map();
  list.forEach(p => { const k = p.due ? weekOf(p.due) : "none"; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(p); });
  const empty = {upcoming: "Nothing coming up.", needs: "Nothing needs you.", paused: "No paused post.", published: "Nothing published yet.", all: "No post yet."}[status];
  return `<div class="filters"><div class="seg" role="group" aria-label="Show">${SHOW.map(([v, l]) => `<a class="segb${status === v ? " on" : ""}" href="${base({status: v})}">${l}<span class="n">${filterPosts(posts, v).length}</span></a>`).join("")}</div>
    <span class="cnt">${plural(list.length, "post")}</span></div>
  ${list.length ? [...groups].map(([k, ps]) => `<section class="week"><h3>${k === "none" ? "No date" : `Week of ${fmtDay(k)}`}<span class="n">${ps.length}</span></h3>${ps.map(p => postCard(p, showAccount)).join("")}</section>`).join("")
    : `<div class="empty">${esc(empty)}${status !== "all" ? ` <a class="btn" href="${base({status: "all"})}">Show all posts</a>` : ""}</div>`}`;
}

/* ---------- views ---------- */
const fold = (id, title, n, body) => `<details class="fold" data-fold="${id}"${open.has(id) ? " open" : ""}><summary><h2>${title} <span class="n">${n}</span></h2><svg class="i fold-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg></summary>${body}</details>`;

function vueHome() {
  const up = DATA.posts.filter(p => p.due && p.due >= new Date().toISOString() && !OVER.includes(p.status))
    .sort((x, y) => x.due.localeCompare(y.due)).slice(0, 6);
  return `<div class="ptitle"><h1>Home</h1></div>
  <div class="cols">
    <section><div class="sh"><h2>Needs you${DATA.alerts.length ? ` <span class="n">${DATA.alerts.length}</span>` : ""}</h2></div>${alertsBlock(DATA.alerts)}</section>
    <section><div class="sh"><h2>Coming up</h2><a href="${href("posts", {status: "upcoming"})}">All upcoming</a></div>
      ${up.length ? `<div class="card list">${up.map(p => { const a = acct(p.account), [c, l] = STATUS[p.status]; return `<a class="mini-row" href="${href("account", {}, a.id)}">${avatar(a, 24)}<span class="mr-t"><b>${esc(fmtDue(p.due))}</b><span class="muted small">${esc(a.name)}, ${FORMAT[p.format] || ""}</span></span><span class="pill ${c}">${l}</span></a>`; }).join("")}</div>` : `<div class="empty soft">Nothing scheduled.</div>`}
    </section>
  </div>
  <div class="gap"></div>
  ${tiles(DATA.posts, DATA.accounts)}
  ${fold("projects", "Projects", DATA.projects.length, projectsTable())}
  ${fold("accounts", "Accounts", DATA.accounts.length, accountsTable(DATA.accounts))}`;
}

function projectsTable() {
  return `<div class="card table"><table><thead><tr><th>Project</th><th class="num">Accounts</th><th class="num">Needs you</th><th class="num">Scheduled</th><th class="hide-s">Next post</th><th class="num hide-s">Published</th></tr></thead><tbody>
  ${DATA.projects.map(p => { const ps = DATA.posts.filter(x => x.project === p.id), s = stats(ps, DATA.accounts.filter(a => a.project === p.id)), autos = DATA.accounts.filter(a => a.project === p.id && a.automated);
    return `<tr data-go="${href("project", {}, p.id)}" tabindex="0"><td><a class="acc proj" href="${href("project", {}, p.id)}">${dot(p)}<b>${esc(p.name)}</b> ${autoPill(autos.length, autos.every(a => a.paused))}</a></td>
      <td class="num">${p.accounts.length}</td><td class="num${s.needs ? " warnt" : ""}">${s.needs}</td><td class="num">${s.sched}</td>
      <td class="hide-s">${s.next ? esc(fmtDue(s.next.due)) : `<span class="muted">Nothing</span>`}</td><td class="num hide-s">${s.pub}</td></tr>`; }).join("")}</tbody></table></div>`;
}

function vueProjects() {
  return `<div class="ptitle"><h1>Projects</h1><p class="muted" title="A project groups the social accounts of one brand. List: projects.json.">Social accounts grouped by brand</p></div>${projectsTable()}`;
}

function vueProject(r) {
  const p = DATA.projects.find(x => x.id === r.id);
  if (!p) return `<a class="back" href="${href("projects")}"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg> Projects</a><div class="empty">This project does not exist. <a class="btn" href="${href("projects")}">All projects</a></div>`;
  const accs = DATA.accounts.filter(a => a.project === p.id), ps = DATA.posts.filter(x => x.project === p.id);
  return `<a class="back" href="${href("projects")}"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg> Projects</a>
  <div class="ptitle"><h1>${dot(p)}${esc(p.name)}</h1><p class="muted">${plural(accs.length, "account")}, ${plural(ps.length, "post")}</p></div>
  ${tiles(ps, accs, {project: p.id})}
  ${DATA.alerts.some(x => accs.some(a => a.id === x.account)) ? `<div class="sh"><h2>Needs you</h2></div>${alertsBlock(DATA.alerts.filter(x => accs.some(a => a.id === x.account)))}` : ""}
  <div class="sh"><h2>Accounts</h2></div>${accountsTable(accs)}
  <div class="sh"><h2>Posts</h2></div>${postList(ps, r.q.status || "upcoming", q => href("project", q, p.id))}`;
}

function vueAccounts() {
  return `<div class="ptitle"><h1>Accounts</h1><p class="muted" title="Every channel connected in Buffer, plus the X accounts posted through Browsie. Automated = its posts are written each week (accounts/&lt;name&gt;/account.json).">Buffer channels and X accounts. Automated = posts written weekly</p></div>${accountsTable(DATA.accounts)}`;
}

function vueAccount(r) {
  const a = DATA.accounts.find(x => x.id === r.id);
  if (!a) return `<a class="back" href="${href("accounts")}"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg> Accounts</a><div class="empty">This account does not exist. <a class="btn" href="${href("accounts")}">All accounts</a></div>`;
  const p = proj(a.project), ps = DATA.posts.filter(x => x.account === a.id);
  const an = a.account_name ? ` (${esc(a.account_name)})` : "";
  const facts = [
    ["Project", `<a href="${href("project", {}, p.id)}">${dot(p)}${esc(p.name)}</a>`],
    ["Platform", `${SERVICE[a.service] || esc(a.service)}${a.type ? ` ${esc(a.type)}` : ""}${a.handle ? `, ${esc(a.handle)}` : ""}`],
    ["Automation", a.via === "x-api" ? `${a.paused ? "Paused. " : ""}Weekly posts drafted${an}, published through the X API at their slot once approved`
      : a.via === "browsie" ? `${a.paused ? "Paused. " : ""}Weekly posts drafted${an}, typed into X by Browsie at their slot; you click Post`
      : a.automated ? `${a.paused ? "Paused. " : ""}Weekly posts drafted${an}: ${esc((a.formats || []).map(f => FORMAT[f] || f).join(", "))}` : "None: posts made by hand in Buffer"],
    a.automated ? ["Slots", esc(slotsTxt(a)) + " (Paris)"] : null,
    a.tasks?.length ? ["Scheduled tasks", a.tasks.map(esc).join(", ")] : null,
    a.free_slots ? ["Buffer slots", `${a.scheduled} of ${a.free_slots} used`] : null,
  ].filter(Boolean);
  return `<a class="back" href="${href("accounts")}"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg> Accounts</a>
  <div class="ptitle acc-h">${avatar(a, 52)}<div><h1>${esc(a.name)}</h1><p class="muted">${a.disconnected ? `<span class="pill bad">Disconnected in Buffer</span>` : autoPill(a.automated, a.paused)}</p></div></div>
  ${tiles(ps, [a], {account: a.id})}
  <div class="card facts"><dl>${facts.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl></div>
  <div class="sh"><h2>Posts</h2></div>${postList(ps, r.q.status || "upcoming", q => href("account", q, a.id), false)}`;
}

function vuePosts(r) {
  let ps = DATA.posts;
  if (r.q.project) ps = ps.filter(p => p.project === r.q.project);
  if (r.q.account) ps = ps.filter(p => p.account === r.q.account);
  const base = q => href("posts", {project: r.q.project, account: r.q.account, status: r.q.status, ...q});
  const chips = [r.q.project && [`Project: ${proj(r.q.project).name}`, base({project: ""})], r.q.account && [`Account: ${acct(r.q.account).name}`, base({account: ""})]].filter(Boolean);
  const pickF = (f, label, cur, opts) => `<div class="filter-f"><span id="pf-${f}-l">${label}</span><button class="pick" type="button" data-pickf="${f}" role="combobox" aria-haspopup="listbox" aria-expanded="false" aria-labelledby="pf-${f}-l"><span class="pv">${esc((opts.find(o => o[0] === cur) || opts[0])[1])}</span><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg></button></div>`;
  const projOpts = [["", "All projects"], ...DATA.projects.map(p => [p.id, p.name])];
  const acctOpts = [["", "All accounts"], ...DATA.accounts.filter(a => !r.q.project || a.project === r.q.project).map(a => [a.id, a.name])];
  const X = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>`;
  return `<div class="ptitle"><h1 title="Every post, from the draft to Buffer.">Posts</h1></div>
  <div class="filters sel">
    ${pickF("project", "Project", r.q.project || "", projOpts)}
    ${pickF("account", "Account", r.q.account || "", acctOpts)}
    ${chips.map(([t, h]) => `<a class="chip" href="${h}" aria-label="Remove filter ${esc(t)}">${esc(t)}${X}</a>`).join("")}
    ${chips.length ? `<a class="small" href="${href("posts", {status: r.q.status})}">Clear filters</a>` : ""}
  </div>
  ${postList(ps, r.q.status || "upcoming", base)}`;
}

const VIEWS = {"": vueHome, projects: vueProjects, project: vueProject, accounts: vueAccounts, account: vueAccount, posts: vuePosts};

function renderNav(r) {
  const cur = {project: "projects", account: "accounts"}[r.view] ?? r.view;
  const review = DATA.posts.filter(p => p.status === "review").length;
  const items = [["", "overview", "Home", DATA.alerts.length ? `<span class="badge warn" title="Needs you">${DATA.alerts.length}</span>` : ""],
    ["projects", "projects", "Projects", ""], ["accounts", "accounts", "Accounts", ""], ["posts", "posts", "Posts", ""]];
  $("#nav").innerHTML = items.map(([v, ic, l, n]) => `<a href="${href(v)}" class="${cur === v ? "on" : ""}"${cur === v ? ' aria-current="page"' : ""}>
    <svg class="i" viewBox="0 0 24 24" aria-hidden="true">${ICON[ic]}</svg><span>${l}</span><span class="n">${n}</span></a>`).join("")
    + `<h4>Projects</h4>` + DATA.projects.map(p => `<a href="${href("project", {}, p.id)}" class="sub${r.view === "project" && r.id === p.id ? " on" : ""}">${dot(p)}<span>${esc(p.name)}</span></a>`).join("");
  $("#review").href = DATA.links.review;
  $("#review").classList.toggle("pri", review > 0);
  $("#checked").textContent = DATA.refreshing ? `Updating… (read ${ago(DATA.collected_at)})` : `Data read ${ago(DATA.collected_at)}`;
}

function render() {
  if (!DATA) return;
  const r = route();
  renderNav(r);
  const html = (VIEWS[r.view] || vueHome)(r);
  const upd = DATA.refreshing ? `<div class="upd" role="status">Updating… this was read ${ago(DATA.collected_at)}</div>` : "";
  $("#main").innerHTML = upd + (DATA.errors || []).map(e => `<div class="banner" role="alert"><b>${esc(e)}</b> What you see may be out of date. <button class="btn mini" data-retry type="button">Retry</button></div>`).join("") + html;
  syncFilterPicks();
  document.title = {"": "Social", projects: "Projects, Social", accounts: "Accounts, Social", posts: "Posts, Social",
    project: `${proj(r.id).name}, Social`, account: `${acct(r.id).name}, Social`}[r.view] || "Social";
}

let again = 0, tries = 0;
async function load(fresh = false, follow = false) {
  const b = $("#refresh");
  clearTimeout(again);
  if (!follow) tries = 0;
  if (!follow) { b.disabled = true; b.textContent = "Refreshing…"; }
  try {
    const r = await fetch(`/api/social${fresh ? "?fresh=1" : ""}`, {cache: "no-store"});
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `HTTP ${r.status}`);
    const next = await r.json();
    const same = follow && DATA && next.collected_at === DATA.collected_at && next.refreshing;
    DATA = next;
    if (!same) render();
    if (DATA.refreshing && tries++ < 15) again = setTimeout(() => load(false, true), 1500);
  } catch (e) {
    if (DATA) { DATA.errors = [`Could not refresh: ${e.message}`]; DATA.refreshing = false; render(); }
    else $("#main").innerHTML = `<div class="empty"><b>Could not load the posts</b><br>${esc(e.message)}. Is the dashboard server running?<br><button class="btn pri" data-retry type="button">Retry</button></div>`;
  } finally { b.disabled = false; b.textContent = "Refresh"; }
}

document.addEventListener("toggle", e => { const id = e.target.dataset?.fold; if (id) e.target.open ? open.add(id) : open.delete(id); }, true);
let lastHash = location.hash;
window.addEventListener("hashchange", () => {
  const same = location.hash.split("?")[0] === lastHash.split("?")[0];
  lastHash = location.hash;
  const y = scrollY;
  render();
  scrollTo(0, same ? y : 0);
  if (!same) $("#main").focus({preventScroll: true});
});
document.addEventListener("click", e => {
  const t = e.target.closest("button, tr[data-go]");
  if (!t) return;
  if (t.matches("tr[data-go]")) { if (!e.target.closest("a, button")) location.hash = t.dataset.go; return; }
  if (t.id === "refresh" || t.hasAttribute("data-retry")) load(true);
});
document.addEventListener("keydown", e => { const t = e.target; if (e.key === "Enter" && t.matches?.("tr[data-go]")) location.hash = t.dataset.go; });
// ---------- filter pickers (replace native selects) ----------
let pickMenu = null, pickAnchor = null, pickHot = -1, pickOpenedAt = 0;
const FILTER_PICKS = new Map();
function filterOpts(f) {
  const r = route();
  return f === "project" ? [["", "All projects"], ...DATA.projects.map(p => [p.id, p.name])]
    : [["", "All accounts"], ...DATA.accounts.filter(a => !r.q.project || a.project === r.q.project).map(a => [a.id, a.name])];
}
function syncFilterPicks() {
  FILTER_PICKS.clear();
  for (const b of document.querySelectorAll(".pick[data-pickf]")) {
    const f = b.dataset.pickf, r = route(), v = r.q[f] || "";
    FILTER_PICKS.set(b, { opts: filterOpts(f), v });
    const o = filterOpts(f).find(x => x[0] === v) || ["", ""];
    b.querySelector(".pv").textContent = o[1]; b.title = o[1];
  }
}
function pickRender(st) {
  if (!pickMenu) return;
  pickMenu.innerHTML = st.opts.map((o, i) => `<button type="button" class="pick-opt" role="option" id="pick-opt-${i}" data-i="${i}" aria-selected="${o[0] === st.v}">${esc(o[1])}</button>`).join("");
}
function pickHotPaint() {
  if (!pickMenu || !pickAnchor) return;
  pickMenu.querySelectorAll(".pick-opt").forEach((b, i) => { const on = i === pickHot; b.classList.toggle("hot", on); if (on) pickMenu.setAttribute("aria-activedescendant", b.id); });
  pickMenu.querySelector(`.pick-opt[data-i="${pickHot}"]`)?.scrollIntoView?.({ block: "nearest" });
}
function pickMove(d) { if (!pickMenu || !pickAnchor) return; const st = FILTER_PICKS.get(pickAnchor); if (!st) return; pickHot = (Math.max(0, pickHot) + d + st.opts.length) % st.opts.length; pickHotPaint(); }
function pickClose(restore) {
  if (pickMenu) pickMenu.remove();
  if (pickAnchor) pickAnchor.setAttribute("aria-expanded", "false");
  const a = pickAnchor; pickMenu = null; pickAnchor = null; pickHot = -1;
  if (restore && a) a.focus({ preventScroll: true });
}
function pickPosition() {
  if (!pickMenu || !pickAnchor) return;
  const r = pickAnchor.getBoundingClientRect(), mw = pickMenu.offsetWidth, mh = pickMenu.offsetHeight;
  const left = Math.max(8, Math.min(r.left, innerWidth - mw - 8)); let top = r.bottom + 6;
  if (top + mh > innerHeight - 8 && r.top - mh - 6 >= 8) top = r.top - mh - 6;
  pickMenu.style.left = left + "px"; pickMenu.style.top = Math.max(8, top) + "px";
}
function pickOpen(el) {
  const st = FILTER_PICKS.get(el); if (!st) return;
  pickClose(false); pickAnchor = el; el.setAttribute("aria-expanded", "true"); pickOpenedAt = performance.now();
  const m = document.createElement("div"); m.className = "pick-menu"; m.setAttribute("role", "listbox"); m.tabIndex = -1;
  pickMenu = m; pickRender(st); document.body.append(m);
  const r = el.getBoundingClientRect(); m.style.minWidth = Math.min(Math.max(r.width, 170), innerWidth - 16) + "px";
  const sel = st.opts.findIndex(x => x[0] === st.v); pickHot = sel >= 0 ? sel : 0;
  pickHotPaint(); pickPosition(); m.focus({ preventScroll: true });
  m.addEventListener("click", e => {
    const b = e.target.closest(".pick-opt"); if (!b) return;
    const o = st.opts[+b.dataset.i];
    if (o) pickChoose(el, o[0]);
  });
  m.addEventListener("mousedown", e => e.preventDefault());
}
function pickChoose(el, val) {
  const f = el.dataset.pickf; pickClose(true);
  const r = route(), q = { ...r.q, [f]: val };
  if (f === "project") delete q.account;
  location.hash = href("posts", q);
}
document.addEventListener("click", e => {
  const el = e.target.closest?.(".pick[data-pickf]");
  if (el && !e.target.closest?.(".pick-menu")) {
    e.preventDefault(); e.stopPropagation();
    if (pickMenu && pickAnchor === el) pickClose(true); else pickOpen(el);
    return;
  }
  if (pickMenu && !e.target.closest?.(".pick-menu")) pickClose(false);
}, true);
document.addEventListener("keydown", e => {
  if (pickMenu) {
    if (e.key === "ArrowDown") { e.preventDefault(); e.stopPropagation(); pickMove(1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); e.stopPropagation(); pickMove(-1); }
    else if (e.key === "Home") { e.preventDefault(); e.stopPropagation(); pickHot = 0; pickHotPaint(); }
    else if (e.key === "End") { e.preventDefault(); e.stopPropagation(); pickHot = (FILTER_PICKS.get(pickAnchor)?.opts.length || 1) - 1; pickHotPaint(); }
    else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault(); e.stopPropagation();
      const st = pickAnchor && FILTER_PICKS.get(pickAnchor); const o = st?.opts[pickHot];
      if (st && o && pickAnchor) pickChoose(pickAnchor, o[0]);
    } else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); pickClose(true); }
    else if (e.key === "Tab") pickClose(false);
    return;
  }
  const el = e.target.closest?.(".pick[data-pickf]");
  if (el && (e.key === "Enter" || e.key === " " || e.key === "ArrowDown" || e.key === "ArrowUp")) {
    e.preventDefault(); e.stopPropagation(); pickOpen(el);
  } else if (el && e.key === "Escape" && pickMenu && pickAnchor === el) {
    e.preventDefault(); e.stopPropagation(); pickClose(true);
  }
}, true);
addEventListener("resize", () => { if (performance.now() - pickOpenedAt > 200) pickClose(false); });
document.addEventListener("scroll", e => { if (pickMenu && performance.now() - pickOpenedAt > 200 && e.target !== pickMenu) pickClose(false); }, true);
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && DATA && Date.now() - new Date(DATA.collected_at) > 60000) load(); });
load();
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
