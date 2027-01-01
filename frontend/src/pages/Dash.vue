<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick, inject } from 'vue'
import * as echarts from 'echarts'
import { post } from '../api'
import { store, refreshOverview } from '../store'

const toast = inject('toast')
const ov = computed(() => store.overview)
const stats = computed(() => ov.value?.stats || {})
const host = computed(() => ov.value?.host || {})
const proxy = computed(() => ov.value?.proxy || { running: false, nodes: [], probe: {}, events: [] })
const cores = computed(() => ov.value?.cores || [])
const procs = computed(() => ov.value?.procs || [])
const services = computed(() => (ov.value?.services || []).map((s) => ({ ...s, short: s.name.replace(/\.service$/, '') })))
const proxyBusy = ref(false)

/* ---------- 图表 ---------- */
const cpuEl = ref(null)
const netEl = ref(null)
const memEl = ref(null)
let cpuChart = null
let netChart = null
let memChart = null

function gradient(color) {
  return new echarts.graphic.LinearGradient(0, 0, 0, 1, [
    { offset: 0, color: color + '55' }, { offset: 1, color: color + '00' },
  ])
}

const tooltip = { trigger: 'axis', backgroundColor: '#111a25', borderColor: '#24405c', textStyle: { color: '#e7eef7', fontSize: 12 } }
const axisLabel = { color: '#5f7590', fontSize: 10 }
const splitLine = { lineStyle: { color: 'rgba(34,54,75,0.5)' } }

function initCharts() {
  if (!cpuEl.value || cpuChart) return
  cpuChart = echarts.init(cpuEl.value)
  cpuChart.setOption({
    grid: { left: 34, right: 10, top: 16, bottom: 22 }, tooltip,
    xAxis: { type: 'category', boundaryGap: false, data: [], axisLine: { lineStyle: { color: '#22364b' } }, axisLabel: { ...axisLabel, interval: 14 }, axisTick: { show: false } },
    yAxis: { type: 'value', max: 100, splitNumber: 3, axisLabel, splitLine },
    color: ['#38bdf8', '#818cf8'],
    series: [
      { name: 'CPU %', type: 'line', smooth: true, symbol: 'none', data: [], lineStyle: { width: 2 }, areaStyle: { color: gradient('#38bdf8') } },
      { name: '内存 %', type: 'line', smooth: true, symbol: 'none', data: [], lineStyle: { width: 1.6, type: 'dashed' } },
    ],
  })
  netChart = echarts.init(netEl.value)
  netChart.setOption({
    grid: { left: 44, right: 10, top: 16, bottom: 22 }, tooltip,
    xAxis: { type: 'category', boundaryGap: false, data: [], axisLine: { lineStyle: { color: '#22364b' } }, axisLabel: { ...axisLabel, interval: 14 }, axisTick: { show: false } },
    yAxis: { type: 'value', splitNumber: 3, axisLabel: { ...axisLabel, formatter: '{value} M/s' }, splitLine },
    color: ['#34d399', '#fb923c'],
    series: [
      { name: '下行', type: 'line', smooth: true, symbol: 'none', data: [], lineStyle: { width: 2 }, areaStyle: { color: gradient('#34d399') } },
      { name: '上行', type: 'line', smooth: true, symbol: 'none', data: [], lineStyle: { width: 2 }, areaStyle: { color: gradient('#fb923c') } },
    ],
  })
  memChart = echarts.init(memEl.value)
  memChart.setOption({
    series: [{
      type: 'pie', radius: ['68%', '88%'], center: ['50%', '50%'], silent: true,
      label: { show: false }, labelLine: { show: false },
      data: [
        { value: 0, itemStyle: { color: '#38bdf8' } },
        { value: 1, itemStyle: { color: '#1e2c3d' } },
      ],
    }],
  })
  applySeries()
}

function applySeries() {
  const s = ov.value?.series
  if (!cpuChart || !s) return
  const x = { data: s.times, axisLabel: { ...axisLabel, interval: Math.max(0, Math.floor(s.times.length / 7)) } }
  cpuChart.setOption({ xAxis: x, series: [{ data: s.cpu }, { data: s.mem }] })
  netChart.setOption({ xAxis: x, series: [{ data: s.rx }, { data: s.tx }] })
  const st = stats.value
  const used = Number(st.memUsed || 0)
  const total = Number(st.memTotal || 1)
  memChart.setOption({ series: [{ data: [{ value: used }, { value: Math.max(0, total - used) }] }] })
}

function onResize() {
  cpuChart?.resize(); netChart?.resize(); memChart?.resize()
}

watch(ov, () => applySeries())
watch(proxy, () => {}, { deep: true })

onMounted(async () => {
  await nextTick()
  initCharts()
  window.addEventListener('resize', onResize)
})
onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  cpuChart?.dispose(); netChart?.dispose(); memChart?.dispose()
  cpuChart = netChart = memChart = null
})

/* ---------- 代理交互 ---------- */
const selValue = computed(() => {
  const p = proxy.value
  if (!p.running) return ''
  return p.current || 'PROXY'
})
const probeText = computed(() => {
  const pr = proxy.value.probe || {}
  if (!proxy.value.running) return '探活未启动'
  if (pr.ok === true) return `探活正常 ${pr.latency ?? '-'} ms`
  if (pr.ok === false) return `探活失败 ×${pr.fails}`
  return '探活检测中…'
})
const probeDot = computed(() => {
  const pr = proxy.value.probe || {}
  if (!proxy.value.running) return 'idle'
  if (pr.ok === true) return 'ok'
  if (pr.ok === false) return 'bad'
  return 'warn'
})
const egressText = computed(() => {
  const e = proxy.value.egress
  if (!e || !e.ip) return '出口未检测'
  const loc = [e.country, e.region && e.region !== e.country ? e.region : '', e.city].filter(Boolean).join(' ')
  return `${e.via === 'direct' ? '直连' : '代理'}出口 ${e.ip} · ${loc}`
})

async function toggleProxy() {
  if (proxyBusy.value) return
  proxyBusy.value = true
  try {
    const r = await post('/api/proxy/power', { on: !proxy.value.running })
    toast(r.running ? '代理已启动' : '代理已停止', 'ok')
    await refreshOverview()
  } catch (e) {
    toast(e.message, 'err')
  } finally {
    proxyBusy.value = false
  }
}

async function onSelect(e) {
  const node = e.target.value
  if (!node) return
  try {
    await post('/api/proxy/select', { node })
    toast('已切换：' + (node === 'PROXY' ? '自动选路' : node === 'DIRECT' ? '直连' : node), 'ok')
  } catch (err) {
    toast(err.message, 'err')
  }
  await refreshOverview()
}
</script>

<template>
  <section class="grid">
    <!-- 指标卡 -->
    <div class="stat-row">
      <div class="card">
        <div class="stat-label"><span>CPU 使用率</span><span class="mono">{{ stats.freq || '-' }} GHz</span></div>
        <div class="stat-value">{{ stats.cpu ?? '-' }}<small>%</small></div>
        <div class="stat-sub">{{ host.cores || '-' }} 核 · {{ (host.cpu_model || '').slice(0, 22) }}</div>
        <div class="stat-bar"><i :style="{ width: (stats.cpu || 0) + '%' }"></i></div>
      </div>
      <div class="card">
        <div class="stat-label"><span>内存</span><span class="mono">{{ stats.memPct ?? '-' }}%</span></div>
        <div class="stat-value">{{ stats.memUsed ?? '-' }}<small>/ {{ stats.memTotal ?? '-' }} GiB</small></div>
        <div class="stat-sub">可用 {{ stats.memAvail ?? '-' }} GiB</div>
        <div class="stat-bar"><i class="green" :style="{ width: (stats.memPct || 0) + '%' }"></i></div>
      </div>
      <div class="card">
        <div class="stat-label"><span>Swap</span><span class="mono">{{ stats.swapPct ?? '-' }}%</span></div>
        <div class="stat-value">{{ stats.swapUsed ?? '-' }}<small>/ {{ stats.swapTotal ?? '-' }} GiB</small></div>
        <div class="stat-sub">{{ (stats.swapUsed || 0) > 0 ? '已启用交换' : '未使用' }}</div>
        <div class="stat-bar"><i class="purple" :style="{ width: (stats.swapPct || 0) + '%' }"></i></div>
      </div>
      <div class="card">
        <div class="stat-label"><span>磁盘 /</span><span class="mono">{{ stats.diskPct ?? '-' }}%</span></div>
        <div class="stat-value">{{ stats.diskUsed ?? '-' }}<small>/ {{ stats.diskTotal ?? '-' }} G</small></div>
        <div class="stat-sub">可用 {{ ((stats.diskTotal || 0) - (stats.diskUsed || 0)).toFixed(1) }} G</div>
        <div class="stat-bar"><i class="yellow" :style="{ width: (stats.diskPct || 0) + '%' }"></i></div>
      </div>
      <div class="card">
        <div class="stat-label"><span>CPU 温度</span><span class="mono">阈值 80°C</span></div>
        <div class="stat-value">{{ stats.temp ?? '-' }}<small>°C</small></div>
        <div class="stat-sub">硬盘 {{ (stats.diskTemps && stats.diskTemps[0]) ?? '-' }}°C</div>
        <div class="stat-bar"><i class="green" :style="{ width: Math.min(100, (stats.temp || 0) / 80 * 100) + '%' }"></i></div>
      </div>
      <div class="card">
        <div class="stat-label"><span>网络 {{ stats.iface || '' }}</span><span class="mono">{{ stats.procs ?? '-' }} 进程</span></div>
        <div class="stat-value">{{ stats.netRx ?? '-' }}<small>MB/s ↓</small></div>
        <div class="stat-sub">上行 {{ stats.netTx ?? '-' }} MB/s ↑</div>
        <div class="stat-bar"><i class="orange" :style="{ width: Math.min(100, (stats.netRx || 0) * 20) + '%' }"></i></div>
      </div>
    </div>

    <!-- 代理开关 -->
    <div class="card proxy-bar">
      <div class="proxy-left">
        <span class="proxy-ico">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 12a8 8 0 0 1 14-5.3M20 12a8 8 0 0 1-14 5.3"/><path d="M18 3v4h-4M6 21v-4h4"/></svg>
        </span>
        <div>
          <div class="card-title">代理 mihomo</div>
          <div class="proxy-sub mono">{{ proxy.mixed || '127.0.0.1:7890' }} · {{ egressText }}</div>
        </div>
      </div>
      <div class="proxy-mid">
        <span class="chip"><i :class="['dot', proxy.running ? 'ok' : 'idle']"></i>{{ proxy.running ? '运行中' : '已停止' }}</span>
        <span v-if="proxy.running" class="chip"><i :class="['dot', probeDot]"></i>{{ probeText }}</span>
        <span v-if="proxy.probe && proxy.probe.switched" class="chip"><i class="dot warn"></i>已自动回退直连</span>
        <select class="select" :value="selValue" :disabled="proxyBusy" @change="onSelect">
          <option v-if="!proxy.running" value="">代理未运行</option>
          <template v-else>
            <option value="PROXY">自动选路（推荐{{ proxy.auto && proxy.auto.now ? ' · ' + proxy.auto.now : '' }}）</option>
            <option value="AUTO">AUTO 自动测速组</option>
            <option value="DIRECT">DIRECT 直连</option>
            <option v-for="n in proxy.nodes" :key="n.name" :value="n.name">{{ n.name }}{{ n.delay ? ' (' + n.delay + 'ms)' : '' }}</option>
          </template>
        </select>
      </div>
      <button
        class="switch" :class="{ on: proxy.running }"
        role="switch" :aria-checked="!!proxy.running"
        :disabled="proxyBusy"
        @click="toggleProxy"
      ><span class="knob"></span></button>
    </div>

    <!-- 曲线 + 内存环 -->
    <div class="row-2">
      <div class="card">
        <div class="card-head">
          <span class="card-title">CPU / 内存 近 1 小时</span>
          <span class="card-note">2 秒采样</span>
        </div>
        <div class="chart" ref="cpuEl"></div>
      </div>
      <div class="card">
        <div class="card-head">
          <span class="card-title">内存占用</span>
          <span class="card-note">{{ stats.memPct ?? '-' }}%</span>
        </div>
        <div class="chart chart-sm" ref="memEl" style="position: relative"></div>
        <div class="kv-mini">
          <div><span>已用</span><b>{{ stats.memUsed ?? '-' }} GiB</b></div>
          <div><span>缓存 / 可用</span><b>{{ stats.cache ?? '-' }} / {{ stats.memAvail ?? '-' }} GiB</b></div>
        </div>
      </div>
    </div>

    <!-- 网络 + 核心 -->
    <div class="row-2">
      <div class="card">
        <div class="card-head">
          <span class="card-title">网络吞吐</span>
          <span class="card-note">{{ stats.iface || '' }} · MB/s</span>
        </div>
        <div class="chart chart-sm" ref="netEl"></div>
      </div>
      <div class="card">
        <div class="card-head">
          <span class="card-title">核心负载</span>
          <span class="card-note">Load {{ stats.load || '-' }}</span>
        </div>
        <div class="cores">
          <div class="core-row" v-for="(c, i) in cores" :key="i">
            <span class="core-name">cpu{{ i }}</span>
            <div class="core-track"><div class="core-fill" :style="{ width: c + '%' }"></div></div>
            <span class="core-val">{{ c }}%</span>
          </div>
        </div>
        <div class="kv-mini">
          <div><span>运行时长</span><b>{{ host.uptime || '-' }}</b></div>
          <div><span>磁盘 I/O 累计</span><b>{{ stats.diskIo ? stats.diskIo.read + ' / ' + stats.diskIo.write + ' G' : '-' }}</b></div>
        </div>
      </div>
    </div>

    <!-- 进程 + 服务 -->
    <div class="row-half">
      <div class="card">
        <div class="card-head">
          <span class="card-title">进程 TOP</span>
          <span class="card-note">按 CPU 排序</span>
        </div>
        <table class="table">
          <thead><tr><th>PID</th><th>进程</th><th>用户</th><th class="right">CPU</th><th class="right">内存</th></tr></thead>
          <tbody>
            <tr v-for="p in procs" :key="p.pid">
              <td class="num">{{ p.pid }}</td>
              <td>{{ p.name }}</td>
              <td class="num">{{ p.user }}</td>
              <td class="num right">{{ p.cpu }}%</td>
              <td class="num right">{{ p.mem }} MB</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="card">
        <div class="card-head">
          <span class="card-title">关键服务</span>
          <span class="card-note">systemd</span>
        </div>
        <table class="table">
          <thead><tr><th>服务</th><th>状态</th><th class="right hide-mobile">运行</th></tr></thead>
          <tbody>
            <tr v-for="s in services" :key="s.name">
              <td>
                <div class="mono">{{ s.short }}</div>
                <div style="font-size: 11px; color: var(--dim)">{{ s.desc }}</div>
              </td>
              <td>
                <span :class="['pill', s.state === 'active' ? 'ok' : 'off']">
                  <i :class="['dot', s.state === 'active' ? 'ok' : 'idle']"></i>{{ s.state }}
                </span>
              </td>
              <td class="num right hide-mobile">{{ s.uptime }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>
</template>
