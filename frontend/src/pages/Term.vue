<script setup>
import { ref, computed, onMounted, onBeforeUnmount, onActivated, onDeactivated, nextTick, inject } from 'vue'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import '@xterm/xterm/css/xterm.css'
import { store } from '../store'

const toast = inject('toast')
const hostname = computed(() => store.overview?.host?.hostname || 'david-Linux')
const tabs = ref([])
const activeId = ref(null)
const ctrlOn = ref(false)

let seq = 0
const rt = new Map()      // id -> { term, fit, ws, el }
const hosts = new Map()   // id -> DOMElement

const active = computed(() => tabs.value.find((t) => t.id === activeId.value) || tabs.value[0] || null)

function setHost(tab, el) {
  if (el) hosts.set(tab.id, el)
}

function newTab() {
  const id = ++seq
  const tab = { id, title: 'root@' + hostname.value, status: 'connecting' }
  tabs.value.push(tab)
  activeId.value = id
  nextTick(() => initTerm(tab))
  return tab
}

function initTerm(tab) {
  const el = hosts.get(tab.id)
  if (!el || rt.has(tab.id)) return
  const term = new Terminal({
    fontFamily: 'ui-monospace, "JetBrains Mono", "Cascadia Code", Consolas, monospace',
    fontSize: 13,
    cursorBlink: true,
    scrollback: 5000,
    allowTransparency: false,
    theme: {
      background: '#060b11',
      foreground: '#cfe0f2',
      cursor: '#34d399',
      selectionBackground: 'rgba(56,189,248,0.25)',
      black: '#0a0f16', red: '#f87171', green: '#34d399', yellow: '#fbbf24',
      blue: '#38bdf8', magenta: '#818cf8', cyan: '#22d3ee', white: '#cfe0f2',
    },
  })
  const fit = new FitAddon()
  term.loadAddon(fit)
  term.open(el)
  fit.fit()
  const rec = { term, fit, ws: null, el }
  rt.set(tab.id, rec)
  term.onData((d) => sendRaw(tab.id, d))
  term.onResize(({ cols, rows }) => sendResize(tab.id, cols, rows))
  term.onTitleChange((t) => { tab.title = t || ('root@' + hostname.value) })
  connect(tab)
}

function connect(tab) {
  const rec = rt.get(tab.id)
  if (!rec) return
  if (rec.ws) {
    try { rec.ws.onclose = null; rec.ws.close() } catch (e) {}
    rec.ws = null
  }
  rec.fit.fit()
  const cols = rec.term.cols
  const rows = rec.term.rows
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  const url = `${proto}://${location.host}/api/ws/term?cols=${cols}&rows=${rows}`
  let ws
  try {
    ws = new WebSocket(url)
  } catch (e) {
    tab.status = 'closed'
    return
  }
  ws.binaryType = 'arraybuffer'
  rec.ws = ws
  tab.status = 'connecting'
  ws.onopen = () => {
    tab.status = 'open'
    sendResize(tab.id, cols, rows)
    rec.term.focus()
  }
  ws.onmessage = (ev) => {
    if (typeof ev.data === 'string') rec.term.write(ev.data)
    else rec.term.write(new Uint8Array(ev.data))
  }
  ws.onclose = () => {
    if (rec.ws === ws) tab.status = 'closed'
  }
  ws.onerror = () => {
    if (tab.status !== 'open') tab.status = 'closed'
  }
}

function sendRaw(id, data) {
  const rec = rt.get(id)
  if (!rec || !rec.ws || rec.ws.readyState !== 1) return
  rec.ws.send(JSON.stringify({ t: 'i', d: data }))
}
function sendResize(id, cols, rows) {
  const rec = rt.get(id)
  if (!rec || !rec.ws || rec.ws.readyState !== 1) return
  rec.ws.send(JSON.stringify({ t: 'r', c: cols, r: rows }))
}

function closeTab(tab) {
  const rec = rt.get(tab.id)
  if (rec) {
    try { rec.ws && rec.ws.close() } catch (e) {}
    try { rec.term.dispose() } catch (e) {}
    rt.delete(tab.id)
  }
  hosts.delete(tab.id)
  const idx = tabs.value.findIndex((t) => t.id === tab.id)
  tabs.value = tabs.value.filter((t) => t.id !== tab.id)
  if (!tabs.value.length) {
    newTab()
  } else if (activeId.value === tab.id) {
    const next = tabs.value[Math.min(idx, tabs.value.length - 1)]
    switchTab(next)
  }
}

function switchTab(tab) {
  activeId.value = tab.id
  nextTick(() => {
    const rec = rt.get(tab.id)
    if (!rec) return
    fitActive()
    rec.term.focus()
  })
}

function fitActive() {
  const a = active.value
  if (!a) return
  const rec = rt.get(a.id)
  if (!rec) return
  try {
    rec.fit.fit()
    sendResize(a.id, rec.term.cols, rec.term.rows)
  } catch (e) {}
}

/* 虚拟键条 */
const keys = [
  { label: 'Esc', seq: '\x1b' },
  { label: 'Ctrl', ctrl: true },
  { label: 'Tab', seq: '\t' },
  { label: '↑', seq: '\x1b[A' },
  { label: '↓', seq: '\x1b[B' },
  { label: '←', seq: '\x1b[D' },
  { label: '→', seq: '\x1b[C' },
  { label: '|', seq: '|' },
  { label: '~', seq: '~', hideMobile: true },
  { label: '-', seq: '-', hideMobile: true },
]
function pressKey(k) {
  const a = active.value
  if (!a) return
  const rec = rt.get(a.id)
  if (!rec) return
  if (k.ctrl) { ctrlOn.value = !ctrlOn.value; rec.term.focus(); return }
  let seq = k.seq
  if (ctrlOn.value && seq.length === 1) {
    const code = seq.toUpperCase().charCodeAt(0)
    if (code >= 64 && code <= 95) seq = String.fromCharCode(code - 64)
    ctrlOn.value = false
  }
  sendRaw(a.id, seq)
  rec.term.focus()
}

const statusText = computed(() => {
  const a = active.value
  if (!a) return ''
  const s = a.status
  return s === 'open' ? 'WebSocket 已连接' : s === 'connecting' ? '连接中…' : '已断开'
})
const sizeText = computed(() => {
  const a = active.value
  if (!a) return ''
  const rec = rt.get(a.id)
  return rec ? `${rec.term.cols} × ${rec.term.rows}` : ''
})

function onWinResize() { fitActive() }
let ro = null
onMounted(() => {
  window.addEventListener('resize', onWinResize)
  newTab()
  nextTick(() => {
    const a = active.value
    const rec = a && rt.get(a.id)
    if (rec && rec.el && window.ResizeObserver) {
      ro = new ResizeObserver(() => fitActive())
      ro.observe(rec.el.parentElement || rec.el)
    }
  })
})
onActivated(() => { nextTick(() => fitActive()) })
onDeactivated(() => {})
onBeforeUnmount(() => {
  window.removeEventListener('resize', onWinResize)
  if (ro) { ro.disconnect(); ro = null }
  for (const rec of rt.values()) {
    try { rec.ws && rec.ws.close() } catch (e) {}
    try { rec.term.dispose() } catch (e) {}
  }
  rt.clear()
})
</script>

<template>
  <section class="term-wrap">
    <div class="term-tabs">
      <button
        v-for="t in tabs" :key="t.id"
        :class="['tab', { active: t.id === (active && active.id) }]"
        @click="switchTab(t)"
      >
        {{ t.title }}<span class="x" @click.stop="closeTab(t)">×</span>
      </button>
      <button class="btn" style="padding: 5px 10px" @click="newTab">+ 新标签</button>
    </div>

    <div class="term-shell">
      <div
        v-for="t in tabs" :key="t.id"
        v-show="t.id === (active && active.id)"
        class="term-host"
        :ref="(el) => setHost(t, el)"
      ></div>
      <div v-if="active && active.status === 'closed'" class="term-overlay">
        <div style="margin-bottom: 10px; color: var(--muted)">连接已断开</div>
        <button class="btn primary" @click="connect(active)">重新连接</button>
      </div>
    </div>

    <div class="keybar">
      <button
        v-for="k in keys" :key="k.label"
        :class="['key', { 'hide-mobile': k.hideMobile, on: k.ctrl && ctrlOn }]"
        @click="pressKey(k)"
      >{{ k.label }}</button>
    </div>
    <div class="term-status">
      <span>root@{{ hostname }}</span><span>UTF-8</span>
      <span :style="{ color: active && active.status === 'open' ? 'var(--green)' : active && active.status === 'closed' ? 'var(--red)' : 'var(--yellow)' }">{{ statusText }}</span>
      <span class="mono">{{ sizeText }}</span>
    </div>
  </section>
</template>
