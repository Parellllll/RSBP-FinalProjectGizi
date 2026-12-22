(function () {
  "use strict";

  const DATA = window.KG_DATA;
  if (!DATA) {
    document.body.innerHTML = "<p style='padding:2rem;color:#dc2626'>Gagal memuat web/data/kg_data.js. Jalankan <code>python code/python/build_clean_dataset.py</code> terlebih dahulu.</p>";
    return;
  }

  const FOODS = DATA.foods;
  const FOOD_BY_ID = new Map(FOODS.map((f) => [f.id, f]));
  const FOOD_BY_NAME = new Map(FOODS.map((f) => [f.name.toLowerCase(), f]));
  const RULES = DATA.rules;
  const META = DATA.meta;

  const NODE_COLORS = {
    Makanan: "#EC4899",
    KategoriPangan: "#F59E0B",
    Bahan: "#10B981",
    ProfilGizi: "#06B6D4",
    TujuanGizi: "#3B82F6",
    ZatGizi: "#8B5CF6",
    KondisiKhusus: "#EF4444",
  };

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // ============================================================================
  // Inference Engine (100% Equivalent to FOL Rules & Neo4j Cypher CQ1-CQ6)
  // ============================================================================
  function isBlocked(food, selectedConditions) {
    const reasons = [];
    for (const cond of selectedConditions) {
      const katBlocked = (RULES.kategori_melarang[cond] || []).includes(food.kat);
      if (katBlocked && !(cond === "Intoleransi Laktosa" && food.bebas_laktosa)) {
        reasons.push(`Pewarisan Kategori IS_A (${food.kat}) oleh ${cond}`);
      }
      const pgBlocked = food.profil.some(([pg]) => (RULES.profil_melarang[cond] || []).includes(pg));
      if (pgBlocked) {
        reasons.push(`Profil Gizi dilarang oleh ${cond}`);
      }
      if (food.melarang.includes(cond)) {
        reasons.push(food.alasan[cond] || `Larangan tingkat item oleh ${cond}`);
      }
      const badBahan = food.bahan.filter((b) => (RULES.bahan_melarang[cond] || []).includes(b));
      if (badBahan.length > 0 && !(cond === "Intoleransi Laktosa" && food.bebas_laktosa)) {
        reasons.push(`Multi-hop Bahan Resep (${badBahan.join(", ")}) oleh ${cond}`);
      }
    }
    return reasons;
  }

  function scoreForTujuan(food, tujuan) {
    let total = 0;
    const steps = [];
    for (const [pg, rb] of food.profil) {
      const targets = RULES.profil_tujuan[pg] || [];
      for (const [tName, db] of targets) {
        if (tName === tujuan) {
          const prod = rb * db;
          total += prod;
          steps.push({ pg, rb, db, prod });
        }
      }
    }
    return { score: Math.round(total * 1000) / 1000, steps };
  }

  function buildEquivalentCypher(tujuan, conditions, onlyLazim, onlyHalal, kategori, limit) {
    const lines = [
      `MATCH (m:Makanan)-[:IS_A]->(k:KategoriPangan),`,
      `      (m)-[r:MEMILIKI_PROFIL]->(pg:ProfilGizi)-[d:MENDUKUNG]->(t:TujuanGizi {nama: '${tujuan}'})`,
    ];
    const wheres = [];
    if (onlyLazim) wheres.push(`m.kelayakan_menu = 'Lazim'`);
    if (onlyHalal) wheres.push(`m.status_halal = 'Halal'`);
    if (kategori) wheres.push(`k.nama = '${kategori}'`);
    if (conditions.length > 0) {
      const cList = conditions.map((c) => `'${c}'`).join(", ");
      if (conditions.includes("Intoleransi Laktosa")) {
        wheres.push(
          `NOT (EXISTS { MATCH (c:KondisiKhusus)-[:MELARANG]->(k) WHERE c.nama = 'Intoleransi Laktosa' } AND coalesce(m.bebas_laktosa, false) = false)`
        );
        wheres.push(
          `NOT (EXISTS { MATCH (m)-[:MENGANDUNG]->(:Bahan)<-[:MELARANG]-(:KondisiKhusus {nama: 'Intoleransi Laktosa'}) } AND coalesce(m.bebas_laktosa, false) = false)`
        );
      }
      const nonLak = conditions.filter((c) => c !== "Intoleransi Laktosa");
      if (nonLak.length > 0) {
        const nl = nonLak.map((c) => `'${c}'`).join(", ");
        wheres.push(`NOT EXISTS { MATCH (c:KondisiKhusus)-[:MELARANG]->(k) WHERE c.nama IN [${nl}] }`);
        wheres.push(`NOT EXISTS { MATCH (m)-[:MENGANDUNG]->(:Bahan)<-[:MELARANG]-(c:KondisiKhusus) WHERE c.nama IN [${nl}] }`);
      }
      wheres.push(`NOT EXISTS { MATCH (c:KondisiKhusus)-[:MELARANG]->(pg) WHERE c.nama IN [${cList}] }`);
      wheres.push(`NOT EXISTS { MATCH (c:KondisiKhusus)-[:MELARANG]->(m) WHERE c.nama IN [${cList}] }`);
    }
    if (wheres.length > 0) {
      lines.push("WHERE " + wheres.join("\n  AND "));
    }
    lines.push(
      `RETURN m.id AS ID, m.nama AS Rekomendasi_Menu, k.nama AS Kategori,`,
      `       m.kalori AS Kalori, m.protein AS Protein,`,
      `       collect(DISTINCT pg.nama) AS Jalur_Penalaran,`,
      `       round(sum(r.bobot * d.bobot), 3) AS Skor_Kesesuaian`,
      tujuan === "Weight Loss"
        ? `ORDER BY Skor_Kesesuaian DESC, m.protein DESC, m.kalori ASC`
        : `ORDER BY Skor_Kesesuaian DESC, m.protein DESC, m.kalori DESC`,
      `LIMIT ${limit};`
    );
    return lines.join("\n");
  }

  // ============================================================================
  // UI Init
  // ============================================================================
  function initHeader() {
    const topo = META.topology;
    document.getElementById("topStats").innerHTML = `
      <div class="top-pill"><strong>${topo.Total_Nodes.toLocaleString("id-ID")}</strong><span>Simpul Graf</span></div>
      <div class="top-pill"><strong>${topo.Total_Edges.toLocaleString("id-ID")}</strong><span>Relasi Semantik</span></div>
      <div class="top-pill"><strong>${(topo.Relationship_Richness * 100).toFixed(1)}%</strong><span>Rel. Richness</span></div>
      <div class="top-pill"><strong>${META.louvain_community_count} Kluster</strong><span>Louvain Q=${META.louvain_modularity}</span></div>
    `;
  }

  function initTabs() {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.tab;
        switchTab(target);
      });
    });
  }

  function switchTab(tabName) {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabName}`));
  }

  // ============================================================================
  // TAB 1: Konsultasi & Rekomendasi (CQ1)
  // ============================================================================
  function initConsultControls() {
    const selTujuan = document.getElementById("selectTujuan");
    RULES.tujuan.forEach((t) => {
      const opt = document.createElement("option");
      opt.value = t.name;
      opt.textContent = t.name;
      selTujuan.appendChild(opt);
    });
    selTujuan.value = "Weight Loss";

    const selKat = document.getElementById("selectKategori");
    Object.keys(RULES.kategori_desc).sort().forEach((k) => {
      const opt = document.createElement("option");
      opt.value = k;
      opt.textContent = k;
      selKat.appendChild(opt);
    });

    const checksWrap = document.getElementById("kondisiChecks");
    RULES.kondisi.forEach((c) => {
      const lbl = document.createElement("label");
      lbl.className = "check-item";
      lbl.innerHTML = `
        <input type="checkbox" value="${esc(c.name)}" />
        <div><strong>${esc(c.name)}</strong><small>${esc(c.desc)}</small></div>
      `;
      const cb = lbl.querySelector("input");
      cb.addEventListener("change", () => {
        lbl.classList.toggle("checked", cb.checked);
        renderConsult();
      });
      checksWrap.appendChild(lbl);
    });

    ["selectTujuan", "selectKategori", "limitSelect", "toggleLazim", "toggleHalal"].forEach((id) => {
      document.getElementById(id).addEventListener("change", renderConsult);
    });
    document.getElementById("searchFood").addEventListener("input", renderConsult);

    document.getElementById("btnCopyCypher").addEventListener("click", () => {
      const text = document.getElementById("liveCypherBox").textContent;
      navigator.clipboard?.writeText(text);
      const btn = document.getElementById("btnCopyCypher");
      btn.textContent = "Tersalin!";
      setTimeout(() => (btn.textContent = "Salin Kueri Cypher"), 1500);
    });

    renderConsult();
  }

  function renderConsult() {
    const tujuan = document.getElementById("selectTujuan").value;
    const conditions = Array.from(document.querySelectorAll("#kondisiChecks input:checked")).map((i) => i.value);
    const kategori = document.getElementById("selectKategori").value;
    const query = document.getElementById("searchFood").value.trim().toLowerCase();
    const onlyLazim = document.getElementById("toggleLazim").checked;
    const onlyHalal = document.getElementById("toggleHalal").checked;
    const limit = parseInt(document.getElementById("limitSelect").value, 10);

    document.getElementById("liveCypherBox").textContent = buildEquivalentCypher(
      tujuan, conditions, onlyLazim, onlyHalal, kategori, limit
    );

    const eligible = [];
    let blockedCount = 0;

    for (const f of FOODS) {
      if (onlyLazim && f.layak !== "Lazim") continue;
      if (onlyHalal && f.halal !== "Halal") continue;
      if (kategori && f.kat !== kategori) continue;
      if (query && !f.name.toLowerCase().includes(query) && !f.kat.toLowerCase().includes(query)) continue;

      const blocks = isBlocked(f, conditions);
      if (blocks.length > 0) {
        blockedCount++;
        continue;
      }

      const scored = scoreForTujuan(f, tujuan);
      if (scored.score > 0) {
        eligible.push({ food: f, ...scored });
      }
    }

    eligible.sort((a, b) => {
      if (b.score !== a.score) return b.score - a.score;
      if (b.food.prot !== a.food.prot) return b.food.prot - a.food.prot;
      return tujuan === "Weight Loss" ? a.food.kal - b.food.kal : b.food.kal - a.food.kal;
    });

    const shown = eligible.slice(0, limit);
    document.getElementById("consultSummary").innerHTML = `
      Ditemukan <strong>${eligible.length}</strong> menu aman &amp; sesuai untuk <strong>${esc(tujuan)}</strong>
      ${conditions.length ? ` (<strong>${blockedCount}</strong> item disaring kontraindikasi: ${esc(conditions.join(", "))})` : ""}
      • Menampilkan Top <strong>${shown.length}</strong>
    `;

    const grid = document.getElementById("foodResults");
    if (shown.length === 0) {
      grid.innerHTML = `<div class="card" style="grid-column:1/-1;text-align:center;">Tidak ada menu yang memenuhi seluruh kombinasi filter saat ini. Coba longgarkan kategori atau pencarian.</div>`;
      return;
    }

    grid.innerHTML = shown
      .map(({ food: f, score, steps }) => {
        const formula = steps.map((s) => `${s.pg} (${s.rb}×${s.db})`).join(" + ");
        const micros = [];
        if (f.fe !== null) micros.push(`Fe: <b>${f.fe} mg</b>`);
        if (f.vitc !== null) micros.push(`Vit C: <b>${f.vitc} mg</b>`);
        if (f.ca !== null) micros.push(`Ca: <b>${f.ca} mg</b>`);
        if (f.na !== null) micros.push(`Na: <b>${f.na} mg</b>`);
        if (f.serat !== null) micros.push(`Serat: <b>${f.serat} g</b>`);
        if (f.tkpi) micros.push(`TKPI: <code>${esc(f.tkpi)}</code>`);

        const noImg = new URLSearchParams(window.location.search).get("noimg") === "1";
        const catColor = {
          "Ikan & Seafood": "#0284c7",
          "Lauk Nabati": "#059669",
          "Sayuran": "#16a34a",
          "Buah-buahan": "#ea580c",
          "Unggas": "#d97706",
          "Daging Merah & Olahan": "#dc2626",
          "Olahan Susu": "#7c3aed",
          "Makanan Pokok & Olahan Tepung": "#b45309",
        }[f.kat] || "#047857";
        const initials = f.name.split(/\s+/).slice(0, 2).map((w) => w[0] || "").join("").toUpperCase();
        const badgeThumb = `<div class="food-thumb" style="background:${catColor}18;border-color:${catColor}44;color:${catColor};font-size:1.15rem;font-weight:800;flex-direction:column;line-height:1.1;"><span>${esc(initials)}</span><span style="font-size:0.58rem;font-weight:600;margin-top:2px;opacity:.85;">${esc(f.kat.split(" ")[0])}</span></div>`;
        const imgHtml = f.img && !noImg
          ? `<img class="food-thumb" src="${esc(f.img)}" alt="${esc(f.name)}" loading="lazy" onerror="this.outerHTML='${badgeThumb.replace(/'/g, "&#39;").replace(/"/g, "&quot;")}'" />`
          : badgeThumb;

        return `
          <article class="food-card">
            <div class="food-card-top">
              ${imgHtml}
              <div style="flex:1;min-width:0;">
                <h3 class="food-title">${esc(f.name)}</h3>
                <div class="food-meta">
                  <span class="badge badge-amber">${esc(f.kat)}</span>
                  <span class="badge ${f.halal === "Halal" ? "badge-green" : "badge-red"}">${esc(f.halal)}</span>
                  <span class="badge badge-blue">Skor ${score}</span>
                  ${f.bebas_laktosa ? `<span class="badge badge-purple">Bebas Laktosa (Exception)</span>` : ""}
                </div>
              </div>
            </div>

            <div class="macro-strip">
              <div class="macro-box"><strong>${f.kal}</strong><span>kkal</span></div>
              <div class="macro-box"><strong>${f.prot}g</strong><span>Protein</span></div>
              <div class="macro-box"><strong>${f.lemak}g</strong><span>Lemak</span></div>
              <div class="macro-box"><strong>${f.karbo}g</strong><span>Karbo</span></div>
            </div>

            ${micros.length ? `<div class="micro-strip">${micros.join(" • ")}</div>` : ""}

            <div class="explain-box">
              <strong>Jalur Penalaran (Explainability):</strong>
              ${esc(formula)} = <strong>${score}</strong>
              ${f.rekom.length ? `<div style="margin-top:0.2rem;color:#047857;">Rekomendasi: ${esc(f.alasan[f.rekom[0]] || "")}</div>` : ""}
            </div>

            <div class="food-card-actions">
              <span style="font-size:0.75rem;color:var(--muted);">ID #${f.id} • Kluster #${f.comm}</span>
              <div style="display:flex;gap:0.35rem;">
                <button class="btn btn-outline btn-sm" data-open-detail="${f.id}">Detail${f.resep ? " &amp; Resep" : ""}</button>
                <button class="btn btn-primary btn-sm" data-open-graph="${f.id}">Graf</button>
              </div>
            </div>
          </article>
        `;
      })
      .join("");

    grid.querySelectorAll("[data-open-graph]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const fid = parseInt(btn.dataset.openGraph, 10);
        const f = FOOD_BY_ID.get(fid);
        if (f) {
          document.getElementById("graphFoodInput").value = f.name;
          renderGraphForFood(f);
          switchTab("graph");
        }
      });
    });

    grid.querySelectorAll("[data-open-detail]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const fid = parseInt(btn.dataset.openDetail, 10);
        openDetailModal(FOOD_BY_ID.get(fid));
      });
    });
  }

  function openDetailModal(f) {
    if (!f) return;
    document.getElementById("modalTitle").textContent = `${f.name} (ID #${f.id})`;
    const bahanHtml = f.bahan.length
      ? f.bahan.map((b) => `<span class="badge badge-green" style="margin:0.15rem;">${esc(b)}</span>`).join("")
      : "<span style='color:var(--muted);'>Tidak ada ekstraksi bahan resep.</span>";
    const melarangHtml = f.melarang.length
      ? f.melarang.map((c) => `<li><strong>${esc(c)}</strong>: ${esc(f.alasan[c] || "Dilarang")}</li>`).join("")
      : "<li>Tidak ada larangan kondisi tingkat item.</li>";

    document.getElementById("modalBody").innerHTML = `
      <div style="display:flex;gap:0.5rem;flex-wrap:wrap;margin-bottom:0.8rem;">
        <span class="badge badge-amber">${esc(f.kat)}</span>
        <span class="badge ${f.halal === "Halal" ? "badge-green" : "badge-red"}">${esc(f.halal)}</span>
        <span class="badge badge-slate">${esc(f.layak)}</span>
        <span class="badge badge-blue">Kluster Louvain #${f.comm}</span>
        ${f.tkpi ? `<span class="badge badge-purple">TKPI ${esc(f.tkpi)}</span>` : ""}
      </div>
      <p style="font-size:0.86rem;"><strong>Nutrisi per 100 g:</strong> Energi ${f.kal} kkal • Protein ${f.prot} g • Lemak ${f.lemak} g • Karbohidrat ${f.karbo} g
        ${f.serat !== null ? ` • Serat ${f.serat} g` : ""}
        ${f.fe !== null ? ` • Fe ${f.fe} mg` : ""}
        ${f.vitc !== null ? ` • Vit C ${f.vitc} mg` : ""}
        ${f.ca !== null ? ` • Ca ${f.ca} mg` : ""}
        ${f.na !== null ? ` • Na ${f.na} mg` : ""}
      </p>
      <h3 style="font-size:0.9rem;margin:0.7rem 0 0.3rem;">Simpul :Bahan Terkait</h3>
      <div>${bahanHtml}</div>
      <h3 style="font-size:0.9rem;margin:0.8rem 0 0.3rem;">Kontraindikasi Medis (:KondisiKhusus)</h3>
      <ul style="margin:0;padding-left:1.2rem;font-size:0.85rem;">${melarangHtml}</ul>
      ${f.resep ? `
        <h3 style="font-size:0.9rem;margin:0.8rem 0 0.3rem;">Informasi Resep (${esc(f.resep_sumber || "Terverifikasi")})</h3>
        <p style="font-size:0.85rem;margin:0 0 0.3rem;"><strong>${esc(f.resep)}</strong> ${f.resep_url ? `— <a href="${esc(f.resep_url)}" target="_blank" rel="noopener">Sumber Resep</a>` : ""}</p>
        ${f.resep_bahan ? `<p style="font-size:0.8rem;color:var(--muted);background:#f8fafc;padding:0.6rem;border-radius:8px;">${esc(f.resep_bahan)}</p>` : ""}
      ` : ""}
      ${f.anomali ? `<div class="alert-banner" style="margin-top:0.8rem;margin-bottom:0;"><strong>Catatan Audit Data:</strong> ${esc(f.anomali)}</div>` : ""}
    `;
    document.getElementById("recipeModal").classList.add("open");
  }

  // ============================================================================
  // TAB 2: Interactive SVG Semantic Network Graph (Anti-Bug `false`!)
  // ============================================================================
  function initGraphExplorer() {
    const dl = document.getElementById("foodDatalist");
    dl.innerHTML = FOODS.map((f) => `<option value="${esc(f.name)}"></option>`).join("");

    const presets = [
      { label: "Keju (Pewarisan + Na 1410 mg)", name: "Keju" },
      { label: "Es Krim Coconut milk (Exception)", name: "Es Krim (Coconut milk)" },
      { label: "Ayam Kentucky dada (Multi-Hop Susu)", name: "Ayam goreng kentucky dada" },
      { label: "Ares sayur (Fix Na 1413 mg)", name: "Ares sayur" },
      { label: "Oncom Kedele (Sinergi Fe)", name: "Oncom Kedele" },
      { label: "Teh hijau (Inhibitor Tanin)", name: "Teh hijau daun kering" },
      { label: "Ikan Gabus segar (Top Weight Loss)", name: "Ikan Gabus segar" },
    ];
    const presetWrap = document.getElementById("graphPresets");
    presets.forEach((p) => {
      const b = document.createElement("button");
      b.className = "preset-chip";
      b.textContent = p.label;
      b.addEventListener("click", () => {
        document.getElementById("graphFoodInput").value = p.name;
        const f = FOOD_BY_NAME.get(p.name.toLowerCase());
        if (f) renderGraphForFood(f);
      });
      presetWrap.appendChild(b);
    });

    document.getElementById("btnRenderGraph").addEventListener("click", () => {
      const val = document.getElementById("graphFoodInput").value.trim().toLowerCase();
      const f = FOOD_BY_NAME.get(val) || FOODS.find((x) => x.name.toLowerCase().includes(val));
      if (f) renderGraphForFood(f);
    });

    const defaultFood = FOOD_BY_NAME.get("keju") || FOODS[0];
    document.getElementById("graphFoodInput").value = defaultFood.name;
    renderGraphForFood(defaultFood);
  }

  function wrapLabelWords(text, maxChars = 12, maxLines = 3) {
    const words = String(text || "").split(/\s+/).filter(Boolean);
    const lines = [];
    let cur = "";
    for (const w of words) {
      const cand = cur ? `${cur} ${w}` : w;
      if (cand.length <= maxChars) {
        cur = cand;
      } else {
        if (cur) lines.push(cur);
        cur = w.length > maxChars ? w.slice(0, maxChars - 1) + "…" : w;
        if (lines.length === maxLines - 1) break;
      }
    }
    if (cur && lines.length < maxLines) lines.push(cur);
    return lines.length ? lines : [String(text).slice(0, maxChars)];
  }

  function renderGraphForFood(food) {
    const svg = document.getElementById("graphSvg");
    const cx = 375, cy = 270;
    const nodes = [];
    const edges = [];

    const centerNode = {
      id: `M:${food.id}`,
      label: "Makanan",
      name: food.name,
      x: cx,
      y: cy,
      r: 42,
      props: {
        id: food.id,
        name: food.name,
        nama: food.name,
        kategori: food.kat,
        status_halal: food.halal,
        kelayakan_menu: food.layak,
        kalori: food.kal,
        protein: food.prot,
        lemak: food.lemak,
        karbohidrat: food.karbo,
        natrium_mg: food.na,
        kalsium_mg: food.ca,
        zat_besi_mg: food.fe,
        vitamin_c_mg: food.vitc,
        bebas_laktosa: food.bebas_laktosa,
        community_id: food.comm,
        pagerank: food.pr,
        anomali_catatan: food.anomali,
      },
    };
    nodes.push(centerNode);

    const ring1 = [];
    // Kategori
    ring1.push({
      id: `K:${food.kat}`,
      label: "KategoriPangan",
      name: food.kat,
      rel: "IS_A",
      dir: "out",
      color: "#F59E0B",
      props: { name: food.kat, nama: food.kat, deskripsi: RULES.kategori_desc[food.kat] },
    });
    // ProfilGizi
    food.profil.forEach(([pg, w]) => {
      ring1.push({
        id: `PG:${pg}`,
        label: "ProfilGizi",
        name: pg,
        rel: `MEMILIKI_PROFIL (${w})`,
        dir: "out",
        color: "#06B6D4",
        props: { name: pg, nama: pg, bobot_keanggotaan: w },
      });
    });
    // Bahan (up to 5 to keep graph clean)
    food.bahan.slice(0, 5).forEach((b) => {
      ring1.push({
        id: `B:${b}`,
        label: "Bahan",
        name: b,
        rel: "MENGANDUNG",
        dir: "out",
        color: "#10B981",
        props: { name: b, nama: b, ...(RULES.bahan_meta[b] || {}) },
      });
    });
    // ZatGizi
    Object.entries(food.zat).forEach(([z, val]) => {
      ring1.push({
        id: `Z:${z}`,
        label: "ZatGizi",
        name: z,
        rel: `MENGANDUNG (${val})`,
        dir: "out",
        color: "#8B5CF6",
        props: { name: z, nama: z, nilai: val },
      });
    });
    // Kondisi MELARANG
    food.melarang.forEach((c) => {
      ring1.push({
        id: `C:${c}`,
        label: "KondisiKhusus",
        name: c,
        rel: "MELARANG",
        dir: "in",
        color: "#EF4444",
        props: { name: c, nama: c, alasan: food.alasan[c] },
      });
    });
    // Kondisi MEREKOMENDASIKAN
    food.rekom.forEach((c) => {
      ring1.push({
        id: `CR:${c}`,
        label: "KondisiKhusus",
        name: c,
        rel: "MEREKOMENDASIKAN",
        dir: "in",
        color: "#10B981",
        props: { name: c, nama: c, alasan: food.alasan[c] },
      });
    });

    const total1 = ring1.length;
    const rx = 225, ry = 185;
    ring1.forEach((item, idx) => {
      const angle = (2 * Math.PI * idx) / Math.max(total1, 1) - Math.PI / 2;
      const nx = cx + rx * Math.cos(angle);
      const ny = cy + ry * Math.sin(angle);
      const nodeObj = { id: item.id, label: item.label, name: item.name, x: nx, y: ny, r: 34, props: item.props };
      nodes.push(nodeObj);
      edges.push({
        from: item.dir === "out" ? centerNode : nodeObj,
        to: item.dir === "out" ? nodeObj : centerNode,
        label: item.rel,
        color: item.color,
      });
    });

    // Add 2nd-hop TujuanGizi on far right if profiles exist
    const tujuanSet = new Set();
    food.profil.forEach(([pg]) => (RULES.profil_tujuan[pg] || []).forEach(([t]) => tujuanSet.add(t)));
    const tujuanArr = Array.from(tujuanSet);
    tujuanArr.forEach((t, i) => {
      const tx = 790;
      const ty = 115 + i * (310 / Math.max(tujuanArr.length - 1, 1));
      const tNode = {
        id: `T:${t}`,
        label: "TujuanGizi",
        name: t,
        x: tx,
        y: tujuanArr.length === 1 ? 270 : ty,
        r: 36,
        props: { name: t, nama: t, deskripsi: (RULES.tujuan.find((x) => x.name === t) || {}).desc },
      };
      nodes.push(tNode);
      food.profil.forEach(([pg]) => {
        const match = (RULES.profil_tujuan[pg] || []).find(([tn]) => tn === t);
        if (match) {
          const pgNode = nodes.find((n) => n.id === `PG:${pg}`);
          if (pgNode) edges.push({ from: pgNode, to: tNode, label: `MENDUKUNG (${match[1]})`, color: "#3B82F6" });
        }
      });
    });

    const nodeMap = new Map(nodes.map((n) => [n.id, n]));
    const defs = `
      <defs>
        <marker id="arrow" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="#94a3b8" />
        </marker>
      </defs>
    `;

    const edgesSvg = edges
      .map((e) => {
        const dx = e.to.x - e.from.x;
        const dy = e.to.y - e.from.y;
        const dist = Math.hypot(dx, dy) || 1;
        const x1 = e.from.x + (dx / dist) * (e.from.r + 2);
        const y1 = e.from.y + (dy / dist) * (e.from.r + 2);
        const x2 = e.to.x - (dx / dist) * (e.to.r + 6);
        const y2 = e.to.y - (dy / dist) * (e.to.r + 6);
        const mx = (x1 + x2) / 2;
        const my = (y1 + y2) / 2;
        return `
          <g>
            <line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${e.color}" stroke-width="1.8" stroke-opacity="0.75" marker-end="url(#arrow)" />
            <text x="${mx}" y="${my - 4}" fill="#cbd5e1" font-size="8.5" text-anchor="middle" font-family="Inter,sans-serif">${esc(e.label)}</text>
          </g>
        `;
      })
      .join("");

    const nodesSvg = nodes
      .map((n) => {
        const fill = NODE_COLORS[n.label] || "#64748B";
        const lines = wrapLabelWords(n.name, n.r >= 40 ? 13 : 11, 3);
        const lineH = 11.5;
        const startY = n.y - ((lines.length - 1) * lineH) / 2 + 3.5;
        return `
          <g class="g-node" data-nid="${esc(n.id)}" style="cursor:pointer;">
            <circle cx="${n.x}" cy="${n.y}" r="${n.r}" fill="${fill}" stroke="#ffffff" stroke-width="2" stroke-opacity="0.88" />
            <text x="${n.x}" y="${startY}" fill="#ffffff" font-size="${n.r >= 40 ? 10.5 : 9}" font-weight="700" text-anchor="middle" font-family="Inter,sans-serif">
              ${lines.map((ln, idx) => `<tspan x="${n.x}" dy="${idx === 0 ? 0 : lineH}">${esc(ln)}</tspan>`).join("")}
            </text>
            <title>${esc(n.label)}: ${esc(n.name)}</title>
          </g>
        `;
      })
      .join("");

    svg.innerHTML = defs + edgesSvg + nodesSvg;

    svg.querySelectorAll(".g-node").forEach((el) => {
      el.addEventListener("click", () => {
        const n = nodeMap.get(el.dataset.nid);
        if (n) renderNodeInspector(n);
      });
    });

    renderNodeInspector(centerNode);
  }

  function renderNodeInspector(node) {
    const color = NODE_COLORS[node.label] || "#64748B";
    const rows = Object.entries(node.props)
      .filter(([, v]) => v !== null && v !== undefined && v !== "")
      .map(([k, v]) => `<tr><td style="font-weight:600;color:var(--muted);">${esc(k)}</td><td><code>${esc(v)}</code></td></tr>`)
      .join("");
    document.getElementById("inspectorContent").innerHTML = `
      <div style="margin-bottom:0.7rem;">
        <span class="badge" style="background:${color};color:#fff;">:${esc(node.label)}</span>
        <h4 style="margin:0.4rem 0 0;font-size:1rem;">${esc(node.name)}</h4>
      </div>
      <div class="table-wrap"><table><tbody>${rows}</tbody></table></div>
    `;
  }

  // ============================================================================
  // TAB 3: CQ2, CQ3, CQ4, CQ6
  // ============================================================================
  function initReasoningTab() {
    // CQ2
    const bahanLaktosa = new Set(RULES.bahan_melarang["Intoleransi Laktosa"] || []);
    const katLaktosa = new Set(RULES.kategori_melarang["Intoleransi Laktosa"] || []);
    const cq2All = [];
    for (const f of FOODS) {
      const cK = katLaktosa.has(f.kat);
      const det = f.bahan.filter((b) => bahanLaktosa.has(b));
      if (cK || det.length > 0 || f.bebas_laktosa) {
        let decision = "AMAN";
        if (f.bebas_laktosa) decision = "LOLOS (Exception Handling)";
        else if (cK) decision = "DIBLOKIR (Pewarisan Kategori IS_A)";
        else if (det.length > 0) decision = "DIBLOKIR (Multi-Hop Resep Bahan)";
        cq2All.push({ food: f, det, decision });
      }
    }
    const orderRank = {
      "LOLOS (Exception Handling)": 0,
      "DIBLOKIR (Multi-Hop Resep Bahan)": 1,
      "DIBLOKIR (Pewarisan Kategori IS_A)": 2,
    };
    cq2All.sort((a, b) => (orderRank[a.decision] ?? 9) - (orderRank[b.decision] ?? 9) || a.food.name.localeCompare(b.food.name));

    const filterDefs = [
      { key: "ALL", label: `Semua (${cq2All.length})` },
      { key: "DIBLOKIR (Pewarisan Kategori IS_A)", label: `Pewarisan Kategori IS_A (${cq2All.filter((x) => x.decision.includes("Kategori")).length})` },
      { key: "DIBLOKIR (Multi-Hop Resep Bahan)", label: `Multi-Hop Bahan Resep (${cq2All.filter((x) => x.decision.includes("Bahan")).length})` },
      { key: "LOLOS (Exception Handling)", label: `Lolos Exception bebas_laktosa (${cq2All.filter((x) => x.decision.includes("LOLOS")).length})` },
    ];
    const filterWrap = document.getElementById("cq2Filters");
    let activeCq2 = "ALL";
    function drawCq2() {
      const list = activeCq2 === "ALL" ? cq2All : cq2All.filter((x) => x.decision === activeCq2);
      document.getElementById("cq2TableBody").innerHTML = list
        .map(({ food: f, det, decision }) => {
          const badgeCls = decision.startsWith("LOLOS") ? "badge-green" : decision.includes("Bahan") ? "badge-amber" : "badge-red";
          return `
            <tr>
              <td>#${f.id}</td>
              <td><strong>${esc(f.name)}</strong></td>
              <td>${esc(f.kat)}</td>
              <td>${det.length ? esc(det.join(", ")) : "-"}</td>
              <td><code>${f.bebas_laktosa ? "true" : "false"}</code></td>
              <td><span class="badge ${badgeCls}">${esc(decision)}</span></td>
            </tr>
          `;
        })
        .join("");
    }
    filterDefs.forEach((fd) => {
      const b = document.createElement("button");
      b.className = "btn btn-sm " + (fd.key === "ALL" ? "btn-primary" : "btn-outline");
      b.textContent = fd.label;
      b.addEventListener("click", () => {
        activeCq2 = fd.key;
        filterWrap.querySelectorAll("button").forEach((x) => {
          x.className = "btn btn-sm " + (x === b ? "btn-primary" : "btn-outline");
        });
        drawCq2();
      });
      filterWrap.appendChild(b);
    });
    drawCq2();

    // CQ3 Sinergi Fe + Vit C
    const vcFoods = FOODS.filter((f) => f.zat["Vitamin C"] && f.layak === "Lazim").sort((a, b) => (b.vitc || 0) - (a.vitc || 0));
    const topVc = vcFoods[0];
    const feFoods = FOODS.filter(
      (f) => f.zat["Zat Besi"] && f.layak === "Lazim" && isBlocked(f, ["Hipertensi"]).length === 0 && f.id !== topVc.id
    )
      .sort((a, b) => (b.fe || 0) - (a.fe || 0))
      .slice(0, 8);
    document.getElementById("cq3SinergiBody").innerHTML = feFoods
      .map(
        (f) => `
        <tr>
          <td><strong>${esc(f.name)}</strong><br><small style="color:var(--muted)">${esc(f.kat)}</small></td>
          <td><strong>${f.fe}</strong></td>
          <td>${esc(topVc.name)}</td>
          <td><span class="badge badge-green">${topVc.vitc} mg</span></td>
        </tr>
      `
      )
      .join("");

    // CQ3b Inhibitor Tanin/Kafein
    const inhFoods = FOODS.filter((f) => f.zat["Tanin / Kafein"]).sort((a, b) => a.name.localeCompare(b.name));
    document.getElementById("cq3InhibitorList").innerHTML = inhFoods
      .map((f) => `<span class="badge badge-red">${esc(f.name)}</span>`)
      .join("");

    // CQ6 Inhibitor Kalsium >= 400 mg
    const caFoods = FOODS.filter((f) => (f.zat["Kalsium"] || 0) >= 400 && f.layak === "Lazim")
      .sort((a, b) => (b.ca || 0) - (a.ca || 0))
      .slice(0, 8);
    document.getElementById("cq6CaBody").innerHTML = caFoods
      .map(
        (f) => `
        <tr>
          <td><strong>${esc(f.name)}</strong></td>
          <td>${esc(f.kat)}</td>
          <td><span class="badge badge-purple">${f.ca} mg</span></td>
        </tr>
      `
      )
      .join("");

    // CQ4 Substitusi Hibrida
    document.getElementById("btnRunSub").addEventListener("click", runCq4);
    runCq4();
  }

  function runCq4() {
    const val = document.getElementById("subTargetInput").value.trim().toLowerCase();
    const target = FOOD_BY_NAME.get(val) || FOODS.find((f) => f.name.toLowerCase().includes(val));
    const conds = document.getElementById("subCondSelect").value.split(",").map((s) => s.trim()).filter(Boolean);
    const banner = document.getElementById("cq4Banner");
    const tbody = document.getElementById("cq4TableBody");

    if (!target) {
      banner.style.display = "block";
      banner.textContent = "Makanan target tidak ditemukan. Pilih dari daftar autocomplete.";
      tbody.innerHTML = "";
      return;
    }

    const tPgs = new Set(target.profil.map(([pg]) => pg));
    const tZats = new Set(Object.keys(target.zat).filter((z) => z !== "Laktosa" && z !== "Natrium"));
    const excludedCats = new Set(["Camilan, Kue & Gorengan", "Bumbu, Lemak & Pelengkap"]);
    if (target.kat !== "Minuman") excludedCats.add("Minuman");

    const cands = [];
    for (const alt of FOODS) {
      if (alt.id === target.id) continue;
      if (alt.layak !== "Lazim") continue;
      if (excludedCats.has(alt.kat)) continue;
      if (isBlocked(alt, conds).length > 0) continue;

      const aPgs = new Set(alt.profil.map(([pg]) => pg));
      const aZats = new Set(Object.keys(alt.zat));
      if (tPgs.has("Tinggi Protein") && !aPgs.has("Tinggi Protein")) continue;

      const sharedPg = [...tPgs].filter((x) => aPgs.has(x));
      const sharedZat = [...tZats].filter((x) => aZats.has(x));
      const union = new Set([...tPgs, ...tZats, ...aPgs, ...aZats]).size;
      const jaccard = union ? Math.round(((sharedPg.length + sharedZat.length) / union) * 1000) / 1000 : 0;
      const sameCluster = alt.comm === target.comm;

      if (sameCluster || jaccard > 0) {
        cands.push({
          alt,
          sameCluster,
          shared: [...sharedPg, ...sharedZat],
          jaccard,
        });
      }
    }

    cands.sort((a, b) => {
      if (a.sameCluster !== b.sameCluster) return a.sameCluster ? -1 : 1;
      if (b.jaccard !== a.jaccard) return b.jaccard - a.jaccard;
      if (b.alt.prot !== a.alt.prot) return b.alt.prot - a.alt.prot;
      return a.alt.lemak - b.alt.lemak;
    });

    const top = cands.slice(0, 10);
    const hasIntra = top.some((x) => x.sameCluster);
    banner.style.display = "block";
    banner.innerHTML = `
      Target diblokir: <strong>${esc(target.name)}</strong> (${esc(target.kat)}, Kluster Louvain #${target.comm}, Protein ${target.prot}g, Kalori ${target.kal} kkal).
      ${hasIntra
        ? `Ditemukan alternatif aman pada <strong>kluster Louvain yang sama (#${target.comm})</strong>.`
        : `Seluruh anggota kluster #${target.comm} terblokir oleh kontraindikasi <strong>${esc(conds.join(" + "))}</strong> &rarr; sistem mengaktifkan fallback <strong>Lintas-Kluster berbasis Kemiripan Profil &amp; Zat Gizi (Jaccard)</strong>.`}
    `;

    tbody.innerHTML = top
      .map(
        ({ alt, sameCluster, shared, jaccard }) => `
        <tr>
          <td>#${alt.id}</td>
          <td><strong>${esc(alt.name)}</strong></td>
          <td>${esc(alt.kat)}</td>
          <td><span class="badge ${sameCluster ? "badge-green" : "badge-blue"}">${sameCluster ? `Intra-Kluster #${alt.comm}` : `Lintas-Kluster (#${alt.comm})`}</span></td>
          <td>${alt.prot}g P / ${alt.lemak}g L / ${alt.kal} kkal</td>
          <td>${alt.ca !== null ? `${alt.ca} mg` : "-"}</td>
          <td><strong>${jaccard}</strong> <small style="color:var(--muted);">(${esc(shared.join(", "))})</small></td>
        </tr>
      `
      )
      .join("");
  }

  // ============================================================================
  // TAB 4: Evaluasi Topologi & PageRank (CQ5)
  // ============================================================================
  function initEvalTab() {
    const t = META.topology;
    const kpis = [
      { label: "Total Simpul", val: t.Total_Nodes.toLocaleString("id-ID"), sub: "7 label ontologi" },
      { label: "Total Relasi", val: t.Total_Edges.toLocaleString("id-ID"), sub: "8 kosakata busur" },
      { label: "Relationship Richness", val: t.Relationship_Richness, sub: `${(t.Relationship_Richness * 100).toFixed(2)}% non-taksonomi` },
      { label: "Inheritance Richness", val: t.Inheritance_Richness, sub: "rata-rata turunan/konsep" },
      { label: "Graph Density", val: t.Graph_Density, sub: `Avg Total Degree ${t.Average_Total_Degree}` },
      { label: "Modularitas Louvain", val: META.louvain_modularity, sub: `${META.louvain_community_count} kluster komunitas` },
    ];
    document.getElementById("evalKpis").innerHTML = kpis
      .map((k) => `<div class="kpi-card"><span>${k.label}</span><strong>${k.val}</strong><small>${k.sub}</small></div>`)
      .join("");

    const maxPr = Math.max(...META.pagerank_profil.map((x) => x.Skor_PageRank));
    document.getElementById("pagerankBars").innerHTML = META.pagerank_profil
      .map((p) => {
        const pct = Math.round((p.Skor_PageRank / maxPr) * 100);
        return `
          <div class="bar-row">
            <div><strong>${esc(p.Simpul_ProfilGizi)}</strong><br><small style="color:var(--muted)">${p.Jumlah_Makanan_Terhubung} makanan • ${p.Jumlah_Tujuan_Didukung} tujuan</small></div>
            <div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div>
            <div style="text-align:right;font-family:monospace;font-weight:700;">${p.Skor_PageRank.toFixed(6)}</div>
          </div>
        `;
      })
      .join("");

    document.getElementById("nodeDistBody").innerHTML = META.node_counts
      .map((r) => `<tr><td><code>:${esc(r.Label)}</code></td><td style="text-align:right;font-weight:700;">${r.Jumlah.toLocaleString("id-ID")}</td></tr>`)
      .join("");
    document.getElementById("relDistBody").innerHTML = META.rel_counts
      .map((r) => `<tr><td><code>[:${esc(r.Relasi)}]</code></td><td style="text-align:right;font-weight:700;">${r.Jumlah.toLocaleString("id-ID")}</td></tr>`)
      .join("");
  }

  // Modal close handlers
  document.getElementById("btnCloseModal").addEventListener("click", () => {
    document.getElementById("recipeModal").classList.remove("open");
  });
  document.getElementById("recipeModal").addEventListener("click", (e) => {
    if (e.target.id === "recipeModal") e.target.classList.remove("open");
  });

  // Boot
  initHeader();
  initTabs();
  initConsultControls();
  initGraphExplorer();
  initReasoningTab();
  initEvalTab();

  // Support URL query parameters for shareable deep-links & automated screenshots
  (function applyUrlParams() {
    const params = new URLSearchParams(window.location.search);
    const tab = params.get("tab");
    const tujuan = params.get("tujuan");
    const conds = params.get("cond");
    const food = params.get("food");
    const sub = params.get("sub");
    const scrollTo = params.get("scroll");

    if (tujuan) {
      const sel = document.getElementById("selectTujuan");
      if ([...sel.options].some((o) => o.value === tujuan)) {
        sel.value = tujuan;
      }
    }
    if (conds) {
      const wanted = new Set(conds.split(",").map((s) => s.trim()));
      document.querySelectorAll("#kondisiChecks input").forEach((cb) => {
        cb.checked = wanted.has(cb.value);
        cb.closest(".check-item")?.classList.toggle("checked", cb.checked);
      });
    }
    if (tujuan || conds) renderConsult();

    if (food) {
      const f = FOOD_BY_NAME.get(food.toLowerCase()) || FOODS.find((x) => x.name.toLowerCase().includes(food.toLowerCase()));
      if (f) {
        document.getElementById("graphFoodInput").value = f.name;
        renderGraphForFood(f);
      }
    }
    if (sub) {
      document.getElementById("subTargetInput").value = sub;
      runCq4();
    }
    if (tab && ["consult", "graph", "reasoning", "eval"].includes(tab)) {
      switchTab(tab);
    }
    if (scrollTo === "cq4") {
      setTimeout(() => {
        document.getElementById("subTargetInput")?.scrollIntoView({ behavior: "instant", block: "start" });
      }, 150);
    }
  })();
})();
