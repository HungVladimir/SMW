<template>
  <form class="incident-filters" @submit.prevent="applyFilters">
    <div class="incident-search">
      <label for="admin-incident-search">{{ t('admin.incidents.search') }}</label>
      <SearchInput
        v-model="keyword"
        input-id="admin-incident-search"
        :label="t('admin.incidents.search')"
        :maxlength="80"
        :placeholder="t('admin.incidents.searchPlaceholder')"
        @clear="submitSearch"
      />
    </div>
    <label>
      <span>{{ t('admin.incidents.site') }}</span>
      <select v-model="draft.site">
        <option value="">{{ t('admin.incidents.allSites') }}</option>
        <option v-for="site in sites" :key="site.key" :value="site.key">
          {{ site.label || site.key }}
        </option>
      </select>
    </label>
    <label>
      <span>{{ t('admin.incidents.function') }}</span>
      <select v-model="draft.category">
        <option value="">{{ t('admin.incidents.allCategories') }}</option>
        <option v-for="category in categories" :key="category" :value="category">
          {{ categoryLabel(category) }}
        </option>
      </select>
    </label>
    <label>
      <span>{{ t('admin.incidents.time') }}</span>
      <select v-model.number="draft.days">
        <option v-for="days in timeWindows" :key="days" :value="days">
          {{ t('admin.incidents.lastDays', { days }) }}
        </option>
      </select>
    </label>
    <button class="incident-filter-submit" type="submit">{{ t('admin.incidents.apply') }}</button>
  </form>

  <p v-if="error" class="incident-panel-error" role="alert">{{ error }}</p>
  <p v-else-if="loading && !history" class="incident-empty" role="status">
    <LoadingIndicator>{{ t('admin.incidents.loading') }}</LoadingIndicator>
  </p>
  <p v-else-if="!items.length" class="incident-empty">{{ t('admin.incidents.empty') }}</p>
  <template v-else>
    <div class="incident-list-meta" role="status">
      <span>{{ t('admin.incidents.total', { count: history?.total ?? items.length }) }}</span>
      <span>{{ t('admin.incidents.timeZone') }}</span>
    </div>
    <ul class="incident-list" :aria-busy="loading">
      <li v-for="item in items" :key="item.request_id">
        <details class="incident-card">
          <summary>
            <div class="incident-summary-heading">
              <UiIcon
                name="warning-outline"
                class="incident-marker"
                :class="{ 'is-error': item.status >= 500 }"
              />
              <div>
                <strong>{{ incidentTitle(item) }}</strong>
                <div class="incident-summary-meta">
                  <span>{{ categoryLabel(item.category) }}</span>
                  <span v-if="item.site" class="incident-site">{{ displaySite(item.site) }}</span>
                </div>
              </div>
            </div>
            <time :datetime="item.occurred_at">{{ displayTime(item.occurred_at) }}</time>
            <span class="incident-chevron" aria-hidden="true"></span>
          </summary>
          <div class="incident-details">
            <section class="incident-guide">
              <h3>{{ t('admin.incidents.resolution') }}</h3>
              <p>{{ guideText(item.guide) }}</p>
              <template v-if="item.stage === 'migration_destination'">
                <p class="incident-follow-up">{{ guideText('migrationPartial') }}</p>
                <button class="incident-site-action" type="button" @click="openSiteChanges">
                  {{ t('admin.incidents.openSiteChanges') }}
                </button>
              </template>
            </section>
            <dl class="incident-diagnostics">
              <dt>{{ t('admin.incidents.requestId') }}</dt>
              <dd>
                <code>{{ item.request_id }}</code>
              </dd>
              <dt>{{ t('admin.incidents.code') }}</dt>
              <dd>
                <code>{{ item.code }}</code>
              </dd>
              <dt>{{ t('admin.incidents.source') }}</dt>
              <dd>{{ t(`admin.incidents.sources.${item.origin}`) }}</dd>
              <dt>{{ t('admin.incidents.actor') }}</dt>
              <dd>
                {{ item.actor_email || item.actor_uuid || t('admin.incidents.actorUnknown') }}
              </dd>
              <template v-if="item.status">
                <dt>{{ t('admin.incidents.endpoint') }}</dt>
                <dd>
                  <code>{{ item.method }} {{ item.route }}</code>
                </dd>
                <dt>{{ t('admin.incidents.responseStatus') }}</dt>
                <dd>{{ item.status }}</dd>
              </template>
              <template v-if="item.upstream_route">
                <dt>{{ t('admin.incidents.upstream') }}</dt>
                <dd>
                  <code>{{ item.upstream_method }} {{ item.upstream_route }}</code>
                </dd>
              </template>
              <template v-if="item.upstream_status">
                <dt>{{ t('admin.incidents.originalStatus') }}</dt>
                <dd>
                  {{ item.upstream_status }}
                  <span v-if="item.nested_status">{{
                    t('admin.incidents.nestedStatus', { status: item.nested_status })
                  }}</span>
                </dd>
              </template>
              <template v-if="item.stage">
                <dt>{{ t('admin.incidents.stage') }}</dt>
                <dd>{{ stageLabel(item.stage) }}</dd>
              </template>
              <template v-if="item.reason">
                <dt>{{ t('admin.incidents.reason') }}</dt>
                <dd>
                  <code>{{ item.reason }}</code>
                </dd>
              </template>
              <template v-if="item.fields">
                <dt>{{ t('admin.incidents.fields') }}</dt>
                <dd>
                  <code>{{ item.fields }}</code>
                </dd>
              </template>
            </dl>
          </div>
        </details>
      </li>
    </ul>
    <AdminHistoryPager :history="history" :loading="loading" @change-page="changePage" />
  </template>
</template>

<script setup>
import LoadingIndicator from '@/components/common/LoadingIndicator.vue'
import { reactive, ref } from 'vue'
import { i18n, languageTag, t } from '@/i18n/index.js'
import AdminHistoryPager from '@/components/common/AdminHistoryPager.vue'
import SearchInput from '@/components/common/SearchInput.vue'
import UiIcon from '@/components/common/UiIcon.vue'
import { useDebouncedSearch } from '@/composables/useDebouncedSearch.js'

const props = defineProps({
  filters: { type: Object, required: true },
  sites: { type: Array, required: true },
  items: { type: Array, required: true },
  history: { type: Object, default: null },
  loading: Boolean,
  error: { type: String, default: '' },
})
const emit = defineEmits(['apply', 'change-page', 'open-site-changes'])
const keyword = ref(props.filters.q)
const draft = reactive({
  site: props.filters.site,
  category: props.filters.category,
  days: props.filters.days,
})
const categories = [
  'identity',
  'account',
  'site_change',
  'directory',
  'audio',
  'release',
  'storage',
  'request',
  'system',
]
const timeWindows = [1, 7, 30]

/** Tra mã trong site, nhóm và khoảng thời gian đã áp dụng. Các lựa chọn trong form có nút Lọc riêng. */
function searchIncidents(query) {
  if (query !== props.filters.q) emit('apply', { ...props.filters, q: query })
}

const { submitSearch, cancelPendingSearch } = useDebouncedSearch(keyword, searchIncidents)

/** Áp dụng cả form khi bấm Lọc hoặc nhấn Enter, hủy lượt tự tìm đang chờ để tránh gọi trùng. */
function applyFilters() {
  cancelPendingSearch()
  emit('apply', { ...draft, q: keyword.value.trim() })
}

/** Phát trang người dùng muốn xem, giữ bộ lọc đang áp dụng. */
function changePage(page) {
  emit('change-page', page)
}

/** Chuyển đến tab xử lý yêu cầu chuyển site có sẵn. */
function openSiteChanges() {
  emit('open-site-changes')
}

/** Dịch tên nhóm theo giao diện đang dùng. */
function categoryLabel(category) {
  return t(`admin.incidents.categories.${category}`)
}

/** Ưu tiên tiêu đề dành riêng cho sự cố, sau đó dùng bản dịch backend hoặc tên nhóm. */
function incidentTitle(item) {
  const specific = `admin.incidents.titles.${item.code}`
  if (i18n.global.te(specific)) return t(specific)
  const translated = `errors.backend.${item.code}`
  return i18n.global.te(translated) ? t(translated) : categoryLabel(item.category)
}

/** Hiển thị hướng dẫn theo mã đã phân loại; hướng dẫn chung dùng cùng mã tra cứu. */
function guideText(guide) {
  const key = `admin.incidents.guides.${guide}`
  return i18n.global.te(key) ? t(key) : t('admin.incidents.guides.system')
}

/** Dịch bước kỹ thuật đã biết và giữ mã thô nếu phiên bản backend mới hơn. */
function stageLabel(stage) {
  const key = `admin.incidents.stages.${stage}`
  return i18n.global.te(key) ? t(key) : stage
}

/** Hiện nhãn đã cấu hình, giữ được khóa site của các bản ghi lịch sử. */
function displaySite(siteKey) {
  /** So sánh đúng khóa site, tránh ghép nhãn từ site có tên gần giống. */
  function matchesSite(site) {
    return site.key === siteKey
  }
  return props.sites.find(matchesSite)?.label || siteKey
}

/** Định dạng thời gian sự cố theo giờ Việt Nam để mọi người đối chiếu cùng một mốc. */
function displayTime(value) {
  const time = new Date(value)
  if (Number.isNaN(time.getTime())) return ''
  return new Intl.DateTimeFormat(languageTag.value, {
    timeZone: 'Asia/Ho_Chi_Minh',
    dateStyle: 'short',
    timeStyle: 'medium',
  }).format(time)
}
</script>

<style scoped>
.incident-filters {
  display: grid;
  grid-template-columns: minmax(200px, 2fr) repeat(3, minmax(105px, 1fr)) auto;
  align-items: end;
  gap: 10px;
  margin: 14px 0 20px;
}
.incident-filters label,
.incident-search {
  display: grid;
  gap: 5px;
  color: #475569;
  font-size: 0.82rem;
  font-weight: 600;
}
.incident-search {
  --search-input-height: 36px;
  --search-input-radius: 8px;
}

.incident-filters select,
.incident-filter-submit {
  min-height: 36px;
  width: 100%;
  min-width: 0;
  padding: 6px 9px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  background: #fff;
  color: #1e293b;
  font: inherit;
}
.incident-filter-submit {
  background: #1d4ed8;
  border-color: #1d4ed8;
  color: #fff;
  font-weight: 600;
  cursor: pointer;
}
.incident-filter-submit:hover {
  background: #1e40af;
}
.incident-panel-error,
.incident-empty {
  padding: 18px 12px;
  border-radius: 10px;
  background: #f8fafc;
  color: #475569;
  text-align: center;
}
.incident-panel-error {
  background: #fef2f2;
  color: #991b1b;
}
.incident-list-meta {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
  color: #475569;
  font-size: 0.8rem;
}
.incident-list {
  display: grid;
  gap: 8px;
  list-style: none;
}
.incident-card {
  overflow: hidden;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
}
.incident-card summary {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  align-items: center;
  gap: 12px;
  padding: 12px;
  cursor: pointer;
  list-style: none;
}
.incident-card summary::-webkit-details-marker {
  display: none;
}
.incident-card summary:hover,
.incident-card[open] summary {
  background: #f8fafc;
}
.incident-card summary:focus-visible {
  outline: 2px solid #2563eb;
  outline-offset: -2px;
}
.incident-summary-heading {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  overflow-wrap: anywhere;
}
.incident-summary-heading strong {
  font-size: 0.92rem;
  color: #0f172a;
}
.incident-summary-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 3px;
  color: #475569;
  font-size: 0.78rem;
}
.incident-marker,
.incident-chevron {
  flex: none;
  width: 16px;
  height: 16px;
  color: #64748b;
}
.incident-marker {
  margin-top: 2px;
  color: #a16207;
}
.incident-marker.is-error {
  color: #b91c1c;
}
.incident-chevron {
  width: 8px;
  height: 8px;
  margin: 0 4px 3px 0;
  border-inline-end: 2px solid;
  border-bottom: 2px solid;
  transform: rotate(45deg);
}
.incident-card[open] .incident-chevron {
  transform: rotate(225deg);
}
.incident-site {
  padding: 2px 6px;
  border-radius: 5px;
  background: #eaf2ff;
  color: #1e40af;
}
.incident-card time {
  color: #475569;
  text-align: right;
  font-size: 0.8rem;
}
.incident-details {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 16px;
  padding: 12px;
}
.incident-guide {
  padding: 12px;
  border-radius: 8px;
  background: #eff6ff;
  color: #1e3a5f;
}
.incident-guide h3 {
  margin-bottom: 6px;
  font-size: 0.9rem;
}
.incident-guide p {
  font-size: 0.85rem;
  line-height: 1.5;
}
.incident-follow-up {
  margin-top: 8px;
}
.incident-site-action {
  margin-top: 10px;
  border: 0;
  background: transparent;
  color: #1d4ed8;
  text-decoration: underline;
  cursor: pointer;
  font: inherit;
}
.incident-diagnostics {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  align-content: start;
  gap: 7px 10px;
  font-size: 0.8rem;
}
.incident-diagnostics dt {
  color: #475569;
  font-weight: 600;
}
.incident-diagnostics dd {
  color: #0f172a;
  overflow-wrap: anywhere;
}
.incident-diagnostics code {
  font-family: ui-monospace, monospace;
  font-size: 0.78rem;
}
@media (max-width: 850px) {
  .incident-filters {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .incident-search {
    grid-column: 1 / -1;
  }
}
@media (max-width: 620px) {
  .incident-details {
    grid-template-columns: minmax(0, 1fr);
  }
  .incident-card summary {
    grid-template-columns: minmax(0, 1fr) auto;
  }
  .incident-card time {
    grid-row: 2;
    grid-column: 1;
    text-align: left;
  }
  .incident-chevron {
    grid-row: 1;
    grid-column: 2;
  }
}
</style>
