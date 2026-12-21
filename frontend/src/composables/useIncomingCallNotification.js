import { onMounted, onUnmounted, ref, watch } from 'vue'
import { t } from '@/i18n/index.js'
import { INCOMING_RING_TIMEOUT_MS, normalizeExtension } from '@/utils/callPolicy.js'
import { resolveCallParticipantName } from '@/utils/contactMapper.js'

const PREFERENCE_KEY = 'smartcall_incoming_call_notifications'
const WORKER_ACTIVATION_TIMEOUT_MS = 5000

/** Đọc lựa chọn trước đó. Mặc định chỉ hiện thông báo khi người dùng đã bật tính năng. */
function readPreference() {
  try {
    return localStorage.getItem(PREFERENCE_KEY) === 'true'
  } catch {
    return false
  }
}

/** Chờ worker thực sự sẵn sàng để tab mở lần đầu cũng có thể hiện thông báo. */
function waitForWorker(registration) {
  if (registration.active) return Promise.resolve(registration.active)
  const worker = registration.installing || registration.waiting
  if (!worker) return Promise.reject(new Error('Notification worker unavailable'))

  return new Promise(function waitForActivation(resolve, reject) {
    /** Gỡ listener sau khi cài đặt xong hoặc hết hạn chờ. */
    function finish() {
      clearTimeout(timeout)
      worker.removeEventListener('statechange', checkState)
    }

    /** Trả worker đã kích hoạt, hoặc báo lỗi để lần bật tiếp theo có thể thử lại. */
    function checkState() {
      if (worker.state === 'activated') {
        finish()
        resolve(registration.active || worker)
      } else if (worker.state === 'redundant') fail()
    }

    /** Giải phóng lượt chờ nếu trình duyệt không cài hoặc kích hoạt worker. */
    function fail() {
      finish()
      reject(new Error('Notification worker activation failed'))
    }

    const timeout = setTimeout(fail, WORKER_ACTIVATION_TIMEOUT_MS)
    worker.addEventListener('statechange', checkState)
    checkState()
  })
}

/** Theo dõi cuộc gọi trong tab đã đăng nhập, gửi tối đa một banner cho mỗi lần đổ chuông. */
export function useIncomingCallNotification(getIncomingCall) {
  const preference = ref(readPreference())
  const status = ref('unsupported')
  const requesting = ref(false)
  let workerRequest = null
  let workerUnavailable = false
  let mounted = false
  let pageHidden = false
  let ring = null

  /** Kiểm tra quyền và API trên origin hiện tại trước khi chạm tới Service Worker. */
  function syncStatus() {
    if (!globalThis.isSecureContext || !navigator.serviceWorker?.register || !window.Notification) {
      status.value = 'unsupported'
    } else if (Notification.permission === 'denied') {
      status.value = 'blocked'
    } else if (workerUnavailable) {
      status.value = 'unavailable'
    } else {
      status.value = preference.value && Notification.permission === 'granted' ? 'on' : 'off'
    }
  }

  /** Đăng ký một lần theo base path của Web và chỉ dùng worker để gửi banner. */
  function getWorker() {
    if (!workerRequest) {
      const script = `${import.meta.env.BASE_URL}incoming-call-worker.js`
      workerRequest = navigator.serviceWorker.register(script).then(waitForWorker)
    }
    return workerRequest
  }

  /** Đóng banner đã gửi cho cuộc gọi đang theo dõi mà không thay đổi trạng thái SIP. */
  function closeBanner() {
    if (!ring?.worker) return
    const worker = ring.worker
    ring.worker = null
    try {
      worker.postMessage({ type: 'incoming-call:close', id: ring.id })
    } catch {
      // Worker có thể vừa được trình duyệt thay thế. Banner cũ vẫn có thời hạn riêng.
    }
  }

  /** Giữ đồng nhất theo SIP session khi tên người gọi hoặc danh sách nhóm vừa được bổ sung. */
  function getIdentity(incoming) {
    return incoming?.rawSession || incoming?.session || incoming
  }

  /** Đọc trạng thái tab và kiểm tra cùng cuộc gọi sau khi chờ worker để tránh banner cũ. */
  async function syncBanner() {
    if (!mounted || pageHidden) return
    syncStatus()
    const incoming = getIncomingCall()
    const identity = getIdentity(incoming)
    if (ring?.identity !== identity) {
      closeBanner()
      ring = incoming && { identity, expiresAt: Date.now() + INCOMING_RING_TIMEOUT_MS }
    }
    if (
      !ring ||
      status.value !== 'on' ||
      (document.visibilityState === 'visible' && document.hasFocus())
    ) {
      closeBanner()
      return
    }
    if (ring.id || ring.expiresAt <= Date.now()) return

    const pendingRing = ring
    try {
      const worker = await getWorker()
      const current = getIncomingCall()
      const foreground = document.visibilityState === 'visible' && document.hasFocus()
      // Một cuộc gọi có thể bị hủy hoặc tab đã đổi phiên trong lúc worker đang cài.
      if (
        !mounted ||
        pageHidden ||
        ring !== pendingRing ||
        getIdentity(current) !== ring.identity ||
        ring.id ||
        ring.expiresAt <= Date.now() ||
        foreground ||
        !preference.value ||
        Notification.permission !== 'granted'
      )
        return

      const extension = normalizeExtension(current.extension || current.number)
      const fallback = /^[0-9*#+]{1,20}$/.test(extension)
        ? t('callUi.extension', { extension })
        : ''
      const name = resolveCallParticipantName(null, current.name).slice(0, 100) || fallback
      const id = crypto.randomUUID()
      worker.postMessage({
        type: 'incoming-call:show',
        id,
        expiresAt: ring.expiresAt,
        title: t('incomingUi.notificationTitle'),
        body: name
          ? t('incomingUi.notificationCaller', { name })
          : t('incomingUi.notificationBody'),
      })
      ring.id = id
      ring.worker = worker
    } catch {
      // Lỗi banner không đổi phiên gọi. Cho phép bật lại trong Cài đặt.
      markWorkerUnavailable()
    }
  }

  /** Xóa yêu cầu cài lỗi để người dùng có thể thử bật lại. */
  function markWorkerUnavailable() {
    workerRequest = null
    workerUnavailable = true
    syncStatus()
  }

  /** Chỉ xin quyền khi người dùng bấm nút Cài đặt; bật/tắt có hiệu lực ngay. */
  async function toggle() {
    if (
      !mounted ||
      requesting.value ||
      status.value === 'unsupported' ||
      status.value === 'blocked'
    )
      return
    requesting.value = true
    try {
      const enabled = status.value !== 'on'
      if (
        enabled &&
        Notification.permission !== 'granted' &&
        (await Notification.requestPermission()) !== 'granted'
      )
        return
      if (!mounted) return
      if (enabled) {
        workerUnavailable = false
        await getWorker()
      }
      if (!mounted) return
      preference.value = enabled
      try {
        localStorage.setItem(PREFERENCE_KEY, String(enabled))
      } catch {
        // Lựa chọn vẫn có hiệu lực trong tab nếu trình duyệt chặn lưu cục bộ.
      }
    } catch {
      markWorkerUnavailable()
    } finally {
      if (mounted) {
        requesting.value = false
        void syncBanner()
      }
    }
  }

  /** Đóng banner khi tab bị đưa khỏi trang hoặc vào bộ nhớ Back/Forward. */
  function hidePage() {
    pageHidden = true
    closeBanner()
  }

  /** Cập nhật lại khi tab được phục hồi từ bộ nhớ Back/Forward. */
  function resumePage() {
    pageHidden = false
    void syncBanner()
  }

  /** Gắn theo dõi focus để hỗ trợ cả chuyển tab và thu nhỏ cửa sổ Windows. */
  function start() {
    mounted = true
    syncStatus()
    if (status.value === 'on') void getWorker().catch(markWorkerUnavailable)
    document.addEventListener('visibilitychange', syncBanner)
    window.addEventListener('focus', syncBanner)
    window.addEventListener('blur', syncBanner)
    window.addEventListener('pagehide', hidePage)
    window.addEventListener('pageshow', resumePage)
    void syncBanner()
  }

  /** Gỡ listener và đóng thông báo của tab trước khi hủy App. */
  function stop() {
    mounted = false
    hidePage()
    document.removeEventListener('visibilitychange', syncBanner)
    window.removeEventListener('focus', syncBanner)
    window.removeEventListener('blur', syncBanner)
    window.removeEventListener('pagehide', hidePage)
    window.removeEventListener('pageshow', resumePage)
  }

  watch(getIncomingCall, syncBanner)
  onMounted(start)
  onUnmounted(stop)
  return { status, requesting, toggle }
}
