<script setup>
import { ref, computed, onMounted, onBeforeUnmount, provide, watch } from 'vue'
import { api, post } from './api'
import { store, refreshOverview } from './store'
import Login from './pages/Login.vue'
import Dash from './pages/Dash.vue'
import Files from './pages/Files.vue'
import Term from './pages/Term.vue'
import Svc from './pages/Svc.vue'
import Set from './pages/Set.vue'

const ready = ref(false)
const user = ref(null)
const validPages = ['dash', 'files', 'term', 'svc', 'set']
const page = ref(validPages.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'dash')
watch(page, (p) => history.replaceState(null, '', '#' + p))

const navs = [
  { id: 'dash', label: '总览监控', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/></svg>' },
  { id: 'files', label: '文件管理', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/></svg>' },
  { id: 'term', label: 'Web 终端', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M13 15h4"/></svg>' },
  { id: 'svc', label: '服务与日志', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1 1.55V21a2 2 0 1 1-4 0v-.09a1.7 1.7 0 0 0-1.11-1.55 1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.7 1.7 0 0 0 .34-1.87 1.7 1.7 0 0 0-1.55-1H3a2 2 0 1 1 0-4h.09a1.7 1.7 0 0 0 1.55-1.11 1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.7 1.7 0 0 0 1.87.34h.09a1.7 1.7 0 0 0 1-1.55V3a2 2 0 1 1 4 0v.09a1.7 1.7 0 0 0 1 1.55 1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.7 1.7 0 0 0-.34 1.87v.09a1.7 1.7 0 0 0 1.55 1H21a2 2 0 1 1 0 4h-.09a1.7 1.7 0 0 0-1.55 1z"/></svg>' },
  { id: 'set', label: '设置', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 6h10M18 6h2M4 12h2M10 12h10M4 18h7M15 18h5"/><circle cx="16" cy="6" r="2"/><circle cx="8" cy="12" r="2"/><circle cx="13" cy="18" r="2"/></svg>' },
]
const titles = { dash: '总览监控', files: '文件管理', term: 'Web 终端', svc: '服务与日志', set: '设置' }
const pages = { dash: Dash, files: Files, term: Term, svc: Svc, set: Set }
const currentTitle = computed(() => titles[page.value])
const host = computed(() => store.overview?.host || {})
const stats = computed(() => store.overview?.stats || {})

/* 全局轻提示 */
const toasts = ref([])
let toastSeq = 0
function toast(msg, type = 'info') {
  const id = ++toastSeq
  toasts.value.push({ id, msg, type })
  setTimeout(() => { toasts.value = toasts.value.filter((t) => t.id !== id) }, 3600)
}
provide('toast', toast)

/* 登录状态与轮询 */
let timer = null
let tick = 0
function startPolling() {
  stopPolling()
  const loop = async () => {
    tick += 1
    if (page.value === 'dash' || tick % 5 === 0) await refreshOverview()
    timer = setTimeout(loop, 2000)
  }
  loop()
}
function stopPolling() { clearTimeout(timer); timer = null }

async function checkAuth() {
  try {
    const me = await api('/api/me')
    user.value = me.user
    store.user = me.user
    startPolling()
  } catch (e) {
    user.value = null
  } finally {
    ready.value = true
  }
}

function onLogin(u) {
  user.value = u
  store.user = u
  startPolling()
}
async function doLogout() {
  try { await post('/api/logout') } catch (e) {}
  stopPolling()
  user.value = null
  store.user = null
  refreshOverview()
}
function onUnauth() {
  stopPolling()
  user.value = null
  store.user = null
}

onMounted(() => {
  window.addEventListener('sp-unauth', onUnauth)
  checkAuth()
})
onBeforeUnmount(() => {
  window.removeEventListener('sp-unauth', onUnauth)
  stopPolling()
})
</script>

<template>
  <div v-if="!ready" class="boot">加载中…</div>
  <Login v-else-if="!user" @done="onLogin" />
  <div v-else class="app">
    <aside class="sidebar">
      <div class="brand">
        <span class="brand-dot"></span>
        <div>
          <div class="brand-name">001 号服务器</div>
          <div class="brand-sub">{{ host.hostname || 'david-Linux' }} · {{ host.os || 'Ubuntu' }}</div>
        </div>
      </div>
      <nav class="nav">
        <button
          v-for="n in navs" :key="n.id"
          :class="['nav-item', { active: page === n.id }]"
          @click="page = n.id"
        >
          <span class="nav-ico" v-html="n.icon"></span>{{ n.label }}
        </button>
      </nav>
      <div class="side-foot">
        <div class="foot-row"><span>IP 地址</span><b class="mono">{{ host.ip || '-' }}</b></div>
        <div class="foot-row"><span>已运行</span><b>{{ stats.uptime || '-' }}</b></div>
        <div class="foot-user">
          <span class="avatar">{{ (user || 'w')[0].toUpperCase() }}</span>{{ user }}
          <em><button class="link-btn" @click="doLogout">退出</button></em>
        </div>
      </div>
    </aside>

    <main class="main">
      <header class="topbar">
        <div>
          <h1>{{ currentTitle }}</h1>
          <p class="sub">内网面板 · 实时数据 · 终端身份 root</p>
        </div>
        <div class="chips">
          <span class="chip"><i :class="['dot', store.err ? 'bad' : 'ok']"></i>{{ store.err ? '连接异常' : '服务在线' }}</span>
          <span class="chip mono">负载 {{ stats.load || '-' }}</span>
          <span class="chip mono hide-mobile">内核 {{ host.kernel || '-' }}</span>
        </div>
      </header>

      <KeepAlive>
        <component :is="pages[page]" />
      </KeepAlive>
    </main>

    <div class="toasts">
      <div v-for="t in toasts" :key="t.id" :class="['toast', t.type]">{{ t.msg }}</div>
    </div>
  </div>
</template>
