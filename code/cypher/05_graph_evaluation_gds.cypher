// ============================================================================
// 05_graph_evaluation_gds.cypher (v2.0)
// Metrik Topologi Knowledge Graph (DIKW / Ontology Richness) & Proyeksi GDS
// ============================================================================

// 1. Metrik Evaluasi Struktural Graf (Nodes, Edges, Density, Inheritance/Relationship Richness)
MATCH (n)
WITH toFloat(count(n)) AS N
MATCH (c) WHERE c:KategoriPangan OR c:ProfilGizi OR c:TujuanGizi OR c:ZatGizi OR c:KondisiKhusus OR c:Bahan
WITH N, toFloat(count(c)) AS Total_Concepts
MATCH ()-[r]->()
WITH N, Total_Concepts, toFloat(count(r)) AS E
MATCH ()-[r_isa:IS_A]->()
WITH N, Total_Concepts, E, toFloat(count(r_isa)) AS E_ISA
RETURN toInteger(N) AS Total_Nodes,
       toInteger(E) AS Total_Edges,
       toInteger(E_ISA) AS Total_IS_A_Edges,
       round(E / N, 2) AS Average_Out_Degree,
       round((2.0 * E) / N, 2) AS Average_Total_Degree,
       round(E / (N * (N - 1.0)), 6) AS Graph_Density,
       round(E_ISA / Total_Concepts, 2) AS Inheritance_Richness,
       round((E - E_ISA) / E, 4) AS Relationship_Richness;

// 2. Proyeksi & Eksekusi Neo4j GDS (jika plugin GDS terpasang di plugins/)
// Catatan: code/python/load_and_verify_neo4j.py otomatis mengecek keberadaan gds.version();
// jika GDS tersedia akan memakai prosedur di bawah, jika tidak akan menghitung
// PageRank & Louvain Community Detection secara eksak dan menulis properti
// pagerank & community_id ke node Neo4j.
CALL gds.graph.project(
  'gizi-semantic-net',
  ['Makanan', 'KategoriPangan', 'Bahan', 'ProfilGizi', 'TujuanGizi', 'ZatGizi', 'KondisiKhusus'],
  {
    IS_A: {orientation: 'UNDIRECTED'},
    MEMILIKI_PROFIL: {orientation: 'UNDIRECTED'},
    MENDUKUNG: {orientation: 'UNDIRECTED'},
    MENGANDUNG: {orientation: 'UNDIRECTED'},
    MENINGKATKAN_PENYERAPAN: {orientation: 'UNDIRECTED'}
  }
);

CALL gds.pageRank.write('gizi-semantic-net', {
  maxIterations: 50,
  dampingFactor: 0.85,
  writeProperty: 'pagerank'
});

CALL gds.louvain.write('gizi-semantic-net', {
  writeProperty: 'community_id'
});

// 3. Kueri Visualisasi Subgraf Cantik untuk Screenshot Laporan (Gambar 5.1)
// Menampilkan contoh pewarisan, bahan resep, profil gizi, dan interaksi zat gizi
// dengan caption nama asli yang terbaca jelas di setiap gelembung node!
MATCH p = (c:KondisiKhusus)-[r:MELARANG]->(target)
WHERE c.nama IN ['Intoleransi Laktosa', 'Hipertensi']
RETURN p
LIMIT 30;
