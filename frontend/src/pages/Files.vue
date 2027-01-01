<script setup>
import { ref, computed, onMounted, inject, nextTick } from 'vue'
import { api, post, fmtSize } from '../api'
import { store } from '../store'

const toast = inject('toast')
const path = ref('/root')
const data = ref(null)
const loading = ref(false)
const rows = computed(() => data.value?.entries || [])
const crumbs = computed(() => {
  const parts = path.value.split('/').filter(Boolean)
  const out = [{ label: '/', path: '/' }]
  let acc = ''
  for (const p of parts) {
    acc += '/' + p
    out.push({ label: p, path: acc })
  }
  return out
})
const diskUsage = computed(() => data.value?.usage || null)

async function load(p = path.value) {
  loading.value = true
  try {
    data.value = await api('/api/files?path=' + encodeURIComponent(p))
    path.value = data.value.path
  } catch (e) {
    toast(e.message, 'err')
    if (!data.value) {
      try { data.value = await api('/api/files?path=/'); path.value = '/' } catch (e2) {}
    }
  } finally {
    loading.value = false
  }
}
function enter(entry) {
  if (entry.type === 'dir') load(entry.path)
  else if (entry.is_text) openEditor(entry)
  else download(entry)
}

/* ---------- 提示输入框 ---------- */
const prompt = ref(null)
function ask(title, label, value, cb, placeholder = '') {
  prompt.value = { title, label, value: value || '', cb, placeholder }
  nextTick(() => document.getElementById('prompt-input')?.focus())
}
function submitPrompt() {
  const p = prompt.value
  if (!p) return
  const v = p.value.trim()
  if (!v) { toast('不能为空', 'err'); return }
  p.cb(v)
  prompt.value = null
}
function askMkdir() {
  ask('新建文件夹', '文件夹名称', '', async (name) => {
    try { await post('/api/files/mkdir', { path: path.value, name }); toast('已创建 ' + name, 'ok'); await load() } catch (e) { toast(e.message, 'err') }
  }, '例如 backups')
}
function askRename(entry) {
  ask('重命名', entry.name, entry.name, async (name) => {
    if (name === entry.name) return
    try { await post('/api/files/rename', { path: entry.path, new_name: name }); toast('已重命名', 'ok'); await load() } catch (e) { toast(e.message, 'err') }
  })
}
function askChmod(entry) {
  ask('修改权限 (' + entry.name + ')', '八进制权限，如 755 / 644', entry.mode || '644', async (mode) => {
    try { await post('/api/files/chmod', { path: entry.path, mode }); toast('权限已修改为 ' + mode, 'ok'); await load() } catch (e) { toast(e.message, 'err') }
  })
}

/* ---------- 删除确认 ---------- */
const confirmBox = ref(null)
function askDelete(entry) {
  confirmBox.value = {
    title: '确认删除',
    text: `${entry.type === 'dir' ? '目录（含全部内容）' : '文件'}：${entry.path}`,
    extra: '此操作不可撤销，将直接执行 rm -rf。',
    cb: async () => {
      try {
        const r = await post('/api/files/delete', { paths: [entry.path], recursive: true })
        if (r.ok) toast('已删除 ' + entry.name, 'ok')
        else toast(r.results?.[0]?.err || '删除失败', 'err')
        await load()
      } catch (e) { toast(e.message, 'err') }
    },
  }
}
async function runConfirm() {
  const c = confirmBox.value
  confirmBox.value = null
  if (c) await c.cb()
}

/* ---------- 编辑 ---------- */
const editor = ref(null)
async function openEditor(entry) {
  editor.value = { path: entry.path, name: entry.name, content: '', loading: true, binary: false, saving: false }
  try {
    const r = await api('/api/files/read?path=' + encodeURIComponent(entry.path))
    editor.value.binary = !!r.binary
    editor.value.content = r.content || ''
  } catch (e) {
    toast(e.message, 'err')
    editor.value = null
  } finally {
    if (editor.value) editor.value.loading = false
  }
}
async function saveEditor() {
  if (!editor.value || editor.value.saving) return
  editor.value.saving = true
  try {
    await post('/api/files/write', { path: editor.value.path, content: editor.value.content })
    toast('已保存 ' + editor.value.name, 'ok')
    const p = editor.value.path
    editor.value = null
    await load(path.value)
  } catch (e) {
    toast(e.message, 'err')
    if (editor.value) editor.value.saving = false
  }
}
function askNewFile() {
  ask('新建文件', '文件名称', '', async (name) => {
    try { await post('/api/files/write', { path: path.value.replace(/\/$/, '') + '/' + name, content: '' }); toast('已创建 ' + name, 'ok'); await load() } catch (e) { toast(e.message, 'err') }
  }, '例如 notes.txt')
}

/* ---------- 下载 ---------- */
function download(entry) {
  const a = document.createElement('a')
  a.href = '/api/files/download?path=' + encodeURIComponent(entry.path)
  a.download = entry.name
  document.body.appendChild(a)
  a.click()
  a.remove()
}

/* ---------- 上传 ---------- */
const fileInput = ref(null)
const uploads = ref([])
function pickFiles() { fileInput.value?.click() }
async function onFilesPicked(e) {
  const files = Array.from(e.target.files || [])
  e.target.value = ''
  for (const f of files) uploadOne(f)
}
function uploadOne(file) {
  const job = { id: 'u' + Date.now() + Math.random().toString(36).slice(2, 6), name: file.name, total: file.size, loaded: 0, done: false, err: '' }
  uploads.value.push(job)
  const form = new FormData()
  form.append('path', path.value)
  form.append('overwrite', 'true')
  form.append('file', file, file.name)
  const xhr = new XMLHttpRequest()
  xhr.open('POST', '/api/files/upload')
  xhr.upload.onprogress = (ev) => { if (ev.lengthComputable) job.loaded = ev.loaded }
  xhr.onload = async () => {
    if (xhr.status >= 200 && xhr.status < 300) {
      job.done = true
      job.loaded = job.total
      toast('上传完成 ' + file.name, 'ok')
      await load()
      setTimeout(() => { uploads.value = uploads.value.filter((u) => u !== job) }, 4000)
    } else {
      let msg = '上传失败'
      try { msg = JSON.parse(xhr.responseText).detail || msg } catch (_) {}
      job.err = msg
      toast(file.name + '：' + msg, 'err')
    }
  }
  xhr.onerror = () => { job.err = '网络错误'; toast(file.name + ' 上传失败', 'err') }
  xhr.send(form)
}
function pct(u) { return u.total ? Math.round(u.loaded / u.total * 100) : 0 }

onMounted(() => load('/root'))
</script>

<template>
  <section class="grid">
    <div class="card">
      <div class="toolbar" style="justify-content: space-between; margin-bottom: 12px">
        <div class="crumbs">
          <template v-for="(c, i) in crumbs" :key="c.path">
            <span v-if="i > 0" class="sep">›</span>
            <b v-if="i === crumbs.length - 1">{{ c.label }}</b>
            <a v-else href="javascript:;" @click="load(c.path)">{{ c.label }}</a>
          </template>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap">
          <button class="btn" @click="askNewFile">新建文件</button>
          <button class="btn" @click="askMkdir">新建文件夹</button>
          <button class="btn" @click="load(path)">刷新</button>
          <button class="btn primary" @click="pickFiles">上传文件</button>
          <input ref="fileInput" type="file" multiple style="display: none" @change="onFilesPicked" />
        </div>
      </div>
      <div style="overflow-x: auto">
        <table class="table">
          <thead>
            <tr><th>名称</th><th class="right">大小</th><th class="hide-mobile">修改时间</th><th class="hide-mobile">权限</th><th class="right">操作</th></tr>
          </thead>
          <tbody>
            <tr v-if="loading && !rows.length"><td colspan="5" style="color: var(--dim)">加载中…</td></tr>
            <tr v-if="!loading && !rows.length"><td colspan="5" style="color: var(--dim)">空目录</td></tr>
            <tr v-for="f in rows" :key="f.path">
              <td>
                <div class="file-name">
                  <span :class="['file-ico', f.type === 'dir' ? 'dir' : f.is_text ? (f.name.endsWith('.md') ? 'md' : 'txt') : 'bin']">
                    {{ f.type === 'dir' ? 'DIR' : (f.name.includes('.') ? f.name.split('.').pop().toUpperCase().slice(0, 3) : 'BIN') }}
                  </span>
                  <a href="javascript:;" class="file-link" @click="enter(f)">{{ f.name }}</a>
                </div>
              </td>
              <td class="num right">{{ f.type === 'dir' ? '-' : fmtSize(f.size) }}</td>
              <td class="num hide-mobile">{{ f.mtime }}</td>
              <td class="num hide-mobile">{{ f.mode }}</td>
              <td>
                <div class="ops">
                  <button v-if="f.type !== 'dir' && f.is_text" class="op txt" @click="openEditor(f)">编辑</button>
                  <button v-if="f.type !== 'dir'" class="op" @click="download(f)">下载</button>
                  <button class="op" @click="askRename(f)">重命名</button>
                  <button class="op" @click="askChmod(f)">权限</button>
                  <button class="op danger" @click="askDelete(f)">删除</button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="row-half">
      <div class="card">
        <div class="card-head"><span class="card-title">磁盘空间</span><span class="card-note">当前分区</span></div>
        <div class="disk-bars">
          <div v-if="diskUsage">
            <div class="stat-label"><span class="mono">{{ path }}</span><span class="mono">{{ diskUsage.used }}G / {{ diskUsage.total }}G ({{ diskUsage.pct }}%)</span></div>
            <div class="stat-bar"><i :class="diskUsage.pct > 80 ? 'orange' : 'yellow'" :style="{ width: diskUsage.pct + '%' }"></i></div>
          </div>
          <div v-for="d in (store.overview?.disks || [])" :key="d.mount">
            <div class="stat-label"><span class="mono">{{ d.mount }} <em style="opacity: .6; font-style: normal">{{ d.device }}</em></span><span class="mono">{{ d.used }}G / {{ d.total }}G ({{ d.pct }}%)</span></div>
            <div class="stat-bar"><i :class="d.pct > 80 ? 'orange' : 'yellow'" :style="{ width: d.pct + '%' }"></i></div>
          </div>
        </div>
      </div>
      <div class="card">
        <div class="card-head"><span class="card-title">传输队列</span><span class="card-note">上传</span></div>
        <div v-if="!uploads.length" style="color: var(--dim); font-size: 12px; line-height: 1.8;">
          暂无上传任务。点击「上传文件」选择文件；支持多选，大文件自动分块传输，手机端可用。
        </div>
        <div v-for="u in uploads" :key="u.id" style="margin-bottom: 10px">
          <div class="stat-label">
            <span class="mono">{{ u.name }} <em style="opacity:.6; font-style:normal">{{ fmtSize(u.total) }}</em></span>
            <span class="mono">{{ u.err ? u.err : u.done ? '完成' : pct(u) + '%' }}</span>
          </div>
          <div class="stat-bar"><i :class="u.err ? 'orange' : 'green'" :style="{ width: (u.err ? 100 : pct(u)) + '%' }"></i></div>
        </div>
      </div>
    </div>

    <!-- 输入弹窗 -->
    <div v-if="prompt" class="modal-mask" @click.self="prompt = null">
      <form class="modal" @submit.prevent="submitPrompt">
        <div class="modal-head">{{ prompt.title }}<button type="button" class="modal-x" @click="prompt = null">×</button></div>
        <div class="modal-body">
          <label class="field">
            <span>{{ prompt.label }}</span>
            <input id="prompt-input" v-model="prompt.value" class="input" :placeholder="prompt.placeholder" />
          </label>
        </div>
        <div class="modal-foot">
          <button type="button" class="btn" @click="prompt = null">取消</button>
          <button type="submit" class="btn primary">确定</button>
        </div>
      </form>
    </div>

    <!-- 确认弹窗 -->
    <div v-if="confirmBox" class="modal-mask" @click.self="confirmBox = null">
      <div class="modal">
        <div class="modal-head">{{ confirmBox.title }}<button class="modal-x" @click="confirmBox = null">×</button></div>
        <div class="modal-body">
          <div class="mono" style="word-break: break-all">{{ confirmBox.text }}</div>
          <div style="color: var(--red); font-size: 12px; margin-top: 8px">{{ confirmBox.extra }}</div>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="confirmBox = null">取消</button>
          <button class="btn danger" @click="runConfirm">确认删除</button>
        </div>
      </div>
    </div>

    <!-- 编辑器 -->
    <div v-if="editor" class="modal-mask" @click.self="editor = null">
      <div class="modal modal-wide">
        <div class="modal-head">
          <span class="mono" style="overflow: hidden; text-overflow: ellipsis">{{ editor.path }}</span>
          <button class="modal-x" @click="editor = null">×</button>
        </div>
        <div class="modal-body" style="padding-bottom: 4px">
          <div v-if="editor.loading" style="color: var(--dim)">读取中…</div>
          <div v-else-if="editor.binary" style="color: var(--yellow)">二进制文件，无法在面板内编辑，请下载后处理。</div>
          <textarea v-else v-model="editor.content" class="textarea" spellcheck="false"></textarea>
        </div>
        <div class="modal-foot">
          <span style="margin-right: auto; color: var(--dim); font-size: 12px">修改会以 root 身份直接写入磁盘</span>
          <button class="btn" @click="editor = null">关闭</button>
          <button v-if="!editor.binary" class="btn primary" :disabled="editor.saving || editor.loading" @click="saveEditor">{{ editor.saving ? '保存中…' : '保存' }}</button>
        </div>
      </div>
    </div>
  </section>
</template>
