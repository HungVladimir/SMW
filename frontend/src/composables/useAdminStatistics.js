import { onUnmounted, ref, watch } from 'vue'
import { fetchAdminStatistics, fetchAdminStatisticsPresence } from '@/services/auth/adminApi.js'
import { getVietnamDate } from '@/utils/statisticsDate.js'

/** Quản lý hai nguồn dữ liệu độc lập của Admin và chỉ làm mới trạng thái khi tab đang mở. */
export function useAdminStatistics(isActive, handleUnauthorized) {
  const site = ref('all')
  const date = ref(getVietnamDate())
  const status = ref('all')
  const daily = ref(null)
  const presence = ref(null)
  const loadingDaily = ref(false)
  const loadingPresence = ref(false)
  const dailyError = ref(false)
  const presenceError = ref(false)
  let dailyRequest = null
  let presenceRequest = null
  let timer = null

  /** Tải thống kê ngày, bỏ qua phản hồi của bộ lọc hoặc phiên Admin đã thay đổi. */
  async function loadDaily() {
    dailyRequest?.abort()
    const request = new AbortController()
    dailyRequest = request
    loadingDaily.value = true
    dailyError.value = false
    try {
      const result = await fetchAdminStatistics(
        { site: site.value, date: date.value },
        AbortSignal.any([request.signal, AbortSignal.timeout(25000)]),
      )
      if (dailyRequest === request && isActive()) daily.value = result
    } catch (error) {
      if (dailyRequest === request && isActive() && !handleUnauthorized(error))
        dailyError.value = true
    } finally {
      if (dailyRequest === request) {
        dailyRequest = null
        loadingDaily.value = false
      }
    }
  }

  /** Tải trang người dùng và bộ đếm toàn site; giữ ảnh chụp trước nếu lượt tự làm mới lỗi. */
  async function loadPresence(page = 1) {
    presenceRequest?.abort()
    const request = new AbortController()
    presenceRequest = request
    loadingPresence.value = true
    try {
      const result = await fetchAdminStatisticsPresence(
        { site: site.value, status: status.value, page },
        AbortSignal.any([request.signal, AbortSignal.timeout(25000)]),
      )
      if (presenceRequest !== request || !isActive()) return
      presence.value = result
      presenceError.value = false
    } catch (error) {
      if (presenceRequest === request && isActive() && !handleUnauthorized(error))
        presenceError.value = true
    } finally {
      if (presenceRequest === request) {
        presenceRequest = null
        loadingPresence.value = false
      }
    }
  }

  /** Tải lại cả hai phần khi người quản trị bấm nút làm mới. */
  function refresh() {
    void loadDaily()
    void loadPresence(presence.value?.page || 1)
  }

  /** Đổi site cho cả hai phần và quay lại trang danh sách đầu tiên. */
  function selectSite(value) {
    if (value === site.value) return
    site.value = value
    daily.value = null
    presence.value = null
    presenceError.value = false
    refresh()
  }

  /** Lịch chỉ đổi số liệu trong ngày; trạng thái hiện tại tiếp tục cập nhật riêng. */
  function selectDate(value) {
    if (!value || value === date.value) return
    date.value = value
    daily.value = null
    void loadDaily()
  }

  /** Đổi bộ lọc danh sách mà vẫn giữ tổng trạng thái toàn site trong lúc chờ phản hồi. */
  function selectStatus(value) {
    if (value === status.value) return
    status.value = value
    if (presence.value)
      presence.value = { ...presence.value, items: [], total: 0, page: 1, pages: 1 }
    presenceError.value = false
    void loadPresence()
  }

  /** Tránh mạng nền và tránh chồng request nếu lần làm mới trước chưa xong. */
  function pollPresence() {
    if (isActive() && document.visibilityState !== 'hidden' && !presenceRequest)
      void loadPresence(presence.value?.page || 1)
  }

  /** Dừng đo khi đóng tab hoặc mất quyền để dữ liệu cũ không ghi vào giao diện hiện tại. */
  function stop() {
    clearInterval(timer)
    timer = null
    document.removeEventListener('visibilitychange', pollPresence)
    dailyRequest?.abort()
    presenceRequest?.abort()
    dailyRequest = null
    presenceRequest = null
    loadingDaily.value = false
    loadingPresence.value = false
    daily.value = null
    presence.value = null
    dailyError.value = false
    presenceError.value = false
  }

  /** Mở nguồn dữ liệu khi vào tab và đóng khi chuyển sang chức năng Admin khác. */
  function toggle(active) {
    if (!active) {
      stop()
      return
    }
    refresh()
    timer = setInterval(pollPresence, 15000)
    document.addEventListener('visibilitychange', pollPresence)
  }

  watch(isActive, toggle)
  onUnmounted(stop)

  return {
    site,
    date,
    status,
    daily,
    presence,
    loadingDaily,
    loadingPresence,
    dailyError,
    presenceError,
    refresh,
    selectSite,
    selectDate,
    selectStatus,
    loadPresence,
  }
}
