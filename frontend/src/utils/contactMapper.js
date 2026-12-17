import { t } from '@/i18n/index.js'
const WAZO_USER_UUID_PATTERN = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i

/** Kiểm tra chuỗi có đúng định dạng UUID người dùng Wazo để gửi tới backend /members. */
export function isWazoUserUuid(value) {
  return WAZO_USER_UUID_PATTERN.test(String(value || '').trim())
}

/** Chuẩn hóa tên để lọc tiếng Việt trong tập mục đã tải, không đổi từ khóa gửi lên Wazo. */
export function normalizeDirectoryText(value) {
  return String(value || '')
    .normalize('NFD')
    .replace(/\p{M}/gu, '')
    .replace(/đ/gi, 'd')
    .toLocaleLowerCase('vi')
    .trim()
}

/** Chuyển một hàng bảng cột Dird thành object trung gian giữ đủ liên kết UUID và nguồn. */
function mapDirectoryTableRow(columnTypes, row) {
  /** Ghép tên cột của Wazo Dird với giá trị cùng vị trí trong hàng hiện tại. */
  function readColumnEntry(column, index) {
    return [column, row.column_values?.[index]]
  }
  return {
    ...Object.fromEntries(columnTypes.map(readColumnEntry)),
    id:
      row.relations?.source_entry_id ||
      row.source_entry_id ||
      row.id ||
      row.column_values?.[columnTypes.indexOf('id')],
    uuid:
      row.relations?.user_uuid || row.user_uuid || row.column_values?.[columnTypes.indexOf('uuid')],
    source: row.source || row.backend,
    favorited: row.favorited,
  }
}

/** Chuẩn hóa một mục danh bạ thô của Wazo thành cấu trúc liên hệ thống nhất cho Web. */
function mapDirectoryContactItem(item, index, { favoriteIds, defaultSource }) {
  const uuid = item.uuid || item.user_uuid || item.relations?.user_uuid || null
  const sourceEntryId = String(
    item.relations?.source_entry_id || item.source_entry_id || item.id || item.contact_id || '',
  )
  const rawId = sourceEntryId || uuid || ''
  const id = uuid || rawId || `wazo-${index}`
  const firstName = (item.firstname || item.firstName || '').trim()
  const lastName = (item.lastname || item.lastName || '').trim()
  // Ghép Họ trước Tên để đồng bộ thứ tự hiển thị tiếng Việt trong danh bạ nội bộ.
  const recordedName =
    [lastName, firstName].filter(Boolean).join(' ') ||
    item.name ||
    item.display_name ||
    item.displayName ||
    item.username
  const firstNumber = item.numbers?.[0]
  const number = String(
    item.exten ||
      item.extension ||
      item.number ||
      item.callable ||
      item.number_office ||
      item.phone_number ||
      (typeof firstNumber === 'object' ? firstNumber?.number || firstNumber?.exten : firstNumber) ||
      item.lines?.[0]?.extensions?.[0]?.exten ||
      '',
  )
  // description là nguồn phòng ban chính; userfield chỉ giữ liên kết SSO kỹ thuật.
  const description = String(item.description || '')
    .normalize('NFC')
    .trim()
    .replace(/\s+/g, ' ')

  /** Kiểm tra xem định danh hợp lệ của liên hệ có nằm trong tập yêu thích hiện tại không. */
  function matchesFavoriteId(value) {
    return Boolean(value && favoriteIds.includes(value))
  }

  return {
    id,
    rawId,
    uuid,
    sourceEntryId,
    directorySourceUuid: item.directory_source_uuid || '',
    name: recordedName || t('logic.common.anonymous'),
    nameIsFallback: !recordedName,
    number,
    source: item.source || item.backend || defaultSource,
    email: item.email || item.emails?.[0]?.email || item.emails?.[0]?.address || '',
    employeeId: String(item.employee_id || ''),
    description,
    departmentState: item.department_state,
    dept:
      item.department_state === 'empty'
        ? ''
        : description || item.department || item.society || item.title || '',
    status: 'offline',
    statusLabel: t('logic.presence.offline'),
    isMobileApp: false,
    isFavorite: Boolean(item.favorited) || [id, uuid, rawId, number].some(matchesFavoriteId),
  }
}

/**
 * Chuẩn hóa hai dạng phản hồi Dird (items hoặc bảng cột) thành Contact dùng cho Web.
 * Hàm thuần: không gọi API, không sửa state và không ghi localStorage.
 */
export function mapDirectoryContacts(data, { favoriteIds = [], defaultSource = 'wazo_user' } = {}) {
  let items
  if (Array.isArray(data?.items)) {
    items = data.items
  } else if (Array.isArray(data?.results) && Array.isArray(data?.column_types)) {
    /** Chuẩn hóa từng hàng bảng cột theo schema column_types do Wazo trả về. */
    function toDirectoryRow(row) {
      return mapDirectoryTableRow(data.column_types, row)
    }
    items = data.results.map(toDirectoryRow)
  } else {
    return null // null: schema không hỗ trợ; []: máy chủ trả danh sách rỗng hợp lệ.
  }

  /** Áp dụng cấu hình yêu thích và nguồn mặc định lên từng bản ghi sau chuẩn hóa. */
  function toContact(item, index) {
    return mapDirectoryContactItem(item, index, { favoriteIds, defaultSource })
  }
  return items.map(toContact)
}

/** Đọc tên liên hệ hoặc dịch tên thay thế nếu dữ liệu danh bạ chưa có tên. */
export function directoryContactName(contact) {
  return contact?.nameIsFallback ? t('logic.common.anonymous') : contact?.name || ''
}

/** Lấy tên danh bạ hoặc tên đang gọi, bỏ địa chỉ SIP, email, URL và IP khỏi nội dung hiển thị. */
export function resolveCallParticipantName(contact, callerName) {
  const directoryName = contact?.nameIsFallback ? '' : contact?.name
  for (const candidate of [directoryName, callerName]) {
    const name = String(candidate || '').trim()
    if (name && !/@|\bsips?:|:\/\/|\b\d{1,3}(?:\.\d{1,3}){3}\b/i.test(name)) return name
  }
  return ''
}
