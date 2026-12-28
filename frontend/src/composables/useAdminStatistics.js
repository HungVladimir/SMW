import { onUnmounted, ref, watch } from 'vue'
import { t } from '@/i18n/index.js'
import { fetchAdminStatistics, fetchAdminStatisticsPresence } from '@/services/auth/adminApi.js'
import { getVietnamDate } from '@/utils/statisticsDate.js'
import { statisticsMetrics } from '@/utils/statisticsMetrics.js'

/** Tạo bảng tab cho Excel, mỗi ngày một dòng và giữ ô trống khi thiếu số liệu tổng đài. */
function buildStatisticsClipboardText(report) {
  const siteLabel = report.site === 'all' ? t('admin.statistics.all') : report.site.toUpperCase()
  const header = [t('admin.statistics.sites'), t('admin.statistics.day')]
  for (const { key, clipboardLabel } of statisticsMetrics) {
    header.push(t(`admin.statistics.${clipboardLabel || key}`))
  }

  const lines = [header.join('\t')]
  for (const day of report.days) {
    const cells = [siteLabel, day.date]
    for (const { group, key } of statisticsMetrics) cells.push(day[group]?.[key] ?? '')
    lines.push(cells.join('\t'))
  }
  return lines.join('\r\n')
}

/** Quản lý báo cáo theo ngày và số đếm trạng thái tải theo yêu cầu của Admin. */
export function useAdminStatistics(isActive, handleUnauthorized) {
  const site = ref('all')
  const today = getVietnamDate()
  const range = ref({ from: today, to: today })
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

  /** Tải bộ đếm của site khi bấm Làm mới, giữ lần đọc trước nếu lần này thất bại. */
  async function refreshPresence() {
    // Chặn lần bấm lặp và yêu cầu muộn khi người dùng đã rời tab quản trị.
    if (!isActive() || presenceRequest) return
    const request = new AbortController()
    presenceRequest = request
    loadingPresence.value = true
    presenceError.value = false
    try {
      const result = await fetchAdminStatisticsPresence(
        site.value,
        AbortSignal.any([request.signal, AbortSignal.timeout(25000)]),
      )
      if (presenceRequest !== request || !isActive()) return
      presence.value = result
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

  /** Làm mới báo cáo ngày, giữ trạng thái hiện tại đến lần bấm nút riêng. */
  function refreshDaily() {
    copyError.value = false
    void loadDaily()
  }

  /** Chuyển dữ liệu theo ngày sang site mới và bỏ số đếm thuộc site trước. */
  function selectSite(value) {
    if (value === site.value) return
    site.value = value
    daily.value = null
    clearPresence()
    refreshDaily()
  }

  /** Chỉ tải lại báo cáo ngày khi người dùng áp dụng khoảng ngày. */
  function applyRange(value) {
    range.value = value
    daily.value = null
    refreshDaily()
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

  /** Hủy và bỏ số đếm cũ khi đổi site hoặc rời tab để phản hồi muộn không ghi nhầm. */
  function clearPresence() {
    presenceRequest?.abort()
    presenceRequest = null
    presence.value = null
    loadingPresence.value = false
    presenceError.value = false
  }

  /** Hủy yêu cầu khi đóng tab hoặc mất quyền để dữ liệu cũ không ghi vào giao diện. */
  function stop() {
    dailyRequest?.abort()
    dailyRequest = null
    loadingDaily.value = false
    daily.value = null
    dailyError.value = false
    copyError.value = false
    clearPresence()
  }

  /** Tải báo cáo ngày khi vào tab, phần trạng thái chờ nút Làm mới. */
  function toggle(active) {
    if (active) refreshDaily()
    else stop()
  }

  watch(isActive, toggle)
  onUnmounted(stop)

  return {
    site,
    range,
    daily,
    presence,
    loadingDaily,
    loadingPresence,
    dailyError,
    presenceError,
    copying,
    copyError,
    refreshDaily,
    refreshPresence,
    selectSite,
    applyRange,
    copyReport,
  }
}
