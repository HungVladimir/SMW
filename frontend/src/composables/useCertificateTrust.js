import { ref, onScopeDispose } from 'vue'
import { authService } from '@/services/index.js'

/** Giá trị mặc định cho biết luồng gọi không ở trạng thái bận chặn watcher TLS. */
function isNeverBusy() {
  return false
}

/** Bỏ qua lỗi từ lượt probe đang chạy dở khi watcher chuẩn bị kiểm tra lại chứng chỉ. */
function ignoreInFlightProbeError() {}

/** Chuẩn hóa kết quả trả về từ probeWazoCertificateStatus. */
function normalizeProbeStatusResult(result) {
  return {
    trusted: Boolean(result?.trusted),
    timedOut: Boolean(result?.timedOut),
  }
}

/** Chuẩn hóa kết quả boolean từ API probeWazoCertificate cũ sang cấu trúc trạng thái đầy đủ. */
function normalizeLegacyProbeBoolean(trusted) {
  return { trusted: Boolean(trusted), timedOut: false }
}

/**
 * Quản lý quy trình kiểm tra chứng chỉ TLS, mở popup xác nhận và theo dõi tự động kết nối lại
 * dùng chung cho cả màn hình chọn site trước đăng nhập lẫn callback Single ID.
 */
export function useCertificateTrust({
  auth = authService,
  isBusy = isNeverBusy,
  onTrusted = null,
} = {}) {
  const certificateUntrusted = ref(false)
  const popupBlocked = ref(false)
  const certificateUrl = ref('')

  let active = true
  let certWindow = null
  let watcherRunId = 0
  let wakeCurrentWait = null
  let inFlightProbePromise = null

  /** Lấy URL kiểm tra chứng chỉ động theo host tổng đài hiện tại. */
  function resolveCertificateUrl() {
    return typeof auth?.getWazoCertificateUrl === 'function' ? auth.getWazoCertificateUrl() : ''
  }

  /** Kiểm tra trình duyệt có đang trực tuyến để tránh gửi probe mạng vô ích khi rớt mạng. */
  function isBrowserOnline() {
    return typeof navigator === 'undefined' || navigator.onLine !== false
  }

  /** Đóng cửa sổ popup xác nhận chứng chỉ an toàn nếu trình duyệt cho phép. */
  function closeCertWindowSafely() {
    if (certWindow && !certWindow.closed) {
      try {
        certWindow.close()
      } catch {
        /* Trình duyệt có thể không cho đóng cửa sổ nếu đã mở độc lập. */
      }
    }
    certWindow = null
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

  /** Gọi API probe TLS thông qua hàm chuẩn hóa, hỗ trợ tương thích mock cũ nếu chỉ có probeWazoCertificate. */
  function probeCertificateStatus() {
    if (typeof auth?.probeWazoCertificateStatus === 'function') {
      return Promise.resolve(auth.probeWazoCertificateStatus()).then(normalizeProbeStatusResult)
    }
    if (typeof auth?.probeWazoCertificate === 'function') {
      return Promise.resolve(auth.probeWazoCertificate()).then(normalizeLegacyProbeBoolean)
    }
    return Promise.resolve({ trusted: true, timedOut: false })
  }

  /** Đảm bảo không bao giờ chạy hai probe TLS mạng chồng chéo nhau tại cùng một thời điểm. */
  function runSingleProbe() {
    if (inFlightProbePromise) return inFlightProbePromise
    const promise = probeCertificateStatus()
    /** Xóa tham chiếu probe đang chạy sau khi kết thúc để lượt kiểm tra tiếp theo được thực thi. */
    function clearInFlightProbe() {
      if (inFlightProbePromise === promise) {
        inFlightProbePromise = null
      }
    }
    promise.then(clearInFlightProbe, clearInFlightProbe)
    inFlightProbePromise = promise
    return promise
  }

  /** Chờ khoảng thời gian có thể hủy hoặc ngắt ngay khi có tín hiệu mạng hoặc tab hoạt động lại. */
  function waitForWatcherSignal(runId, delayMs) {
    // Dừng chờ ngay nếu composable đã unmount hoặc một vòng watcher mới đã thay thế.
    if (!active || watcherRunId !== runId) {
      return Promise.resolve('stopped')
    }
    /** Thiết lập promise lắng nghe sự kiện trình duyệt và timeout thích ứng cho một nhịp chờ. */
    function createSignalWaitPromise(resolve) {
      let settled = false
      let timerId = null

      /** Giải phóng listener/timer của lần chờ hiện tại và trả về lý do đánh thức. */
      function finish(reason) {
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
      function onOnline() {
        finish('online')
      }

      /** Đánh thức vòng theo dõi ngay khi cửa sổ chính nhận lại focus. */
      function onFocus() {
        finish('focus')
      }

      /** Đánh thức vòng theo dõi ngay khi tab quay lại trạng thái hiển thị. */
      function onVisibilityChange() {
        if (!document.hidden) finish('visible')
      }

      /** Đánh thức vòng theo dõi khi hết khoảng thời gian chờ của nhịp hiện tại. */
      function onTimerElapsed() {
        finish('timeout')
      }

      wakeCurrentWait = finish
      window.addEventListener('online', onOnline)
      window.addEventListener('focus', onFocus)
      document.addEventListener('visibilitychange', onVisibilityChange)

      if (typeof delayMs === 'number' && delayMs >= 0) {
        timerId = setTimeout(onTimerElapsed, delayMs)
      }
    }
    return new Promise(createSignalWaitPromise)
  }

  /** Đóng popup an toàn, dọn watcher và báo cho caller tiếp tục luồng ngay khi TLS thông suốt. */
  async function handleCertificateTrusted() {
    closeCertWindowSafely()
    try {
      window.focus?.()
    } catch {
      /* Bỏ qua nếu môi trường hiện tại không hỗ trợ focus cửa sổ. */
    }
    popupBlocked.value = false
    certificateUntrusted.value = false
    stopCertificateWatcher()
    if (typeof onTrusted === 'function') {
      await onTrusted()
    }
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
        // Không gửi probe hoặc nối tiếp khi mất mạng hoặc caller đang thực hiện thao tác nối phiên.
        if (!isBrowserOnline() || isBusy()) {
          stopCertificateWatcher()
          return
        }
        if (inFlightProbePromise) {
          await inFlightProbePromise.catch(ignoreInFlightProbeError)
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

      if (isBusy()) {
        await waitForWatcherSignal(runId, 350)
        continue
      }

      if (inFlightProbePromise) {
        await inFlightProbePromise.catch(ignoreInFlightProbeError)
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

  /** Đánh dấu chứng chỉ chưa tin cậy kèm URL tổng đài hiện tại để UI hiển thị hướng dẫn xác nhận. */
  function markCertificateUntrusted(url = resolveCertificateUrl()) {
    certificateUrl.value = url
    certificateUntrusted.value = true
  }

  /** Kiểm tra kết nối TLS tới tổng đài trước khi nối phiên; trả true nếu đã tin cậy. */
  async function checkCertificateTrust() {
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
    return false
  }

  /** Đưa trạng thái xác nhận chứng chỉ về sạch khi đổi site hoặc bắt đầu phiên mới. */
  function resetCertificateState() {
    stopCertificateWatcher()
    closeCertWindowSafely()
    certificateUntrusted.value = false
    popupBlocked.value = false
    certificateUrl.value = ''
  }

  /** Dọn toàn bộ vòng theo dõi và tham chiếu cửa sổ khi component kết thúc vòng đời. */
  function dispose() {
    active = false
    stopCertificateWatcher()
    inFlightProbePromise = null
    certWindow = null
  }

  onScopeDispose(dispose)

  return {
    certificateUntrusted,
    popupBlocked,
    certificateUrl,
    resolveCertificateUrl,
    probeCertificateStatus,
    checkCertificateTrust,
    markCertificateUntrusted,
    openCertificateTrustPopup,
    startCertificateWatcher,
    stopCertificateWatcher,
    resetCertificateState,
    dispose,
  }
}
