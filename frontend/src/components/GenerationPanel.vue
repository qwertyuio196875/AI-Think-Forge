<template>
  <div class="gpanel card" :class="{ 'is-locked': locked }">
    <div class="card-head">
      <h3>生成面板</h3>
      <span class="sub">选格式 · 拿产物</span>
      <span class="right">
        <el-tag size="small" :type="locked ? 'warning' : 'success'" effect="plain">
          <el-icon class="tag-ico"><Lock v-if="locked" /><Select v-else /></el-icon>
          {{ locked ? '未解锁 · 方案还没确认' : '已解锁 · 可生成 Word / Markdown' }}
        </el-tag>
      </span>
    </div>

    <!-- 锁定态：只说明闸门，不给可用假象 -->
    <div v-if="locked" class="gp-lock">
      <el-icon class="ico"><Lock /></el-icon>
      <div>
        <b>确认方案后才能生成</b>
        <p>{{ lockReason || '方案确认是进入生成阶段的唯一闸门；未经确认的推测不会写进任何文件。' }}</p>
      </div>
    </div>

    <!-- 解锁态：可操作 -->
    <div v-else class="card-body gp-live">
      <!-- 填充 / 仅导出大纲：方案确认后的两条出路（工单 #9，US1/US2）。
           平铺在面板顶部、不弹模态——「调不调模型、花不花额度」要在按下之前就说清，
           而不是按完才发现。 -->
      <div class="gfield">
        <label>方案已确认 · 选择下一步</label>
        <div class="paths" role="group" aria-label="填充为正文或仅导出大纲">
          <button type="button" class="path" aria-label="填充为正文，打开设定目标字数弹窗" @click="emit('request-fill')">
            <el-icon class="path-ico"><EditPen /></el-icon>
            <span class="path-main">
              <b>填充为正文</b>
              <span class="path-d">
                按成品章节把大纲逐章扩写为完整正文；生成阶段只有这一步会调模型写作、消耗额度。
                填充完成后回到本面板选格式生成正文成品。
              </span>
            </span>
            <el-icon class="path-go"><ArrowRight /></el-icon>
          </button>
          <button
            type="button"
            class="path"
            :disabled="generating"
            :aria-busy="outlineExporting ? 'true' : 'false'"
            aria-label="仅导出大纲，生成 Word 文件并立即下载"
            @click="runGenerateOutline()"
          >
            <el-icon class="path-ico" :class="{ 'is-loading': outlineExporting }">
              <Loading v-if="outlineExporting" /><Download v-else />
            </el-icon>
            <span class="path-main">
              <b>仅导出大纲<template v-if="outlineExporting"> · 正在导出…</template></b>
              <span class="path-d">
                不调用模型、不消耗模型额度：把结构化方案确定性渲染成 Word，点一下直接交出文件。
                文件名带 <code>outline-</code> 前缀，与填充后的正文成品一眼可分。
              </span>
            </span>
          </button>
        </div>
      </div>

      <!-- 格式 -->
      <div class="gfield">
        <label>成品格式</label>
        <div class="fmt-grid" role="radiogroup" aria-label="成品格式">
          <label class="fmt" :class="{ sel: format === opt.format }" v-for="opt in formatOptions" :key="opt.format">
            <input v-model="format" type="radio" name="gpfmt" :value="opt.format" />
            <span><b>{{ opt.title }}</b><span class="d">{{ opt.desc }}</span></span>
          </label>
        </div>
      </div>

      <!-- 生成动作 -->
      <div class="gp-actions">
        <el-button
          type="primary"
          size="large"
          :loading="generating"
          :disabled="outlineExporting"
          :icon="Box"
          @click="runGenerate()"
        >
          {{ generating ? '正在生成…' : generateButtonText }}
        </el-button>
        <span class="xs muted mono">产物落 data/deliverables/{{ taskId }}/</span>
      </div>
      <div v-if="generating" class="gp-bar indeterminate" aria-label="生成中"><i></i></div>

      <!-- 错误态 -->
      <div v-if="genError" class="note err" role="alert">
        <el-icon class="ico"><WarningFilled /></el-icon>
        <div class="note-body">
          <b>{{ genErrorTitle }}</b>
          <span>{{ genError }}</span>
        </div>
      </div>

      <!-- 成品卡 -->
      <div class="art-wrap">
        <h4>成品记录<template v-if="generations.length"> · {{ generations.length }} 份</template></h4>

        <div v-if="generations.length === 0" class="pend-empty">还没有生成记录；在上方选格式后点「生成」产出一份</div>

        <div v-for="g in generations" :key="g.id" class="art">
          <div class="art-body">
            <el-icon class="ico-lg doc-ico"><Document /></el-icon>

            <div class="art-main">
              <div class="art-head">
                <span class="art-name">{{ baseName(g.file_path) }}</span>
                <span class="sp"></span>
                <el-tag size="small" type="primary" effect="plain">
                  {{ formatLabel(g) }}
                </el-tag>
                <el-tag
                  size="small"
                  :type="meta(g) ? (meta(g)!.integrity_ok ? 'success' : 'danger') : 'info'"
                  effect="plain"
                >
                  {{ meta(g) ? (meta(g)!.integrity_ok ? '完整性通过' : '完整性未过') : '完整性未附带' }}
                </el-tag>
              </div>

              <dl class="art-kv">
                <dt>{{ g.format === 'docx' ? '实际所用排版样式' : '排版样式' }}</dt>
                <dd>
                  {{ g.format === 'docx' ? g.template_used : '无（纯文本）' }}
                  <span v-if="g.format === 'docx'" class="muted">（{{ tplSource(g.template_used) }}）</span>
                </dd>
                <dt>生成时间</dt>
                <dd>{{ formatDateTime(g.created_at) }}</dd>
                <dt>产物位置</dt>
                <dd class="mono path">{{ g.file_path }}</dd>

                <template v-if="g.format === 'docx' && meta(g)">
                  <dt>样式映射</dt>
                  <dd>
                    <span v-if="meta(g)!.template_style_applied" class="ok-t">已套用内置排版样式</span>
                    <span v-else class="warn-t">
                      排版样式缺失，已回退（加粗/字号/前缀），缺失：{{ meta(g)!.missing_styles.join('、') || '—' }}
                    </span>
                  </dd>
                </template>

                <template v-if="meta(g)">
                  <dt>标题数</dt>
                  <dd>{{ meta(g)!.headings }}</dd>
                </template>
                <p v-else class="hint">样式映射 / 标题数等明细仅随本次生成响应返回，历史列表项不附带。</p>
              </dl>

              <div class="art-acts">
                <el-button size="small" :loading="viewerLoading" @click="openArtifact(g)">
                  {{ g.format === 'markdown' ? '下载 .md' : '打开文件' }}
                </el-button>
                <span class="xs muted">也可在文件管理器按上方路径直接双击打开</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  ArrowRight,
  Box,
  Document,
  Download,
  EditPen,
  Loading,
  Lock,
  Select,
  WarningFilled
} from '@element-plus/icons-vue'
import {
  BackendUnavailableError,
  DeliverableUnavailableError,
  downloadDeliverable,
  generateDeliverable,
  isApiStatus,
  listGenerations,
  type Generation,
  type GenerationFormat,
  type GenerationResponse
} from '../api/client'
import { formatDateTime } from '../utils/taskMeta'
import { formatOptions as builtInFormatOptions } from '../utils/generationFormats'

const props = defineProps<{
  taskId: number
  locked: boolean
  lockReason?: string
}>()

/**
 * 「填充为正文」只在这里点一下：弹窗留在 FillPanel（设定篇幅的唯一出口），
 * 本面板不复制第二套填充参数，避免「两处弹窗、两个口径」。
 */
const emit = defineEmits<{ (e: 'request-fill'): void }>()

const format = ref<GenerationFormat>('docx')
const generations = ref<Generation[]>([])
const metaById = ref<Record<number, GenerationResponse>>({})
const generating = ref(false)
/** 仅导出大纲中（工单 #9）：与「生成」并发互斥，见导出按钮的 disabled 绑定。 */
const outlineExporting = ref(false)
const viewerLoading = ref(false)
const genError = ref('')
const genErrorTitle = ref('')

/** 格式选择卡元数据（util 统一给文案，选择前即说明产物形态）。 */
const formatOptions = computed(() => builtInFormatOptions())
/** 生成按钮文案，按当前格式定。 */
const generateButtonText = computed(() => {
  if (format.value === 'markdown') return '生成 Markdown 大纲'
  return '生成 Word 成品'
})
/** 生成成功的弹层文案，按当前格式定。 */
const generateSuccessText = computed(() => {
  if (format.value === 'markdown') return '已生成 Markdown 大纲'
  return '已生成 Word 成品'
})

function meta(g: Generation): GenerationResponse | null {
  return metaById.value[g.id] ?? null
}
function baseName(p: string): string {
  return p.split(/[\\/]/).pop() || p
}
/** 成品格式的中文标签（成品卡 tag 共用）。 */
function formatLabel(g: Generation): string {
  if (g.format === 'docx') return 'Word'
  if (g.format === 'markdown') return 'Markdown 大纲'
  // 旧库遗留格式（html / pptx / pdf）没有对应文案，直接显示格式名，不能误标成「Markdown 大纲」。
  return g.format
}

function tplSource(name: string): string {
  if (name.startsWith('_builtin/')) return '内置默认排版'
  return name
}

async function loadGenerations(): Promise<void> {
  try {
    generations.value = (await listGenerations(props.taskId)).items
  } catch {
    generations.value = []
  }
}

async function runGenerate(): Promise<void> {
  if (generating.value || outlineExporting.value) return
  generating.value = true
  genError.value = ''
  genErrorTitle.value = ''
  try {
    const resp = await generateDeliverable(props.taskId, { format: format.value })
    generations.value = [resp, ...generations.value]
    metaById.value = { ...metaById.value, [resp.id]: resp }
    ElMessage.success(generateSuccessText.value)
  } catch (err) {
    handleGenError(err)
  } finally {
    generating.value = false
  }
}

/**
 * 仅导出大纲（工单 #9，US2）：一次点击 = 生成 + 把文件交给用户。
 *
 * 与「生成 Word 成品」走同一个后端入口——方案确认后未填充时，后端产出的就是
 * `outline-` 前缀的大纲成品（确定性渲染，不调模型），不新造接口也不新造格式卡。
 * 刻意不切换 `format`：点了大纲就交大纲文件，页面上的格式选择保持用户原样，
 * 不让一次导出悄悄改掉下一次生成的默认。
 * 生成失败复用 handleGenError——与主轨同一套错误语义。
 */
async function runGenerateOutline(): Promise<void> {
  if (generating.value || outlineExporting.value) return
  outlineExporting.value = true
  genError.value = ''
  genErrorTitle.value = ''
  try {
    const resp = await generateDeliverable(props.taskId, { format: 'docx' })
    generations.value = [resp, ...generations.value]
    metaById.value = { ...metaById.value, [resp.id]: resp }
    try {
      await downloadDeliverable(resp.id, baseName(resp.file_path))
      ElMessage.success('已导出大纲并交出文件（' + baseName(resp.file_path) + '）')
    } catch (err) {
      // 成品已生成、只是投递失败：按打开失败提示并留档在成品记录，
      // 不能说成「生成失败」——那会让人以为要重来一遍，而其实只需重新点下载。
      degradeOpen(err, baseName(resp.file_path))
    }
  } catch (err) {
    handleGenError(err)
  } finally {
    outlineExporting.value = false
  }
}

function handleGenError(err: unknown): void {
  if (err instanceof BackendUnavailableError) {
    genErrorTitle.value = '后端未启动'
    genError.value = '无法生成成品，请确认本地服务已启动后重试。'
    return
  }
  const msg = (err as Error).message || ''
  if (isApiStatus(err, 409)) {
    genErrorTitle.value = '生成闸门未放行'
    genError.value = '方案未确认或仍有未处置的待确认事项：' + tailDetail(msg)
  } else if (isApiStatus(err, 422)) {
    genErrorTitle.value = '不支持的成品格式'
    genError.value = tailDetail(msg)
  } else if (isApiStatus(err, 500)) {
    genErrorTitle.value = '完整性检查未通过，产物已丢弃'
    genError.value = tailDetail(msg)
  } else {
    genErrorTitle.value = '生成失败'
    genError.value = msg
  }
}

function tailDetail(msg: string): string {
  const idx = msg.indexOf('·')
  return idx >= 0 ? msg.slice(idx + 1).trim() : msg
}

/** 打开成品：一律下载（Word 与 Markdown 都是附件产物）。取不到时如实降级。 */
async function openArtifact(g: Generation): Promise<void> {
  if (viewerLoading.value) return
  const filename = baseName(g.file_path)
  viewerLoading.value = true
  try {
    await downloadDeliverable(g.id, filename)
  } catch (err) {
    degradeOpen(err, filename)
  } finally {
    viewerLoading.value = false
  }
}

function degradeOpen(err: unknown, filename: string): void {
  if (err instanceof BackendUnavailableError) {
    ElMessage.error('后端未启动，无法打开成品')
  } else if (err instanceof DeliverableUnavailableError) {
    ElMessage.warning(`成品投递暂不可用（${filename}），可在文件管理器按路径双击打开`)
  } else {
    ElMessage.error('打开失败：' + (err as Error).message)
  }
}

function refresh(): void {
  if (props.taskId > 0) {
    loadGenerations()
  }
}

// 切换任务时刷新成品列表（排版选项已随 ADR-0007 切除，无临时选择需要清理）。
watch(() => props.taskId, () => {
  refresh()
})
onMounted(() => {
  refresh()
})
</script>

<style scoped>
.tag-ico {
  vertical-align: -2px;
}
.gp-lock {
  display: flex;
  gap: var(--sp-3);
  align-items: flex-start;
  padding: var(--sp-4) var(--sp-5);
  background: var(--bg-sunken);
  border-top: 1px solid var(--line-1);
}
.gp-lock > .ico {
  width: 18px;
  height: 18px;
  color: var(--text-4);
  margin-top: 2px;
  flex: none;
  font-size: 18px;
}
.gp-lock b {
  display: block;
  font-size: var(--fs-sm);
  color: var(--text-1);
}
.gp-lock p {
  font-size: var(--fs-sm);
  color: var(--text-3);
  margin: 4px 0 0;
  max-width: 66ch;
  line-height: 1.6;
}

.gfield {
  margin-bottom: var(--sp-5);
}
.gfield > label {
  display: block;
  font-size: var(--fs-xs);
  color: var(--text-3);
  font-weight: 600;
  letter-spacing: 0.3px;
  margin-bottom: var(--sp-2);
}

/* 填充 / 仅导出大纲 二选一条（工单 #9）：与格式卡同一套卡片语言，窄屏自动单列 */
.paths {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: var(--sp-3);
}
.path {
  display: flex;
  gap: var(--sp-3);
  align-items: flex-start;
  text-align: left;
  font: inherit;
  color: inherit;
  border: 1px solid var(--line-2);
  border-radius: var(--r-md);
  padding: var(--sp-3);
  background: var(--bg-surface);
  cursor: pointer;
}
.path:hover:not(:disabled) {
  border-color: var(--brand-200);
  background: var(--brand-50);
}
.path:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}
.path-ico {
  flex: none;
  margin-top: 2px;
  font-size: 16px;
  color: var(--brand-600);
}
.path-ico.is-loading {
  animation: none;
}
.path-go {
  flex: none;
  margin-top: 2px;
  margin-left: auto;
  font-size: 13px;
  color: var(--text-4);
}
.path:hover:not(:disabled) .path-go {
  color: var(--brand-600);
}
.path-main {
  min-width: 0;
}
.path b {
  display: block;
  font-size: var(--fs-sm);
  color: var(--text-1);
}
.path-d {
  display: block;
  font-size: var(--fs-xs);
  color: var(--text-3);
  margin-top: 2px;
  line-height: 1.55;
}
.path code {
  font-family: var(--font-mono);
  font-size: 0.92em;
  background: var(--bg-sunken);
  border-radius: var(--r-xs);
  padding: 0 4px;
  color: var(--text-2);
}
.fmt-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: var(--sp-3);
}
.fmt {
  display: flex;
  gap: var(--sp-3);
  align-items: flex-start;
  border: 1px solid var(--line-2);
  border-radius: var(--r-md);
  padding: var(--sp-3);
  background: var(--bg-surface);
  cursor: pointer;
}
.fmt input {
  margin-top: 3px;
  accent-color: var(--brand-500);
  flex: none;
}
.fmt > span {
  min-width: 0;
}
.fmt b {
  display: block;
  font-size: var(--fs-sm);
  color: var(--text-1);
}
.fmt .d {
  display: block;
  font-size: var(--fs-xs);
  color: var(--text-3);
  margin-top: 2px;
  line-height: 1.55;
}
.fmt.sel {
  border-color: var(--brand-500);
  background: var(--brand-50);
  box-shadow: 0 0 0 2px var(--brand-50);
}

.hint {
  font-size: var(--fs-xs);
  color: var(--text-3);
  line-height: 1.55;
  margin: var(--sp-2) 0 0;
}

.gp-actions {
  display: flex;
  align-items: center;
  gap: var(--sp-3);
  flex-wrap: wrap;
  padding-top: var(--sp-2);
}
.mono {
  font-family: var(--font-mono);
}
.gp-bar {
  height: 4px;
  border-radius: var(--r-pill);
  background: var(--line-1);
  overflow: hidden;
  margin-top: var(--sp-3);
}
.gp-bar.indeterminate > i {
  display: block;
  height: 100%;
  width: 40%;
  border-radius: var(--r-pill);
  background: var(--brand-500);
  animation: gp-slide 1.1s ease-in-out infinite;
}
@keyframes gp-slide {
  0% {
    transform: translateX(-100%);
  }
  100% {
    transform: translateX(300%);
  }
}
@media (prefers-reduced-motion: reduce) {
  .gp-bar.indeterminate > i {
    animation: none;
    width: 100%;
    opacity: 0.5;
  }
}

.art-wrap {
  margin-top: var(--sp-6);
  border-top: 1px solid var(--line-1);
  padding-top: var(--sp-4);
}
.art-wrap h4 {
  margin: 0 0 var(--sp-3);
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--text-1);
}
.pend-empty {
  border: 1px dashed var(--line-3);
  border-radius: var(--r-sm);
  background: var(--bg-sunken);
  padding: var(--sp-4);
  font-size: var(--fs-sm);
  color: var(--text-3);
  text-align: center;
}
.art {
  border: 1px solid var(--line-1);
  border-radius: var(--r-md);
  padding: var(--sp-3) var(--sp-4);
  background: var(--bg-surface);
  margin-bottom: var(--sp-3);
}
.art-body {
  display: flex;
  gap: var(--sp-4);
  align-items: flex-start;
  flex-wrap: wrap;
}
.art-main {
  flex: 1;
  min-width: 260px;
}
.doc-ico {
  color: var(--brand-600);
  font-size: 34px;
  flex: none;
}
.art-head {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  flex-wrap: wrap;
}
.art-name {
  font-family: var(--font-mono);
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--text-1);
  word-break: break-all;
}
.art-head .sp {
  margin-left: auto;
}
.art-kv {
  display: grid;
  grid-template-columns: 88px minmax(0, 1fr);
  gap: 4px var(--sp-3);
  margin: var(--sp-3) 0 0;
  font-size: var(--fs-xs);
}
.art-kv dt {
  color: var(--text-3);
}
.art-kv dd {
  margin: 0;
  color: var(--text-2);
  line-height: 1.6;
  word-break: break-all;
}
.art-kv .path {
  color: var(--text-2);
}
.art-kv .ok-t {
  color: var(--ok-fg);
}
.art-kv .warn-t {
  color: var(--warn-fg);
}
.art-kv .hint {
  grid-column: 1 / -1;
  margin-top: var(--sp-1);
}
.art-acts {
  display: flex;
  gap: var(--sp-2);
  align-items: center;
  flex-wrap: wrap;
  margin-top: var(--sp-3);
}
.muted {
  color: var(--text-4);
}

@media (max-width: 820px) {
  .card-body {
    padding-left: var(--sp-4);
    padding-right: var(--sp-4);
  }
}
/* 窄屏（<=720px）二选一条改为单列堆叠，卡片文案不挤成细条 */
@media (max-width: 720px) {
  .paths {
    grid-template-columns: 1fr;
  }
}
</style>
