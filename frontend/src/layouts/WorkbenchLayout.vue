<template>
  <div class="shell">
    <!-- 顶栏：左开抽屉，右开模型配置 -->
    <header class="topbar">
      <button
        class="top-btn"
        type="button"
        aria-label="打开历史与知识库"
        :aria-expanded="drawerOpen"
        @click="drawerOpen = true"
      >
        <el-icon><Menu /></el-icon>
        <span>历史与知识库</span>
      </button>

      <div class="brand">
        <b>理清思路</b>
        <span>ThinkForge · 思考收敛工作台</span>
      </div>

      <button
        class="top-btn icon-only"
        type="button"
        title="模型配置"
        aria-label="模型配置"
        @click="settingsOpen = true"
      >
        <el-icon><Setting /></el-icon>
      </button>
    </header>

    <div class="body">
      <!-- 窄屏：抽屉覆盖主区，点击遮罩关闭 -->
      <div v-if="drawerOpen && narrow" class="mask" aria-hidden="true" @click="drawerOpen = false"></div>

      <aside v-if="drawerOpen" class="drawer" :class="{ overlay: narrow }" aria-label="历史与知识库">
        <div class="drawer-head">
          <div class="seg" role="tablist" aria-label="抽屉面板">
            <button
              type="button"
              role="tab"
              :aria-selected="panel === 'history'"
              :class="{ 'is-active': panel === 'history' }"
              @click="panel = 'history'"
            >
              历史
            </button>
            <button
              type="button"
              role="tab"
              :aria-selected="panel === 'knowledge'"
              :class="{ 'is-active': panel === 'knowledge' }"
              @click="panel = 'knowledge'"
            >
              知识库
            </button>
          </div>
          <button
            class="drawer-close"
            type="button"
            aria-label="关闭历史与知识库"
            @click="drawerOpen = false"
          >
            <el-icon><Close /></el-icon>
          </button>
        </div>

        <div class="drawer-body">
          <HistoryPanel v-if="panel === 'history'" @open-task="openTask" />
          <KnowledgePanel v-else />
        </div>

        <div class="drawer-foot">
          <i
            class="tf-dot"
            :class="{ 'tf-dot--ok': backend === 'ok', 'tf-dot--err': backend === 'down' }"
          ></i>
          <span>本地服务</span>
          <span class="mono">127.0.0.1:8720</span>
          <span class="foot-state">{{ backendLabel }}</span>
        </div>
      </aside>

      <!-- 主区：唯一工作台（拷问 → 方案确认 → 填充 → 导出） -->
      <main class="main">
        <router-view />
      </main>
    </div>

    <ModelConfigDialog v-model="settingsOpen" />
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { Close, Menu, Setting } from '@element-plus/icons-vue'
import { checkHealth } from '../api/client'
import HistoryPanel from '../components/HistoryPanel.vue'
import KnowledgePanel from '../components/KnowledgePanel.vue'
import ModelConfigDialog from '../components/ModelConfigDialog.vue'

const router = useRouter()

const drawerOpen = ref(false)
const panel = ref<'history' | 'knowledge'>('history')
const settingsOpen = ref(false)
const narrow = ref(false)

type BackendState = 'checking' | 'ok' | 'down'
const backend = ref<BackendState>('checking')
const backendLabel = computed(
  () => ({ checking: '检测中…', ok: '正常', down: '未启动' })[backend.value]
)

function openTask(id: number): void {
  drawerOpen.value = false
  router.push({ path: '/', query: { task: String(id) } })
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape' && drawerOpen.value && !settingsOpen.value) {
    drawerOpen.value = false
  }
}

function applyResponsive(): void {
  const wasNarrow = narrow.value
  narrow.value = window.innerWidth <= 760
  // 从宽屏缩到窄屏时收起抽屉，避免浮层挡住主区
  if (!wasNarrow && narrow.value) drawerOpen.value = false
}

onMounted(() => {
  applyResponsive()
  window.addEventListener('resize', applyResponsive)
  window.addEventListener('keydown', onKeydown)
  checkHealth()
    .then(() => {
      backend.value = 'ok'
    })
    .catch(() => {
      backend.value = 'down'
    })
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', applyResponsive)
  window.removeEventListener('keydown', onKeydown)
})
</script>

<style scoped>
.shell {
  display: flex;
  flex-direction: column;
  height: 100vh;
  min-height: 0;
}

/* 顶栏 */
.topbar {
  flex: none;
  display: flex;
  align-items: center;
  gap: var(--sp-3);
  height: 52px;
  padding: 0 var(--sp-4);
  background: var(--bg-surface);
  border-bottom: 1px solid var(--line-1);
}

.top-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 var(--sp-2);
  border: 1px solid var(--line-1);
  border-radius: var(--r-sm);
  background: var(--bg-surface);
  color: var(--text-2);
  font-size: var(--fs-sm);
}
.top-btn:hover {
  color: var(--brand-600);
  border-color: var(--brand-200);
  background: var(--brand-50);
}
.top-btn:focus-visible {
  outline: 2px solid var(--brand-500);
  outline-offset: 2px;
}
.top-btn.icon-only {
  width: 32px;
  justify-content: center;
  padding: 0;
  margin-left: auto;
}

.brand {
  min-width: 0;
  display: flex;
  align-items: baseline;
  gap: var(--sp-2);
}
.brand b {
  font-size: var(--fs-md);
  letter-spacing: 0.2px;
}
.brand span {
  font-size: var(--fs-xs);
  color: var(--text-3);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 主体：抽屉 + 主区 */
.body {
  position: relative;
  flex: 1;
  min-height: 0;
  display: flex;
}

.drawer {
  flex: none;
  width: 320px;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--bg-surface);
  border-right: 1px solid var(--line-1);
}
.drawer.overlay {
  position: absolute;
  inset: 0 auto 0 0;
  width: min(340px, 88vw);
  z-index: 20;
  box-shadow: var(--sh-pop);
}

.mask {
  position: absolute;
  inset: 0;
  z-index: 19;
  background: rgb(15 20 30 / 32%);
}

.drawer-head {
  flex: none;
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-3);
  border-bottom: 1px solid var(--line-1);
}

.seg {
  display: flex;
  gap: 2px;
  padding: 2px;
  background: var(--bg-sunken);
  border-radius: var(--r-sm);
  flex: 1;
}
.seg button {
  flex: 1;
  border: 0;
  background: none;
  padding: 5px 0;
  border-radius: var(--r-xs);
  font-size: var(--fs-sm);
  color: var(--text-2);
}
.seg button:hover {
  color: var(--text-1);
}
.seg button.is-active {
  background: var(--bg-surface);
  color: var(--text-1);
  font-weight: 600;
}
.seg button:focus-visible {
  outline: 2px solid var(--brand-500);
  outline-offset: 1px;
}

.drawer-close {
  flex: none;
  width: 28px;
  height: 28px;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: var(--r-sm);
  background: none;
  color: var(--text-3);
}
.drawer-close:hover {
  background: var(--bg-hover);
  color: var(--text-1);
}
.drawer-close:focus-visible {
  outline: 2px solid var(--brand-500);
  outline-offset: 1px;
}

.drawer-body {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.drawer-foot {
  flex: none;
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
  border-top: 1px solid var(--line-1);
  font-size: var(--fs-xs);
  color: var(--text-3);
}
.drawer-foot .mono {
  font-family: var(--font-mono);
  color: var(--text-2);
}
.foot-state {
  margin-left: auto;
  color: var(--text-4);
}

.main {
  flex: 1;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
}
</style>