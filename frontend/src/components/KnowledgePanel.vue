<template>
  <div class="kp">
    <div class="kp-tools">
      <!-- 上传：只收 .md / .txt / .docx，50MB 上限，先校验再上传 -->
      <button
        type="button"
        class="drop kp-drop"
        :class="{ 'is-drag': dragging, 'is-busy': uploading }"
        :disabled="uploading"
        aria-describedby="kp-drop-help"
        @click="openPicker"
        @dragover.prevent="onDragOver"
        @dragleave.prevent="dragging = false"
        @drop.prevent="onDrop"
      >
        <el-icon class="ico"><Upload /></el-icon>
        <b>{{ uploading ? '正在上传并入库…' : '拖拽文件或点击上传' }}</b>
        <span id="kp-drop-help">单次一份 · 不超过 50 MB · TXT / MD / DOCX</span>
      </button>
      <input
        ref="fileRef"
        type="file"
        class="file-input"
        tabindex="-1"
        aria-hidden="true"
        :accept="acceptAttr"
        @change="onPick"
      />

      <div v-if="uploading" class="up-progress" aria-live="polite">
        <div class="bar"><i :style="{ width: uploadPercent + '%' }"></i></div>
        <span class="xs muted">
          {{ uploadName }} · {{ uploadPercent }}%{{
            uploadPercent >= 100 ? '（上传完成，正在解析入库）' : ''
          }}
        </span>
      </div>

      <div v-if="rejectNote" class="note err kp-note" role="alert">
        <el-icon class="ico"><WarningFilled /></el-icon>
        <div class="note-body"><span>{{ rejectNote }}</span></div>
      </div>

      <!-- 失败必须可见：解析 / 索引失败仍留在清单里，这里再提示一次原因 -->
      <div v-if="lastFailure" class="note warn kp-note" role="alert">
        <el-icon class="ico"><WarningFilled /></el-icon>
        <div class="note-body">
          <b>{{ lastFailure.name }} 未完成索引</b>
          <span>{{ lastFailure.reason }}。资料已保存，可删除后重新上传。</span>
        </div>
      </div>

      <div class="kp-bar">
        <span class="xs muted">共 {{ total }} 份</span>
        <el-button
          link
          size="small"
          :loading="reindexing"
          :disabled="state !== 'ready' || total === 0"
          @click="reindexAll"
        >
          重建索引
        </el-button>
        <el-button link size="small" @click="load">刷新</el-button>
      </div>
    </div>

    <div class="kp-list">
      <div v-if="state === 'loading'" class="kp-loading">
        <el-skeleton v-for="n in 3" :key="n" :rows="1" animated />
      </div>

      <div v-else-if="state === 'error'" class="note err" role="alert">
        <el-icon class="ico"><WarningFilled /></el-icon>
        <div class="note-body">
          <b>{{ errorText }}</b>
          <span>本地后端未启动或连接失败。</span>
          <div><el-button size="small" @click="load">重新加载</el-button></div>
        </div>
      </div>

      <div v-else-if="items.length === 0" class="kp-empty">
        <el-icon class="ico-lg"><Collection /></el-icon>
        <b>知识库还是空的</b>
        <p>上传的资料会自动切块并建立索引，之后在任务中可被检索引用。</p>
        <el-button size="small" @click="openPicker">上传第一份资料</el-button>
      </div>

      <ul v-else class="kp-items">
        <li v-for="row in items" :key="row.source_id" class="kp-item">
          <div class="kp-name">
            <el-icon class="kp-ico" aria-hidden="true"><Document /></el-icon>
            <span :title="knowledgeDisplayName(row)">{{ knowledgeDisplayName(row) }}</span>
          </div>
          <div class="kp-meta">
            {{ row.size != null ? formatFileSize(row.size) : '体积未知' }} ·
            {{ formatChunkCount(row.chunk_count) }}
            <template v-if="row.parse_status">
              · 解析 {{ parseStatusTag(row.parse_status).label }}
            </template>
          </div>
          <div class="kp-meta">{{ formatDateTime(row.created_at) }}</div>
          <div class="kp-status">
            <el-tag size="small" :type="indexStatusTag(row.index_status).type" effect="plain">
              {{ indexStatusTag(row.index_status).label }}
            </el-tag>
            <div
              v-if="indexStatusDetail(row)"
              class="kp-detail"
              :class="{ 'is-err': row.index_status === 'failed' }"
            >
              {{ indexStatusDetail(row) }}
            </div>
          </div>
          <div class="kp-acts">
            <el-button
              link
              size="small"
              :loading="reindexingId === row.source_id"
              :disabled="reindexing || deleting"
              @click="reindexOne(row)"
            >
              重建索引
            </el-button>
            <el-button
              link
              size="small"
              type="danger"
              :disabled="reindexing"
              @click="askDelete(row)"
            >
              删除
            </el-button>
          </div>
        </li>
      </ul>
    </div>

    <div v-if="state === 'ready' && total > limit" class="kp-pager">
      <el-button link size="small" :disabled="offset === 0" @click="goPage(offset - limit)">
        上一页
      </el-button>
      <span class="xs muted">{{ curPage }} / {{ totalPages }}</span>
      <el-button
        link
        size="small"
        :disabled="offset + limit >= total"
        @click="goPage(offset + limit)"
      >
        下一页
      </el-button>
    </div>

    <!-- 删除确认：明示连带删除的分块，避免误删长期资料 -->
    <el-dialog v-model="deleteDialog" title="删除知识库资料" width="520px" append-to-body>
      <div class="del-body">
        <p class="del-title">将删除：{{ deleteTarget ? knowledgeDisplayName(deleteTarget) : '' }}</p>
        <p class="small muted">
          该资料的文档记录与 {{ deleteTarget?.chunk_count ?? 0 }} 个分块会一并删除，删除后无法恢复；
          已发出的任务不受影响。
        </p>
        <div class="warnline">
          <el-icon class="ico"><WarningFilled /></el-icon>
          <span>这是真正的删除（不是回收站留痕），请确认不再需要这份资料。</span>
        </div>
      </div>
      <template #footer>
        <el-button @click="deleteDialog = false">取消</el-button>
        <el-button type="danger" :loading="deleting" @click="confirmDelete">确认删除</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Collection, Document, Upload, WarningFilled } from '@element-plus/icons-vue'
import {
  BackendUnavailableError,
  deleteKnowledgeSource,
  listKnowledgeSources,
  reindexKnowledge,
  uploadKnowledgeSource,
  type KnowledgeSourceItem
} from '../api/client'
import {
  ALLOWED_SUFFIXES,
  formatChunkCount,
  formatFileSize,
  indexStatusDetail,
  indexStatusTag,
  knowledgeDisplayName,
  parseStatusTag,
  validateUploadFile
} from '../utils/knowledgeMeta'
import { formatDateTime } from '../utils/taskMeta'

type State = 'loading' | 'ready' | 'error'

const LIMIT = 20

const items = ref<KnowledgeSourceItem[]>([])
const total = ref(0)
const limit = ref(LIMIT)
const offset = ref(0)
const state = ref<State>('loading')
const errorText = ref('')

const fileRef = ref<HTMLInputElement | null>(null)
const dragging = ref(false)
const uploading = ref(false)
const uploadPercent = ref(0)
const uploadName = ref('')
const rejectNote = ref('')

const reindexing = ref(false)
const reindexingId = ref<number | null>(null)

const deleteDialog = ref(false)
const deleting = ref(false)
const deleteTarget = ref<KnowledgeSourceItem | null>(null)

const acceptAttr = computed(() => ALLOWED_SUFFIXES.join(','))
const totalPages = computed(() => Math.max(1, Math.ceil(total.value / limit.value)))
const curPage = computed(() => Math.floor(offset.value / limit.value) + 1)

/** 最近一次上传的失败提示：失败可见但清空后不长期占位。 */
const lastFailure = ref<{ name: string; reason: string } | null>(null)

async function load(): Promise<void> {
  state.value = 'loading'
  try {
    const res = await listKnowledgeSources({ limit: limit.value, offset: offset.value })
    items.value = res.items
    total.value = res.total
    limit.value = res.limit
    offset.value = res.offset
    state.value = 'ready'
  } catch (err) {
    items.value = []
    total.value = 0
    state.value = 'error'
    errorText.value =
      err instanceof BackendUnavailableError ? '后端未启动，无法读取知识库' : '知识库读取失败'
  }
}

function openPicker(): void {
  if (uploading.value) return
  fileRef.value?.click()
}

function onDragOver(): void {
  if (!uploading.value) dragging.value = true
}

function onPick(event: Event): void {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) void upload(file)
}

function onDrop(event: DragEvent): void {
  dragging.value = false
  if (uploading.value) return
  const file = event.dataTransfer?.files?.[0]
  if (file) void upload(file)
}

async function upload(file: File): Promise<void> {
  rejectNote.value = ''
  lastFailure.value = null
  const invalid = validateUploadFile(file.name, file.size)
  if (invalid) {
    rejectNote.value = invalid
    return
  }

  uploading.value = true
  uploadPercent.value = 0
  uploadName.value = file.name
  try {
    const res = await uploadKnowledgeSource(file, (percent) => {
      uploadPercent.value = percent
    })
    if (res.message) {
      lastFailure.value = { name: knowledgeDisplayName(res.item), reason: res.message }
    } else {
      ElMessage.success(`已入库：${knowledgeDisplayName(res.item)}`)
    }
    offset.value = 0
    await load()
  } catch (err) {
    rejectNote.value =
      err instanceof BackendUnavailableError
        ? '后端未启动，无法上传；请先拉起本地服务'
        : (err as Error).message || '上传失败'
  } finally {
    uploading.value = false
    uploadPercent.value = 0
    uploadName.value = ''
  }
}

async function reindexOne(row: KnowledgeSourceItem): Promise<void> {
  reindexingId.value = row.source_id
  try {
    const res = await reindexKnowledge(row.source_id)
    const entry = res.items[0]
    if (entry && entry.index_status === 'failed') {
      ElMessage.warning(`重建索引失败：${entry.message || '原因未记录'}`)
    } else {
      ElMessage.success('索引已重建')
    }
    await load()
  } catch (err) {
    ElMessage.error(err instanceof BackendUnavailableError ? '后端未启动' : '重建索引失败')
  } finally {
    reindexingId.value = null
  }
}

async function reindexAll(): Promise<void> {
  reindexing.value = true
  try {
    const res = await reindexKnowledge()
    const failed = res.items.filter((entry) => entry.index_status === 'failed').length
    if (failed > 0) {
      ElMessage.warning(`重建完成：${res.total - failed} 份成功，${failed} 份失败（原因见清单）`)
    } else {
      ElMessage.success(`重建完成：${res.total} 份资料已重新入库`)
    }
    await load()
  } catch (err) {
    ElMessage.error(err instanceof BackendUnavailableError ? '后端未启动' : '重建索引失败')
  } finally {
    reindexing.value = false
  }
}

function askDelete(row: KnowledgeSourceItem): void {
  deleteTarget.value = row
  deleteDialog.value = true
}

async function confirmDelete(): Promise<void> {
  const target = deleteTarget.value
  if (!target) return
  deleting.value = true
  try {
    const res = await deleteKnowledgeSource(target.source_id)
    ElMessage.success(`已删除，同时清掉 ${res.deleted_chunk_count} 个分块`)
    deleteDialog.value = false
    deleteTarget.value = null
    // 删掉本页最后一条时回退一页，避免停在空页
    if (items.value.length === 1 && offset.value >= limit.value) {
      offset.value -= limit.value
    }
    await load()
  } catch (err) {
    ElMessage.error(err instanceof BackendUnavailableError ? '后端未启动' : '删除失败')
  } finally {
    deleting.value = false
  }
}

function goPage(newOffset: number): void {
  if (newOffset < 0 || newOffset >= total.value + limit.value) return
  offset.value = newOffset
  void load()
}

defineExpose({ refresh: load })

onMounted(load)
</script>

<style scoped>
.kp {
  display: flex;
  flex-direction: column;
  min-height: 0;
  height: 100%;
}

.kp-tools {
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
  padding: var(--sp-3) var(--sp-3) var(--sp-2);
  border-bottom: 1px solid var(--line-1);
}

.kp-drop {
  cursor: pointer;
  padding: var(--sp-3) var(--sp-2);
}
.kp-drop.is-drag {
  border-color: var(--brand-500);
  background: var(--brand-50);
}
.kp-drop.is-busy {
  cursor: progress;
  opacity: 0.72;
}
.kp-drop:focus-visible {
  outline: 2px solid var(--brand-500);
  outline-offset: 2px;
}
.file-input {
  display: none;
}

.up-progress {
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
}
.up-progress .bar {
  height: 4px;
  border-radius: var(--r-pill);
  background: var(--line-1);
  overflow: hidden;
}
.up-progress .bar > i {
  display: block;
  height: 100%;
  background: var(--brand-500);
  transition: width 0.2s ease;
}

.kp-note {
  padding: var(--sp-2);
}
.kp-note .note-body span {
  font-size: var(--fs-xs);
}

.kp-bar {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
}
.kp-bar :deep(.el-button + .el-button) {
  margin-left: 0;
}

.kp-list {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: var(--sp-2) var(--sp-3);
}

.kp-loading {
  display: flex;
  flex-direction: column;
  gap: var(--sp-3);
  padding: var(--sp-2) 0;
}

.kp-empty {
  text-align: center;
  padding: var(--sp-8) var(--sp-2);
  color: var(--text-3);
}
.kp-empty .ico-lg {
  margin-bottom: var(--sp-2);
}
.kp-empty b {
  display: block;
  font-size: var(--fs-sm);
  color: var(--text-1);
}
.kp-empty p {
  font-size: var(--fs-xs);
  line-height: 1.6;
  margin: var(--sp-1) 0 var(--sp-3);
}

.kp-items {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
}

.kp-item {
  border: 1px solid var(--line-1);
  border-radius: var(--r-sm);
  padding: var(--sp-2);
  background: var(--bg-surface);
}

.kp-name {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--text-1);
  min-width: 0;
}
.kp-name span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.kp-ico {
  color: var(--text-3);
  flex: none;
}

.kp-meta {
  margin-top: 2px;
  padding-left: 22px;
  font-size: var(--fs-xs);
  color: var(--text-3);
  line-height: 1.5;
}

.kp-status {
  margin-top: var(--sp-1);
  padding-left: 22px;
}
.kp-detail {
  margin-top: 2px;
  font-size: var(--fs-xs);
  line-height: 1.5;
  color: var(--text-3);
}
.kp-detail.is-err {
  color: var(--err-fg);
}

.kp-acts {
  display: flex;
  gap: var(--sp-1);
  margin-top: 2px;
  padding-left: 16px;
}
.kp-acts :deep(.el-button + .el-button) {
  margin-left: 0;
}

.kp-pager {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--sp-2);
  padding: var(--sp-2);
  border-top: 1px solid var(--line-1);
}

.del-body {
  display: flex;
  flex-direction: column;
  gap: var(--sp-3);
}
.del-title {
  margin: 0;
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--text-1);
}
.warnline {
  display: flex;
  align-items: flex-start;
  gap: var(--sp-2);
  padding: var(--sp-3);
  border-radius: var(--r-sm);
  background: var(--warn-bg);
  border: 1px solid var(--warn-line);
  color: var(--warn-fg);
  font-size: var(--fs-xs);
  line-height: 1.6;
}
</style>