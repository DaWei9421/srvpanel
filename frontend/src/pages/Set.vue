<script setup>
import { ref, computed, onMounted, onActivated, onBeforeUnmount, inject, watch } from 'vue'
import { api, post } from '../api'
import { store, refreshOverview } from '../store'

const toast = inject('toast')
const settings = ref(null)
const proxy = ref(null)
const busy = ref('')
const pwd = ref(null)
let timer = null

async function loadSettings() {
  try { settings.value = await api('/api/settings') } catch (e) {}
}
async function loadProxy() {
  try { proxy.value = await api('/api/proxy/status') } catch (e) {}
}

/* 代理操作 */
async function togglePower() {
  if (!proxy.value || busy.value) return
  busy.value = 'power'
  try {
    const r = await post('/api/proxy/power', { on: !proxy.value.running })
    toast(r.running ? '代理已启动' : '代理已停止', 'ok')
  } catch (e) { toast(e.message, 'err') } finally {
    busy.value = ''
    await loadProxy(); await refreshOverview()
  }
}
async function toggleAutostart() {
  if (!proxy.value || busy.value) return
  busy.value = 'auto'
  try {
    const r = await post('/api/proxy/autostart', { on: !proxy.value.autostart })
    toast(r.autostart ? '已设置开机自启' : '已关闭开机自启', 'ok')
  } catch (e) { toast(e.message, 'err') } finally {
    busy.value = ''
    await loadProxy()
  }
}
async function toggleAutoDirect() {
  if (!proxy.value || busy.value) return
  busy.value = 'ad'
  try {
    const r = await post('/api/proxy/settings', { on: !proxy.value.auto_direct })
    toast(r.auto_direct ? '故障自动回直连已开启' : '故障自动回直连已关闭', 'ok')
  } catch (e) { toast(e.message, 'err') } finally {
    busy.value = ''
    await loadProxy(); await refreshOverview()
  }
}
async function onSelect(e) {
  const node = e.target.value
  if (!node) return
  try {
    await post('/api/proxy/select', { node })
    toast('已切换：' + (node === 'PROXY' ? '自动选路' : node === 'DIRECT' ? '直连' : node), 'ok')
  } catch (err) { toast(err.message, 'err') }
  await loadProxy(); await refreshOverview()
}
async function repairConfig() {
  if (busy.value) return
  busy.value = 'repair'
  try {
    const r = await post('/api/proxy/config/repair')
    toast(r.applied ? '策略组已重写并热加载' : '策略组已重写（服务未运行，下次启动生效）', 'ok')
  } catch (e) { toast(e.message, 'err') } finally {
    busy.value = ''
    await loadProxy()
  }
}
async function delayTest() {
  if (busy.value) return
  busy.value = 'delay'
  try {
    const r = await api('/api/proxy/delaytest')
    const ok = Object.values(r.delays || {}).filter((v) => v > 0)
    const best = ok.length ? Math.min(...ok) : 0
    toast(`测速完成：${ok.length} 个可用节点，最低 ${best} ms`, 'ok')
  } catch (e) { toast(e.message, 'err') } finally {
    busy.value = ''
    await loadProxy()
  }
}

const selValue = computed(() => {
  const p = proxy.value
  if (!p || !p.running) return ''
  return p.current || 'PROXY'
})
const egressText = computed(() => {
  const e = proxy.value?.egress
  if (!e || !e.ip) return '尚未检测'
  const loc = [e.country, e.region && e.region !== e.country ? e.region : '', e.city].filter(Boolean).join(' ')
  return `${e.ip} · ${loc} · ${e.isp || ''}（${e.via === 'direct' ? '直连' : '代理'}）`
})

/* 修改密码 */
function openPwd() {
  pwd.value = { old: '', new: '', confirm: '', busy: false }
}
async function submitPwd() {
  const p = pwd.value
  if (!p) return
  if (p.new.length < 8) { toast('新密码至少 8 位', 'err'); return }
  if (p.new !== p.confirm) { toast('两次输入的新密码不一致', 'err'); return }
  p.busy = true
  try {
    await post('/api/password', { old: p.old, new: p.new })
    toast('密码已修改，下次登录使用新密码', 'ok')
    pwd.value = null
  } catch (e) {
    toast(e.message, 'err')
    p.busy = false
  }
}

function startTimers() {
  clearInterval(timer)
  timer = setInterval(() => { loadProxy(); loadSettings() }, 5000)
}
onMounted(() => { loadSettings(); loadProxy(); startTimers() })
onActivated(() => { loadSettings(); loadProxy(); startTimers() })
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <section class="grid">
    <div class="set-grid">
      <div class="card">
        <div class="card-head"><span class="card-title">账号与安全</span></div>
        <div class="set-item">
          <div><div class="t">面板账号</div><div class="d">{{ settings?.user || '-' }} · 独立于系统账号</div></div>
          <button class="btn" @click="openPwd">修改密码</button>
        </div>
        <div class="set-item">
          <div><div class="t">登录保护</div><div class="d">失败 5 次锁定 5 分钟 · 会话 12 小时过期</div></div>
          <span class="pill ok"><i class="dot ok"></i>已开启</span>
        </div>
        <div class="set-item">
          <div><div class="t">HTTPS（自签证书）</div><div class="d">内网加密，避免密码明文</div></div>
          <span class="pill off">未启用</span>
        </div>
        <div class="set-item" v-if="settings">
          <div><div class="t">当前客户端</div><div class="d">来自白名单网段内</div></div>
          <span class="pill mono">{{ settings.client_ip }}</span>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><span class="card-title">代理（mihomo）</span><span class="card-note">/etc/mihomo/config.yaml</span></div>
        <div class="set-item">
          <div><div class="t">代理开关</div><div class="d">{{ proxy?.running ? '运行中 · mixed 127.0.0.1:7890' : '已停止 · 停止时本机不走代理' }}</div></div>
          <button class="switch" :class="{ on: !!proxy?.running }" role="switch" :aria-checked="!!proxy?.running" :disabled="busy === 'power'" @click="togglePower"><span class="knob"></span></button>
        </div>
        <div class="set-item">
          <div><div class="t">开机自启</div><div class="d">systemctl enable mihomo</div></div>
          <button class="switch" :class="{ on: !!proxy?.autostart }" role="switch" :aria-checked="!!proxy?.autostart" :disabled="busy === 'auto'" @click="toggleAutostart"><span class="knob"></span></button>
        </div>
        <div class="set-item">
          <div><div class="t">当前选路</div><div class="d">共 {{ proxy?.nodes?.length || 0 }} 个节点 · 自动测速选路</div></div>
          <select class="select" :value="selValue" :disabled="!proxy?.running" @change="onSelect">
            <option v-if="!proxy?.running" value="">代理未运行</option>
            <template v-else>
              <option value="PROXY">自动选路（推荐{{ proxy?.auto?.now ? ' · ' + proxy.auto.now : '' }}）</option>
              <option value="AUTO">AUTO 自动测速组</option>
              <option value="DIRECT">DIRECT 直连</option>
              <option v-for="n in proxy.nodes" :key="n.name" :value="n.name">{{ n.name }}{{ n.delay ? ' (' + n.delay + 'ms)' : '' }}</option>
            </template>
          </select>
        </div>
        <div class="set-item">
          <div><div class="t">故障自动回直连</div><div class="d">探活连续 2 次失败自动切 DIRECT，恢复后切回自动选路</div></div>
          <button class="switch" :class="{ on: !!proxy?.auto_direct }" role="switch" :aria-checked="!!proxy?.auto_direct" :disabled="busy === 'ad'" @click="toggleAutoDirect"><span class="knob"></span></button>
        </div>
        <div class="set-item">
          <div><div class="t">探活状态</div><div class="d">每 30 秒经代理访问 generate_204（超时 3s）</div></div>
          <span v-if="proxy?.probe?.ok === true" class="pill ok"><i class="dot ok"></i>正常 {{ proxy.probe.latency }} ms</span>
          <span v-else-if="proxy?.probe?.ok === false" class="pill red"><i class="dot bad"></i>失败 ×{{ proxy.probe.fails }}</span>
          <span v-else class="pill off"><i class="dot idle"></i>{{ proxy?.running ? '检测中' : '未运行' }}</span>
        </div>
        <div class="set-item">
          <div><div class="t">出口 IP / 地区</div><div class="d mono" style="word-break: break-all">{{ egressText }}</div></div>
          <button class="btn" :disabled="busy === 'repair'" @click="repairConfig">修复策略组</button>
        </div>
        <div class="set-item">
          <div><div class="t">节点测速</div><div class="d">对 AUTO 组全部节点批量测延迟</div></div>
          <button class="btn" :disabled="!proxy?.running || busy === 'delay'" @click="delayTest">{{ busy === 'delay' ? '测速中…' : '立即测速' }}</button>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><span class="card-title">访问控制</span></div>
        <div class="set-item">
          <div><div class="t">访问来源</div><div class="d">仅允许内网白名单，其余 403</div></div>
          <span class="pill ok"><i class="dot ok"></i>{{ (settings?.allowed_nets || []).join(' / ') || '加载中' }}</span>
        </div>
        <div class="set-item">
          <div><div class="t">监听端口</div><div class="d">srvpanel.service :{{ settings?.port || 8090 }}</div></div>
          <span class="pill mono">{{ settings?.port || 8090 }}</span>
        </div>
        <div class="set-item">
          <div><div class="t">终端身份</div><div class="d">Web SSH 直接进 root</div></div>
          <span class="pill mono">root</span>
        </div>
        <div class="set-item">
          <div><div class="t">代理自动切换</div><div class="d">故障回直连 {{ proxy?.auto_direct ? '已开启' : '已关闭' }}</div></div>
          <span :class="['pill', proxy?.auto_direct ? 'ok' : 'off']"><i :class="['dot', proxy?.auto_direct ? 'ok' : 'idle']"></i>{{ proxy?.auto_direct ? '开启' : '关闭' }}</span>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><span class="card-title">代理事件记录</span><span class="card-note">最近 10 条</span></div>
        <div v-if="!proxy?.events?.length" style="color: var(--dim); font-size: 12px; padding: 6px 0">暂无事件</div>
        <div v-for="e in (proxy?.events || []).slice(0, 10)" :key="e.id" class="event-row">
          <span class="mono" style="color: var(--dim)">{{ e.ts }}</span>
          <span :class="['pill', e.level === 'ok' ? 'ok' : e.level === 'fail' ? 'red' : e.level === 'warn' ? 'warn' : 'off']">{{ e.event }}</span>
          <span style="color: var(--muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis">{{ e.detail }}</span>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-head"><span class="card-title">操作审计</span><span class="card-note">最近 20 条（MySQL 持久化）</span></div>
      <div style="overflow-x: auto">
        <table class="table">
          <thead><tr><th>时间</th><th>账号</th><th>来源</th><th>模块</th><th>操作</th><th class="hide-mobile">目标</th></tr></thead>
          <tbody>
            <tr v-for="(a, i) in (settings?.audit || [])" :key="i">
              <td class="num">{{ a.ts }}</td>
              <td class="num">{{ a.user }}</td>
              <td class="num">{{ a.ip }}</td>
              <td class="num">{{ a.module }}</td>
              <td class="num">{{ a.action }}</td>
              <td class="num hide-mobile" style="max-width: 360px; overflow: hidden; text-overflow: ellipsis">{{ a.target }}</td>
            </tr>
            <tr v-if="!settings?.audit?.length"><td colspan="6" style="color: var(--dim)">暂无记录</td></tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="card" style="text-align: center; color: var(--dim); font-size: 12px; padding: 14px">
      srvpanel · FastAPI + Vue 3 · 数据实时采自本机（{{ settings?.host?.hostname || 'david-Linux' }}）· 仅内网可访问
    </div>

    <!-- 修改密码弹窗 -->
    <div v-if="pwd" class="modal-mask" @click.self="pwd = null">
      <form class="modal" @submit.prevent="submitPwd">
        <div class="modal-head">修改登录密码<button type="button" class="modal-x" @click="pwd = null">×</button></div>
        <div class="modal-body">
          <label class="field"><span>原密码</span><input v-model="pwd.old" class="input" type="password" autocomplete="current-password" /></label>
          <label class="field"><span>新密码（至少 8 位）</span><input v-model="pwd.new" class="input" type="password" autocomplete="new-password" /></label>
          <label class="field"><span>确认新密码</span><input v-model="pwd.confirm" class="input" type="password" autocomplete="new-password" /></label>
        </div>
        <div class="modal-foot">
          <button type="button" class="btn" @click="pwd = null">取消</button>
          <button type="submit" class="btn primary" :disabled="pwd.busy">{{ pwd.busy ? '提交中…' : '确认修改' }}</button>
        </div>
      </form>
    </div>
  </section>
</template>
