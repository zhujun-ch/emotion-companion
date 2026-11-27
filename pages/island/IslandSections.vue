<template>
  <scroll-view scroll-y class="island-page" :class="{ 'island-embedded': embedded, 'island-board': mode === 'board' }">
    <view class="island-layout" :class="{ 'island-layout-wide': mode === 'board' }">
      <view v-if="!embedded" class="island-top">
        <button class="island-back" @click="goHome">‹ 首页</button>
        <text class="island-brand">心屿 · {{ platform }}</text>
      </view>
      <view v-if="mode !== 'board'" class="island-hero">
        <text class="island-kicker">我的小岛 / {{ area.english }}</text>
        <view class="island-title">{{ area.title }}</view>
        <view class="island-subtitle">{{ area.description }}</view>
      </view>
      <view v-if="!embedded" class="island-tabs">
        <button v-for="(section, key) in areas" :key="key" :class="{ selected: mode === key }" :data-mode="key" @tap.stop="selectTab">
          {{ section.title }}
        </button>
      </view>
      <view v-if="error" class="island-error">{{ error }} <text @click="refresh">重新加载</text></view>
      <view v-if="loading" class="island-empty">正在加载…</view>

      <view v-if="mode === 'diary'" class="island-card diary-encouragement">
        <text class="island-meta">给自己的一句话</text>
        <view>{{ encouragements[encouragementIndex] }}</view>
      </view>

      <view v-if="mode !== 'treehole' && !account" class="island-card">
        <button class="island-primary" @click="openLogin">登录后查看日记和看板</button>
      </view>
      <template v-else-if="mode === 'diary'">
        <view class="island-card diary-editor">
          <view class="island-card-title">{{ editingId ? '编辑日记' : '记下今天的感受' }}</view>
          <picker mode="date" :value="diary.day" @change="diary.day = $event.detail.value">
            <view class="island-date">日期　{{ diary.day }}　⌄</view>
          </picker>
          <view class="diary-auto-hint">保存后由情绪模型自动识别日记情绪</view>
          <textarea v-model="diary.body" class="island-textarea" maxlength="1000" placeholder="今天有什么想记下来的事？" />
          <view class="island-actions">
            <text>{{ diary.body.length }} / 1000</text>
            <button v-if="editingId" @click="resetDiary">取消编辑</button>
            <button class="island-primary" :disabled="busy || !diary.body.trim()" @click="saveDiary">保存日记</button>
          </view>
        </view>
        <view class="island-list-title">我的日记 · {{ diaries.length }} 篇</view>
        <view v-if="!diaries.length && !loading" class="island-empty">还没有日记。可以从一件小事开始。</view>
        <view v-for="entry in diaries" :key="entry.id" class="island-card island-entry">
          <view class="island-meta"><text class="island-tag">{{ entry.mood }}</text> {{ entry.day }}</view>
          <view class="island-body">{{ entry.body }}</view>
          <view class="island-actions">
            <button @click="editDiary(entry)">编辑</button>
            <button :disabled="busy" @click="deleteDiary(entry.id)">删除</button>
          </view>
        </view>
        <view v-if="hasMoreDiaries" class="island-actions">
          <button :disabled="loadingMore || busy" @click="loadMoreDiaries">{{ loadingMore ? '加载中…' : '加载更多日记' }}</button>
        </view>
      </template>

      <MoodDashboard v-else-if="mode === 'board'" :chat-stats="chatEmotionStats" :ready="!loading && !error"
        @open-chat="startChat" @refresh="refresh" />

      <template v-else>
        <view class="island-card">
          <text>投稿和回复公开匿名展示，登录后可跨端查看本人记录。</text>
          <button v-if="!account" @click="openLogin">登录 / 注册</button>
          <template v-else-if="hasLegacyPosts">
            <view>本设备保留了旧投稿凭据，可将历史投稿关联至 {{ account.user.username }}，关联后不能转移。</view>
            <button :disabled="busy" @click="claimHistory">关联本设备历史投稿</button>
          </template>
        </view>
        <view class="island-card">
          <view class="island-card-title">写给树洞</view>
          <view class="island-chips">
            <button v-for="kind in kinds" :key="kind" :class="{ selected: post.kind === kind }" @click="post.kind = kind">{{ kind }}</button>
          </view>
          <textarea :value="post.body" @input="updatePostBody" class="island-textarea" maxlength="500"
            placeholder="留一句鼓励，或者说说你此刻的心情。" />
          <view class="island-actions">
            <text v-if="submittingPost">正在审核，请稍等…</text>
            <text v-else>匿名展示 · {{ post.body.length }} / 500</text>
            <button class="island-primary" :disabled="!canSubmitPost" @click="submitPost">匿名提交</button>
          </view>
        </view>
        <view class="island-chips island-feed-tabs">
          <button :class="{ selected: feedTab === 'public' }" @click="setFeedTab('public')">树洞留言</button>
          <button :class="{ selected: feedTab === 'mine' }" @click="setFeedTab('mine')">我的投稿</button>
          <button v-if="reviewerToken" :class="{ selected: feedTab === 'pending' }" @click="setFeedTab('pending')">待审核</button>
          <button v-if="reviewerToken" :class="{ selected: feedTab === 'audit' }" @click="setFeedTab('audit')">处理记录</button>
          <button :disabled="loading || busy" @click="refresh">刷新</button>
        </view>
        <view class="island-review-entry">
          <text v-if="reviewerToken">管理员模式</text>
          <button v-if="reviewerToken" :disabled="busy" @click="logoutReviewer">退出管理</button>
          <button v-else @click="showReviewerLogin = !showReviewerLogin">{{ showReviewerLogin ? '收起登录' : '管理员登录' }}</button>
        </view>
        <view v-if="showReviewerLogin && !reviewerToken" class="island-card">
          <view class="island-card-title">树洞管理员登录</view>
          <input v-model.trim="reviewerName" class="island-review-input" maxlength="40" placeholder="审核员账号" />
          <input v-model="reviewerPassword" class="island-review-input" password maxlength="120" placeholder="演示口令" />
          <view class="island-actions">
            <button class="island-primary" :disabled="busy || !reviewerName || !reviewerPassword" @click="loginReviewer">登录</button>
          </view>
        </view>
        <template v-if="feedTab === 'audit' && reviewerToken">
          <view v-if="!reviewHistory.length && !loading" class="island-empty">暂无处理记录。</view>
          <view v-for="entry in reviewHistory" :key="entry.target_type + '-' + entry.id" class="island-card island-entry">
            <view class="island-meta">{{ entry.target_type === 'comment' ? '回复 #' + entry.comment_id + ' · 树洞 #' + entry.post_id : '树洞 #' + entry.post_id }} · {{ auditActions[entry.action] }} · {{ entry.actor }}</view>
            <view class="island-body">{{ states[entry.state] }} · {{ entry.reason }}</view>
            <view class="island-meta">{{ formatAuditTime(entry.created_at) }}</view>
          </view>
        </template>
        <template v-else>
          <view v-if="!visiblePosts.length && !loading" class="island-empty">这里暂时没有留言。</view>
          <view v-for="item in visiblePosts" :key="(item.targetType || 'post') + '-' + item.id" class="island-card island-entry">
            <view class="island-meta"><text class="island-tag">{{ item.targetType === 'comment' ? '回复' : item.kind }}</text> {{ feedTab === 'public' ? '匿名留言' : states[item.state] }} · {{ item.day }}</view>
            <view v-if="item.targetType === 'comment'" class="island-parent">{{ item.parent_comment_id ? '回应回复 #' + item.parent_comment_id : '回复树洞 #' + item.post_id }} · {{ item.post_body }}</view>
            <view class="island-body">{{ item.body }}</view>
            <view v-if="feedTab === 'mine'" class="island-actions">
              <text>{{ item.reason }}</text>
              <button v-if="['pending', 'published'].includes(item.state)" :disabled="busy" @click="item.targetType === 'comment' ? withdrawComment(item.id) : withdraw(item.id)">撤回</button>
            </view>
            <template v-if="feedTab === 'public'">
              <view class="island-comments">
                <view class="island-meta">回复 · {{ item.comments?.length || 0 }}</view>
                <view v-for="comment in item.comments || []" :key="comment.id" class="island-comment">
                  <view class="island-meta">匿名回复 · {{ comment.day }}</view>
                  <view v-if="comment.parent_comment_id" class="island-parent">
                    {{ comment.parent_body ? '回应：' + comment.parent_body : '回应的原回复已不可见' }}
                  </view>
                  <view class="island-body">{{ comment.body }}</view>
                  <button :disabled="busy" @click="openReply(item.id, comment)">回复</button>
                  <button v-if="reviewerToken" class="island-danger" :disabled="busy" @click="prepareReview(comment.id, 'remove', 'comment')">下架回复</button>
                </view>
                <button v-if="replyTarget?.postId !== item.id" :disabled="busy" @click="openReply(item.id)">回复这条树洞</button>
                <view v-else class="island-reply-form">
                  <view v-if="replyTarget.comment" class="island-parent">正在回应：{{ replyTarget.comment.body }}</view>
                  <textarea :value="replyBody" @input="updateReplyBody" class="island-textarea" maxlength="300" placeholder="匿名留下鼓励或想说的话，回复同样会先审核。" />
                  <view class="island-actions">
                    <text>{{ submittingReply ? '正在审核，请稍等…' : replyBody.length + ' / 300' }}</text>
                    <button :disabled="busy" @click="closeReply">取消</button>
                    <button class="island-primary" :disabled="busy || !replyBody.trim()" @click="submitReply(item.id)">提交回复</button>
                  </view>
                </view>
              </view>
            </template>
            <view v-if="reviewerToken && feedTab === 'public'" class="island-actions">
              <button class="island-danger" :disabled="busy" @click="prepareReview(item.id, 'remove', 'post')">下架</button>
            </view>
            <view v-if="reviewerToken && feedTab === 'pending'" class="island-actions">
              <text>{{ item.reason }}</text>
              <button class="island-danger" :disabled="busy" @click="prepareReview(item.id, 'reject', item.targetType)">驳回</button>
              <button class="island-primary" :disabled="busy" @click="applyReview(item.id, 'approve', '', item.targetType)">通过并发布</button>
            </view>
            <view v-if="reviewTarget && (
              (reviewTarget.type === (item.targetType || 'post') && reviewTarget.id === item.id) ||
              (feedTab === 'public' && reviewTarget.type === 'comment' && item.comments?.some(comment => comment.id === reviewTarget.id))
            )" class="island-review-form">
              <view class="island-meta">{{ reviewTarget.action === 'reject' ? '驳回' : '下架' }}{{ reviewTarget.type === 'comment' ? '回复' : '留言' }} #{{ reviewTarget.id }}</view>
              <input v-model="reviewReason" class="island-review-input" maxlength="120" placeholder="填写处理原因" />
              <view class="island-actions">
                <button :disabled="busy" @click="reviewTarget = null">取消</button>
                <button class="island-danger" :disabled="busy || !reviewReason.trim()" @click="confirmReview">确认处理</button>
              </view>
            </view>
          </view>
          <view v-if="feedTab === 'public' && publicHasMore" class="island-actions">
            <button :disabled="loadingMore || busy" @click="loadMorePublicPosts">{{ loadingMore ? '加载中…' : '加载更多留言' }}</button>
          </view>
          <view v-if="feedTab === 'mine' && hasMoreMine" class="island-actions">
            <button :disabled="loadingMore || busy" @click="loadMoreMinePosts">{{ loadingMore ? '加载中…' : '加载更多投稿' }}</button>
          </view>
        </template>
      </template>
    </view>
  </scroll-view>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { account, openLogin } from '../../composables/account'
import { beijingDay, demoRequest } from '../../composables/demoPages'
import { reviewerToken, reviewRequest, treeholeRequest, hasLegacyPosts, claimLegacyPosts } from '../../composables/treehole'
import { useConversations } from '../../composables/useConversations'
import MoodDashboard from './MoodDashboard.vue'

defineOptions({ options: { virtualHost: true } })
const props = defineProps({ initialMode: String, embedded: Boolean })
const emit = defineEmits(['change-mode', 'open-chat'])
const { openConversation, fetchEmotionStats } = useConversations()
const areas = {
  diary: { title: '心情日记', english: 'JOURNAL', description: '留一点时间，把今天的感受写下来。演示请使用虚构内容。' },
  board: { title: '情绪看板', english: 'MOOD OVERVIEW', description: '回看在心事倾诉中识别到的情绪变化与分布（优先采纳你的更正与多句参考）。' },
  treehole: { title: '情绪树洞', english: 'TREE HOLE', description: '在这里匿名留下一段话。请勿填写联系方式或可识别身份的信息。' },
}
let platform = '网页客户端'
// #ifdef MP-WEIXIN
platform = '微信小程序'
// #endif
const kinds = ['鼓励', '倾诉']
const states = { pending: '待人工审核', blocked: '未通过自动检查', published: '已发布', rejected: '已驳回', removed: '已下架', withdrawn: '已撤回' }
const mode = ref(normalizeMode(props.initialMode))
const area = computed(() => areas[mode.value])
const encouragements = [
  '先完成眼前的一小步，也是在向前走。',
  '累了可以歇一会儿，休息也是照顾自己。',
  '今天有一点进展，就值得记下来。',
  '有些事需要时间，你可以按自己的节奏来。',
  '把今天的感受写下来，就是在认真对待自己。',
  '能开口求助，也是一种勇气。',
]
const encouragementIndex = ref(Math.floor(Math.random() * encouragements.length))
let encouragementTimer
function rotateEncouragement() {
  const offset = 1 + Math.floor(Math.random() * (encouragements.length - 1))
  encouragementIndex.value = (encouragementIndex.value + offset) % encouragements.length
}
watch(mode, (next, previous) => {
  clearInterval(encouragementTimer)
  if (next !== 'diary') return
  if (previous) rotateEncouragement()
  encouragementTimer = setInterval(rotateEncouragement, 60000)
}, { immediate: true })
onUnmounted(() => clearInterval(encouragementTimer))
const diaries = ref([])
const chatEmotionStats = ref(null)
const posts = ref({ public: [], mine: [], mine_comments: [] })
const feedTab = ref('public')
const showReviewerLogin = ref(false)
const reviewerName = ref('admin')
const reviewerPassword = ref('')
const pendingPosts = ref([])
const reviewHistory = ref([])
const reviewTarget = ref(null)
const reviewReason = ref('')
const auditActions = { auto: '自动审核', approve: '通过', reject: '驳回', remove: '下架', withdraw: '撤回' }
function formatAuditTime(value) {
  if (!value) return ''
  const iso = value.includes('T') ? value : value.replace(' ', 'T') + 'Z'
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString()
}
const visiblePosts = computed(() => {
  if (feedTab.value === 'pending') return pendingPosts.value
  if (feedTab.value === 'mine') return [
    ...posts.value.mine.map(item => ({ ...item, targetType: 'post' })),
    ...(posts.value.mine_comments || []).map(item => ({ ...item, targetType: 'comment' })),
  ].sort((a, b) => (b.created_at || b.day || '').localeCompare(a.created_at || a.day || '') || (b.id - a.id))
  return posts.value.public
})
watch(reviewerToken, token => {
  if (token) return
  pendingPosts.value = []
  reviewHistory.value = []
  reviewTarget.value = null
  if (['pending', 'audit'].includes(feedTab.value)) feedTab.value = 'public'
})
const newDiary = () => ({ day: beijingDay(), body: '' })
const diary = ref(newDiary())
const editingId = ref(null)
const post = ref({ kind: kinds[0], body: '' })
const replyTarget = ref(null)
const replyBody = ref('')
const submittingReply = ref(false)
const error = ref('')
const loading = ref(false)
const loadingMore = ref(false)
const hasMoreDiaries = ref(false)
const nextDiaryOffset = ref(null)
const publicHasMore = ref(false)
const publicNextBeforeId = ref(null)
const mineHasMore = ref(false)
const mineNextBeforeId = ref(null)
const mineCommentsHasMore = ref(false)
const mineCommentsNextBeforeId = ref(null)
const hasMoreMine = computed(() => mineHasMore.value || mineCommentsHasMore.value)
const busy = ref(false)
const submittingPost = ref(false)
const canSubmitPost = computed(() => !busy.value && post.value.body.trim().length > 0)
let latestRefresh = 0

watch(() => props.initialMode, requested => {
  mode.value = normalizeMode(requested)
  refresh()
})
watch(account, (next, prev) => {
  diaries.value = []
  chatEmotionStats.value = null
  posts.value = { public: [], mine: [], mine_comments: [] }
  hasMoreDiaries.value = false
  nextDiaryOffset.value = null
  publicHasMore.value = false
  publicNextBeforeId.value = null
  mineHasMore.value = false
  mineNextBeforeId.value = null
  mineCommentsHasMore.value = false
  mineCommentsNextBeforeId.value = null
  if (prev?.user?.id && prev.user.id !== next?.user?.id) {
    post.value.body = ''
    closeReply()
    resetDiary()
  }
  refresh()
})
onMounted(refresh)
defineExpose({ refresh })

function normalizeMode(requested) {
  return Object.prototype.hasOwnProperty.call(areas, requested) ? requested : 'diary'
}

async function refresh() {
  const refreshId = ++latestRefresh
  const selected = mode.value
  const tab = feedTab.value
  loading.value = true
  error.value = ''
  if (selected !== 'treehole' && !account.value) {
    loading.value = false
    return
  }
  try {
    if (selected === 'treehole') {
      const updatedPosts = await treeholeRequest('/posts?limit=30')
      if (refreshId !== latestRefresh) return
      posts.value = updatedPosts
      publicHasMore.value = Boolean(updatedPosts.public_has_more)
      publicNextBeforeId.value = updatedPosts.public_next_before_id ?? null
      mineHasMore.value = Boolean(updatedPosts.mine_has_more)
      mineNextBeforeId.value = updatedPosts.mine_next_before_id ?? null
      mineCommentsHasMore.value = Boolean(updatedPosts.mine_comments_has_more)
      mineCommentsNextBeforeId.value = updatedPosts.mine_comments_next_before_id ?? null
      if (reviewerToken.value && tab === 'pending') {
        const [reviewed, comments] = await Promise.all([reviewRequest('/posts'), reviewRequest('/comments')])
        if (refreshId === latestRefresh) pendingPosts.value = [
          ...reviewed.filter(item => item.state === 'pending').map(item => ({ ...item, targetType: 'post' })),
          ...comments.filter(item => item.state === 'pending').map(item => ({ ...item, targetType: 'comment' })),
        ]
      }
      if (reviewerToken.value && tab === 'audit') {
        const history = await reviewRequest('/history')
        if (refreshId === latestRefresh) reviewHistory.value = history
      }
    } else if (selected === 'board') {
      const stats = await fetchEmotionStats(90, 200)
      if (refreshId === latestRefresh) chatEmotionStats.value = stats
    } else {
      const { data: updatedDiaries, hasMore, nextOffset } = await demoRequest('/diaries?limit=20&offset=0', 'GET', undefined, { withMeta: true })
      if (refreshId === latestRefresh) {
        diaries.value = updatedDiaries
        hasMoreDiaries.value = hasMore
        nextDiaryOffset.value = nextOffset
      }
    }
  } catch (failure) {
    if (refreshId === latestRefresh) error.value = failure.message
  } finally {
    if (refreshId === latestRefresh) loading.value = false
  }
}
async function loadMoreDiaries() {
  if (loadingMore.value || !hasMoreDiaries.value || nextDiaryOffset.value == null) return
  loadingMore.value = true
  try {
    const { data, hasMore, nextOffset } = await demoRequest(`/diaries?limit=20&offset=${nextDiaryOffset.value}`, 'GET', undefined, { withMeta: true })
    const seen = new Set(diaries.value.map(item => item.id))
    diaries.value = [...diaries.value, ...data.filter(item => !seen.has(item.id))]
    hasMoreDiaries.value = hasMore
    nextDiaryOffset.value = nextOffset
  } catch (failure) {
    error.value = failure.message
  } finally {
    loadingMore.value = false
  }
}
async function loadMorePublicPosts() {
  if (loadingMore.value || !publicHasMore.value || !publicNextBeforeId.value) return
  loadingMore.value = true
  try {
    const older = await treeholeRequest(`/posts?limit=30&before_id=${publicNextBeforeId.value}`)
    const seen = new Set(posts.value.public.map(item => item.id))
    posts.value = {
      ...posts.value,
      public: [...posts.value.public, ...older.public.filter(item => !seen.has(item.id))],
    }
    publicHasMore.value = Boolean(older.public_has_more)
    publicNextBeforeId.value = older.public_next_before_id ?? null
  } catch (failure) {
    error.value = failure.message
  } finally {
    loadingMore.value = false
  }
}
async function loadMoreMinePosts() {
  const wantMine = mineHasMore.value && mineNextBeforeId.value != null
  const wantComments = mineCommentsHasMore.value && mineCommentsNextBeforeId.value != null
  if (loadingMore.value || (!wantMine && !wantComments)) return
  loadingMore.value = true
  try {
    const query = ['limit=1']
    if (wantMine) query.push(`mine_before_id=${mineNextBeforeId.value}`)
    if (wantComments) query.push(`mine_comments_before_id=${mineCommentsNextBeforeId.value}`)
    const older = await treeholeRequest('/posts?' + query.join('&'))
    let nextMine = posts.value.mine || []
    let nextMineComments = posts.value.mine_comments || []
    if (wantMine) {
      const seenPosts = new Set(nextMine.map(item => item.id))
      nextMine = [...nextMine, ...(older.mine || []).filter(item => !seenPosts.has(item.id))]
      mineHasMore.value = Boolean(older.mine_has_more)
      mineNextBeforeId.value = older.mine_next_before_id ?? null
    }
    if (wantComments) {
      const seenComments = new Set(nextMineComments.map(item => item.id))
      nextMineComments = [...nextMineComments, ...(older.mine_comments || []).filter(item => !seenComments.has(item.id))]
      mineCommentsHasMore.value = Boolean(older.mine_comments_has_more)
      mineCommentsNextBeforeId.value = older.mine_comments_next_before_id ?? null
    }
    posts.value = { ...posts.value, mine: nextMine, mine_comments: nextMineComments }
  } catch (failure) {
    error.value = failure.message
  } finally {
    loadingMore.value = false
  }
}
function selectTab(event) {
  selectMode(event.currentTarget.dataset.mode)
}
function selectMode(key) {
  if (!Object.prototype.hasOwnProperty.call(areas, key) || mode.value === key || busy.value) return
  if (props.embedded) {
    emit('change-mode', key)
    return
  }
  uni.redirectTo({
    url: `/pages/index/index?mode=${key}`,
    fail: () => {
      mode.value = key
      refresh()
    },
  })
}
function startChat() {
  if (props.embedded) emit('open-chat')
  else openConversation()
}
function goHome() {
  uni.reLaunch({ url: '/pages/index/index' })
}
function resetDiary() {
  diary.value = newDiary()
  editingId.value = null
}
function editDiary(entry) {
  editingId.value = entry.id
  diary.value = { day: entry.day, body: entry.body }
  uni.showToast({ title: '已载入上方编辑区', icon: 'none' })
}
async function mutate(action) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await action()
    await refresh()
  } catch (failure) {
    error.value = failure.message
    uni.showToast({ title: failure.message, icon: 'none' })
  } finally {
    busy.value = false
  }
}
function saveDiary() {
  return mutate(async () => {
    const id = editingId.value
    const result = await demoRequest(id ? '/diaries/' + id : '/diaries', id ? 'PUT' : 'POST', diary.value)
    resetDiary()
    uni.showToast({ title: result?.mood ? `日记已保存 · 识别情绪：${result.mood}` : '日记已保存', icon: 'none' })
  })
}
function deleteDiary(id) {
  uni.showModal({
    title: '删除日记', content: '删除后无法恢复。', success(result) {
      if (!result.confirm) return
      mutate(async () => {
        await demoRequest('/diaries/' + id, 'DELETE')
        if (editingId.value === id) resetDiary()
      })
    },
  })
}
function updatePostBody(event) {
  post.value.body = event.detail.value
}
async function submitPost() {
  if (!account.value) return openLogin()
  if (!canSubmitPost.value) return
  const { kind, body } = post.value
  submittingPost.value = true
  try {
    await mutate(async () => {
      const result = await treeholeRequest('/posts', 'POST', { kind, body: body.trim() })
      if (post.value.body === body) post.value.body = ''
      feedTab.value = 'mine'
      reviewTarget.value = null
      uni.showToast({ title: states[result.state], icon: 'none' })
    })
  } finally {
    submittingPost.value = false
  }
}
function withdraw(id) {
  return mutate(() => treeholeRequest('/posts/' + id + '/withdraw', 'POST'))
}
function claimHistory() {
  return mutate(async () => {
    await claimLegacyPosts()
    feedTab.value = 'mine'
    uni.showToast({ title: '历史投稿已关联至当前账号', icon: 'none' })
  })
}
function withdrawComment(id) {
  return mutate(() => treeholeRequest('/comments/' + id + '/withdraw', 'POST'))
}
function openReply(postId, comment = null) {
  if (!account.value) return openLogin()
  replyTarget.value = { postId, comment }
  replyBody.value = ''
}
function closeReply() {
  replyTarget.value = null
  replyBody.value = ''
}
function updateReplyBody(event) {
  replyBody.value = event.detail.value
}
async function submitReply(id) {
  if (busy.value || replyTarget.value?.postId !== id || !replyBody.value.trim()) return
  const body = replyBody.value.trim()
  const parentCommentId = replyTarget.value.comment?.id ?? null
  submittingReply.value = true
  try {
    await mutate(async () => {
      const result = await treeholeRequest('/posts/' + id + '/comments', 'POST', { body, parent_comment_id: parentCommentId })
      closeReply()
      if (result.state !== 'published') feedTab.value = 'mine'
      uni.showToast({ title: states[result.state], icon: 'none' })
    })
  } finally {
    submittingReply.value = false
  }
}
function setFeedTab(tab) {
  if (tab === 'mine' && !account.value) return openLogin()
  if (busy.value || feedTab.value === tab) return
  feedTab.value = tab
  reviewTarget.value = null
  refresh()
}
function loginReviewer() {
  return mutate(async () => {
    const { token, role } = await reviewRequest('/login', 'POST', {
      username: reviewerName.value,
      password: reviewerPassword.value,
    })
    if (role !== 'reviewer' || !token) throw new Error('账号没有树洞审核权限')
    reviewerToken.value = token
    reviewerPassword.value = ''
    showReviewerLogin.value = false
  })
}
function logoutReviewer() {
  return mutate(async () => {
    await reviewRequest('/logout', 'POST')
    reviewerToken.value = ''
  })
}
function prepareReview(id, action, type = 'post') {
  reviewReason.value = ''
  reviewTarget.value = { id, action, type }
}
function confirmReview() {
  if (!reviewTarget.value || !reviewReason.value.trim()) return
  const { id, action, type } = reviewTarget.value
  return applyReview(id, action, reviewReason.value.trim(), type)
}
function applyReview(id, action, reason = '', type = 'post') {
  return mutate(async () => {
    await reviewRequest('/' + (type === 'comment' ? 'comments' : 'posts') + '/' + id, 'POST', { action, reason })
    reviewTarget.value = null
    uni.showToast({ title: '审核操作已保存', icon: 'none' })
  })
}
</script>

<style scoped>
.island-page { height: 100vh; background: #f5f6ef; color: #263c31; font-family: system-ui, sans-serif; }
.island-layout { max-width: 790px; padding: 24px 20px 52px; margin: auto; }
.island-layout-wide { display: flex; flex: 1; flex-direction: column; box-sizing: border-box; width: 100%; min-height: 100%; max-width: 1120px; }
/* #ifdef H5 */
.island-board :deep(.uni-scroll-view-content) { display: flex; flex-direction: column; min-height: 100%; }
/* #endif */
.island-embedded { flex: 1; height: 0; min-height: 0; background: transparent; }
.island-embedded .island-layout { max-width: none; padding: 18px 42px 35px; }
.island-embedded .island-hero { margin-bottom: 16px; }
.island-top { display: flex; align-items: center; justify-content: space-between; margin-bottom: 20px; }
.island-brand { color: #536957; font-size: 13px; }
.island-hero { padding: 32px 26px; background: #e4edda; border-radius: 23px; }
.island-kicker { color: #536b50; font-size: 11px; letter-spacing: 2px; }
.island-title { margin: 10px 0 7px; font-size: 36px; font-weight: 700; letter-spacing: 2px; }
.island-subtitle { color: #4d6250; font-size: 14px; line-height: 1.65; }
.island-tabs, .island-chips, .island-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.island-tabs { margin: 18px 0; }
.island-chips { margin: 12px 0; }
.island-card { background: #fff; border: 1px solid #dfe7db; border-radius: 18px; padding: 19px; margin-bottom: 12px; }
.island-card-title { font-size: 18px; font-weight: 700; margin-bottom: 10px; }
.island-layout button { margin: 0; padding: 7px 13px; line-height: 1.5; font-size: 13px; color: #345642; background: #edf1e8; border-radius: 10px; cursor: pointer; }
.island-layout button::after { border: none; }
.island-layout .selected { background: #d5e5ce; color: #244832; font-weight: 700; }
.island-layout .island-primary { background: #355f47; color: #fff; }
.island-layout .island-danger { background: #f7ebe6; color: #8e4438; }
.island-review-entry { display: flex; justify-content: flex-end; align-items: center; gap: 8px; margin-bottom: 12px; color: #546f5c; font-size: 12px; }
.island-review-form { border-top: 1px solid #e5eae0; margin-top: 14px; padding-top: 12px; }
.island-review-input { box-sizing: border-box; width: 100%; height: 40px; margin-top: 8px; padding: 0 10px; border: 1px solid #dce5d7; border-radius: 8px; font-size: 14px; }
.island-layout button[disabled] { opacity: .58; }
.island-date { display: inline-block; padding: 8px 11px; background: #f0f3eb; border-radius: 8px; font-size: 13px; cursor: pointer; }
.island-textarea { box-sizing: border-box; width: 100%; height: 104px; padding: 12px; border: 1px solid #dce5d7; border-radius: 10px; font-size: 15px; line-height: 1.6; }
.island-actions { justify-content: flex-end; margin-top: 12px; color: #617366; font-size: 12px; }
.island-actions text { margin-right: auto; }
.island-list-title { margin: 19px 0 10px; font-weight: 700; }
.island-meta { color: #546f5c; font-size: 12px; }
.island-tag { display: inline-block; background: #eaf2e4; padding: 4px 8px; border-radius: 7px; margin-right: 4px; }
.island-body { white-space: pre-wrap; overflow-wrap: anywhere; margin-top: 10px; font-size: 15px; line-height: 1.6; }
.island-parent { color: #597062; font-size: 12px; margin-top: 10px; padding: 9px; background: #f3f6ef; border-radius: 8px; overflow-wrap: anywhere; }
.diary-encouragement { background: #eef4e8; line-height: 1.6; }
.island-comments { border-top: 1px solid #edf2e8; margin-top: 18px; padding-top: 13px; }
.island-comment { border-left: 3px solid #dce9d8; margin: 12px 0; padding: 3px 0 8px 12px; }
.island-comment .island-body { margin: 5px 0 8px; font-size: 14px; }
.island-reply-form { margin-top: 12px; }
.island-error, .island-empty { background: #f4efe3; padding: 12px; border-radius: 10px; font-size: 14px; margin: 12px 0; }
.island-error text, .island-empty text { text-decoration: underline; cursor: pointer; }
.diary-auto-hint { margin: 10px 0 12px; color: #5c715e; font-size: 12px; }
@media (max-width: 600px) {
  .island-layout { padding: 16px 14px 40px; }
  .island-embedded .island-layout { padding: 0 14px 30px; }
  .island-hero { padding: 23px 19px; }
  .island-title { font-size: 29px; }
  .island-card { padding: 15px; }
}
/* #ifdef MP-WEIXIN */
.island-layout { padding-top: calc(var(--status-bar-height, 24px) + 50px); }
.island-embedded .island-hero { padding: 16px; margin-bottom: 12px; }
.island-embedded .island-title { font-size: 24px; }
.diary-editor .island-textarea { height: 112px; }
.diary-editor .island-actions button { min-height: 36px; }
/* #endif */
</style>
