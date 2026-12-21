<template>
  <div class="calls-view">
    <!-- Header -->
    <div class="view-header">
      <div class="header-titles">
        <h1>{{ t('navigationUi.calls') }}</h1>
        <span class="sub-text">{{ t('callsUi.subtitle') }}</span>
      </div>
    </div>

    <!-- Segmented Control dành cho Màn hình Di động (< 768px) -->
    <div class="mobile-segmented-bar">
      <button
        class="seg-btn"
        :class="{ active: mobileTab === 'dialer' }"
        @click="mobileTab = 'dialer'"
      >
        <UiIcon name="phone-text" /> {{ t('callsUi.dialerTab') }}
      </button>
      <button
        class="seg-btn"
        :class="{ active: mobileTab === 'contacts' }"
        @click="mobileTab = 'contacts'"
      >
        <UiIcon name="users-text" /> {{ t('callsUi.directoryTab') }}
      </button>
    </div>

    <!-- Mini Call Bar ghim đầu trang di động khi đang đàm thoại mà xem tab Danh bạ -->
    <div v-if="isCalling && mobileTab === 'contacts'" class="mobile-active-call-bar">
      <div class="bar-call-info">
        <span class="mini-pulse-dot"></span>
        <span class="bar-name">{{
          callState.activeCall?.name || callState.activeCall?.number
        }}</span>
        <span class="bar-duration">
          <LoadingIndicator v-if="callState.activeCall?.status === 'answering'">{{
            durationText
          }}</LoadingIndicator>
          <template v-else>{{ durationText }}</template>
        </span>
      </div>
      <div class="bar-call-actions">
        <button
          class="btn-mini-control"
          :class="{ active: isMuted }"
          @click="toggleMute"
          :title="isMuted ? t('callUi.unmute') : t('callUi.mute')"
        >
          <UiIcon :name="isMuted ? 'muted-text' : 'microphone-text'" />
        </button>
        <button class="btn-mini-hangup" @click="hangupCall" :title="t('callUi.hangup')">
          {{ t('callUi.hangup') }}
        </button>
      </div>
    </div>

    <!-- Main Adaptive 3-Tier Grid Layout -->
    <div
      class="calls-grid-layout"
      :class="[`mobile-show-${mobileTab}`, { 'is-active-call': isCalling, 'is-idle': !isCalling }]"
    >
      <!-- CỘT 1: BÀN PHÍM SỐ (DIALER) -->
      <DialerPanel
        :model-value="extension"
        :contact="matchedDialContact"
        :preview-message="dialPreviewMessage"
        :preview-loading="dialPreviewKey === 'callsUi.previewLoading'"
        :locked="dialerLocked"
        @update:model-value="updateDialExtension"
        @digit="pressKey"
        @dial="handleDial"
        @erase="clearDigit"
      />

      <!-- CỘT 2: TRẠNG THÁI CUỘC GỌI (CALL STATUS - CENTER EXPANDING ACCORDION) -->
      <ActiveCallPanel
        :call="callState.activeCall"
        :own-audio-active="ownAudioActive"
        :peer-audio-active="peerAudioActive"
        :group="groupCallService.state"
        :contacts="contacts"
        :my-extension="userSessionState.extension"
        :my-name="userSessionState.displayName"
        :my-email="userSessionState.email"
        :duration-text="durationText"
        :can-add-participant="groupCallService.canInviteParticipants()"
        @mute="toggleMute"
        @hangup="hangupCall"
        @add-participant="openAddParticipantModal"
      />

      <!-- CỘT 3: DANH BẠ NHÂN VIÊN (CONTACTS PANEL) -->
      <DirectoryPanel
        :active="directoryActive"
        :requested-tab="requestedDirectoryTab"
        :busy="isCalling || isDialing || preparingGroup"
        :my-extension="userSessionState.extension"
        :extension-digits="userSessionState.extensionDigits"
        :default-department="defaultUserDepartment"
        :fallback-department="userSessionState.directoryDepartment"
        :search-query="searchTerm"
        :recent-contacts="recentContacts"
        :favorites-loading="initialFavoritesLoading"
        :load-contacts="loadDirectoryContacts"
        :peek-contacts="peekDirectoryContacts"
        :load-departments="loadDepartments"
        :refresh-presence="refreshVisiblePresence"
        :hydrate-contacts="hydrateMissingDirectoryContacts"
        @call="handleCallFromPanel"
        @remember="rememberContact"
        @favorite="toggleFavorite"
        @clear-search="clearSearch"
        @clear-recent="clearRecentContacts"
        @refresh-recent="refreshRecentContacts"
        @select-tab="syncDirectoryTabLink"
      >
        <template #groups><CallGroupsView @called="mobileTab = 'dialer'" /></template>
        <template #history="{ active }">
          <KeepAlive>
            <CallHistoryPanel v-if="active && directoryVisible" @callback="callBackFromHistory" />
          </KeepAlive>
        </template>
      </DirectoryPanel>
    </div>

    <!-- Modal Thêm thành viên vào cuộc gọi đang diễn ra -->
    <AddParticipantModal
      :is-open="showAddParticipantModal"
      :contacts="contacts"
      :call="callState.activeCall"
      :group="groupCallService.state"
      :my-extension="userSessionState.extension"
      :extension-digits="userSessionState.extensionDigits"
      :can-invite-contact="canInviteContact"
      :load-contacts="loadDirectoryContacts"
      :refresh-presence="refreshVisiblePresence"
      :submitting="submittingInvite"
      @close="closeAddParticipantModal"
      @confirm="confirmAddParticipants"
    />
  </div>
</template>

<script setup>
import { t, translateError } from '@/i18n/index.js'
import LoadingIndicator from '@/components/common/LoadingIndicator.vue'
import UiIcon, { iconGlyphs } from '@/components/common/UiIcon.vue'
import {
  ref,
  computed,
  watch,
  defineAsyncComponent,
  onMounted,
  onUnmounted,
  onActivated,
  onDeactivated,
} from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { authService, callService, groupCallService, contactService } from '@/services/index.js'
import { callState } from '@/state/callState.js'
import { userSessionState } from '@/state/sessionState.js'
import { callToneService } from '@/services/audio/audioService.js'
import { logger } from '@/services/common/loggerService.js'
import DialerPanel from '@/components/call/DialerPanel.vue'
import ActiveCallPanel from '@/components/call/ActiveCallPanel.vue'
import AddParticipantModal from '@/components/call/AddParticipantModal.vue'
import DirectoryPanel from '@/components/contacts/DirectoryPanel.vue'
import CallGroupsView from './CallGroupsView.vue'
import { useCallAudioActivity } from '@/composables/useCallAudioActivity.js'
import { captureSessionContext, isSessionContextCurrent } from '@/services/auth/sessionScope.js'
import { isWazoUserUuid } from '@/utils/contactMapper.js'
import { isGroupCallDisplayed } from '@/utils/callPolicy.js'

/** Chỉ nạp giao diện lịch sử khi người dùng mở tab. */
const CallHistoryPanel = defineAsyncComponent(function loadCallHistoryPanel() {
  return import('@/components/call/CallHistoryPanel.vue')
})

// View chỉ nối router/state với service và chuyển dữ liệu cho các cụm giao diện.
const searchTerm = ref('')
const directoryActive = ref(false)

/** Chỉ yêu cầu đo khi đang ở màn gọi và có một cuộc gọi 1–1 đã kết nối. */
const audioActivityCall = computed(function getAudioActivityCall() {
  const call = callState.activeCall
  if (
    !directoryActive.value ||
    call?.status !== 'connected' ||
    isGroupCallDisplayed(call, groupCallService.state)
  )
    return null
  return call
})

/** Chuyển yêu cầu đo sang CallService, nơi đang sở hữu phiên SIP thay vì tìm audio trong DOM. */
function readCallAudioStats(call) {
  return callService.readCallAudioStats?.(call)
}

const { ownAudioActive, peerAudioActive } = useCallAudioActivity(
  audioActivityCall,
  readCallAudioStats,
)
const preparingGroup = ref(false)
const submittingInvite = ref(false)
const initialFavoritesLoading = ref(false)
let inviteDialogVersion = 0
let recentRefresh = null
/** Hiển thị lịch sử của phiên hiện tại với tên và presence đã biết. */
const recentContacts = computed(() => contactService.getRecentContacts())

/** Đọc bộ phận mặc định của người dùng từ state phiên hoặc localStorage (đồng nhất với Header). */
function readDefaultUserDepartment() {
  if (userSessionState.department) return userSessionState.department
  try {
    return localStorage.getItem('smartcall_department') || ''
  } catch {
    return ''
  }
}

/** Bộ phận mặc định từ hồ sơ Single ID để gợi ý khi người dùng mở tab Bộ phận. */
const defaultUserDepartment = computed(readDefaultUserDepartment)

/** Đọc danh sách có phạm vi từ dịch vụ danh bạ. */
function loadDirectoryContacts(query) {
  return query.tab === 'favorites'
    ? contactService.listFavorites(query)
    : contactService.listPublishedContacts(query)
}

/** Kiểm tra nhanh RAM cache của Yêu thích/Bộ phận để đổi tab tức thì không chớp màn hình tải. */
function peekDirectoryContacts(query) {
  return contactService.peekDirectoryContacts?.(query) || null
}

/** Nạp dấu sao khi vào màn gọi để thẻ Gần đây có trạng thái đúng trước khi cho bấm nút sao. */
async function loadInitialFavorites() {
  if (initialFavoritesLoading.value || peekDirectoryContacts({ tab: 'favorites' })) return
  const context = captureSessionContext()
  initialFavoritesLoading.value = true
  try {
    await contactService.listFavorites()
  } catch {
    // Lỗi đọc nền không cản danh bạ hoặc cuộc gọi. Người dùng vẫn có thể mở tab Yêu thích để thử lại.
  } finally {
    if (isSessionContextCurrent(context)) initialFavoritesLoading.value = false
  }
}

/** Chuyển lệnh tải presence khi panel lấy lại focus hoặc khi socket mở lại. */
function refreshVisiblePresence(contacts, force, signal) {
  void contactService.refreshDirectoryPresence(contacts, force, signal)
}

/** Chỉ bổ sung trường còn thiếu cho danh bạ và Yêu thích. Gần đây đã có lượt xác minh riêng. */
function hydrateMissingDirectoryContacts(contacts, recent) {
  if (recent) return
  /** Kiểm tra liên hệ có UUID Wazo hợp lệ và còn thiếu email hoặc bộ phận cần nạp bổ sung. */
  function needsIdentityHydration(contact) {
    return isWazoUserUuid(contact?.uuid) && (!contact.email || !contact.dept)
  }
  /** Trích xuất chuỗi UUID đã chuẩn hóa để gửi tra cứu theo lô lên ContactService. */
  function extractContactUuid(contact) {
    return String(contact.uuid).trim()
  }
  const uuids = contacts.filter(needsIdentityHydration).map(extractContactUuid)
  if (uuids.length && typeof contactService.hydrateContactsByUuid === 'function') {
    /** Bỏ qua lỗi nạp bổ sung nền để không gián đoạn thao tác tra danh bạ trên giao diện. */
    function ignoreHydrationError() {}
    void contactService.hydrateContactsByUuid(uuids).catch(ignoreHydrationError)
  }
}

/** Lấy tên các bộ phận trước khi chọn, tránh đoán từ trang hiện tại. */
function loadDepartments(signal, force) {
  return contactService.listDepartments(signal, force)
}

/** Ghi liên hệ đã được người dùng chọn trong kết quả tìm kiếm. */
function rememberContact(contact) {
  contactService.rememberRecentContact(contact)
}

/** Xóa lịch sử tra liên hệ của phiên đang dùng. */
function clearRecentContacts() {
  contactService.clearRecentContacts()
}

/** Gộp các lần mở hoặc lấy lại focus gần nhau; lỗi đọc giữ danh sách hiện có để thử lại. */
async function refreshRecentContacts() {
  if (recentRefresh) return
  const controller = new AbortController()
  recentRefresh = controller
  try {
    await contactService.refreshRecentContacts(controller.signal)
  } catch (error) {
    if (!controller.signal.aborted && error?.name !== 'StaleSessionError')
      logger.warn('API', 'Chưa xác minh được liên hệ gần đây:', error)
  } finally {
    if (recentRefresh === controller) recentRefresh = null
  }
}
/**
 * Truyền điều kiện khả dụng của ContactService xuống component dưới dạng hàm, không để UI tự đọc
 * API.
 */
const canInviteContact = (contact) => contactService.isContactAvailableForCall(contact)
/** Mở modal lựa chọn người; việc mời thật chỉ bắt đầu sau khi người dùng xác nhận. */
const openAddParticipantModal = () => {
  // Chặn thao tác nếu nhánh vừa kết thúc hoặc cuộc gọi chỉ được tổng đài trả lời.
  if (!groupCallService.canInviteParticipants()) return
  inviteDialogVersion++
  showAddParticipantModal.value = true
}
/** Đóng modal mời người; lựa chọn tạm thuộc component và được reset theo vòng đời mở/đóng. */
const closeAddParticipantModal = () => {
  inviteDialogVersion++
  showAddParticipantModal.value = false
}
/** Service quyết định host/ủy quyền; View chỉ hiển thị lỗi khi không gửi được yêu cầu. */
const confirmAddParticipants = async (extensions) => {
  if (submittingInvite.value) return
  const version = inviteDialogVersion
  submittingInvite.value = true
  try {
    const targets = await prepareSelectedTargets(extensions)
    if (!targets.length || !showAddParticipantModal.value || inviteDialogVersion !== version) return
    await groupCallService.addParticipantsToGroupCall(targets)
    if (inviteDialogVersion === version) closeAddParticipantModal()
  } catch (error) {
    logger.error('CALL', 'Thêm thành viên vào cuộc gọi thất bại:', error)
    window.dispatchEvent(
      new CustomEvent('app-toast', {
        detail: { message: translateError(error, 'callsUi.inviteFailed'), type: 'warning' },
      }),
    )
  } finally {
    submittingInvite.value = false
  }
}

const route = useRoute()

const router = useRouter()

const extension = ref('')
let autoDialTimer

const mobileTab = ref('dialer')
const narrowLayoutQuery = window.matchMedia('(max-width: 768px)')
const narrowLayout = ref(narrowLayoutQuery.matches)

/** Trên màn hẹp chỉ giữ lịch sử hoạt động khi người dùng đang nhìn khung danh bạ. */
const directoryVisible = computed(function isDirectoryVisible() {
  return !narrowLayout.value || mobileTab.value === 'contacts'
})

/** Đồng bộ điều kiện hiển thị lịch sử khi đổi chiều rộng cửa sổ qua ngưỡng CSS. */
function syncNarrowLayout(event) {
  narrowLayout.value = event.matches
}

/**
 * Đọc danh bạ hiện tại theo cơ chế phản ứng của Vue, không tạo bản sao dữ liệu riêng cho giao
 * diện.
 */
const contacts = computed(() => contactService.getKnownContacts())

/** Đọc cả máy đang mời và đã nối, kể cả khi hai người vẫn đang thấy màn gọi 1–1. */
function readGroupProfileExtensions() {
  const call = callState.activeCall
  const group = groupCallService.state
  if (!call) return []
  return [
    ...new Set([
      ...(call.groupConnectedExtensions || group.groupConnectedExtensions || []),
      ...(call.groupPendingExtensions || group.groupPendingExtensions || []),
    ]),
  ]
}

/** Tra tên và ảnh ngay khi người mới được mời để máy thành viên có thể hiện tên trước khi ghép. */
async function hydrateGroupProfiles([call, extensions], [previousCall, previous = []]) {
  const context = captureSessionContext()

  /** Chỉ tra người mới của cuộc gọi hiện tại, không tra lại mình hoặc người đã có trong nhóm. */
  function isNewMember(extension) {
    return (
      extension !== userSessionState.extension &&
      (call !== previousCall || !previous.includes(extension))
    )
  }

  /** Đọc hồ sơ đã có hoặc tra chính xác máy lẻ, để UI vẫn dùng số khi dịch vụ danh bạ lỗi. */
  async function loadMemberIdentity(extension) {
    try {
      return (
        contactService.findContactByExtension(extension) ||
        (await contactService.getOrLookupContact(extension))
      )
    } catch {
      return null
    }
  }

  const newMembers = extensions.filter(isNewMember)
  if (!newMembers.length) return
  const members = await Promise.all(newMembers.map(loadMemberIdentity))

  // Lượt tra chậm không được gửi thêm yêu cầu cho cuộc gọi hoặc phiên đã đóng.
  if (call !== callState.activeCall || !isSessionContextCurrent(context)) return
  const currentMembers = readGroupProfileExtensions()

  /** Bổ sung tên hoặc email theo UUID cho người vẫn đang được mời hoặc đã được ghép. */
  function needsProfile(member, index) {
    return (
      currentMembers.includes(newMembers[index]) &&
      isWazoUserUuid(member?.uuid) &&
      (!member.name || member.nameIsFallback || !member.email)
    )
  }

  const missingUuids = members.filter(needsProfile).map((member) => member.uuid)
  if (!missingUuids.length) return
  try {
    await contactService.hydrateContactsByUuid(missingUuids)
  } catch {
    // Giữ avatar viết tắt nếu không nạp được email, để cuộc gọi vẫn hiển thị thành viên.
  }
}

/** Nạp hồ sơ cả khi người dùng mở màn gọi sau khi đã có một lời mời hoặc đã nối hội nghị. */
watch([() => callState.activeCall, readGroupProfileExtensions], hydrateGroupProfiles, {
  immediate: true,
})

/** Cho biết có cuộc gọi đang được quản lý để bật/tắt vùng đàm thoại và chặn thao tác gọi chồng. */
const isCalling = computed(() => Boolean(callState.activeCall))

/** Đọc trạng thái tắt microphone của cuộc gọi để đồng bộ biểu tượng và nút điều khiển. */
const isMuted = computed(() => Boolean(callState.activeCall?.isMuted))

/** Cho biết lệnh quay số còn đang xử lý để giao diện khóa thao tác gọi lặp. */
const isDialing = computed(() => Boolean(callService.isDialing))

/** Khóa cả ô nhập và bàn phím khi đang quay số hoặc đã có cuộc gọi. */
const dialerLocked = computed(() => isCalling.value || isDialing.value)

const matchedDialContact = ref(null)
const dialPreviewKey = ref('')
/** Dịch trạng thái tra cứu đang hiển thị khi máy lẻ hoặc ngôn ngữ thay đổi. */
const dialPreviewMessage = computed(() => (dialPreviewKey.value ? t(dialPreviewKey.value) : ''))

/** Tra đúng số đã nhập qua service, độc lập với kết quả và trang danh bạ đang mở. */
function previewDialTarget([value, active], previous, onCleanup) {
  matchedDialContact.value = null
  dialPreviewKey.value = ''
  const number = value.trim()
  if (!active || !/^\d{3,}$/.test(number) || callState.activeCall) return
  const context = captureSessionContext()
  let canceled = false
  dialPreviewKey.value = 'callsUi.previewLoading'
  /** Bỏ phản hồi của số cũ, màn đã đóng hoặc phiên đã hết trước khi hiển thị. */
  function isPreviewCurrent() {
    return !canceled && extension.value === value && isSessionContextCurrent(context)
  }

  /** Hiển thị liên hệ đã xác minh rồi lấy trạng thái cho riêng UUID đó. */
  async function lookupPreview() {
    try {
      const contact = await contactService.getOrLookupContact(number)
      if (!isPreviewCurrent()) return
      matchedDialContact.value = contact
      dialPreviewKey.value = contact ? '' : 'callsUi.previewNotFound'
      if (contact) await contactService.refreshDirectoryPresence([contact])
    } catch {
      if (isPreviewCurrent()) dialPreviewKey.value = 'callsUi.previewFailed'
    }
  }
  const timer = setTimeout(lookupPreview, 300)
  /** Hủy debounce và chặn phản hồi đã bắt đầu trước khi đổi số hoặc rời màn. */
  function cancelPreview() {
    canceled = true
    clearTimeout(timer)
  }
  onCleanup(cancelPreview)
}
watch([extension, directoryActive], previewDialTarget)

/** Định dạng số giây đàm thoại thành phút:giây để hiển thị trên khung gọi và thanh gọi nhỏ. */
function formatActiveCallDuration() {
  const s = callState.activeCall?.duration || 0
  const m = Math.floor(s / 60)
  const rem = s % 60
  return `${String(m).padStart(2, '0')}:${String(rem).padStart(2, '0')}`
}

/** Thời lượng đàm thoại hiện tại dạng mm:ss. */
const formattedDuration = computed(formatActiveCallDuration)

/** Chọn nhãn thời gian phù hợp: chưa gọi, đang kết nối/đổ chuông hoặc thời lượng đàm thoại. */
function buildDurationText() {
  if (!callState.activeCall) return '00:00'
  if (callState.activeCall.status === 'answering') return t('callsUi.connecting')
  if (callState.activeCall.status === 'ringing')
    return `${iconGlyphs['phone-text']} ${t('callsUi.ringing')}`
  return formattedDuration.value
}

/** Chuỗi hiển thị trạng thái kết nối hoặc thời lượng cuộc gọi ở ActiveCallPanel. */
const durationText = computed(buildDurationText)

/** Xác minh người được mời, giữ guard phiên và cuộc gọi khi API trả muộn. */
async function prepareSelectedTargets(contacts) {
  if (preparingGroup.value) return []
  const context = captureSessionContext()
  const generation = callService.callGeneration
  const callId = callState.activeCall?.callId
  preparingGroup.value = true
  try {
    const result = await contactService.prepareGroupTargets(contacts)
    if (
      !isSessionContextCurrent(context) ||
      generation !== callService.callGeneration ||
      callState.activeCall?.callId !== callId
    )
      return []
    if (result.rejected.length)
      window.dispatchEvent(
        new CustomEvent('app-toast', {
          detail: {
            type: 'warning',
            message: t('groupsUi.rejected', { reasons: result.rejected.join(', ') }),
          },
        }),
      )
    return result.extensions
  } catch (error) {
    logger.warn('CALL', 'Kiểm tra thành viên mời vào nhóm thất bại:', error)
    if (isSessionContextCurrent(context))
      window.dispatchEvent(
        new CustomEvent('app-toast', {
          detail: {
            type: 'warning',
            message: translateError(error, 'callsUi.inviteCheckFailed'),
          },
        }),
      )
    return []
  } finally {
    preparingGroup.value = false
  }
}

/** Cập nhật số đang nhập; bỏ qua sự kiện còn đến khi cuộc gọi vừa khóa ô nhập. */
function updateDialExtension(value) {
  if (dialerLocked.value) return
  extension.value = value
}

/** Nhập phím số trước khi gọi và phát tiếng phản hồi cục bộ sau khi cập nhật ô nhập. */
function pressKey(key) {
  // Sự kiện đến sát lúc khóa bàn phím hoặc mang ký hiệu phím không được thêm vào máy lẻ.
  if (dialerLocked.value || !/^[0-9]$/.test(key)) return
  if (extension.value.length < 8) {
    extension.value += key
    logger.info('UI', `Bấm phím [${key}] trên bàn phím số (Số hiện tại: ${extension.value})`)
  }
  callToneService.playKeypadTone(key)
}

/** Xóa ký tự cuối của số đang nhập khi bàn phím được mở. */
function clearDigit() {
  if (dialerLocked.value) return
  extension.value = extension.value.slice(0, -1)
}

/** Bỏ qua lỗi điều hướng router.replace khi người dùng chuyển trang hoặc trùng query hiện tại. */
const ignoreRouterReplaceError = () => {}

/** Xóa từ khóa trên UI và query q của router để trạng thái tìm kiếm không tự quay lại. */
const clearSearch = () => {
  searchTerm.value = ''
  if (route.query && route.query.q) {
    const remainingQuery = { ...route.query }
    delete remainingQuery.q
    router.replace({ path: '/calls', query: remainingQuery }).catch(ignoreRouterReplaceError)
  }
}

/** Lấy số từ bàn phím và UUID từ liên kết tự gọi nếu hai số khớp nhau. */
function handleDial() {
  const targetExtension = extension.value.trim()
  const expectedUuid =
    route.query.number === targetExtension ? String(route.query.peerUuid || '') : ''
  return dialExtension(targetExtension, expectedUuid)
}

/** Quay số từ bàn phím hoặc lịch sử, cập nhật Gần đây và dọn số cùng query đã xử lý. */
async function dialExtension(targetExtension, expectedUuid) {
  // Lệnh hẹn hoặc thao tác bấm nhanh có thể tới sau khi một cuộc gọi đã bắt đầu.
  if (dialerLocked.value || !targetExtension) return
  const context = captureSessionContext()
  const result = expectedUuid
    ? await callService.startCall(targetExtension, { expectedUuid })
    : await callService.startCall(targetExtension)
  // Phiên cũ có thể hoàn tất sau khi đã đổi tài khoản hoặc site.
  if (!isSessionContextCurrent(context)) return
  if (result?.success)
    contactService.rememberRecentContact(contactService.findContactByExtension(targetExtension))
  if (extension.value.trim() === targetExtension) {
    if (result?.success) extension.value = ''
    cleanCallQueryParams()
  }
}

/** Gọi lại từ lịch sử và mở khung điều khiển trên màn hẹp khi bắt đầu quay số. */
function callBackFromHistory({ extension: historyExtension, expectedUuid }) {
  // Giữ tab lịch sử và số đang nhập khi đang bận; tránh ghi đè cuộc gọi đang chạy.
  if (dialerLocked.value || preparingGroup.value) {
    window.dispatchEvent(
      new CustomEvent('app-toast', {
        detail: { type: 'warning', message: t('logic.calls.finishCurrentFirst') },
      }),
    )
    return
  }
  mobileTab.value = 'dialer'
  extension.value = historyExtension
  return dialExtension(historyExtension, expectedUuid)
}

/** Nhận liên hệ từ panel và tra lại trạng thái/UUID trước khi quay số. */
async function handleCallFromPanel(contact) {
  if (!contact?.number) return
  contactService.rememberRecentContact(contact)
  mobileTab.value = 'dialer'
  extension.value = ''
  await callService.startCall(contact.number, {
    name: contact.nameIsFallback ? '' : contact.name,
    dept: contact.dept,
    expectedUuid: contact.uuid,
  })
}

/** Gọi service bật/tắt yêu thích và chỉ hiện thông báo theo kết quả được server xác nhận. */
const toggleFavorite = async (contact) => {
  // Bỏ qua thao tác đến sớm vì dấu sao chưa phản ánh trạng thái lấy từ tổng đài.
  if (initialFavoritesLoading.value) return
  try {
    const enabled = await contactService.toggleFavorite(contact)
    window.dispatchEvent(
      new CustomEvent('app-toast', {
        detail: {
          type: 'success',
          message: enabled ? t('callsUi.favoriteAdded') : t('callsUi.favoriteRemoved'),
        },
      }),
    )
  } catch (error) {
    logger.error('API', 'Cập nhật danh sách Yêu thích thất bại:', error)
    window.dispatchEvent(
      new CustomEvent('app-toast', {
        detail: { type: 'error', message: translateError(error, 'callsUi.favoriteFailed') },
      }),
    )
  }
}

/** Dọn tham số tự gọi đã xử lý để refresh không phát lại cuộc gọi. */
const cleanCallQueryParams = () => {
  if (
    route.query &&
    (route.query.number ||
      route.query.autocall ||
      route.query.callbackAt ||
      route.query.active ||
      route.query.direction ||
      route.query.name ||
      route.query.dept)
  ) {
    const remainingQuery = { ...route.query }
    delete remainingQuery.number
    delete remainingQuery.autocall
    delete remainingQuery.callbackAt
    delete remainingQuery.peerUuid
    delete remainingQuery.active
    delete remainingQuery.direction
    delete remainingQuery.name
    delete remainingQuery.dept
    router.replace({ path: '/calls', query: remainingQuery }).catch(ignoreRouterReplaceError)
  }
}

/** Xóa số đang nhập và query gọi khi service thông báo cuộc gọi đã kết thúc. */
const onCallEnded = () => {
  extension.value = ''
  cleanCallQueryParams()
}

/** Cúp cuộc gọi hiện tại qua CallService và dọn trạng thái nhập của màn hình. */
const hangupCall = () => {
  callService.hangupCurrentCall()
  extension.value = ''
  cleanCallQueryParams()
}

/** Chuyển yêu cầu tắt/bật microphone tới CallService thay vì sửa trực tiếp SDK từ component. */
const toggleMute = () => {
  callService.toggleMute()
}

const showAddParticipantModal = ref(false)

/** Nhận từ khóa từ URL và đồng bộ vào thanh tìm kiếm danh bạ (tự mở tab Danh bạ trên mobile). */
function syncSearchTermFromRoute(newQuery) {
  if (newQuery === undefined || newQuery === null) return
  searchTerm.value = String(newQuery)
  if (typeof window !== 'undefined' && window.innerWidth < 768) {
    mobileTab.value = 'contacts'
  }
}

/** Nhận liên kết Gọi nhóm hoặc Lịch sử trên màn Gọi điện và Danh bạ. */
const requestedDirectoryTab = computed(function getDirectoryTabFromLink() {
  if (route.path !== '/calls') return ''
  if (route.query.tab === 'groups') return 'group'
  return route.query.tab === 'history' ? 'history' : ''
})

/** Mở khung bên phải trên màn hẹp khi liên kết yêu cầu một tab cụ thể. */
function showDirectoryFromLink(requested) {
  if (requested) mobileTab.value = 'contacts'
}

/** Cập nhật liên kết Gọi nhóm/Lịch sử và gỡ tab cũ khi người dùng quay về danh bạ. */
function syncDirectoryTabLink(tab) {
  const linkTab = { group: 'groups', history: 'history' }[tab]
  if (route.query.tab === linkTab) return
  const query = { ...route.query }
  if (linkTab) query.tab = linkTab
  else delete query.tab
  router.replace({ path: '/calls', query }).catch(ignoreRouterReplaceError)
}

/** Nhận yêu cầu quay số từ URL; chỉ tự động gọi khi không có cuộc gọi đang hoạt động. */
function handleRouteNumberChange(newNum) {
  clearTimeout(autoDialTimer)
  if (!newNum) return
  if (route.query.active === 'true' || isCalling.value) {
    if (isCalling.value && route.query.autocall === 'true') {
      window.dispatchEvent(
        new CustomEvent('app-toast', {
          detail: { type: 'warning', message: t('logic.calls.finishCurrentFirst') },
        }),
      )
      cleanCallQueryParams()
    } else {
      // Đang trong cuộc gọi hoặc vừa nhận cuộc gọi từ Modal: không đưa số vào ô nhập bàn phím.
      extension.value = ''
    }
    return
  }
  extension.value = String(newNum)
  if (route.query.autocall === 'true') {
    if (!callState.activeCall && !callService.hasActiveCall()) {
      const context = captureSessionContext()
      /** Chỉ tự quay đúng số ban đầu nếu lệnh URL, ô nhập và phiên còn khớp. */
      function dialFromRoute() {
        if (
          route.path === '/calls' &&
          String(route.query.number) === String(newNum) &&
          extension.value === String(newNum) &&
          isSessionContextCurrent(context)
        )
          void handleDial()
      }
      autoDialTimer = setTimeout(dialFromRoute, 150)
    } else {
      window.dispatchEvent(
        new CustomEvent('app-toast', {
          detail: { type: 'warning', message: t('logic.calls.finishCurrentFirst') },
        }),
      )
      cleanCallQueryParams()
    }
  }
}

/** Đồng bộ lại thao tác gọi từ URL kể cả khi bấm Gọi lại cùng một số hai lần liên tiếp. */
function handleRouteDialQueryChange([newNum]) {
  handleRouteNumberChange(newNum)
}

/** Đóng modal mời và dọn query/số nhập ngay khi cuộc gọi kết thúc. */
function resetCallsViewOnCallEnd(newCall, oldCall) {
  if (!newCall && oldCall) {
    closeAddParticipantModal()
    extension.value = ''
    cleanCallQueryParams()
  }
}

watch(() => route.query.q, syncSearchTermFromRoute, { immediate: true })
watch(requestedDirectoryTab, showDirectoryFromLink, { immediate: true })
watch(
  [() => route.query.number, () => route.query.autocall, () => route.query.callbackAt],
  handleRouteDialQueryChange,
  { immediate: true },
)
watch(() => callState.activeCall, resetCallsViewOnCallEnd)

/** Đăng ký sự kiện của màn hình gọi trong suốt vòng đời component. */
function registerCallViewListeners() {
  activateCallsView()
  narrowLayoutQuery.addEventListener('change', syncNarrowLayout)
  window.addEventListener('smartcall-call-ended', onCallEnded)
}

/** Nhận từ khóa trong URL và nạp dấu sao khi màn hình gọi được hiển thị. */
function activateCallsView() {
  directoryActive.value = true
  if (route.query.q) searchTerm.value = String(route.query.q)
  void authService?.ensureProfileEmail?.()
  void loadInitialFavorites()
}

/** Hủy truy vấn tìm khi rời tab giữ bằng KeepAlive. */
function deactivateDirectory() {
  directoryActive.value = false
  recentRefresh?.abort()
  recentRefresh = null
  clearTimeout(autoDialTimer)
}

/** Hủy lịch gọi từ URL và gỡ listener khi component kết thúc vòng đời. */
function disposeCallsView() {
  deactivateDirectory()
  narrowLayoutQuery.removeEventListener('change', syncNarrowLayout)
  window.removeEventListener('smartcall-call-ended', onCallEnded)
}

onMounted(registerCallViewListeners)
onActivated(activateCallsView)
onDeactivated(deactivateDirectory)
onUnmounted(disposeCallsView)
</script>

<style>
/* CSS chỉ áp dụng trong .calls-view để giữ nguyên layout khi tách component. */
.calls-view {
  max-width: 1560px;
  margin: 0 auto;
  padding: 0 16px;
}

.calls-view .view-header {
  margin-bottom: 20px;
}

.calls-view .header-titles h1 {
  font-size: 1.5rem;
  color: #1e293b;
  margin: 0 0 4px 0;
  font-weight: 700;
}

.calls-view .sub-text {
  color: #64748b;
  font-size: 0.88rem;
}
.calls-view .mobile-segmented-bar {
  display: none;
  background: #e2e8f0;
  padding: 4px;
  border-radius: 10px;
  margin-bottom: 16px;
  gap: 4px;
}

.calls-view .seg-btn {
  flex: 1;
  padding: 8px 12px;
  border: none;
  background: transparent;
  font-size: 0.88rem;
  font-weight: 600;
  color: #475569;
  border-radius: 8px;
  cursor: pointer;
  transition: all 0.2s;
}
.calls-view .mobile-active-call-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: #0f172a;
  color: white;
  padding: 10px 14px;
  border-radius: 10px;
  margin-bottom: 14px;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.2);
  border: 1px solid #334155;
}

.calls-view .bar-call-info {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 0.88rem;
}

.calls-view .mini-pulse-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #22c55e;
  box-shadow: 0 0 6px rgba(34, 197, 94, 0.8);
  animation: calls-view-pulse-ring 1.5s infinite;
}

.calls-view .bar-duration {
  font-family: monospace;
  color: #34d399;
  font-weight: 700;
}

.calls-view .bar-call-actions {
  display: flex;
  gap: 8px;
  align-items: center;
}

.calls-view .btn-mini-control {
  background: #334155;
  border: none;
  border-radius: 6px;
  padding: 4px 8px;
  cursor: pointer;
  font-size: 0.9rem;
}

.calls-view .btn-mini-hangup {
  background: #ef4444;
  color: white;
  border: none;
  border-radius: 6px;
  padding: 5px 12px;
  font-size: 0.8rem;
  font-weight: 700;
  cursor: pointer;
}
.calls-view .calls-grid-layout {
  display: flex;
  justify-content: center;
  align-items: stretch;
  width: 100%;
  max-width: 1400px;
  height: 580px;
  margin: 0 auto;
  transition: all 0.45s cubic-bezier(0.16, 1, 0.3, 1);
}

@keyframes calls-view-pulse-ring {
  0% {
    box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.4);
  }
  70% {
    box-shadow: 0 0 0 12px rgba(16, 185, 129, 0);
  }
  100% {
    box-shadow: 0 0 0 0 rgba(16, 185, 129, 0);
  }
}

@keyframes calls-view-pulse-ring-amber {
  0% {
    box-shadow: 0 0 0 0 rgba(245, 158, 11, 0.5);
  }
  70% {
    box-shadow: 0 0 0 12px rgba(245, 158, 11, 0);
  }
  100% {
    box-shadow: 0 0 0 0 rgba(245, 158, 11, 0);
  }
}
@media (max-width: 1199px) and (min-width: 768px) {
  .calls-view .calls-grid-layout {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 16px;
    height: auto;
  }

  .calls-view .dialer-col {
    width: 300px;
    margin-right: 0;
  }
}
@media (max-width: 768px) {
  .calls-view .mobile-segmented-bar {
    display: flex;
  }

  .calls-view .calls-grid-layout {
    display: block;
    height: auto;
  }

  .calls-view .calls-grid-layout.mobile-show-dialer .dialer-col {
    display: block;
    width: 100%;
    margin-right: 0;
    margin-bottom: 16px;
  }

  .calls-view .calls-grid-layout.mobile-show-dialer .contacts-col,
  .calls-view .calls-grid-layout.mobile-show-contacts .dialer-col {
    display: none;
  }

  .calls-view .dialer-box {
    padding: 16px;
    height: auto;
    max-height: none;
  }

  .calls-view .key-btn {
    width: 52px;
    height: 52px;
    font-size: 1.15rem;
  }
}

@keyframes calls-view-pulseOpacity {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.55;
  }
}

@keyframes calls-view-fadeInModal {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
}

@keyframes calls-view-scaleUpModal {
  from {
    transform: scale(0.95);
    opacity: 0;
  }
  to {
    transform: scale(1);
    opacity: 1;
  }
}
</style>
