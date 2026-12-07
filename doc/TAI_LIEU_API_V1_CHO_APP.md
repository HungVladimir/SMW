# SmartCall API v1 cho Android

Hợp đồng Android hiện hành gồm:
- Nhóm auth bằng payload, danh bạ, tìm kiếm và yêu thích (`POST /api/v1/auth`, `GET /api/v1/users`, `GET /api/v1/search`, `GET /api/v1/favorite/user`): xem đầu vào, JSON trả về, mẫu Android Java và hướng dẫn test tại [Tài liệu API Public cho Android](TAI_LIEU_API_PUBLIC_CHO_APP.md).
- Nhóm kiểm tra cập nhật và tải APK Android (`GET /api/v1/check-update` và `GET /api/v1/apk/{file_name}`): mô tả chi tiết bên dưới.

## 1. Kiểm tra cập nhật (`GET /api/v1/check-update`)

Endpoint công khai (không cần `X-Auth-Token`, cùng alias tương thích `GET /api/check-update`), đọc bản phát hành mới nhất trong bảng PostgreSQL `smartcall.app_releases` (sắp theo `created_at DESC, id DESC`). Trang Web công khai `/download` cũng dùng trực tiếp endpoint này.

```http
GET /api/v1/check-update
Accept: application/json
```

Backend luôn trả về HTTP `200` với **đúng 10 trường JSON**:

| Trường JSON | Kiểu | Ý nghĩa | Khi chưa có bản phát hành |
| --- | --- | --- | --- |
| `hasRelease` | `boolean` | Cho biết hệ thống đã có bản APK phát hành hay chưa | `false` |
| `versionCode` | `number` | Mã phiên bản Android nguyên dương | `0` |
| `versionName` | `string` | Tên phiên bản hiển thị (ví dụ `"2.0.1"`) | `""` |
| `apkUrl` | `string` | URL tải trực tiếp file APK (`/api/v1/apk/{file_name}`) | `""` |
| `fileName` | `string` | Tên file lưu trên máy chủ (`smartcall_v..._c..._<ms>.apk`) | `""` |
| `fileSize` | `number` | Dung lượng file APK tính bằng byte | `0` |
| `sha256` | `string` | Chuỗi hex chữ thường mã băm SHA-256 của file APK | `""` |
| `releaseNotes` | `string` | Ghi chú phát hành (tối đa 4000 ký tự) | `""` |
| `forceUpdate` | `boolean` | Cờ yêu cầu cập nhật bắt buộc | `false` |
| `updatedAt` | `string \| null` | Mốc thời gian UTC ISO-8601 khi phát hành | `null` |

**Ví dụ HTTP 200 khi đã có bản phát hành**

```json
{
  "hasRelease": true,
  "versionCode": 2,
  "versionName": "2.0.1",
  "apkUrl": "https://pbx-proxy.example.test/api/v1/apk/smartcall_v2.0.1_c2_1733550000000.apk",
  "fileName": "smartcall_v2.0.1_c2_1733550000000.apk",
  "fileSize": 18432000,
  "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "releaseNotes": "Cải thiện ổn định cuộc gọi nhóm.",
  "forceUpdate": false,
  "updatedAt": "2026-12-07T09:00:00.000000Z"
}
```

**Ví dụ HTTP 200 khi chưa có bản phát hành**

```json
{
  "hasRelease": false,
  "versionCode": 0,
  "versionName": "",
  "apkUrl": "",
  "fileName": "",
  "fileSize": 0,
  "sha256": "",
  "releaseNotes": "",
  "forceUpdate": false,
  "updatedAt": null
}
```

## 2. Tải file APK (`GET /api/v1/apk/{file_name}`)

Endpoint công khai (cùng alias tương thích `GET /apk/{file_name}`), phục vụ tải trực tiếp file `.apk` theo `apkUrl` trả từ `GET /api/v1/check-update`.

```http
GET /api/v1/apk/smartcall_v2.0.1_c2_1733550000000.apk
```

- Thành công trả HTTP `200` dạng `FileResponse` với header `Content-Type: application/vnd.android.package-archive` và tên file đính kèm `file_name`.
- Backend kiểm tra tên file hợp lệ (kết thúc bằng `.apk`, không chứa `/`, `\`, `..`, null byte và không trỏ symlink ra ngoài thư mục `SMARTCALL_APK_STORAGE_DIR`).
- Nếu tên file không hợp lệ trả HTTP `400` (`detail.code = "RELEASE_INVALID_FILE_NAME"`); nếu không tìm thấy file trên đĩa trả HTTP `404` (`detail.code = "RELEASE_FILE_NOT_FOUND"`).

> **Ghi chú phía quản trị:** Việc phát hành/xóa bản APK trên máy chủ dùng cụm endpoint riêng của Web Admin (`GET /api/admin/releases`, `POST /api/admin/releases`, `DELETE /api/admin/releases/{release_id}`, yêu cầu cookie phiên Admin và `X-CSRF-Token`, giới hạn mặc định `SMARTCALL_APK_MAX_SIZE_BYTES = 200 MB`).
