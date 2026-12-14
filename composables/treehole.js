import { ref } from 'vue'
import { demoRequest } from './demoPages'

const AUTHOR_KEY = 'xinyu-treehole-author'
export const hasLegacyPosts = ref(Boolean(uni.getStorageSync(AUTHOR_KEY)))

export async function claimLegacyPosts() {
  const legacyToken = uni.getStorageSync(AUTHOR_KEY)
  const result = await demoRequest('/posts/claim', 'POST', {}, { header: { 'X-Treehole-Token': legacyToken } })
  uni.removeStorageSync(AUTHOR_KEY)
  hasLegacyPosts.value = false
  return result
}

export async function treeholeRequest(path, method = 'GET', data) {
  return demoRequest(path, method, data, { timeout: 25000 })
}

export const reviewerToken = ref('')

// #ifdef H5
if (typeof window !== 'undefined' && window.opener) {
  const localClient = window.location.origin === 'http://127.0.0.1:5173'
  const adminOrigin = new URL(import.meta.env.VITE_ADMIN_URL || (localClient ? 'http://127.0.0.1:5174' : window.location.origin)).origin
  const adminWindow = window.opener
  window.addEventListener('message', event => {
    if (event.source !== adminWindow || event.origin !== adminOrigin) return
    if (event.data?.type === 'xinyu-treehole-review-session' && typeof event.data.token === 'string') {
      reviewerToken.value = event.data.token
    }
  })
  adminWindow.postMessage({ type: 'xinyu-treehole-review-ready' }, adminOrigin)
}
// #endif

export async function reviewRequest(path, method = 'GET', data) {
  const token = reviewerToken.value
  try {
    return await demoRequest('/review' + path, method, data, {
      header: token ? { Authorization: 'Bearer ' + token } : undefined,
    })
  } catch (failure) {
    if ([401, 403].includes(failure.statusCode) && reviewerToken.value === token) reviewerToken.value = ''
    throw failure
  }
}
