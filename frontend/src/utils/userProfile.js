/** Trích địa chỉ email hợp lệ đầu tiên từ hồ sơ Wazo hoặc danh sách emails đi kèm. */
export function extractProfileEmail(source) {
  const direct = String(source?.email || source?.email_address || '').trim()
  if (direct) return direct
  if (Array.isArray(source?.emails)) {
    const primary = source.emails.find((entry) => entry?.main) || source.emails[0]
    const fromList = String(primary?.address || primary?.email || '').trim()
    if (fromList) return fromList
  }
  return ''
}

/**
 * Chuẩn hóa hồ sơ tại một cổng vào từ SDK và Confd.
 * UUID và máy lẻ chỉ lấy từ dữ liệu xác thực, không dùng số giả mặc định.
 */
export function mapUserProfile(session, confdUser = {}, username = '') {
  const sdkProfile = session?.profile || {}
  let sdkNumber = ''
  try {
    sdkNumber = session?.primaryNumber?.() || ''
  } catch {
    /* SDK có thể chưa có line. */
  }
  // Ghép Họ trước Tên theo chuẩn hiển thị tiếng Việt (lastname là Họ/Tên đệm, firstname là Tên).
  const sdkName = [sdkProfile.lastName, sdkProfile.firstName].filter(Boolean).join(' ').trim()
  const confdName = [confdUser.lastname, confdUser.firstname].filter(Boolean).join(' ').trim()
  let displayName = ''
  try {
    displayName =
      typeof session?.displayName === 'function'
        ? session.displayName()
        : session?.displayName || ''
  } catch {
    /* Ưu tiên profile nếu SDK chưa có display name. */
  }
  return {
    userUuid: session?.uuid || confdUser.uuid || '',
    extension: String(sdkNumber || confdUser.lines?.[0]?.extensions?.[0]?.exten || ''),
    displayName: sdkName || confdName || displayName || username,
    email: extractProfileEmail(confdUser) || extractProfileEmail(sdkProfile),
    department:
      confdUser.description ||
      sdkProfile.department ||
      confdUser.department ||
      confdUser.society ||
      confdUser.title ||
      '',
  }
}
