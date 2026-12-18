"use strict";

const byId = (id) => document.getElementById(id);
const question = byId("question");
const timeline = byId("timeline");
const sourcesPanel = byId("sources");
const sourceToggle = byId("source-toggle");
const compact = matchMedia("(max-width: 800px)");
const chatEvents = "application/x-ndjson";
const searchMessages = {
  knowledge_base: "بدور على مصادر في قاعدة المعرفة…",
  web: "بدور على مصادر للسؤال على النت…",
};
let session = "";
try {
  session = sessionStorage.getItem("finchat.session") || "";
} catch {
  // Restricted storage still permits an in-memory conversation.
}

function setSession(token) {
  session = token;
  try {
    if (token) sessionStorage.setItem("finchat.session", token);
    else sessionStorage.removeItem("finchat.session");
  } catch {
    // Keep the current tab usable when browser storage is blocked.
  }
}
let current = null;

function element(tag, text = "", className = "") {
  const item = document.createElement(tag);
  item.textContent = text;
  if (className) item.className = className;
  return item;
}

function link(label, url) {
  const parsed = new URL(url);
  if (parsed.protocol !== "https:") return element("span", label);
  const item = element("a", label);
  item.href = parsed.href;
  item.target = "_blank";
  item.rel = "noopener noreferrer";
  return item;
}

function showSources(open) {
  sourcesPanel.toggleAttribute("data-open", open);
  sourceToggle.setAttribute("aria-expanded", String(open));
}

sourceToggle.addEventListener("click", () => {
  const open = !sourcesPanel.hasAttribute("data-open");
  showSources(open);
  if (open) {
    byId("source-close").focus({preventScroll: true});
    sourcesPanel.scrollIntoView({block: "nearest"});
  }
});

byId("source-close").addEventListener("click", () => {
  showSources(false);
  sourceToggle.focus();
});

function sourceCards(sources, references, active) {
  const records = sources.length ? sources : references;
  const region = byId("source-list");
  byId("empty-sources").hidden = records.length > 0;
  const count = byId("source-count");
  count.hidden = !records.length;
  count.textContent = sources.length ? String(records.length) : "مراجع مرتبطة";
  const mobileCount = byId("mobile-source-count");
  mobileCount.hidden = !records.length;
  mobileCount.textContent = String(records.length);
  region.replaceChildren(...records.map((source) => {
    const card = element("details", "", sources.length ? "source-card" : "source-card reference");
    card.open = source.number === active;
    const summary = element("summary");
    if (sources.length) {
      const number = element("span", String(source.number), "source-number");
      number.dir = "ltr";
      summary.append(number);
    }
    const title = element("span", source.title);
    title.dir = "auto";
    summary.append(title);
    card.append(summary);
    const detail = element("div", "", "source-detail");
    const metadata = [source.authors.join("، "), source.publisher, source.published, source.locator].filter(Boolean);
    const details = element("small", metadata.join(" · "));
    details.dir = "auto";
    detail.append(details);
    const excerpt = element("p", source.excerpt);
    excerpt.dir = "auto";
    detail.append(excerpt);
    if (source.cell) {
      const c=source.cell;
      const location=element("p", "صفحة "+c.page+" · جدول "+c.table+" · صف "+c.row+" · عمود "+c.column);
      const raw=element("p", [c.period,c.raw,c.unit].join(" · "));
      raw.dir="ltr";
      detail.append(location,raw);
    }
    if (source.url) detail.append(link("افتح المصدر", source.url));
    if (source.license) {
      detail.append(link("رخصة المصدر", source.license));
      detail.append(element("small", [source.rights_holder, source.modifications].filter(Boolean).join(" · ")));
    }
    card.append(detail);
    return card;
  }));
  if (active) {
    if (compact.matches) showSources(true);
    const opened = region.querySelector("details[open]");
    if (opened) {
      const header = opened.querySelector("summary");
      header.focus({preventScroll: true});
      opened.scrollIntoView({block: "nearest"});
    }
  }
}

function addMessage(text, style) {
  const message = element("article", text, "message " + style);
  if (text) message.dir = "auto";
  byId("messages").append(message);
  timeline.scrollTop = timeline.scrollHeight;
  return message;
}

function showAnswer(result, placeholder) {
  placeholder.removeAttribute("role");
  placeholder.className = "message answer";
  placeholder.replaceChildren();
  const labels = {reported_value:"قيمة من جدول منشور",verified_calculation:"حساب موثّق", calculation:"حساب", general_method:"طريقة عامة",
    official_data:"بيانات رسمية", private_fact:"من ملف الشركة", advisory_boundary:"حدود المساعدة",
    cited_evidence:"دليل بمصدر", guidance:"إرشاد"};
  for (const [index,block] of result.blocks.entries()) {
    const label = labels[result.block_types?.[index] || block.kind];
    if (label) placeholder.append(element("small",label,"block-type"));
    const numbers = new Set(block.citations);
    const text = block.text.replace(/\s*\[\s*(\d+)\s*\]/g, (marker, number) =>
      numbers.has(Number(number)) ? "" : marker
    ).trim();
    const paragraph = element("p", text, "answer-block");
    paragraph.dir = "auto";
    for (const number of numbers) {
      const button = element("button", String(number), "citation");
      button.type = "button";
      button.setAttribute("aria-label", "عرض المصدر " + number);
      button.addEventListener("click", () => sourceCards(result.sources, result.references, number));
      paragraph.append(button);
    }
    placeholder.append(paragraph);
  }
  if (result.intent === "identity" && result.developer_url) {
    const profile = element("p", "", "answer-block");
    const developer = link("GitHub · Abdelrhman-Ameen", result.developer_url);
    developer.dir = "ltr";
    profile.append(developer);
    placeholder.append(profile);
  }
  if (result.calculation?.formula) {
    const receipt = element("details","","receipt");
    receipt.append(element("summary","تفاصيل الحسبة"));
    const formula = element("p",result.calculation.formula);
    formula.dir = "ltr";
    receipt.append(formula);
    for (const assumption of result.calculation.assumptions || []) receipt.append(element("p",assumption));
    placeholder.append(receipt);
  }
  if (result.audit?.id && !company && result.route !== "conversation") {
    const controls = element("details","","feedback");
    controls.append(element("summary","الإبلاغ عن مشكلة"));
    for (const [code,title] of [["number","رقم غلط"],["source","مصدر قديم"],["missing","معلومة ناقصة"]]) {
      const button = element("button",title);
      button.type = "button";
      button.addEventListener("click",async () => {
        try {
          const response = await fetch("/api/feedback/"+result.audit.id+"/"+code,{method:"POST"});
          controls.textContent = response.ok ? "اتسجل البلاغ محليًا من غير نص السؤال." : "تعذّر تسجيل البلاغ.";
        } catch { controls.textContent = "تعذّر الاتصال بالسيرفر."; }
      });
      controls.append(button);
    }
    placeholder.append(controls);
  }
  if (result.advisory) {
    placeholder.append(element("small",labels[result.advisory.kind],"block-type"),
                       element("p",result.advisory.text,"limit"));
  }
  if (result.limitations) {
    const limit = element("p", result.limitations, "limit");
    limit.dir = "auto";
    placeholder.append(limit);
  }
  sourceCards(result.sources, result.references);
  timeline.scrollTop = timeline.scrollHeight;
}

function enableSend() {
  byId("send").disabled = current !== null || !question.value.trim() || !!(company && !company.profile);
  const counter = byId("length");
  counter.hidden = question.value.length === 0;
  counter.textContent = `${question.value.length} / ${question.maxLength}`;
}

async function readChatResponse(response, onSearch) {
  if (!response.headers.get("Content-Type")?.startsWith(chatEvents) || !response.body) {
    const result = await response.json();
    if (!response.ok) throw new Error(result.error?.message || result.detail || "الطلب ماكملش.");
    return result;
  }

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let pendingLine = "";
  try {
    while (true) {
      const {value, done} = await reader.read();
      if (done) throw new Error("الرد ماكملش. جرّب تاني.");
      const lines = (pendingLine + value).split("\n");
      pendingLine = lines.pop();
      for (const line of lines) {
        if (!line) continue;
        const event = JSON.parse(line);
        if (event.type === "search") onSearch(event.source);
        if (event.type === "verified_calculation") onSearch(null, event.text);
        if (event.type === "result") {
          if (event.http_status >= 400) {
            throw new Error(event.data.error?.message || event.data.detail || "الطلب ماكملش.");
          }
          return event.data;
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}

// Company mode has its own endpoint. Never fall back to a public prompt on a read error.
let company = null;
let fileVersion = 0;
const fileInput = byId("profile-file");
const period = byId("profile-period");
const note = byId("profile-note");
const privacy = byId("privacy-note");
const publicNotice = privacy.textContent;

function unlinkCompany() {
  fileVersion++;
  current?.abort();
  current = null;
  company = null;
  if (session) fetch("/api/session",{method:"DELETE",headers:{"X-FinChat-Session":session}}).catch(()=>{});
  setSession("");
  byId("policy-option").hidden = true;
  byId("include-policy").checked = false;
  fileInput.value = "";
  question.value = "";
  period.replaceChildren();
  period.hidden = byId("profile-remove").hidden = true;
  privacy.textContent = publicNotice;
  note.textContent = "ملف JSON مُراجع من مستورد FinVision";
  byId("messages").replaceChildren();
  byId("welcome").hidden = false;
  sourceCards([], []);
  enableSend();
}

byId("profile-remove").addEventListener("click", unlinkCompany);
fileInput.addEventListener("change", async () => {
  const file = fileInput.files[0];
  if (!file) return;
  unlinkCompany();
  const version = fileVersion;
  company = {loading: true};
  enableSend();
  try {
    if (file.size > 16 * 1024 * 1024) throw new Error();
    const data = JSON.parse(await file.text());
    if (version !== fileVersion) return;
    const profile = data.profile || data;
    if (profile.schema !== "finvision.company.v1" || profile.unit !== "base_currency_unit"
        || !Array.isArray(profile.periods) || !profile.periods.length || !Array.isArray(profile.facts)) throw new Error();
    for (const row of profile.periods) {
      period.append(element("option", [row.period_end, row.currency, row.basis].join(" · ")));
    }
    // Prefer the latest actual reporting period over opening balances. Do not
    // reorder the array since the API request uses the original selected index.
    const actual = profile.periods.map((row, index) => ({row, index}))
      .filter(({row}) => row.basis === "actual")
      .sort((a, b) => String(b.row.period_end).localeCompare(String(a.row.period_end)));
    if (actual.length) period.selectedIndex = actual[0].index;
    company = {profile};
    byId("policy-option").hidden = false;
    period.hidden = byId("profile-remove").hidden = false;
    note.textContent = String(profile.company || "بيانات الشركة").slice(0, 65);
    privacy.textContent = "الملف والسؤال بيفضلوا محليًا. جرّب رأس المال العامل أو نسبة التداول. إضافة الفائدة اختيارية.";
    byId("welcome").hidden = true;
    question.focus();
  } catch {
    if (version !== fileVersion) return;
    // A rejected attachment must not silently downgrade to public chat.
    company = {invalid: true};
    period.replaceChildren();
    byId("profile-remove").hidden = false;
    note.textContent = "تعذّر قراءة الملف. اختار ملف شركة مُراجع أو افصله للرجوع للمحادثة.";
  }
  enableSend();
});

async function askCompany(text, request, placeholder) {
  const profile = company.profile;
  const {period_end, currency, basis} = profile.periods[period.selectedIndex];
  const response = await fetch("/api/company/evidence", {
    method: "POST", signal: request.signal, headers: {"Content-Type":"application/json"},
    body: JSON.stringify({profile, period_end, currency, basis, question:text, include_policy:byId("include-policy").checked}),
  });
  if (!response.ok) throw new Error("راجع الفترة والتعارضات في ملف الشركة قبل استخدام البند.");
  const data = await response.json();
  if (current !== request) return;
  const blocks = [], sources = [];
  for (const item of data.items) {
    const number = sources.length + 1;
    const location = item.sources.map(s => [s.sheet, s.cell].join("!")).join(" · ");
    const amount = Number(item.amount).toLocaleString("en-US", {minimumFractionDigits:2, maximumFractionDigits:2});
    blocks.push({kind:"private_fact", text: [item.field, amount, currency, period_end, basis].join(" · "), citations:[number]});
    sources.push({number, title:location, authors:[], published:period_end, locator:basis, excerpt:item.amount});
  }
  for (const calc of data.calculations || []) {
    const citations = calc.fields.map(field=>data.items.findIndex(item=>item.field===field)+1);
    blocks.push({kind:"verified_calculation",text:calc.formula+" = "+calc.value+" "+calc.unit,citations});
  }
  if (data.method) {
    const number = sources.length+1;
    sources.push({...data.method.source,number});
    blocks.push({kind:"general_method",text:data.method.text,citations:[number]});
  }
  if (data.official) {
    const number = sources.length+1;
    sources.push({...data.official,number,authors:[],locator:"CBE",excerpt:data.official.text});
    blocks.push({kind:"official_data",text:data.official.text,citations:[number]});
  }
  let limitations = data.items.length || data.calculations?.length ? "من ملف الشركة المحدد. القيم المعروضة مقربة لمنزلتين." :
    (data.unmapped.length ? "البند محتاج مراجعة الربط في المستورد." : "ما لقيتش بند مطابق في الفترة دي. جرّب اسم البند المسجل.");
  if (data.needs_schedule) limitations = "تحديد شهر العجز محتاج رصيد افتتاحي وجدول تحصيل ومدفوعات شهري وحد الأمان. القوائم السنوية وحدها ما تكفيش.";
  if (data.missing?.length) limitations += " بعض البنود المطلوبة ناقصة أو المقام غير صالح للحساب.";
  if (data.policy_unavailable) limitations += " تعذّر التحقق من بيان حديث.";
  if (data.official) limitations += " سعر البنك المركزي مش عرض تمويل لشركتك.";
  showAnswer({blocks, sources, references:[], limitations}, placeholder);
}

async function send(event) {
  event.preventDefault();
  const text = question.value.trim();
  if (!text || current || (company && !company.profile)) return;
  const request = new AbortController();
  current = request;
  question.value = "";
  enableSend();
  byId("welcome").hidden = true;
  addMessage(text, "ask");
  const placeholder = addMessage("بجهّز الرد…", "pending");
  placeholder.setAttribute("role", "status");
  try {
    if (company) return await askCompany(text, request, placeholder);
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: {"Content-Type": "application/json", Accept: chatEvents},
      body: JSON.stringify({question: text, session}),
      signal: request.signal,
    });
    if (response.status === 409 && current === request) {
      setSession("");
      throw new Error("الجلسة انتهت. ابعت سؤالك تاني مع التفاصيل اللي محتاجها.");
    }
    let verified = "";
    const result = await readChatResponse(response, (source, preview) => {
      if (request !== current) return;
      if (preview) verified = preview + "\n";
      placeholder.textContent = verified + (searchMessages[source] || "براجع المصادر…");
    });
    if (request !== current) return;
    if (result.context_update?.session) {
      setSession(result.context_update.session);
    }
    showAnswer(result, placeholder);
  } catch (error) {
    if (request !== current || error.name === "AbortError") return;
    placeholder.className = "message error";
    placeholder.removeAttribute("role");
    placeholder.textContent = error instanceof TypeError ? "الاتصال بالسيرفر اتقطع. جرّب تاني." : error.message;
    if (!question.value.trim()) question.value = text;
  } finally {
    if (request === current) {
      current = null;
      enableSend();
      question.focus({preventScroll: true});
    }
  }
}

byId("ask").addEventListener("submit", send);
question.addEventListener("input", enableSend);
question.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if (!current && question.value.trim()) byId("ask").requestSubmit();
  }
});

document.querySelectorAll(".suggestion").forEach((button) => {
  button.addEventListener("click", () => {
    question.value = button.querySelector(".suggestion-text").textContent.trim();
    enableSend();
    question.focus();
  });
});

byId("reset").addEventListener("click", () => {
  unlinkCompany();
  showSources(false);
  enableSend();
  question.focus();
});

enableSend();
fetch("/api/status")
  .then((response) => {
    if (!response.ok) throw new Error();
    return response.json();
  })
  .then((status) => {
    const availability = byId("availability");
    const text = byId("availability-text");
    availability.title = status.model;
    if (status.provider === "ollama") {
      text.textContent = status.ready ? "شغّال محليًا" : "الموديل المحلي مش متاح";
    } else {
      text.textContent = status.ready ? "Gemini · جاهز" : "مفتاح Gemini محتاج إعداد";
    }
    availability.dataset.state = status.ready ? "ready" : "issue";
  })
  .catch(() => {
    byId("availability-text").textContent = "تعذر الاتصال بالسيرفر";
    byId("availability").dataset.state = "issue";
  });
