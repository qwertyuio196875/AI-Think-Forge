<template>
  <div class="hp">
    <div class="hp-tools">
      <el-input
        v-model="search"
        size="small"
        clearable
        placeholder="搜索本页任务"
        aria-label="搜索任务（仅过滤当前页）"
      >
        <template #prefix><el-icon><Search /></el-icon></template>
      </el-input>
      <div class="hp-tabs" role="tablist" aria-label="任务状态筛选">
        <button
          v-for="t in tabs"
          :key="t.key"
          type="button"
          class="hp-tab"
          role="tab"
          :aria-selected="t.key === tab"
          :class="{ 'is-active': t.key === tab }"
          @click="switchTab(t.key)"
        >
          {{ t.label }}
        </button>
      </div>
    </div>

    <div class="hp-list">
      <div v-if="state === 'loading'" class="hp-loading">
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

      <div v-else-if="visibleRows.length === 0" class="hp-empty">
        <el-icon class="ico-lg"><Clock v-if="tab !== 'trash'" /><Delete v-else /></el-icon>
        <b>{{ emptyTitle }}</b>
        <p>{{ emptyText }}</p>
        <el-button v-if="search.trim()" size="small" @click="search = ''">清除搜索</el-button>
      </div>

      <ul v-else class="hp-items">
        <li v-for="row in visibleRows" :key="row.id" class="hp-item">
          <button
            type="button"
            class="hp-main"
            :disabled="row.status === 'deleted'"
            @click="open(row)"
          >
            <span class="hp-title">
              <i class="tf-dot" :class="statusInfo(row.status).dot"></i>
              <span>{{ row.title || '未命名任务' }}</span>
            </span>
            <span class="hp-meta">
              {{ statusInfo(row.status).label }} · 第 {{ row.rounds }} 轮 ·
              {{ formatDateTime(row.updated_at) }}
            </span>
          </button>
          <div class="hp-acts">
            <template v-if="row.status !== 'deleted'">
              <el-button link size="small" type="primary" @click="open(row)">
                {{ row.status === 'in_progress' ? '继续' : '打开' }}
              </el-button>
              <el-button
                v-if="row.status === 'in_progress'"
                link
                size="small"
                :loading="busyId === row.id"
                @click="mark(row, 'completed')"
              >
                完成
              </el-button>
              <el-button
                v-else
                link
                size="small"
                :loading="busyId === row.id"
                @click="mark(row, 'in_progress')"
              >
                重开
              </el-button>
              <el-button link size="small" type="danger" @click="askDelete(row)">删除</el-button>
            </template>
            <span v-else class="xs muted">已删除 · 留痕</span>
          </div>
        </li>
      </ul>
    </div>

    <div v-if="state === 'ready' && total > limit" class="hp-pager">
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

    <!-- 删除确认：明示影响范围，软删除留痕可回看 -->
    <el-dialog v-model="deleteDialog" title="删除任务" width="560px" append-to-body>
      <div class="del-body">
        <p class="del-title">将删除：{{ impact?.title || '未命名任务' }}</p>
        <p class="small muted">{{ impact?.summary }}</p>
        <dl class="del-grid">
          <div><dt>对话</dt><dd>{{ impact?.dialogue_messages ?? 0 }} 条 · {{ impact?.rounds ?? 0 }} 轮</dd></div>
          <div><dt>结构化方案</dt><dd>{{ impact?.plans ?? 0 }} 份（修订 {{ impact?.plan_revisions ?? 0 }} 条）</dd></div>
          <div><dt>待确认事项</dt><dd>{{ impact?.open_items ?? 0 }} 条</dd></div>
          <div><dt>成品文件</dt><dd>{{ impact?.deliverable_files ?? 0 }} 个</dd></div>
        </dl>
        <div class="warnline">
          <el-icon class="ico"><WarningFilled /></el-icon>
          <span>删除为软删除：对话、方案与版本记录一条不删，任务改为「已删除」留痕，可在「回收站」回看。</span>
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
import { Clock, Delete, Search, WarningFilled } from '@element-plus/icons-vue'
import {
  BackendUnavailableError,
  deleteTask,
  getDeletionImpact,
  isApiStatus,
  listHistory,
  setTaskStatus,
  type DeletionImpact,
  type HistoryItem,
  type TaskStatus
} from '../api/client'
import { formatDateTime } from '../utils/taskMeta'
import { statusFromTask } from '../utils/resumeMeta'

const emit = defineEmits<{ (e: 'open-task', id: number): void }>()

type TabKey = 'all' | 'in_progress' | 'completed' | 'trash'
type State = 'loading' | 'ready' | 'error'

const LIMIT = 20

const rows = ref<HistoryItem[]>([])
const total = ref(0)
const limit = ref(LIMIT)
const offset = ref(0)
const state = ref<State>('loading')
const errorText = ref('')

const tab = ref<TabKey>('all')
const search = ref('')
const busyId = ref<number | null>(null)

const deleteDialog = ref(false)
const deleting = ref(false)
const impact = ref<DeletionImpact | null>(null)
const deleteTarget = ref<HistoryItem | null>(null)

const tabs: { key: TabKey; label: string }[] = [
  { key: 'all', label: '全部' },
  { key: 'in_progress', label: '进行中' },
  { key: 'completed', label: '已完成' },
  { key: 'trash', label: '回收站' }
]

const visibleRows = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return rows.value
  return rows.value.filter((r) => (r.title || '未命名任务').toLowerCase().includes(q))
})

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / limit.value)))
const curPage = computed(() => Math.floor(offset.value / limit.value) + 1)

const emptyTitle = computed(() => {
  if (search.value.trim()) return '没有匹配的任务'
  if (tab.value === 'trash') return '回收站为空'
  if (tab.value === 'in_progress') return '没有进行中的任务'
  if (tab.value === 'completed') return '没有已完成的任务'
  return '还没有任务'
})
const emptyText = computed(() => {
  if (tab.value === 'trash') return '删除的任务在这里留痕；对话与方案仍保留，可随时回看。'
  if (search.value.trim()) return '换个关键词试试，或清除搜索查看本页内容。'
  return '在主区用一句话发起，拷问进度会自动保存。'
})

function statusInfo(status: TaskStatus): { label: string; dot: string } {
  return statusFromTask(status)
}

async function load(): Promise<void> {
  state.value = 'loading'
  try {
    const res = await listHistory({ ...queryFor(tab.value), limit: limit.value, offset: offset.value })
    rows.value = res.items
    total.value = res.total
    limit.value = res.limit
    offset.value = res.offset
    state.value = 'ready'
  } catch (err) {
    rows.value = []
    total.value = 0
    state.value = 'error'
    errorText.value =
      err instanceof BackendUnavailableError ? '后端未启动，无法读取任务历史' : '任务历史读取失败'
  }
}

function queryFor(t: TabKey): { status?: TaskStatus } {
  if (t === 'trash') return { status: 'deleted' }
  if (t === 'all') return {}
  return { status: t }
}

function switchTab(t: TabKey): void {
  if (tab.value === t) return
  tab.value = t
  offset.value = 0
  search.value = ''
  load()
}

function goPage(newOffset: number): void {
  if (newOffset < 0 || newOffset >= total.value + limit.value) return
  offset.value = newOffset
  search.value = ''
  load()
}

function open(row: HistoryItem): void {
  if (row.status === 'deleted') return
  emit('open-task', row.id)
}

async function mark(row: HistoryItem, next: 'in_progress' | 'completed'): Promise<void> {
  busyId.value = row.id
  try {
    const t = await setTaskStatus(row.id, next)
    rows.value = rows.value.map((r) =>
      r.id === t.id ? { ...r, status: t.status, updated_at: t.updated_at } : r
    )
    ElMessage.success(next === 'completed' ? '已标记为已完成' : '已重新打开')
  } catch (err) {
    ElMessage.error(describe(err, '状态迁移'))
  } finally {
    busyId.value = null
  }
}

async function askDelete(row: HistoryItem): Promise<void> {
  try {
    impact.value = await getDeletionImpact(row.id)
    deleteTarget.value = row
    deleteDialog.value = true
  } catch (err) {
    ElMessage.error(describe(err, '获取影响范围'))
  }
}

async function confirmDelete(): Promise<void> {
  const target = deleteTarget.value
  if (!target || deleting.value) return
  deleting.value = true
  try {
    const res = await deleteTask(target.id, true)
    deleteDialog.value = false
    ElMessage.success(
      res.already_deleted ? '该任务此前已删除（留痕保持）' : '已删除 · 数据留痕，可在回收站查看'
    )
    await load()
  } catch (err) {
    ElMessage.error(describe(err, '删除'))
  } finally {
    deleting.value = false
  }
}

function describe(err: unknown, action: string): string {
  if (err instanceof BackendUnavailableError) return `后端未启动，${action}失败`
  const msg = (err as Error).message || ''
  if (isApiStatus(err, 404)) return '对应的任务不存在或已被清理'
  if (isApiStatus(err, 409)) return '该操作不被允许（如已删除任务不可再变更状态）'
  return `${action}失败：${msg}`
}

defineExpose({ refresh: load })

onMounted(load)
</script>

<style scoped>
.hp {
  display: flex;
  flex-direction: column;
  min-height: 0;
  height: 100%;
}

.hp-tools {
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
  padding: var(--sp-3) var(--sp-3) var(--sp-2);
  border-bottom: 1px solid var(--line-1);
}

.hp-tabs {
  display: flex;
  gap: 2px;
  padding: 2px;
  background: var(--bg-sunken);
  border-radius: var(--r-sm);
}

.hp-tab {
  flex: 1;
  border: 0;
  background: none;
  padding: 4px 2px;
  border-radius: var(--r-xs);
  font-size: var(--fs-xs);
  color: var(--text-2);
  white-space: nowrap;
}
.hp-tab:hover {
  color: var(--text-1);
}
.hp-tab.is-active {
  background: var(--bg-surface);
  color: var(--text-1);
  font-weight: 600;
}

.hp-list {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: var(--sp-2) var(--sp-3);
}

.hp-loading {
  display: flex;
  flex-direction: column;
  gap: var(--sp-3);
  padding: var(--sp-2) 0;
}

.hp-empty {
  text-align: center;
  padding: var(--sp-8) var(--sp-2);
  color: var(--text-3);
}
.hp-empty .ico-lg {
  margin-bottom: var(--sp-2);
}
.hp-empty b {
  display: block;
  font-size: var(--fs-sm);
  color: var(--text-1);
}
.hp-empty p {
  font-size: var(--fs-xs);
  line-height: 1.6;
  margin: var(--sp-1) 0 var(--sp-3);
}

.hp-items {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
}

.hp-item {
  border: 1px solid transparent;
  border-radius: var(--r-sm);
  padding: var(--sp-2);
}
.hp-item:hover {
  background: var(--bg-hover);
  border-color: var(--line-1);
}

.hp-main {
  display: block;
  width: 100%;
  border: 0;
  background: none;
  padding: 0;
  text-align: left;
  cursor: pointer;
}
.hp-main:disabled {
  cursor: default;
}
.hp-title {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  font-size: var(--fs-sm);
  font-weight: 600;
  color: var(--text-1);
  min-width: 0;
}
.hp-title > span:last-child {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hp-main:hover .hp-title > span:last-child {
  color: var(--brand-600);
}
.hp-meta {
  display: block;
  margin-top: 2px;
  padding-left: 16px;
  font-size: var(--fs-xs);
  color: var(--text-3);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.hp-acts {
  display: flex;
  align-items: center;
  gap: var(--sp-1);
  flex-wrap: wrap;
  margin-top: 2px;
  padding-left: 16px;
}
.hp-acts :deep(.el-button + .el-button) {
  margin-left: 0;
}

.hp-pager {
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
.del-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: var(--sp-2) var(--sp-5);
  margin: 0;
  padding: var(--sp-3) var(--sp-4);
  border: 1px solid var(--line-1);
  border-radius: var(--r-md);
  background: var(--bg-sunken);
}
.del-grid div {
  display: flex;
  gap: var(--sp-2);
  justify-content: space-between;
  font-size: var(--fs-sm);
}
.del-grid dt {
  color: var(--text-3);
}
.del-grid dd {
  margin: 0;
  color: var(--text-1);
  font-weight: 500;
}
.warnline {
  display: flex;
  gap: var(--sp-2);
  align-items: flex-start;
  color: var(--warn-fg);
  font-size: var(--fs-sm);
  background: var(--warn-bg);
  border: 1px solid var(--warn-line);
  border-radius: var(--r-sm);
  padding: var(--sp-3);
  line-height: 1.55;
}
.warnline .ico {
  margin-top: 2px;
  flex: none;
}
</style>