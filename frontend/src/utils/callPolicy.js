import { t } from '@/i18n/index.js'

const CALL_ROSTER_SLOT_LIMIT = 4
export const INCOMING_RING_TIMEOUT_MS = 30_000

/** Chia hàng danh sách cuộc gọi thành tối đa bốn ô, dành ô cuối cho nút +N khi có người bị ẩn. */
export function getCallRosterPreview(members) {
  const visibleCount =
    members.length > CALL_ROSTER_SLOT_LIMIT ? CALL_ROSTER_SLOT_LIMIT - 1 : members.length
  return {
    visibleMembers: members.slice(0, visibleCount),
    hiddenMemberCount: members.length - visibleCount,
  }
}

/** Mở màn nhóm đã lưu ngay lúc gọi; cuộc gọi 1–1 chỉ đổi màn khi Calld xác nhận ghép. */
export function isGroupCallDisplayed(call, group) {
  if (group.isGroupHost) return Boolean(call?.savedGroupName || group.conferenceConfirmed)
  return Boolean(call?.isGroupCall || group.isGroupCall)
}

/** Chuẩn hóa máy lẻ trước khi so sánh hoặc gửi sang SDK. */
export function normalizeExtension(value) {
  return String(value || '')
    .split('@')[0]
    .trim()
}

/**
 * Policy gọi một-một dùng chung. Trả null khi được phép, không tự hiển thị toast.
 * Chỉ chặn cuộc gọi khi liên hệ đang bận đường dây, đang đổ chuông hoặc ngoại tuyến.
 */
export function getContactCallRestriction(contact) {
  const state = contact?.status
  const label = contact?.name || contact?.number || t('logic.calls.recipient')
  if (['busy', 'talking', 'holding'].includes(state))
    return { reason: 'TARGET_BUSY', message: t('logic.calls.targetBusy', { name: label }) }
  if (['ringing', 'progressing'].includes(state))
    return { reason: 'TARGET_RINGING', message: t('logic.calls.targetRinging', { name: label }) }
  if (['offline', 'unavailable'].includes(state))
    return { reason: 'TARGET_OFFLINE', message: t('logic.calls.targetOffline', { name: label }) }
  return null
}

const GROUP_NOTICE_PATTERNS = [
  [/^Máy lẻ ([0-9*#+]+(?:, [0-9*#+]+)*) đang bận$/, 'logic.groups.extensionsBusyNotice'],
  [/^Không thể kết nối máy lẻ ([0-9*#+]+)$/, 'logic.groups.extensionConnectionFailedNotice'],
  [/^Máy lẻ ([0-9*#+]+) không trả lời sau 30 giây$/, 'logic.groups.extensionTimedOutNotice'],
  [
    /^Nhánh máy lẻ ([0-9*#+]+) không thể kết nối hoặc đã rời nhóm$/,
    'logic.groups.secondaryDisconnectedNotice',
  ],
  [
    /^Nhánh máy lẻ ([0-9*#+]+) không thể kết nối hoặc đã kết thúc$/,
    'logic.groups.primaryDisconnectedNotice',
  ],
]

/** Ghép tên đã biết trên máy nhận rồi dịch cảnh báo, giữ nội dung presence tương thích máy khách cũ. */
export function localizeGroupNotice(message, getParticipantLabel) {
  for (const [pattern, key] of GROUP_NOTICE_PATTERNS) {
    const match = pattern.exec(message)
    if (match) return t(key, { name: match[1].split(', ').map(getParticipantLabel).join(', ') })
  }
  return message
}
