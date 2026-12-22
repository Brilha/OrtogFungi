const NO_EXP = "__none__";

const state = {
  databases: [],
  saidasDir: "",
  projectsDb: "",
  activeDbId: null,
  overview: null,
  activeExpId: NO_EXP,
  activeLayer: "",
  selectedAcc: null,
  lastBatchRows: [],
  lastCompareData: null,
  projFile: null,
  batchFile: null,
};

function esc(v) {
  if (v === null || v === undefined) return "";
  return String(v)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function classBadge(cls, label) {
  const map = {
    "1:1": "cls-1to1",
    "1:1 parcial": "cls-parcial",
    "ambíguo": "cls-ambiguo",
    "família": "cls-familia",
    "sem hit": "cls-semhit",
  };
  return `<span class="badge ${map[cls] || "cls-semhit"}" title="${esc(cls)}">${esc(label || cls)}</span>`;
}

function fmtNum(v, digits = 2) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  const n = Number(v);
  return (n > 0 ? "+" : "") + n.toFixed(digits);
}

function statusBadge(status, logfc) {
  if (!status && (logfc === null || logfc === undefined)) return '<span class="muted">não quant.</span>';
  const s = (status || "").toLowerCase();
  let cls = "badge-ns";
  if (s.includes("inc") || s === "up") cls = "badge-up";
  else if (s.includes("dec") || s === "down") cls = "badge-down";
  return `<strong>${fmtNum(logfc)}</strong> <span class="badge ${cls}">${esc(status || "—")}</span>`;
}

function expDisplayLabel(e) {
  const base = e.contrast_label || e.name;
  if (e.project_name && e.project_name !== base) {
    return `${e.project_name} — ${base}`;
  }
  return base;
}

function slugify(txt) {
  return String(txt || "saida")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^A-Za-z0-9._-]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 60);
}

function withDb(params) {
  if (state.activeDbId) params.set("db_id", state.activeDbId);
  return params;
}

async function apiGet(path, paramsObj = {}) {
  const params = new URLSearchParams();
  Object.entries(paramsObj).forEach(([k, v]) => {
    if (v !== undefined && v !== null) params.set(k, String(v));
  });
  withDb(params);
  const qs = params.toString();
  const r = await fetch(qs ? `${path}?${qs}` : path);
  if (!r.ok) {
    const txt = await r.text();
    throw new Error(`HTTP ${r.status}: ${txt}`);
  }
  return r.json();
}

function switchTab(tabName) {
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabName}`));
}

function setupTabs() {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  document.getElementById("btn-goto-import").addEventListener("click", () => switchTab("projetos"));
}

function getExpById(expId) {
  return (state.overview?.experiments || []).find((e) => e.exp_id === expId) || null;
}

function populateLayerSelect(selectEl, expId, preferredLayer = "") {
  const exp = getExpById(expId);
  const layers = exp && exp.layers && exp.layers.length ? exp.layers : [];
  selectEl.innerHTML = "";
  if (!layers.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "—";
    selectEl.appendChild(opt);
    return "";
  }
  layers.forEach((lyr) => {
    const opt = document.createElement("option");
    opt.value = lyr;
    opt.textContent = lyr;
    if (preferredLayer && lyr === preferredLayer) opt.selected = true;
    selectEl.appendChild(opt);
  });
  return selectEl.value;
}

function syncGlobalContextUI() {
  const exp = getExpById(state.activeExpId);
  const layerWrap = document.getElementById("global-layer-wrap");
  const fltSig = document.getElementById("flt-sig");
  const fltSigWrap = document.getElementById("flt-sig-wrap");
  const banner = document.getElementById("global-confounds-banner");
  const colHead = document.getElementById("col-exp-head");

  if (!exp) {
    layerWrap.classList.add("hidden");
    fltSig.checked = false;
    fltSig.disabled = true;
    fltSigWrap.style.opacity = "0.5";
    banner.classList.add("hidden");
    colHead.textContent = "Contraste ativo (nenhum)";
  } else {
    layerWrap.classList.remove("hidden");
    state.activeLayer = populateLayerSelect(document.getElementById("global-layer"), exp.exp_id, state.activeLayer);
    fltSig.disabled = false;
    fltSigWrap.style.opacity = "1";
    const condLbl =
      exp.condition_test && exp.condition_control
        ? `log2FC (${exp.condition_test} / ${exp.condition_control})`
        : `logFC`;
    colHead.textContent = `${condLbl} [${state.activeLayer || "—"}]`;
    if (exp.confounds_note) {
      banner.classList.remove("hidden");
      banner.innerHTML = `<strong>Contexto (${esc(expDisplayLabel(exp))}):</strong> ${esc(exp.confounds_note)}`;
    } else {
      banner.classList.add("hidden");
    }
  }
}

async function loadDatabases() {
  const r = await fetch("/api/databases");
  const data = await r.json();
  state.databases = data.databases || [];
  state.saidasDir = data.saidas_dir || "";
  state.projectsDb = data.projects_db || "";
  const sel = document.getElementById("global-db");
  sel.innerHTML = "";
  state.databases.forEach((d) => {
    const opt = document.createElement("option");
    opt.value = d.db_id;
    opt.textContent = `${d.label} (${d.n_proteins} prot.)`;
    sel.appendChild(opt);
  });
  if (!state.activeDbId && state.databases.length) {
    state.activeDbId = state.databases[0].db_id;
  }
  sel.value = state.activeDbId || "";

  document.getElementById("gov-dbs-tbody").innerHTML = state.databases
    .map(
      (d) => `<tr>
        <td><code>${esc(d.filename)}</code></td>
        <td><strong>${esc(d.label)}</strong></td>
        <td>${esc(d.schema_version || "—")}</td>
        <td>${d.n_proteins}</td>
        <td>${d.n_reviewed ?? 0}</td>
        <td>${d.n_experiments}</td>
      </tr>`
    )
    .join("");
}

async function loadImportGuide() {
  const r = await fetch("/api/import_guide");
  const data = await r.json();
  document.getElementById("import-guide-grid").innerHTML = (data.profiles || [])
    .map(
      (p) => `<div class="guide-mini">
        <h3>${esc(p.title)}</h3>
        <p style="margin:0 0 6px;">${esc(p.description)}</p>
        <div><strong>Obrigatória:</strong> ${esc((p.required_columns || []).join("; "))}</div>
        <pre>${esc(p.example_header)}\n${esc(p.example_row)}</pre>
      </div>`
    )
    .join("");
}

async function loadOverview(keepExpId = null) {
  const ov = await apiGet("/api/overview");
  state.overview = ov;

  const exRow = document.getElementById("quick-examples-row");
  exRow.innerHTML =
    `<span>Exemplos rápidos (${esc(ov.species_id)}):</span>` +
    (ov.ui_examples || [])
      .map((ex) => `<button class="chip-ex" data-q="${esc(ex.query)}">${esc(ex.label)}</button>`)
      .join("");
  exRow.querySelectorAll(".chip-ex").forEach((b) => {
    b.addEventListener("click", () => {
      document.getElementById("search-input").value = b.dataset.q;
      runSearch();
    });
  });

  // Seletor global de Contraste + seletor de destino de anexar camada
  const selExp = document.getElementById("global-exp");
  const selTarget = document.getElementById("proj-target-exp");
  selExp.innerHTML = `<option value="${NO_EXP}">Somente Dicionário (sem experimento)</option>`;
  selTarget.innerHTML = `<option value="">Criar novo Contraste</option>`;

  (ov.experiments || []).forEach((e) => {
    const lbl = `${expDisplayLabel(e)} (${e.n_proteins} prot.)`;
    const opt = document.createElement("option");
    opt.value = e.exp_id;
    opt.textContent = lbl;
    selExp.appendChild(opt);

    const opt2 = document.createElement("option");
    opt2.value = e.exp_id;
    opt2.textContent = `Anexar nova camada em: ${expDisplayLabel(e)}`;
    selTarget.appendChild(opt2);
  });

  if (keepExpId && (keepExpId === NO_EXP || getExpById(keepExpId))) {
    state.activeExpId = keepExpId;
  } else if (ov.experiments && ov.experiments.length) {
    state.activeExpId = ov.experiments[0].exp_id;
  } else {
    state.activeExpId = NO_EXP;
  }
  selExp.value = state.activeExpId;
  syncGlobalContextUI();

  // Seletores da aba Comparar
  const cmpA = document.getElementById("cmp-exp-a");
  const cmpB = document.getElementById("cmp-exp-b");
  [cmpA, cmpB].forEach((sel) => {
    sel.innerHTML = "";
    (ov.experiments || []).forEach((e) => {
      const opt = document.createElement("option");
      opt.value = e.exp_id;
      opt.textContent = expDisplayLabel(e);
      sel.appendChild(opt);
    });
  });
  if (ov.experiments && ov.experiments.length) {
    const first = ov.experiments[0];
    populateLayerSelect(document.getElementById("cmp-layer-a"), first.exp_id, first.layers[0] || "");
    if (ov.experiments.length >= 2) {
      cmpB.value = ov.experiments[1].exp_id;
      populateLayerSelect(document.getElementById("cmp-layer-b"), ov.experiments[1].exp_id, ov.experiments[1].layers[0] || "");
    } else {
      const secondLayer = first.layers.length > 1 ? first.layers[1] : (first.layers[0] || "");
      populateLayerSelect(document.getElementById("cmp-layer-b"), first.exp_id, secondLayer);
    }
  } else {
    populateLayerSelect(document.getElementById("cmp-layer-a"), "", "");
    populateLayerSelect(document.getElementById("cmp-layer-b"), "", "");
  }

  renderProjectsList(ov);
  renderGovernance(ov);
}

function renderProjectsList(ov) {
  const tbody = document.getElementById("proj-list-tbody");
  const clearAllBtn = document.getElementById("btn-proj-clear-all");
  const exps = ov.experiments || [];
  if (clearAllBtn) clearAllBtn.disabled = !exps.length;
  if (!exps.length) {
    tbody.innerHTML = `<tr><td colspan="3" class="muted" style="text-align:center;padding:18px;">Nenhum contraste salvo para ${esc(ov.species_id)} ainda. Importe uma tabela ao lado.</td></tr>`;
    return;
  }
  tbody.innerHTML = exps
    .map((e) => {
      const isAct = e.exp_id === state.activeExpId;
      const lsrc = e.layer_sources || {};
      const lyrs = (e.layers || [])
        .map((l) => {
          const src = lsrc[l]?.source_label ? ` title="Origem: ${esc(lsrc[l].source_label)}"` : "";
          return `<code${src}>${esc(l)}</code>`;
        })
        .join(" ");
      const condInfo =
        e.condition_test && e.condition_control
          ? `<span>log2FC(&gt;0): <strong>${esc(e.condition_test)}</strong> / (&lt;0): <strong>${esc(e.condition_control)}</strong></span>`
          : "";
      return `<tr>
        <td>
          <strong>${esc(e.project_name || e.name)}</strong> ${isAct ? '<span class="badge cls-1to1">ATIVO</span>' : ""}
          <div>Contraste: <strong>${esc(e.contrast_label || e.name)}</strong> ${condInfo ? ` &bull; ${condInfo}` : ""}</div>
          <div class="muted">${esc(e.assay_type)} &bull; camadas: ${lyrs || "—"}</div>
          ${e.confounds_note ? `<div class="muted" style="font-size:11.5px;">${esc(e.confounds_note)}</div>` : ""}
        </td>
        <td>${e.n_proteins}</td>
        <td style="white-space:nowrap;">
          <button class="btn primary small btn-use-exp" data-id="${esc(e.exp_id)}">Ativar</button>
          <button class="btn danger small btn-del-exp" data-id="${esc(e.exp_id)}" data-name="${esc(expDisplayLabel(e))}">Excluir</button>
        </td>
      </tr>`;
    })
    .join("");

  tbody.querySelectorAll(".btn-use-exp").forEach((b) => {
    b.addEventListener("click", async () => {
      state.activeExpId = b.dataset.id;
      document.getElementById("global-exp").value = state.activeExpId;
      syncGlobalContextUI();
      renderProjectsList(state.overview);
      switchTab("explorar");
      await runSearch();
    });
  });

  tbody.querySelectorAll(".btn-del-exp").forEach((b) => {
    b.addEventListener("click", async () => {
      if (!confirm(`Remover o contraste "${b.dataset.name}" do banco local?`)) return;
      const params = withDb(new URLSearchParams());
      const r = await fetch(`/api/experiments/${encodeURIComponent(b.dataset.id)}?${params.toString()}`, { method: "DELETE" });
      if (r.ok) {
        const nextExp = state.activeExpId === b.dataset.id ? null : state.activeExpId;
        await loadDatabases();
        await loadOverview(nextExp);
        await runSearch();
        await loadCompareMatrix();
        await runCompare();
      }
    });
  });
}

function renderGovernance(ov) {
  const st = ov.stats;
  document.getElementById("gov-kpis").innerHTML = `
    <div class="kpi"><div class="val">${st.total_proteins}</div><div class="lbl">Proteínas (${esc(ov.species_id)})</div></div>
    <div class="kpi"><div class="val">${st.reviewed_count ?? 0} / ${st.unreviewed_count ?? 0}</div><div class="lbl">Reviewed / Unreviewed (UniProt)</div></div>
    <div class="kpi"><div class="val">${st.uncharacterized_count}</div><div class="lbl">Uncharacterized (N1)</div></div>
    <div class="kpi"><div class="val">${st.uncharacterized_rescued_eggnog}</div><div class="lbl">Resgatadas por eggNOG (N3)</div></div>
    <div class="kpi"><div class="val">${st.tm_count_proteins}</div><div class="lbl">Membrana (TM &ge; 1)</div></div>
    <div class="kpi"><div class="val">${st.with_go_uniprot}</div><div class="lbl">Com GO UniProt (N1)</div></div>
    <div class="kpi"><div class="val">${st.deep_discovery_proteins}</div><div class="lbl">Cache Nível 4 (InterPro-N)</div></div>
  `;

  document.getElementById("gov-ortho-tbody").innerHTML = ov.references
    .map((ref) => {
      const row = ov.orthology_matrix[ref.ref_species] || {};
      return `<tr>
        <td><strong>${esc(ref.short_code)}</strong> — <em>${esc(ref.scientific_name)}</em> (${esc(ref.strain)})</td>
        <td>${row["1:1"] || 0}</td>
        <td>${row["1:1 parcial"] || 0}</td>
        <td>${row["ambíguo"] || 0}</td>
        <td>${row["família"] || 0}</td>
        <td>${row["sem hit"] || 0}</td>
      </tr>`;
    })
    .join("");

  const egg = ov.meta.eggnog_audit || {};
  const eggSummary = egg.n_annotated
    ? `${esc(egg.emapper_version || "—")} | <code>--excluded_taxa ${esc(egg.expected_excluded_taxa || "—")}</code> verificado: <strong>${egg.excluded_taxa_verified_in_header ? "SIM" : "NÃO"}</strong> | GO importado: <strong>${egg.import_go ? "SIM" : "NÃO (bloqueado)"}</strong>`
    : `Nível 3 (eggNOG) ainda não carregado nesta espécie (Níveis 1, 2 e 4 ativos).`;

  document.getElementById("gov-audit-box").innerHTML = `
    <p><strong>Versão do app / schema:</strong> ${esc(ov.meta.package_version)} / ${esc(ov.meta.schema_version)}</p>
    <p><strong>Build UTC:</strong> ${esc(ov.meta.build_timestamp_utc)}</p>
    <p><strong>Método RBH:</strong> <code>${esc(ov.meta.orthology_method)}</code></p>
    <p><strong>Auditoria eggNOG (N3):</strong> ${eggSummary}</p>
    <p class="muted">${esc(egg.governance_note || "")}</p>
    <p><strong>Banco de projetos (RW separado):</strong> <code>${esc(state.projectsDb || "projetos/projetos.sqlite")}</code></p>
    <p><strong>Pasta local de saídas:</strong> <code>${esc(state.saidasDir)}</code> (subpastas <code>figuras/</code> e <code>tabelas/</code>)</p>
    <div class="tier-notice"><strong>Licenças &amp; Dados:</strong> ${esc(ov.meta.license_notice || "")}</div>
  `;
}

async function runSearch() {
  const q = document.getElementById("search-input").value.trim();
  const data = await apiGet("/api/search", {
    q,
    only_uncharacterized: document.getElementById("flt-unchar").checked,
    only_tm: document.getElementById("flt-tm").checked,
    only_significant: document.getElementById("flt-sig").checked,
    no_yeast_hit: document.getElementById("flt-noyeast").checked,
    exp_id: state.activeExpId,
    layer: state.activeLayer,
    limit: 80,
  });
  renderRefMatches(data.ref_matches || []);
  renderResults(data);
}

function renderRefMatches(matches) {
  const box = document.getElementById("ref-matches-box");
  if (!matches.length) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  box.classList.remove("hidden");
  box.innerHTML =
    `<strong>Correspondência direta nas espécies de referência (atenção a homônimos e parálogos):</strong><br/>` +
    matches
      .slice(0, 10)
      .map((m) => {
        const tgt = m.target_accession
          ? `<a href="#" class="ref-jump" data-acc="${esc(m.target_accession)}"><strong>${esc(m.target_accession)}</strong></a>`
          : `<span class="muted">sem hit no proteoma alvo</span>`;
        const bits = m.bitscore ? `${Math.round(m.bitscore)} bits` : "—";
        return `<div>[${esc(m.short_code || m.ref_species)}] <code>${esc(m.ref_gene || m.ref_accession)}</code> (${esc(m.ref_description).slice(0, 65)}) &rarr; ${tgt} (${bits}) ${classBadge(m.orthology_class)}</div>`;
      })
      .join("");

  box.querySelectorAll(".ref-jump").forEach((a) => {
    a.addEventListener("click", (ev) => {
      ev.preventDefault();
      loadProteinDetail(a.dataset.acc, document.getElementById("detail-pane"));
    });
  });
}

function renderResults(data) {
  const modeLbl = state.activeExpId === NO_EXP ? "modo somente dicionário" : `camada: ${data.layer || "—"}`;
  document.getElementById("results-count").textContent = `${data.results.length} exibidas de ${data.total} encontradas (${modeLbl})`;
  const tbody = document.getElementById("results-tbody");
  if (!data.results.length) {
    tbody.innerHTML = `<tr><td colspan="5" class="muted" style="text-align:center;padding:20px;">Nenhuma proteína encontrada com os filtros atuais.</td></tr>`;
    return;
  }
  tbody.innerHTML = data.results
    .map((r) => {
      const badges = (r.ortholog_badges || [])
        .map((o) => classBadge(o.orthology_class, `${o.short_code}:${o.ref_gene || o.orthology_class}`))
        .join(" ");
      const uncharTag = r.is_uncharacterized ? '<span class="badge badge-unchar">Unchar</span>' : "";
      const eggTag = r.eggnog_name ? `<div class="muted">eggNOG (N3): <strong>${esc(r.eggnog_name)}</strong></div>` : "";
      const tmTag = r.tm_count >= 1 ? `<span class="badge badge-tm">${r.tm_count} TM</span>` : '<span class="muted">0</span>';
      const expCell = state.activeExpId === NO_EXP ? '<span class="muted">—</span>' : statusBadge(r.exp_status, r.exp_logfc);
      return `<tr data-acc="${esc(r.accession)}" class="${state.selectedAcc === r.accession ? "selected" : ""}">
        <td><strong>${esc(r.accession)}</strong><br/><span class="muted">${esc(r.locus_tag || "—")}</span></td>
        <td>${uncharTag} ${esc(r.description)}${eggTag}</td>
        <td>${tmTag}</td>
        <td>${badges}</td>
        <td>${expCell}</td>
      </tr>`;
    })
    .join("");

  tbody.querySelectorAll("tr[data-acc]").forEach((tr) => {
    tr.addEventListener("click", () => {
      tbody.querySelectorAll("tr").forEach((x) => x.classList.remove("selected"));
      tr.classList.add("selected");
      loadProteinDetail(tr.dataset.acc, document.getElementById("detail-pane"));
    });
  });
}

async function loadProteinDetail(acc, containerEl) {
  state.selectedAcc = acc;
  containerEl.innerHTML = `<div class="empty-detail"><p>Carregando cartão de <strong>${esc(acc)}</strong>...</p></div>`;
  const det = await apiGet(`/api/protein/${encodeURIComponent(acc)}`);
  renderProteinDetail(det, containerEl);
}

function renderProteinDetail(det, containerEl) {
  const p = det.level1_reference;
  const revBadge =
    p.review_status === "reviewed"
      ? '<span class="badge badge-rev">Swiss-Prot (reviewed)</span>'
      : '<span class="badge badge-unrev">TrEMBL (unreviewed)</span>';

  const alertsHtml = (det.alerts || [])
    .map((a) => `<div class="alert-box alert-${esc(a.level)}"><strong>${esc(a.title)}</strong>${esc(a.message)}</div>`)
    .join("");

  const expHtml = det.experiments.length
    ? det.experiments
        .map((e) => {
          const cond =
            e.condition_test && e.condition_control
              ? ` (${esc(e.condition_test)} / ${esc(e.condition_control)})`
              : "";
          return `<div style="margin-bottom:8px;padding-bottom:6px;border-bottom:1px solid #eef2f7;">
            <div><strong>${esc(e.contrast_label || e.exp_name)}</strong>${cond} — camada <code>${esc(e.layer)}</code></div>
            <div>${statusBadge(e.status, e.logfc)} | adjP: ${e.adj_p !== null ? Number(e.adj_p).toExponential(2) : "—"} | precursores: ${e.n_precursors ?? "—"}</div>
          </div>`;
        })
        .join("")
    : `<p class="muted">Sem dados quantitativos nos contrastes carregados para esta proteína.</p>`;

  const orthoRows = det.level2_orthologs
    .map((o) => {
      const ratio = o.second_hit_ratio !== null ? `${Math.round(o.second_hit_ratio * 100)}%` : "—";
      const cov = o.coverage_min !== null ? `${Math.round(o.coverage_min * 100)}%` : "—";
      return `<tr>
        <td><strong>${esc(o.short_code)}</strong></td>
        <td><code>${esc(o.ref_gene || o.ref_accession || "—")}</code></td>
        <td>${classBadge(o.orthology_class)}</td>
        <td>${o.bitscore ? Math.round(o.bitscore) : "—"}</td>
        <td>${cov}</td>
        <td>${ratio}</td>
      </tr>`;
    })
    .join("");

  const eg = det.level3_eggnog;
  const eggHtml = eg
    ? `<div class="tier-notice">Anotação putativa (gênero alvo excluído). <strong>Não usar para GSEA primário</strong> (GO omitido por governança).</div>
       <div class="kv-grid">
         <div><strong>Nome sugerido:</strong> ${esc(eg.preferred_name || "—")}</div>
         <div><strong>COG:</strong> ${esc(eg.cog_category || "—")}</div>
         <div><strong>PFAMs:</strong> <code>${esc(eg.pfams || "—")}</code></div>
         <div><strong>Score / E-val:</strong> ${eg.score ?? "—"} / ${eg.evalue ?? "—"}</div>
       </div>
       <p style="margin:6px 0 0;"><strong>Descrição:</strong> ${esc(eg.description || "—")}</p>`
    : `<p class="muted">Sem anotação eggNOG carregada para esta proteína nesta espécie.</p>`;

  const n4Hits = det.level4_discovery.hits || [];
  const n4Html = n4Hits.length
    ? `<table class="data-table compact">
        <thead><tr><th>ID</th><th>Domínio / Família</th><th>Origem</th><th>Pos.</th><th>Score</th></tr></thead>
        <tbody>
          ${n4Hits
            .map((h) => {
              const isDl = h.source === "interpro_n_dl";
              const srcTag = isDl
                ? '<span class="badge badge-dl">InterPro-N (DL)</span>'
                : `<span class="badge cls-parcial">${esc(h.source)}</span>`;
              return `<tr>
                <td><code>${esc(h.hit_id)}</code></td>
                <td>${esc(h.hit_name || "—")}</td>
                <td>${srcTag}</td>
                <td>${h.start_pos ?? "—"}–${h.end_pos ?? "—"}</td>
                <td>${esc(h.score_or_evalue || "—")}</td>
              </tr>`;
            })
            .join("")}
        </tbody>
      </table>`
    : `<p class="muted">Sem entradas em cache Nível 4 ainda. Clique abaixo para consultar ao vivo <strong>InterPro HMM + InterPro-N (Deep Learning)</strong> no EMBL-EBI.</p>`;

  const links = det.level4_discovery.external_links;

  containerEl.innerHTML = `
    <div class="detail-header">
      <h2>${esc(p.accession)} <span class="muted">(${esc(p.locus_tag || "sem locus")})</span> ${revBadge}</h2>
      <div>${p.is_uncharacterized ? '<span class="badge badge-unchar">Uncharacterized</span> ' : ""}${esc(p.description)}</div>
    </div>

    ${alertsHtml}

    <div class="tier-card tier-exp">
      <div class="tier-head"><span>Dados de Contrastes Carregados</span><span>${det.experiments.length} registro(s)</span></div>
      <div class="tier-body">${expHtml}</div>
    </div>

    <div class="tier-card tier-1">
      <div class="tier-head"><span>Nível 1 — Anotação UniProt &amp; Topologia</span><span>${p.review_status === "reviewed" ? "Swiss-Prot (curado)" : "TrEMBL (unreviewed)"}</span></div>
      <div class="tier-body">
        <div class="kv-grid">
          <div><strong>Comprimento:</strong> ${p.length ?? "—"} aa</div>
          <div><strong>Hélices TM:</strong> ${p.tm_count} ${p.tm_count >= 1 ? "⚠️" : ""}</div>
          <div><strong>Peptídeo sinal:</strong> ${p.has_signal_peptide ? "Sim" : "Não"}</div>
          <div><strong>Regiões desordenadas:</strong> ${p.disordered_count}</div>
          <div><strong>GO UniProt:</strong> ${p.go_uniprot_count} termos</div>
          <div><strong>Pfam (UniProt):</strong> <code>${esc(p.pfam_ids || "—")}</code></div>
        </div>
        ${p.aliases && p.aliases.length ? `<div style="margin-top:6px;font-size:12px;"><strong>Sinônimos / Aliases:</strong> <code>${esc(p.aliases.join(" "))}</code></div>` : ""}
      </div>
    </div>

    <div class="tier-card tier-2">
      <div class="tier-head"><span>Nível 2 — Ortologia RBH Multi-Espécie</span><span>${det.level2_orthologs.length} referências</span></div>
      <div class="tier-body">
        <table class="data-table compact">
          <thead><tr><th>Ref</th><th>Gene / Acesso</th><th>Classe</th><th>Bits</th><th>Cob.</th><th>2º/1º</th></tr></thead>
          <tbody>${orthoRows}</tbody>
        </table>
      </div>
    </div>

    <div class="tier-card tier-3">
      <div class="tier-head"><span>Nível 3 — Anotação Putativa (eggNOG)</span><span>Leitura exploratória</span></div>
      <div class="tier-body">${eggHtml}</div>
    </div>

    <div class="tier-card tier-4">
      <div class="tier-head"><span>Nível 4 — Descoberta (InterPro HMM + InterPro-N DL + 3D)</span><span>Predição computacional</span></div>
      <div class="tier-body">
        <div class="tier-notice">Resultados do <strong>InterPro-N (Deep Learning)</strong> e busca 3D são <strong>hipóteses computacionais</strong> para proteínas divergentes ou mal caracterizadas.</div>
        <div>${n4Html}</div>
        <div class="actions-row">
          <button class="btn purple btn-discover-n4">Investigar ao vivo (InterPro HMM + InterPro-N DL)</button>
        </div>
        <div class="feedback n4-status"></div>
        <div class="ext-links">
          <a href="${esc(links.uniprot)}" target="_blank" rel="noopener">UniProt ↗</a>
          <a href="${esc(links.interpro)}" target="_blank" rel="noopener">InterPro (${esc(p.review_status)}) ↗</a>
          <a href="${esc(links.alphafold)}" target="_blank" rel="noopener">AlphaFold DB 3D ↗</a>
          <a href="${esc(links.foldseek)}" target="_blank" rel="noopener">Foldseek 3D ↗</a>
        </div>
      </div>
    </div>
  `;

  const btnDisc = containerEl.querySelector(".btn-discover-n4");
  const stEl = containerEl.querySelector(".n4-status");
  btnDisc.addEventListener("click", async () => {
    btnDisc.disabled = true;
    stEl.textContent = "Consultando EMBL-EBI (HMM + InterPro-N Deep Learning) e gravando no cache...";
    try {
      const params = withDb(new URLSearchParams({ species_id: det.species_id }));
      const resp = await fetch(`/api/protein/${encodeURIComponent(p.accession)}/discover?${params.toString()}`, {
        method: "POST",
      });
      const data = await resp.json();
      if (data.protein) renderProteinDetail(data.protein, containerEl);
      const newSt = containerEl.querySelector(".n4-status");
      if (newSt) newSt.textContent = data.discovery.message;
    } catch (e) {
      stEl.textContent = `Erro na consulta: ${e.message}`;
      btnDisc.disabled = false;
    }
  });
}

// --- PROJETOS & IMPORTAÇÃO ---
async function inspectProjectFile(file, sheetName = null, resetMeta = false) {
  const fd = new FormData();
  fd.append("file", file);
  if (sheetName) fd.append("sheet_name", sheetName);
  const resp = await fetch("/api/batch/upload_inspect", { method: "POST", body: fd });
  const info = await resp.json();
  if (!resp.ok) {
    document.getElementById("proj-feedback").textContent = `Erro ao ler planilha: ${info.detail || resp.status}`;
    return;
  }

  document.getElementById("proj-mapping-box").classList.remove("hidden");
  const sheetWrap = document.getElementById("proj-sheet-wrap");
  const sheetSel = document.getElementById("proj-sheet-select");
  const sheets = info.sheets || [];
  if (sheets.length > 1) {
    sheetWrap.classList.remove("hidden");
    sheetSel.innerHTML = "";
    sheets.forEach((s) => {
      const opt = document.createElement("option");
      opt.value = s;
      opt.textContent = s;
      if (s === info.selected_sheet) opt.selected = true;
      sheetSel.appendChild(opt);
    });
  } else {
    sheetWrap.classList.add("hidden");
    sheetSel.innerHTML = "";
  }

  const sheetSuffix = info.selected_sheet ? ` (aba '${info.selected_sheet}')` : "";
  document.getElementById("proj-file-summary").textContent = `Arquivo '${info.filename}'${sheetSuffix}: ${info.n_rows} linhas, ${info.columns.length} colunas.`;
  if (resetMeta) {
    const baseName = file.name.replace(/\.[^.]+$/, "");
    document.getElementById("proj-study-name").value = baseName;
    if (baseName.toLowerCase().includes("_vs_")) {
      const [t, c] = baseName.split(/_vs_/i);
      document.getElementById("proj-cond-test").value = t;
      document.getElementById("proj-cond-ctrl").value = c;
    }
  }

  const head = document.getElementById("proj-preview-head");
  const body = document.getElementById("proj-preview-body");
  const pCols = info.columns.slice(0, 8);
  head.innerHTML = `<tr>${pCols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>`;
  body.innerHTML = (info.preview || [])
    .map((r) => `<tr>${pCols.map((c) => `<td>${esc(String(r[c] || "").slice(0, 35))}</td>`).join("")}</tr>`)
    .join("");

  const fillSelect = (id, cols, suggested, allowEmpty) => {
    const sel = document.getElementById(id);
    sel.innerHTML = allowEmpty ? '<option value="">(nenhuma)</option>' : "";
    cols.forEach((c) => {
      const opt = document.createElement("option");
      opt.value = c;
      opt.textContent = c;
      if (suggested === c) opt.selected = true;
      sel.appendChild(opt);
    });
  };
  const sug = info.suggested_mapping || {};
  fillSelect("proj-map-id", info.columns, sug.id_col, false);
  fillSelect("proj-map-logfc", info.columns, sug.logfc_col, true);
  fillSelect("proj-map-adjp", info.columns, sug.adjp_col, true);
  fillSelect("proj-map-status", info.columns, sug.status_col, true);
  fillSelect("proj-map-nprec", info.columns, sug.nprec_col, true);
  document.getElementById("proj-neglog10").checked = Boolean(sug.adjp_is_neg_log10);
  document.getElementById("proj-pval-type").value = sug.p_value_type || "adjusted";

  const warnBox = document.getElementById("proj-inspect-warnings");
  if (info.warnings && info.warnings.length) {
    warnBox.classList.remove("hidden");
    warnBox.innerHTML = info.warnings
      .map((w) => `<div class="alert-box alert-warning" style="margin-bottom:8px;"><strong>Atenção:</strong> ${esc(w)}</div>`)
      .join("");
  } else {
    warnBox.classList.add("hidden");
    warnBox.innerHTML = "";
  }
}

async function handleProjectFileSelect(ev) {
  const file = ev.target.files[0];
  if (!file) return;
  state.projFile = file;
  await inspectProjectFile(file, null, true);
}

async function runProjectIngest() {
  if (!state.projFile) return;
  const fb = document.getElementById("proj-feedback");
  fb.textContent = "Importando e mapeando identificadores...";
  const targetExp = document.getElementById("proj-target-exp").value;
  const cTest = document.getElementById("proj-cond-test").value.trim();
  const cCtrl = document.getElementById("proj-cond-ctrl").value.trim();
  const studyName = document.getElementById("proj-study-name").value.trim() || state.projFile.name.replace(/\.[^.]+$/, "");
  const contrastTitle = cTest && cCtrl ? `${cTest} vs ${cCtrl}` : studyName;

  const fd = new FormData();
  fd.append("file", state.projFile);
  fd.append("exp_name", contrastTitle);
  fd.append("project_name", studyName);
  fd.append("condition_test", cTest);
  fd.append("condition_control", cCtrl);
  if (targetExp) fd.append("target_exp_id", targetExp);
  fd.append("assay_type", document.getElementById("proj-type").value);
  fd.append("layer_name", document.getElementById("proj-layer").value || "limma");
  fd.append("id_col", document.getElementById("proj-map-id").value);
  fd.append("logfc_col", document.getElementById("proj-map-logfc").value);
  fd.append("adjp_col", document.getElementById("proj-map-adjp").value);
  fd.append("adjp_is_neg_log10", String(document.getElementById("proj-neglog10").checked));
  fd.append("p_value_type", document.getElementById("proj-pval-type").value);
  fd.append("status_col", document.getElementById("proj-map-status").value);
  fd.append("nprec_col", document.getElementById("proj-map-nprec").value);
  fd.append("filter_contaminants", String(document.getElementById("proj-filter-contam").checked));
  fd.append("confounds_note", document.getElementById("proj-confounds").value);
  const selectedSheet = document.getElementById("proj-sheet-select")?.value ?? "";
  if (selectedSheet !== "") fd.append("sheet_name", selectedSheet);
  if (state.activeDbId) fd.append("db_id", state.activeDbId);

  const resp = await fetch("/api/experiments/upload", { method: "POST", body: fd });
  const data = await resp.json();
  if (!resp.ok) {
    fb.textContent = `Erro: ${data.detail || resp.status}`;
    return;
  }
  const extraUnmapped = data.unmapped_examples?.length ? ` Exemplos não mapeados: ${data.unmapped_examples.join(", ")}.` : "";
  const extraWarnings = data.warnings?.length ? ` | Avisos: ${data.warnings.join(" ")}` : "";
  const verb = data.appended_to_existing ? `Camada '${data.layer}' salva no contraste` : `Contraste '${data.contrast_label}' (camada '${data.layer}') salvo em projetos.sqlite`;
  fb.textContent = `${verb}! ${data.n_unique_proteins} proteínas únicas (${data.n_rows_mapped} linhas mapeadas), ${data.n_filtered_contaminants} contaminantes filtrados, ${data.n_unmapped} não mapeadas.${extraUnmapped}${extraWarnings}`;
  await loadDatabases();
  await loadOverview(data.exp_id);
  await runSearch();
  await loadCompareMatrix();
  await runCompare();
}

// --- ANOTAR LISTA & EXCEL ---
function renderBatchTable(res) {
  state.lastBatchRows = res.rows || [];
  document.getElementById("btn-batch-export").disabled = state.lastBatchRows.length === 0;
  document.getElementById("batch-stats").textContent = `${res.n_resolved} entradas resolvidas (${res.n_total} linhas na tabela) / ${res.n_not_found} não encontradas${res.n_homonym_inputs ? ` / ⚠️ ${res.n_homonym_inputs} homônimo(s)` : ""}`;

  const homBanner = document.getElementById("batch-homonym-banner");
  if (res.homonym_warnings && res.homonym_warnings.length) {
    homBanner.classList.remove("hidden");
    homBanner.innerHTML = `<div class="alert-box alert-warning"><strong>Atenção — Homônimos detectados (${res.homonym_warnings.length}):</strong> todas as proteínas candidatas foram incluídas abaixo para evitar omissão silenciosa.<br/>${res.homonym_warnings
      .map(
        (h) =>
          `<code>${esc(h.input_id)}</code> &rarr; ${h.candidates.map((c) => `<strong>${esc(c.accession)}</strong> [${esc(c.refs.join(", "))}]`).join(" | ")}`
      )
      .join("<br/>")}</div>`;
  } else {
    homBanner.classList.add("hidden");
    homBanner.innerHTML = "";
  }

  const thead = document.getElementById("batch-thead");
  const tbody = document.getElementById("batch-tbody");
  if (!state.lastBatchRows.length) {
    thead.innerHTML = "";
    tbody.innerHTML = `<tr><td class="muted">Sem linhas.</td></tr>`;
    return;
  }
  const allKeys = Object.keys(state.lastBatchRows[0]);
  const preferred = [
    "input_id", "modo_match", "match_especie_ref", "match_classe_ortologia",
    "accession", "N1_review_status", "N1_locus_tag", "N1_descricao_uniprot",
    "N1_helices_TM", "match_alerta",
  ];
  const n2Cols = allKeys.filter((k) => k.startsWith("N2_") && k.endsWith("_ortologo")).slice(0, 4);
  const expCols = allKeys.filter((k) => k.startsWith("EXP_") && k.endsWith("_logFC")).slice(0, 2);
  const cols = [...preferred, ...n2Cols, ...expCols].filter((c) => allKeys.includes(c));

  thead.innerHTML = `<tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>`;
  tbody.innerHTML = state.lastBatchRows
    .slice(0, 120)
    .map((r) => {
      const cells = cols.map((c) => {
        if (c === "match_alerta" && r.modo_match === "nao_encontrado" && r.match_alerta) {
          return `<td>${esc(r[c])} <button class="btn ghost small btn-batch-search" data-q="${esc(r.input_id)}" style="margin-left:4px;">Buscar em Explorar</button></td>`;
        }
        return `<td>${esc(r[c])}</td>`;
      });
      return `<tr>${cells.join("")}</tr>`;
    })
    .join("");

  tbody.querySelectorAll(".btn-batch-search").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("search-input").value = btn.dataset.q;
      switchTab("explorar");
      runSearch();
    });
  });
}

async function runBatchFromText() {
  const raw = document.getElementById("batch-textarea").value;
  const ids = raw.split(/[\n,;]+/).map((s) => s.trim()).filter(Boolean);
  if (!ids.length) return;
  const incExp = document.getElementById("batch-include-exp").checked && state.activeExpId !== NO_EXP ? state.activeExpId : null;
  const resp = await fetch("/api/batch/annotate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids, db_id: state.activeDbId, include_experiment_id: incExp }),
  });
  renderBatchTable(await resp.json());
}

async function inspectBatchFile(file, sheetName = null) {
  const fd = new FormData();
  fd.append("file", file);
  if (sheetName) fd.append("sheet_name", sheetName);
  const resp = await fetch("/api/batch/upload_inspect", { method: "POST", body: fd });
  const info = await resp.json();
  if (!resp.ok) {
    document.getElementById("batch-file-feedback").textContent = `Erro ao ler planilha: ${info.detail || resp.status}`;
    return;
  }
  document.getElementById("batch-file-box").classList.remove("hidden");
  const sheetWrap = document.getElementById("batch-file-sheet-wrap");
  const sheetSel = document.getElementById("batch-file-sheet");
  const sheets = info.sheets || [];
  if (sheets.length > 1) {
    sheetWrap.classList.remove("hidden");
    sheetSel.innerHTML = "";
    sheets.forEach((s) => {
      const opt = document.createElement("option");
      opt.value = s;
      opt.textContent = s;
      if (s === info.selected_sheet) opt.selected = true;
      sheetSel.appendChild(opt);
    });
  } else {
    sheetWrap.classList.add("hidden");
    sheetSel.innerHTML = "";
  }
  const sheetSuffix = info.selected_sheet ? ` (aba '${info.selected_sheet}')` : "";
  document.getElementById("batch-file-summary").textContent = `Arquivo '${info.filename}'${sheetSuffix}: ${info.n_rows} linhas.`;
  const sel = document.getElementById("batch-file-idcol");
  sel.innerHTML = "";
  info.columns.forEach((c) => {
    const opt = document.createElement("option");
    opt.value = c;
    opt.textContent = c;
    if (info.suggested_mapping?.id_col === c) opt.selected = true;
    sel.appendChild(opt);
  });
}

async function handleBatchFileSelect(ev) {
  const file = ev.target.files[0];
  if (!file) return;
  state.batchFile = file;
  await inspectBatchFile(file, null);
}

async function runBatchFromFile() {
  if (!state.batchFile) return;
  const fb = document.getElementById("batch-file-feedback");
  fb.textContent = "Anotando planilha...";
  const fd = new FormData();
  fd.append("file", state.batchFile);
  fd.append("id_col", document.getElementById("batch-file-idcol").value);
  const selectedSheet = document.getElementById("batch-file-sheet")?.value ?? "";
  if (selectedSheet !== "") fd.append("sheet_name", selectedSheet);
  if (state.activeDbId) fd.append("db_id", state.activeDbId);
  const incExp = document.getElementById("batch-include-exp").checked && state.activeExpId !== NO_EXP ? state.activeExpId : "";
  fd.append("include_experiment_id", incExp);
  const resp = await fetch("/api/batch/annotate_file", { method: "POST", body: fd });
  const data = await resp.json();
  if (!resp.ok) {
    fb.textContent = `Erro ao anotar planilha: ${data.detail || resp.status}`;
    return;
  }
  renderBatchTable(data);
  fb.textContent = "Planilha anotada! Clique em 'Exportar Excel Auditado (.xlsx)' acima.";
}

async function exportBatchExcel() {
  if (!state.lastBatchRows.length) return;
  const sp = state.overview?.species_id || "especie";
  const stamp = new Date().toISOString().slice(0, 19).replace(/[-:T]/g, "");
  const fname = `anotacao_${slugify(sp)}_${stamp}.xlsx`;

  const resp = await fetch("/api/export/xlsx", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      rows: state.lastBatchRows,
      db_id: state.activeDbId,
      filename: fname,
      save_to_saidas: true,
      context_note: `Exportação de ${state.lastBatchRows.length} registros (${sp}) via Dicionário de Ortologia v1.0`,
    }),
  });
  const savedRel = resp.headers.get("X-Saved-Relative-Path") || `saidas/tabelas/${fname}`;
  const savedFull = resp.headers.get("X-Saved-Full-Path") || "";
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fname;
  a.click();
  URL.revokeObjectURL(url);

  const banner = document.getElementById("batch-save-banner");
  banner.classList.remove("hidden");
  banner.innerHTML = `<strong>Excel salvo!</strong><br/>1) Pasta do app: <code>${esc(savedRel)}</code>${savedFull ? ` (<span class="muted">${esc(savedFull)}</span>)` : ""}<br/>2) Cópia baixada na pasta <strong>Downloads</strong> do navegador (<code>${esc(fname)}</code>).`;
}

// --- MATRIZ DE CORRELAÇÃO + COMPARAÇÃO + EXPORTAÇÃO 300 DPI ---
function corrBg(r) {
  if (r === null || r === undefined) return "#f8fafc";
  if (r >= 0.85) return "#bbf7d0";
  if (r >= 0.6) return "#dcfce7";
  if (r >= 0.3) return "#fef9c3";
  if (r >= -0.3) return "#f1f5f9";
  return "#fecaca";
}

async function loadCompareMatrix() {
  const wrap = document.getElementById("cmp-matrix-wrap");
  const data = await apiGet("/api/compare/matrix");
  const tracks = data.tracks || [];
  if (tracks.length < 2) {
    wrap.innerHTML = `<div class="muted" style="padding:14px;">Importe ao menos 2 camadas estatísticas ou 2 contrastes para ver a matriz de correlação (Pearson <em>r</em>).</div>`;
    return;
  }

  const head = `<tr><th>Contraste [camada]</th>${tracks.map((t, i) => `<th>#${i + 1} ${esc(t.track_label)}</th>`).join("")}</tr>`;
  const rows = tracks
    .map((ti, i) => {
      const cells = tracks
        .map((tj, j) => {
          const c = data.matrix[i][j];
          if (i === j) {
            return `<td class="mat-diag">1.00<br/><span class="muted">n=${c.shared_n}</span></td>`;
          }
          const rTxt = c.pearson_r !== null && c.pearson_r !== undefined ? c.pearson_r.toFixed(3) : "—";
          return `<td class="mat-cell" style="background:${corrBg(c.pearson_r)}" data-ea="${esc(ti.exp_id)}" data-la="${esc(ti.layer)}" data-eb="${esc(tj.exp_id)}" data-lb="${esc(tj.layer)}" title="Clique para plotar ${esc(ti.track_label)} vs ${esc(tj.track_label)}">
            ${rTxt}<br/><span class="muted">n=${c.shared_n} | inv=${c.significant_inversions}</span>
          </td>`;
        })
        .join("");
      return `<tr><th>#${i + 1} ${esc(ti.track_label)}</th>${cells}</tr>`;
    })
    .join("");

  wrap.innerHTML = `<table class="data-table compact matrix-table"><thead>${head}</thead><tbody>${rows}</tbody></table>`;
  wrap.querySelectorAll("td.mat-cell").forEach((td) => {
    td.addEventListener("click", async () => {
      document.getElementById("cmp-exp-a").value = td.dataset.ea;
      populateLayerSelect(document.getElementById("cmp-layer-a"), td.dataset.ea, td.dataset.la);
      document.getElementById("cmp-exp-b").value = td.dataset.eb;
      populateLayerSelect(document.getElementById("cmp-layer-b"), td.dataset.eb, td.dataset.lb);
      await runCompare();
    });
  });
}

function selectPointsToLabel(points) {
  const mode = document.getElementById("scatter-label-mode").value;
  if (mode === "none" || !points.length) return [];
  if (mode === "inversions") return points.filter((p) => p.is_inversion).slice(0, 15);
  if (mode === "top8") {
    return [...points]
      .sort((a, b) => Math.max(Math.abs(b.x), Math.abs(b.y)) - Math.max(Math.abs(a.x), Math.abs(a.y)))
      .slice(0, 8);
  }
  if (mode === "custom") {
    const wanted = document
      .getElementById("scatter-custom-labels")
      .value.split(/[\n,;]+/)
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean);
    if (!wanted.length) return [];
    const set = new Set(wanted);
    return points.filter((p) => set.has(String(p.accession || "").toUpperCase()) || set.has(String(p.label || "").toUpperCase()));
  }
  return [];
}

function buildScatterSvgString(cmpData, forPublication = false) {
  const points = cmpData?.scatter_points || [];
  const pair = cmpData?.pair || {};
  const s = cmpData?.summary || {};
  const mA = pair.meta_a || {};
  const mB = pair.meta_b || {};

  const condA = mA.condition_test && mA.condition_control ? `${mA.condition_test} / ${mA.condition_control}` : (mA.contrast_label || mA.name || pair.exp_a);
  const condB = mB.condition_test && mB.condition_control ? `${mB.condition_test} / ${mB.condition_control}` : (mB.contrast_label || mB.name || pair.exp_b);
  const axisA = `log2FC (${condA}) [${pair.layer_a}]`;
  const axisB = `log2FC (${condB}) [${pair.layer_b}]`;

  const W = forPublication ? 800 : 360;
  const H = forPublication ? 700 : 320;
  const PAD_L = forPublication ? 82 : 42;
  const PAD_R = forPublication ? 34 : 18;
  const PAD_T = forPublication ? 70 : 18;
  const PAD_B = forPublication ? 76 : 40;

  const vals = points.flatMap((p) => [p.x, p.y]);
  const maxAbs = Math.max(2, Math.ceil(Math.max(...vals.map((v) => Math.abs(v)))));
  const sx = (v) => PAD_L + ((v + maxAbs) / (2 * maxAbs)) * (W - PAD_L - PAD_R);
  const sy = (v) => H - PAD_B - ((v + maxAbs) / (2 * maxAbs)) * (H - PAD_T - PAD_B);

  const ticks = [-maxAbs, -Math.round(maxAbs / 2), 0, Math.round(maxAbs / 2), maxAbs];
  const tickMarks = forPublication
    ? ticks
        .map(
          (t) =>
            `<line x1="${sx(t).toFixed(1)}" y1="${H - PAD_B}" x2="${sx(t).toFixed(1)}" y2="${H - PAD_B + 5}" stroke="#475569"/>` +
            `<text x="${sx(t).toFixed(1)}" y="${H - PAD_B + 20}" text-anchor="middle" font-size="13" fill="#334155">${t}</text>` +
            `<line x1="${PAD_L - 5}" y1="${sy(t).toFixed(1)}" x2="${PAD_L}" y2="${sy(t).toFixed(1)}" stroke="#475569"/>` +
            `<text x="${PAD_L - 10}" y="${(sy(t) + 4).toFixed(1)}" text-anchor="end" font-size="13" fill="#334155">${t}</text>`
        )
        .join("")
    : "";

  const rScale = forPublication ? 1.55 : 1.0;
  const circles = points
    .map((p) => {
      const isInv = Boolean(p.is_inversion);
      const isSig = Boolean(p.sig_a || p.sig_b);
      const col = isInv ? "#dc2626" : isSig ? "#2563eb" : "#94a3b8";
      const r = (isInv ? 4.2 : isSig ? 3.0 : 2.1) * rScale;
      const op = isInv ? 0.95 : isSig ? 0.72 : 0.42;
      return `<circle class="sc-pt" data-acc="${esc(p.accession)}" cx="${sx(p.x).toFixed(1)}" cy="${sy(p.y).toFixed(1)}" r="${r.toFixed(1)}" fill="${col}" fill-opacity="${op}" style="cursor:pointer;"><title>${esc(p.label)} (${esc(p.accession)})\nA: ${fmtNum(p.x)} | B: ${fmtNum(p.y)}</title></circle>`;
    })
    .join("");

  const toLabel = selectPointsToLabel(points);
  const fSizeLbl = forPublication ? 12 : 9.5;
  const labelsSvg = toLabel
    .map((p) => {
      const x = sx(p.x) + (forPublication ? 7 : 5);
      const y = sy(p.y) - (forPublication ? 5 : 3);
      return `<text x="${x.toFixed(1)}" y="${y.toFixed(1)}" font-size="${fSizeLbl}" font-weight="700" fill="#0f172a" stroke="#ffffff" stroke-width="2.5" paint-order="stroke">${esc(p.label)}</text>`;
    })
    .join("");

  const rTxt = s.pearson_r !== null && s.pearson_r !== undefined ? s.pearson_r.toFixed(3) : "—";
  const headerSvg = forPublication
    ? `<text x="${W / 2}" y="28" text-anchor="middle" font-size="18" font-weight="700" fill="#0f172a">${esc(cmpData.species_id)}: ${esc(axisA)} vs. ${esc(axisB)}</text>` +
      `<text x="${W / 2}" y="50" text-anchor="middle" font-size="13.5" fill="#475569">n = ${s.shared_quantified} compartilhadas | Pearson r = ${rTxt} | Mesma direção = ${s.same_direction_pct}% | Inversões sig. = ${s.significant_inversions}</text>`
    : "";

  const legendSvg = forPublication
    ? `<g transform="translate(${PAD_L + 12}, ${PAD_T + 14})">
         <rect x="-6" y="-12" width="245" height="58" rx="6" fill="#ffffff" fill-opacity="0.9" stroke="#cbd5e1"/>
         <circle cx="6" cy="0" r="4.5" fill="#dc2626"/><text x="16" y="4" font-size="12" fill="#1e293b">Inversão significativa (ambos sig.)</text>
         <circle cx="6" cy="18" r="4.5" fill="#2563eb"/><text x="16" y="22" font-size="12" fill="#1e293b">Significativa concordante</text>
         <circle cx="6" cy="36" r="4.5" fill="#94a3b8"/><text x="16" y="40" font-size="12" fill="#1e293b">Demais proteínas compartilhadas</text>
       </g>`
    : "";

  const fAxis = forPublication ? 14.5 : 10.5;
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" font-family="Arial, Helvetica, sans-serif">
    <rect x="0" y="0" width="${W}" height="${H}" fill="#ffffff"/>
    ${headerSvg}
    <line x1="${sx(-maxAbs)}" y1="${sy(-maxAbs)}" x2="${sx(maxAbs)}" y2="${sy(maxAbs)}" stroke="#cbd5e1" stroke-width="${forPublication ? 1.5 : 1}" stroke-dasharray="5 4"/>
    <line x1="${sx(0)}" y1="${PAD_T}" x2="${sx(0)}" y2="${H - PAD_B}" stroke="#e2e8f0" stroke-width="${forPublication ? 1.3 : 1}"/>
    <line x1="${PAD_L}" y1="${sy(0)}" x2="${W - PAD_R}" y2="${sy(0)}" stroke="#e2e8f0" stroke-width="${forPublication ? 1.3 : 1}"/>
    <rect x="${PAD_L}" y="${PAD_T}" width="${W - PAD_L - PAD_R}" height="${H - PAD_T - PAD_B}" fill="none" stroke="#64748b" stroke-width="${forPublication ? 1.4 : 1}"/>
    ${tickMarks}
    ${circles}
    ${labelsSvg}
    ${legendSvg}
    <text x="${(PAD_L + W - PAD_R) / 2}" y="${H - (forPublication ? 20 : 9)}" text-anchor="middle" font-size="${fAxis}" font-weight="600" fill="#1e293b">${esc(axisA)}</text>
    <text x="${forPublication ? 24 : 13}" y="${(PAD_T + H - PAD_B) / 2}" text-anchor="middle" font-size="${fAxis}" font-weight="600" fill="#1e293b" transform="rotate(-90 ${forPublication ? 24 : 13} ${(PAD_T + H - PAD_B) / 2})">${esc(axisB)}</text>
  </svg>`;
}

function renderScatter() {
  const wrap = document.getElementById("cmp-scatter-wrap");
  if (!state.lastCompareData || !(state.lastCompareData.scatter_points || []).length) {
    wrap.innerHTML = `<div class="muted" style="padding:36px;text-align:center;">Sem pontos compartilhados para plotar.</div>`;
    return;
  }
  wrap.innerHTML = buildScatterSvgString(state.lastCompareData, false);
  wrap.querySelectorAll(".sc-pt").forEach((c) => {
    c.addEventListener("click", () => openProteinModal(c.dataset.acc));
  });
}

async function saveAndDownloadFigure(format) {
  if (!state.lastCompareData || !(state.lastCompareData.scatter_points || []).length) return;
  const pair = state.lastCompareData.pair;
  const sp = state.lastCompareData.species_id || "especie";
  const stamp = new Date().toISOString().slice(0, 19).replace(/[-:T]/g, "");
  const fname = `scatter_${slugify(sp)}_${slugify(pair.layer_a)}_vs_${slugify(pair.layer_b)}_${stamp}.${format}`;
  const svgStr = buildScatterSvgString(state.lastCompareData, true);

  let blob;
  let b64;
  if (format === "svg") {
    blob = new Blob([svgStr], { type: "image/svg+xml;charset=utf-8" });
    b64 = btoa(unescape(encodeURIComponent(svgStr)));
  } else {
    // Render PNG 300 DPI (2400 x 2100 px) via canvas 3x
    const img = new Image();
    const svgBlob = new Blob([svgStr], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(svgBlob);
    await new Promise((resolve, reject) => {
      img.onload = resolve;
      img.onerror = reject;
      img.src = url;
    });
    const canvas = document.createElement("canvas");
    canvas.width = 2400;
    canvas.height = 2100;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    URL.revokeObjectURL(url);
    const dataUrl = canvas.toDataURL("image/png");
    b64 = dataUrl.split(",")[1];
    blob = await (await fetch(dataUrl)).blob();
  }

  // Salva automaticamente em saidas/figuras/
  const saveResp = await fetch("/api/saidas/salvar", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ subfolder: "figuras", filename: fname, content_base64: b64 }),
  });
  const saved = await saveResp.json();

  // Dispara download no navegador
  const dlUrl = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = dlUrl;
  a.download = fname;
  a.click();
  URL.revokeObjectURL(dlUrl);

  const banner = document.getElementById("fig-save-banner");
  banner.classList.remove("hidden");
  banner.innerHTML = `<strong>Figura ${format.toUpperCase()} salva!</strong><br/>1) Pasta do app: <code>${esc(saved.relative_path || `saidas/figuras/${fname}`)}</code><br/>2) Baixada também na pasta <strong>Downloads</strong> (<code>${esc(fname)}</code>).`;
}

async function runCompare() {
  const expA = document.getElementById("cmp-exp-a").value;
  const layerA = document.getElementById("cmp-layer-a").value;
  const expB = document.getElementById("cmp-exp-b").value;
  const layerB = document.getElementById("cmp-layer-b").value;

  if (!expA || !expB || !layerA || !layerB) {
    state.lastCompareData = null;
    document.getElementById("cmp-kpis").innerHTML = `<div class="muted">Importe ao menos um contraste com dados quantitativos nesta espécie para comparar camadas ou tratamentos.</div>`;
    document.getElementById("cmp-tbody").innerHTML = "";
    renderScatter();
    return;
  }

  const data = await apiGet("/api/compare", {
    exp_a: expA,
    layer_a: layerA,
    exp_b: expB,
    layer_b: layerB,
    q: document.getElementById("cmp-search").value.trim(),
    only_discordant_or_sig: document.getElementById("cmp-only-sig").checked,
    only_shared: document.getElementById("cmp-only-shared").checked,
    only_inversions: document.getElementById("cmp-only-inv").checked,
    only_uncharacterized: document.getElementById("cmp-only-unchar").checked,
    only_tm: document.getElementById("cmp-only-tm").checked,
    min_abs_logfc: document.getElementById("cmp-min-lfc").value,
  });
  state.lastCompareData = data;

  const s = data.summary;
  const rTxt = s.pearson_r !== null && s.pearson_r !== undefined ? s.pearson_r.toFixed(3) : "—";
  document.getElementById("cmp-kpis").innerHTML = `
    <div class="kpi"><div class="val">${s.total_filtered}</div><div class="lbl">Exibidas após filtros</div></div>
    <div class="kpi"><div class="val">${s.shared_quantified}</div><div class="lbl">Compartilhadas (A &cap; B)</div></div>
    <div class="kpi"><div class="val">${rTxt}</div><div class="lbl">Correlação de Pearson (r)</div></div>
    <div class="kpi"><div class="val">${s.same_direction_pct}%</div><div class="lbl">Mesma direção de logFC</div></div>
    <div class="kpi"><div class="val">${s.significant_inversions}</div><div class="lbl">Inversões (ambos sig.)</div></div>
  `;

  document.getElementById("cmp-th-a").textContent = `A: ${data.pair.meta_a?.contrast_label || expA} [${layerA}]`;
  document.getElementById("cmp-th-b").textContent = `B: ${data.pair.meta_b?.contrast_label || expB} [${layerB}]`;
  renderScatter();

  const tbody = document.getElementById("cmp-tbody");
  if (!data.rows.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="muted" style="text-align:center;padding:18px;">Nenhuma proteína atende aos filtros da comparação.</td></tr>`;
    return;
  }
  tbody.innerHTML = data.rows
    .map(
      (r) => `<tr data-acc="${esc(r.accession)}">
        <td><strong>${esc(r.accession)}</strong><br/><span class="muted">${esc(r.locus_tag || "—")}</span></td>
        <td>${r.is_uncharacterized ? '<span class="badge badge-unchar">Unchar</span> ' : ""}${esc(r.description)}${r.eggnog_name ? ` <span class="muted">(${esc(r.eggnog_name)})</span>` : ""}</td>
        <td>${r.tm_count >= 1 ? `<span class="badge badge-tm">${r.tm_count} TM</span>` : "0"}</td>
        <td>${statusBadge(r.status_a, r.logfc_a)}</td>
        <td>${statusBadge(r.status_b, r.logfc_b)}</td>
        <td>${r.delta_logfc !== null && r.delta_logfc !== undefined ? fmtNum(r.delta_logfc) : "—"}${r.is_inversion ? ' <span class="badge badge-up">INVERSÃO</span>' : ""}</td>
      </tr>`
    )
    .join("");

  tbody.querySelectorAll("tr[data-acc]").forEach((tr) => {
    tr.addEventListener("click", () => openProteinModal(tr.dataset.acc));
  });
}

function openProteinModal(acc) {
  document.getElementById("protein-modal").classList.remove("hidden");
  loadProteinDetail(acc, document.getElementById("modal-body"));
}

function closeProteinModal() {
  document.getElementById("protein-modal").classList.add("hidden");
}

async function checkGitHubRelease() {
  const btn = document.getElementById("btn-check-release");
  const box = document.getElementById("gov-updates-box");
  btn.disabled = true;
  box.classList.remove("hidden");
  box.innerHTML = `<div class="muted" style="padding:8px;">Verificando última Release publicada no GitHub...</div>`;
  try {
    const r = await fetch("/api/releases/latest");
    const data = await r.json();
    const badge =
      data.status === "atualizado"
        ? '<span class="badge cls-1to1">Atualizado</span>'
        : data.status === "atualizacao_disponivel"
          ? '<span class="badge badge-tm">Nova Release disponível</span>'
          : '<span class="badge cls-semhit">Aviso</span>';
    if (data.download_url) {
      document.getElementById("gov-release-url").value = data.download_url;
    }
    box.innerHTML = `<div class="alert-box alert-info">${badge} <strong>${esc(data.message)}</strong>${
      data.status === "atualizacao_disponivel"
        ? ' Clique em <strong>Baixar / Atualizar da Release</strong> abaixo para instalar sem perder seus projetos.'
        : ""
    }</div>`;
  } catch (e) {
    box.innerHTML = `<div class="alert-box alert-warning">Erro ao consultar Releases do GitHub: ${esc(e.message)}</div>`;
  } finally {
    btn.disabled = false;
  }
}

async function checkUniProtUpdates() {
  const btn = document.getElementById("btn-check-uniprot");
  const box = document.getElementById("gov-updates-box");
  btn.disabled = true;
  box.classList.remove("hidden");
  box.innerHTML = `<div class="muted" style="padding:8px;">Consultando contagem real entregue hoje pelo UniProtKB (<code>X-Total-Results</code>)...</div>`;
  try {
    const r = await fetch("/api/updates/check");
    const data = await r.json();
    const rows = (data.items || [])
      .map((it) => {
        const badge =
          it.status === "atualizado"
            ? '<span class="badge cls-1to1">Atualizado</span>'
            : it.status === "atualizacao_disponivel"
              ? '<span class="badge badge-tm">Contagem mudou</span>'
              : '<span class="badge cls-semhit">Offline / aviso</span>';
        const rem = it.remote ? `${it.remote.protein_count} prot. (${esc(it.remote.uniprot_release || it.remote.modified || "—")})` : "—";
        return `<tr>
          <td><strong>${esc(it.species_id)}</strong></td>
          <td><code>${esc(it.proteome_id || "—")}</code></td>
          <td>${it.local_protein_count} prot. (${esc((it.local_build_utc || "").slice(0, 10))})</td>
          <td>${rem}</td>
          <td>${badge} <span class="muted">${esc(it.message)}</span></td>
        </tr>`;
      })
      .join("");
    box.innerHTML = `
      <table class="data-table compact">
        <thead><tr><th>Espécie</th><th>Proteome ID</th><th>Local</th><th>UniProtKB atual</th><th>Status</th></tr></thead>
        <tbody>${rows}</tbody>
      </table>
      <div class="muted" style="font-size:12px;margin-top:6px;"><em>Informativo:</em> novas compilações dos bancos (incluindo DIAMOND e validação) são publicadas pelo mantenedor na aba Releases do GitHub. Use <strong>Baixar / Atualizar da Release</strong> abaixo para recebê-las.</div>
    `;
  } catch (e) {
    box.innerHTML = `<div class="alert-box alert-warning">Erro ao consultar UniProtKB: ${esc(e.message)}</div>`;
  } finally {
    btn.disabled = false;
  }
}

async function loadSystemCapabilities() {
  try {
    const r = await fetch("/api/system/capabilities");
    const cap = await r.json();
    const urlInput = document.getElementById("gov-release-url");
    if (urlInput && !urlInput.value) {
      if (cap.github_repo) {
        urlInput.placeholder = `Repositório oficial configurado: ${cap.github_repo} (deixe vazio para última Release)`;
      } else if (cap.release_download_url) {
        urlInput.placeholder = `URL oficial: ${cap.release_download_url}`;
      }
    }
  } catch (_) {
    // silencioso
  }
}

async function reloadAllAfterDbChange() {
  state.activeDbId = null;
  await loadDatabases();
  if (state.databases.length) {
    await loadOverview();
    await Promise.all([runSearch(), loadCompareMatrix(), runCompare()]);
  }
}

async function runDownloadRelease() {
  const st = document.getElementById("gov-db-action-status");
  const btn = document.getElementById("btn-download-release");
  const url = document.getElementById("gov-release-url").value.trim();
  btn.disabled = true;
  st.textContent = "Baixando pacote .zip da Release e validando hashes SHA-256...";
  try {
    const resp = await fetch("/api/databases/download_release", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: url || null }),
    });
    const data = await resp.json();
    if (!resp.ok) {
      st.textContent = `Aviso: ${data.detail || resp.status}`;
      return;
    }
    const nDbs = Object.keys(data.databases || {}).length;
    const verLabel = data.installed_version ? ` (v${data.installed_version})` : "";
    const hashMsg = data.sha256_verified
      ? `verificados por SHA-256 via ${data.sha256_source || "manifesto"}`
      : `instalado sem hash de referência (SHA-256 local: ${(data.zip_sha256 || "").slice(0, 16)}...)`;
    st.textContent = `Bancos atualizados com sucesso${verLabel}: ${nDbs} arquivo(s) — ${hashMsg}.`;
    const updBox = document.getElementById("gov-updates-box");
    if (updBox && !updBox.classList.contains("hidden")) {
      updBox.innerHTML = `<div class="alert-box alert-info"><span class="badge cls-1to1">Atualizado</span> <strong>Versão ${esc(data.installed_version || "")} instalada em data/.</strong></div>`;
    }
    await reloadAllAfterDbChange();
  } catch (e) {
    st.textContent = `Erro ao baixar Release: ${e.message}`;
  } finally {
    btn.disabled = false;
  }
}

async function runUploadBanksZip(ev) {
  const file = ev.target.files[0];
  if (!file) return;
  const st = document.getElementById("gov-db-action-status");
  st.textContent = `Validando e instalando '${file.name}' em data/...`;
  const fd = new FormData();
  fd.append("file", file);
  try {
    const resp = await fetch("/api/databases/upload_zip", { method: "POST", body: fd });
    const data = await resp.json();
    if (!resp.ok) {
      st.textContent = `Erro ao instalar .zip: ${data.detail || resp.status}`;
      return;
    }
    st.textContent = `Pacote instalado! ${Object.keys(data.databases || {}).length} banco(s) ativos em data/.`;
    await reloadAllAfterDbChange();
  } catch (e) {
    st.textContent = `Erro: ${e.message}`;
  } finally {
    ev.target.value = "";
  }
}

window.addEventListener("DOMContentLoaded", async () => {
  setupTabs();
  await Promise.all([loadDatabases(), loadImportGuide(), loadSystemCapabilities()]);
  if (state.databases.length) {
    await loadOverview();
    await Promise.all([runSearch(), loadCompareMatrix(), runCompare()]);
  } else {
    switchTab("governanca");
    const st = document.getElementById("gov-db-action-status");
    if (st) st.textContent = "Nenhum banco .sqlite encontrado em data/. Use 'Baixar / Atualizar da Release' ou 'Carregar pacote .zip local' acima.";
  }

  document.getElementById("global-db").addEventListener("change", async (ev) => {
    state.activeDbId = ev.target.value;
    state.selectedAcc = null;
    await loadOverview();
    await Promise.all([runSearch(), loadCompareMatrix(), runCompare()]);
  });
  document.getElementById("global-exp").addEventListener("change", async (ev) => {
    state.activeExpId = ev.target.value;
    state.activeLayer = "";
    syncGlobalContextUI();
    renderProjectsList(state.overview);
    await runSearch();
  });
  document.getElementById("global-layer").addEventListener("change", async (ev) => {
    state.activeLayer = ev.target.value;
    syncGlobalContextUI();
    await runSearch();
  });

  // Explorar
  document.getElementById("btn-search").addEventListener("click", runSearch);
  document.getElementById("search-input").addEventListener("keydown", (e) => { if (e.key === "Enter") runSearch(); });
  document.getElementById("btn-clear").addEventListener("click", () => {
    document.getElementById("search-input").value = "";
    ["flt-unchar", "flt-tm", "flt-sig", "flt-noyeast"].forEach((id) => (document.getElementById(id).checked = false));
    runSearch();
  });
  ["flt-unchar", "flt-tm", "flt-sig", "flt-noyeast"].forEach((id) => {
    document.getElementById(id).addEventListener("change", runSearch);
  });

  // Projetos & Importar
  document.getElementById("btn-proj-clear-all")?.addEventListener("click", async () => {
    const sp = state.overview?.species_id || "esta espécie";
    const n = (state.overview?.experiments || []).length;
    if (!n) return;
    if (!confirm(`Remover TODOS os ${n} contraste(s) salvos de ${sp} em projetos.sqlite?\n\nOs bancos de ortologia não serão alterados.`)) return;
    const p = new URLSearchParams();
    if (state.activeDbId) p.set("db_id", state.activeDbId);
    const resp = await fetch(`/api/experiments?${p.toString()}`, { method: "DELETE" });
    if (resp.ok) {
      state.activeExpId = NO_EXP;
      state.activeLayer = "";
      await loadDatabases();
      await loadOverview(NO_EXP);
      await Promise.all([runSearch(), loadCompareMatrix(), runCompare()]);
    }
  });
  document.getElementById("proj-target-exp").addEventListener("change", (ev) => {
    const isAppend = Boolean(ev.target.value);
    document.getElementById("proj-new-contrast-fields").classList.toggle("hidden", isAppend);
  });
  document.getElementById("proj-file").addEventListener("change", handleProjectFileSelect);
  document.getElementById("proj-sheet-select")?.addEventListener("change", (ev) => {
    if (state.projFile) inspectProjectFile(state.projFile, ev.target.value, false);
  });
  document.getElementById("btn-proj-ingest").addEventListener("click", runProjectIngest);

  // Lote
  document.getElementById("btn-batch-run").addEventListener("click", runBatchFromText);
  document.getElementById("btn-batch-export").addEventListener("click", exportBatchExcel);
  document.getElementById("batch-file").addEventListener("change", handleBatchFileSelect);
  document.getElementById("batch-file-sheet")?.addEventListener("change", (ev) => {
    if (state.batchFile) inspectBatchFile(state.batchFile, ev.target.value);
  });
  document.getElementById("btn-batch-file-run").addEventListener("click", runBatchFromFile);

  // Comparar
  document.getElementById("cmp-exp-a").addEventListener("change", (ev) => {
    populateLayerSelect(document.getElementById("cmp-layer-a"), ev.target.value);
    runCompare();
  });
  document.getElementById("cmp-exp-b").addEventListener("change", (ev) => {
    populateLayerSelect(document.getElementById("cmp-layer-b"), ev.target.value);
    runCompare();
  });
  document.getElementById("btn-compare").addEventListener("click", runCompare);
  document.getElementById("cmp-search").addEventListener("keydown", (e) => { if (e.key === "Enter") runCompare(); });
  ["cmp-layer-a", "cmp-layer-b", "cmp-only-sig", "cmp-only-shared", "cmp-only-inv", "cmp-only-unchar", "cmp-only-tm", "cmp-min-lfc"].forEach((id) => {
    document.getElementById(id).addEventListener("change", runCompare);
  });
  document.getElementById("scatter-label-mode").addEventListener("change", (ev) => {
    document.getElementById("scatter-custom-labels").classList.toggle("hidden", ev.target.value !== "custom");
    renderScatter();
  });
  document.getElementById("scatter-custom-labels").addEventListener("input", renderScatter);
  document.getElementById("btn-export-svg").addEventListener("click", () => saveAndDownloadFigure("svg"));
  document.getElementById("btn-export-png").addEventListener("click", () => saveAndDownloadFigure("png"));

  // Modal e Sobre & Atualizações
  document.getElementById("modal-close").addEventListener("click", closeProteinModal);
  document.getElementById("modal-backdrop").addEventListener("click", closeProteinModal);
  document.getElementById("btn-check-release").addEventListener("click", checkGitHubRelease);
  document.getElementById("btn-check-uniprot").addEventListener("click", checkUniProtUpdates);
  document.getElementById("btn-download-release").addEventListener("click", runDownloadRelease);
  document.getElementById("gov-upload-zip").addEventListener("change", runUploadBanksZip);
  document.getElementById("btn-copy-citation")?.addEventListener("click", async () => {
    const text =
      "Reference proteomes, gene aliases, topology and GO terms were obtained from UniProtKB (The UniProt Consortium, Nucleic Acids Res. 2025, doi:10.1093/nar/gkae1010). " +
      "Reciprocal best-hit (RBH) orthology was computed with DIAMOND (--ultra-sensitive; Buchfink et al., Nat. Methods 2021, doi:10.1038/s41592-021-01101-x). " +
      "Exploratory distant annotations (when enabled) used eggNOG-mapper v2 (Cantalapiedra et al., Mol. Biol. Evol. 2021, doi:10.1093/molbev/msab293) with target-genus exclusion. " +
      "On-demand domain and structural discovery leveraged InterPro/InterPro-N (Blum et al., Nucleic Acids Res. 2025, doi:10.1093/nar/gkae1082), " +
      "AlphaFold DB (Jumper et al., Nature 2021, doi:10.1038/s41586-021-03819-2; Varadi et al., Nucleic Acids Res. 2024, doi:10.1093/nar/gkad1011) " +
      "and Foldseek (van Kempen et al., Nat. Biotechnol. 2024, doi:10.1038/s41587-023-01773-0).";
    const st = document.getElementById("copy-citation-status");
    try {
      await navigator.clipboard.writeText(text);
      if (st) st.textContent = "Texto copiado para a área de transferência! Cole diretamente na seção Métodos do seu manuscrito.";
    } catch (_) {
      window.prompt("Copie o texto abaixo (Ctrl+C):", text);
    }
  });
});
