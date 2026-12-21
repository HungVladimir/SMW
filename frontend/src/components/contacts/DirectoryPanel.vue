<template>
  <section class="contacts-col">
    <div class="contacts-panel-card directory-panel">
      <div
        v-if="!picker"
        class="directory-tabs"
        :class="{ 'directory-tabs-with-history': historyEnabled }"
        :aria-label="t('directoryUi.sections')"
        :style="{ gridTemplateColumns: `repeat(${tabs.length}, minmax(0, 1fr))` }"
      >
        <button
          v-for="tab in tabs"
          :key="tab.id"
          type="button"
          :aria-pressed="activeTab === tab.id"
          @click="selectTab(tab.id)"
        >
          <UiIcon :name="tab.icon" class="directory-tab-icon" />
          <span>{{ t(tab.labelKey) }}</span>
        </button>
      </div>
      <div
        v-if="!adminMode && groupTabVisited"
        v-show="activeTab === 'group'"
        class="directory-results"
      >
        <slot name="groups" />
      </div>
      <slot v-if="historyEnabled" name="history" :active="active && activeTab === 'history'" />
      <template v-if="showsDirectoryResults">
        <div v-if="activeTab !== 'department' || department" class="directory-toolbar">
          <div class="directory-search">
            <UiIcon name="search-outline" />
            <input
              v-model="term"
              type="search"
              inputmode="search"
              :aria-label="searchPlaceholder"
              :placeholder="searchPlaceholder"
              @search="clearUrlSearch"
            />
          </div>
          <button
            v-if="activeTab !== 'department'"
            type="button"
            class="directory-refresh"
            :aria-label="t('directoryUi.refresh')"
            :title="t('directoryUi.refresh')"
            :disabled="results.loading.value"
            :aria-busy="results.loading.value"
            @click="refresh"
          >
            <LoadingIndicator v-if="results.loading.value && visibleContacts.length" />
            <UiIcon v-else name="refresh-arrow" />
          </button>
        </div>
        <div v-if="activeTab === 'favorites'" class="directory-controls directory-filters">
          <span class="directory-filter-label">{{ t('directoryUi.status') }}</span>
          <details
            ref="presenceFilter"
            class="directory-presence-filter"
            @keydown.esc.stop="closePresenceOptions"
            @focusout="closePresenceOptionsOnBlur"
          >
            <summary
              :aria-label="t('directoryUi.statusFilter', { status: t(selectedPresence.labelKey) })"
            >
              <span
                class="directory-presence-dot"
                :class="selectedPresence.color"
                aria-hidden="true"
              />
              <span>{{ t(selectedPresence.labelKey) }}</span>
            </summary>
            <div class="directory-presence-options">
              <button
                v-for="option in presenceOptions"
                :key="option.value"
                type="button"
                :aria-pressed="presence === option.value"
                @click="selectPresence(option.value, $event)"
              >
                <span class="directory-presence-dot" :class="option.color" aria-hidden="true" />
                {{ t(option.labelKey) }}
              </button>
            </div>
          </details>
        </div>
        <div v-if="showRecent && recentContacts.length" class="directory-controls">
          <button type="button" class="directory-link" @click="emit('clear-recent')">
            {{ t('directoryUi.clearRecent') }}
          </button>
        </div>
        <div v-if="activeTab === 'department'" class="directory-controls directory-filters">
          <label class="directory-department-picker">
            {{ t('directoryUi.department') }}
            <select
              v-model="department"
              :disabled="loadingDepartments"
              @change="markManualDepartmentSelection"
            >
              <option value="">
                {{
                  loadingDepartments && !departments.length
                    ? t('directoryUi.loading')
                    : departments.length || hasUnassigned
                      ? t('directoryUi.selectDepartment')
                      : t('directoryUi.noDepartments')
                }}
              </option>
              <option v-for="label in departments" :key="label" :value="label">{{ label }}</option>
              <option v-if="hasUnassigned" value="__unassigned__">
                {{ t('directoryUi.unassigned') }}
              </option>
            </select>
          </label>
          <button
            type="button"
            class="directory-refresh"
            :aria-label="t('directoryUi.refreshDepartments')"
            :title="t('directoryUi.refreshDepartments')"
            :disabled="loadingDepartments || results.loading.value"
            :aria-busy="loadingDepartments || results.loading.value"
            @click="refresh"
          >
            <LoadingIndicator
              v-if="loadingDepartments || (results.loading.value && visibleContacts.length)"
            />
            <UiIcon v-else name="refresh-arrow" />
          </button>
          <p v-if="departmentError" role="alert">
            {{ translateError(departmentError, 'directoryUi.departmentLoadFailed') }}
          </p>
          <p v-else-if="departmentNotice" role="status">{{ departmentNotice }}</p>
        </div>
        <div class="directory-results" :aria-busy="results.loading.value">
          <p v-if="results.notice.value && activeTab !== 'department'" role="status">
            {{ results.notice.value }}
          </p>
          <p v-if="showRecent" class="directory-caption">
            <LoadingIndicator v-if="favoritesLoading">{{
              t('directoryUi.recent')
            }}</LoadingIndicator>
            <template v-else>{{ t('directoryUi.recent') }}</template>
          </p>
          <p v-if="queryHint" class="panel-state-message">{{ queryHint }}</p>
          <p v-else-if="picker && !term.trim()" class="panel-state-message">
            {{ t('directoryUi.findGroupMembers') }}
          </p>
          <p
            v-else-if="results.loading.value && !visibleContacts.length"
            class="panel-state-message"
            role="status"
          >
            <LoadingIndicator>{{ t('directoryUi.loading') }}</LoadingIndicator>
          </p>
          <p
            v-else-if="!visibleContacts.length && !results.error.value"
            class="panel-state-message"
          >
            {{ emptyMessage }}
          </p>
          <div v-if="visibleContacts.length" class="contacts-items-list">
            <ContactCard
              v-for="contact in visibleContacts"
              :key="activeTab === 'favorites' ? contact.source + ':' + contact.id : contact.id"
              :contact="contact"
              :group-selection-mode="picker"
              :readonly-mode="adminMode"
              :selected="selectedIds.includes(contact.uuid)"
              :is-self="!adminMode && Boolean(contact.number && contact.number === myExtension)"
              :can-invite="!adminMode && Boolean(contact.number && contact.uuid)"
              :busy="busy"
              :favorite-disabled="favoritesLoading"
              @select="selectMember"
              @call="emit('call', $event)"
              @remember="remember"
              @favorite="emit('favorite', $event)"
            >
              <template v-if="adminMode" #admin-actions>
                <slot name="admin-actions" :contact="contact" />
              </template>
            </ContactCard>
          </div>
          <div v-if="results.error.value" class="panel-state-message" role="alert">
            {{ results.error.value }}
            <button type="button" @click="results.refresh">{{ t('common.retry') }}</button>
          </div>
        </div>
      </template>
    </div>
  </section>
</template>

<script setup>
import { t, translateError } from '@/i18n/index.js'
import { computed, ref, shallowRef, watch, onMounted, onUnmounted, useSlots } from 'vue'
import ContactCard from './ContactCard.vue'
import LoadingIndicator from '@/components/common/LoadingIndicator.vue'
import UiIcon from '@/components/common/UiIcon.vue'
import { useDirectoryResults } from '@/composables/useDirectoryResults.js'
import { normalizeDirectoryText } from '@/utils/contactMapper.js'
import { DEFAULT_DIRECTORY_EXTENSION_DIGITS, directorySearchHint } from '@/utils/directorySearch.js'
import { logger } from '@/services/common/loggerService.js'

const props = defineProps({
  active: Boolean,
  busy: Boolean,
  favoritesLoading: Boolean,
  picker: Boolean,
  adminMode: Boolean,
  requestedTab: { type: String, default: '' },
  selectedIds: { type: Array, default: () => [] },
  myExtension: { type: String, default: '' },
  extensionDigits: { type: Number, default: DEFAULT_DIRECTORY_EXTENSION_DIGITS },
  defaultDepartment: { type: String, default: '' },
  fallbackDepartment: { type: String, default: '' },
  searchQuery: { type: String, default: '' },
  recentContacts: { type: Array, default: () => [] },
  loadContacts: { type: Function, required: true },
  peekContacts: { type: Function, default: null },
  loadDepartments: { type: Function, default: null },
  refreshPresence: { type: Function, default: null },
  hydrateContacts: { type: Function, default: null },
})
const emit = defineEmits([
  'call',
  'remember',
  'favorite',
  'clear-search',
  'clear-recent',
  'refresh-recent',
  'toggle-member',
  'select-tab',
])
const slots = useSlots()
const directoryTabs = [
  { id: 'all', labelKey: 'common.all', icon: 'people' },
  { id: 'favorites', labelKey: 'directoryUi.favorites', icon: 'star' },
  { id: 'department', labelKey: 'directoryUi.department', icon: 'office' },
  { id: 'group', labelKey: 'navigationUi.groups', icon: 'users' },
]
const historyTab = { id: 'history', labelKey: 'directoryUi.history', icon: 'history-outline' }
const presenceOptions = [
  { value: '', labelKey: 'directoryUi.allFavorites', color: 'is-all' },
  { value: 'online', labelKey: 'presenceUi.online', color: 'is-online' },
  { value: 'offline', labelKey: 'presenceUi.offline', color: 'is-offline' },
]
const activeTab = ref('all')
const groupTabVisited = ref(false)
const term = ref('')
const department = ref('')
let hasManualDepartmentChoice = false
let retriedRefreshForDefaultDepartment = false
const presence = ref('')
const presenceFilter = ref(null)
/** Hiển thị tên và màu của bộ lọc đang chọn trên nút mở danh sách trạng thái. */
const selectedPresence = computed(function getSelectedPresence() {
  return presenceOptions.find((option) => option.value === presence.value) || presenceOptions[0]
})
const departments = ref([])
const hasUnassigned = ref(false)
const departmentError = ref(null)
const departmentResponse = shallowRef(null)
/** Đọc cảnh báo từ phản hồi bộ phận để nhãn cập nhật khi người dùng đổi ngôn ngữ. */
const departmentNotice = computed(() => departmentResponse.value?.notice || '')
const loadingDepartments = ref(false)
let departmentRequest

/** Đóng bảng chọn và trả focus về nút trạng thái sau khi chọn hoặc nhấn Escape. */
function closePresenceOptions(event) {
  const filter = event.currentTarget.closest('details')
  if (!filter?.open) return
  filter.open = false
  filter.querySelector('summary').focus()
}

/** Đóng bảng chọn khi focus chuyển hẳn ra ngoài để người dùng thao tác với danh bạ. */
function closePresenceOptionsOnBlur(event) {
  if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) {
    event.currentTarget.open = false
  }
}

/** Đóng bảng chọn khi người dùng bấm bên ngoài, kể cả ở vùng không nhận focus. */
function dismissPresenceOptions(event) {
  const filter = presenceFilter.value
  if (filter?.open && !filter.contains(event.target)) filter.open = false
}

/** Lọc Yêu thích tại chỗ và đóng danh sách tùy chọn sau khi chọn trạng thái. */
function selectPresence(value, event) {
  presence.value = value
  closePresenceOptions(event)
}

/** Kiểm tra tab có thuộc bộ lọc cho chế độ quản trị chỉ đọc hay không. */
function isAdminDirectoryTab(tab) {
  return tab.id === 'all' || tab.id === 'department'
}

/** Chỉ hiện Lịch sử ở màn gọi có nội dung được cung cấp qua slot. */
const historyEnabled = computed(function canShowHistory() {
  return !props.adminMode && !props.picker && Boolean(slots.history)
})

/** Giữ các tab danh bạ hiện có và đặt Lịch sử ở vị trí cuối khi được bật. */
const tabs = computed(function getVisibleTabs() {
  if (props.adminMode) return directoryTabs.filter(isAdminDirectoryTab)
  return historyEnabled.value ? [...directoryTabs, historyTab] : directoryTabs
})

/** Chỉ hiện ô tìm và danh sách danh bạ ở các tab dùng dữ liệu danh bạ. */
const showsDirectoryResults = computed(function isDirectoryTabVisible() {
  return activeTab.value !== 'group' && activeTab.value !== 'history'
})

/** Đổi tab từ giao diện và thông báo cho màn gọi để cập nhật liên kết. */
function selectTab(tab) {
  activeTab.value = tab
  emit('select-tab', tab)
}

/** Nếu chuyển sang chế độ quản trị khi đang ở tab dành cho người dùng thì đưa về Tất cả. */
function enforceAdminTabBounds(isAdmin) {
  if (isAdmin && activeTab.value !== 'all' && activeTab.value !== 'department') {
    activeTab.value = 'all'
  }
}
watch(() => props.adminMode, enforceAdminTabBounds, { immediate: true })

/** Áp từ khóa từ màn hình khác vào ô tìm chung. */
function syncSearchQuery(value) {
  term.value = value
  if (!value) return
  activeTab.value = 'all'
}
watch(() => props.searchQuery, syncSearchQuery, { immediate: true })

/** Mở tab từ link. Khi về link /calls, bỏ lựa chọn cũ nếu người dùng chưa chọn tab khác. */
function openRequestedTab(requested, previous) {
  // Khung quản trị và chọn thành viên không nhận điều hướng của màn gọi.
  if (props.adminMode || props.picker) return
  if (requested === 'group' || (requested === 'history' && historyEnabled.value)) {
    activeTab.value = requested
  } else if (!requested && activeTab.value === previous) {
    activeTab.value = 'all'
  }
}
watch(() => props.requestedTab, openRequestedTab, { immediate: true })

/** Hiện liên hệ gần đây ở Tất cả khi chưa gõ, tắt ở chế độ quản trị và chọn thành viên. */
const showRecent = computed(
  () => !props.picker && !props.adminMode && activeTab.value === 'all' && !term.value.trim(),
)

/** Yêu cầu View xác minh lại Gần đây khi danh sách được mở, bỏ qua khi không có mục nào. */
function requestRecentRefresh() {
  if (props.active && showRecent.value && props.recentContacts.length) emit('refresh-recent')
}
watch([showRecent, () => props.active], requestRecentRefresh, { immediate: true })

/** Chờ đủ ký tự trước khi tìm trên nguồn danh bạ. Yêu thích lọc tại chỗ. */
const queryHint = computed(function getQueryHint() {
  if (activeTab.value === 'favorites' || (activeTab.value === 'department' && !department.value))
    return ''
  return directorySearchHint('', term.value.trim(), props.extensionDigits)
})

/** Hiện các kiểu dữ liệu người dùng có thể nhập trong cùng một ô. */
const searchPlaceholder = computed(function getSearchPlaceholder() {
  if (activeTab.value === 'favorites') return t('directoryUi.searchFavorites')
  if (activeTab.value === 'department') return t('directoryUi.searchDepartment')
  return t('directoryUi.searchAll')
})

/** Tạo truy vấn mới từ đầu khi đổi từ khóa. Tab bộ phận trống từ khóa vẫn xem cả bộ phận. */
function getQuery() {
  // Hai tab dùng slot có dữ liệu riêng nên không gửi truy vấn danh bạ.
  if (!showsDirectoryResults.value) return null
  if (activeTab.value === 'favorites') return { tab: 'favorites' }
  const keyword = term.value.trim()
  if (activeTab.value === 'department') {
    if (!department.value || queryHint.value) return null
    if (!keyword) return { field: 'department', department: department.value }
    return { term: keyword, department: department.value }
  }
  if (!keyword || queryHint.value) return null
  return { term: keyword }
}

/** Đọc cache RAM đồng bộ từ service (nếu có) để chuyển tab Yêu thích/Bộ phận không chớp loading. */
function peekCachedQueryResults(query) {
  return props.peekContacts ? props.peekContacts(query) : null
}

/** View cung cấp lệnh đọc dữ liệu phù hợp với tab. */
function load(query) {
  return props.loadContacts(query)
}
const results = useDirectoryResults(getQuery, load, {
  isActive: () => props.active,
  peekResults: peekCachedQueryResults,
})

/** Lọc trạng thái từ dữ liệu đang hiển thị của Yêu thích, chưa xác minh thì không coi là ngoại tuyến. */
function matchesFavorite(contact) {
  if (!contact.isFavorite) return false
  if (
    presence.value === 'offline' &&
    contact.status !== 'offline' &&
    contact.status !== 'unavailable'
  )
    return false
  if (
    presence.value === 'online' &&
    !['online', 'busy', 'ringing', 'away'].includes(contact.status)
  )
    return false
  const keyword = normalizeDirectoryText(term.value).replace(/@samsung\.com$/, '')
  return (
    !keyword ||
    [contact.name, contact.number, contact.email, contact.employeeId, contact.dept].some((value) =>
      normalizeDirectoryText(value).includes(keyword),
    )
  )
}

/** Chọn đúng tập kết quả mà người dùng đang xem. */
const visibleContacts = computed(function getVisibleContacts() {
  if (showRecent.value) return props.recentContacts
  if (activeTab.value === 'favorites') return results.contacts.value.filter(matchesFavorite)
  return results.contacts.value
})

/** Phân biệt hết kết quả với lúc người dùng chưa chọn bộ phận hoặc chưa nhập từ khóa tra cứu. */
const emptyMessage = computed(function getEmptyMessage() {
  if (showRecent.value) return t('directoryUi.noRecent')
  if (props.adminMode && activeTab.value === 'all' && !term.value.trim()) {
    return t('directoryUi.adminSearchHint')
  }
  if (activeTab.value === 'department' && !department.value) return t('directoryUi.departmentHint')
  return t('directoryUi.noResults')
})

/** Ghi nhớ tab Gọi nhóm đã từng mở để giữ nguyên nội dung nhúng khi chuyển qua lại các tab. */
function trackGroupTabVisit(tab) {
  if (tab === 'group') groupTabVisited.value = true
}
watch(activeTab, trackGroupTabVisit, { immediate: true })

/** Đánh dấu người dùng đã chủ động đổi hoặc xóa lựa chọn bộ phận trên dropdown. */
function markManualDepartmentSelection() {
  hasManualDepartmentChoice = true
}

/** Chuẩn hóa tên bộ phận để đối chiếu linh hoạt giữa IdP và Wazo (gộp khoảng trắng, bỏ dấu, bỏ khoảng cách quanh ngoặc/gạch). */
function normalizeDepartmentKey(value) {
  return normalizeDirectoryText(value)
    .replace(/\s+/g, ' ')
    .replace(/\s*([()/-])\s*/g, '$1')
}

/** Tìm tùy chọn bộ phận khớp với một nhãn ứng viên (khớp nguyên văn trước, sau đó theo khóa đã chuẩn hóa). */
function findDepartmentOption(departmentItems, candidateLabel) {
  const target = String(candidateLabel || '').trim()
  if (!target || !Array.isArray(departmentItems) || !departmentItems.length) return ''
  const exact = departmentItems.find((item) => item === target)
  if (exact) return exact
  const normalizedTarget = normalizeDepartmentKey(target)
  if (!normalizedTarget) return ''

  /** So khớp tên bộ phận đã chuẩn hóa không phân biệt hoa thường, dấu hoặc khoảng trắng quanh dấu ngoặc. */
  function matchesNormalizedDepartment(item) {
    return normalizeDepartmentKey(item) === normalizedTarget
  }

  return departmentItems.find(matchesNormalizedDepartment) || ''
}

/** Khớp tên bộ phận mặc định từ hồ sơ Single ID hoặc description Wazo với danh sách bộ phận của site. */
function resolveMatchedDefaultDepartment(departmentItems) {
  return (
    findDepartmentOption(departmentItems, props.defaultDepartment) ||
    findDepartmentOption(departmentItems, props.fallbackDepartment)
  )
}

/** Tự động chọn sẵn bộ phận của người dùng khi vào tab Bộ phận nếu chưa có lựa chọn thủ công. */
function applyDefaultDepartmentSelection() {
  // Không tự lọc sẵn ở trang quản trị và luôn tôn trọng bộ phận người dùng đã tự chọn/xóa tay.
  if (props.adminMode || hasManualDepartmentChoice || department.value) return ''
  const matched = resolveMatchedDefaultDepartment(departments.value)
  if (matched) {
    department.value = matched
    logger.info('UI', `Tự chọn bộ phận mặc định của tài khoản: ${matched}`)
    return matched
  }
  const expected = String(props.defaultDepartment || props.fallbackDepartment || '').trim()
  if (expected && departments.value.length) {
    logger.warn('UI', 'Không khớp được bộ phận mặc định với danh sách bộ phận từ server:', {
      defaultDepartment: props.defaultDepartment,
      fallbackDepartment: props.fallbackDepartment,
      availableDepartments: departments.value,
    })
  }
  return ''
}

/** Đặt lại trạng thái gợi ý bộ phận mặc định khi tài khoản/phiên Single ID thay đổi. */
function resetDepartmentSelectionOnDefaultChange(nextValues) {
  hasManualDepartmentChoice = false
  retriedRefreshForDefaultDepartment = false
  const [nextDefault, nextFallback] = Array.isArray(nextValues) ? nextValues : [nextValues, '']
  if (!String(nextDefault || nextFallback || '').trim()) {
    department.value = ''
    return
  }
  applyDefaultDepartmentSelection()
}
watch(
  [() => props.defaultDepartment, () => props.fallbackDepartment],
  resetDepartmentSelectionOnDefaultChange,
)

/** Chỉ hiện tùy chọn chưa có bộ phận khi Wazo thực sự xác nhận có bản ghi trống. */
async function reloadDepartments(force = false) {
  departmentRequest?.abort()
  if (!props.active || activeTab.value !== 'department' || !props.loadDepartments) return
  const request = new AbortController()
  departmentRequest = request
  departmentError.value = null
  loadingDepartments.value = !departments.value.length || force === true
  try {
    let data = await props.loadDepartments(request.signal, force === true)
    if (request.signal.aborted) return
    const expectedDefault = String(props.defaultDepartment || props.fallbackDepartment || '').trim()
    // Nếu cache danh sách bộ phận cũ (TTL 120s) chưa chứa bộ phận mới đồng bộ của tài khoản, thử tải mới 1 lần từ server.
    if (
      force !== true &&
      !props.adminMode &&
      !hasManualDepartmentChoice &&
      !department.value &&
      expectedDefault &&
      !retriedRefreshForDefaultDepartment &&
      !resolveMatchedDefaultDepartment(data.items)
    ) {
      retriedRefreshForDefaultDepartment = true
      const freshData = await props.loadDepartments(request.signal, true)
      if (request.signal.aborted) return
      data = freshData
    }
    departments.value = data.items
    hasUnassigned.value = data.has_unassigned === true
    departmentResponse.value = data
    if (
      department.value &&
      !(department.value === '__unassigned__'
        ? hasUnassigned.value
        : departments.value.includes(department.value))
    )
      department.value = ''
    const hadSelectedDepartment = Boolean(department.value)
    applyDefaultDepartmentSelection()
    if (force === true && hadSelectedDepartment && department.value) await results.refresh()
  } catch (error) {
    if (request.signal.aborted) return
    logger.error('API', 'Tải danh sách bộ phận thất bại:', error)
    if (error.status === 401 || error.status === 403) {
      departments.value = []
      hasUnassigned.value = false
      department.value = ''
      departmentResponse.value = null
    }
    departmentError.value = error
  } finally {
    if (departmentRequest === request) loadingDepartments.value = false
  }
}
watch([activeTab, () => props.active], reloadDepartments)

/** Tải lại tab hiện tại; với Gần đây thì xác minh lại hồ sơ và presence. */
function refresh() {
  if (activeTab.value === 'department') void reloadDepartments(true)
  else if (showRecent.value) {
    requestRecentRefresh()
    syncPresence()
  } else void results.refresh(true)
}

defineExpose({ refresh })

/** Dọn từ khóa điều hướng khi người dùng xóa ô. */
function clearUrlSearch() {
  if (!term.value.trim()) emit('clear-search')
}

/** Ghi lịch sử khi người dùng chọn một kết quả, không lưu nguyên danh sách vừa tìm. */
function remember(contact) {
  if (!props.picker && !props.adminMode && activeTab.value === 'all' && term.value.trim()) {
    emit('remember', contact)
  }
}

/** Chuyển UUID đã chọn sang biểu mẫu của nhóm, kể cả khi người đó đang offline. */
function selectMember(contact) {
  if (contact.uuid && contact.number && contact.number !== props.myExtension)
    emit('toggle-member', contact)
}

/** Chỉ đồng bộ tập đã tải, dùng cả các mục Yêu thích đang bị ẩn bởi bộ lọc trạng thái. */
function syncPresence(event) {
  if (!props.active || props.adminMode || document.visibilityState === 'hidden') return
  if (event) requestRecentRefresh()
  if (event && activeTab.value === 'favorites' && !results.loading.value) void results.refresh()
  const contacts = activeTab.value === 'favorites' ? results.contacts.value : visibleContacts.value
  if (contacts.length)
    props.refreshPresence?.(contacts, !event || event.type === 'smartcall-directory-reconnect')
}

/** Nạp presence và bổ sung định danh/email còn thiếu khi dữ liệu đổi. */
function syncLoadedContacts() {
  const contacts = showRecent.value ? props.recentContacts : results.contacts.value
  if (props.active && contacts.length) {
    if (!props.adminMode) props.refreshPresence?.(contacts, false)
    props.hydrateContacts?.(contacts, showRecent.value)
  }
}
watch(
  [results.contacts, showRecent, () => props.active, () => props.recentContacts],
  syncLoadedContacts,
  { immediate: true },
)

/** Theo dõi mở lại tab, kết nối lại và đóng bộ lọc trạng thái khi bấm ra ngoài. */
function listenForPresenceRefresh() {
  document.addEventListener('pointerdown', dismissPresenceOptions)
  window.addEventListener('smartcall-directory-reconnect', syncPresence)
  window.addEventListener('focus', syncPresence)
  document.addEventListener('visibilitychange', syncPresence)
}

/** Dọn request và listener khi rời panel. */
function stopPresenceRefresh() {
  document.removeEventListener('pointerdown', dismissPresenceOptions)
  departmentRequest?.abort()
  window.removeEventListener('smartcall-directory-reconnect', syncPresence)
  window.removeEventListener('focus', syncPresence)
  document.removeEventListener('visibilitychange', syncPresence)
}
onMounted(listenForPresenceRefresh)
onUnmounted(stopPresenceRefresh)
</script>

<style scoped>
.contacts-col {
  flex: 1 1 580px;
  min-width: 0;
  width: 100%;
  max-width: 720px;
}
.directory-panel {
  --directory-line: #e2e8f0;
  --directory-muted: #52647b;
  --directory-blue: #1d62b2;
  container: directory / inline-size;
  border: 1px solid var(--directory-line);
  border-radius: 12px;
  background: #fff;
  color: #1e293b;
  box-shadow: 0 2px 8px rgb(15 23 42 / 6%);
  display: flex;
  flex-direction: column;
  height: 580px;
  overflow: hidden;
}
.directory-toolbar {
  display: flex;
  flex-shrink: 0;
  align-items: center;
  gap: 10px;
  padding: 14px 16px 10px;
  background: #f8fafc;
}
.directory-search {
  display: flex;
  flex: 1;
  align-items: center;
  gap: 10px;
  padding: 0 12px;
  min-width: 0;
  min-height: 40px;
  border: 1px solid #cbd5e1;
  border-radius: 20px;
  background: #fff;
}
.directory-search:focus-within {
  border-color: #60a5fa;
  box-shadow: 0 0 0 3px #dbeafe;
}
.directory-search > svg {
  flex-shrink: 0;
}
.directory-search input {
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
.directory-tabs {
  display: grid;
  flex-shrink: 0;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 6px;
  padding: 0 16px 12px;
  border-bottom: 1px solid var(--directory-line);
  background: #f8fafc;
}
.directory-panel button,
.directory-controls select,
.directory-presence-filter summary {
  min-height: 34px;
  padding: 6px 10px;
  border: 1px solid var(--directory-line);
  border-radius: 7px;
  background: #fff;
  color: #334155;
  font: inherit;
  font-size: 0.8rem;
  font-weight: 600;
}
.directory-panel button,
.directory-presence-filter summary {
  cursor: pointer;
}
.directory-panel button:hover:not(:disabled) {
  border-color: #a9bdd7;
  background: #f0f6fd;
}
.directory-panel button:focus-visible,
.directory-controls select:focus-visible,
.directory-presence-filter summary:focus-visible,
.directory-link:focus-visible {
  outline: 2px solid #327fdb;
  outline-offset: 2px;
}
.directory-panel button:disabled {
  opacity: 0.5;
  cursor: default;
}
.directory-tabs button[aria-pressed='true'] {
  border-color: #93baf0;
  background: #eaf3ff;
  color: var(--directory-blue);
}
.directory-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  flex-shrink: 0;
  gap: 8px 12px;
  padding: 8px 16px;
  font-size: 0.85rem;
}
.directory-department-picker {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  max-width: 100%;
  color: var(--directory-muted);
}
.directory-department-picker select {
  min-width: 0;
  max-width: min(280px, 55vw);
}
.directory-filters {
  border-bottom: 1px solid var(--directory-line);
}
.directory-panel .directory-refresh {
  display: inline-grid;
  place-items: center;
  flex: 0 0 38px;
  width: 38px;
  min-height: 38px;
  padding: 0;
  border-radius: 50%;
  color: inherit;
  font-size: 1rem;
  line-height: 1;
}
.directory-filter-label {
  color: var(--directory-muted);
}
.directory-presence-filter {
  position: relative;
}
.directory-presence-filter summary {
  display: flex;
  align-items: center;
  gap: 8px;
  list-style: none;
}
.directory-presence-filter summary::-webkit-details-marker {
  display: none;
}
.directory-presence-filter summary::after {
  content: '';
  width: 6px;
  height: 6px;
  margin: 0 2px 3px 4px;
  border-right: 1.5px solid currentColor;
  border-bottom: 1.5px solid currentColor;
  transform: rotate(45deg);
}
.directory-presence-options {
  position: absolute;
  z-index: 2;
  top: calc(100% + 4px);
  inset-inline-start: 0;
  display: grid;
  min-width: max-content;
  padding: 4px;
  border: 1px solid var(--directory-line);
  border-radius: 9px;
  background: #fff;
  box-shadow: 0 6px 16px rgb(15 23 42 / 14%);
}
.directory-presence-options button {
  display: flex;
  align-items: center;
  gap: 8px;
  border-color: transparent;
  text-align: start;
}
.directory-presence-options button[aria-pressed='true'] {
  background: #eaf3ff;
  color: var(--directory-blue);
}
.directory-presence-dot {
  width: 9px;
  height: 9px;
  flex: 0 0 9px;
  border-radius: 50%;
  background: #94a3b8;
}
.directory-presence-dot.is-all {
  border: 1px solid #94a3b8;
  background: #fff;
}
.directory-presence-dot.is-online {
  background: #22c55e;
}
.directory-panel .directory-link,
.directory-link {
  border-color: transparent;
  color: var(--directory-blue);
  font-size: 0.82rem;
  font-weight: 600;
}
.directory-results {
  flex: 1;
  min-height: 0;
  padding: 10px 16px;
  overflow-y: auto;
  scrollbar-width: thin;
}
.contacts-items-list {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 8px;
}
.directory-caption {
  margin: 0 0 8px;
  color: var(--directory-muted);
  font-size: 0.8rem;
  font-weight: 600;
}
.panel-state-message {
  margin: 0;
  padding: 28px 12px;
  color: var(--directory-muted);
  font-size: 0.88rem;
  text-align: center;
}
@media (max-width: 540px) {
  .directory-panel {
    height: min(580px, max(420px, calc(100dvh - 155px)));
  }
  .directory-toolbar,
  .directory-tabs,
  .directory-controls,
  .directory-results {
    padding-right: 10px;
    padding-left: 10px;
  }
  .directory-toolbar {
    gap: 6px;
  }
  .directory-tabs button {
    padding: 6px 2px;
  }
}

.directory-tabs {
  padding-top: 10px;
}
.directory-tabs button {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
}
.directory-tab-icon {
  flex: 0 0 auto;
  width: 16px;
  height: 16px;
}
@container directory (max-width: 570px) {
  .directory-tabs-with-history button {
    flex-direction: column;
    padding-inline: 3px;
    line-height: 1.2;
  }

  .directory-tabs-with-history button span {
    min-width: 0;
    overflow-wrap: anywhere;
    text-align: center;
  }
}
@media (max-width: 460px) {
  .directory-tabs button {
    flex-direction: column;
    padding-inline: 3px;
  }
}
</style>
