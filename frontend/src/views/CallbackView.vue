<template>
  <main class="callback-panel">
    <h1>Đăng nhập Single ID</h1>
    <p role="status">{{ status }}</p>
    <dl v-if="profile">
      <dt>Họ tên</dt>
      <dd>{{ profile.name }}</dd>
      <dt>Email</dt>
      <dd>{{ profile.email }}</dd>
      <dt>Mã nhân viên</dt>
      <dd>{{ profile.employee_id || 'Chưa được IdP cung cấp' }}</dd>
      <dt>Bộ phận</dt>
      <dd>{{ profile.department || 'Chưa được IdP cung cấp' }}</dd>
    </dl>
    <div v-if="approvalPending && errorMessage" class="approval-notice" role="status">
      <strong class="approval-notice-title">Tài khoản đang chờ phê duyệt</strong>
      <p class="approval-notice-text">{{ errorMessage }}</p>
    </div>
    <div v-else-if="certificateUntrusted && errorMessage" class="cert-notice" role="status">
      <strong class="cert-notice-title">Cần xác nhận chứng chỉ bảo mật tổng đài</strong>
      <p class="cert-notice-text">{{ errorMessage }}</p>
      <p v-if="popupBlocked && certificateUrl" class="cert-fallback-text">
        Trình duyệt đã chặn cửa sổ bật lên. Vui lòng mở
        <a
          :href="certificateUrl"
          target="_blank"
          rel="noopener noreferrer"
          class="cert-fallback-link"
          @click="startCertificateWatcher"
          >{{ certificateUrl }}</a
        >
        để xác nhận tin cậy rồi quay lại trang này để hệ thống tự động kết nối tiếp.
      </p>
    </div>
    <p v-else-if="errorMessage" role="alert">{{ errorMessage }}</p>
    <div
      v-if="
        (certificateUntrusted && certificateUrl) || (!profile && !approvalPending && errorMessage)
      "
      class="callback-actions"
    >
      <button
        v-if="certificateUntrusted && certificateUrl"
        type="button"
        class="btn-cert-verify"
        :disabled="working"
        @click="openCertificateTrustPopup"
      >
        Xác nhận chứng chỉ tổng đài
      </button>
      <button
        v-else-if="!profile && !approvalPending && errorMessage"
        type="button"
        :disabled="working"
        @click="restartLogin"
      >
        Đăng nhập lại Single ID
      </button>
    </div>
  </main>
</template>

<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { authService } from '@/services/index.js'

const router = useRouter()
const route = useRoute()
const profile = ref(null)
const status = ref('Đang kiểm tra phiên Single ID…')
const errorMessage = ref('')
const approvalPending = ref(false)
const certificateUntrusted = ref(false)
const popupBlocked = ref(false)
const certificateUrl = ref('')
const working = ref(false)

let active = true
let completed = false
let csrfToken = ''
let certWindow = null
let watcherRunId = 0
let wakeCurrentWait = null
let inFlightProbePromise = null

/** Lấy URL kiểm tra chứng chỉ động theo host tổng đài hiện tại. */
function resolveCertificateUrl() {
  return typeof authService.getWazoCertificateUrl === 'function'
    ? authService.getWazoCertificateUrl()
    : ''
}

/** Kiểm tra trình duyệt có đang trực tuyến để tránh gửi probe mạng vô ích khi rớt mạng. */
function isBrowserOnline() {
  return typeof navigator === 'undefined' || navigator.onLine !== false
}

/** Dừng vòng theo dõi chứng chỉ hiện tại và đánh thức ngay tác vụ ngủ nếu có. */
function stopCertificateWatcher() {
  watcherRunId += 1
  if (wakeCurrentWait) {
    const wake = wakeCurrentWait
    wakeCurrentWait = null
    wake('stopped')
  }
}

/** Gọi API probe TLS thông qua hàm chuẩn hoá, hỗ trợ tương thích mock cũ nếu chỉ có probeWazoCertificate. */
async function probeCertificateStatus() {
  if (typeof authService.probeWazoCertificateStatus === 'function') {
    const result = await authService.probeWazoCertificateStatus()
    return {
      trusted: Boolean(result?.trusted),
      timedOut: Boolean(result?.timedOut),
    }
  }
  if (typeof authService.probeWazoCertificate === 'function') {
    const trusted = Boolean(await authService.probeWazoCertificate())
    return { trusted, timedOut: false }
  }
  return { trusted: true, timedOut: false }
}

/** Đảm bảo không bao giờ chạy hai probe TLS mạng chồng chéo nhau tại cùng một thời điểm. */
async function runSingleProbe() {
  if (inFlightProbePromise) return inFlightProbePromise
  const promise = probeCertificateStatus().finally(() => {
    if (inFlightProbePromise === promise) {
      inFlightProbePromise = null
    }
  })
  inFlightProbePromise = promise
  return promise
}

/** Chờ khoảng thời gian có thể hủy hoặc ngắt ngay khi có tín hiệu mạng/tab hoạt động lại. */
function waitForWatcherSignal(runId, delayMs) {
  if (!active || watcherRunId !== runId) {
    return Promise.resolve('stopped')
  }
  return new Promise((resolve) => {
    let settled = false
    let timerId = null

    /** Giải phóng listener/timer của lần chờ hiện tại và trả về lý do đánh thức. */
    const finish = (reason) => {
      if (settled) return
      settled = true
      if (timerId !== null) {
        clearTimeout(timerId)
        timerId = null
      }
      if (wakeCurrentWait === finish) {
        wakeCurrentWait = null
      }
      window.removeEventListener('online', onOnline)
      window.removeEventListener('focus', onFocus)
      document.removeEventListener('visibilitychange', onVisibilityChange)
      resolve(reason)
    }

    /** Đánh thức vòng theo dõi ngay khi kết nối mạng trở lại. */
    const onOnline = () => finish('online')
    /** Đánh thức vòng theo dõi ngay khi cửa sổ chính nhận lại focus. */
    const onFocus = () => finish('focus')
    /** Đánh thức vòng theo dõi ngay khi tab quay lại trạng thái hiển thị. */
    const onVisibilityChange = () => {
      if (!document.hidden) finish('visible')
    }

    wakeCurrentWait = finish
    window.addEventListener('online', onOnline)
    window.addEventListener('focus', onFocus)
    document.addEventListener('visibilitychange', onVisibilityChange)

    if (typeof delayMs === 'number' && delayMs >= 0) {
      timerId = setTimeout(() => finish('timeout'), delayMs)
    }
  })
}

/** Kiểm tra kết nối TLS tới tổng đài trước khi gọi phiên Wazo để tránh lỗi giả lệch danh tính. */
async function checkCertificateBeforeConnect() {
  certificateUrl.value = resolveCertificateUrl()
  const { trusted } = await runSingleProbe()
  if (!active) return false
  if (trusted) {
    certificateUntrusted.value = false
    popupBlocked.value = false
    stopCertificateWatcher()
    return true
  }
  certificateUntrusted.value = true
  status.value = 'Trình duyệt cần xác nhận chứng chỉ máy chủ tổng đài trước khi kết nối.'
  errorMessage.value =
    'Bấm "Xác nhận chứng chỉ tổng đài", chọn Nâng cao (Advanced) → Tiếp tục truy cập, rồi đóng cửa sổ vừa mở.'
  return false
}

/** Đóng popup an toàn, dọn watcher và tự động tiếp tục nối phiên Wazo ngay khi TLS thông suốt. */
async function handleCertificateTrusted() {
  if (certWindow && !certWindow.closed) {
    try {
      certWindow.close()
    } catch {
      /* Trình duyệt có thể không cho đóng cửa sổ nếu đã mở độc lập. */
    }
  }
  certWindow = null
  try {
    window.focus?.()
  } catch {
    /* Bỏ qua nếu môi trường hiện tại không hỗ trợ focus cửa sổ. */
  }
  popupBlocked.value = false
  certificateUntrusted.value = false
  stopCertificateWatcher()
  await connectWazo()
}

/** Vòng tuần tự thích ứng kiểm tra TLS, tự dãn nhịp khi timeout và tạm dừng khi ngoại tuyến. */
async function runCertificateWatcherLoop(runId) {
  let timeoutBackoffMs = 1000
  if (isBrowserOnline() && !(certWindow && certWindow.closed)) {
    await waitForWatcherSignal(runId, 350)
  }

  while (active && watcherRunId === runId && certificateUntrusted.value) {
    if (certWindow && certWindow.closed) {
      certWindow = null
      if (!isBrowserOnline() || working.value) {
        stopCertificateWatcher()
        return
      }
      if (inFlightProbePromise) {
        await inFlightProbePromise.catch(() => {})
        if (!active || watcherRunId !== runId || !certificateUntrusted.value) return
      }
      const { trusted } = await runSingleProbe()
      if (!active || watcherRunId !== runId || !certificateUntrusted.value) return
      if (trusted) {
        await handleCertificateTrusted()
      } else {
        stopCertificateWatcher()
      }
      return
    }

    if (!isBrowserOnline()) {
      await waitForWatcherSignal(runId, certWindow ? 500 : null)
      continue
    }

    if (working.value) {
      await waitForWatcherSignal(runId, 350)
      continue
    }

    if (inFlightProbePromise) {
      await inFlightProbePromise.catch(() => {})
      if (!active || watcherRunId !== runId || !certificateUntrusted.value) return
    }

    const { trusted, timedOut } = await runSingleProbe()
    if (!active || watcherRunId !== runId || !certificateUntrusted.value) return

    if (trusted) {
      await handleCertificateTrusted()
      return
    }

    let delayMs = 350
    if (timedOut) {
      delayMs = timeoutBackoffMs
      timeoutBackoffMs = 2000
    } else {
      timeoutBackoffMs = 1000
    }
    await waitForWatcherSignal(runId, delayMs)
  }
}

/** Khởi động vòng theo dõi chứng chỉ mới và hủy mọi vòng chạy cũ nếu còn tồn tại. */
function startCertificateWatcher() {
  stopCertificateWatcher()
  const runId = watcherRunId
  void runCertificateWatcherLoop(runId)
}

/** Mở popup tới endpoint tổng đài trực tiếp từ thao tác bấm nút (không dùng noopener để tự đóng được). */
function openCertificateTrustPopup() {
  const targetUrl = certificateUrl.value || resolveCertificateUrl()
  if (!targetUrl) return
  certificateUrl.value = targetUrl
  certWindow = window.open(targetUrl, 'SmartCallCertificate', 'popup=yes,width=600,height=500')
  if (!certWindow) {
    popupBlocked.value = true
    return
  }
  popupBlocked.value = false
  startCertificateWatcher()
}

/** Lấy phiên Wazo qua backend rồi công bố đăng nhập khi SDK đã chấp nhận đúng user. */
async function connectWazo() {
  if (working.value || !active) return
  working.value = true
  approvalPending.value = false
  certificateUntrusted.value = false
  errorMessage.value = ''
  status.value = 'Đã xác thực Single ID. Đang tìm hoặc cấp tài khoản Wazo…'
  try {
    await authService.completeSingleIdLogin(csrfToken)
    if (!active) return
    completed = true
    stopCertificateWatcher()
    localStorage.setItem('smartcall_logged_in', 'true')
    window.dispatchEvent(new CustomEvent('app-login-success'))
    await router.replace('/calls')
  } catch (error) {
    if (!active) return
    if (error?.code === 'WAZO_APPROVAL_REQUIRED') {
      approvalPending.value = true
      status.value = 'Tài khoản Single ID đã xác thực nhưng đang chờ quản trị viên phê duyệt.'
      errorMessage.value = error.message
      return
    }
    if (error?.code === 'WAZO_CERTIFICATE_UNTRUSTED') {
      certificateUrl.value = resolveCertificateUrl()
      certificateUntrusted.value = true
      status.value = 'Trình duyệt chưa tin cậy chứng chỉ bảo mật máy chủ tổng đài.'
      errorMessage.value =
        'Bấm "Xác nhận chứng chỉ tổng đài", chọn Nâng cao (Advanced) → Tiếp tục truy cập, rồi đóng cửa sổ vừa mở.'
      return
    }
    status.value = 'Đã nhận hồ sơ Single ID; chưa hoàn tất kết nối Wazo.'
    errorMessage.value = error.message
  } finally {
    working.value = false
  }
}

/** Bắt đầu giao dịch OIDC mới; không tái sử dụng code/state của lần trước. */
function restartLogin() {
  authService.beginSingleIdLogin()
}

// Callback là route công khai nhưng profile chỉ được API cookie backend xác minh trả về.
onMounted(async () => {
  if (route.query.error) {
    status.value = 'Single ID chưa hoàn tất đăng nhập.'
    errorMessage.value = 'Yêu cầu đã bị từ chối hoặc hủy ở IdP. Vui lòng đăng nhập lại.'
    return
  }
  try {
    const data = await authService.getSingleIdProfile()
    if (!active) return
    profile.value = data.profile
    csrfToken = data.csrf_token
    if (await checkCertificateBeforeConnect()) {
      await connectWazo()
    }
  } catch (error) {
    if (active) {
      status.value = 'Không lấy được hồ sơ Single ID.'
      errorMessage.value = error.message
    }
  }
})

/** Dọn theo dõi unmount; chỉ hủy phiên dở dang khi đang xử lý và không ở trạng thái chờ phê duyệt hoặc chờ chứng chỉ. */
function cleanupCallbackView() {
  active = false
  stopCertificateWatcher()
  if (working.value && !completed && !approvalPending.value && !certificateUntrusted.value) {
    authService.cancelSingleIdLogin()
  }
}

// Không điều hướng hoặc ghi UI sau khi người dùng đã rời callback.
onUnmounted(cleanupCallbackView)
</script>

<style scoped>
.callback-panel {
  width: min(640px, 100% - 40px);
  margin: 48px auto;
  padding: 28px;
  border: 1px solid #cbd5e1;
  border-radius: 16px;
  background: white;
  color: #0f172a;
}
h1 {
  margin-bottom: 20px;
}
p {
  margin: 14px 0;
  line-height: 1.6;
}
dl {
  display: grid;
  grid-template-columns: 120px 1fr;
  gap: 14px;
  margin: 24px 0;
}
dt {
  font-weight: 600;
}
dd {
  margin: 0;
  overflow-wrap: anywhere;
}
[role='alert'] {
  color: #b91c1c;
}
.approval-notice {
  margin: 18px 0;
  padding: 16px 18px;
  border: 1px solid #f59e0b;
  border-radius: 12px;
  background: #fffbeb;
  color: #92400e;
}
.approval-notice-title {
  display: block;
  margin-bottom: 6px;
  font-size: 0.98rem;
  color: #78350f;
}
.approval-notice-text {
  margin: 0;
  line-height: 1.55;
}
.cert-notice {
  margin: 18px 0;
  padding: 16px 18px;
  border: 1px solid #0284c7;
  border-radius: 12px;
  background: #f0f9ff;
  color: #0c4a6e;
}
.cert-notice-title {
  display: block;
  margin-bottom: 6px;
  font-size: 0.98rem;
  color: #075985;
}
.cert-notice-text {
  margin: 0;
  line-height: 1.55;
}
.cert-fallback-text {
  margin: 10px 0 0;
  font-size: 0.92rem;
  line-height: 1.5;
}
.cert-fallback-link {
  color: #0369a1;
  font-weight: 600;
  word-break: break-all;
}
.btn-cert-verify {
  background: #0284c7;
  border-color: #0369a1;
  color: #ffffff;
  font-weight: 600;
}
.callback-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}
button {
  padding: 10px 14px;
  border-radius: 8px;
  border: 1px solid #94a3b8;
  cursor: pointer;
  background: #eff6ff;
}
button:disabled {
  opacity: 0.5;
  cursor: wait;
}
</style>
