<script setup>
import { ref, computed, onMounted, onActivated, onBeforeUnmount, inject } from 'vue'
import { api, post } from '../api'
import { store } from '../store'

const toast = inject('toast')
const services = ref([])
const query = ref('')
const allResults = ref([])
const searching = ref(false)
const busy = ref('')
const logUnit = ref('')
const logText = ref('')
const logLines = ref(120)
const loadingLogs = ref(false)
const syslog = ref('')
let timer = null
let logTimer = null

async function refresh() {
  try {
    if (query.value.trim()) {
      const r = await api('/api/services/all?q=' + encodeURIComponent(query.value.trim()))
      allResults.value = r.services
    } else {
      const r = await api('/api/services')
      services.value = r.services
      allResults.value = []
    }
  } catch (e) { /* 静默，顶部有连接状态 */ }
}
async function refreshSyslog() {
  try {
    const r = await api('/api/logs/syslog?lines=40')
    syslog.value = r.text
  } catch (e) {}
}
async function loadLogs(unit, silent = false) {
  if (!silent) loadingLogs.value = true
  try {
    const r = await api(`/api/logs?unit=${encodeURIComponent(unit)}&lines=${logLines.value}`)
    logText.value = r.text || '（暂无日志输出）'
  } catch (e) {
    logText.value = '读取失败：' + e.message
  } finally {
    loadingLogs.value = false
  }
}
function openLog(unit) {
  logUnit.value = unit
  loadLogs(unit)
}
function closeLog() {
  logUnit.value = ''
  logText.value = ''
}
function setLines(n) {
  logLines.value = n
  if (logUnit.value) loadLogs(logUnit.value)
}

const rows = computed(() => (query.value.trim() ? allResults.value : services.value))
async function doAction(s, act) {
  const name = s.name
  if (busy.value) return
  if (act === 'stop' && ['ssh.socket', 'gdm.service', 'srvpanel.service'].includes(name)) {
    if (!window.confirm(`确定要停止 ${name} 吗？可能影响远程连接或面板自身。`)) return
  }
  busy.value = name + act
  try {
    const r = await post('/api/services/action', { name, action: act })
    toast(`${name} ${act} 成功`, 'ok')
  } catch (e) {
    toast(`${name} ${act} 失败：${e.message}`, 'err')
  } finally {
    busy.value = ''
    await refresh()
  }
}

function startTimers() {
  stopTimers()
  timer = setInterval(() => { refresh(); refreshSyslog() }, 5000)
  logTimer = setInterval(() => { if (logUnit.value) loadLogs(logUnit.value, true) }, 4000)
}
function stopTimers() {
  clearInterval(timer); clearInterval(logTimer); timer = null; logTimer = null
}

onMounted(() => {
  refresh(); refreshSyslog(); startTimers()
})
onActivated(() => { refresh(); refreshSyslog(); startTimers() })
onBeforeUnmount(() => stopTimers())
</script>

<template>
  <section class="grid">
    <div class="card">
      <div class="card-head">
        <span class="card-title">systemd 服务</span>
        <div class="toolbar">
          <input v-model="query" class="input input-sm" placeholder="搜索全部服务，如 mysql / docker" @keyup.enter="refresh" @input="refresh" />
          <span class="card-note">{{ rows.length }} 个</span>
          <button class="btn" style="padding: 5px 10px" @click="refresh">刷新</button>
        </div>
      </div>
      <div style="overflow-x: auto">
        <table class="table">
          <thead><tr><th>服务</th><th class="hide-mobile">说明</th><th>状态</th><th class="hide-mobile">运行</th><th class="right">操作</th></tr></thead>
          <tbody>
            <tr v-for="s in rows" :key="s.name">
              <td class="mono">{{ s.name.replace(/\.service$/, '') }}</td>
              <td class="hide-mobile" style="max-width: 320px; overflow: hidden; text-overflow: ellipsis">{{ s.desc }}</td>
              <td>
                <span :class="['pill', s.state === 'active' ? 'ok' : (s.state === 'failed' ? 'red' : 'off')]">
                  <i :class="['dot', s.state === 'active' ? 'ok' : (s.state === 'failed' ? 'bad' : 'idle')]"></i>{{ s.state }}
                </span>
              </td>
              <td class="num hide-mobile">{{ s.uptime || '-' }}</td>
              <td>
                <div class="ops">
                  <button class="op" :disabled="busy === s.name + 'restart'" @click="doAction(s, 'restart')">重启</button>
                  <button class="op" :disabled="busy === s.name + (s.state === 'active' ? 'stop' : 'start')" @click="doAction(s, s.state === 'active' ? 'stop' : 'start')">{{ s.state === 'active' ? '停止' : '启动' }}</button>
                  <button class="op txt" @click="openLog(s.name)">日志</button>
                </div>
              </td>
            </tr>
            <tr v-if="!rows.length"><td colspan="5" style="color: var(--dim)">无匹配服务</td></tr>
          </tbody>
        </table>
      </div>
    </div>

    <div v-if="logUnit" class="card">
      <div class="card-head">
        <span class="card-title">日志 · <span class="mono">{{ logUnit }}</span></span>
        <div class="toolbar">
          <select class="select" :value="logLines" @change="setLines(+$event.target.value)">
            <option :value="60">60 行</option>
            <option :value="120">120 行</option>
            <option :value="300">300 行</option>
          </select>
          <button class="btn" style="padding: 5px 10px" @click="loadLogs(logUnit)">刷新</button>
          <button class="btn" style="padding: 5px 10px" @click="closeLog">关闭</button>
        </div>
      </div>
      <pre class="logbox">{{ loadingLogs ? '读取中…' : logText }}</pre>
    </div>

    <div class="card">
      <div class="card-head"><span class="card-title">syslog 最近输出</span><span class="card-note">/var/log/syslog</span></div>
      <pre class="logbox logbox-sm">{{ syslog || '加载中…' }}</pre>
    </div>
  </section>
</template>
