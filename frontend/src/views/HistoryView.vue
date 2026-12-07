<template>
  <div class="history-container">
    <!-- Header Toolbar -->
    <div class="history-header">
      <div class="header-left">
        <h1>{{ t('navigationUi.history') }}</h1>
        <span class="sub-title">{{ t('historyUi.subtitle') }}</span>
      </div>

      <div class="header-filters">
        <!-- Ô tìm kiếm -->
        <div class="search-box">
          <UiIcon name="search" class="search-icon" />
          <input
            v-model="searchQuery"
            type="text"
            :placeholder="t('historyUi.search')"
            class="search-input"
          />
          <button
            v-if="searchQuery"
            class="btn-clear-search"
            :aria-label="t('historyUi.clearSearch')"
            @click="clearSearchQuery"
          >
            <UiIcon name="close-heavy" />
          </button>
        </div>

        <!-- Lọc theo ngày trong phạm vi 1 tháng gần nhất -->
        <div class="date-filter-box">
          <label for="history-filter-date">{{ t('historyUi.dateFilter') }}</label>
          <input
            id="history-filter-date"
            v-model="filterDate"
            type="date"
            class="date-input"
            :min="historyDateRange.minDate"
            :max="historyDateRange.maxDate"
            :title="t('historyUi.dateRange', displayDateRange)"
          />
          <button
            v-if="filterDate"
            class="btn-clear-date"
            :title="t('historyUi.clearDate')"
            @click="clearFilterDate"
          >
            <UiIcon name="close-heavy" />
          </button>
        </div>

        <!-- Nút làm mới -->
        <button class="btn-refresh" :title="t('historyUi.refreshTitle')" @click="retryFetchHistory">
          <UiIcon name="refresh" /> {{ t('historyUi.refresh') }}
        </button>
      </div>
    </div>

    <!-- Navigation Tabs & Bộ lọc trạng thái -->
    <div class="tabs-toolbar">
      <div class="tabs-group">
        <button :class="['tab-btn', { active: currentTab === 'all' }]" @click="currentTab = 'all'">
          {{ t('common.all') }} <span class="tab-badge">{{ counts.all }}</span>
        </button>

        <button
          :class="['tab-btn', { active: currentTab === 'incomings' }]"
          @click="currentTab = 'incomings'"
        >
          {{ t('historyUi.inboundTab') }} <span class="tab-badge">{{ counts.incomings }}</span>
        </button>

        <button
          :class="['tab-btn', { active: currentTab === 'outgoings' }]"
          @click="currentTab = 'outgoings'"
        >
          {{ t('historyUi.outboundTab') }} <span class="tab-badge">{{ counts.outgoings }}</span>
        </button>

        <button
          :class="['tab-btn', { active: currentTab === 'missed' }]"
          @click="currentTab = 'missed'"
        >
          {{ t('historyUi.missedTab') }} <span class="tab-badge danger">{{ counts.missed }}</span>
        </button>
      </div>
    </div>

    <!-- Trạng thái Loading -->
    <div v-if="loading" class="state-message">
      <div class="spinner"></div>
      <p>{{ t('historyUi.loading') }}</p>
    </div>

    <!-- Trạng thái Lỗi tải dữ liệu khi chưa có bản ghi nào để hiển thị -->
    <div v-else-if="loadError && calls.length === 0" class="state-message error" role="alert">
      <div class="empty-icon"><UiIcon name="warning" /></div>
      <p class="error-title">{{ t('historyUi.errorTitle') }}</p>
      <p class="error-desc">{{ translateError(loadError, 'historyUi.loadFailed') }}</p>
      <button class="btn-retry" @click="retryFetchHistory">
        <UiIcon name="refresh" /> {{ t('common.retry') }}
      </button>
    </div>

    <template v-else>
      <!-- Cảnh báo lỗi làm mới nếu vẫn còn dữ liệu tạm trong RAM -->
      <div v-if="loadError" class="inline-error-banner" role="alert">
        <span>{{ translateError(loadError, 'historyUi.loadFailed') }}</span>
        <button class="btn-retry-inline" @click="retryFetchHistory">
          {{ t('common.retry') }}
        </button>
      </div>

      <!-- Trạng thái Không có dữ liệu -->
      <div v-if="filteredCalls.length === 0" class="state-message empty">
        <div class="empty-icon"><UiIcon name="history" /></div>
        <p v-if="isFilterDateOutOfRange">
          {{ t('historyUi.outOfRange', displayDateRange) }}
        </p>
        <p v-else>{{ t('historyUi.empty') }}</p>
      </div>

      <!-- Danh sách cuộc gọi -->
      <div v-else class="history-list">
        <div
          v-for="call in filteredCalls"
          :key="call.id"
          class="history-card"
          :class="{
            missed: call.status === 'missed',
          }"
        >
          <div class="history-card-body">
            <!-- Khối Avatar người gọi -->
            <div class="avatar-box" :class="call.direction">
              <UserAvatar
                class="history-avatar-media"
                :name="historyName(call)"
                :email="historyAvatarEmail(call)"
                size="org"
                transparent-fallback
              />
              <UiIcon
                name="call-inbound"
                v-if="call.direction === 'inbound'"
                class="direction-arrow inbound"
              />
              <UiIcon name="call-outbound" v-else class="direction-arrow outbound" />
            </div>

            <!-- Khối Thông tin chi tiết cuộc gọi -->
            <div class="history-meta">
              <div class="meta-line">
                <span class="meta-label">{{ t('historyUi.date') }}</span>
                <strong class="meta-value date-val">{{ formatHistoryDate(call.date) }}</strong>
              </div>
              <div class="meta-line">
                <span class="meta-label">{{ t('historyUi.duration') }}</span>
                <span class="meta-value duration-val">{{ formatDuration(call.duration) }}</span>
              </div>
              <div class="meta-line">
                <span class="meta-label">{{ t('historyUi.direction') }}</span>
                <span :class="['direction-tag', call.direction]">
                  {{
                    t(
                      call.direction === 'inbound'
                        ? 'logic.history.inbound'
                        : 'logic.history.outbound',
                    )
                  }}
                </span>
              </div>
              <div class="meta-line">
                <span class="meta-label">{{ t('historyUi.status') }}</span>
                <span :class="['status-tag', call.status]">
                  {{ historyStatus(call) }}
                </span>
              </div>
            </div>

            <!-- Khối Tên nhân viên & Máy lẻ nội bộ -->
            <div class="contact-info">
              <div class="contact-name">{{ historyName(call) }}</div>
              <div class="contact-ext">
                <span class="ext-badge">{{
                  t('callUi.extension', { extension: call.extension || '---' })
                }}</span>
              </div>
              <div v-if="historyDepartment(call)" class="contact-dept">
                {{ historyDepartment(call) }}
              </div>
            </div>

            <!-- Các nút thao tác nhanh -->
            <div class="history-actions">
              <!-- Nút gọi lại nhanh -->
              <button
                class="btn-action btn-callback"
                :title="t('historyUi.callBackTitle')"
                @click="handleCallback(call)"
              >
                <UiIcon name="phone-text" class="action-icon" />
                <span class="action-text">{{ t('historyUi.callBack') }}</span>
              </button>
            </div>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { t, translateError, languageTag } from '@/i18n/index.js'
import UiIcon from '@/components/common/UiIcon.vue'
import { ref, computed, onMounted, onUnmounted, onActivated } from 'vue'
import { useRouter } from 'vue-router'
import { contactService, historyService } from '@/services/index.js'
import { getRecentHistoryRange, isRecordWithinRange } from '@/services/data/historyService.js'
import { logger } from '@/services/common/loggerService.js'
import { captureSessionContext, isSessionContextCurrent } from '@/services/auth/sessionScope.js'
import { isWazoUserUuid } from '@/utils/contactMapper.js'
import { normalizeExtension } from '@/utils/callPolicy.js'
import UserAvatar from '@/components/common/UserAvatar.vue'

const router = useRouter()

const loading = ref(false)
const loadError = ref(null)
const currentTab = ref('all') // 'all' | 'incomings' | 'outgoings' | 'missed'
const searchQuery = ref('')
const filterDate = ref('')
const historyDateRange = ref(getRecentHistoryRange())

const calls = ref([])

/** Định dạng ngày lọc theo ngôn ngữ hiện tại, giữ nguyên giá trị ISO dùng cho bộ lọc. */
const dateFormatter = computed(
  () => new Intl.DateTimeFormat(languageTag.value, { dateStyle: 'short' }),
)

/** Hiển thị thời điểm gọi theo ngày giờ địa phương và ngôn ngữ hiện tại. */
const timestampFormatter = computed(
  () => new Intl.DateTimeFormat(languageTag.value, { dateStyle: 'short', timeStyle: 'medium' }),
)

/** Định dạng chuỗi ngày hoặc thời điểm cục bộ; giữ giá trị gốc nếu bản ghi không phân tích được. */
function formatHistoryDate(value) {
  if (!value) return ''
  const hasTime = value.length > 10
  const date = new Date(hasTime ? value.replace(' ', 'T') : value + 'T00:00:00')
  if (Number.isNaN(date.getTime())) return value
  return (hasTime ? timestampFormatter : dateFormatter).value.format(date)
}

/** Cung cấp hai mốc ngày hiển thị trong hướng dẫn lọc lịch sử. */
const displayDateRange = computed(() => ({
  start: formatHistoryDate(historyDateRange.value.minDate),
  end: formatHistoryDate(historyDateRange.value.maxDate),
}))

/**
 * Chỉ đối chiếu liên hệ đã hydrate cho bản ghi CDR khi UUID khớp và máy lẻ hiện tại trên
 * danh bạ không trỏ sang số khác với số ghi trên bản ghi (tránh hiển thị ảnh/tên người khác).
 */
function resolveMatchedHistoryContact(call) {
  if (!call?.peerUuid) return null
  const contact = contactService.findContactByUuid(call.peerUuid)
  if (!contact) return null
  const cdrExtension = normalizeExtension(call.extension)
  const contactExtension = normalizeExtension(contact.number)
  if (cdrExtension && contactExtension && cdrExtension !== contactExtension) {
    return null
  }
  return contact
}

/** Ưu tiên tên chuẩn (Họ đệm + Tên) từ danh bạ đã khớp UUID/máy lẻ, fallback về tên trên CDR. */
function historyName(call) {
  const contact = resolveMatchedHistoryContact(call)
  if (contact?.name && !contact.nameIsFallback) return contact.name
  if (call.name && !call.nameIsFallback) return call.name
  if (call.extension) return t('callUi.extension', { extension: call.extension })
  return t('logic.history.externalNumber')
}

/** Dịch trạng thái theo mã CDR, dùng cờ nghe máy cho bản ghi cũ chưa có mã. */
function historyStatus(call) {
  if (call.status === 'declined') return t('logic.history.declined')
  if (call.status === 'missed') return t('logic.history.missed')
  return t(
    call.status === 'success' || call.answered ? 'logic.history.success' : 'logic.history.missed',
  )
}

/** Chỉ ghép bộ phận theo UUID đã khớp với số máy lẻ của bản ghi để tránh nhầm khi đổi chủ. */
function historyDepartment(call) {
  return resolveMatchedHistoryContact(call)?.dept || call.dept || ''
}

/** Đọc email theo UUID đã khớp với số máy lẻ để nạp avatar đúng người, giữ chữ cái khi lệch chủ. */
function historyAvatarEmail(call) {
  if (call.peerEmail) return call.peerEmail
  return resolveMatchedHistoryContact(call)?.email || ''
}

let historyRequest = 0
let callbackLaunchSequence = 0

/** Rút trích peerUuid hợp lệ của bản ghi CDR phục vụ tra cứu bộ phận và email còn thiếu. */
function extractCallPeerUuid(call) {
  return isWazoUserUuid(call.peerUuid) ? String(call.peerUuid).trim() : ''
}

/** Giữ lại UUID hợp lệ chưa có đủ thông tin phòng ban hoặc email trong bộ nhớ hiện tại. */
function needsContactLookup(uuid) {
  const contact = uuid && contactService.findContactByUuid(uuid)
  return Boolean(uuid && (!contact || !contact.dept || !contact.email))
}

/** Bổ sung hồ sơ (email, bộ phận) theo peerUuid từ backend danh bạ; không tra theo số máy lẻ. */
const hydrateHistoryContacts = async (list, request, context) => {
  const missingUuids = [...new Set(list.map(extractCallPeerUuid).filter(needsContactLookup))]
  if (!missingUuids.length) return
  try {
    await contactService.hydrateContactsByUuid(missingUuids)
    if (request !== historyRequest || !isSessionContextCurrent(context)) return
  } catch (err) {
    // Giữ lịch sử cuộc gọi đang hiển thị nếu nguồn danh bạ tạm thời chưa phản hồi.
    logger.warn('API', 'Chưa bổ sung được hồ sơ cho lịch sử cuộc gọi:', err)
  }
}

/** Nạp nhật ký CDR trong 1 tháng gần nhất từ HistoryService, hỗ trợ hiển thị tạm và bỏ kết quả muộn. */
const fetchHistory = async (force = false) => {
  const request = ++historyRequest
  const context = captureSessionContext()
  historyDateRange.value = getRecentHistoryRange()
  loadError.value = null

  // Optimistic rendering: nạp ngay dữ liệu trong RAM thuộc phạm vi 1 tháng nếu danh sách trống.
  if (calls.value.length === 0) {
    calls.value = historyService.getLocalHistory({ tab: 'all', withinOneMonth: true })
  }
  // Bật spinner khi người dùng bấm làm mới hoặc chưa có dữ liệu nào.
  if (force || calls.value.length === 0) {
    loading.value = true
  }
  try {
    const list = await historyService.getHistory({
      tab: 'all',
      limit: 100,
      forceRefresh: force,
      withinOneMonth: true,
    })
    // Chỉ tác vụ/callback còn thuộc đúng phiên và đúng thế hệ được dùng kết quả; bỏ dữ liệu đến
    // muộn sau hủy/đổi phiên.
    if (request !== historyRequest || !isSessionContextCurrent(context)) return
    loadError.value = null
    calls.value = [...list]
    void hydrateHistoryContacts(list, request, context)
  } catch (err) {
    // Bỏ qua lỗi của request cũ đã bị thay thế hoặc thuộc phiên đăng nhập trước.
    if (request !== historyRequest || !isSessionContextCurrent(context)) return
    if (err?.name === 'StaleSessionError') return
    logger.error('API', 'Lỗi khi tải lịch sử cuộc gọi:', err)
    if (force) {
      calls.value = historyService.getLocalHistory({ tab: 'all', withinOneMonth: true })
    }
    loadError.value = err
  } finally {
    // Chỉ tắt spinner khi đây vẫn là lượt tải mới nhất; tránh request cũ đến muộn tắt spinner của
    // lượt làm mới đang chạy.
    if (request === historyRequest) {
      loading.value = false
    }
  }
}

/** Xóa từ khóa tìm kiếm đang nhập trên thanh lọc lịch sử. */
function clearSearchQuery() {
  searchQuery.value = ''
}

/** Bỏ chọn ngày lọc để hiển thị toàn bộ bản ghi trong 1 tháng gần nhất. */
function clearFilterDate() {
  filterDate.value = ''
}

/** Chủ động tải lại toàn bộ lịch sử cuộc gọi từ máy chủ khi bấm Làm mới hoặc Thử lại. */
function retryFetchHistory() {
  fetchHistory(true)
}

/** Tải lại dữ liệu hiển thị khi service phát sự kiện CDR vừa thay đổi. */
const onCdrUpdated = (event) => {
  if (event?.detail) {
    calls.value = historyService.getLocalHistory({ tab: 'all', withinOneMonth: true })
  }
  fetchHistory(false)
}

/** Nạp lịch sử ban đầu và đăng ký lắng nghe sự kiện cập nhật CDR khi mount. */
function registerHistoryLifecycle() {
  fetchHistory(false)
  window.addEventListener('smartcall-cdr-updated', onCdrUpdated)
}

/** Làm mới danh sách khi màn lịch sử được KeepAlive mở lại. */
function refreshHistoryOnActivate() {
  fetchHistory(false)
}

/** Hủy mọi yêu cầu chờ và gỡ listener khi component bị unmount. */
function disposeHistoryLifecycle() {
  historyRequest += 1
  window.removeEventListener('smartcall-cdr-updated', onCdrUpdated)
}

onMounted(registerHistoryLifecycle)
onActivated(refreshHistoryOnActivate)
onUnmounted(disposeHistoryLifecycle)

/** Kiểm tra bản ghi CDR có hướng gọi đến hay không. */
function isInboundCall(call) {
  return call.direction === 'inbound'
}

/** Kiểm tra bản ghi CDR có hướng gọi đi hay không. */
function isOutboundCall(call) {
  return call.direction === 'outbound'
}

/** Kiểm tra bản ghi CDR thuộc nhóm cuộc gọi nhỡ hay không. */
function isMissedCall(call) {
  return call.status === 'missed' || (call.direction === 'inbound' && !call.answered)
}

/** Kiểm tra ngày lọc người dùng nhập có nằm ngoài phạm vi 1 tháng gần nhất hay không. */
function computeIsFilterDateOutOfRange() {
  if (!filterDate.value) return false
  return (
    filterDate.value < historyDateRange.value.minDate ||
    filterDate.value > historyDateRange.value.maxDate
  )
}

/** Cho biết ngày lọc hiện tại có vượt quá giới hạn 1 tháng được hỗ trợ hay không. */
const isFilterDateOutOfRange = computed(computeIsFilterDateOutOfRange)

/**
 * Lọc CDR trong phạm vi 1 tháng gần nhất, theo ngày và từ khóa trước khi tính tab/số đếm để
 * danh sách và thống kê dùng cùng một tập dữ liệu.
 */
function computeDateFilteredCalls() {
  const range = historyDateRange.value
  /** Chỉ giữ bản ghi phát sinh trong 1 tháng gần nhất để đồng bộ giới hạn tìm kiếm. */
  function isWithinOneMonth(call) {
    return isRecordWithinRange(call, range)
  }
  let list = calls.value.filter(isWithinOneMonth)

  if (filterDate.value) {
    // Ngày chọn vượt ngoài cửa sổ 1 tháng không được phép lọc nên trả về tập rỗng.
    if (isFilterDateOutOfRange.value) return []
    /** Giữ lại các bản ghi khớp ngày được chọn theo tiền tố ISO date. */
    function matchesSelectedDate(call) {
      return Boolean(call.date && call.date.startsWith(filterDate.value))
    }
    list = list.filter(matchesSelectedDate)
  }
  if (searchQuery.value.trim()) {
    const q = searchQuery.value.toLowerCase().trim()
    /** Khớp từ khóa với tên liên hệ, số máy lẻ hoặc bộ phận đã chuẩn hóa. */
    function matchesHistorySearch(call) {
      return (
        historyName(call).toLowerCase().includes(q) ||
        Boolean(call.extension && call.extension.includes(q)) ||
        historyDepartment(call).toLowerCase().includes(q)
      )
    }
    list = list.filter(matchesHistorySearch)
  }
  return list
}

/** Danh sách CDR đã qua lọc ngày và từ khóa tìm kiếm dùng chung cho bảng và các bộ đếm tab. */
const dateFilteredCalls = computed(computeDateFilteredCalls)

/** Đếm số lượng cuộc gọi theo từng tab trên đúng tập dữ liệu đã lọc ngày/từ khóa. */
function computeCallCounts() {
  const list = dateFilteredCalls.value
  return {
    all: list.length,
    incomings: list.filter(isInboundCall).length,
    outgoings: list.filter(isOutboundCall).length,
    missed: list.filter(isMissedCall).length,
  }
}

/** Bộ đếm hiển thị trên 4 tab lọc lịch sử cuộc gọi. */
const counts = computed(computeCallCounts)

/** Lọc tiếp danh sách CDR theo tab đang chọn (tất cả, gọi đến, gọi đi hoặc gọi nhỡ). */
function computeFilteredCalls() {
  const list = dateFilteredCalls.value
  if (currentTab.value === 'incomings') return list.filter(isInboundCall)
  if (currentTab.value === 'outgoings') return list.filter(isOutboundCall)
  if (currentTab.value === 'missed') return list.filter(isMissedCall)
  return list
}

/** Danh sách cuộc gọi cuối cùng hiển thị trên giao diện lịch sử. */
const filteredCalls = computed(computeFilteredCalls)

/** Định dạng thời lượng cuộc gọi sang mm:ss thông qua HistoryService. */
const formatDuration = (seconds) => {
  return historyService.formatDuration(seconds)
}

/** Điều hướng sang màn hình gọi và tự quay số lại cho bản ghi lịch sử được chọn. */
const handleCallback = (call) => {
  if (!call.extension) {
    window.dispatchEvent(
      new CustomEvent('app-toast', {
        detail: { type: 'warning', message: t('historyUi.noCallbackNumber') },
      }),
    )
    return
  }
  const cachedPeer = call.peerUuid ? contactService.findContactByUuid(call.peerUuid) : null
  const cdrExtension = normalizeExtension(call.extension)
  const cachedExtension = normalizeExtension(cachedPeer?.number)
  // Nếu UUID lưu trên CDR hiện đang gắn với số máy lẻ khác hẳn số cần gọi lại thì bỏ
  // expectedUuid cũ để CallService tra lại chủ sở hữu hiện tại trước khi quay số.
  const keepExpectedUuid = Boolean(
    call.peerUuid && (!cdrExtension || !cachedExtension || cdrExtension === cachedExtension),
  )
  callbackLaunchSequence += 1
  router.push({
    path: '/calls',
    query: {
      number: call.extension,
      autocall: 'true',
      callbackAt: String(callbackLaunchSequence),
      ...(keepExpectedUuid ? { peerUuid: call.peerUuid } : {}),
    },
  })
}
</script>

<style scoped>
.history-container {
  padding: 0;
  max-width: 1200px;
  margin: 0 auto;
}

/* Header & Filters */
.history-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 16px;
  margin-bottom: 20px;
}

.header-left h1 {
  font-size: 1.5rem;
  font-weight: 700;
  color: #1e293b;
  margin: 0 0 4px 0;
}

.sub-title {
  font-size: 0.875rem;
  color: #64748b;
}

.header-filters {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.search-box {
  position: relative;
  display: flex;
  align-items: center;
}

.search-icon {
  position: absolute;
  left: 12px;
  font-size: 0.85rem;
  color: #94a3b8;
}

.search-input {
  width: 280px;
  padding: 9px 36px 9px 36px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  font-size: 0.875rem;
  outline: none;
  background-color: #fff;
  transition: all 0.2s;
}

.search-input:focus {
  border-color: #0284c7;
  box-shadow: 0 0 0 3px rgba(2, 132, 199, 0.15);
}

.btn-clear-search {
  position: absolute;
  right: 10px;
  background: none;
  border: none;
  color: #94a3b8;
  cursor: pointer;
  font-size: 0.8rem;
}

.btn-clear-date {
  background: #f1f5f9;
  border: 1px solid #cbd5e1;
  color: #64748b;
  border-radius: 50%;
  width: 22px;
  height: 22px;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  font-size: 0.75rem;
  margin-left: 2px;
  transition: all 0.2s;
  flex-shrink: 0;
}

.btn-clear-date:hover {
  background: #e2e8f0;
  color: #0f172a;
}

.date-filter-box {
  position: relative;
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 0.85rem;
  color: #475569;
}

.date-input {
  padding: 8px 12px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  font-size: 0.85rem;
  background: #fff;
  outline: none;
}

.btn-refresh {
  padding: 9px 14px;
  background-color: #f1f5f9;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  font-size: 0.875rem;
  font-weight: 500;
  color: #334155;
  cursor: pointer;
  transition: all 0.2s;
}

.btn-refresh:hover {
  background-color: #e2e8f0;
  border-color: #94a3b8;
}

/* Tabs Toolbar */
.tabs-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  background: #f8fafc;
  padding: 6px;
  border-radius: 10px;
  border: 1px solid #e2e8f0;
  margin-bottom: 20px;
  flex-wrap: wrap;
  gap: 12px;
}

.tabs-group {
  display: flex;
  gap: 4px;
}

.tab-btn {
  padding: 9px 18px;
  font-size: 0.875rem;
  font-weight: 700;
  letter-spacing: 0.5px;
  border: none;
  background: transparent;
  color: #64748b;
  border-radius: 6px;
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: 8px;
  transition: all 0.2s;
}

.tab-btn:hover {
  background: #e2e8f0;
  color: #1e293b;
}

/* Nút tab Active */
.tab-btn.active {
  background-color: #0284c7;
  color: #ffffff;
  box-shadow: 0 2px 6px rgba(2, 132, 199, 0.3);
}

.tab-badge {
  font-size: 0.75rem;
  padding: 2px 6px;
  border-radius: 10px;
  background: rgba(0, 0, 0, 0.1);
  font-weight: 600;
}

.tab-btn.active .tab-badge {
  background: rgba(255, 255, 255, 0.25);
  color: #fff;
}

.tab-badge.danger {
  background: #fee2e2;
  color: #ef4444;
}

.tab-btn.active .tab-badge.danger {
  background: #ef4444;
  color: #fff;
}

/* Danh sách cuộc gọi */
.history-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.history-card {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 14px 20px;
  gap: 12px;
  transition: all 0.2s;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.04);
}

.history-card-body {
  display: flex;
  align-items: center;
  gap: 20px;
  width: 100%;
}

.history-card:hover {
  border-color: #cbd5e1;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.07);
  transform: translateY(-1px);
}

.history-card.missed {
  border-left: 4px solid #ef4444;
}

/* Avatar Box */
.avatar-box {
  width: 52px;
  height: 52px;
  border-radius: 10px;
  background-color: #334155;
  color: #fff;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  position: relative;
  flex-shrink: 0;
}

.avatar-box.inbound {
  background: linear-gradient(135deg, #0ea5e9, #0284c7);
}

.avatar-box.outbound {
  background: linear-gradient(135deg, #6366f1, #4f46e5);
}

.history-card.missed .avatar-box {
  background: linear-gradient(135deg, #f87171, #ef4444);
}

.history-avatar-media {
  border-radius: inherit;
  font-size: 0.95rem;
  font-weight: 700;
}

.direction-arrow {
  position: absolute;
  top: -4px;
  right: -4px;
  z-index: 2;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  font-size: 0.75rem;
  font-weight: 800;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 2px solid #fff;
}

.direction-arrow.inbound {
  background-color: #10b981;
  color: #fff;
}

.direction-arrow.outbound {
  background-color: #3b82f6;
  color: #fff;
}

/* History Metadata */
.history-meta {
  display: grid;
  grid-template-columns: auto 1fr;
  row-gap: 3px;
  column-gap: 8px;
  min-width: 240px;
  font-size: 0.85rem;
}

.meta-line {
  display: contents;
}

.meta-label {
  color: #64748b;
  font-weight: 500;
}

.meta-value {
  color: #1e293b;
}

.date-val {
  font-family: monospace;
  font-size: 0.85rem;
}

.duration-val {
  font-weight: 600;
  color: #0284c7;
}

.direction-tag {
  font-weight: 600;
  text-transform: capitalize;
}

.direction-tag.inbound {
  color: #059669;
}

.direction-tag.outbound {
  color: #2563eb;
}

.status-tag {
  font-weight: 600;
  display: inline-block;
  padding: 1px 8px;
  border-radius: 4px;
  font-size: 0.75rem;
  width: fit-content;
}

.status-tag.success {
  background: #dcfce7;
  color: #15803d;
}

.status-tag.missed {
  background: #fee2e2;
  color: #dc2626;
}

.status-tag.declined {
  background: #fef3c7;
  color: #d97706;
}

/* Contact Info Column */
.contact-info {
  flex: 1;
  padding: 0 10px;
}

.contact-name {
  font-size: 1rem;
  font-weight: 700;
  color: #1e293b;
  margin-bottom: 4px;
}

.contact-ext {
  margin-bottom: 4px;
}

.ext-badge {
  display: inline-block;
  background-color: #f1f5f9;
  border: 1px solid #e2e8f0;
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 0.8rem;
  font-weight: 600;
  color: #0284c7;
}

.contact-dept {
  font-size: 0.8rem;
  color: #64748b;
}

/* History Actions */
.history-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.btn-action {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 14px;
  border-radius: 8px;
  font-size: 0.85rem;
  font-weight: 600;
  cursor: pointer;
  border: 1px solid transparent;
  transition: all 0.2s;
}

.btn-callback {
  background-color: #ecfdf5;
  color: #059669;
  border-color: #a7f3d0;
}

.btn-callback:hover {
  background-color: #059669;
  color: #fff;
  border-color: #059669;
}

/* Loading, Error & Empty States */
.state-message {
  text-align: center;
  padding: 60px 20px;
  background: #fff;
  border-radius: 12px;
  border: 1px solid #e2e8f0;
}

.state-message.error {
  border-color: #fecaca;
  background: #fef2f2;
}

.error-title {
  margin: 0 0 6px 0;
  font-size: 1rem;
  font-weight: 700;
  color: #b91c1c;
}

.error-desc {
  margin: 0 0 16px 0;
  font-size: 0.9rem;
  color: #7f1d1d;
}

.btn-retry {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 16px;
  border-radius: 8px;
  border: 1px solid #fca5a5;
  background: #fff;
  color: #b91c1c;
  font-size: 0.875rem;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s;
}

.btn-retry:hover {
  background: #fee2e2;
}

.inline-error-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
  padding: 10px 14px;
  border-radius: 8px;
  border: 1px solid #fecaca;
  background: #fef2f2;
  color: #991b1b;
  font-size: 0.875rem;
}

.btn-retry-inline {
  padding: 5px 12px;
  border-radius: 6px;
  border: 1px solid #fca5a5;
  background: #fff;
  color: #b91c1c;
  font-size: 0.8rem;
  font-weight: 600;
  cursor: pointer;
  flex-shrink: 0;
}

.spinner {
  width: 36px;
  height: 36px;
  border: 3px solid #e2e8f0;
  border-top-color: #0284c7;
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
  margin: 0 auto 16px auto;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.empty-icon {
  font-size: 2.5rem;
  margin-bottom: 12px;
}

@media (max-width: 768px) {
  .history-card-body {
    flex-direction: column;
    align-items: flex-start;
    gap: 12px;
  }
}
</style>
