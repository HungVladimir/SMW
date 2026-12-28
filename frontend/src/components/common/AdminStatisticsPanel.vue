<template>
  <div class="statistics-filters" role="group" :aria-label="t('admin.statistics.sites')">
    <button
      v-for="option in siteOptions"
      :key="option.key"
      type="button"
      :class="{ selected: site === option.key }"
      :aria-pressed="site === option.key"
      @click="$emit('site', option.key)"
    >
      {{ option.label }}
    </button>
  </div>

  <section class="statistics-block">
    <div class="statistics-heading">
      <div>
        <h3>{{ t('admin.statistics.daily') }}</h3>
        <p>{{ t('admin.incidents.timeZone') }}</p>
      </div>
      <form class="statistics-range" @submit.prevent="applyFilters">
        <label class="statistics-date">
          {{ t('admin.statistics.fromDate') }}
          <input v-model="draft.from" type="date" :max="getVietnamDate()" required />
        </label>
        <label class="statistics-date">
          {{ t('admin.statistics.toDate') }}
          <input
            v-model="draft.to"
            type="date"
            :min="draft.from"
            :max="getVietnamDate()"
            required
          />
        </label>
        <button type="submit" class="statistics-action primary" :disabled="loadingDaily">
          {{ t('admin.incidents.apply') }}
        </button>
        <button
          type="button"
          class="statistics-action"
          :disabled="!daily?.days?.length || loadingDaily || dailyError || copying"
          @click="$emit('copy')"
        >
          <LoadingIndicator v-if="copying" />
          {{ t('admin.statistics.copy') }}
        </button>
      </form>
    </div>
    <p v-if="copyError" class="statistics-note" role="alert">
      {{ t('admin.statistics.copyFailed') }}
    </p>
    <p v-if="invalidRange" class="statistics-note" role="alert">
      {{ t('admin.statistics.rangeInvalid') }}
    </p>
    <p v-if="dailyError" class="statistics-note" role="alert">
      {{ t('admin.statistics.dailyFailed') }}
    </p>
    <p v-else-if="loadingDaily && !daily" class="statistics-note" role="status">
      <LoadingIndicator>{{ t('admin.statistics.loading') }}</LoadingIndicator>
    </p>
    <p v-else-if="daily" class="statistics-period">
      {{
        t('admin.statistics.reportRange', {
          from: displayDate(daily.from),
          to: displayDate(daily.to),
        })
      }}
    </p>
    <dl v-if="daily" class="statistics-metrics">
      <div v-for="metric in metrics" :key="metric.key" class="statistics-metric">
        <dt><UiIcon :name="metric.icon" />{{ t(`admin.statistics.${metric.key}`) }}</dt>
        <dd>{{ displayStatisticsMetric(dailyError ? null : daily, metric) }}</dd>
      </div>
    </dl>
    <template v-if="daily && !dailyError">
      <p class="statistics-note">{{ t('admin.statistics.accountTotalHint') }}</p>
      <p v-if="!daily.calls" class="statistics-note" role="status">
        {{ t('admin.statistics.callsUnavailable') }}
      </p>
      <p v-else-if="daily.calls.talk_seconds == null" class="statistics-note" role="status">
        {{ t('admin.statistics.talkUnavailable') }}
      </p>
      <div v-if="daily.days.length > 1" class="statistics-table-scroll">
        <table class="statistics-table">
          <thead>
            <tr>
              <th scope="col">{{ t('admin.statistics.day') }}</th>
              <th v-for="metric in metrics" :key="metric.key" scope="col">
                {{ t(`admin.statistics.${metric.key}`) }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="day in daily.days" :key="day.date">
              <th scope="row">{{ displayDate(day.date) }}</th>
              <td v-for="metric in metrics" :key="metric.key">
                {{ displayStatisticsMetric(day, metric) }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </section>

  <section class="statistics-block">
    <div class="statistics-heading">
      <div>
        <h3>{{ t('admin.statistics.current') }}</h3>
        <p v-if="presence?.checked_at">
          {{ t('admin.statistics.checkedAt', { time: checkedTime }) }}
        </p>
      </div>
      <slot name="refresh-presence" />
    </div>
    <p v-if="presenceError" class="statistics-note" role="alert">
      {{ t('admin.statistics.presenceFailed') }}
    </p>
    <p v-else-if="!presence && !loadingPresence" class="statistics-note">
      {{ t('admin.statistics.presencePrompt') }}
    </p>
    <p v-else-if="presence && !presence.sites.length" class="statistics-note">
      {{ t('admin.statistics.noSites') }}
    </p>
    <div v-if="presence?.sites.length" class="statistics-sites">
      <div v-for="summary in visibleSummaries" :key="summary.key" class="statistics-site">
        <h4>{{ summary.label }}</h4>
        <p v-if="!summary.available" class="statistics-site-error">
          {{ t('admin.statistics.siteUnavailable') }}
        </p>
        <dl v-else class="statistics-site-values">
          <div v-for="key in presenceStatuses" :key="key">
            <dt><span class="statistics-dot" :class="key"></span>{{ t(`presenceUi.${key}`) }}</dt>
            <dd>{{ summary[key] }}</dd>
          </div>
        </dl>
        <p v-if="summary.available && summary.unknown" class="statistics-note">
          {{ t('admin.statistics.presencePartial') }}
        </p>
      </div>
    </div>
  </section>
</template>

<script setup>
import { computed, reactive, ref } from 'vue'
import LoadingIndicator from '@/components/common/LoadingIndicator.vue'
import UiIcon from '@/components/common/UiIcon.vue'
import { languageTag, t } from '@/i18n/index.js'
import { formatStatisticsDate, getVietnamDate } from '@/utils/statisticsDate.js'
import { displayStatisticsMetric, statisticsMetrics as metrics } from '@/utils/statisticsMetrics.js'

const props = defineProps({
  sites: { type: Array, required: true },
  site: { type: String, required: true },
  range: { type: Object, required: true },
  daily: { type: Object, default: null },
  presence: { type: Object, default: null },
  loadingDaily: Boolean,
  loadingPresence: Boolean,
  dailyError: Boolean,
  presenceError: Boolean,
  copying: Boolean,
  copyError: Boolean,
})
const emit = defineEmits(['site', 'apply-range', 'copy'])
const draft = reactive({ ...props.range })
const invalidRange = ref(false)
const presenceStatuses = ['online', 'offline']
/** Lấy danh sách hai site thuộc báo cáo từ cấu hình đã tải cho Admin. */
function getSiteOptions() {
  return [{ key: 'all', label: t('admin.statistics.all') }, ...props.sites.filter(isStatisticsSite)]
}
const siteOptions = computed(getSiteOptions)

/** Giới hạn bộ lọc vào site V1/V3 dù cổng Admin còn quản lý các tenant khác. */
function isStatisticsSite(site) {
  return site.key === 'v1' || site.key === 'v3'
}

/** Cộng hai site khi cả hai khả dụng; site lỗi vẫn có thẻ riêng để nhận ra dữ liệu thiếu. */
function summarizeSites() {
  const summaries = props.presence?.sites || []
  if (props.site !== 'all' || summaries.length < 2) return summaries
  const combined = {
    key: 'all',
    label: t('admin.statistics.all'),
    available: true,
    online: 0,
    offline: 0,
    unknown: 0,
  }
  for (const summary of summaries) {
    combined.available &&= summary.available
    for (const status of presenceStatuses) combined[status] += summary[status]
    combined.unknown += summary.unknown
  }
  return [combined, ...summaries]
}
const visibleSummaries = computed(summarizeSites)

/** Hiển thị thời điểm kiểm tra gần nhất bằng cùng múi giờ với thống kê ngày. */
function displayCheckedTime() {
  if (!props.presence?.checked_at) return ''
  return new Intl.DateTimeFormat(languageTag.value, {
    timeZone: 'Asia/Ho_Chi_Minh',
    timeStyle: 'medium',
  }).format(new Date(props.presence.checked_at))
}
const checkedTime = computed(displayCheckedTime)

/** Hiển thị ngày báo cáo theo ngôn ngữ của Admin và giữ nguyên ngày theo múi giờ Việt Nam. */
function displayDate(day) {
  return formatStatisticsDate(day, languageTag.value)
}

/** Kiểm tra giới hạn khoảng đã chọn trước khi View tải dữ liệu. */
function applyFilters() {
  const elapsedDays = (Date.parse(draft.to) - Date.parse(draft.from)) / 86400000
  invalidRange.value = !Number.isFinite(elapsedDays) || elapsedDays < 0 || elapsedDays >= 366
  if (!invalidRange.value) emit('apply-range', { ...draft })
}
</script>

<style scoped>
.statistics-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.statistics-filters button,
.statistics-action,
.statistics-date input {
  padding: 7px 12px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  background: #fff;
  color: #334155;
  font: inherit;
}
.statistics-filters button {
  cursor: pointer;
}
.statistics-range {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 8px;
}
.statistics-action {
  cursor: pointer;
}
.statistics-action.primary {
  background: #1d4ed8;
  border-color: #1d4ed8;
  color: #fff;
}
.statistics-action:disabled {
  opacity: 0.55;
  cursor: default;
}
.statistics-period {
  font-size: 0.85rem;
  color: #475569;
}
.statistics-table-scroll {
  overflow: auto;
  max-height: 24rem;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
}
.statistics-table {
  width: 100%;
  border-collapse: collapse;
  white-space: nowrap;
  color: #334155;
  font-size: 0.83rem;
}
.statistics-table th,
.statistics-table td {
  padding: 8px 12px;
  border-bottom: 1px solid #e2e8f0;
  text-align: right;
}
.statistics-table td {
  font-variant-numeric: tabular-nums;
}
.statistics-table th:first-child {
  text-align: left;
}
.statistics-table thead th {
  position: sticky;
  top: 0;
  background: #f1f5f9;
}
.statistics-filters button:hover,
.statistics-filters button.selected {
  border-color: #93c5fd;
  background: #eff6ff;
  color: #1d4ed8;
}
.statistics-block {
  display: grid;
  gap: 12px;
  padding-top: 15px;
  border-top: 1px solid #e2e8f0;
}
.statistics-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}
.statistics-heading h3 {
  color: #0f172a;
  font-size: 1rem;
}
.statistics-heading p,
.statistics-note,
.statistics-site-error {
  color: #475569;
  font-size: 0.85rem;
}
.statistics-note {
  padding: 10px;
  background: #f8fafc;
  border-radius: 8px;
}
.statistics-date {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  color: #334155;
  font-size: 0.85rem;
}
.statistics-sites,
.statistics-metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 186px), 1fr));
  gap: 10px;
}
.statistics-metrics {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}
.statistics-site,
.statistics-metric {
  padding: 12px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
}
.statistics-site h4 {
  margin-bottom: 6px;
  color: #0f172a;
  font-size: 0.9rem;
}
.statistics-site-values {
  display: grid;
  gap: 4px;
}
.statistics-site-values div {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 0.84rem;
}
.statistics-site-values dt,
.statistics-metric dt {
  display: flex;
  align-items: center;
  gap: 7px;
  color: #334155;
}
.statistics-site-values dd,
.statistics-metric dd {
  color: #0f172a;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}
.statistics-metric dt {
  font-size: 0.85rem;
}
.statistics-metric {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 5px;
}
.statistics-metric dd {
  font-size: 1.3rem;
}
.statistics-metric :deep(.ui-icon) {
  flex: none;
}
.statistics-dot {
  display: inline-block;
  flex: none;
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.statistics-dot.online {
  background: #15803d;
}
.statistics-dot.offline {
  background: #64748b;
}
@media (max-width: 640px) {
  .statistics-metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
