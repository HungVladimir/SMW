import { onMounted, onUnmounted, ref, watch } from 'vue'
import { t } from '@/i18n/index.js'

const PREFERENCE_KEY = 'smartcall_incoming_call_notifications'

/** Đọc hỗ trợ thực tế vì trình duyệt chỉ cho dùng thông báo ở ngữ cảnh an toàn. */
function getNotificationApi() {
  if (globalThis.isSecureContext === false) return null
  return typeof window.Notification === 'function' ? window.Notification : null
}

/** Đọc lựa chọn đã lưu, hoặc để tắt nếu trình duyệt hạn chế bộ nhớ cục bộ. */
function readPreference() {
  try {
    return localStorage.getItem(PREFERENCE_KEY) === 'true'
  } catch {
    return false
  }
}

/** Hiện tối đa một banner hệ thống cho mỗi cuộc gọi đến đang đổ chuông ở nền. */
export function useIncomingCallNotification(getIncomingCall) {
  const preference = ref(readPreference())
  const status = ref('off')
  const requesting = ref(false)
  let announcedCall = null
  let banner = null
  let mounted = false

  /** Đóng banner cũ và vô hiệu hóa click đã xếp hàng sau khi cuộc gọi kết thúc. */
  function closeBanner() {
    if (!banner) return
    banner.onclick = null
    banner.close()
    banner = null
  }

  /** Đọc lại quyền hiện tại vì người dùng có thể đổi trong cài đặt trình duyệt. */
  function syncStatus() {
    const api = getNotificationApi()
    if (!api) status.value = 'unsupported'
    else if (api.permission === 'denied') status.value = 'blocked'
    else status.value = preference.value && api.permission === 'granted' ? 'on' : 'off'
  }

  /** Kiểm tra cuộc gọi, quyền và tiêu điểm trước khi mở hoặc đóng thông báo. */
  function syncBanner() {
    if (!mounted) return
    syncStatus()
    const incoming = getIncomingCall()
    if (announcedCall !== incoming) {
      closeBanner()
      announcedCall = null
    }
    // Popup sẵn có phục vụ khi trang ở trước mắt. Banner chỉ bổ sung khi cửa sổ mất tiêu điểm.
    const inForeground = document.visibilityState === 'visible' && document.hasFocus()
    if (!incoming || inForeground || status.value !== 'on') {
      closeBanner()
      return
    }
    if (announcedCall === incoming) return
    announcedCall = incoming
    try {
      const NotificationApi = getNotificationApi()
      banner = new NotificationApi(t('incomingUi.notificationTitle'), {
        body: t('incomingUi.notificationBody'),
        icon: '/app-icon.webp',
        tag: 'smartcall-incoming-call',
        silent: true,
      })
      banner.onclick = focusIncomingCall
    } catch {
      // Nếu nền tảng chặn banner, chuông và popup cuộc gọi vẫn chạy bình thường.
      closeBanner()
    }
  }

  /** Quay về tab để dùng popup gọi tới hiện tại, chỉ khi cuộc gọi vẫn đang chờ. */
  function focusIncomingCall() {
    if (mounted && announcedCall && announcedCall === getIncomingCall()) window.focus()
    closeBanner()
  }

  /** Đổi lựa chọn ngay trong Cài đặt, chỉ xin quyền khi người dùng chủ động bấm bật. */
  async function toggle() {
    const api = getNotificationApi()
    if (!mounted || !api || requesting.value || api.permission === 'denied') return
    requesting.value = true
    try {
      const enabled = status.value !== 'on'
      if (enabled && api.permission !== 'granted') {
        const permission = await api.requestPermission()
        if (!mounted || permission !== 'granted') return
      }
      preference.value = enabled
      localStorage.setItem(PREFERENCE_KEY, String(enabled))
    } catch {
      // Quyền hoặc localStorage có thể bị chặn, giữ trạng thái đọc được trong phiên đang mở.
    } finally {
      if (mounted) {
        requesting.value = false
        syncBanner()
      }
    }
  }

  /** Theo dõi cuộc gọi và sự thay đổi tiêu điểm để chỉ hiện banner ở nền. */
  function start() {
    mounted = true
    document.addEventListener('visibilitychange', syncBanner)
    window.addEventListener('focus', syncBanner)
    window.addEventListener('blur', syncBanner)
    window.addEventListener('pagehide', closeBanner)
    window.addEventListener('pageshow', syncBanner)
    syncBanner()
  }

  /** Dọn listener và banner khi App bị hủy để cuộc gọi cũ không còn xuất hiện. */
  function stop() {
    mounted = false
    document.removeEventListener('visibilitychange', syncBanner)
    window.removeEventListener('focus', syncBanner)
    window.removeEventListener('blur', syncBanner)
    window.removeEventListener('pagehide', closeBanner)
    window.removeEventListener('pageshow', syncBanner)
    closeBanner()
  }

  watch(getIncomingCall, syncBanner)
  onMounted(start)
  onUnmounted(stop)
  return { status, requesting, toggle }
}
