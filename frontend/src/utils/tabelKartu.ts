function beri(tabel: HTMLTableElement) {
  const labels = Array.from(tabel.querySelectorAll('thead th')).map((th) => th.textContent?.trim() ?? '')
  if (!labels.length) return
  tabel.querySelectorAll('tbody tr').forEach((tr) => {
    Array.from(tr.children).forEach((td, i) => {
      if (td.tagName !== 'TD' || td.hasAttribute('colspan')) return
      if (labels[i] && td.getAttribute('data-label') !== labels[i]) td.setAttribute('data-label', labels[i])
    })
  })
}

export function pasangTabelKartu() {
  let jadwal = 0
  const jalan = () => {
    jadwal = 0
    document.querySelectorAll<HTMLTableElement>('table.kartu-hp').forEach(beri)
  }
  new MutationObserver(() => { if (!jadwal) jadwal = requestAnimationFrame(jalan) })
    .observe(document.body, { childList: true, subtree: true })
}
