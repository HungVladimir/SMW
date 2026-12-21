<template>
  <div id="app" class="app-container">
    <!-- 1. Trang công khai (/callback, /download) hoặc trang quản trị độc lập (/admin) -->
    <div v-if="isStandalonePage" :class="isAdminPage ? 'admin-fullscreen' : 'auth-fullscreen'">
      <router-view />
    </div>

    <!-- 2. Layout ứng dụng chính (Chỉ mount khi đã xác thực đầy đủ) -->
    <div v-else-if="isLoggedIn" class="main-layout">
      <AppHeader
        :logging-out="loggingOut"
        @open-settings="showSettings = true"
        @logout="handleLogout"
      />

      <div class="app-body">
        <AppSidebar :show-admin-shortcut="showAdminShortcut && !loggingOut" />

        <main class="app-content">
          <router-view v-slot="{ Component }">
            <keep-alive>
              <component
                :is="Component"
                :key="`${userSessionState.userUuid || 'guest'}-${$route.name}`"
              />
            </keep-alive>
          </router-view>
        </main>
      </div>

      <SettingsModal
        :is-open="showSettings"
        :notification-status="callNotificationStatus"
        :notification-requesting="requestingCallNotifications"
        @toggle-notifications="toggleCallNotifications"
        @close="showSettings = false"
      />

      <IncomingCallModal
        :is-open="showIncomingModal"
        :call-data="incomingCallData"
        :group-preview="incomingGroupPreview"
        @accept="onAcceptIncomingCall"
        @reject="onRejectIncomingCall"
        @timeout="onMissedIncomingCall"
      />
    </div>

    <!-- 3. Khung chọn site hoặc chờ chuyển hướng Single ID (Không mount router-view riêng tư) -->
    <div v-else class="sso-redirect-shell">
      <SiteSelectorShell
        v-if="!showKickedModal && showSiteSelector"
        :sites="availableSites"
        :default-site="defaultSiteKey"
      />
      <div v-else-if="!showKickedModal" class="sso-redirect-card" role="status">
        <LanguageSelector class="auth-corner-language" compact />
        <img src="/app-icon.webp" :alt="t('brand.name')" class="sso-redirect-logo" />
        <p class="sso-redirect-title">
          <LoadingIndicator>{{ t('app.redirecting') }}</LoadingIndicator>
        </p>
        <p class="sso-redirect-desc">{{ t('app.redirectHelp') }}</p>
      </div>
    </div>

    <!-- 4. Thông báo Toast nổi -->
    <AppToast />

    <!-- 5. Modal Cảnh báo Đăng nhập 1 Thiết bị (Single Device Login) -->
    <div v-if="showKickedModal && !isStandalonePage" class="kicked-modal-overlay">
      <div class="kicked-modal-card">
        <LanguageSelector class="auth-corner-language" compact />
        <div class="kicked-modal-icon"><UiIcon name="warning" /></div>
        <h3 class="kicked-modal-title">{{ t('app.sessionKickedTitle') }}</h3>
        <p class="kicked-modal-desc">{{ t('app.sessionKickedHelp') }}</p>
        <div class="kicked-modal-actions">
          <button type="button" class="btn-relogin-back" @click="handleReturnToSiteSelection">
            {{ t('app.backToSiteSelection') }}
          </button>
          <button type="button" class="btn-relogin-submit" @click="handleRelogin">
            {{ t('app.signInAgain') }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import UiIcon from '@/components/common/UiIcon.vue'
import LoadingIndicator from '@/components/common/LoadingIndicator.vue'
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { authService, callService, contactService } from '@/services/index.js'
import { callState } from '@/state/callState.js'
import { userSessionState } from '@/state/sessionState.js'
import AppHeader from '@/components/layout/AppHeader.vue'
import AppSidebar from '@/components/layout/AppSidebar.vue'
import AppToast from '@/components/common/AppToast.vue'
import SettingsModal from '@/components/common/SettingsModal.vue'
import SiteSelectorShell from '@/components/common/SiteSelectorShell.vue'
import IncomingCallModal from '@/components/call/IncomingCallModal.vue'
import LanguageSelector from '@/components/common/LanguageSelector.vue'
import { useWebUsage } from '@/composables/useWebUsage.js'
import { useIncomingCallNotification } from '@/composables/useIncomingCallNotification.js'
import { t } from '@/i18n/index.js'
import { isWazoUserUuid, resolveCallParticipantName } from '@/utils/contactMapper.js'
import { captureSessionContext, isSessionContextCurrent } from '@/services/auth/sessionScope.js'
import { fetchAdminShortcutAccess } from '@/services/auth/singleIdApi.js'

const router = useRouter()
const route = useRoute()

// --- State Management ---
const isLoggedIn = ref(false)
const showSettings = ref(false)
const loggingOut = ref(false)
const showKickedModal = ref(false)
const showSiteSelector = ref(false)
const showAdminShortcut = ref(false)
const availableSites = ref([])
const defaultSiteKey = ref('')
let unmounted = false
let initSettled = false
let unauthInitPromise = null

/** Bỏ qua lỗi điều hướng trùng đích hoặc bị hủy khi phiên vừa chuyển trạng thái. */
const ignoreNavigationError = () => {}

/** Hủy mount giao diện riêng tư, đóng Settings và hiện cảnh báo khi phiên bị thu hồi. */
const handleSessionKicked = () => {
  isLoggedIn.value = false
  showSettings.value = false
  showSiteSelector.value = false
  showKickedModal.value = true
}

/** Đóng cảnh báo phiên bị thu hồi và chuyển sang đăng nhập lại qua Single ID theo site đã lưu. */
const handleRelogin = () => {
  showKickedModal.value = false
  const selectedSite =
    typeof authService.getSelectedSiteKey === 'function' ? authService.getSelectedSiteKey() : ''
  if (selectedSite) {
    authService.beginSingleIdLogin(selectedSite)
    return
  }
  authService.beginSingleIdLogin()
}

/** Đóng cảnh báo, để màn chọn site tự nạp danh sách trong khi phiên cũ vẫn bị thu hồi. */
function handleReturnToSiteSelection() {
  availableSites.value = null
  defaultSiteKey.value = ''
  showSiteSelector.value = true
  showKickedModal.value = false
}

/** Đọc trạng thái mở modal cuộc gọi đến trực tiếp từ callState (SSOT). */
const showIncomingModal = computed(() => Boolean(callState.incomingCall))
/** Đọc dữ liệu cuộc gọi đến từ state chung để truyền cho modal, không giữ một bản session riêng. */
const incomingCallData = computed(() => callState.incomingCall)

/** Giữ cùng danh sách với phiên đang đổ chuông để theo dõi người mới được mời. */
function readIncomingGroupExtensions() {
  return callState.incomingCall?.incomingGroupExtensions
}

/** Tạo dữ liệu hiển thị theo cache danh bạ; máy lẻ vẫn dùng được khi lookup chưa trả về. */
function describeIncomingGroupMember(extension) {
  const contact = contactService.findContactByExtension(extension)
  return {
    extension,
    name: resolveCallParticipantName(contact) || t('callUi.extension', { extension }),
    email: contact?.email || '',
  }
}

/** Lấy avatar và tên mới nhất cho từng người trong danh sách lời mời. */
const incomingGroupPreview = computed(function readIncomingGroupPreview() {
  return (readIncomingGroupExtensions() || []).map(describeIncomingGroupMember)
})

/** Nạp tên và email cho các máy lẻ mới trong preview mà không trì hoãn màn nghe máy. */
async function hydrateIncomingGroupContacts([call, extensions], [previousCall, previous]) {
  const context = captureSessionContext()
  const lookups = []
  /** Dùng hồ sơ đang có hoặc tra chính xác máy lẻ, giữ số máy khi tra thất bại. */
  async function loadIncomingMember(extension) {
    try {
      return (
        contactService.findContactByExtension(extension) ||
        (await contactService.getOrLookupContact(extension))
      )
    } catch {
      return null
    }
  }
  const newExtensions = []
  for (const extension of extensions || []) {
    if (previousCall === call && previous?.includes(extension)) continue
    newExtensions.push(extension)
    lookups.push(loadIncomingMember(extension))
  }
  if (!lookups.length) return
  const members = await Promise.all(lookups)
  // Chỉ bổ sung hồ sơ cho cùng một lời mời còn đổ chuông khi lượt tra máy lẻ đã hoàn tất.
  if (call !== callState.incomingCall || !isSessionContextCurrent(context)) return
  const current = readIncomingGroupExtensions()
  const missingUuids = []
  for (const [index, member] of members.entries()) {
    if (
      current?.includes(newExtensions[index]) &&
      isWazoUserUuid(member?.uuid) &&
      (!member.name || member.nameIsFallback || !member.email)
    )
      missingUuids.push(member.uuid)
  }
  if (missingUuids.length) {
    // Nếu danh bạ không bổ sung được ảnh thì avatar chữ vẫn dùng được.
    await contactService.hydrateContactsByUuid(missingUuids).catch(ignoreIncomingContactLookupError)
  }
}

/** Giữ nhãn máy lẻ khi chưa tra được hồ sơ, để thao tác nghe hoặc từ chối vẫn hoạt động. */
function ignoreIncomingContactLookupError() {}

watch([() => callState.incomingCall, readIncomingGroupExtensions], hydrateIncomingGroupContacts)

/** Kiểm tra route hiện tại có phải trang callback Single ID công khai hay không. */
function checkPublicAuthPage() {
  return route.path === '/callback'
}
/** Nhận biết trang callback Single ID để render độc lập, không tự kích hoạt SSO. */
const isPublicAuthPage = computed(checkPublicAuthPage)

/** Kiểm tra route hiện tại có phải trang tải ứng dụng Android công khai hay không. */
function checkPublicDownloadPage() {
  return route.path === '/download'
}
/** Nhận biết trang tải ứng dụng công khai để render độc lập, không đòi đăng nhập SSO. */
const isPublicDownloadPage = computed(checkPublicDownloadPage)

/** Kiểm tra route hiện tại có phải trang quản trị độc lập hay không. */
function checkAdminPage() {
  return route.path === '/admin'
}
/** Nhận biết trang quản trị độc lập để tách hoàn toàn khỏi giao diện và phiên WebRTC. */
const isAdminPage = computed(checkAdminPage)

/** Kiểm tra route hiện tại có nằm ngoài layout bảo vệ để render toàn màn hình độc lập. */
function checkStandalonePage() {
  return isPublicAuthPage.value || isPublicDownloadPage.value || isAdminPage.value
}
/** Phân biệt nhóm route công khai/quản trị độc lập với các màn hình nội bộ cần phiên Wazo. */
const isStandalonePage = computed(checkStandalonePage)

/** Chỉ kiểm tra quyền sau khi đã mở giao diện gọi cho một UUID xác định. */
function getAdminShortcutUser() {
  if (!isLoggedIn.value || loggingOut.value || isStandalonePage.value) return ''
  return userSessionState.userUuid
}

/** Ẩn lối tắt khi đổi phiên, chỉ hiện theo phản hồi khớp UUID của tab gọi đang hoạt động. */
async function refreshAdminShortcut(userUuid, _previousUuid, onCleanup) {
  showAdminShortcut.value = false
  if (!userUuid) return
  const request = new AbortController()
  const context = captureSessionContext()

  /** Hủy tra quyền khi rời giao diện gọi, đăng xuất hoặc đổi tài khoản trong lúc chờ. */
  function cancelShortcutRequest() {
    request.abort()
  }

  onCleanup(cancelShortcutRequest)
  try {
    const access = await fetchAdminShortcutAccess(
      AbortSignal.any([request.signal, AbortSignal.timeout(5000)]),
    )
    // Lượt tra cũ không được hiện nút cho một người khác sau khi chuyển tài khoản.
    if (
      request.signal.aborted ||
      !isSessionContextCurrent(context) ||
      getAdminShortcutUser() !== userUuid
    )
      return
    showAdminShortcut.value = access?.can_open_admin === true && access.wazo_user_uuid === userUuid
  } catch {
    // Quyền chưa xác nhận thì giữ lối tắt ẩn và tiếp tục sử dụng màn gọi.
  }
}

watch(getAdminShortcutUser, refreshAdminShortcut)

/** Lấy cuộc gọi của tab đang đăng nhập, bỏ qua các trang nằm ngoài phiên gọi. */
function getNotifiableIncomingCall() {
  return isLoggedIn.value && !loggingOut.value && !isStandalonePage.value
    ? callState.incomingCall
    : null
}

/** Dùng cùng mã SIP với luồng nhận cuộc gọi để nhận ra sự kiện lặp dù SDK đổi object phiên. */
function getNotificationSipId(session) {
  return callService.getSipSessionId(session)
}

const {
  status: callNotificationStatus,
  requesting: requestingCallNotifications,
  toggle: toggleCallNotifications,
} = useIncomingCallNotification(getNotifiableIncomingCall, getNotificationSipId)

/** Chỉ đo lượt Web sau khi mở được giao diện gọi, bỏ qua Admin và màn chọn site. */
function canRecordWebUsage() {
  return isLoggedIn.value && !isStandalonePage.value && !showSiteSelector.value
}

useWebUsage(canRecordWebUsage, authService)

/** Kiểm tra App đang ở trạng thái chưa đăng nhập trên route cần bảo vệ và chưa bị thu hồi. */
function isUnauthenticatedProtectedView() {
  return (
    !unmounted &&
    !isStandalonePage.value &&
    !isLoggedIn.value &&
    !showKickedModal.value &&
    !authService.isSessionRevoked
  )
}

/** Nạp danh mục site trước đăng nhập; chỉ mở SiteSelectorShell khi có từ 2 site trở lên hoặc vừa chủ động đăng xuất. */
async function prepareUnauthenticatedLogin({ forceSiteSelector = false } = {}) {
  if (!isUnauthenticatedProtectedView()) return
  if (unauthInitPromise) return unauthInitPromise

  /** Thực thi đọc /api/sites một lượt rồi quyết định hiển thị bảng chọn site hoặc chuyển hướng SSO ngay. */
  async function resolveUnauthenticatedFlow() {
    try {
      const catalog =
        typeof authService.loadAvailableSites === 'function'
          ? await authService.loadAvailableSites()
          : { items: [], default_site: '' }
      // Dừng xử lý nếu người dùng đã rời màn hình hoặc đã đăng nhập/bị thu hồi trong lúc chờ tải site.
      if (!isUnauthenticatedProtectedView()) return
      const items = Array.isArray(catalog?.items) ? catalog.items : []
      availableSites.value = items
      defaultSiteKey.value = String(catalog?.default_site || items[0]?.key || '')
      if (items.length > 1 || (forceSiteSelector && items.length >= 1)) {
        showSiteSelector.value = true
        return
      }
      showSiteSelector.value = false
      const singleSite = items[0]
      if (singleSite?.wazo_url) {
        authService.host = singleSite.wazo_url
      }
      if (singleSite?.key) {
        authService.beginSingleIdLogin(singleSite.key)
      } else {
        authService.beginSingleIdLogin()
      }
    } finally {
      unauthInitPromise = null
    }
  }

  unauthInitPromise = resolveUnauthenticatedFlow()
  return unauthInitPromise
}

/** Chủ động đăng xuất: thu hồi phiên backend/Wazo, xóa cache/site đã chọn và chuyển về màn hình chọn site. */
async function handleLogout() {
  if (loggingOut.value) return
  loggingOut.value = true
  try {
    await authService.logout({ clearSiteSelection: true })
    if (unmounted) return
    showSettings.value = false
    showKickedModal.value = false
    isLoggedIn.value = false
    if (route.path !== '/calls') {
      await router.replace('/calls').catch(ignoreNavigationError)
    }
    await prepareUnauthenticatedLogin({ forceSiteSelector: true })
  } finally {
    loggingOut.value = false
  }
}

/** Khởi tạo listener ứng dụng và khôi phục phiên Wazo hoặc mở bước chọn site / Single ID khi chưa đăng nhập. */
async function initializeAppSession() {
  window.addEventListener('app-login-success', handleLoginSuccess)
  window.addEventListener('smartcall-session-kicked', handleSessionKicked)
  window.addEventListener('smartcall-client-incident', handleClientIncident)
  window.addEventListener('beforeunload', handleBeforeUnload)

  try {
    if (isStandalonePage.value) return

    const hasStoredSession =
      localStorage.getItem('smartcall_logged_in') === 'true' && Boolean(authService.getToken())

    let restored = false
    if (hasStoredSession) {
      restored = await authService.restoreSession()
      if (unmounted) return
    }

    if (restored && !showKickedModal.value && !authService.isSessionRevoked) {
      isLoggedIn.value = true
      showSiteSelector.value = false
      void authService.ensureProfileEmail?.()
      if (route.path === '/') {
        await router.replace('/calls').catch(ignoreNavigationError)
      }
      return
    }

    localStorage.setItem('smartcall_logged_in', 'false')
    isLoggedIn.value = false
    await prepareUnauthenticatedLogin()
  } finally {
    initSettled = true
  }
}

/** Đọc path hiện tại của router để kích hoạt kiểm tra đăng nhập khi rời /admin hoặc /callback. */
function getCurrentRoutePath() {
  return route.path
}

/** Kích hoạt luồng chọn site / Single ID khi người dùng điều hướng từ route công khai sang route bảo vệ. */
function handleProtectedRouteNavigation() {
  if (unmounted || !initSettled) return
  if (!isUnauthenticatedProtectedView() || showSiteSelector.value) return
  void prepareUnauthenticatedLogin()
}

watch(getCurrentRoutePath, handleProtectedRouteNavigation)

/** Gỡ listener phiên và ngắt kết nối WebRTC khi App bị unmount. */
function cleanupAppSession() {
  unmounted = true
  window.removeEventListener('app-login-success', handleLoginSuccess)
  window.removeEventListener('smartcall-session-kicked', handleSessionKicked)
  window.removeEventListener('smartcall-client-incident', handleClientIncident)
  window.removeEventListener('beforeunload', handleBeforeUnload)
  callService.disconnect()
}

onMounted(initializeAppSession)
onUnmounted(cleanupAppSession)

/** Chuyển mã lỗi thiết bị từ UI và service sang lớp xác thực Web để báo về backend. */
function handleClientIncident(event) {
  void authService.reportClientIncident?.(event.detail?.code)
}

/** Cúp cuộc gọi còn hoạt động trước khi tab đóng/reload để hạn chế bỏ lại nhánh thoại. */
const handleBeforeUnload = () => {
  if (callService.hasActiveCall()) {
    callService.hangupCurrentCall()
  }
}

/** Đánh dấu đã đăng nhập để App hiển thị layout chính sau xác thực Single ID thành công. */
const handleLoginSuccess = () => {
  showKickedModal.value = false
  showSiteSelector.value = false
  isLoggedIn.value = true
  void authService.ensureProfileEmail?.()
}

/** Nhận cuộc gọi đến qua CallService rồi điều hướng sang màn hình CallsView đang đàm thoại. */
const onAcceptIncomingCall = async (callData) => {
  const ext = callData?.extension || callData?.number || ''
  if (!(await callService.acceptIncomingCall(callData))) return
  showToast(t('app.callAccepted', { name: callData?.name || ext }), 'success')

  // Chuyển sang màn hình CallsView đang đàm thoại
  router.push({
    path: '/calls',
    query: {
      number: ext,
      active: 'true',
    },
  })
}

/** Chuyển yêu cầu từ chối từ modal tới CallService để dọn đúng nhánh incoming. */
const onRejectIncomingCall = (callData) => {
  callService.rejectIncomingCall(callData)
  showToast(t('app.callRejected'), 'info')
}

/** Chuyển sự kiện hết thời gian chờ thành missed call và hiển thị thông báo tương ứng. */
const onMissedIncomingCall = (callData) => {
  const name = callData?.name || callState.incomingCall?.name || t('app.colleague')
  callService.missIncomingCall(callData)
  showToast(t('app.callMissed', { name }), 'warning')
}

/** Gửi phản hồi cuộc gọi tới cùng bộ hiển thị toast với các màn khác. */
function showToast(message, type = 'info') {
  window.dispatchEvent(new CustomEvent('app-toast', { detail: { message, type } }))
}
</script>

<style>
/* Reset & Base toàn app */
* {
  box-sizing: border-box;
  margin: 0;
  padding: 0;
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
}

body {
  background-color: #f4f7f9;
  color: #2c3e50;
  overflow: hidden;
}
</style>

<style scoped>
.app-container {
  display: flex;
  flex-direction: column;
  height: 100vh;
  width: 100vw;
  overflow: hidden;
}

.main-layout {
  display: flex;
  flex-direction: column;
  height: 100%;
  width: 100%;
  overflow: hidden;
}

.app-body {
  display: flex;
  flex: 1;
  height: calc(100vh - 56px);
  overflow: hidden;
}

.app-content {
  flex: 1;
  overflow-y: auto;
  background-color: #f4f7f9;
  padding: 24px;
}

@media (max-width: 768px) {
  .app-body {
    flex-direction: column-reverse;
    height: calc(100vh - 50px);
  }

  .app-content {
    padding: 12px 10px;
  }
}

.admin-fullscreen,
.auth-fullscreen {
  height: 100vh;
  width: 100vw;
  overflow-y: auto;
}

.sso-redirect-shell {
  height: 100vh;
  width: 100vw;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: #f8fafc;
}

.sso-redirect-card {
  position: relative;
  width: 100%;
  max-width: 400px;
  padding: 28px 24px;
  border-radius: 16px;
  border: 1px solid #e2e8f0;
  background: #ffffff;
  text-align: center;
  box-shadow: 0 12px 28px -8px rgba(15, 23, 42, 0.08);
}

.sso-redirect-logo {
  width: 48px;
  height: 48px;
  border-radius: 12px;
  object-fit: contain;
  margin-bottom: 12px;
}

.sso-redirect-title {
  font-size: 1.05rem;
  font-weight: 700;
  color: #0f172a;
  margin-bottom: 6px;
}

.sso-redirect-desc {
  font-size: 0.88rem;
  color: #64748b;
  line-height: 1.45;
}

/* Modal Single Device Login Kicked */
.kicked-modal-overlay {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background: rgba(15, 23, 42, 0.75);
  backdrop-filter: blur(6px);
  z-index: 99999;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
}

.kicked-modal-card {
  position: relative;
  background: white;
  width: 100%;
  max-width: 440px;
  border-radius: 16px;
  padding: 32px 28px;
  text-align: center;
  box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.35);
  display: flex;
  flex-direction: column;
  align-items: center;
}

.kicked-modal-icon {
  font-size: 3rem;
  margin-bottom: 12px;
}

.auth-corner-language {
  position: absolute;
  top: 12px;
  inset-inline-end: 12px;
}

.kicked-modal-title {
  font-size: 1.25rem;
  font-weight: 700;
  color: #0f172a;
  margin: 0 0 10px 0;
}

.kicked-modal-desc {
  font-size: 0.88rem;
  color: #475569;
  line-height: 1.5;
  margin: 0 0 24px 0;
}

.kicked-modal-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 10px;
  width: 100%;
}

.btn-relogin-back,
.btn-relogin-submit {
  flex: 1 1 140px;
  padding: 12px;
  border: 1px solid transparent;
  border-radius: 10px;
  font-size: 0.95rem;
  font-weight: 700;
  cursor: pointer;
}

.btn-relogin-back {
  border-color: #cbd5e1;
  background: #fff;
  color: #334155;
}

.btn-relogin-back:hover {
  background: #f1f5f9;
}

.btn-relogin-submit {
  background: linear-gradient(135deg, #1d4ed8 0%, #2563eb 100%);
  color: white;
  transition: all 0.2s;
  box-shadow: 0 4px 12px rgba(37, 99, 235, 0.3);
}

.btn-relogin-submit:hover {
  background: linear-gradient(135deg, #1e40af 0%, #1d4ed8 100%);
  transform: translateY(-1px);
}
</style>
