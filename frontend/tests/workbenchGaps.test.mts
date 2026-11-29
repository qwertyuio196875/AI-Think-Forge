/**
 * 工作台 v1 前端规格缺口补测（纯函数，零依赖）。
 * 覆盖：HTTP 状态码判定（ApiHttpError / isApiStatus）、单份模型配置 API 的请求形态（#46）。
 * 运行：`npm run test:unit`（node --test tests/）。
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  ApiHttpError,
  BackendUnavailableError,
  isApiStatus,
  testModelConnection,
  updateModelConfig
} from '../src/api/client.ts'

/* ---------- ApiHttpError：消息格式保持不变 ---------- */

test('ApiHttpError 保留「请求失败：<code> <statusText> · <detail>」消息格式', () => {
  const err = new ApiHttpError(409, 'Conflict', '该来源尚无总结，请先执行分析')
  assert.equal(err.message, '请求失败：409 Conflict · 该来源尚无总结，请先执行分析')
  assert.equal(err.status, 409)
  assert.equal(err.detail, '该来源尚无总结，请先执行分析')
  assert.ok(err instanceof Error)
})

test('无 detail 时不留尾随分隔符；statusText 为空时也不留多余空格', () => {
  assert.equal(new ApiHttpError(500, 'Internal Server Error', '').message, '请求失败：500 Internal Server Error')
  assert.equal(new ApiHttpError(404, '', '来源 7 不存在').message, '请求失败：404 · 来源 7 不存在')
})

/* ---------- isApiStatus：不再靠字符串反解析状态码 ---------- */

test('isApiStatus 只认 ApiHttpError 的状态码', () => {
  const err = new ApiHttpError(404, 'Not Found', '来源 7 不存在')
  assert.equal(isApiStatus(err, 404), true)
  assert.equal(isApiStatus(err, 409), false)
})

test('后端未启动 / 普通错误 / 非错误值都判不出状态码（不会被文案里的数字骗到）', () => {
  assert.equal(isApiStatus(new BackendUnavailableError(), 404), false)
  assert.equal(isApiStatus(new Error('请求失败：404 已被我用旧写法拼进消息'), 404), false)
  assert.equal(isApiStatus('请求失败：404', 404), false)
  assert.equal(isApiStatus(undefined, 500), false)
  assert.equal(isApiStatus(null, 500), false)
})

/* ---------- 单份模型配置 API（#46） ---------- */

test('updateModelConfig 只携带显式给出的字段，走 PUT /settings/model', async () => {
  let seen: { url: string; method?: string; body?: BodyInit | null } = { url: '' }
  const original = globalThis.fetch
  globalThis.fetch = (async (input: string | URL | Request, init?: RequestInit) => {
    seen = { url: String(input), method: init?.method, body: init?.body }
    return new Response(
      JSON.stringify({ base_url: '', model: 'qwen-plus', embedding_model: '', has_key: false, sources: {} }),
      { status: 200, headers: { 'Content-Type': 'application/json' } }
    )
  }) as typeof fetch
  try {
    await updateModelConfig({ model: 'qwen-plus' })
    assert.ok(seen.url.endsWith('/settings/model'))
    assert.equal(seen.method, 'PUT')
    assert.deepEqual(JSON.parse(String(seen.body)), { model: 'qwen-plus' })
  } finally {
    globalThis.fetch = original
  }
})

test('testModelConnection 不传参数也发送空对象（后端按已解析配置测试）', async () => {
  let body = '<未调用>'
  const original = globalThis.fetch
  globalThis.fetch = (async (_input: string | URL | Request, init?: RequestInit) => {
    body = String(init?.body)
    return new Response(JSON.stringify({ ok: true, category: 'ok', message: '连接成功' }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' }
    })
  }) as typeof fetch
  try {
    const res = await testModelConnection()
    assert.equal(res.ok, true)
    assert.equal(body, '{}')
  } finally {
    globalThis.fetch = original
  }
})
