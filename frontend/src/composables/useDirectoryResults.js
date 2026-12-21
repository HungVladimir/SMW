import { computed, ref, shallowRef, watch, onScopeDispose } from 'vue'
import { t, translateError } from '@/i18n/index.js'
import { logger } from '@/services/common/loggerService.js'

/** Chuẩn hóa khóa truy vấn để phân biệt giữ nguyên kết quả KeepAlive với truy vấn mới. */
function serializeQueryKey(value) {
  return value ? JSON.stringify(value) : ''
}

/** Giữ danh sách của truy vấn hiện tại và hủy lượt cũ khi người dùng đổi điều kiện hoặc rời màn. */
export function useDirectoryResults(
  getQuery,
  requestResults,
  { isActive = () => true, peekResults = null } = {},
) {
  const contacts = shallowRef([])
  const loading = ref(false)
  const requestFailure = shallowRef(null)
  const noticeSource = shallowRef(null)

  /** Dịch lỗi của truy vấn hiện tại khi giao diện đọc hoặc người dùng đổi ngôn ngữ. */
  function readError() {
    const failure = requestFailure.value
    if (!failure) return ''
    if (failure.name === 'TimeoutError' || failure.status === 504)
      return t('logic.directory.loadTimedOut')
    return translateError(failure, 'logic.directory.loadFailed')
  }

  /** Đọc cảnh báo từ kết quả gốc để cập nhật bản dịch mà không gửi lại truy vấn. */
  function readNotice() {
    return noticeSource.value?.notice || ''
  }

  const error = computed(readError)
  const notice = computed(readNotice)
  let controller
  let timer
  let query
  let loaded = false
  let loadedQueryKey = ''

  /** Dừng cả request và thời gian chờ gõ khi truy vấn không còn hiệu lực. */
  function cancel() {
    clearTimeout(timer)
    controller?.abort()
    controller = undefined
    loading.value = false
  }

  /** Tải đúng truy vấn hiện tại và giữ kết quả trước nếu làm mới gặp lỗi tạm thời. */
  async function refresh(force = false) {
    cancel()
    if (!query || !isActive()) return
    const targetQuery = query
    const targetKey = serializeQueryKey(targetQuery)
    const request = new AbortController()
    controller = request
    loading.value = true
    requestFailure.value = null
    try {
      const result = await requestResults({
        ...targetQuery,
        refresh: force === true,
        signal: request.signal,
      })
      if (controller !== request || request.signal.aborted) return
      contacts.value = result.contacts
      noticeSource.value = result
      loaded = true
      loadedQueryKey = targetKey
    } catch (failure) {
      if (controller !== request || request.signal.aborted) return
      logger.error('API', 'Tải danh sách danh bạ thất bại:', failure)
      // Khi quyền không còn, gỡ dữ liệu của lần đọc trước khỏi giao diện.
      if (failure.status === 401 || failure.status === 403) {
        contacts.value = []
        noticeSource.value = null
        loaded = false
        loadedQueryKey = ''
      }
      requestFailure.value = failure
    } finally {
      if (controller === request) loading.value = false
    }
  }

  /** Chỉ gửi tìm kiếm khi dừng gõ; giữ kết quả đã tải qua KeepAlive và dùng RAM cache khi đổi tab. */
  function handleStateChange([value, active]) {
    const nextKey = serializeQueryKey(value)
    const sameQuery = nextKey === serializeQueryKey(query)
    query = value

    if (!active) {
      // Tạm rời sang route khác bằng KeepAlive: dừng request nền nhưng giữ nguyên danh sách đang xem.
      cancel()
      if (!query) {
        contacts.value = []
        noticeSource.value = null
        loaded = false
        loadedQueryKey = ''
      }
      return
    }

    if (!query) {
      cancel()
      contacts.value = []
      requestFailure.value = null
      noticeSource.value = null
      loaded = false
      loadedQueryKey = ''
      return
    }

    const peeked = typeof peekResults === 'function' ? peekResults(query) : null
    if (sameQuery && loaded && loadedQueryKey === nextKey && !peeked) {
      return
    }

    cancel()
    requestFailure.value = null

    if (peeked?.contacts) {
      contacts.value = peeked.contacts
      noticeSource.value = peeked
      loaded = true
      loadedQueryKey = nextKey
      if (peeked.fresh) return
      void refresh()
      return
    }

    if (!sameQuery) {
      contacts.value = []
      noticeSource.value = null
      loaded = false
      loadedQueryKey = ''
    }

    if (query.term) {
      loading.value = true
      timer = setTimeout(refresh, 300)
    } else {
      void refresh()
    }
  }

  watch([getQuery, () => Boolean(isActive())], handleStateChange, { immediate: true })
  onScopeDispose(cancel)
  return { contacts, loading, error, notice, refresh }
}
