import { onUnmounted, ref, watch } from 'vue'
import { t } from '@/i18n/index.js'
import { fetchAdminStatistics, fetchAdminStatisticsPresence } from '@/services/auth/adminApi.js'
import { getVietnamDate } from '@/utils/statisticsDate.js'
import { statisticsMetrics } from '@/utils/statisticsMetrics.js'

/** Tạo bảng tab cho Excel, mỗi ngày một dòng và giữ ô trống khi thiếu số liệu tổng đài. */
function buildStatisticsClipboardText(report) {
  const siteLabel = report.site === 'all' ? t('admin.statistics.all') : report.site.toUpperCase()
  const header = [t('admin.statistics.sites'), t('admin.statistics.day')]
  for (const { key } of statisticsMetrics) header.push(t(`admin.statistics.${key}`))

  const lines = [header.join('\t')]
  for (const day of report.days) {
    const cells = [siteLabel, day.date]
    for (const { group, key } of statisticsMetrics) cells.push(day[group]?.[key] ?? '')
    lines.push(cells.join('\t'))
  }
  return lines.join('\r\n')
}

/** Quản lý hai nguồn dữ liệu độc lập của Admin và chỉ làm mới trạng thái khi tab đang mở. */
export function useAdminStatistics(isActive, handleUnauthorized) {
  const site = ref('all')
  const today = getVietnamDate()
  const range = ref({ from: today, to: today })
  const status = ref('all')
  const daily = ref(null)
  const presence = ref(null)
  const loadingDaily = ref(false)
  const loadingPresence = ref(false)
  const dailyError = ref(false)
  const presenceError = ref(false)
  const copying = ref(false)
  const copyError = ref(false)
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
      const filters = { site: site.value, ...range.value }
      const result = await fetchAdminStatistics(
        filters,
        AbortSignal.any([request.signal, AbortSignal.timeout(25000)]),
      )
      if (dailyRequest !== request || !isActive()) return
      // Chỉ nhận kết quả có đúng bộ lọc đã áp dụng, kể cả khi backend đang chạy phiên bản cũ.
      if (
        result?.site !== filters.site ||
        result.from !== filters.from ||
        result.to !== filters.to ||
        !Array.isArray(result.days)
      ) {
        dailyError.value = true
        return
      }
      daily.value = result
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
    copyError.value = false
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

  /** Chỉ đổi kỳ sau khi người dùng áp dụng; trạng thái hiện tại tiếp tục chạy độc lập. */
  function applyRange(value) {
    range.value = value
    daily.value = null
    copyError.value = false
    void loadDaily()
  }

  /** Sao chép số liệu của kỳ đã tải và chỉ xác nhận khi bảng đó vẫn đang hiển thị. */
  async function copyReport() {
    const report = daily.value
    // Báo cáo cũ có thể còn trong RAM khi bấm làm mới. Chờ kỳ hiện tại tải thành công rồi mới copy.
    if (
      !isActive() ||
      !report?.days.length ||
      loadingDaily.value ||
      dailyError.value ||
      copying.value
    )
      return false
    copying.value = true
    copyError.value = false
    let copied = false
    try {
      await navigator.clipboard.writeText(buildStatisticsClipboardText(report))
      copied = true
    } catch {
      // Trình duyệt có thể chặn clipboard hoặc không cung cấp API trên kết nối hiện tại.
    } finally {
      copying.value = false
    }
    // Kết quả clipboard có thể đến sau khi người dùng đổi kỳ, làm mới hoặc rời tab Thống kê.
    if (!isActive() || daily.value !== report || loadingDaily.value || dailyError.value)
      return false
    copyError.value = !copied
    return copied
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
    copyError.value = false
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
    range,
    status,
    daily,
    presence,
    loadingDaily,
    loadingPresence,
    dailyError,
    presenceError,
    copying,
    copyError,
    refresh,
    selectSite,
    applyRange,
    copyReport,
    selectStatus,
    loadPresence,
  }
}
