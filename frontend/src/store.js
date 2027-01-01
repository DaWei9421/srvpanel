import { reactive } from 'vue'
import { api } from './api'

export const store = reactive({
  overview: null,
  err: '',
  user: null,
})

export async function refreshOverview() {
  try {
    store.overview = await api('/api/sys/overview')
    store.err = ''
  } catch (e) {
    store.err = e.message
  }
}
