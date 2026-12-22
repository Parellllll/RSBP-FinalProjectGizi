// ============================================================================
// 00_reset_database.cypher (OPSIONAL)
// Jalankan skrip ini jika ingin membersihkan seluruh simpul/relasi lama
// sebelum melakukan import ulang yang bersih ke Neo4j.
// Catatan: Untuk menghapus sisa daftar "Property keys" bekas dataset lain
// pada sidebar Neo4j Browser (seperti calories/diet/domain/habitat),
// buat database baru atau reset direktori data/databases/neo4j.
// ============================================================================

MATCH (n)
DETACH DELETE n;
