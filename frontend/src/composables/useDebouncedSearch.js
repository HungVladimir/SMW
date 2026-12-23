import { onScopeDispose, watch } from 'vue'

/** Chờ người dùng dừng gõ trước khi tìm kiếm. Gửi ngay khi xóa từ khóa hoặc gửi form. */
export function useDebouncedSearch(keyword, applySearch) {
  let pendingSearch

  /** Dừng lượt tìm đang chờ khi người dùng tiếp tục gõ, gửi form hoặc rời tab. */
  function cancelPendingSearch() {
    clearTimeout(pendingSearch)
  }

  /** Gửi từ khóa đã chuẩn hóa và hủy lượt tự tìm trùng với thao tác này. */
  function submitSearch() {
    cancelPendingSearch()
    applySearch(keyword.value.trim())
  }

  /** Đặt lại thời gian chờ sau mỗi thay đổi của ô nhập. */
  function scheduleSearch() {
    cancelPendingSearch()
    pendingSearch = setTimeout(submitSearch, 300)
  }

  // Lên lịch đồng bộ để nút X có thể hủy ngay lượt vừa lên lịch trong cùng thao tác.
  watch(keyword, scheduleSearch, { flush: 'sync' })
  onScopeDispose(cancelPendingSearch)

  return { submitSearch, cancelPendingSearch }
}
