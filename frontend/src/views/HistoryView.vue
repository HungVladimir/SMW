<template>
  <div class="history-container">
    <header class="history-header">
      <h1 id="history-title">{{ t('navigationUi.history') }}</h1>
      <span>{{ t('historyUi.subtitle') }}</span>
    </header>

    <section class="history-panel" aria-labelledby="history-title">
      <div class="history-tabs" role="group" :aria-label="t('historyUi.direction')">
        <button
          v-for="tab in historyTabs"
          :key="tab.id"
          type="button"
          :aria-pressed="currentTab === tab.id"
          @click="currentTab = tab.id"
        >
          <UiIcon v-bind="tab.icon" width="16" height="16" />
          <span>{{ t(tab.label) }}</span>
          <span class="tab-badge">{{ counts[tab.id] }}</span>
        </button>
      </div>

      <div class="history-toolbar">
        <div class="history-search">
          <UiIcon name="search-outline" />
          <input
            v-model="searchQuery"
            type="search"
            inputmode="search"
            :aria-label="t('historyUi.search')"
            :placeholder="t('historyUi.search')"
          />
          <button
            v-if="searchQuery"
            type="button"
            class="btn-clear-filter"
            :aria-label="t('historyUi.clearSearch')"
            :title="t('historyUi.clearSearch')"
            @click="clearSearchQuery"
          >
            <UiIcon name="close" width="16" height="16" />
          </button>
        </div>

        <button
          type="button"
          class="btn-refresh"
          :aria-label="t('historyUi.refresh')"
          :title="t('historyUi.refreshTitle')"
          @click="retryFetchHistory"
        >
          <UiIcon name="refresh-arrow" />
        </button>
      </div>

      <div class="history-results" :aria-busy="loading">
        <div v-if="loading" class="state-message" role="status">
          <LoadingIndicator>{{ t('historyUi.loading') }}</LoadingIndicator>
        </div>

        <!-- Dùng thông báo đầy đủ khi lỗi tải xảy ra trước khi có bản ghi đầu tiên. -->
        <div v-else-if="loadError && calls.length === 0" class="state-message error" role="alert">
          <UiIcon name="warning-outline" class="state-icon error-icon" />
          <p class="error-title">{{ t('historyUi.errorTitle') }}</p>
          <p>{{ translateError(loadError, 'historyUi.loadFailed') }}</p>
          <button type="button" class="btn-retry" @click="retryFetchHistory">
            <UiIcon name="refresh-arrow" width="16" height="16" /> {{ t('common.retry') }}
          </button>
        </div>

        <template v-else>
          <!-- Giữ bản ghi tạm và đặt cảnh báo làm mới phía trên danh sách. -->
          <div v-if="loadError" class="inline-error-banner" role="alert">
            <UiIcon name="warning-outline" class="error-icon" width="18" height="18" />
            <span>{{ translateError(loadError, 'historyUi.loadFailed') }}</span>
            <button type="button" class="btn-retry-inline" @click="retryFetchHistory">
              {{ t('common.retry') }}
            </button>
          </div>

          <div v-if="filteredCalls.length === 0" class="state-message">
            <UiIcon name="history-outline" class="state-icon" />
            <p>{{ t('historyUi.empty') }}</p>
          </div>

          <ul v-else class="history-list" role="list">
            <li
              v-for="call in filteredCalls"
              :key="call.id"
              class="history-card"
              :class="{ 'history-card-missed': isMissedCall(call) }"
            >
              <div class="avatar-box">
                <UserAvatar
                  v-if="showHistoryProfile(call)"
                  class="history-avatar-media"
                  :name="historyName(call)"
                  :email="historyAvatarEmail(call)"
                  size="org"
                />
                <UiIcon v-else name="phone-outline" width="18" height="18" />
              </div>

              <div class="contact-info">
                <strong class="contact-name" :title="historyName(call)">{{
                  historyName(call)
                }}</strong>
                <div class="contact-details">
                  <span
                    v-if="call.extension && historyName(call) !== formatHistoryNumber(call)"
                    class="ext-badge"
                  >
                    {{ formatHistoryNumber(call) }}
                  </span>
                  <span
                    v-if="historyDepartment(call)"
                    class="contact-dept"
                    :title="historyDepartment(call)"
                  >
                    {{ historyDepartment(call) }}
                  </span>
                </div>
              </div>
              <div class="history-details">
                <span class="call-direction">
                  <UiIcon v-bind="getHistoryCallIcon(call)" width="16" height="16" />
                  {{ historyCallLabel(call) }}
                </span>
                <span v-if="!isMissedCall(call)" class="call-result" :class="call.status">{{
                  historyStatus(call)
                }}</span>
                <time
                  class="call-date"
                  :datetime="call.date?.replace(' ', 'T')"
                  :title="t('historyUi.date')"
                  >{{ formatHistoryDate(call.date) }}</time
                >
                <span class="call-duration" :title="t('historyUi.duration')">{{
                  formatDuration(call.duration)
                }}</span>
              </div>

              <button
                type="button"
                class="btn-callback"
                :aria-label="t('historyUi.callBack')"
                :title="t('historyUi.callBackTitle')"
                @click="handleCallback(call)"
              >
                <UiIcon name="phone-outline" width="15" height="15" stroke-width="2" />
              </button>
            </li>
          </ul>
        </template>
      </div>
    </section>
  </div>
</template>

<script setup>
import { t, translateError, languageTag } from '@/i18n/index.js'
import UiIcon from '@/components/common/UiIcon.vue'
import LoadingIndicator from '@/components/common/LoadingIndicator.vue'
import { ref, shallowRef, computed, onMounted, onUnmounted, onActivated, onDeactivated } from 'vue'
import { useRouter } from 'vue-router'
import { contactService, historyService } from '@/services/index.js'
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
const historyCallIcons = {
  inbound: { name: 'call-inbound', class: 'history-icon-inbound' },
  outbound: { name: 'call-outbound', class: 'history-icon-outbound' },
  missed: { name: 'call-missed', class: 'history-icon-missed' },
}
const historyTabs = [
  { id: 'all', label: 'common.all', icon: { name: 'history-outline' } },
  { id: 'incomings', label: 'historyUi.inboundTab', icon: historyCallIcons.inbound },
  { id: 'outgoings', label: 'historyUi.outboundTab', icon: historyCallIcons.outbound },
  { id: 'missed', label: 'historyUi.missedTab', icon: historyCallIcons.missed },
]

const calls = ref([])
const historyProfiles = shallowRef(new Map())

/** Hiển thị thời điểm gọi theo ngày giờ địa phương và ngôn ngữ hiện tại. */
const timestampFormatter = computed(
  () => new Intl.DateTimeFormat(languageTag.value, { dateStyle: 'short', timeStyle: 'medium' }),
)

/** Định dạng thời điểm cục bộ của CDR; giữ giá trị gốc nếu không phân tích được. */
function formatHistoryDate(value) {
  if (!value) return ''
  const date = new Date(value.length > 10 ? value.replace(' ', 'T') : `${value}T00:00:00`)
  if (Number.isNaN(date.getTime())) return value
  return timestampFormatter.value.format(date)
}

/** Ưu tiên kết quả đã xác minh. UUID bị bỏ khỏi danh bạ trả null và không rơi về cache cũ. */
function findHistoryPeer(uuid) {
  if (historyProfiles.value.has(uuid)) return historyProfiles.value.get(uuid)
  return contactService.findContactByUuid(uuid)
}

/** Chỉ dùng hồ sơ cùng UUID và máy lẻ để tránh gắn tên, ảnh sai khi số máy đã đổi chủ. */
function resolveMatchedHistoryContact(call) {
  if (!call?.peerUuid) return null
  const contact = findHistoryPeer(call.peerUuid)
  if (!contact) return null
  const cdrExtension = normalizeExtension(call.extension)
  const contactExtension = normalizeExtension(contact.number)
  if (cdrExtension && contactExtension && cdrExtension !== contactExtension) {
    return null
  }
  return contact
}

/** Nhận biết bản ghi nội bộ, kể cả cuộc gọi tạm trong RAM chỉ có UUID của người bên kia. */
function isInternalHistoryPeer(call) {
  return Boolean(call.isInternalPeer || call.peerUuid)
}

/** Hiện ảnh hoặc chữ cái khi đã khớp hồ sơ nội bộ; số ngoài dùng phần hiển thị của CDR. */
function showHistoryProfile(call) {
  return !isInternalHistoryPeer(call) || Boolean(resolveMatchedHistoryContact(call))
}

/** Dùng máy lẻ của chính bản ghi lịch sử khi chưa tìm được hồ sơ. */
function formatHistoryNumber(call) {
  return t('callUi.extension', { extension: call.extension })
}

/** Ưu tiên tên chuẩn trong danh bạ; máy lẻ nội bộ chưa khớp hồ sơ dùng số từ bản ghi. */
function historyName(call) {
  const contact = resolveMatchedHistoryContact(call)
  if (contact?.name && !contact.nameIsFallback) return contact.name
  if (!isInternalHistoryPeer(call) && call.name && !call.nameIsFallback) return call.name
  if (call.extension) return formatHistoryNumber(call)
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
  return (
    resolveMatchedHistoryContact(call)?.dept || (isInternalHistoryPeer(call) ? '' : call.dept) || ''
  )
}

/** Chỉ lấy email của đúng hồ sơ nội bộ đã khớp để nạp ảnh đại diện. */
function historyAvatarEmail(call) {
  return (
    resolveMatchedHistoryContact(call)?.email ||
    (isInternalHistoryPeer(call) ? '' : call.peerEmail) ||
    ''
  )
}

let historyRequest = 0
let callbackLaunchSequence = 0
let historyDayTimer
let historyActive = false
let historyProfileSession = null
let historyProfileRequest = null
let verifyAllHistoryProfiles = false

/** Rút trích peerUuid hợp lệ của bản ghi CDR phục vụ tra cứu bộ phận và email còn thiếu. */
function extractCallPeerUuid(call) {
  return isWazoUserUuid(call.peerUuid) ? String(call.peerUuid).trim() : ''
}

/** Đọc theo lô tối đa 50 UUID của CDR. Chỉ đánh dấu thiếu hồ sơ khi danh bạ đã phản hồi hợp lệ. */
async function verifyHistoryContacts(list, request, context) {
  const peerUuids = [...new Set(list.map(extractCallPeerUuid).filter(Boolean))]
  const profiles = historyProfiles.value

  /** Khi CDR nền cập nhật, chỉ bù UUID chưa xác minh. Mở tab hoặc bấm làm mới thì kiểm tra cả lô. */
  function shouldVerifyPeer(uuid) {
    return verifyAllHistoryProfiles || !profiles.has(uuid)
  }

  const requestedUuids = peerUuids.filter(shouldVerifyPeer)
  if (!requestedUuids.length) {
    verifyAllHistoryProfiles = false
    return
  }

  const controller = new AbortController()
  historyProfileRequest = controller
  try {
    const contacts = await contactService.readPublishedMembers(
      requestedUuids,
      context,
      controller.signal,
    )
    // Phản hồi cũ có thể chứa hồ sơ đã chuyển site; chỉ lượt đang hiển thị được ghi kết quả.
    if (
      controller.signal.aborted ||
      request !== historyRequest ||
      !isSessionContextCurrent(context)
    )
      return
    const updatedProfiles = new Map()
    for (const uuid of peerUuids) {
      if (profiles.has(uuid)) updatedProfiles.set(uuid, profiles.get(uuid))
    }
    for (const uuid of requestedUuids) updatedProfiles.set(uuid, null)
    for (const contact of contacts) updatedProfiles.set(contact.uuid, contact)
    historyProfiles.value = updatedProfiles
  } catch (error) {
    // Lỗi mạng hoặc quyền không xác nhận hồ sơ đã mất. Giữ kết quả của lần đọc thành công gần nhất.
    if (!controller.signal.aborted && isSessionContextCurrent(context))
      logger.warn('API', 'Chưa xác minh được hồ sơ cho lịch sử cuộc gọi:', error)
  } finally {
    if (historyProfileRequest === controller) {
      historyProfileRequest = null
      verifyAllHistoryProfiles = false
    }
  }
}

/** Nạp lịch sử 7 ngày, hiển thị ngay bản ghi RAM còn trong phạm vi và bỏ kết quả đến muộn. */
async function fetchHistory({ force = false, verifyProfiles = false } = {}) {
  const request = ++historyRequest
  const context = captureSessionContext()
  // Không dùng hồ sơ của lượt đăng nhập cũ nếu Vue vẫn đang giữ view trong bộ nhớ.
  if (!historyProfileSession || !isSessionContextCurrent(historyProfileSession)) {
    historyProfileSession = context
    historyProfiles.value = new Map()
  }
  historyProfileRequest?.abort()
  historyProfileRequest = null
  verifyAllHistoryProfiles ||= verifyProfiles
  loadError.value = null

  calls.value = historyService.getLocalHistory()
  loading.value = force || calls.value.length === 0
  try {
    const list = await historyService.getHistory({ forceRefresh: force })
    // Chỉ tác vụ/callback còn thuộc đúng phiên và đúng thế hệ được dùng kết quả; bỏ dữ liệu đến
    // muộn sau hủy/đổi phiên.
    if (request !== historyRequest || !isSessionContextCurrent(context)) return
    loadError.value = null
    calls.value = [...list]
    void verifyHistoryContacts(list, request, context)
  } catch (err) {
    // Bỏ qua lỗi của request cũ đã bị thay thế hoặc thuộc phiên đăng nhập trước.
    if (request !== historyRequest || !isSessionContextCurrent(context)) return
    if (err?.name === 'StaleSessionError') return
    logger.error('API', 'Lỗi khi tải lịch sử cuộc gọi:', err)
    if (force) {
      calls.value = historyService.getLocalHistory()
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

/** Làm mới cả CDR và hồ sơ của người trong lịch sử khi bấm Làm mới hoặc Thử lại. */
function retryFetchHistory() {
  void fetchHistory({ force: true, verifyProfiles: true })
}

/** Tải lại dữ liệu hiển thị khi service phát sự kiện CDR vừa thay đổi. */
function onCdrUpdated() {
  void fetchHistory()
}

/** Hẹn đọc lại RAM vào đầu ngày tiếp theo để bản ghi quá 7 ngày tự rời danh sách đang mở. */
function scheduleHistoryDayRollover() {
  const now = new Date()
  const nextDay = new Date(now)
  nextDay.setHours(24, 0, 0, 0)
  historyDayTimer = window.setTimeout(refreshHistoryAfterMidnight, nextDay - now)
}

/** Áp dụng mốc ngày mới cho danh sách đang mở và hẹn lần cập nhật tiếp theo. */
function refreshHistoryAfterMidnight() {
  calls.value = historyService.getLocalHistory()
  scheduleHistoryDayRollover()
}

/** Tải lại khi mở tab. Vue có thể gọi cả mounted và activated ở lần đầu nên chỉ đăng ký một lượt. */
function activateHistory() {
  if (historyActive) return
  historyActive = true
  void fetchHistory({ verifyProfiles: true })
  window.addEventListener('smartcall-cdr-updated', onCdrUpdated)
  scheduleHistoryDayRollover()
}

/** Dừng cập nhật nền khi rời tab và hủy việc xác minh hồ sơ chưa xong. */
function deactivateHistory() {
  if (!historyActive) return
  historyActive = false
  historyRequest += 1
  historyProfileRequest?.abort()
  historyProfileRequest = null
  verifyAllHistoryProfiles = false
  window.removeEventListener('smartcall-cdr-updated', onCdrUpdated)
  window.clearTimeout(historyDayTimer)
}

onMounted(activateHistory)
onActivated(activateHistory)
onDeactivated(deactivateHistory)
onUnmounted(deactivateHistory)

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

/** Dùng nhãn gọi nhỡ khi chưa nghe máy, giữ chiều gọi cho các bản ghi còn lại. */
function historyCallLabel(call) {
  if (isMissedCall(call)) return t('historyUi.missedCall')
  return t(isInboundCall(call) ? 'logic.history.inbound' : 'logic.history.outbound')
}

/** Dùng cùng phân loại với tab Nhỡ để chọn icon trước khi xét chiều gọi. */
function getHistoryCallIcon(call) {
  if (isMissedCall(call)) return historyCallIcons.missed
  return isInboundCall(call) ? historyCallIcons.inbound : historyCallIcons.outbound
}

/** Lọc lịch sử 7 ngày theo từ khóa để danh sách và số đếm tab dùng cùng một tập bản ghi. */
function computeSearchFilteredCalls() {
  const keyword = searchQuery.value.trim().toLowerCase()
  if (!keyword) return calls.value

  /** Khớp từ khóa với tên liên hệ, số máy lẻ hoặc bộ phận đã chuẩn hóa. */
  function matchesHistorySearch(call) {
    return (
      historyName(call).toLowerCase().includes(keyword) ||
      Boolean(call.extension && call.extension.includes(keyword)) ||
      historyDepartment(call).toLowerCase().includes(keyword)
    )
  }
  return calls.value.filter(matchesHistorySearch)
}

/** Danh sách CDR đã qua tìm kiếm, dùng chung cho bảng và các bộ đếm tab. */
const searchFilteredCalls = computed(computeSearchFilteredCalls)

/** Đếm số lượng cuộc gọi theo từng tab trên tập dữ liệu khớp từ khóa. */
function computeCallCounts() {
  const list = searchFilteredCalls.value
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
  const list = searchFilteredCalls.value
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
  const peer = call.peerUuid ? findHistoryPeer(call.peerUuid) : null
  const cdrExtension = normalizeExtension(call.extension)
  const currentExtension = normalizeExtension(peer?.number)
  // Nếu UUID lưu trên CDR hiện đang gắn với số máy lẻ khác hẳn số cần gọi lại thì bỏ
  // expectedUuid cũ để CallService tra lại chủ sở hữu hiện tại trước khi quay số.
  const keepExpectedUuid = Boolean(
    call.peerUuid && (!cdrExtension || !currentExtension || cdrExtension === currentExtension),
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
  --history-line: #e2e8f0;
  --history-surface: #f8fafc;
  --history-text: #1e293b;
  --history-muted: #52647b;
  --history-blue: #1d62b2;
  max-width: 1560px;
  margin: 0 auto;
  padding: 0 16px;
  color: var(--history-text);
}

.history-header {
  margin-bottom: 20px;
}

.history-header h1 {
  margin: 0 0 4px;
  font-size: 1.5rem;
  font-weight: 700;
}

.history-header span {
  color: #64748b;
  font-size: 0.88rem;
}

.history-panel {
  container-type: inline-size;
  border: 1px solid var(--history-line);
  border-radius: 12px;
  background: #fff;
  box-shadow: 0 2px 8px rgb(15 23 42 / 6%);
}

.history-tabs {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 6px;
  padding: 10px 16px 12px;
  border-bottom: 1px solid var(--history-line);
  border-radius: 12px 12px 0 0;
  background: var(--history-surface);
}

.history-tabs button,
.btn-retry,
.btn-retry-inline,
.btn-refresh,
.btn-callback {
  border: 1px solid var(--history-line);
  border-radius: 7px;
  background: #fff;
  color: #334155;
  font: inherit;
  font-size: 0.8rem;
  font-weight: 600;
  cursor: pointer;
}

.history-tabs button {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 34px;
  padding: 6px;
}

.history-tabs button:hover,
.btn-retry:hover,
.btn-retry-inline:hover,
.btn-refresh:hover {
  border-color: #a9bdd7;
  background: #f0f6fd;
}

.history-tabs button[aria-pressed='true'] {
  border-color: #93baf0;
  background: #eaf3ff;
  color: var(--history-blue);
}

.tab-badge {
  min-width: 20px;
  padding: 1px 5px;
  border-radius: 10px;
  background: #f1f5f9;
  color: var(--history-muted);
  font-size: 0.72rem;
  font-variant-numeric: tabular-nums;
}

[aria-pressed='true'] .tab-badge {
  background: #dbeafe;
  color: var(--history-blue);
}

.history-toolbar {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  padding: 14px 16px 10px;
  background: var(--history-surface);
}

.history-search {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  min-height: 40px;
  padding: 0 12px;
  border: 1px solid #cbd5e1;
  border-radius: 20px;
  background: #fff;
}

.history-search:focus-within {
  border-color: #60a5fa;
  box-shadow: 0 0 0 3px #dbeafe;
}

.history-search input {
  width: 100%;
  min-width: 0;
  padding: 8px 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 0.88rem;
}

.history-search input::-webkit-search-cancel-button {
  display: none;
}

.btn-clear-filter,
.btn-refresh,
.btn-callback {
  display: inline-grid;
  place-items: center;
  padding: 0;
}

.btn-clear-filter {
  flex: 0 0 26px;
  height: 26px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--history-muted);
  cursor: pointer;
}

.btn-clear-filter:hover {
  background: #eaf3ff;
  color: var(--history-blue);
}

.btn-refresh {
  width: 38px;
  height: 38px;
  border-radius: 50%;
  font-size: 1rem;
}

.history-panel button:focus-visible {
  outline: 2px solid #327fdb;
  outline-offset: 2px;
}

.history-results {
  padding: 10px 16px 16px;
}

.history-list {
  display: grid;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.history-card {
  display: grid;
  grid-template-columns: 38px minmax(0, 1fr) minmax(0, 1fr) auto;
  align-items: center;
  column-gap: 12px;
  padding: 10px 14px;
  border: 1px solid #f1f5f9;
  border-radius: 8px;
  background: #fff;
}

.history-card:hover {
  border-color: var(--history-line);
  background: var(--history-surface);
  box-shadow: 0 2px 6px rgb(15 23 42 / 4%);
}

.avatar-box {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: 50%;
  background: #e2e8f0;
  color: #475569;
  font-size: 0.85rem;
  font-weight: 700;
}

.history-avatar-media {
  color: #fff;
  text-shadow: 0 1px 2px rgb(0 0 0 / 20%);
}

.contact-name,
.contact-dept {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.contact-name {
  font-size: 0.92rem;
}

.contact-details {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--history-muted);
  font-size: 0.74rem;
}

.contact-details:not(:empty) {
  margin-top: 4px;
}

.ext-badge {
  flex: none;
  padding: 1px 6px;
  border-radius: 4px;
  background: #e0f2fe;
  color: #0369a1;
  font-weight: 600;
  white-space: nowrap;
}

.history-details {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.1fr);
  gap: 3px 10px;
  align-items: center;
  color: var(--history-muted);
  font-size: 0.8rem;
}

.call-direction {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-weight: 600;
}

.call-direction > svg {
  flex-shrink: 0;
}

.history-icon-inbound {
  color: #475569;
}

.history-icon-outbound {
  color: #047857;
}

.history-icon-missed,
.history-card-missed .contact-name,
.history-card-missed .contact-dept,
.history-card-missed .call-direction {
  color: #b91c1c;
}

.call-result {
  grid-row: 2;
  grid-column: 1;
  font-size: 0.78rem;
}

.call-result.success {
  color: #047857;
}

.call-result.declined {
  color: #b91c1c;
}

.call-date,
.call-duration {
  grid-column: 2;
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.call-date {
  grid-row: 1;
}

.call-duration {
  grid-row: 2;
  font-size: 0.78rem;
}

.btn-callback {
  grid-column: 4;
  grid-row: 1;
  width: 34px;
  height: 34px;
  border-radius: 8px;
  color: #047857;
}

.btn-callback:hover {
  border-color: #10b981;
  background: #ecfdf5;
}

.state-message {
  display: grid;
  justify-items: center;
  gap: 8px;
  margin: 0;
  padding: 28px 12px;
  color: var(--history-muted);
  text-align: center;
  font-size: 0.88rem;
}

.state-message p {
  margin: 0;
}

.state-icon {
  width: 24px;
  height: 24px;
}

.error-title {
  color: var(--history-text);
  font-weight: 700;
}

.error-icon {
  color: #b91c1c;
}

.inline-error-banner {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  padding: 8px 12px;
  border: 1px solid #fecaca;
  border-radius: 8px;
  background: #fef2f2;
  color: #991b1b;
  font-size: 0.85rem;
}

.btn-retry,
.btn-retry-inline {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 34px;
  padding: 6px 10px;
}

@media (max-width: 960px) {
  .history-card {
    grid-template-columns: 38px minmax(0, 1fr) auto;
    row-gap: 6px;
  }

  .history-details {
    grid-column: 2 / -1;
  }

  .btn-callback {
    grid-column: 3;
  }
}

@container (max-width: 540px) {
  .history-toolbar {
    gap: 8px;
  }
}

@media (max-width: 540px) {
  .history-tabs,
  .history-toolbar,
  .history-results {
    padding-inline: 10px;
  }

  .history-tabs button {
    display: grid;
    grid-template-columns: auto auto;
    gap: 3px;
    padding: 6px 2px;
    font-size: 0.74rem;
  }

  .history-tabs button > svg {
    grid-column: 1;
    justify-self: end;
  }

  .history-tabs button > span:first-of-type {
    grid-column: 1 / -1;
    grid-row: 2;
  }

  .tab-badge {
    grid-column: 2;
    grid-row: 1;
    justify-self: start;
    min-width: 16px;
    padding-inline: 3px;
  }

  .history-card {
    column-gap: 8px;
    padding: 10px;
  }
}
</style>
