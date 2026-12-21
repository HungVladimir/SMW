import { t } from '@/i18n/index.js'
// Theo dõi chủ sở hữu tác vụ; độc lập với SDK và các dịch vụ nghiệp vụ.
let epoch = 0
const pending = new Set()

export class StaleSessionError extends Error {
  /** Tạo loại lỗi riêng cho tác vụ thuộc phiên cũ để caller nhận biết việc hủy do đổi phiên. */
  constructor() {
    super(t('logic.auth.sessionChanged'))
    this.messageKey = 'logic.auth.sessionChanged'
    this.name = 'StaleSessionError'
  }
}

/** Chụp thế hệ và UUID hiện tại trước khi bắt đầu tác vụ bất đồng bộ. */
export function captureSessionContext() {
  return { epoch, userUuid: localStorage.getItem('smartcall_user_uuid') || '' }
}

/** Kiểm tra tác vụ còn thuộc đúng người dùng và lần đăng nhập đang hoạt động. */
export function isSessionContextCurrent(context) {
  return (
    context.epoch === epoch &&
    context.userUuid === (localStorage.getItem('smartcall_user_uuid') || '')
  )
}

/** Chặn commit của tác vụ cũ bằng StaleSessionError để caller xử lý như hủy. */
export function assertSessionContext(context) {
  // Chỉ tác vụ/callback còn thuộc đúng phiên và đúng thế hệ được dùng kết quả; bỏ dữ liệu đến muộn
  // sau hủy/đổi phiên.
  if (!isSessionContextCurrent(context)) throw new StaleSessionError()
}

/** Tăng thế hệ và abort các request được quản lý khi kết thúc hoặc đổi phiên. */
export function invalidateSession() {
  epoch += 1
  for (const controller of pending) controller.abort()
  pending.clear()
}

/** Bọc fetch và đọc body bằng cùng context; token refresh trong cùng phiên không tự hủy scope. */
export function createSessionFetch(context = captureSessionContext()) {
  return async (url, options = {}) => {
    assertSessionContext(context)
    const controller = new AbortController()
    /** Giữ lý do hủy từ caller để phân biệt hết thời gian chờ với đổi truy vấn hoặc rời trang. */
    function abort() {
      controller.abort(options.signal?.reason)
    }
    if (options.signal?.aborted) abort()
    else options.signal?.addEventListener('abort', abort, { once: true })
    pending.add(controller)
    try {
      const response = await globalThis.fetch(url, { ...options, signal: controller.signal })
      assertSessionContext(context)
      return new Proxy(response, {
        /**
         * Chuyển tiếp thuộc tính của Response, bọc các hàm đọc body để vẫn kiểm tra phiên và hủy
         * request trong lúc chờ.
         */
        get(target, key) {
          if (['json', 'text', 'blob', 'arrayBuffer'].includes(key)) {
            return async (...args) => {
              assertSessionContext(context)
              pending.add(controller)
              if (options.signal?.aborted) abort()
              else options.signal?.addEventListener('abort', abort, { once: true })
              try {
                const value = await target[key](...args)
                assertSessionContext(context)
                return value
              } finally {
                pending.delete(controller)
                options.signal?.removeEventListener('abort', abort)
              }
            }
          }
          const value = Reflect.get(target, key, target)
          return typeof value === 'function' ? value.bind(target) : value
        },
      })
    } finally {
      pending.delete(controller)
      options.signal?.removeEventListener('abort', abort)
    }
  }
}
