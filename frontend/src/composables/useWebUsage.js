import { onMounted, onUnmounted, watch } from 'vue'
import { getVietnamDate } from '@/utils/statisticsDate.js'
import { callState } from '@/state/callState.js'
import { userSessionState } from '@/state/sessionState.js'

/** Ghi một lượt mở cho mỗi tài liệu và một mốc đăng ký thoại mỗi ngày theo phiên Web hiện tại. */
export function useWebUsage(isEligible, auth) {
  const visits = new Set()
  let visitId = ''
  let lastOnline = ''
  let observedOnline = ''
  let pending = null
  let timer = null

  /** Chọn site/tài khoản đã đăng nhập đang hiển thị màn Web chính. */
  function currentScope() {
    if (
      !isEligible() ||
      !userSessionState.userUuid ||
      !['v1', 'v3'].includes(userSessionState.siteKey)
    )
      return ''
    return `${userSessionState.siteKey}:${userSessionState.userUuid}`
  }

  /** Gửi ngay khi đủ điều kiện; giữ nguyên mã lượt mở nếu lỗi để retry không đếm đôi. */
  async function recordUsage() {
    const scope = currentScope()
    if (!scope || typeof auth.recordWebUsage !== 'function') return
    const onlineKey = `${scope}:${getVietnamDate()}`
    if (callState.isRegistered) observedOnline = onlineKey
    if (pending) return
    const online = observedOnline === onlineKey && lastOnline !== onlineKey
    const visit = !visits.has(scope)
    if (!online && !visit) return
    const controller = new AbortController()
    pending = controller
    let recorded = false
    try {
      if (visit && !visitId) visitId = globalThis.crypto.randomUUID()
      recorded = await auth.recordWebUsage(
        { site: userSessionState.siteKey, visit_id: visit ? visitId : null, online },
        AbortSignal.any([controller.signal, AbortSignal.timeout(5000)]),
      )
      // Không áp dụng ACK cũ vào phiên khác trong lúc chờ backend.
      if (pending !== controller || currentScope() !== scope || !recorded) return
      if (visit) visits.add(scope)
      if (online) lastOnline = onlineKey
    } catch {
      // Thu thập thống kê không chặn đăng nhập hoặc cuộc gọi. Timer thử lại nếu chưa có ACK.
    } finally {
      if (pending === controller) pending = null
    }
    // SIP có thể vừa đăng ký trong lúc yêu cầu ghi lượt mở đang chạy.
    if (recorded) void recordUsage()
  }

  /** Hủy request cũ khi đổi phiên để lượt ghi tiếp theo đi theo tài khoản/site hiện hành. */
  function handleScopeChange() {
    pending?.abort()
    pending = null
    void recordUsage()
  }

  /** Đọc đăng ký SIP để ghi online ngay cả khi người dùng chỉ online trong vài giây. */
  function readRegistration() {
    return callState.isRegistered
  }

  watch(currentScope, handleScopeChange)
  watch(readRegistration, recordUsage, { flush: 'sync' })

  /** Giữ mốc ngày mới cho máy mở qua nửa đêm và thử lại khi mạng tạm gián đoạn. */
  function startUsageTracking() {
    timer = setInterval(recordUsage, 30000)
    document.addEventListener('visibilitychange', recordUsage)
  }

  /** Gỡ bộ đếm và hủy request khi giao diện gốc bị tháo. */
  function stopUsageTracking() {
    clearInterval(timer)
    document.removeEventListener('visibilitychange', recordUsage)
    pending?.abort()
    pending = null
  }

  onMounted(startUsageTracking)
  onUnmounted(stopUsageTracking)
}
