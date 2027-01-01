<script setup>
import { ref } from 'vue'
import { post } from '../api'

const emit = defineEmits(['done'])
const username = ref('webadmin')
const password = ref('')
const err = ref('')
const busy = ref(false)

async function submit() {
  if (!username.value || !password.value) {
    err.value = '请输入账号和密码'
    return
  }
  busy.value = true
  err.value = ''
  try {
    const r = await post('/api/login', { username: username.value.trim(), password: password.value })
    emit('done', r.user)
  } catch (e) {
    err.value = e.message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="login-wrap">
    <form class="login-card" @submit.prevent="submit">
      <div class="login-brand">
        <span class="brand-dot"></span>
        <div>
          <div class="brand-name">001 号服务器</div>
          <div class="brand-sub">运维面板 · 内网访问</div>
        </div>
      </div>
      <label class="field">
        <span>账号</span>
        <input v-model="username" class="input" autocomplete="username" placeholder="webadmin" />
      </label>
      <label class="field">
        <span>密码</span>
        <input v-model="password" class="input" type="password" autocomplete="current-password" placeholder="请输入密码" autofocus />
      </label>
      <div v-if="err" class="login-err">{{ err }}</div>
      <button class="btn primary login-btn" :disabled="busy" type="submit">{{ busy ? '登录中…' : '登 录' }}</button>
      <div class="login-note">
        凭据在服务器 <span class="mono">~/srvpanel-credentials.txt</span>；连续失败 5 次将锁定 5 分钟
      </div>
    </form>
  </div>
</template>
