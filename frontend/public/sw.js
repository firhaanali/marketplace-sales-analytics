/*
 * Service worker: SENGAJA tidak menyimpan cache aplikasi.
 *
 * Aplikasi berubah hampir setiap hari; cache aset/HTML membuat HP terus
 * menjalankan versi lama sesudah deploy (dan versi lama bisa memanggil API
 * yang sudah berubah). Satu-satunya tugasnya: kalau navigasi gagal karena
 * tidak ada koneksi, tampilkan halaman penjelasan alih-alih layar error
 * bawaan browser. Semua request lain lewat langsung ke jaringan.
 */
const OFFLINE_HTML = `<!doctype html><html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Marketplace Sales Analytics (offline)</title>
<style>body{margin:0;font-family:system-ui,sans-serif;background:#f7f5f2;color:#1a1814;
display:flex;min-height:100vh;align-items:center;justify-content:center;padding:24px;text-align:center}
@media (prefers-color-scheme:dark){body{background:#1c1917;color:#f0ece6}}
button{margin-top:16px;padding:10px 18px;border-radius:10px;border:0;background:#a07838;color:#fff;font-size:15px}</style>
</head><body><div><h1 style="font-size:20px">Tidak ada koneksi internet</h1>
<p style="opacity:.7">Data penjualan dan stok hanya bisa dibuka saat online.</p>
<button onclick="location.reload()">Coba lagi</button></div></body></html>`

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()))

self.addEventListener('fetch', (event) => {
  if (event.request.mode !== 'navigate') return
  event.respondWith(
    fetch(event.request).catch(() =>
      new Response(OFFLINE_HTML, { headers: { 'Content-Type': 'text/html; charset=utf-8' } }),
    ),
  )
})

// Web Push: notifikasi pesanan baru saat aplikasi tertutup. Payload JSON {judul, isi, url, tag}.
self.addEventListener('push', (event) => {
  let d = {}
  try { d = event.data ? event.data.json() : {} } catch { d = { judul: "Sales Analytics", isi: event.data ? event.data.text() : '' } }
  event.waitUntil(self.registration.showNotification(d.judul || "Sales Analytics", {
    body: d.isi || '',
    tag: d.tag || 'sales-analytics',
    renotify: true,
    icon: '/icon-192.png',
    badge: '/badge-96.png',   // Android: siluet putih transparan
    data: { url: d.url || '/pesanan' },
  }))
})

// Jendela aplikasi terpasang (standalone) atau tab browser? Hanya halaman yang tahu; ditanya
// lewat MessageChannel (src/main.tsx menjawab). Tidak dijawab dalam 400 ms = dianggap tab.
function apakahAplikasi(client) {
  return new Promise((resolve) => {
    const ch = new MessageChannel()
    const batas = setTimeout(() => resolve(false), 400)
    ch.port1.onmessage = (e) => { clearTimeout(batas); resolve(!!(e.data && e.data.standalone)) }
    try { client.postMessage({ tipe: 'mode' }, [ch.port2]) } catch { clearTimeout(batas); resolve(false) }
  })
}

// Klik notifikasi: pakai jendela APLIKASI yang sudah terbuka; kalau tidak ada, openWindow —
// di Android, URL dalam scope aplikasi terpasang dibuka di aplikasinya. Tab browser biasa
// sengaja tidak dipakai (dulu notifikasi membuka tab browser yang kebetulan terbuka).
self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const url = new URL((event.notification.data && event.notification.data.url) || '/pesanan', self.location.origin).href
  event.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
    for (const w of wins) {
      if (await apakahAplikasi(w)) {
        await w.focus()
        try { await w.navigate(url) } catch { /* jendela belum dikendalikan SW: cukup difokuskan */ }
        return
      }
    }
    await self.clients.openWindow(url)
  })())
})
