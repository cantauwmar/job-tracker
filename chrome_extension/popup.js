const API_BASE = "http://127.0.0.1:8000";

function applyExtTheme(theme) {
  if (theme === "dark") {
    document.documentElement.dataset.theme = "dark";
  } else {
    delete document.documentElement.dataset.theme;
  }
  try { localStorage.setItem("caat_theme", theme); } catch (e) {}
}

try {
  if (localStorage.getItem("caat_theme") === "dark") applyExtTheme("dark");
} catch (e) {}

fetch(`${API_BASE}/api/theme`, { cache: "no-store" })
  .then(r => (r.ok ? r.json() : null))
  .then(d => { if (d && d.theme) applyExtTheme(d.theme); })
  .catch(() => {});
let activeKit = null;
let applicationsList = [];
let pollTimer = null;

function matchApplicationToTab(applications, tabUrl, tabTitle) {
  if (!Array.isArray(applications) || applications.length === 0) return null;
  if (!tabUrl || typeof tabUrl !== "string" || !/^https?:\/\//i.test(tabUrl.trim())) {
    return null;
  }

  const LEGAL_RE = /\b(gmbh\s*&\s*co\.?\s*kg|gmbh|ag|se|kg|ohg|ug|gbr|inc\.?|llc|ltd\.?|corp\.?|corporation|co\.?|sarl|sas|bv|nv|plc)\b/gi;
  const GENERIC_WORDS = new Set([
    "gmbh", "ag", "se", "kg", "ohg", "ug", "gbr", "inc", "llc", "ltd", "corp",
    "co", "sarl", "sas", "bv", "nv", "plc", "jobs", "job", "careers", "career",
    "karriere", "berlin", "munich", "münchen", "hamburg", "deutschland", "germany",
    "group", "holding", "international", "werkstudent", "working", "student",
    "apply", "application", "bewerbung", "join", "com", "de", "org", "net",
    "www", "http", "https", "the", "and", "und", "for", "für", "at", "bei"
  ]);
  const ATS_HOSTS = new Set([
    "join.com", "boards.greenhouse.io", "job-boards.greenhouse.io", "greenhouse.io",
    "jobs.lever.co", "lever.co", "linkedin.com", "stepstone.de", "indeed.com",
    "xing.com", "workday.com", "myworkdayjobs.com", "personio.de", "jobs.personio.de",
    "smartrecruiters.com", "ashbyhq.com", "jobs.ashbyhq.com", "bamboohr.com"
  ]);

  function foldUmlautsStr(str) {
    return String(str || "")
      .toLowerCase()
      .replace(/ä/g, "ae")
      .replace(/ö/g, "oe")
      .replace(/ü/g, "ue")
      .replace(/ß/g, "ss");
  }

  function normalizeText(str) {
    return String(str || "")
      .toLowerCase()
      .replace(/[.,/&()[\]{}:;|_+–—"'!?-]+/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function normalizeCompany(company) {
    let s = String(company || "").toLowerCase();
    s = s.replace(LEGAL_RE, " ");
    s = s.replace(/[.,/&()[\]{}:;|_+–—"'!?-]+/g, " ");
    s = s.replace(/\s+/g, " ").trim();
    return s;
  }

  function parseUrlParts(rawUrl) {
    if (!rawUrl || typeof rawUrl !== "string") return null;
    try {
      const u = new URL(rawUrl.trim());
      const host = u.hostname.toLowerCase().replace(/^www\./, "");
      const path = u.pathname.replace(/\/+$/, "").toLowerCase();
      const search = u.search.toLowerCase();
      return { host, path, search, full: `${host}${path}${search}` };
    } catch (e) {
      return null;
    }
  }

  function statusWeight(status) {
    const s = String(status || "").trim().toLowerCase();
    if (s === "entwurf" || s === "draft") return 3;
    if (s === "absage" || s === "rejected") return 0;
    if (s === "beworben" || s === "applied") return 1;
    return 2;
  }

  function containsPhrase(haystackNorm, needleNorm) {
    if (!haystackNorm || !needleNorm) return false;
    const escaped = needleNorm.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const re = new RegExp(`(?:^| )${escaped}(?:$| )`);
    return re.test(haystackNorm);
  }

  const tabParts = parseUrlParts(tabUrl);
  let decodedUrl = String(tabUrl || "");
  try {
    decodedUrl = decodeURIComponent(decodedUrl);
  } catch (e) {}
  const normTabUrl = normalizeText(decodedUrl);
  const foldedTabUrl = normalizeText(foldUmlautsStr(decodedUrl));
  const compactTabUrl = decodedUrl.toLowerCase().replace(/^https?:\/\/(www\.)?/, "");
  const foldedCompactTabUrl = foldUmlautsStr(compactTabUrl);
  const normTabTitle = normalizeText(tabTitle);
  const foldedTabTitle = normalizeText(foldUmlautsStr(tabTitle));

  let bestUrlMatch = null;
  let bestCompanyMatch = null;
  let bestPositionMatch = null;

  const POSITION_STOPWORDS = new Set([
    "m", "w", "d", "f", "x", "mwd", "gn", "all", "genders", "the", "and", "und",
    "for", "für", "at", "bei", "in", "mit", "von", "zu", "zum", "zur", "der",
    "die", "das", "ein", "eine", "als", "or", "oder", "gmbh", "ag", "se"
  ]);

  function getPositionMatchScore(position) {
    const normPos = normalizeText(position);
    const foldedPos = normalizeText(foldUmlautsStr(position));
    if (!normPos) return 0;
    if (containsPhrase(normTabTitle, normPos) || containsPhrase(foldedTabTitle, foldedPos)) {
      return 55;
    }
    const posTokens = Array.from(new Set(
      normPos.split(" ").filter((t) => t.length >= 2 && !POSITION_STOPWORDS.has(t))
    ));
    const foldedPosTokens = Array.from(new Set(
      foldedPos.split(" ").filter((t) => t.length >= 2 && !POSITION_STOPWORDS.has(t))
    ));
    if (posTokens.length === 0) return 0;

    let hits = 0;
    let nonGenericHits = 0;
    for (let i = 0; i < posTokens.length; i++) {
      const tok = posTokens[i];
      const ftok = foldedPosTokens[i] || tok;
      if (containsPhrase(normTabTitle, tok) || containsPhrase(foldedTabTitle, ftok)) {
        hits++;
        if (!GENERIC_WORDS.has(tok) && !GENERIC_WORDS.has(ftok)) {
          nonGenericHits++;
        }
      }
    }
    if (nonGenericHits >= 1 && (hits >= 2 || (posTokens.length === 1 && hits === 1))) {
      return 40 + Math.min(15, hits * 4);
    }
    return 0;
  }

  const isApplyLikePage = Boolean(
    tabParts &&
    (ATS_HOSTS.has(tabParts.host) ||
      /smart-apply|apply|bewerb|karriere|career|jobs?/i.test(decodedUrl))
  );

  for (const app of applications) {
    if (!app) continue;
    const sw = statusWeight(app.status);

    // 1. URL match against app.job_url
    if (tabParts && app.job_url) {
      const appParts = parseUrlParts(app.job_url);
      if (appParts && appParts.host === tabParts.host) {
        let urlScore = 0;
        if (appParts.full === tabParts.full) {
          urlScore = 100;
        } else if (appParts.path && appParts.path.length > 1 && appParts.path === tabParts.path) {
          urlScore = 90;
        } else if (
          appParts.path &&
          appParts.path.length > 1 &&
          (tabParts.path.startsWith(appParts.path + "/") || appParts.path.startsWith(tabParts.path + "/"))
        ) {
          urlScore = 80;
        }
        if (urlScore > 0) {
          const totalScore = urlScore * 10 + sw;
          if (!bestUrlMatch || totalScore > bestUrlMatch.score) {
            bestUrlMatch = { app, reason: "url", score: totalScore };
          }
        }
      }
    }

    const posScore = getPositionMatchScore(app.position);

    // 2. Company name match in tabUrl or tabTitle (including umlaut-folded slugs and <4-char names)
    const normComp = normalizeCompany(app.company);
    const foldedComp = normalizeCompany(foldUmlautsStr(app.company));
    if (normComp && normComp.length >= 2 && !GENERIC_WORDS.has(normComp) && !GENERIC_WORDS.has(foldedComp)) {
      const compSlug = normComp.replace(/\s+/g, "");
      const compHyphen = normComp.replace(/\s+/g, "-");
      const foldedSlug = foldedComp.replace(/\s+/g, "");
      const foldedHyphen = foldedComp.replace(/\s+/g, "-");
      let compScore = 0;

      if (containsPhrase(normTabTitle, normComp) || containsPhrase(foldedTabTitle, foldedComp)) {
        compScore = Math.max(compScore, 65);
      }
      if (containsPhrase(normTabUrl, normComp) || containsPhrase(foldedTabUrl, foldedComp)) {
        compScore = Math.max(compScore, 60);
      }
      if (compSlug.length >= 3 || foldedSlug.length >= 3) {
        if (
          compactTabUrl.includes(`/${compSlug}`) ||
          compactTabUrl.includes(`/${compHyphen}`) ||
          foldedCompactTabUrl.includes(`/${foldedSlug}`) ||
          foldedCompactTabUrl.includes(`/${foldedHyphen}`)
        ) {
          compScore = Math.max(compScore, 60);
        } else if (
          tabParts &&
          !ATS_HOSTS.has(tabParts.host) &&
          (tabParts.host.includes(compSlug) ||
            tabParts.host.includes(compHyphen) ||
            tabParts.host.includes(foldedSlug) ||
            tabParts.host.includes(foldedHyphen))
        ) {
          compScore = Math.max(compScore, 58);
        }
      }

      // Token-level fallback for multi-word company names (e.g. "IVU Traffic" -> "ivu", "WTG Holding" -> "wtg")
      if (compScore === 0) {
        const tokens = normComp.split(" ").filter((t) => t.length >= 3 && !GENERIC_WORDS.has(t));
        const foldedTokens = foldedComp.split(" ").filter((t) => t.length >= 3 && !GENERIC_WORDS.has(t));
        const primary = tokens[0] || "";
        const foldedPrimary = foldedTokens[0] || "";
        if (
          (primary && (containsPhrase(normTabTitle, primary) || containsPhrase(normTabUrl, primary))) ||
          (foldedPrimary && (containsPhrase(foldedTabTitle, foldedPrimary) || containsPhrase(foldedTabUrl, foldedPrimary)))
        ) {
          compScore = 40;
        }
      }

      if (compScore > 0) {
        const totalScore = compScore * 10 + sw + (posScore > 0 ? 0.5 : 0);
        if (!bestCompanyMatch || totalScore > bestCompanyMatch.score) {
          bestCompanyMatch = { app, reason: "company", score: totalScore };
        }
      }
    }

    // 3. Position-title fallback for StepStone Smart-Apply UUID URLs & ATS pages without company in title
    if (isApplyLikePage && posScore > 0) {
      const totalScore = posScore * 10 + sw;
      if (!bestPositionMatch || totalScore > bestPositionMatch.score) {
        bestPositionMatch = { app, reason: "position", score: totalScore };
      }
    }
  }

  if (bestUrlMatch) return { app: bestUrlMatch.app, reason: "url" };
  if (bestCompanyMatch) return { app: bestCompanyMatch.app, reason: "company" };
  if (bestPositionMatch) return { app: bestPositionMatch.app, reason: "position" };
  return null;
}

function updateMatchBadge(mode) {
  const badge = document.getElementById("matchBadge");
  if (!badge) return;
  badge.classList.remove("auto", "active", "manual");
  if (mode === "auto") {
    badge.classList.add("auto");
    badge.textContent = "Auto-erkannt";
  } else if (mode === "active") {
    badge.classList.add("active");
    badge.textContent = "Zuletzt aktiv";
  } else if (mode === "manual") {
    badge.classList.add("manual");
    badge.textContent = "Manuell";
  } else {
    badge.textContent = mode || "Offline";
  }
}

function updatePdfBadge(kit) {
  const badge = document.getElementById("pdfStatusBadge");
  if (!badge || !kit) return;
  const hasCvUrl = Boolean(kit.cv_url && String(kit.cv_url).trim());
  if (kit.tailoring_in_progress) {
    badge.style.background = "rgba(251, 191, 36, 0.14)";
    badge.style.borderColor = "#fbbf24";
    badge.style.color = "#fbbf24";
    badge.textContent = "⏳ Maßgeschneiderte PDFs werden generiert...";
  } else if (kit.has_tailored_pdfs && hasCvUrl) {
    badge.style.background = "rgba(52, 211, 153, 0.14)";
    badge.style.borderColor = "#34d399";
    badge.style.color = "#34d399";
    badge.textContent = `Tailored PDFs bereit (${kit.cv_filename})`;
  } else if (hasCvUrl) {
    badge.style.background = "#1b2434";
    badge.style.borderColor = "rgba(255,255,255,0.1)";
    badge.style.color = "#94a3b8";
    badge.textContent = "Standard Master-PDFs aktiv";
  } else {
    badge.style.background = "rgba(248, 113, 113, 0.14)";
    badge.style.borderColor = "#f87171";
    badge.style.color = "#f87171";
    badge.textContent = "Kein Lebenslauf hinterlegt";
  }
}

function stopPollTimer() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

function startPollForKit(appId) {
  stopPollTimer();
  if (!activeKit || !activeKit.tailoring_in_progress || !appId) return;
  pollTimer = setInterval(async () => {
    try {
      const r = await fetch(`${API_BASE}/api/apply-kit/${appId}`);
      if (r.ok) {
        const updated = await r.json();
        const selectEl = document.getElementById("appSelect");
        if (selectEl && selectEl.value && String(selectEl.value) !== String(appId)) {
          stopPollTimer();
          return;
        }
        activeKit = updated;
        updatePdfBadge(activeKit);
        if (!activeKit.tailoring_in_progress) {
          stopPollTimer();
        }
      }
    } catch (e) {}
  }, 1500);
}

function populateAppSelect(applications, selectedId) {
  const selectEl = document.getElementById("appSelect");
  if (!selectEl) return;
  selectEl.innerHTML = "";
  if (!Array.isArray(applications) || applications.length === 0) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "Keine Bewerbungen vorhanden";
    selectEl.appendChild(opt);
    return;
  }
  for (const app of applications) {
    const opt = document.createElement("option");
    opt.value = String(app.id);
    opt.textContent = `${app.company} — ${app.position} [${app.status}]`;
    if (selectedId && String(app.id) === String(selectedId)) {
      opt.selected = true;
    }
    selectEl.appendChild(opt);
  }
  if (selectedId) {
    selectEl.value = String(selectedId);
  }
}

async function fetchKitById(appId) {
  const res = await fetch(`${API_BASE}/api/apply-kit/${appId}`);
  if (!res.ok) throw new Error(`Apply-Kit ${appId} nicht gefunden`);
  return await res.json();
}

async function loadActiveKit() {
  const selectEl = document.getElementById("appSelect");
  const statusEl = document.getElementById("statusMsg");
  try {
    let tab = null;
    try {
      const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
      tab = tabs && tabs[0] ? tabs[0] : null;
    } catch (e) {}

    const appsRes = await fetch(`${API_BASE}/api/applications`);
    if (!appsRes.ok) throw new Error("Backend nicht erreichbar");
    applicationsList = await appsRes.json();

    const matched = matchApplicationToTab(
      applicationsList,
      tab ? tab.url : "",
      tab ? tab.title : ""
    );

    if (matched && matched.app) {
      activeKit = await fetchKitById(matched.app.id);
      populateAppSelect(applicationsList, matched.app.id);
      updateMatchBadge("auto");
    } else {
      const res = await fetch(`${API_BASE}/api/apply-kit/active`);
      if (!res.ok) throw new Error("Keine aktive Stelle gefunden");
      activeKit = await res.json();
      populateAppSelect(applicationsList, activeKit.app_id);
      updateMatchBadge("active");
    }

    updatePdfBadge(activeKit);
    startPollForKit(activeKit.app_id);
    if (tab?.id && typeof refreshMailtoButton === "function") {
      refreshMailtoButton(tab.id, activeKit);
    }
  } catch (err) {
    if (selectEl) {
      selectEl.innerHTML = '<option value="">Job-Tracker Server offline (localhost:8000)</option>';
    }
    updateMatchBadge("Offline");
    if (statusEl) {
      statusEl.style.color = "#f87171";
      statusEl.textContent = "Bitte uvicorn auf Port 8000 starten.";
    }
  }
}

function copyText(btn, text) {
  if (!text) return;
  navigator.clipboard.writeText(text);
  const old = btn.textContent;
  btn.textContent = "✓ Kopiert!";
  setTimeout(() => { btn.textContent = old; }, 1200);
}

async function fetchPdfAsBase64(urlPath) {
  if (!urlPath) return null;
  try {
    const res = await fetch(`${API_BASE}${urlPath}`);
    if (!res.ok) return null;
    const buf = await res.arrayBuffer();
    const bytes = new Uint8Array(buf);
    let binary = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    }
    return btoa(binary);
  } catch (e) {
    return null;
  }
}

// Wird direkt im aktiven Chrome-Tab (und allen Iframes) ausgeführt — 100% self-contained!
async function autofillInPage(kit, pdfPayloads, fillText = true, fillFiles = true) {
  let filled = 0;
  let filesAttached = 0;
  const profile = (kit && kit.profile) || {};

  function getRawText(node) {
    if (!node) return "";
    return (node.innerText || node.textContent || "").replace(/\s+/g, " ").trim();
  }

  function extractTextExcludingWidgets(node) {
    if (!node) return "";
    if (node.nodeType === 3) return node.nodeValue || "";
    if (node.nodeType !== 1) return "";
    const tag = node.tagName;
    if (tag === "SELECT" || tag === "OPTION" || tag === "SCRIPT" || tag === "STYLE") return "";
    const role = node.getAttribute ? (node.getAttribute("role") || "").toLowerCase() : "";
    if (role === "listbox" || role === "option") return "";
    let out = "";
    for (const child of node.childNodes) {
      out += " " + extractTextExcludingWidgets(child);
    }
    return out.replace(/\s+/g, " ").trim();
  }

  function normVal(str) {
    return String(str || "")
      .toLowerCase()
      .replace(/[.,/&()[\]{}:;|_+–—"'!?-]+/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function foldUmlauts(str) {
    return normVal(str)
      .replace(/ä/g, "ae")
      .replace(/ö/g, "oe")
      .replace(/ü/g, "ue")
      .replace(/ß/g, "ss");
  }

  function queryAllDeep(selector, root = document) {
    const results = [];
    const seen = new Set();
    const walk = (node) => {
      if (!node || !node.querySelectorAll) return;
      for (const el of node.querySelectorAll(selector)) {
        if (!seen.has(el)) {
          seen.add(el);
          results.push(el);
        }
      }
      for (const el of node.querySelectorAll("*")) {
        if (el.shadowRoot) walk(el.shadowRoot);
      }
    };
    walk(root);
    return results;
  }

  function getRootFor(el) {
    return el && typeof el.getRootNode === "function" ? el.getRootNode() : document;
  }

  function findByIdInRoot(el, id) {
    const root = getRootFor(el);
    if (root && typeof root.getElementById === "function") {
      const hit = root.getElementById(id);
      if (hit) return hit;
    }
    return document.getElementById(id);
  }

  function findLabelFor(el) {
    const id = el && el.id ? el.id : "";
    if (!id) return null;
    const sel = `label[for="${CSS.escape(id)}"]`;
    const root = getRootFor(el);
    try {
      if (root && root.querySelector) {
        const hit = root.querySelector(sel);
        if (hit) return hit;
      }
      return document.querySelector(sel);
    } catch (e) {
      return null;
    }
  }

  function getReferencedText(el, attrName) {
    const raw = el.getAttribute ? el.getAttribute(attrName) : "";
    if (!raw) return "";
    return raw
      .split(/\s+/)
      .map((id) => {
        const target = findByIdInRoot(el, id);
        return target ? extractTextExcludingWidgets(target) : "";
      })
      .filter(Boolean)
      .join(" ");
  }

  const WIDGET_SELECTOR = 'input:not([type="hidden"]), select, textarea, [role="combobox"], [aria-haspopup="listbox"], mat-select';

  function isAutofillableElement(el) {
    if (!el || el.hidden || el.getAttribute("aria-hidden") === "true") return false;
    const elType = (el.type || "").toLowerCase();
    if (elType === "hidden" || elType === "search") return false;
    if ((el.getAttribute("role") || "").toLowerCase() === "searchbox") return false;
    if (el.closest && el.closest('header, footer, nav, [role="banner"], [role="contentinfo"], [role="search"], [hidden], [aria-hidden="true"]')) {
      return false;
    }
    try {
      const st = window.getComputedStyle(el);
      if (st.display === "none" || st.visibility === "hidden" || parseFloat(st.opacity) === 0) return false;
      // Skip layout-hidden honeypots (e.g. Arbeitnow bot traps) in real browsers; JSDOM has 0-sized viewport
      if (document.documentElement.getBoundingClientRect().width > 0) {
        const rect = el.getBoundingClientRect();
        if (rect.width <= 1 || rect.height <= 1 || rect.left < -999 || rect.top < -999) return false;
      }
    } catch (e) {}
    const elMeta = `${el.name || ""} ${el.id || ""} ${el.className || ""} ${el.placeholder || ""} ${el.getAttribute("aria-label") || ""}`.toLowerCase();
    if (/(newsletter|job[-_\s]?alert|stellenalarm|suchbegriff|search[-_\s]?(query|box|input|term))/.test(elMeta)) {
      return false;
    }
    const isCombobox = (el.getAttribute("role") || "").toLowerCase() === "combobox";
    if (!isCombobox) {
      const searchAttrs = [
        el.name || "",
        el.id || "",
        el.placeholder || "",
        el.getAttribute("aria-label") || "",
      ]
        .join(" ")
        .toLowerCase();
      if (/\b(suche|search|jobsuche|stellensuche)\b/.test(searchAttrs)) {
        return false;
      }
      const lbl = findLabelFor(el) || (el.closest ? el.closest("label") : null);
      if (lbl && /(newsletter|job[-_\s]?alert|stellenalarm|suchbegriff|\bsuche\b|\bsearch\b)/.test(extractTextExcludingWidgets(lbl).toLowerCase())) {
        return false;
      }
    }
    const form = el.closest ? el.closest("form") : null;
    if (form) {
      const fMeta = `${form.getAttribute("action") || ""} ${form.id || ""} ${form.className || ""} ${form.getAttribute("role") || ""}`.toLowerCase();
      if (/\b(newsletter|subscribe|job[-_\s]?alert|stellenalarm|alert|search|suche|login|signin|cookie|consent)\b/.test(fMeta)) return false;
    }
    return true;
  }

  function getFieldHintParts(el) {
    const id = el.id || "";
    const labels = [];
    const forLabel = findLabelFor(el);
    if (forLabel) labels.push(forLabel);
    const closestLabel = el.closest ? el.closest("label") : null;
    if (closestLabel && !labels.includes(closestLabel)) {
      labels.push(closestLabel);
    }
    const labelText = labels.map((l) => extractTextExcludingWidgets(l)).filter(Boolean).join(" ");

    const labelledBy = getReferencedText(el, "aria-labelledby");
    const describedBy = getReferencedText(el, "aria-describedby");

    const ancestorTexts = [];
    let cur = el.parentElement;
    let steps = 0;
    while (cur && ancestorTexts.length < 4 && steps < 8) {
      steps++;
      if (cur.querySelectorAll && cur.querySelectorAll(WIDGET_SELECTOR).length > 1) {
        break;
      }
      if (
        cur.matches &&
        cur.matches('div, td, li, section, fieldset, [role="group"], mat-form-field')
      ) {
        const txt = extractTextExcludingWidgets(cur);
        if (txt.length > 0 && txt.length <= 220 && !ancestorTexts.includes(txt)) {
          ancestorTexts.push(txt);
        }
      }
      cur = cur.parentElement;
    }

    const directHint = [
      el.name || "",
      id,
      el.placeholder || "",
      el.getAttribute ? (el.getAttribute("aria-label") || "") : "",
      el.getAttribute ? (el.getAttribute("autocomplete") || "") : "",
      el.getAttribute ? (el.getAttribute("data-testid") || "") : "",
      el.getAttribute ? (el.getAttribute("data-qa") || "") : "",
      labelText,
      labelledBy,
      describedBy,
    ]
      .join(" ")
      .toLowerCase();

    const ancestorHint = ancestorTexts.join(" ").toLowerCase();
    return { directHint, ancestorHint };
  }

  function getFieldHint(el) {
    const parts = getFieldHintParts(el);
    return `${parts.directHint} ${parts.ancestorHint}`.trim();
  }

  function setNativeValue(el, value) {
    if (value === undefined || value === null) return false;
    const strVal = String(value);
    if (!strVal.trim()) return false;
    if (el.value && el.value.trim().length > 0) return false;
    el.dispatchEvent(new FocusEvent("focus", { bubbles: true, composed: true }));
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
    if (setter) setter.call(el, strVal);
    else el.value = strVal;
    el.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
    el.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
    el.dispatchEvent(new FocusEvent("blur", { bubbles: true, composed: true }));
    if (!el.value || el.value.trim().length === 0) return false;
    el.style.outline = "2px solid #38bdf8";
    return true;
  }

  const SYNONYM_GROUPS = [
    ["ja", "yes", "true", "1", "y", "berechtigt", "authorized", "ja ich bin berechtigt"],
    ["nein", "no", "false", "0", "n", "nicht", "not authorized", "nein nicht berechtigt"],
    ["herr", "mr", "mister"],
    ["frau", "ms", "mrs", "miss"],
    ["divers", "diverse", "mx", "non binary", "nonbinary", "keine angabe"],
    ["männlich", "maennlich", "male", "man", "mann", "m"],
    ["weiblich", "female", "woman", "w", "f"],
    ["germany", "deutschland", "de", "deu", "bundesrepublik deutschland", "federal republic of germany"],
    ["deutsch", "german", "deutsche", "deutscher", "deutschland", "germany", "de"],
    ["+49", "49", "0049", "germany 49", "deutschland 49", "de 49"],
    ["b sc", "bsc", "b.sc.", "bachelor", "bachelor of science", "bachelors"],
    ["b a", "ba", "b.a.", "bachelor of arts"],
    ["m sc", "msc", "m.sc.", "master", "master of science", "masters"],
    ["m a", "ma", "m.a.", "master of arts"],
  ];

  function getSynonymsFor(targetStr) {
    const tNorm = normVal(targetStr);
    const tFold = foldUmlauts(targetStr);
    const syns = new Set([tNorm, tFold]);
    const tTokens = tNorm.split(" ").filter(Boolean);
    const tFoldTokens = tFold.split(" ").filter(Boolean);

    for (const group of SYNONYM_GROUPS) {
      const normalizedGroup = group.map((g) => normVal(g));
      const foldedGroup = group.map((g) => foldUmlauts(g));
      let matchesGroup =
        normalizedGroup.includes(tNorm) ||
        foldedGroup.includes(tFold);

      if (!matchesGroup) {
        // Check multi-word targets like "B.Sc. Informatik" -> "b sc" or prefixed values like "Ja, unbefristet" -> "ja"
        for (let i = 0; i < normalizedGroup.length; i++) {
          const g = normalizedGroup[i];
          const gf = foldedGroup[i];
          const prefixMatch =
            g.length >= 2 &&
            ((tTokens.length > 0 && tTokens[0] === g) ||
              (tFoldTokens.length > 0 && tFoldTokens[0] === gf));
          const tokenMatch =
            g.length >= 3 &&
            (tNorm.startsWith(g + " ") ||
              tFold.startsWith(gf + " ") ||
              tTokens.includes(g) ||
              tFoldTokens.includes(gf));
          if (prefixMatch || tokenMatch) {
            matchesGroup = true;
            break;
          }
        }
      }

      if (matchesGroup) {
        for (const item of normalizedGroup) syns.add(item);
        for (const item of foldedGroup) syns.add(item);
      }
    }

    // Extract leading integer token (e.g. "5. Fachsemester" -> "5")
    const numMatch = tNorm.match(/\b(\d+)\b/);
    if (numMatch) {
      syns.add(numMatch[1]);
    }
    return syns;
  }

  function isPlaceholderOption(optText, optValue) {
    const t = normVal(optText);
    if (!optValue && (!t || /^(bitte waehlen|bitte wählen|please select|select|auswaehlen|auswählen|choose|waehlen|wählen|-+|—)$/.test(foldUmlauts(optText)))) {
      return true;
    }
    return /^(bitte waehlen|bitte wählen|please select|select one|please choose|auswaehlen|auswählen|--)$/.test(foldUmlauts(optText));
  }

  function findBestOption(options, targetValue) {
    if (!targetValue || !options || options.length === 0) return null;
    const tNorm = normVal(targetValue);
    const tFold = foldUmlauts(targetValue);
    const syns = getSynonymsFor(targetValue);
    const targetNumMatch = tNorm.match(/^\d+$/);
    const targetNum = targetNumMatch ? parseInt(targetNumMatch[0], 10) : null;

    let best = null;
    let bestScore = 0;

    for (const opt of options) {
      if (opt.disabled) continue;
      const oTextNorm = normVal(opt.text);
      const oTextFold = foldUmlauts(opt.text);
      const oValNorm = normVal(opt.value);
      const oValFold = foldUmlauts(opt.value);

      if (isPlaceholderOption(opt.text, opt.value)) continue;

      let score = 0;
      if (
        oTextNorm === tNorm ||
        oTextFold === tFold ||
        (oValNorm && (oValNorm === tNorm || oValFold === tFold))
      ) {
        score = 100;
      } else if (
        syns.has(oTextNorm) ||
        syns.has(oTextFold) ||
        (oValNorm && (syns.has(oValNorm) || syns.has(oValFold)))
      ) {
        score = 90;
      } else {
        const textTokens = oTextFold.split(" ").filter(Boolean);
        const valTokens = oValFold.split(" ").filter(Boolean);

        // First-token or full-synonym-token match (avoids "male" matching "female")
        for (const s of syns) {
          if (!s) continue;
          if (textTokens.length > 0 && textTokens[0] === s) {
            score = Math.max(score, 80);
          } else if (s.length >= 2 && textTokens.includes(s)) {
            score = Math.max(score, 72);
          } else if (s.length >= 2 && valTokens.includes(s)) {
            score = Math.max(score, 70);
          }
        }

        // Numeric range fallback for e.g. weekly_hours_num "16" against "15-20"
        if (score === 0 && targetNum !== null) {
          const rangeMatch = String(opt.text || "").match(/(\d+)\s*[–-]\s*(\d+)/);
          if (rangeMatch) {
            const lo = parseInt(rangeMatch[1], 10);
            const hi = parseInt(rangeMatch[2], 10);
            if (targetNum >= lo && targetNum <= hi) {
              score = 65;
            }
          }
        }
      }

      if (score > bestScore) {
        bestScore = score;
        best = opt;
      }
    }
    return bestScore >= 60 ? best : null;
  }

  function isSponsorshipQuestion(hint) {
    return /(visa\s*sponsorship|visa\s*(or|\/)\s*sponsorship|(require|need)[^.?!]{0,40}\b(visa|sponsorship)\b|sponsorship\s*(required|needed|erforderlich)|visum\s*(benötigt|erforderlich)|aufenthaltstitel\s*(benötigt|erforderlich))/.test(hint);
  }

  function invertYesNo(val) {
    const f = foldUmlauts(val);
    const firstTok = f.split(" ").filter(Boolean)[0] || "";
    if (["ja", "yes", "true", "1", "y"].includes(f) || ["ja", "yes", "true"].includes(firstTok)) return "Nein";
    if (["nein", "no", "false", "0", "n"].includes(f) || ["nein", "no", "false"].includes(firstTok)) return "Ja";
    return val;
  }

  function splitStreetAndHouseNumber(rawStreet) {
    const s = String(rawStreet || "").trim();
    if (!s) return { streetName: "", houseNumber: "" };
    const m = s.match(/^(.+?)\s+(\d+\s*[a-zA-Z]?(?:\s*[-/]\s*\d+\s*[a-zA-Z]?)?)$/);
    if (m) return { streetName: m[1].trim(), houseNumber: m[2].trim() };
    return { streetName: s, houseNumber: "" };
  }

  function isTextDateField(hint, inputType) {
    if (inputType === "date") return false;
    if (/(tt\.mm\.jjjj|dd\.mm\.yyyy|dd\/mm\/yyyy|yyyy-mm-dd|jjjj|eintrittsdatum|frühestes\s*eintrittsdatum|datum\s*\(|date\s*\()/.test(hint)) {
      return true;
    }
    if (/\b(start\s*date|startdatum|datum|date)\b/.test(hint) && !/(verfügbarkeit|availability)/.test(hint)) {
      return true;
    }
    return false;
  }

  function formatIsoToField(isoDate, hint, inputType) {
    const m = String(isoDate || "").match(/^(\d{4})-(\d{2})-(\d{2})$/);
    if (!m) return isoDate || "";
    if (inputType === "date" || /yyyy-mm-dd/.test(hint)) return `${m[1]}-${m[2]}-${m[3]}`;
    return `${m[3]}.${m[2]}.${m[1]}`;
  }

  function formatExpectedGraduation(raw, inputType, hint = "") {
    const val = String(raw || "").trim();
    if (!val) return "";
    const m = val.match(/^(\d{2})\/(\d{4})$/);
    if (inputType === "month") {
      if (m) return `${m[2]}-${m[1]}`;
      const isoM = val.match(/^(\d{4})-(\d{2})/);
      if (isoM) return `${isoM[1]}-${isoM[2]}`;
    } else if (inputType === "date" || isTextDateField(hint, inputType)) {
      const iso = m ? `${m[2]}-${m[1]}-01` : (/^(\d{4})-(\d{2})-(\d{2})$/.test(val) ? val : "");
      if (iso) return formatIsoToField(iso, hint, inputType);
    }
    return val;
  }

  const allSelectsPre = queryAllDeep("select");
  const allCombosPre = queryAllDeep('[role="combobox"], [aria-haspopup="listbox"], mat-select');
  const countryCodeSelects = new Set();
  for (const sel of allSelectsPre) {
    if (sel.disabled || !isAutofillableElement(sel)) continue;
    const h = getFieldHint(sel);
    const dialOpts = Array.from(sel.options || []).filter((o) => /(\(\+\d+\)|^\s*\+\d{1,3}\b)/.test(getRawText(o)));
    if (
      /(vorwahl|ländervorwahl|country[-_\s]?code|dial[-_\s]?code|calling[-_\s]?code|phone[-_\s]?code|telefonvorwahl)/.test(h) ||
      dialOpts.length >= 2
    ) {
      countryCodeSelects.add(sel);
    }
  }
  const hasCountryCodeDropdown =
    countryCodeSelects.size > 0 ||
    allCombosPre.some((cb) => {
      if (cb.tagName === "SELECT" || cb.disabled || !isAutofillableElement(cb)) return false;
      return /(vorwahl|ländervorwahl|country[-_\s]?code|dial[-_\s]?code|calling[-_\s]?code|phone[-_\s]?code|telefonvorwahl)/.test(getFieldHint(cb));
    });

  const allTextInputsPre = queryAllDeep('input:not([type="hidden"]):not([type="file"]):not([type="checkbox"]):not([type="radio"]):not([type="submit"]):not([type="button"])');
  const hasHouseNumberField = allTextInputsPre.some((el) => {
    if (el.disabled || el.readOnly || !isAutofillableElement(el)) return false;
    const h = getFieldHint(el);
    return /(hausnummer|house[-_\s]?number|haus[-_\s]?nr\.?|\bhnr\b|street[-_\s]?number)/.test(h) && !/(stra(ß|ss)e|\bstreet\b(?!\s*number))/.test(h);
  });

  function resolveFieldTarget(hint, tagName, inputType, todayIso, allowTypeFallback = true) {
    const isTextarea = tagName === "TEXTAREA";

    if (
      isTextarea &&
      /(anschreiben|cover\s*letter|\bcover\b|motivation|begleitschreiben|nachricht|message|about\s*you|über\s*(mich|dich)|warum\s*wir)/.test(hint)
    ) {
      return { field: "cover_letter_text", value: kit.cover_letter_text || "" };
    }
    if ((allowTypeFallback && inputType === "email") || /(e-?mail|mailadresse)/.test(hint)) {
      return { field: "apply_email", value: profile.apply_email || profile.email || "" };
    }
    if (
      (tagName === "SELECT" || inputType === "combobox") &&
      /(vorwahl|ländervorwahl|country[-_\s]?code|dial[-_\s]?code|calling[-_\s]?code|phone[-_\s]?code|telefonvorwahl)/.test(hint)
    ) {
      const dialMatch = String(profile.phone || "").trim().match(/^(\+\d{1,3})/);
      return { field: "phone_country_code", value: dialMatch ? dialMatch[1] : "+49" };
    }
    if ((allowTypeFallback && inputType === "tel") || /(telefon|phone|mobil|handy|rufnummer|\btel\b)/.test(hint)) {
      let phoneVal = String(profile.phone || "").trim();
      if (hasCountryCodeDropdown && /^(?:\+49|0049)/.test(phoneVal)) {
        phoneVal = phoneVal.replace(/^(?:\+49|0049)[\s\-/()]*/, "").trim();
      }
      return { field: "phone", value: phoneVal };
    }
    if (/linkedin/.test(hint)) {
      return { field: "linkedin_url", value: profile.linkedin_url || "" };
    }
    if (/github/.test(hint)) {
      return { field: "github_url", value: profile.github_url || "" };
    }
    if (
      ((allowTypeFallback && inputType === "url") ||
        /(portfolio|website|webseite|internetseite|homepage|persönliche\s*web|personal\s*(web)?site|\bweb\b|\burl\b)/.test(hint)) &&
      !/xing|facebook|twitter|instagram/.test(hint)
    ) {
      return { field: "portfolio_url", value: profile.portfolio_url || profile.github_url || "" };
    }
    if (/(geburtsort|place\s*of\s*birth|birth\s*place|birthplace|birth\s*city|city\s*of\s*birth|geboren\s*in)/.test(hint)) {
      return { field: "place_of_birth", value: profile.place_of_birth || "" };
    }
    if (/(staatsangehörigkeit|staatsbürgerschaft|citizenship|nationality|nationalität)/.test(hint)) {
      return { field: "citizenship", value: profile.citizenship || "" };
    }
    if (/(us[-_\s]?person|itar|export\s*control|u\.?s\.?\s*citizen)/.test(hint)) {
      return { field: "us_person_itar", value: profile.us_person_itar || "" };
    }
    if (isSponsorshipQuestion(hint)) {
      return { field: "work_authorization_sponsorship", value: invertYesNo(profile.work_authorization || "") };
    }
    if (/(arbeitserlaubnis|arbeitsgenehmigung|work\s*auth|authorized\s*to\s*work|eligible\s*to\s*work|work\s*permit|arbeitsberechtigung)/.test(hint)) {
      return { field: "work_authorization", value: profile.work_authorization || "" };
    }
    if (/(relocat|umzugsbereit|umzug|umziehen)/.test(hint)) {
      return { field: "willing_to_relocate", value: profile.willing_to_relocate || "" };
    }
    if (/(anrede|salutation|herr\s*\/\s*frau|mr\.?\s*\/\s*ms)/.test(hint)) {
      return { field: "salutation", value: profile.salutation || "" };
    }
    if (/(geschlecht|gender|\bsex\b)/.test(hint)) {
      return { field: "gender", value: profile.gender || "" };
    }
    if (/(\bland\b|country|herkunftsland|wohnsitzland)/.test(hint)) {
      return { field: "country", value: profile.country || "" };
    }
    if (/(abschlussdatum|voraussichtlicher?\s*(studien)?abschluss|expected\s*graduation|graduation\s*(date|month|year)|studienende|geplanter\s*abschluss)/.test(hint)) {
      return { field: "expected_graduation", value: formatExpectedGraduation(profile.expected_graduation, inputType, hint) };
    }
    if (/(universität|university|hochschule|bildungseinrichtung|college|\buni\b)/.test(hint)) {
      return { field: "university", value: profile.university || "" };
    }
    if (/(studienabschluss|studiengang|abschlussart|\bdegree\b|academic\s*degree|highest\s*degree|studienfach|\bmajor\b)/.test(hint)) {
      return { field: "degree", value: profile.degree || "" };
    }
    if (/(fachsemester|\bsemester\b|aktuelles\s*semester|current\s*semester)/.test(hint)) {
      let semVal = String(profile.semester || "");
      if (inputType === "number") {
        const m = semVal.match(/\d+/);
        semVal = m ? m[0] : "";
      }
      return { field: "semester", value: semVal };
    }
    if (/(wochenstunden|wochenarbeitszeit|w(ö|oe)chentliche\s*arbeitszeit|arbeitszeit\s*\(?\s*stunden\s*\)?|stunden\s*(\/|pro|je)\s*woche|std\.?\s*\/\s*woche|hours\s*(per|\/)\s*week|weekly[-_\s]*hours?)/.test(hint)) {
      let hrsVal = String(profile.weekly_hours_num || "");
      if (inputType === "number") {
        const m = hrsVal.match(/\d+/);
        hrsVal = m ? m[0] : "";
      }
      return { field: "weekly_hours_num", value: hrsVal };
    }
    if (/(gehalt|gehaltsvorstellung|salary|compensation|vergütung|stundenlohn|wage|entgelt|wunschgehalt|pay\s*expectation)/.test(hint)) {
      const isAnnual = /(j(ä|ae)hrlich|annual|pro\s*jahr|p\.a\.|per\s*annum|year)/.test(hint);
      let val;
      if (isAnnual) {
        val = inputType === "number" ? (kit.expected_annual_wage_num || "15000") : (kit.expected_annual_wage_text || "15.000 €");
      } else {
        val = inputType === "number" ? (kit.expected_wage_num || "18") : (kit.expected_wage_text || "18 €/h");
      }
      return { field: isAnnual ? "expected_annual_wage" : "expected_wage", value: val };
    }
    if (/(eintritt|einstieg|startdatum|start[-_\s]?date|verfügbar|available|availability|earliest|frühestmöglich|arbeitsbeginn|beginn)/.test(hint)) {
      const val =
        inputType === "date" || isTextDateField(hint, inputType)
          ? formatIsoToField(todayIso, hint, inputType)
          : (profile.availability || "Ab sofort");
      return { field: "availability", value: val };
    }
    if (inputType === "date" && !/(geburt|birth)/.test(hint)) {
      return { field: "date", value: todayIso };
    }
    if (/(first[-_\s]?name|vorname|given[-_\s]?name)/.test(hint)) {
      return { field: "first_name", value: profile.first_name || "" };
    }
    if (/(last[-_\s]?name|nachname|familienname|surname|family[-_\s]?name)/.test(hint)) {
      return { field: "last_name", value: profile.last_name || "" };
    }
    if (
      /(full[-_\s]?name|vollst(ä|a)ndiger?\s*name|your\s*name|ihr\s*name)/.test(hint) ||
      (/\bname\b/.test(hint) && !/company|firma|unternehmen|file|datei|user|street|city|country/.test(hint))
    ) {
      return { field: "name", value: profile.name || "" };
    }
    if (/(zip|plz|postleitzahl|postal)/.test(hint)) {
      return { field: "zip", value: profile.zip || "" };
    }
    if (/(city|stadt|wohnort|\bort\b|town|locality|address[-_\s]?level2)/.test(hint) && !/arbeitsort|standort|geburtsort|birth/.test(hint)) {
      return { field: "city", value: profile.city || "" };
    }
    if (
      /(hausnummer|house[-_\s]?number|haus[-_\s]?nr\.?|\bhnr\b|street[-_\s]?number)/.test(hint) &&
      !/(stra(ß|ss)e|\bstreet\b(?!\s*number))/.test(hint)
    ) {
      return { field: "house_number", value: splitStreetAndHouseNumber(profile.street).houseNumber };
    }
    if (
      /(street|stra(ß|ss)e|hausnummer|address|adresse|anschrift)/.test(hint) &&
      !/email|mail|city|stadt|wohnort|town|locality|address[-_\s]?level[12]|bundesland|\bstate\b|province|region|zip|plz|postal/.test(hint)
    ) {
      const useStreetOnly = hasHouseNumberField && !/(hausnummer|house[-_\s]?number|\bhnr\b)/.test(hint);
      const val = useStreetOnly ? splitStreetAndHouseNumber(profile.street).streetName : (profile.street || "");
      return { field: "street", value: val };
    }
    return null;
  }

  function resolveFieldTargetForElement(el, tagName, inputType, todayIso) {
    const parts = getFieldHintParts(el);
    if (parts.directHint && parts.directHint.trim()) {
      const directMatch = resolveFieldTarget(parts.directHint, tagName, inputType, todayIso, false);
      if (directMatch) return directMatch;
    }
    const fullHint = `${parts.directHint} ${parts.ancestorHint}`.trim();
    return resolveFieldTarget(fullHint, tagName, inputType, todayIso, true);
  }

  if (fillText) {
    const todayIso = new Date().toISOString().split("T")[0];

    // 1. Standard <input> and <textarea> (skipping combobox inputs handled separately below)
    const inputs = queryAllDeep(
      'input:not([type="hidden"]):not([type="file"]):not([type="checkbox"]):not([type="radio"]):not([type="submit"]):not([type="button"]):not([role="combobox"]), textarea'
    );

    for (const el of inputs) {
      if (el.disabled || el.readOnly) continue;
      if (!isAutofillableElement(el)) continue;
      const type = (el.type || "text").toLowerCase();
      const match = resolveFieldTargetForElement(el, el.tagName, type, todayIso);
      if (match && match.value) {
        if (setNativeValue(el, match.value)) filled++;
      }
    }

    // 2. <select> dropdowns
    const selects = queryAllDeep("select");
    for (const sel of selects) {
      if (sel.disabled || !isAutofillableElement(sel)) continue;
      const curOpt = sel.selectedIndex >= 0 ? sel.options[sel.selectedIndex] : null;
      const curIsEmptyOrDefault =
        sel.selectedIndex <= 0 ||
        !sel.value ||
        (curOpt && isPlaceholderOption(getRawText(curOpt), curOpt.value));
      if (!curIsEmptyOrDefault) continue;

      const dialMatch = String(profile.phone || "").trim().match(/^(\+\d{1,3})/);
      const match = countryCodeSelects.has(sel)
        ? { field: "phone_country_code", value: dialMatch ? dialMatch[1] : "+49" }
        : resolveFieldTargetForElement(sel, "SELECT", "select", todayIso);
      if (!match || !match.value) continue;

      const opts = Array.from(sel.options).map((o) => ({
        el: o,
        text: getRawText(o),
        value: o.value || "",
        disabled: o.disabled,
      }));
      const best = findBestOption(opts, match.value);
      if (best) {
        sel.dispatchEvent(new FocusEvent("focus", { bubbles: true, composed: true }));
        sel.value = best.el.value;
        best.el.selected = true;
        sel.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
        sel.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
        sel.dispatchEvent(new FocusEvent("blur", { bubbles: true, composed: true }));
        if (sel.value === best.el.value || best.el.selected) {
          sel.style.outline = "2px solid #38bdf8";
          filled++;
        }
      }
    }

    // 3. input[type="radio"] groups
    const radios = queryAllDeep('input[type="radio"]').filter((r) => !r.disabled && isAutofillableElement(r));
    const radioGroups = new Map();
    let unnamedCounter = 0;
    for (const r of radios) {
      let groupKey = r.name ? `name:${r.name}` : "";
      if (!groupKey) {
        const grp = r.closest('fieldset, [role="radiogroup"]') || r.parentElement;
        if (grp) {
          if (!grp.dataset.__radioGroupKey) {
            grp.dataset.__radioGroupKey = `anon:${++unnamedCounter}`;
          }
          groupKey = grp.dataset.__radioGroupKey;
        } else {
          groupKey = `single:${++unnamedCounter}`;
        }
      }
      if (!radioGroups.has(groupKey)) radioGroups.set(groupKey, []);
      radioGroups.get(groupKey).push(r);
    }

    for (const [, groupRadios] of radioGroups.entries()) {
      if (groupRadios.some((r) => r.checked)) continue;

      const first = groupRadios[0];
      const groupContainer =
        first.closest('fieldset, [role="radiogroup"], div, section') || first.parentElement;
      let groupHint = "";
      if (groupContainer) {
        const legend = groupContainer.querySelector("legend");
        const grpLabelledBy = getReferencedText(groupContainer, "aria-labelledby");
        const grpAriaLabel = groupContainer.getAttribute ? (groupContainer.getAttribute("aria-label") || "") : "";
        // Also strip individual radio option label texts so option words don't confuse question detection
        let containerText = extractTextExcludingWidgets(groupContainer);
        for (const r of groupRadios) {
          const rLabel = r.id ? document.querySelector(`label[for="${CSS.escape(r.id)}"]`) : r.closest("label");
          if (rLabel) {
            const rlTxt = getRawText(rLabel);
            if (rlTxt) containerText = containerText.replace(rlTxt, " ");
          }
        }
        groupHint = [
          first.name || "",
          legend ? getRawText(legend) : "",
          grpLabelledBy,
          grpAriaLabel,
          containerText.slice(0, 220),
        ]
          .join(" ")
          .toLowerCase();
      } else {
        groupHint = getFieldHint(first);
      }

      const match = resolveFieldTarget(groupHint, "RADIO", "radio", todayIso);
      if (!match || !match.value) continue;

      const radioOpts = groupRadios.map((r) => {
        let optText = "";
        if (r.id) {
          try {
            const lbl = document.querySelector(`label[for="${CSS.escape(r.id)}"]`);
            if (lbl) optText = getRawText(lbl);
          } catch (e) {}
        }
        if (!optText && r.closest("label")) {
          optText = getRawText(r.closest("label"));
        }
        if (!optText && r.getAttribute("aria-label")) {
          optText = r.getAttribute("aria-label");
        }
        if (!optText && r.nextSibling) {
          optText = (r.nextSibling.textContent || "").trim();
        }
        return { el: r, text: optText || r.value || "", value: r.value || "", disabled: r.disabled };
      });

      const best = findBestOption(radioOpts, match.value);
      if (best) {
        best.el.checked = true;
        best.el.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
        best.el.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
        if (best.el.checked) {
          const lbl = best.el.closest("label") || findLabelFor(best.el);
          if (lbl) lbl.style.outline = "2px solid #38bdf8";
          else best.el.style.outline = "2px solid #38bdf8";
          filled++;
        }
      }
    }

    // 4. [role="combobox"], [aria-haspopup="listbox"], and mat-select widgets (join.com / React Select / MUI / Angular Material)
    const comboboxes = queryAllDeep('[role="combobox"], [aria-haspopup="listbox"], mat-select');
    const seenCombo = new Set();

    for (const cb of comboboxes) {
      if (seenCombo.has(cb)) continue;
      seenCombo.add(cb);
      if (cb.tagName === "SELECT") continue;
      if (cb.disabled || cb.getAttribute("aria-disabled") === "true") continue;
      if (!isAutofillableElement(cb)) continue;

      const existingVal = cb.tagName === "INPUT" ? (cb.value || "").trim() : getRawText(cb);
      const placeholderAttr = (cb.getAttribute("placeholder") || cb.getAttribute("data-placeholder") || "").toLowerCase();
      const looksPlaceholder =
        !existingVal ||
        existingVal.toLowerCase() === placeholderAttr ||
        isPlaceholderOption(existingVal, "");
      if (!looksPlaceholder) continue;

      const match = resolveFieldTargetForElement(cb, cb.tagName, "combobox", todayIso);
      if (!match || !match.value) continue;

      cb.focus();
      cb.click();
      await new Promise((r) => setTimeout(r, 60));

      const findVisibleOptions = () => {
        let found = [];
        const listboxId = cb.getAttribute("aria-controls") || cb.getAttribute("aria-owns");
        if (listboxId) {
          for (const idPart of listboxId.split(/\s+/)) {
            const lb = findByIdInRoot(cb, idPart);
            if (lb && lb.getAttribute("aria-hidden") !== "true") {
              found.push(...Array.from(lb.querySelectorAll('[role="option"], mat-option')));
            }
          }
        }
        if (found.length === 0) {
          const localContainer = cb.closest("div, section, fieldset, mat-form-field") || cb.parentElement;
          if (localContainer) {
            found = Array.from(localContainer.querySelectorAll('[role="listbox"]:not([aria-hidden="true"]) [role="option"], [role="option"], mat-option'));
          }
        }
        if (found.length === 0) {
          const openLbs = queryAllDeep('[role="listbox"], .mat-mdc-select-panel, .mat-select-panel').filter((lb) => {
            if (lb.getAttribute("aria-hidden") === "true" || lb.hidden) return false;
            const st = window.getComputedStyle(lb);
            return st.display !== "none" && st.visibility !== "hidden";
          });
          for (const lb of openLbs) {
            found.push(...Array.from(lb.querySelectorAll('[role="option"], mat-option')));
          }
        }
        return found;
      };

      let optionEls = findVisibleOptions();
      if (optionEls.length === 0 && cb.tagName === "INPUT") {
        setNativeValue(cb, match.value);
        await new Promise((r) => setTimeout(r, 60));
        optionEls = findVisibleOptions();
      }

      if (optionEls.length > 0) {
        const opts = optionEls.map((o) => ({
          el: o,
          text: getRawText(o),
          value: o.getAttribute("data-value") || o.getAttribute("value") || "",
          disabled: o.getAttribute("aria-disabled") === "true",
        }));
        const best = findBestOption(opts, match.value);
        if (best) {
          best.el.click();
          cb.style.outline = "2px solid #38bdf8";
          filled++;
        }
      } else if (cb.tagName === "INPUT" && cb.value && cb.value.trim().length > 0) {
        filled++;
      }
    }
  }

  if (fillFiles && pdfPayloads) {
    function base64ToFile(b64, filename) {
      if (!b64) return null;
      const bin = atob(b64);
      const arr = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
      return new File([arr], filename, { type: "application/pdf" });
    }

    function attachFiles(inputEl, specs) {
      const dt = new DataTransfer();
      let count = 0;
      for (const spec of specs) {
        const file = base64ToFile(spec.b64, spec.name);
        if (file) {
          dt.items.add(file);
          count++;
        }
      }
      if (count > 0) {
        try {
          inputEl.files = dt.files;
          inputEl.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
          inputEl.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
          return inputEl.files && inputEl.files.length > 0 ? inputEl.files.length : 0;
        } catch (e) {
          return 0;
        }
      }
      return 0;
    }

    const CATEGORY_RE = /(lebenslauf|\bcv\b|resume|anschreiben|\bcover\b|motivation|begleitschreiben|zeugnis|arbeitszeugnis|studienzeugnis|transcript|noten|notenspiegel|immatrikulation|studienbescheinigung|leistungsübersicht|leistungsnachweis|certificate|grades|andere|sonstige|\bother\b|weitere|additional|supporting|unterlagen|dokumente|attachments)/;

    function getFileInputLabel(inp) {
      const id = inp.id || "";
      let explicitLabel = findLabelFor(inp);
      if (!explicitLabel && inp.closest) explicitLabel = inp.closest("label");
      if (explicitLabel && CATEGORY_RE.test(getRawText(explicitLabel).toLowerCase())) {
        return getRawText(explicitLabel).toLowerCase();
      }
      const attrHint = `${inp.name || ""} ${id} ${inp.getAttribute("aria-label") || ""} ${getReferencedText(inp, "aria-labelledby")}`.toLowerCase();
      if (CATEGORY_RE.test(attrHint)) return attrHint;

      let cur = inp.parentElement;
      for (let depth = 0; depth < 6 && cur; depth++) {
        const txt = getRawText(cur).toLowerCase();
        if (txt.length > 0 && txt.length <= 220 && CATEGORY_RE.test(txt)) {
          return txt;
        }
        if (cur.parentElement) {
          cur = cur.parentElement;
        } else {
          const root = getRootFor(cur);
          cur = root && root.host ? root.host : null;
        }
      }
      return attrHint;
    }

    const fileInputs = queryAllDeep('input[type="file"]').filter((inp) => !inp.disabled);
    const classified = fileInputs.map((inp) => {
      const hint = getFileInputLabel(inp);
      let role = "unknown";
      if (/(lebenslauf|\bcv\b|resume)/.test(hint)) {
        role = "cv";
      } else if (/(anschreiben|cover\s*letter|\bcover\b|motivation|begleitschreiben)/.test(hint)) {
        role = "cover";
      } else if (/(zeugnis|arbeitszeugnis|studienzeugnis|transcript|noten|notenspiegel|immatrikulation|studienbescheinigung|leistungsübersicht|leistungsnachweis|certificate|grades)/.test(hint)) {
        role = "transcript";
      } else if (/(andere|sonstige|\bother\b|weitere|additional|supporting)/.test(hint)) {
        role = "other";
      } else if (/(unterlagen|dokumente|attachments|dateien|\bfiles\b)/.test(hint)) {
        role = "bundle";
      }
      return { inp, role };
    });

    const hasCvSlot = classified.some((c) => c.role === "cv");
    const hasCoverSlot = classified.some((c) => c.role === "cover");
    const hasTranscriptSlot = classified.some((c) => c.role === "transcript");

    for (const { inp, role } of classified) {
      if (role === "cv") {
        filesAttached += attachFiles(inp, [{ b64: pdfPayloads.cv, name: kit.cv_filename || "Lebenslauf.pdf" }]);
      } else if (role === "cover") {
        filesAttached += attachFiles(inp, [{ b64: pdfPayloads.cover, name: kit.cover_filename || "Anschreiben.pdf" }]);
      } else if (role === "transcript") {
        if (pdfPayloads.transcript) {
          filesAttached += attachFiles(inp, [{ b64: pdfPayloads.transcript, name: kit.transcript_filename || "Studienzeugnis.pdf" }]);
        }
      } else if (role === "other") {
        const otherSpecs = [];
        if (!hasCoverSlot && pdfPayloads.cover) {
          otherSpecs.push({ b64: pdfPayloads.cover, name: kit.cover_filename || "Anschreiben.pdf" });
        }
        if (!hasTranscriptSlot && pdfPayloads.transcript) {
          otherSpecs.push({ b64: pdfPayloads.transcript, name: kit.transcript_filename || "Studienzeugnis.pdf" });
        }
        if (otherSpecs.length > 0) {
          filesAttached += attachFiles(inp, inp.multiple ? otherSpecs : [otherSpecs[0]]);
        }
      } else if (role === "bundle" || (role === "unknown" && fileInputs.length === 1)) {
        const bundleSpecs = [];
        if (!hasCvSlot && pdfPayloads.cv) {
          bundleSpecs.push({ b64: pdfPayloads.cv, name: kit.cv_filename || "Lebenslauf.pdf" });
        }
        if (!hasCoverSlot && pdfPayloads.cover) {
          bundleSpecs.push({ b64: pdfPayloads.cover, name: kit.cover_filename || "Anschreiben.pdf" });
        }
        if (!hasTranscriptSlot && pdfPayloads.transcript) {
          bundleSpecs.push({ b64: pdfPayloads.transcript, name: kit.transcript_filename || "Studienzeugnis.pdf" });
        }
        if (bundleSpecs.length > 0) {
          filesAttached += attachFiles(inp, inp.multiple ? bundleSpecs : [bundleSpecs[0]]);
        }
      }
    }
  }

  let hint = null;
  if (filled === 0 && filesAttached === 0) {
    const isVisibleNode = (el) => {
      if (!el || el.hidden || el.getAttribute("aria-hidden") === "true") return false;
      try {
        const st = window.getComputedStyle(el);
        if (st.display === "none" || st.visibility === "hidden" || parseFloat(st.opacity) === 0) return false;
        if (document.documentElement.getBoundingClientRect().width > 0) {
          const rect = el.getBoundingClientRect();
          if (rect.width <= 1 || rect.height <= 1) return false;
        }
        return true;
      } catch (e) {
        return true;
      }
    };
    const applyTrigger = queryAllDeep('a[href*="#apply"], a[href*="bewerb"], button, [role="button"]').find((el) => {
      if (!isVisibleNode(el)) return false;
      const href = (el.getAttribute("href") || "").toLowerCase();
      const txt = getRawText(el).toLowerCase();
      return href.includes("#apply") || /^(jetzt\s+bewerben|bewerben|apply\s+now|online\s+bewerben)$/.test(txt);
    });
    if (applyTrigger) {
      hint = "apply_trigger";
    } else {
      const cookieBanner = queryAllDeep('#onetrust-banner-sdk, #CybotCookiebotDialog, #usercentrics-root, [id*="cookie" i], [class*="cookie-banner" i], [class*="cookie-consent" i], [aria-label*="cookie" i]').find(isVisibleNode);
      if (cookieBanner) {
        hint = "cookie";
      }
    }
  }

  return hint ? { filled, filesAttached, hint } : { filled, filesAttached };
}

async function attachPdfsToTab(tabId, kit) {
  const [cvB64, coverB64, transcriptB64] = await Promise.all([
    fetchPdfAsBase64(kit.cv_url),
    fetchPdfAsBase64(kit.cover_letter_url),
    fetchPdfAsBase64(kit.transcript_url),
  ]);
  const pdfPayloads = { cv: cvB64, cover: coverB64, transcript: transcriptB64 };
  const results = await chrome.scripting.executeScript({
    target: { tabId, allFrames: true },
    func: autofillInPage,
    args: [kit, pdfPayloads, false, true],
  });
  let totalFiles = 0;
  for (const r of results) {
    if (r.result) totalFiles += r.result.filesAttached || 0;
  }
  return totalFiles;
}

let detectedMailtoTarget = null;

function collectOpenQuestionsInPage() {
  const results = [];
  const seen = new Set();

  function walkAll(selector, root = document) {
    const out = [];
    const walk = (node) => {
      if (!node || !node.querySelectorAll) return;
      for (const el of node.querySelectorAll(selector)) {
        if (!seen.has(el)) {
          seen.add(el);
          out.push(el);
        }
      }
      for (const el of node.querySelectorAll("*")) {
        if (el.shadowRoot) walk(el.shadowRoot);
      }
    };
    walk(root);
    return out;
  }

  function isVisible(el) {
    if (!el || el.disabled || el.readOnly || el.hidden || el.getAttribute("aria-hidden") === "true") return false;
    try {
      const st = window.getComputedStyle(el);
      if (st.display === "none" || st.visibility === "hidden" || parseFloat(st.opacity) === 0) return false;
      if (document.documentElement.getBoundingClientRect().width > 0) {
        const r = el.getBoundingClientRect();
        if (r.width <= 1 || r.height <= 1 || r.left < -999 || r.top < -999) return false;
      }
    } catch (e) {}
    return true;
  }

  function cleanText(node) {
    if (!node) return "";
    return (node.innerText || node.textContent || "").replace(/\s+/g, " ").trim();
  }

  function extractQuestionForField(el) {
    const root = el.getRootNode ? el.getRootNode() : document;
    const id = el.id || "";
    if (id && root.querySelector) {
      try {
        const lbl = root.querySelector(`label[for="${CSS.escape(id)}"]`);
        if (lbl) {
          const t = cleanText(lbl);
          if (t.length >= 6) return t;
        }
      } catch (e) {}
    }
    const closestLbl = el.closest ? el.closest("label") : null;
    if (closestLbl) {
      const clone = closestLbl.cloneNode(true);
      clone.querySelectorAll("input, textarea, select").forEach((n) => n.remove());
      const t = cleanText(clone);
      if (t.length >= 6) return t;
    }
    const ariaLblBy = el.getAttribute("aria-labelledby");
    if (ariaLblBy) {
      const parts = ariaLblBy.split(/\s+/).map((refId) => {
        const target = (root.getElementById ? root.getElementById(refId) : null) || document.getElementById(refId);
        return cleanText(target);
      }).filter(Boolean);
      if (parts.join(" ").length >= 6) return parts.join(" ");
    }
    const ariaLbl = (el.getAttribute("aria-label") || "").trim();
    if (ariaLbl.length >= 10) return ariaLbl;

    // Direkt vorangehende Überschrift / Frage im Container suchen (z. B. h1-h4, p, legend, label)
    let cur = el;
    for (let depth = 0; depth < 6 && cur; depth++) {
      let sib = cur.previousElementSibling;
      let sibSteps = 0;
      while (sib && sibSteps < 4) {
        sibSteps++;
        if (sib.matches && !sib.querySelector("input, textarea, select")) {
          const t = cleanText(sib);
          if (t.length >= 8 && t.length <= 360) return t;
        }
        sib = sib.previousElementSibling;
      }
      const parent = cur.parentElement;
      if (parent && parent.querySelectorAll("textarea, input:not([type='hidden'])").length <= 1) {
        const heading = parent.querySelector("h1, h2, h3, h4, legend, label, [role='heading']");
        if (heading) {
          const t = cleanText(heading);
          if (t.length >= 8 && t.length <= 360) return t;
        }
      }
      cur = parent;
    }
    const ph = (el.placeholder || "").trim();
    if (ph.length >= 10) return ph;
    // Einzel-Frage-Wizard (z.B. join.com / Typeform): einzige sichtbare Textarea -> Hauptüberschrift nutzen
    if (el.tagName === "TEXTAREA" && document.querySelectorAll("textarea").length === 1) {
      const h = document.querySelector("form h1, form h2, main h1, main h2, h2, h1");
      const t = cleanText(h);
      if (t.length >= 8 && t.length <= 360) return t;
    }
    return "";
  }

  const STANDARD_FIELD_RE = /^(vorname|nachname|name|first\s*name|last\s*name|e-?mail|telefon|phone|mobil|plz|postleitzahl|stadt|city|straße|strasse|adresse|address|land|country|gehalt|salary|linkedin|github|portfolio|website|passwort|password|suche|search)\b/i;

  const candidates = walkAll('textarea, input[type="text"], input:not([type])');
  let idx = 0;
  for (const el of candidates) {
    if (!isVisible(el)) continue;
    if ((el.value || "").trim().length > 0) continue;
    const isTextarea = el.tagName === "TEXTAREA";
    const question = extractQuestionForField(el);
    if (!question || question.length < 8) continue;
    if (STANDARD_FIELD_RE.test(question)) continue;
    if (!isTextarea && !question.includes("?") && question.length < 28) continue;

    // Kurze, nicht-numerische ID (damit PiiVault sie niemals als Telefonnummer pseudonymisiert)
    const qid = `caat_q_${idx++}`;
    el.setAttribute("data-caat-qid", qid);
    const maxLen = el.maxLength && el.maxLength > 0 && el.maxLength < 20000 ? el.maxLength : 0;
    results.push({ id: qid, question, max_length: maxLen });
  }
  return results;
}

function applyQuestionAnswersInPage(answers) {
  let filled = 0;
  function findDeepByQid(qid, root = document) {
    if (!root || !root.querySelector) return null;
    const direct = root.querySelector(`[data-caat-qid="${CSS.escape(qid)}"]`);
    if (direct) return direct;
    for (const el of root.querySelectorAll("*")) {
      if (el.shadowRoot) {
        const hit = findDeepByQid(qid, el.shadowRoot);
        if (hit) return hit;
      }
    }
    return null;
  }

  for (const item of answers || []) {
    if (!item || !item.id || !item.answer) continue;
    const el = findDeepByQid(item.id);
    if (!el || (el.value || "").trim().length > 0) continue;
    el.focus();
    el.dispatchEvent(new FocusEvent("focus", { bubbles: true, composed: true }));
    const prevVal = el.value;
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
    if (setter) setter.call(el, item.answer);
    else el.value = item.answer;
    // React 16/17/18 _valueTracker zurücksetzen, damit onChange garantiert feuert
    if (el._valueTracker) {
      el._valueTracker.setValue(prevVal);
    }
    el.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
    el.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
    el.dispatchEvent(new FocusEvent("blur", { bubbles: true, composed: true }));
    el.style.outline = "2px solid #38bdf8";
    filled++;
  }
  return filled;
}

function detectMailtoInPage() {
  const links = Array.from(document.querySelectorAll('a[href^="mailto:"]'));
  if (links.length === 0) return null;
  let best = null;
  let bestScore = -1;
  for (const a of links) {
    const href = (a.getAttribute("href") || "").trim();
    const email = href.slice(7).split("?")[0].trim();
    if (!email || /@(berlinstartupjobs|stellenwerk|arbeitnow|xing|stepstone)\./i.test(email)) continue;
    const text = (a.textContent || "").toLowerCase();
    let score = 1;
    if (/(bewerb|apply|jetzt|now)/.test(text)) score += 3;
    if (href.includes("subject=") || href.includes("body=")) score += 2;
    if (score > bestScore) {
      bestScore = score;
      best = { href, email };
    }
  }
  return best;
}

async function refreshMailtoButton(tabId, kit) {
  const btn = document.getElementById("mailtoBtn");
  if (!btn) return;
  detectedMailtoTarget = null;
  if (kit?.job_url && kit.job_url.startsWith("mailto:")) {
    const email = kit.job_url.slice(7).split("?")[0].trim();
    if (email) detectedMailtoTarget = { href: kit.job_url, email };
  }
  if (!detectedMailtoTarget && tabId) {
    try {
      const res = await chrome.scripting.executeScript({ target: { tabId }, func: detectMailtoInPage });
      if (res && res[0] && res[0].result) detectedMailtoTarget = res[0].result;
    } catch (e) {}
  }
  if (detectedMailtoTarget) {
    btn.style.display = "block";
    btn.innerHTML = `Mail an ${detectedMailtoTarget.email} <kbd class="kbd">E</kbd>`;
  } else {
    btn.style.display = "none";
  }
}

if (
  typeof chrome !== "undefined" &&
  chrome.tabs &&
  chrome.scripting &&
  typeof document !== "undefined" &&
  document.getElementById("fillBtn")
) {
  const appSelectEl = document.getElementById("appSelect");
  if (appSelectEl) {
    appSelectEl.onchange = async () => {
      const selectedId = appSelectEl.value;
      const statusEl = document.getElementById("statusMsg");
      stopPollTimer();
      if (!selectedId) return;
      try {
        activeKit = await fetchKitById(selectedId);
        fetch(`${API_BASE}/api/apply-kit/select/${selectedId}`, { method: "POST" }).catch(() => {});
        updateMatchBadge("manual");
        updatePdfBadge(activeKit);
        if (statusEl) {
          statusEl.style.color = "#94a3b8";
          statusEl.textContent = `${activeKit.company} ausgewählt.`;
        }
        startPollForKit(activeKit.app_id);
      } catch (err) {
        if (statusEl) {
          statusEl.style.color = "#f87171";
          statusEl.textContent = `Fehler: ${err.message}`;
        }
      }
    };
  }

  document.getElementById("fillBtn").onclick = async () => {
    const selectEl = document.getElementById("appSelect");
    const selectedId = selectEl && selectEl.value ? selectEl.value : activeKit?.app_id;
    if (!selectedId && !activeKit) return;

    const statusEl = document.getElementById("statusMsg");
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab?.id) return;

    stopPollTimer();

    try {
      const kitUrl = selectedId
        ? `${API_BASE}/api/apply-kit/${selectedId}`
        : `${API_BASE}/api/apply-kit/active`;
      const freshRes = await fetch(kitUrl);
      if (!freshRes.ok) {
        throw new Error(`Apply-Kit nicht ladbar (HTTP ${freshRes.status})`);
      }
      const fetchedKit = await freshRes.json();
      const expectedId = String(selectedId || fetchedKit.app_id || "");
      const currentSelect = document.getElementById("appSelect");
      if (currentSelect && currentSelect.value && expectedId && String(currentSelect.value) !== expectedId) {
        return;
      }
      activeKit = fetchedKit;
      updatePdfBadge(activeKit);

      if (activeKit.tailoring_in_progress) {
        const textResults = await chrome.scripting.executeScript({
          target: { tabId: tab.id, allFrames: true },
          func: autofillInPage,
          args: [activeKit, null, true, false],
        });
        let totalFields = 0;
        for (const r of textResults) {
          if (r.result) totalFields += r.result.filled || 0;
        }
        const postFillSelect = document.getElementById("appSelect");
        if (postFillSelect && postFillSelect.value && expectedId && String(postFillSelect.value) !== expectedId) {
          return;
        }
        statusEl.style.color = "#fbbf24";
        statusEl.textContent = `⏳ ${totalFields} Felder eingefügt — warte auf fertige PDFs...`;

        stopPollTimer();
        pollTimer = setInterval(async () => {
          try {
            const appSelect = document.getElementById("appSelect");
            if (appSelect && appSelect.value && expectedId && String(appSelect.value) !== expectedId) {
              stopPollTimer();
              return;
            }
            const r = await fetch(kitUrl);
            if (!r.ok) return;
            const polledKit = await r.json();
            const appSelectAfter = document.getElementById("appSelect");
            if (appSelectAfter && appSelectAfter.value && expectedId && String(appSelectAfter.value) !== expectedId) {
              stopPollTimer();
              return;
            }
            activeKit = polledKit;
            updatePdfBadge(activeKit);
            if (!activeKit.tailoring_in_progress) {
              stopPollTimer();
              const totalFiles = await attachPdfsToTab(tab.id, activeKit);
              const appSelectFinal = document.getElementById("appSelect");
              if (appSelectFinal && appSelectFinal.value && expectedId && String(appSelectFinal.value) !== expectedId) {
                return;
              }
              statusEl.style.color = "#34d399";
              statusEl.textContent = `✓ ${totalFields} Felder & ${totalFiles} PDFs eingefügt!`;
            }
          } catch (e) {}
        }, 1500);
        return;
      }

      statusEl.style.color = "#38bdf8";
      statusEl.textContent = "Lade PDFs & fülle Formular aus...";
      const [cvB64, coverB64, transcriptB64] = await Promise.all([
        fetchPdfAsBase64(activeKit.cv_url),
        fetchPdfAsBase64(activeKit.cover_letter_url),
        fetchPdfAsBase64(activeKit.transcript_url),
      ]);
      const pdfPayloads = { cv: cvB64, cover: coverB64, transcript: transcriptB64 };

      const results = await chrome.scripting.executeScript({
        target: { tabId: tab.id, allFrames: true },
        func: autofillInPage,
        args: [activeKit, pdfPayloads, true, true],
      });
      let totalFields = 0;
      let totalFiles = 0;
      let pageHint = null;
      for (const r of results) {
        if (r.result) {
          totalFields += r.result.filled || 0;
          totalFiles += r.result.filesAttached || 0;
          if (!pageHint && r.result.hint) pageHint = r.result.hint;
        }
      }
      if (totalFields === 0 && totalFiles === 0 && pageHint === "apply_trigger") {
        statusEl.style.color = "#fbbf24";
        statusEl.textContent = "0 Felder ausgefüllt — bitte zuerst auf „Jetzt bewerben“ klicken, um das Formular zu öffnen.";
      } else if (totalFields === 0 && totalFiles === 0 && pageHint === "cookie") {
        statusEl.style.color = "#fbbf24";
        statusEl.textContent = "0 Felder ausgefüllt — Cookie-Banner blockiert evtl. das Formular. Bitte erst akzeptieren.";
      } else {
        statusEl.style.color = "#34d399";
        statusEl.textContent = `✓ ${totalFields} Felder & ${totalFiles} PDFs eingefügt!`;
      }
    } catch (err) {
      statusEl.style.color = "#f87171";
      statusEl.textContent = `Fehler: ${err.message}`;
    }
  };

  const answerQuestionsBtn = document.getElementById("answerQuestionsBtn");
  if (answerQuestionsBtn) {
    answerQuestionsBtn.onclick = async () => {
      const statusEl = document.getElementById("statusMsg");
      answerQuestionsBtn.disabled = true;
      answerQuestionsBtn.textContent = "Suche offene Fragen...";
      statusEl.style.color = "#38bdf8";
      statusEl.textContent = "Scanne Formular nach offenen Fragen...";
      try {
        const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
        if (!tab) throw new Error("Kein aktiver Tab gefunden.");

        const scanRes = await chrome.scripting.executeScript({
          target: { tabId: tab.id, allFrames: true },
          func: collectOpenQuestionsInPage,
        });
        const questions = [];
        for (const r of scanRes) {
          if (Array.isArray(r.result)) questions.push(...r.result);
        }
        if (questions.length === 0) {
          statusEl.style.color = "#94a3b8";
          statusEl.textContent = "Keine leeren offenen Fragefelder gefunden.";
          return;
        }

        answerQuestionsBtn.textContent = `Beantworte ${questions.length} Frage(n) (pseudonymisiert)...`;
        statusEl.textContent = `${questions.length} offene Frage(n) gefunden — generiere Antworten...`;

        const res = await fetch(`${API_BASE}/api/apply-kit/answer-questions`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            app_id: activeKit?.app_id || null,
            questions,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "HTTP " + res.status);

        const applyRes = await chrome.scripting.executeScript({
          target: { tabId: tab.id, allFrames: true },
          func: applyQuestionAnswersInPage,
          args: [data.answers || []],
        });
        let filledCount = 0;
        for (const r of applyRes) {
          filledCount += Number(r.result || 0);
        }
        statusEl.style.color = "#34d399";
        statusEl.textContent = `✓ ${filledCount} offene Frage(n) mit KI beantwortet!`;
      } catch (err) {
        statusEl.style.color = "#f87171";
        statusEl.textContent = `Fehler: ${err.message}`;
      } finally {
        answerQuestionsBtn.disabled = false;
        answerQuestionsBtn.innerHTML = 'Offene Fragen mit KI beantworten <kbd class="kbd">Q</kbd>';
      }
    };
  }

  document.getElementById("cpEmail").onclick = (e) =>
    copyText(e.target, activeKit?.profile?.apply_email || activeKit?.profile?.email);
  document.getElementById("cpPhone").onclick = (e) =>
    copyText(e.target, activeKit?.profile?.phone);
  document.getElementById("cpWebsite").onclick = (e) =>
    copyText(e.target, activeKit?.profile?.portfolio_url || activeKit?.profile?.linkedin_url || activeKit?.profile?.github_url);
  document.getElementById("cpAvail").onclick = (e) =>
    copyText(e.target, activeKit?.profile?.availability);
  document.getElementById("cpWageAnnual").onclick = (e) =>
    copyText(e.target, activeKit?.expected_annual_wage_text || activeKit?.expected_annual_wage_num || "15.000 €");
  document.getElementById("cpCover").onclick = (e) =>
    copyText(e.target, activeKit?.cover_letter_text);

  document.getElementById("markDoneBtn").onclick = async () => {
    const statusEl = document.getElementById("statusMsg");
    const btn = document.getElementById("markDoneBtn");
    if (!activeKit?.app_id) {
      statusEl.style.color = "#f87171";
      statusEl.textContent = "Keine aktive Stelle geladen.";
      return;
    }
    btn.disabled = true;
    btn.textContent = "Speichere...";
    try {
      const res = await fetch(`${API_BASE}/api/applications/${activeKit.app_id}/mark-applied`, { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "HTTP " + res.status);
      statusEl.style.color = "#34d399";
      statusEl.textContent = `${activeKit.company} auf „${data.new_status}“ gesetzt!`;
      btn.textContent = "✓ Als „Beworben“ markiert";
      if (appSelectEl) {
        const opt = Array.from(appSelectEl.options).find((o) => o.value === String(activeKit.app_id));
        if (opt) {
          opt.textContent = `${activeKit.company} — ${activeKit.position} [${data.new_status}]`;
        }
      }
      try {
        const trackerTabs = await chrome.tabs.query({ url: ["http://127.0.0.1:8000/*", "http://localhost:8000/*"] });
        for (const t of trackerTabs) {
          if (t.id) chrome.tabs.reload(t.id);
        }
      } catch (e) {}
    } catch (err) {
      statusEl.style.color = "#f87171";
      statusEl.textContent = `Fehler: ${err.message}`;
      btn.textContent = "Als „Beworben“ markieren";
    } finally {
      btn.disabled = false;
    }
  };

  const mailtoBtn = document.getElementById("mailtoBtn");
  if (mailtoBtn) {
    mailtoBtn.onclick = async () => {
      const statusEl = document.getElementById("statusMsg");
      if (!activeKit?.app_id || !detectedMailtoTarget) return;
      mailtoBtn.disabled = true;
      mailtoBtn.textContent = "Erstelle Mail-Paket...";
      try {
        const res = await fetch(`${API_BASE}/api/applications/${activeKit.app_id}/mail-draft`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ to: detectedMailtoTarget.email }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "HTTP " + res.status);
        if (data.body) {
          try { await navigator.clipboard.writeText(data.body); } catch (e) {}
        }
        if (data.window_launched) {
          statusEl.style.color = "#34d399";
          statusEl.textContent = `✓ Thunderbird-Fenster (+ CV) für ${data.to} geöffnet!`;
        } else if (data.draft_created) {
          statusEl.style.color = "#34d399";
          statusEl.textContent = `✓ Entwurf in Thunderbird (+ CV) für ${data.to} angelegt!`;
        } else {
          chrome.tabs.create({ url: data.mailto_url });
          statusEl.style.color = "#38bdf8";
          statusEl.textContent = `✓ Mail-Client geöffnet & Anschreiben kopiert — CV manuell anhängen.`;
        }
      } catch (err) {
        statusEl.style.color = "#f87171";
        statusEl.textContent = `Fehler: ${err.message}`;
      } finally {
        mailtoBtn.disabled = false;
        mailtoBtn.innerHTML = `Mail an ${detectedMailtoTarget.email} <kbd class="kbd">E</kbd>`;
      }
    };
  }

  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const tag = (document.activeElement?.tagName || "").toUpperCase();
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    const k = e.key.toLowerCase();
    if (k === "f") {
      e.preventDefault();
      document.getElementById("fillBtn")?.click();
    } else if (k === "q") {
      e.preventDefault();
      document.getElementById("answerQuestionsBtn")?.click();
    } else if (k === "m") {
      e.preventDefault();
      document.getElementById("markDoneBtn")?.click();
    } else if (k === "e" && mailtoBtn && mailtoBtn.style.display !== "none") {
      e.preventDefault();
      mailtoBtn.click();
    } else if (k === "c") {
      e.preventDefault();
      const fold = document.getElementById("snippetsFold");
      if (fold) fold.open = true;
      document.getElementById("cpCover")?.click();
    }
  });

  loadActiveKit();
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { autofillInPage, matchApplicationToTab };
}
