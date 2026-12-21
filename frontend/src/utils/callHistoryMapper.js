import { t } from '@/i18n/index.js'

/** Phân vào đúng một nhóm: gọi đi, gọi đến đã nghe hoặc gọi đến bị nhỡ. */
export function getCallHistoryCategory(call) {
  // Cuộc gọi đi bị từ chối hoặc không được nghe vẫn thuộc về người gọi.
  if (call.direction === 'outbound') return 'outbound'
  if (call.status === 'missed' || !call.answered) return 'missed'
  return 'inbound'
}

/** Chuyển thời điểm CDR sang giờ cục bộ của trình duyệt để hiển thị. */
function formatCdrDate(value) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value).replace('T', ' ').substring(0, 19)
  /** Thêm số 0 ở đầu để các phần giờ/phút/giây có đủ hai chữ số khi hiển thị. */
  const pad = (number) => String(number).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

/** Chuẩn hóa CDR server; cuộc gọi nội bộ xác định chiều theo máy lẻ nguồn. */
export function mapCallHistoryRecord(cdr, { myExtension = '', index = 0 } = {}) {
  const outbound =
    cdr.call_direction === 'outbound' ||
    (cdr.call_direction !== 'inbound' &&
      String(cdr.source_extension || '').trim() === String(myExtension).trim())
  const answered = Boolean(cdr.answered)
  const extension = (outbound ? cdr.destination_extension : cdr.source_extension) || ''
  const peerUuid = (outbound ? cdr.destination_user_uuid : cdr.source_user_uuid) || ''
  const internalExtension = outbound
    ? cdr.destination_internal_extension
    : cdr.source_internal_extension
  const recordedName = outbound ? cdr.destination_name : cdr.source_name
  const name =
    recordedName ||
    (extension ? t('logic.common.extension', { extension }) : t('logic.history.externalNumber'))
  const status = answered ? 'success' : outbound ? 'declined' : 'missed'
  return {
    id: cdr.id || `cdr-${index}`,
    date: formatCdrDate(cdr.start),
    name,
    nameIsFallback: !recordedName,
    extension,
    peerUuid,
    // CDR cũ có thể chỉ còn dấu hiệu nội bộ dù tổng đài không trả UUID của tài khoản đã xóa.
    isInternalPeer: Boolean(peerUuid || internalExtension || cdr.call_direction === 'internal'),
    dept: '',
    duration: cdr.duration || 0,
    direction: outbound ? 'outbound' : 'inbound',
    directionLabel: t(outbound ? 'logic.history.outbound' : 'logic.history.inbound'),
    status,
    statusLabel: t('logic.history.' + status),
    answered,
  }
}
