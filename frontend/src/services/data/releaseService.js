import { localizedError, translateError } from '@/i18n/index.js'
import { logger } from '../common/loggerService.js'

/** Đọc JSON an toàn từ API kiểm tra cập nhật công khai; ném lỗi rõ ràng khi body không hợp lệ. */
async function readReleaseJson(response) {
  try {
    return await response.json()
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error
    const wrapped = Object.assign(
      localizedError(
        'logic.common.backendResponseInvalid',
        { status: response.status },
        { cause: error },
      ),
      { status: response.status },
    )
    logger.error(
      'API',
      `GET /api/v1/check-update trả JSON không hợp lệ (HTTP ${response.status})`,
      {
        message: wrapped.message,
      },
    )
    throw wrapped
  }
}

/** Tạo Error chuẩn hóa khi /api/v1/check-update trả mã HTTP lỗi. */
function buildReleaseError(data, status) {
  const detail = data?.detail
  const error = localizedError('downloadUi.loadFailed')
  error.status = status
  error.code = detail?.code
  error.details = detail
  error.message = translateError(error, 'downloadUi.loadFailed')
  logger.error('API', `GET /api/v1/check-update thất bại (HTTP ${status})`, {
    code: error.code,
    message: error.message,
  })
  return error
}

/** Chuẩn hóa đủ 10 trường JSON của hợp đồng /api/v1/check-update trước khi đưa lên giao diện. */
export function normalizeCheckUpdatePayload(data) {
  return {
    hasRelease: Boolean(data?.hasRelease),
    versionCode: Number(data?.versionCode) || 0,
    versionName: String(data?.versionName || '').trim(),
    apkUrl: String(data?.apkUrl || '').trim(),
    fileName: String(data?.fileName || '').trim(),
    fileSize: Number(data?.fileSize) || 0,
    sha256: String(data?.sha256 || '').trim(),
    releaseNotes: String(data?.releaseNotes || ''),
    forceUpdate: Boolean(data?.forceUpdate),
    updatedAt: data?.updatedAt ? String(data.updatedAt) : null,
  }
}

/** Quy đổi dung lượng byte của file APK sang KB hoặc MB dễ đọc trên giao diện. */
export function formatApkFileSize(bytes, { emptyText = '' } = {}) {
  const numericBytes = Number(bytes)
  // Bỏ qua giá trị âm hoặc không hợp lệ để không hiển thị NaN MB trên bảng phiên bản.
  if (!Number.isFinite(numericBytes) || numericBytes <= 0) return emptyText
  const megabytes = numericBytes / (1024 * 1024)
  return megabytes >= 1 ? `${megabytes.toFixed(2)} MB` : `${(numericBytes / 1024).toFixed(1)} KB`
}

/** Tải thông tin phiên bản APK mới nhất từ endpoint công khai /api/v1/check-update. */
export async function fetchLatestAppRelease({ signal } = {}) {
  const response = await globalThis.fetch('/api/v1/check-update', {
    method: 'GET',
    cache: 'no-store',
    headers: { Accept: 'application/json' },
    signal,
  })
  const data = await readReleaseJson(response)
  if (!response.ok) {
    throw buildReleaseError(data, response.status)
  }
  return normalizeCheckUpdatePayload(data)
}
