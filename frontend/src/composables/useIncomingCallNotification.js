import { onMounted, onUnmounted, ref, watch } from 'vue'
import { t } from '@/i18n/index.js'
import { logger } from '@/services/common/loggerService.js'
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
export function useIncomingCallNotification(getIncomingCall, getSipId) {
  const preference = ref(readPreference())
  const status = ref('unsupported')
  const requesting = ref(false)
  let workerRequest = null
  let readyWorker = null
  let notificationUnavailable = false
  let mounted = false
  let pageHidden = false
  let ring = null
  let lastAnnouncement = null

  /** Kiểm tra quyền và API thông báo, kể cả khi trình duyệt không hỗ trợ worker. */
  function syncStatus() {
    if (!globalThis.isSecureContext || typeof window.Notification !== 'function') {
      status.value = 'unsupported'
    } else if (Notification.permission === 'denied') {
      status.value = 'blocked'
    } else if (notificationUnavailable) {
      status.value = 'unavailable'
    } else {
      status.value = preference.value && Notification.permission === 'granted' ? 'on' : 'off'
    }
  }

  /** Thử kích hoạt worker và cho tab tự hiện banner nếu trình duyệt từ chối đăng ký. */
  async function registerWorker() {
    try {
      if (!navigator.serviceWorker?.register) return null
      const script = `${import.meta.env.BASE_URL}incoming-call-worker.js`
      return await waitForWorker(await navigator.serviceWorker.register(script))
    } catch (error) {
      logger.warn('SYSTEM', 'Không chạy được worker, dùng thông báo trực tiếp từ tab', error)
      return null
    }
  }

  /** Chuẩn bị worker từ lúc mở tab hoặc bật thông báo, không bắt cuộc gọi chờ đăng ký. */
  function prepareWorker() {
    if (workerRequest) return
    const request = registerWorker()
    workerRequest = request

    /** Chỉ dùng kết quả còn thuộc lượt đăng ký hiện tại khi tab vẫn đang mở. */
    function rememberWorker(worker) {
      if (mounted && workerRequest === request) readyWorker = worker
    }

    void request.then(rememberWorker)
  }

  /** Đóng banner đã gửi cho cuộc gọi đang theo dõi mà không thay đổi trạng thái SIP. */
  function closeBanner() {
    if (ring?.banner) {
      ring.banner.onclick = null
      ring.banner.onerror = null
      ring.banner.onshow = null
      ring.banner.close()
      ring.banner = null
    }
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
    const session = incoming?.rawSession || incoming?.session
    return session ? getSipId?.(session) || session : incoming
  }

  /** Hiện banner từ tab hiện tại để trình duyệt có thể focus lại tab khi người dùng bấm. */
  function showTabBanner(callRing, id, title, body) {
    const banner = new window.Notification(title, {
      body,
      tag: `smartcall-incoming-tab:${id}`,
      silent: true,
    })
    callRing.banner = banner

    /** Ghi số mili giây từ lúc gửi đến khi trình duyệt báo banner trực tiếp đã hiện. */
    banner.onshow = function reportTabBannerShown() {
      logger.info('SYSTEM', 'Trình duyệt báo đã hiện banner cuộc gọi', {
        mode: 'tab',
        elapsedMs: Math.round(performance.now() - callRing.sentAt),
      })
    }

    /** Giữ cú bấm trong tab hiện có và bỏ qua sự kiện đến sau khi cuộc gọi đã kết thúc. */
    banner.onclick = function focusIncomingTab(event) {
      // Chỉ yêu cầu focus cửa sổ của tab này, tránh để cú bấm kích hoạt thêm hành động mặc định.
      event.preventDefault()
      if (
        mounted &&
        !pageHidden &&
        ring === callRing &&
        callRing.banner === banner &&
        !callRing.clicked &&
        getIdentity(getIncomingCall()) === callRing.identity &&
        preference.value &&
        callRing.expiresAt > Date.now()
      ) {
        callRing.clickedAt = performance.now()
        callRing.clicked = true
        logger.info('SYSTEM', 'Đã bấm banner, yêu cầu mở tab cuộc gọi', { mode: 'tab' })
        window.focus()
      }
      banner.close()
    }

    /** Báo lỗi nếu trình duyệt đã nhận yêu cầu nhưng không hiện được banner. */
    banner.onerror = function reportTabBannerError() {
      if (ring !== callRing || callRing.banner !== banner) return
      closeBanner()
      callRing.id = null
      if (lastAnnouncement === callRing) lastAnnouncement = null
      markNotificationUnavailable(new Error('Trình duyệt từ chối hiện banner từ tab'))
    }
  }

  /** Hiện banner ngay bằng worker đã sẵn sàng hoặc dùng tab khi worker còn đang khởi động. */
  function syncBanner() {
    if (!mounted || pageHidden) return
    syncStatus()
    const incoming = getIncomingCall()
    const identity = getIdentity(incoming)
    const foreground = document.visibilityState === 'visible' && document.hasFocus()
    if (ring?.identity !== identity) {
      closeBanner()
      ring = incoming && { identity, expiresAt: Date.now() + INCOMING_RING_TIMEOUT_MS }
    }
    if (foreground && ring?.clickedAt != null) {
      logger.info('SYSTEM', 'Tab SmartCall đã lấy lại tiêu điểm', {
        mode: 'tab',
        elapsedMs: Math.round(performance.now() - ring.clickedAt),
      })
      ring.clickedAt = null
    }
    if (!ring || status.value !== 'on' || foreground) {
      closeBanner()
      return
    }
    const now = Date.now()
    // Cùng nhánh SIP có thể được SDK báo lại sau lúc state đã dọn; không dựng banner thứ hai.
    if (
      ring.id ||
      ring.expiresAt <= now ||
      (lastAnnouncement?.identity === identity && lastAnnouncement.expiresAt > now)
    )
      return

    try {
      const extension = normalizeExtension(incoming.extension || incoming.number)
      const fallback = /^[0-9*#+]{1,20}$/.test(extension)
        ? t('callUi.extension', { extension })
        : ''
      const name = resolveCallParticipantName(null, incoming.name).slice(0, 100) || fallback
      const id = crypto.randomUUID()
      const title = t('incomingUi.notificationTitle')
      const body = name
        ? t('incomingUi.notificationCaller', { name })
        : t('incomingUi.notificationBody')
      ring.sentAt = performance.now()
      // Worker đã bị thay thế không còn nhận lời nhắn; thử hiện từ tab để cuộc gọi vẫn có banner.
      if (readyWorker && readyWorker.state !== 'redundant') {
        try {
          readyWorker.postMessage({
            type: 'incoming-call:show',
            id,
            expiresAt: ring.expiresAt,
            title,
            body,
          })
          ring.worker = readyWorker
        } catch (error) {
          readyWorker = null
          workerRequest = null
          logger.warn('SYSTEM', 'Mất worker, dùng thông báo trực tiếp từ tab', error)
          prepareWorker()
        }
      }
      if (!ring.worker) showTabBanner(ring, id, title, body)
      ring.id = id
      lastAnnouncement = ring
      logger.info('SYSTEM', 'Đã gửi banner cuộc gọi tới trình duyệt', {
        mode: ring.worker ? 'worker' : 'tab',
      })
    } catch (error) {
      // Lỗi banner không đổi phiên gọi. Cho phép bật lại trong Cài đặt.
      markNotificationUnavailable(error)
    }
  }

  /** Nhận thời gian xử lý từ worker hiện tại, bỏ qua phản hồi đã thuộc cuộc gọi cũ. */
  function handleWorkerTiming(event) {
    const { data, source } = event
    if (
      source !== readyWorker ||
      data?.type !== 'incoming-call:timing' ||
      !ring?.id ||
      ring.id !== data.id ||
      !Number.isFinite(data.elapsedMs)
    )
      return
    const details = { mode: 'worker', elapsedMs: data.elapsedMs }
    if (data.stage === 'show')
      logger.info('SYSTEM', 'Worker đã gửi banner cho trình duyệt', details)
    if (data.stage === 'focus')
      logger.info('SYSTEM', 'Worker đã đưa tab SmartCall lên trước', details)
  }

  /** Ghi lỗi phát banner để người dùng có thể thử bật lại từ Cài đặt. */
  function markNotificationUnavailable(error) {
    workerRequest = null
    readyWorker = null
    if (!mounted || notificationUnavailable) return
    notificationUnavailable = true
    logger.warn('SYSTEM', 'Không hiện được thông báo cuộc gọi', error)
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
      if (enabled && Notification.permission !== 'granted') {
        try {
          if ((await Notification.requestPermission()) !== 'granted') return
        } catch (error) {
          logger.warn('SYSTEM', 'Trình duyệt không mở được hộp thoại cấp quyền thông báo', error)
          return
        }
      }
      if (!mounted) return
      notificationUnavailable = false
      preference.value = enabled
      if (enabled) prepareWorker()
      try {
        localStorage.setItem(PREFERENCE_KEY, String(enabled))
      } catch {
        // Lựa chọn vẫn có hiệu lực trong tab nếu trình duyệt chặn lưu cục bộ.
      }
    } finally {
      if (mounted) {
        requesting.value = false
        syncBanner()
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
    syncBanner()
  }

  /** Gắn theo dõi focus để hỗ trợ cả chuyển tab và thu nhỏ cửa sổ Windows. */
  function start() {
    mounted = true
    syncStatus()
    if (status.value === 'on') prepareWorker()
    navigator.serviceWorker?.addEventListener?.('message', handleWorkerTiming)
    document.addEventListener('visibilitychange', syncBanner)
    window.addEventListener('focus', syncBanner)
    window.addEventListener('blur', syncBanner)
    window.addEventListener('pagehide', hidePage)
    window.addEventListener('pageshow', resumePage)
    syncBanner()
  }

  /** Gỡ listener và đóng thông báo của tab trước khi hủy App. */
  function stop() {
    mounted = false
    hidePage()
    navigator.serviceWorker?.removeEventListener?.('message', handleWorkerTiming)
    document.removeEventListener('visibilitychange', syncBanner)
    window.removeEventListener('focus', syncBanner)
    window.removeEventListener('blur', syncBanner)
    window.removeEventListener('pagehide', hidePage)
    window.removeEventListener('pageshow', resumePage)
  }

  // Sự kiện SIP đã cập nhật state; gửi banner trước khi render modal hoặc tra hồ sơ bất đồng bộ.
  watch(getIncomingCall, syncBanner, { flush: 'sync' })
  onMounted(start)
  onUnmounted(stop)
  return { status, requesting, toggle }
}
