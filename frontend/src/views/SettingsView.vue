<template>
  <section class="view" aria-label="设置">
    <header class="view-head">
      <div class="head-row">
        <div class="head-title">
          <h1>设置</h1>
          <p>模型配置 · 一份 OpenAI 兼容配置</p>
        </div>
        <div class="head-actions">
          <el-button :icon="Refresh" :loading="state === 'loading'" @click="loadConfig">刷新</el-button>
        </div>
      </div>
    </header>

    <div class="view-body">
      <div class="form-wrap">
        <!-- ============ 模型配置 ============ -->
        <section class="sec">
          <header>
            <h3>模型配置</h3>
            <p>
              全部功能共用这一份 OpenAI 兼容配置；每个字段按「.env → 本页保存值 → 空」的顺序读取，
              来自 .env 的字段在此只读。
            </p>
          </header>
          <div class="sec-body">
            <!-- 加载 -->
            <div v-if="state === 'loading'" class="list-loading">
              <el-skeleton v-for="n in 3" :key="n" :rows="1" animated />
            </div>

            <!-- 错误 -->
            <div v-else-if="state === 'error'" class="note err" role="alert">
              <el-icon class="ico"><WarningFilled /></el-icon>
              <div class="note-body">
                <b>{{ loadError }}</b>
                <span>本地后端未启动或连接失败，暂时读不到模型配置。</span>
                <div><el-button size="small" @click="loadConfig">重新加载</el-button></div>
              </div>
            </div>

            <!-- 表单 -->
            <form v-else @submit.prevent="save">
              <div class="field">
                <label>API 地址（Base URL）<source-tag :source="sources.base_url" /></label>
                <el-input
                  v-model="form.base_url"
                  class="mono"
                  spellcheck="false"
                  :disabled="isEnv('base_url')"
                  placeholder="https://dashscope.aliyuncs.com/compatible-mode/v1"
                />
                <p class="hint">
                  <template v-if="isEnv('base_url')"
                    >该值来自 .env 的 THINKFORGE_BASE_URL，界面编辑无效；要改请编辑 .env 后重启应用。</template
                  >
                  <template v-else
                    >仅允许 http / https。OpenAI 兼容端点，客户端会自动补全
                    <code>/chat/completions</code>。</template
                  >
                </p>
              </div>

              <div class="field">
                <label>API 密钥<source-tag :source="sources.api_key" /></label>
                <el-input
                  v-model="form.api_key"
                  type="password"
                  show-password
                  spellcheck="false"
                  autocomplete="new-password"
                  :disabled="isEnv('api_key')"
                  :placeholder="hasKey ? '已保存，留空即不改动' : '填写密钥（可留空，稍后再填）'"
                />
                <p class="hint">
                  <template v-if="isEnv('api_key')"
                    >密钥由 .env 的 THINKFORGE_API_KEY 提供，界面不可修改。</template
                  >
                  <template v-else>
                    <el-icon class="ico-sm"><Lock /></el-icon>
                    密钥只写入系统凭据管理器：不存 SQLite、不回传界面、不进日志。
                    <el-button
                      v-if="hasKey"
                      size="small"
                      text
                      type="danger"
                      :loading="clearing"
                      @click="clearKey"
                      >清除已保存的密钥</el-button
                    >
                  </template>
                </p>
              </div>

              <div class="field">
                <label>对话模型<source-tag :source="sources.model" /></label>
                <el-input
                  v-model="form.model"
                  class="mono"
                  spellcheck="false"
                  :disabled="isEnv('model')"
                  placeholder="例如 qwen-plus / deepseek-chat"
                />
                <p class="hint">
                  <template v-if="isEnv('model')"
                    >该值来自 .env 的 THINKFORGE_MODEL，界面编辑无效。</template
                  >
                  <template v-else>用于拷问、方案生成与正文填充的模型名，须与服务商一致。</template>
                </p>
              </div>

              <div class="field">
                <label>嵌入模型（可空）<source-tag :source="sources.embedding_model" /></label>
                <el-input
                  v-model="form.embedding_model"
                  class="mono"
                  spellcheck="false"
                  :disabled="isEnv('embedding_model')"
                  placeholder="留空则用默认 text-embedding-v4"
                />
                <p class="hint">
                  <template v-if="isEnv('embedding_model')"
                    >该值来自 .env 的 THINKFORGE_EMBEDDING_MODEL，界面编辑无效。</template
                  >
                  <template v-else
                    >复用上方 Base URL 与密钥调用 embeddings 接口。未配置或不可用时资料照常入库，检索降级为关键词并在结果中标注。</template
                  >
                </p>
              </div>

              <div class="row-actions">
                <el-button type="primary" :icon="Check" :loading="saving" @click="save"
                  >保存</el-button
                >
                <el-button :icon="Connection" :loading="testing" @click="test"
                  >测试连接</el-button
                >
              </div>

              <div v-if="testReport" class="note cfg-test" :class="testReport.cls" role="status">
                <el-icon class="ico">
                  <CircleCheck v-if="testReport.ok" />
                  <WarningFilled v-else />
                </el-icon>
                <div class="note-body">
                  <b>{{ testReport.title }}</b>
                  <span>{{ testReport.message }}</span>
                </div>
              </div>
            </form>
          </div>
        </section>

        <!-- ============ 本地与隐私 ============ -->
        <section class="sec">
          <header>
            <h3>本地与隐私</h3>
            <p>只监听本机回环；文件访问限定白名单；调用云端模型前如实告知数据去向</p>
          </header>
          <div class="sec-body">
            <div class="note warn">
              <el-icon class="ico"><WarningFilled /></el-icon>
              <div class="note-body">
                <b>「本地运行」不等于「数据不出机」</b>
                <span>
                  调用云端模型时，你的提示词与资料片段（含拷问对话、总结输入与方案）都会发送给所配置的
                  Base URL 对应的服务商。只有把 Base URL 指向本地推理服务时，数据才不出本机。
                </span>
              </div>
            </div>

            <div class="field">
              <label>监听地址</label>
              <el-input class="mono" model-value="http://127.0.0.1:8720" readonly />
              <p class="hint">不可改为局域网或公网地址；同网段他人无法访问。</p>
            </div>

            <ul class="note-list">
              <li>
                <el-icon class="ico"><CircleCheck /></el-icon>
                <span>文件访问限定在工作目录白名单内；上传校验扩展名与大小，路径穿越会被拒绝</span>
              </li>
              <li>
                <el-icon class="ico"><CircleCheck /></el-icon>
                <span>密钥存于系统凭据管理器（或 .env），不写 SQLite、不回传接口、不进日志</span>
              </li>
              <li>
                <el-icon class="ico"><CircleCheck /></el-icon>
                <span>日志对失败信息脱敏，不含完整密钥与不必要的敏感内容</span>
              </li>
              <li>
                <el-icon class="ico"><CircleCheck /></el-icon>
                <span>「清除已保存的密钥」会同步删除凭据管理器中的条目</span>
              </li>
            </ul>
          </div>
        </section>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { h, onMounted, ref } from 'vue'
import { ElMessage, ElTag } from 'element-plus'
import {
  Check,
  CircleCheck,
  Connection,
  Lock,
  Refresh,
  WarningFilled
} from '@element-plus/icons-vue'
import {
  ApiHttpError,
  getModelConfig,
  isApiStatus,
  testModelConnection,
  updateModelConfig,
  type ModelConfigSources
} from '../api/client'

/**
 * 模型配置页（#46）：四项输入 + 来源标注 + 连接测试。
 * GET 永不含密钥；api_key 只写，输入值只在提交瞬间存在于内存。
 */

type ListState = 'loading' | 'ready' | 'error'

const state = ref<ListState>('loading')
const loadError = ref('')
const saving = ref(false)
const testing = ref(false)
const clearing = ref(false)
const hasKey = ref(false)
const sources = ref<ModelConfigSources>({})

const form = ref({ base_url: '', model: '', embedding_model: '', api_key: '' })

const testReport = ref<{ ok: boolean; cls: string; title: string; message: string } | null>(null)

const SOURCE_LABELS: Record<string, string> = {
  env: '.env',
  saved: '界面保存',
  default: '未配置'
}

/** 来源小标签：env=信息、saved=成功、default=警告；未知来源不渲染。 */
const SourceTag = (props: { source?: string }) => {
  const src = props.source
  if (!src || src === 'default') return null
  const type = src === 'env' ? 'info' : 'success'
  return h(ElTag, { size: 'small', type, effect: 'plain', class: 'src-tag' }, () =>
    `来源：${SOURCE_LABELS[src] ?? src}`
  )
}
SourceTag.props = ['source']

function isEnv(field: keyof ModelConfigSources): boolean {
  return sources.value[field] === 'env'
}

async function loadConfig(): Promise<void> {
  state.value = 'loading'
  try {
    const cfg = await getModelConfig()
    form.value = {
      base_url: cfg.base_url,
      model: cfg.model,
      embedding_model: cfg.embedding_model,
      api_key: ''
    }
    hasKey.value = cfg.has_key
    sources.value = cfg.sources ?? {}
    state.value = 'ready'
  } catch (err) {
    loadError.value =
      err instanceof ApiHttpError ? '模型配置读取失败' : '后端未启动，无法读取模型配置'
    state.value = 'error'
  }
}

/** 组装提交体：只带非 undefined 字段；env 来源的字段后端会自行跳过。 */
function payload() {
  const p: Record<string, string> = {}
  if (!isEnv('base_url')) p.base_url = form.value.base_url.trim()
  if (!isEnv('model')) p.model = form.value.model.trim()
  if (!isEnv('embedding_model')) p.embedding_model = form.value.embedding_model.trim()
  return p
}

async function save(): Promise<void> {
  const baseUrl = form.value.base_url.trim()
  if (baseUrl && !/^https?:\/\//i.test(baseUrl)) {
    ElMessage.warning('Base URL 需以 http:// 或 https:// 开头')
    return
  }
  saving.value = true
  try {
    const body = payload()
    if (form.value.api_key.length > 0) body.api_key = form.value.api_key
    const cfg = await updateModelConfig(body)
    form.value = {
      base_url: cfg.base_url,
      model: cfg.model,
      embedding_model: cfg.embedding_model,
      api_key: ''
    }
    hasKey.value = cfg.has_key
    sources.value = cfg.sources ?? {}
    ElMessage.success('已保存模型配置')
  } catch (err) {
    if (isApiStatus(err, 409) && err instanceof ApiHttpError) {
      // keyring 不可用等：后端给的是可直接展示的中文提示
      ElMessage.error(err.detail || '保存失败')
    } else {
      ElMessage.error('保存失败：' + (err as Error).message)
    }
  } finally {
    saving.value = false
  }
}

async function clearKey(): Promise<void> {
  clearing.value = true
  try {
    const cfg = await updateModelConfig({ api_key: '' })
    hasKey.value = cfg.has_key
    sources.value = cfg.sources ?? {}
    ElMessage.success('已清除保存的密钥')
  } catch (err) {
    ElMessage.error('清除失败：' + (err as Error).message)
  } finally {
    clearing.value = false
  }
}

async function test(): Promise<void> {
  testing.value = true
  testReport.value = null
  try {
    const body = payload()
    if (form.value.api_key.length > 0) body.api_key = form.value.api_key
    const res = await testModelConnection(body)
    testReport.value = {
      ok: res.ok,
      cls: res.ok ? 'ok' : 'err',
      title: res.ok ? '连接成功' : '连接失败',
      message: res.message
    }
  } catch (err) {
    testReport.value = {
      ok: false,
      cls: 'err',
      title: '连接失败',
      message:
        err instanceof ApiHttpError
          ? err.detail || '测试请求未能送达后端'
          : '后端未启动或网络不可达'
    }
  } finally {
    testing.value = false
  }
}

onMounted(() => {
  loadConfig()
})
</script>

<style scoped>
.form-wrap {
  width: 100%;
  max-width: 900px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--sp-5);
}

.list-loading {
  display: flex;
  flex-direction: column;
  gap: var(--sp-4);
}

/* 表单字段 */
.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.field > label {
  font-size: var(--fs-xs);
  color: var(--text-3);
  font-weight: 600;
  letter-spacing: 0.3px;
  display: flex;
  align-items: center;
  gap: var(--sp-2);
}
.src-tag {
  letter-spacing: 0;
}
.hint {
  font-size: var(--fs-xs);
  color: var(--text-3);
  line-height: 1.55;
  margin: 6px 0 0;
}
.hint code {
  font-family: var(--font-mono);
}
.ico-sm {
  font-size: 13px;
  vertical-align: -2px;
}
.mono {
  font-family: var(--font-mono);
}

.row-actions {
  margin-top: var(--sp-4);
  display: flex;
  gap: var(--sp-2);
}

.cfg-test {
  margin-top: var(--sp-4);
}

/* 隐私清单 */
.note-list {
  list-style: none;
  margin: var(--sp-4) 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
}
.note-list li {
  display: flex;
  gap: var(--sp-2);
  align-items: flex-start;
  font-size: var(--fs-sm);
  color: var(--text-2);
}
.note-list .ico {
  color: var(--ok-fg);
  margin-top: 3px;
  flex: none;
}
.field + .note,
.field {
  margin-top: var(--sp-4);
}
.field:first-child {
  margin-top: 0;
}
</style>
