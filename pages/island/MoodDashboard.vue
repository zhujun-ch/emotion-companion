<template>
  <view class="dashboard">
    <view class="dashboard-heading">
      <view>
        <view class="eyebrow">情绪看板 / A GENTLE LOOK WITHIN</view>
        <view class="greeting">看见情绪的起伏</view>
        <view class="description">情绪没有好坏之分。统计来自心事倾诉中识别的八类情绪（优先采纳你的更正与多句参考，仅供参考）。</view>
      </view>
      <view class="dashboard-controls">
        <view class="time-switcher">
          <button v-for="days in [7, 30, 90]" :key="days" class="range-option" :class="{ active: timeRange === days }" @click="timeRange = days">近 {{ days }} 天</button>
        </view>
        <button class="refresh-btn" @click="$emit('refresh')">刷新</button>
      </view>
    </view>

    <template v-if="ready">
      <view class="stats-grid">
        <view v-for="card in cards" :key="card.title" class="stat-card">
          <view class="stat-top"><text>{{ card.title }}</text><text>{{ card.icon }}</text></view>
          <view class="stat-number" :class="{ 'stat-mood': !card.unit }">{{ card.value }}<text v-if="card.unit" class="stat-unit">{{ card.unit }}</text></view>
          <view class="stat-bottom">{{ card.description }}</view>
        </view>
      </view>

      <view v-if="!activeTotal" class="empty-dashboard">
        <view class="plant-island" />
        <view class="empty-title">每一种心情，都能留下轨迹</view>
        <view class="description">近 {{ timeRange }} 天还没有可统计的对话情绪。去和心屿聊一聊吧。</view>
        <view class="empty-actions">
          <button v-if="(chatStats?.total || 0) > 0 && timeRange !== 90" @click="timeRange = 90">查看近 90 天</button>
          <button class="dashboard-primary" @click="$emit('open-chat')">开始倾诉 →</button>
        </view>
      </view>

      <template v-else>
        <view class="charts-grid" :class="{ 'charts-grid-single': timeRange === 90 }">
          <view v-if="timeRange !== 90" class="chart-card">
            <view class="chart-title">📈 情绪变化 <text class="chart-tag">最近 {{ timeRange }} 天</text></view>
            <view class="description">按天查看心事倾诉中的各类情绪分布。</view>
            <view class="chart-wrapper">
              <qiun-data-charts :key="`${timeRange}-${yAxisScale.max}-${yAxisScale.splitNumber}`" type="line" :chartData="trend" :opts="lineOptions" />
            </view>
            <view class="legend">
              <text v-for="item in distribution" :key="item.name"><text class="color-dot" :style="{ background: item.color }" />{{ item.name }}</text>
            </view>
          </view>
          <view class="chart-card">
            <view class="chart-title">📊 心情的颜色</view>
            <view class="description">每一种感受，都构成完整的你（点击可筛选下方明细）。</view>
            <view class="donut-layout" :class="{ 'donut-layout-wide': timeRange === 90 }">
              <view class="donut-circle" :style="donutStyle">
                <view class="donut-inner">
                  <text class="donut-number">{{ activeTotal }}</text>
                  <text class="description">轮情绪参考</text>
                </view>
              </view>
              <view class="color-list">
                <view v-for="item in distribution" :key="item.name" class="color-item" :class="{ 'color-item-active': selectedEmotion === item.name }" @click="toggleEmotion(item.name)">
                  <text><text class="color-dot" :style="{ background: item.color }" />{{ item.name }}</text>
                  <text>{{ item.count }} 条 · {{ Math.round(item.share * 100) }}%</text>
                </view>
              </view>
            </view>
          </view>
        </view>

        <view class="chart-card details-card">
          <view class="details-head">
            <view>
              <view class="chart-title">📋 对话情绪明细</view>
              <view class="description">{{ chatStats?.has_more ? '明细仅展示最近 200 条对话记录，上方统计涵盖全部已识别记录。' : '记录清单，回看每一段倾诉心情。' }}</view>
            </view>
          </view>
          <view class="emotion-filter">
            <button class="filter-chip" :class="{ active: !selectedEmotion }" @click="selectedEmotion = ''">全部</button>
            <button v-for="label in chatLabels" :key="label" class="filter-chip" :class="{ active: selectedEmotion === label }" @click="toggleEmotion(label)">{{ label }}</button>
          </view>
          <view v-if="!filteredDetails.length" class="filtered-empty">
            <text>近 {{ timeRange }} 天暂无「{{ selectedEmotion }}」相关的对话情绪记录。</text>
            <button class="filter-reset" @click="selectedEmotion = ''">查看全部情绪</button>
          </view>
          <template v-else>
            <view class="table-row table-header"><text>日期</text><text>情绪标签</text><text>倾诉内容</text></view>
            <view v-for="entry in filteredDetails" :key="entry.id" class="table-row">
              <text>{{ entry.day }}</text>
              <view class="tag-cell">
                <text class="tag-emotion" :style="{ background: moodColors[entry.emotion] + '22' }">{{ entry.emotion }}</text>
                <text v-if="entry.source" class="source-tag">{{ sourceLabels[entry.source] }}</text>
              </view>
              <text class="entry-body">{{ entry.text }}</text>
            </view>
          </template>
        </view>
      </template>
    </template>
  </view>
</template>

<script setup>
import { computed, ref } from 'vue'
import { beijingDay } from '../../composables/demoPages'
import QiunDataCharts from '../../uni_modules/qiun-data-charts/components/qiun-data-charts/qiun-data-charts.vue'

defineOptions({ options: { virtualHost: true } })
const props = defineProps({ chatStats: Object, ready: Boolean })
defineEmits(['open-chat', 'refresh'])

const timeRange = ref(7)
const selectedEmotion = ref('')
const chatLabels = ['快乐', '中性', '悲伤', '焦虑', '疲惫', '恐惧', '愤怒', '惊奇']
const moodColors = {
  快乐: '#d3a95c', 中性: '#8fb5a4', 悲伤: '#699fc4', 焦虑: '#d68c59', 疲惫: '#8b959e', 恐惧: '#8f92c4', 愤怒: '#cc767a', 惊奇: '#bc8fb0',
}
const sourceLabels = { feedback: '用户更正', reference: '多句参考', model: '单句识别' }
const dates = computed(() => Array.from({ length: timeRange.value }, (_, index) => beijingDay(index + 1 - timeRange.value)))
const details = computed(() => {
  const firstDay = dates.value[0]
  const lastDay = dates.value[dates.value.length - 1]
  return (props.chatStats?.records || []).filter(entry => entry.day >= firstDay && entry.day <= lastDay)
})
const filteredDetails = computed(() => selectedEmotion.value
  ? details.value.filter(entry => entry.emotion === selectedEmotion.value)
  : details.value)
const recordsByDay = computed(() => {
  const days = new Map()
  const firstDay = dates.value[0]
  const lastDay = dates.value[dates.value.length - 1]
  for (const item of (props.chatStats?.daily || [])) {
    if (item.day < firstDay || item.day > lastDay) continue
    const counts = new Map()
    for (const [label, count] of Object.entries(item.counts || {})) counts.set(label, count)
    if (counts.size) days.set(item.day, counts)
  }
  return days
})
const activeTotal = computed(() => {
  let total = 0
  for (const dayCounts of recordsByDay.value.values()) {
    for (const count of dayCounts.values()) total += count
  }
  return total
})
const distribution = computed(() => chatLabels.map(name => {
  let count = 0
  for (const dayCounts of recordsByDay.value.values()) count += dayCounts.get(name) || 0
  return { name, color: moodColors[name], count, share: activeTotal.value ? count / activeTotal.value : 0 }
}))
const cards = computed(() => {
  const days = recordsByDay.value
  const mostFrequent = [...distribution.value].sort((a, b) => b.count - a.count)[0]
  let index = dates.value.length - 1
  if (!days.has(dates.value[index])) index -= 1
  let streak = 0
  while (index >= 0 && days.has(dates.value[index])) {
    streak += 1
    index -= 1
  }
  return [
    { title: '情绪参考', icon: '💬', value: activeTotal.value, unit: '条', description: '近期倾诉中识别的情绪' },
    { title: '倾诉的日子', icon: '📅', value: days.size, unit: '天', description: `最近 ${timeRange.value} 天有对话的天数` },
    { title: '连续倾诉', icon: '🌱', value: streak, unit: '天', description: '所选范围内从今天或昨天往前数' },
    { title: '最常出现的心情', icon: '🍃', value: mostFrequent?.count ? mostFrequent.name : '等待发现', description: mostFrequent?.count ? `出现 ${mostFrequent.count} 次` : '从第一条对话情绪开始' },
  ]
})
const trend = computed(() => ({
  categories: dates.value.map(day => day.slice(5)),
  series: chatLabels.map(name => ({ name, data: dates.value.map(day => recordsByDay.value.get(day)?.get(name) || 0) })),
}))
const yAxisScale = computed(() => {
  let peak = 0
  for (const dayCounts of recordsByDay.value.values()) {
    for (const count of dayCounts.values()) {
      if (count > peak) peak = count
    }
  }
  const target = Math.max(1, peak)
  if (target <= 5) {
    const splitNumber = Math.max(2, target)
    return { max: splitNumber, splitNumber }
  }
  let best = null
  for (const splitNumber of [4, 5]) {
    const step = Math.ceil(target / splitNumber)
    const max = step * splitNumber
    if (!best || max < best.max || (max === best.max && splitNumber > best.splitNumber)) {
      best = { max, splitNumber }
    }
  }
  return best
})
const lineOptions = computed(() => ({
  color: chatLabels.map(label => moodColors[label]),
  legend: { show: false },
  dataPointShape: false,
  hideZeroValues: true,
  xAxis: { labelCount: 5 },
  yAxis: {
    splitNumber: yAxisScale.value.splitNumber,
    data: [{ min: 0, max: yAxisScale.value.max, tofix: 0 }],
  },
}))
const donutStyle = computed(() => {
  let start = 0
  const stops = distribution.value.filter(item => item.count).map(item => {
    const end = start + item.share * 100
    const stop = `${item.color} ${start}% ${end}%`
    start = end
    return stop
  })
  return { background: `conic-gradient(${stops.join(', ')})` }
})
function toggleEmotion(label) {
  selectedEmotion.value = selectedEmotion.value === label ? '' : label
}
</script>

<style scoped>
.dashboard { display: flex; flex: 1; flex-direction: column; }
.dashboard-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; margin: 20px 0 29px; }
.dashboard-controls { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.eyebrow { color: #63765a; font-size: 11px; letter-spacing: 2px; }
.greeting { margin: 6px 0; color: #3c483e; font: 30px/1.3 "Noto Serif SC", serif; }
.description { color: #687665; font-size: 13px; line-height: 1.6; }
.time-switcher { display: flex; flex-shrink: 0; gap: 4px; padding: 4px; background: #f0f3ea; border-radius: 8px; }
.time-switcher .range-option {
  margin: 0;
  padding: 6px 16px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: #7b8b70;
  font: 400 11px/normal -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif;
  cursor: pointer;
  transition: all 0.3s;
}
.time-switcher .range-option::after { border: 0; }
.time-switcher .range-option.active { background: #fff; color: #3c483e; font-weight: 600; box-shadow: 0 2px 5px rgba(0, 0, 0, 0.05); }
.refresh-btn { margin: 0; padding: 8px 14px; border: 1px solid #d7e0cd; border-radius: 8px; background: #fffefa; color: #546c52; font-size: 12px; line-height: 1.2; cursor: pointer; }
.refresh-btn::after { border: 0; }
.stats-grid, .charts-grid { display: grid; gap: 16px; margin-bottom: 16px; }
.stats-grid { grid-template-columns: repeat(4, minmax(0, 1fr)); }
.charts-grid { grid-template-columns: minmax(0, 3fr) minmax(0, 2fr); }
.charts-grid-single { grid-template-columns: minmax(0, 1fr); }
.donut-layout { display: flex; flex-direction: column; }
.donut-layout-wide { flex-direction: row; align-items: center; gap: 28px; margin-top: 8px; }
.donut-layout-wide .donut-circle { margin: 8px 0; flex-shrink: 0; }
.color-list { flex: 1; min-width: 0; }
.stat-card, .chart-card, .empty-dashboard { background: #fffefa; border: 1px solid #e8eae2; border-radius: 13px; padding: 20px; }
.stat-top, .color-item { display: flex; justify-content: space-between; gap: 8px; color: #5f715c; font-size: 13px; }
.color-item { padding: 5px 8px; margin-bottom: 4px; border-radius: 7px; cursor: pointer; transition: background 0.2s; }
.color-item:hover { background: #f4f7ef; }
.color-item-active { background: #e8f0e2; color: #2f4b35; font-weight: 600; }
.stat-number { margin: 8px 0 4px; color: #3c483e; font: 32px/1.2 "Noto Serif SC", serif; }
.stat-mood { font-size: 24px; line-height: 38px; }
.stat-unit { margin-left: 4px; color: #687665; font: 12px system-ui, sans-serif; }
.stat-bottom { color: #687665; font-size: 11px; }
.chart-title { color: #3c483e; font-size: 16px; font-weight: 700; }
.chart-tag { padding: 3px 6px; background: #f0f3ea; border-radius: 4px; color: #687665; font-size: 11px; font-weight: 400; }
.chart-wrapper { height: 280px; margin: 12px 0; }
.legend { display: flex; flex-wrap: wrap; justify-content: center; gap: 6px 12px; color: #5f715c; font-size: 12px; }
.color-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 5px; }
.donut-circle, .donut-inner { display: flex; align-items: center; justify-content: center; border-radius: 50%; }
.donut-circle { width: 148px; height: 148px; margin: 14px auto; background: #f0f3ea; }
.donut-inner { width: 108px; height: 108px; flex-direction: column; background: #fffefa; }
.donut-number { color: #3c483e; font: 30px "Noto Serif SC", serif; }
.emotion-filter { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 12px; }
.filter-chip { margin: 0; padding: 5px 12px; border: 1px solid #dde4d5; border-radius: 999px; background: #f7f9f3; color: #5f715c; font-size: 12px; line-height: 1.4; cursor: pointer; }
.filter-chip::after { border: 0; }
.filter-chip.active { background: #58755e; border-color: #58755e; color: #fff; font-weight: 600; }
.filtered-empty { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; margin-top: 12px; padding: 14px 12px; border-radius: 8px; background: #f7f8f3; color: #687665; font-size: 13px; }
.filter-reset { margin: 0; padding: 6px 12px; border-radius: 7px; background: #eef1e8; color: #3c5441; font-size: 12px; line-height: 1.3; }
.filter-reset::after { border: 0; }
.table-row { display: grid; grid-template-columns: 88px 70px minmax(0, 1fr); align-items: start; gap: 8px; padding: 10px 8px; border-bottom: 1px solid #f0f3ea; font-size: 12px; }
.table-header { margin-top: 12px; background: #f0f3ea; border-radius: 8px 8px 0 0; color: #4e6750; font-weight: 700; }
.tag-cell { display: flex; flex-direction: column; align-items: flex-start; gap: 4px; }
.tag-emotion { display: inline-block; padding: 2px 6px; border-radius: 4px; }
.source-tag { font-size: 10px; color: #7b8b70; }
.entry-body { white-space: pre-wrap; overflow-wrap: anywhere; }
.empty-dashboard { display: flex; flex: 1 0 auto; flex-direction: column; justify-content: center; padding: 60px 20px; text-align: center; }
.plant-island { position: relative; width: 220px; height: 140px; margin: 0 auto 24px; border-radius: 50%; background: #e9efdf; }
.plant-island::after { content: ''; position: absolute; width: 50px; height: 70px; left: 50%; top: 20px; transform: translateX(-50%); background: #8fb5a4; border-radius: 50% 50% 0 0; }
.empty-title { color: #536649; font: 22px/1.6 "Noto Serif SC", serif; }
.empty-actions { display: flex; flex-wrap: wrap; justify-content: center; gap: 10px; margin-top: 16px; }
.empty-actions button { flex: 0 0 auto; margin: 0; }
.empty-actions .dashboard-primary { background: #58755e; color: #fff; }
@media (max-width: 760px) {
  .dashboard-heading { align-items: flex-start; flex-direction: column; }
  .stats-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .charts-grid { grid-template-columns: minmax(0, 1fr); }
  .donut-layout-wide { flex-direction: column; align-items: stretch; gap: 10px; }
  .donut-layout-wide .donut-circle { margin: 14px auto; }
  .stat-card, .chart-card { padding: 12px; }
  .empty-dashboard { padding: 36px 16px; }
}
/* #ifdef MP-WEIXIN */
.dashboard-heading { gap: 10px; margin: 12px 0 14px; }
.greeting { font-size: 24px; }
.dashboard-controls { align-self: stretch; }
.time-switcher { flex: 1; }
.time-switcher .range-option { flex: 1; min-height: 32px; padding: 6px 4px; }
.refresh-btn { min-height: 32px; padding: 6px 12px; }
.stats-grid { margin-bottom: 12px; }
.stat-card { padding: 10px; }
.stat-number { margin: 5px 0 3px; font-size: 27px; }
.stat-mood { font-size: 20px; line-height: 32px; }
.empty-dashboard { padding: 18px 12px; }
.plant-island { width: 132px; height: 80px; margin-bottom: 12px; }
.plant-island::after { width: 32px; height: 42px; top: 13px; }
.empty-title { font-size: 18px; }
.empty-actions button { padding: 7px 12px; font-size: 13px; line-height: 1.5; }
.chart-wrapper { height: 225px; }
.table-row { grid-template-columns: 75px 52px minmax(0, 1fr); gap: 5px; padding: 9px 4px; }
/* #endif */
</style>
