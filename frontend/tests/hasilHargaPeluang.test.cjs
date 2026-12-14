const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const Module = require('node:module')
const ts = require('typescript')

const file = path.join(__dirname, '../src/utils/hasilHargaPeluang.ts')
const source = fs.readFileSync(file, 'utf8')
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText
const loaded = new Module(file, module)
loaded._compile(code, file)
const { hasilHargaPeluang } = loaded.exports

test('Lazada succeeds only when one update is acknowledged', () => {
  assert.equal(hasilHargaPeluang('lazada', { status: 'ok', updated: 1 }, 'SKU'), true)
  for (const result of [{ status: 'error', error: 'rejected' }, { status: 'ok', updated: 0 }, {}, null]) {
    assert.equal(hasilHargaPeluang('lazada', result, 'SKU'), false)
  }
})

test('TikTok succeeds only for the requested SKU and a successful result', () => {
  const result = (status, sku) => ({ results: [{ status, skus: [{ seller_sku: sku }] }] })
  assert.equal(hasilHargaPeluang('tiktok', result('ok', 'SKU'), 'SKU'), true)
  for (const response of [result('error', 'SKU'), result('ok', 'OTHER'), { results: [] }, { results: [{ status: 'ok' }] },
    { results: [{ status: 'ok', skus: [{ seller_sku: 'SKU' }] }, { status: 'error', skus: [] }] }, {}]) {
    assert.equal(hasilHargaPeluang('tiktok', response, 'SKU'), false)
  }
  assert.equal(hasilHargaPeluang('shopee', result('ok', 'SKU'), 'SKU'), false)
})
