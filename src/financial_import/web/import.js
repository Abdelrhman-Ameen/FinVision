"use strict";

const $ = (id) => document.getElementById(id);
const api = "/api/financial-statements";
const maxBatchFiles = 8;
let fields = {};
let analysis = null;
let periodControls = [];
let mappingControls = new Map();
let finalData = null;
let profile = null;
let ratioDefinitions = {};
let requestRun = 0;

function node(tag, value = "") {
  const element = document.createElement(tag);
  element.textContent = value;
  return element;
}

function status(id, message, error = false) {
  $(id).textContent = message;
  $(id).classList.toggle("error", error);
}

function safeCell(value) {
  return value && typeof value === "object" ? JSON.stringify(value) : String(value ?? "");
}

async function request(path, options = {}) {
  const response = await fetch(api + path, options);
  const result = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(typeof result?.detail === "string" ? result.detail : "The request failed. Please try again.");
  }
  return result;
}

function choice(select, items) {
  select.replaceChildren(...items.map(([value, label]) => {
    const option = node("option", label);
    option.value = value;
    return option;
  }));
}

function invalidateResult() {
  profile = null;
  finalData = null;
  $("results").hidden = true;
  $("reviewed").checked = false;
  status("confirm-status", "");
}

function typeLabel(type) {
  return {
    income_statement: "Income statement",
    balance_sheet: "Balance sheet",
    cash_flow_statement: "Cash flow statement",
  }[type] ?? type;
}

function layoutLabel(layout) {
  return {
    periods_as_rows: "Periods in rows",
    periods_as_columns: "Periods in columns",
    long: "Long format",
  }[layout] ?? layout;
}

function renderPeriods() {
  periodControls = [];
  const body = $("period-review");
  body.replaceChildren();
  for (const statement of analysis.statements) {
    for (const period of statement.periods) {
      const row = node("tr");
      const source = node("td", statement.source_filename + " · " + statement.sheet);
      source.append(node("small", layoutLabel(statement.layout)));
      if (period.metadata_source) source.append(node("small", period.metadata_source));
      row.append(source, node("td", typeLabel(statement.statement_type)));

      const start = document.createElement("input");
      start.type = "date";
      start.value = period.period_start ?? "";
      start.setAttribute("aria-label", "Period start for " + statement.sheet);

      const end = document.createElement("input");
      end.type = "date";
      end.value = period.period_end ?? "";
      end.required = true;
      end.setAttribute("aria-label", "Period end for " + statement.sheet);

      const basis = document.createElement("input");
      basis.type = "text";
      basis.value = period.basis ?? "";
      basis.placeholder = "actual / forecast / opening";
      basis.maxLength = 40;
      basis.required = true;
      basis.setAttribute("aria-label", "Period basis for " + statement.sheet);

      const currency = document.createElement("input");
      currency.type = "text";
      currency.value = period.currency ?? "";
      currency.dataset.defaulted = period.currency ? "false" : "true";
      currency.maxLength = 3;
      currency.pattern = "[A-Za-z]{3}";
      currency.dir = "ltr";
      currency.required = true;
      currency.setAttribute("aria-label", "Period currency for " + statement.sheet);
      if (currency.dataset.defaulted === "true") {
        currency.className = "assumed-value";
        currency.title = "Default value — verify against the source file";
      }

      const scale = document.createElement("select");
      choice(scale, [["", "Select a unit"], ["1", "Units"], ["1000", "Thousands"], ["1000000", "Millions"]]);
      scale.value = period.scale ? String(period.scale) : "";
      scale.dataset.defaulted = period.scale ? "false" : "true";
      scale.required = true;
      scale.setAttribute("aria-label", "Unit multiplier for " + statement.sheet);
      if (scale.dataset.defaulted === "true") {
        scale.className = "assumed-value";
        scale.title = "Default value — verify against the source file";
      }

      for (const control of [start, end, basis, currency, scale]) {
        const cell = node("td");
        cell.append(control);
        row.append(cell);
        control.addEventListener("input", () => {
          if (control === currency || control === scale) clearDefaultMarker(control);
          invalidateResult();
        });
        control.addEventListener("change", () => {
          if (control === currency || control === scale) clearDefaultMarker(control);
          invalidateResult();
        });
      }
      periodControls.push({id: period.id, start, end, basis, currency, scale});
      body.append(row);
    }
  }
}

function clearDefaultMarker(control) {
  control.dataset.defaulted = "false";
  control.classList.remove("assumed-value");
  control.removeAttribute("title");
}

function renderMappings() {
  mappingControls = new Map();
  const container = $("mapping-review");
  container.replaceChildren();
  for (const statement of analysis.statements) {
    const details = document.createElement("details");
    details.open = true;
    const summary = node("summary", `${statement.source_filename} · ${statement.sheet} — ${typeLabel(statement.statement_type)} (${statement.items.length} items)`);
    details.append(summary);
    const scroll = node("div");
    scroll.className = "scroll mapping-scroll";
    const table = node("table");
    const thead = node("thead");
    const headings = node("tr");
    for (const label of ["Source line item", "Values and periods", "Model suggestion", "Standardized item"]) headings.append(node("th", label));
    thead.append(headings);
    table.append(thead);
    const body = node("tbody");
    for (const item of statement.items) {
      const row = node("tr");
      row.append(node("td", item.label));
      const valuesCell = node("td", String(item.values.length));
      const samples = item.values.slice(0, 3).map((value) => `${value.amount ?? "Formula value unavailable"} (${value.source_cell})`).join(", ");
      if (samples) valuesCell.append(node("small", samples));
      row.append(valuesCell);
      const suggestions = item.suggestions ?? [];
      const suggestionCell = node("td");
      if (suggestions.length) {
        const first = suggestions[0];
        const score = first.method === "exact_alias" ? "alias" : `similarity ${first.score.toFixed(3)}`;
        const method = first.method === "exact_alias" ? "Exact name match" : first.method === "embedding" ? "multilingual-e5-small" : "Text similarity";
        suggestionCell.append(node("span", `${fields[first.field]?.label ?? first.field} · ${score}`), node("small", method));
      } else {
        suggestionCell.textContent = "No clear suggestion. Choose an item manually or skip this line.";
      }
      row.append(suggestionCell);

      const selector = document.createElement("select");
      selector.setAttribute("aria-label", "Map " + item.label);
      choice(selector, [["", "Keep as unmapped"], ...Object.entries(fields).map(([key, spec]) => [key, spec.label])]);
      const exact = suggestions.filter((candidate) => candidate.method === "exact_alias");
      if (exact.length === 1) selector.value = exact[0].field;
      selector.addEventListener("change", invalidateResult);
      mappingControls.set(item.id, selector);
      const mapCell = node("td");
      mapCell.append(selector);
      row.append(mapCell);
      body.append(row);
    }
    table.append(body);
    scroll.append(table);
    details.append(scroll);
    container.append(details);
  }
}

function renderReview() {
  $("review").hidden = false;
  const periodsCount = analysis.statements.reduce((total, item) => total + item.periods.length, 0);
  const lineCount = analysis.statements.reduce((total, item) => total + item.items.length, 0);
  $("analysis-summary").textContent = `Analyzed ${analysis.files.length} files, detected ${analysis.statements.length} financial statements and ${periodsCount} statement-period entries, and found ${lineCount} line items for review.`;
  $("company-name").value = analysis.company ?? "";
  const models = analysis.models;
  const e5Available = models.length > 0 && models.every((model) => model.available);
  status("model-status", e5Available
    ? "Mapping suggestions use multilingual-e5-small locally. Review each suggestion before confirming."
    : "multilingual-e5-small is unavailable in this environment. Known-name matches and text-similarity suggestions are shown; you can also map items manually.");
  $("analysis-warnings").textContent = analysis.warnings.join(" ");
  $("ignored-details").hidden = !analysis.ignored_sheets.length;
  $("ignored-summary").textContent = `Other sheets retained in JSON (${analysis.ignored_sheets.length})`;
  $("ignored-sheets").textContent = analysis.ignored_sheets.join(" · ");
  renderPeriods();
  renderMappings();
  invalidateResult();
}

$("file").addEventListener("change", () => {
  requestRun++;
  $("preview-button").disabled = false;
  invalidateResult();
  $("ppe-verified").checked = false;
  $("separator-control").hidden = !Array.from($("file").files).some((file) => /\.csv$/i.test(file.name));
  $("review").hidden = true;
  $("results").hidden = true;
  status("upload-status", "");
});

$("upload-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const files = Array.from($("file").files);
  if (!files.length) return;
  if (files.length > maxBatchFiles) {
    status("upload-status", `Upload no more than ${maxBatchFiles} files in one batch.`, true);
    return;
  }
  const invalid = files.find((file) => !/\.(xlsx|csv)$/i.test(file.name) || file.size > 2 * 1024 * 1024);
  if (invalid) {
    status("upload-status", `The file ${invalid.name} must be XLSX or CSV and no larger than 2 MB.`, true);
    return;
  }
  const run = ++requestRun;
  $("default-currency").value = "";
  $("default-scale").value = "";
  $("ppe-verified").checked = false;
  invalidateResult();
  $("preview-button").disabled = true;
  $("review").hidden = true;
  $("results").hidden = true;
  status("upload-status", `Analyzing ${files.length} files...`);
  try {
    if (!Object.keys(fields).length) fields = await request("/fields");
    const statements = [];
    const sources = [];
    const warnings = [];
    const ignoredSheets = [];
    const models = [];
    const companies = new Set();
    for (let index = 0; index < files.length; index++) {
      if (run !== requestRun) return;
      const file = files[index];
      const format = file.name.split(".").at(-1).toLowerCase();
      const query = new URLSearchParams({format, filename: file.name});
      if (format === "csv" && $("separator").value) query.set("separator", $("separator").value);
      status("upload-status", `Analyzing file ${index + 1} of ${files.length}: ${file.name}`);
      const result = await request("/prepare?" + query, {
        method: "POST", headers: {"Content-Type": "application/octet-stream"}, body: file,
      });
      sources.push(...result.sources);
      companies.add(result.company);
      models.push(result.model);
      warnings.push(...(result.warnings ?? []));
      ignoredSheets.push(...(result.ignored_sheets ?? []).map((name) => `${file.name} · ${name}`));
      for (const statement of result.statements) {
        statement.source_filename = file.name;
        statements.push(statement);
      }
    }
    if (run !== requestRun) return;
    analysis = {
      company: companies.size === 1 ? [...companies][0] : "",
      detected_companies: [...companies],
      sources,
      files: files.map((file) => file.name),
      statements,
      models,
      warnings,
      ignored_sheets: ignoredSheets,
    };
    renderReview();
    if (companies.size > 1) {
      status("analysis-warnings", `The files appear to contain different company names (${[...companies].join(", ")}). Separate files with different company IDs. Only group files from the same company.`, true);
    }
    status("upload-status", "Analysis complete. Review periods and mappings, then confirm the result.");
  } catch (error) {
    if (run === requestRun) status("upload-status", error.message, true);
  } finally {
    if (run === requestRun) $("preview-button").disabled = false;
  }
});

$("apply-defaults").addEventListener("click", () => {
  const currency = $("default-currency").value.trim().toUpperCase();
  const scale = $("default-scale").value;
  for (const period of periodControls) {
    if (!period.currency.value.trim() || period.currency.dataset.defaulted === "true") {
      period.currency.value = currency;
      period.currency.dataset.defaulted = "true";
      period.currency.classList.add("assumed-value");
      period.currency.title = "Default value — verify against the source file";
    }
    if (!period.scale.value || period.scale.dataset.defaulted === "true") {
      period.scale.value = scale;
      period.scale.dataset.defaulted = "true";
      period.scale.classList.add("assumed-value");
      period.scale.title = "Default value — verify against the source file";
    }
  }
  $("reviewed").checked = false;
  invalidateResult();
  status("confirm-status", "Undetected currency and unit values were updated from the defaults. Verify them before confirming.");
});

$("company-name").addEventListener("input", invalidateResult);
$("default-currency").addEventListener("input", invalidateResult);
$("default-scale").addEventListener("change", invalidateResult);

function renderDataframe(result) {
  profile = result.profile;
  finalData = result.dataframe;
  ratioDefinitions = result.ratio_definitions ?? {};
  const columns = finalData.columns;
  const head = node("tr");
  const ratioKeys = new Set(Object.keys(ratioDefinitions));
  for (const column of columns) {
    const label = ratioKeys.has(column)
      ? `${column} · ${ratioDefinitions[column]}`
      : fields[column]?.label ?? ({period_start: "Period start", period_end: "Period end", basis: "Basis", currency: "Currency", unit_scale: "Output unit", source_statements: "Source statements", source_scale_multipliers: "Source unit multipliers", missing_inputs: "Missing ratios and inputs", warnings: "Warnings", company: "Company"}[column] ?? column);
    head.append(node("th", label));
  }
  $("result-head").replaceChildren(head);
  const body = node("tbody");
  for (const record of finalData.data) {
    const row = node("tr");
    for (const column of columns) {
      let value = record[column];
      if (column === "missing_inputs" && value && typeof value === "object") {
        value = Object.entries(value).map(([ratio, issue]) => {
          const missing = (issue.fields ?? []).map((field) => fields[field]?.label ?? field);
          const parts = [];
          if (missing.length) parts.push("Missing: " + missing.join(", "));
          if (issue.zero_denominator) parts.push("Zero denominator: " + (fields[issue.zero_denominator]?.label ?? issue.zero_denominator));
          if (issue.period_alignment) parts.push("Periods do not align");
          return `${ratio}: ${parts.join("; ")}`;
        }).join(" | ");
      } else if (column === "warnings" && Array.isArray(value)) {
        value = value.join(" | ");
      } else if (value && typeof value === "object") {
        value = JSON.stringify(value, null, 0);
      }
      const cell = node("td", value === null || value === undefined || value === "" ? "—" : String(value));
      if (ratioKeys.has(column)) cell.className = "number";
      row.append(cell);
    }
    body.append(row);
  }
  $("result-body").replaceWith(body);
  body.id = "result-body";
  $("results").hidden = false;
  $("result-summary").textContent = `${profile.periods.length} periods · ${profile.facts.length} source amounts · ${profile.unmapped_fact_ids.length} unmapped · ${profile.schedules.length} schedules. CSV includes the original 13 indicators. Full JSON includes additional research features and diagnostics.`;
  $("review-alert").textContent = profile.periods.map((row) => {
    const issues = [...row.warnings, ...row.accounting_errors];
    if (row.basis !== "actual") return issues.join(" ");
    const tier = row.research.tiers["2"];
    const state = tier.vector ? "12 basic research inputs available" :
      ["Basic research inputs withheld", ...row.research.blockers, ...tier.unavailable].join(" · ");
    return [row.period_end, state, ...issues].join(" ");
  }).filter(Boolean).join(" / ");
}

$("confirm-button").addEventListener("click", async () => {
  finalData = null;
  $("results").hidden = true;
  if (!analysis) return;
  if (!$("reviewed").checked) {
    status("confirm-status", "Review the data and check the confirmation box before generating the dataset.", true);
    return;
  }
  const periodPayload = {};
  for (const item of periodControls) {
    if (!item.end.value || !item.basis.value.trim() || !/^[A-Za-z]{3}$/.test(item.currency.value.trim()) || !item.scale.value) {
      status("confirm-status", "Complete the period end date, basis, currency, and unit multiplier for every entry.", true);
      return;
    }
    periodPayload[item.id] = {
      period_start: item.start.value || null,
      period_end: item.end.value,
      basis: item.basis.value.trim(),
      currency: item.currency.value.trim().toUpperCase(),
      scale: Number(item.scale.value),
    };
  }
  const body = {
    analysis,
    periods: periodPayload,
    mappings: Object.fromEntries([...mappingControls].map(([id, select]) => [id, select.value])),
    ppe_is_all_fixed_assets: $("ppe-verified").checked,
    reviewed: true,
  };
  body.analysis.company = $("company-name").value.trim();
  if (!body.analysis.company) {
    status("confirm-status", "Enter a company name before standardizing the data.", true);
    return;
  }
  const button = $("confirm-button");
  button.disabled = true;
  const run = requestRun;
  const reviewSnapshot = JSON.stringify(body);
  try {
    const result = await request("/confirm-workbook", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: reviewSnapshot,
    });
    const stillReviewed = run === requestRun && $("reviewed").checked && reviewSnapshot === JSON.stringify({
      analysis,
      periods: Object.fromEntries(periodControls.map((item) => [item.id, {
        period_start: item.start.value || null,
        period_end: item.end.value,
        basis: item.basis.value.trim(),
        currency: item.currency.value.trim().toUpperCase(),
        scale: Number(item.scale.value),
      }])),
      mappings: Object.fromEntries([...mappingControls].map(([id, select]) => [id, select.value])),
      ppe_is_all_fixed_assets: $("ppe-verified").checked,
      reviewed: true,
    });
    if (!stillReviewed || $("company-name").value.trim() !== analysis.company) return;
    renderDataframe(result);
    status("confirm-status", "Standardization is complete. Available ratios have been calculated.");
  } catch (error) {
    status("confirm-status", error.message, true);
  } finally {
    button.disabled = false;
  }
});

$("reviewed").addEventListener("change", () => { if (!$("reviewed").checked) invalidateResult(); });
$("ppe-verified").addEventListener("change", invalidateResult);
$("download-profile").addEventListener("click", () => {
  if (!finalData || !profile) return;
  const link = node("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(profile, null, 2)], {type: "application/json"}));
  link.download = "company-profile.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
});

function csvCell(value) {
  let text = value && typeof value === "object" ? JSON.stringify(value) : String(value ?? "");
  if (/^\s*[=+@]/.test(text) || (/^\s*-/.test(text) && Number.isNaN(Number(text)))) text = "'" + text;
  return `"${text.replaceAll('"', '""')}"`;
}

$("download-button").addEventListener("click", () => {
  if (!finalData) return;
  const lines = [finalData.columns.map(csvCell).join(",")];
  for (const row of finalData.data) lines.push(finalData.columns.map((column) => csvCell(row[column])).join(","));
  const blob = new Blob(["\ufeff" + lines.join("\r\n")], {type: "text/csv;charset=utf-8"});
  const url = URL.createObjectURL(blob);
  const link = node("a");
  link.href = url;
  link.download = "standardized_financial_statements.csv";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

request("/fields").then((result) => { fields = result; }).catch((error) => status("upload-status", error.message, true));
