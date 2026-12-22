// ============================================================================
// 01_schema_constraints.cypher
// Skema & Constraint Integritas Basis Pengetahuan Gizi Pangan Indonesia (v2.0)
// Kompatibel dengan Neo4j 5.x / 2026.x (Cypher 25)
// ============================================================================

CREATE CONSTRAINT makanan_id_unique IF NOT EXISTS
FOR (m:Makanan) REQUIRE m.id IS UNIQUE;

CREATE CONSTRAINT kategori_nama_unique IF NOT EXISTS
FOR (k:KategoriPangan) REQUIRE k.nama IS UNIQUE;

CREATE CONSTRAINT bahan_nama_unique IF NOT EXISTS
FOR (b:Bahan) REQUIRE b.nama IS UNIQUE;

CREATE CONSTRAINT profil_nama_unique IF NOT EXISTS
FOR (pg:ProfilGizi) REQUIRE pg.nama IS UNIQUE;

CREATE CONSTRAINT tujuan_nama_unique IF NOT EXISTS
FOR (t:TujuanGizi) REQUIRE t.nama IS UNIQUE;

CREATE CONSTRAINT zatgizi_nama_unique IF NOT EXISTS
FOR (z:ZatGizi) REQUIRE z.nama IS UNIQUE;

CREATE CONSTRAINT kondisi_nama_unique IF NOT EXISTS
FOR (c:KondisiKhusus) REQUIRE c.nama IS UNIQUE;

// Index pencarian & penyaringan mesin inferensi
CREATE INDEX makanan_nama_idx IF NOT EXISTS
FOR (m:Makanan) ON (m.nama);

CREATE INDEX makanan_name_idx IF NOT EXISTS
FOR (m:Makanan) ON (m.name);

CREATE INDEX makanan_bebas_laktosa_idx IF NOT EXISTS
FOR (m:Makanan) ON (m.bebas_laktosa);

CREATE INDEX makanan_kelayakan_idx IF NOT EXISTS
FOR (m:Makanan) ON (m.kelayakan_menu);

CREATE INDEX makanan_halal_idx IF NOT EXISTS
FOR (m:Makanan) ON (m.status_halal);
