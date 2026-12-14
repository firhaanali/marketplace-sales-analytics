# Marketplace Sales Analytics MCP Server

Laporan backend Marketplace Sales Analytics sebagai alat MCP **baca saja**, supaya Claude Code (atau klien MCP lain) bisa membaca laba, pesanan, stok, dan HPP tanpa curl lewat Bash.

Tidak ada alat yang menulis ke toko. Akun yang dipakai (`claude-llm`) berizin **Baca** di semua kelompok (Manajemen Akun → Hak Akses, 13 Des 2026), jadi setiap POST ditolak 403. Ubah harga, promo, stok, dan sinkron manual dilakukan dari aplikasi web, tempat pratinjau, konfirmasi, dan audit terlihat oleh pemilik. Endpoint khusus superadmin (Audit Trail, affiliate TikTok) juga tidak disertakan.

## Setup

```bash
cd mcp-server
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Kredensial ditulis di `mcp-server/.env` (di-gitignore, jangan di-commit, jangan ditempel ke chat):

```
MSA_USER=claude-llm
MSA_PASS=<password akun claude-llm>
# MSA_BASE_URL=http://localhost:8000   (opsional)
```

Daftarkan di Claude Code (`~/.claude.json` atau `.mcp.json` proyek):

```json
{
  "mcpServers": {
    "sales-analytics": {
      "command": "/full/path/to/mcp-server/venv/bin/python",
      "args": ["/full/path/to/mcp-server/server.py"]
    }
  }
}
```

Jangan pakai akun superadmin di sini: server ini dipanggil model, dan izin akunnya adalah satu-satunya rem.

## Alat

| Kelompok | Alat | Isi |
|---|---|---|
| Insight | `action_items` | Perlu Tindakan: stockout, stok timpang, SKU tanpa HPP, promo habis, galat sinkron |
| | `action_proposals` | Usulan aksi per SKU |
| | `opportunities` | Peluang Penjualan |
| Laba & keuangan | `profit_summary` | KPI laba sebulan (TikTok/Shopee/Lazada) |
| | `profit_per_sku` | Laba per SKU sebulan |
| | `profit_comparison` | Selisih bulan ini vs bulan lalu |
| | `profit_forecast` | Prakiraan bulan berjalan |
| | `financial_report` | Laporan Keuangan |
| | `anomalies` | Transaksi janggal |
| Pesanan | `orders` | Pesanan semua marketplace + laba per pesanan (nama penerima dibuang) |
| Stok | `stock_products` | Stok efektif per produk/SKU di semua kanal + saran |
| | `warehouse_stock` | Stok Gudang: fisik, dipesan, tersedia, opname terakhir |
| | `restock` | Rekomendasi restock |
| Master | `hpp` | Riwayat HPP per SKU |
| Sistem | `sync_status` | Kapan tiap toko terakhir disinkron |

## Troubleshooting

- `MSA_USER + MSA_PASS wajib di-set`: isi `mcp-server/.env`.
- `HTTP 401`: password salah atau akun dinonaktifkan.
- `HTTP 403`: izin akun untuk kelompok itu `Tidak`, atau endpoint khusus superadmin.
