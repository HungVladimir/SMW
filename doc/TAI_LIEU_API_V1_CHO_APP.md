# Sáu API SmartCall v1 cho Android

Các ví dụ dùng đường dẫn tương đối. Đặt base URL SmartCall của môi trường chạy trong App hoặc biến `{{backend_base}}` trên Postman. Host Wazo trả trong response đăng nhập dùng cho Wazo SDK. V1 sử dụng nhóm cấu hình tổng đài đơn `SMARTCALL_WAZO_*`. Luồng nhiều tenant dùng [API Android v2](TAI_LIEU_API_PUBLIC_CHO_APP.md#app-v2), với `site` là khóa khu vực như `v1` hoặc `v3`.

| API | Header | Nguồn dữ liệu |
| --- | --- | --- |
| `POST /api/v1/login` | `X-SmartCall-Test-Key` | Wazo Confd tìm tài khoản theo email. Wazo Auth xác thực và cấp token. |
| `POST /api/v1/register` | `X-SmartCall-Test-Key` | Wazo Confd cấp tài khoản và máy lẻ khi email chưa có. Wazo Auth cấp token. |
| `GET /api/v1/avatar` | — | Máy chủ ảnh nội bộ qua SmartCall. |
| `GET /api/v1/users` | `X-SmartCall-Test-Key` | Đọc toàn bộ danh bạ tenant cũ từ PostgreSQL. |
| `GET /api/v1/search` | — | Tìm trong tenant cũ từ PostgreSQL. |
| `GET /api/v1/favorite/user` | `X-Auth-Token` | Wazo Dird đọc dấu sao. Backend có thể tra thêm hồ sơ từ PostgreSQL. |

Hai API ghi nhận `Content-Type: application/json`. Khóa thử nghiệm lấy từ môi trường test được quản trị viên cấp. API đăng ký và đăng nhập trả token Wazo ở trường `token`. Dùng giá trị đó cho `X-Auth-Token` ở API Yêu thích. [Route và xác thực](../backend/main.py)

## 1. Đăng nhập

```http
POST /api/v1/login
Content-Type: application/json
X-SmartCall-Test-Key: {{test_key}}

{"email":"an.nguyen@example.com","client_id":"smartcall-android"}
```

App lấy email từ hồ sơ người dùng và lấy `client_id` từ cấu hình hoặc định danh client của App. `password` là tùy chọn. Bỏ trường này để backend dùng mật khẩu Wazo đã cấu hình. Luồng thử nghiệm có thể thử đặt lại mật khẩu khi Wazo báo lỗi sai mật khẩu.

- **Email chưa có** trả `200` với `{"created": false}`. App có thể chuyển sang đăng ký.
- **Email đã có** trả `200` với hồ sơ ở cấp gốc, gồm `created: true`, `exists: true`, `authenticated`, `reason`, `user_uuid`, `extension`, `token`, `refresh_token` và `host`. Trong response login, `created: true` nghĩa là đã tìm thấy tài khoản.
- App chỉ mở phiên khi `authenticated: true` và `token` có giá trị. Nếu tài khoản bị khóa, App có thể đọc `reason: "WAZO_USER_DISABLED"`.

```json
{
  "created": true, "exists": true, "authenticated": true, "reason": "",
  "user_uuid": "11111111-1111-4111-8111-111111111111",
  "email": "an.nguyen@example.com", "extension": "1002",
  "token": "<wazo_user_token>", "refresh_token": "<wazo_refresh_token>",
  "host": "<wazo_origin>"
}
```

Các API này dùng cơ chế test key hiện tại. Việc xác minh danh tính từ hệ thống quản lý mobile cần hợp đồng tích hợp riêng nếu triển khai luồng đó. [Xử lý login](../backend/wazo.py)

## 2. Đăng ký

```http
POST /api/v1/register
Content-Type: application/json
X-SmartCall-Test-Key: {{test_key}}

{"email":"an.nguyen@example.com","firstname":"An","lastname":"Nguyễn Văn","department":"QA","client_id":"smartcall-android"}
```

Email, tên và bộ phận lấy từ hồ sơ người dùng. Cần `firstname` và `lastname` khi tạo mới. `username` và `password` có thể bỏ để dùng quy tắc cấp phát hiện tại. API trả `200` với hồ sơ và token khi xác thực thành công.

```json
{
  "created": true, "exists": false, "authenticated": true, "reason": "",
  "user_uuid": "11111111-1111-4111-8111-111111111111",
  "email": "an.nguyen@example.com", "extension": "1002",
  "token": "<wazo_user_token>", "refresh_token": "<wazo_refresh_token>",
  "host": "<wazo_origin>"
}
```

`exists: false` nghĩa là vừa cấp tài khoản mới. `exists: true` nghĩa là tài khoản đã có, kể cả khi `created` vẫn bằng `true` theo hợp đồng Android v1. [Xử lý register](../backend/wazo.py)

## 3. Ảnh đại diện

```http
GET /api/v1/avatar?id=an.nguyen%40example.com&size=md
```

`id` lấy từ email hoặc idKnox trước dấu `@`. `size` nhận `sm`, `md`, `lg`, `xl` hoặc `org`, mặc định `sm`. Khi nhận `200` kèm `Content-Type: image/*`, App hiển thị byte ảnh. Dùng ảnh mặc định nếu nhận `404` hoặc response không phải ảnh. Web dùng URL v1 qua helper avatar. [Proxy ảnh](../backend/avatar.py)

## 4. Danh bạ

```http
GET /api/v1/users
X-SmartCall-Test-Key: {{test_key}}
```

Route trả một lượt danh bạ đang hoạt động trong tenant cấu hình bằng `SMARTCALL_WAZO_TENANT_UUID`. Kết quả gồm `status`, `count` và `data`. Để phân trang theo tenant của token, dùng `GET /api/v2/users`.

```json
{
  "status": "ok", "count": 1,
  "data": [{
    "id": 42, "uuid": "22222222-2222-4222-8222-222222222222",
    "firstname": "Dũng", "lastname": "Lê Việt", "email": "dung.le@example.com",
    "description": "QA", "department": "QA", "number": "1003", "source": "wazo_user"
  }]
}
```

## 5. Tìm kiếm

```http
GET /api/v1/search?keyword=1003
```

`keyword` lấy từ ô tìm kiếm, bắt buộc và dài 1–100 ký tự. Truy vấn dùng `ILIKE` theo họ tên, email, bộ phận hoặc máy lẻ của user hoạt động trong tenant. Dấu tiếng Việt được giữ nguyên, vì vậy dùng từ khóa có dấu đúng như dữ liệu nếu tìm tên đầy đủ. Ví dụ tìm chính xác tên có dấu có thể gửi `keyword=L%C3%AA%20Vi%E1%BB%87t%20D%C5%A9ng`.

V1 giữ cách gọi cũ chỉ có `keyword` và truy vấn PostgreSQL theo `SMARTCALL_WAZO_TENANT_UUID`. Route trả thông tin danh bạ nội bộ theo hợp đồng hiện hành. V2 xác minh `X-Auth-Token` và quyền đọc nguồn trước khi tìm trong tenant của phiên.

```json
{
  "status": "ok", "count": 1, "query": "1003",
  "data": [{
    "id": 42, "uuid": "22222222-2222-4222-8222-222222222222",
    "firstname": "Dũng", "lastname": "Lê Việt", "email": "dung.le@example.com",
    "description": "QA", "department": "QA", "number": "1003", "source": "wazo_user"
  }]
}
```

Khi không khớp, `count` bằng 0 và `data` là mảng rỗng. Dùng `/api/v2/users?term=...` nếu App cần dùng bộ lọc và phân trang của Web. [Truy vấn SQL](../backend/wazo_directory_db.py)

## 6. Yêu thích

```http
GET /api/v1/favorite/user
X-Auth-Token: {{token}}
```

Backend lấy danh sách theo chủ token. `id` là ID mục Dird trong `source`, còn `uuid` là UUID user Wazo. Có thể dùng lại định danh Dird khi tích hợp thao tác thêm hoặc bỏ sao theo luồng Wazo hiện tại.

```json
{
  "status": "ok", "count": 1,
  "data": [{
    "id": "<dird_entry_id>", "source": "wazo_user",
    "uuid": "22222222-2222-4222-8222-222222222222",
    "name": "Lê Việt Dũng", "number": "1003"
  }]
}
```

Khi chưa có dấu sao, trả `{"status":"ok","count":0,"data":[]}`. [Xử lý Yêu thích](../backend/directory.py)

## Kiểm tra trên Postman

1. Đặt `backend_base` và `test_key` theo môi trường thử nghiệm.
2. Gọi login với tài khoản test. Nếu nhận `created: false`, gọi register. Lưu `token` khi `authenticated: true`.
3. Gọi users với `X-SmartCall-Test-Key`, search với `keyword` và favorite với `X-Auth-Token`. Kiểm tra search bằng tên có dấu và máy lẻ.
4. Gọi avatar và kiểm tra `Content-Type`. Gọi lại users không có test key để kiểm tra backend từ chối request.

Các route cũ tiếp tục phục vụ client đang tích hợp. [Tài liệu API và mẫu Java hiện có](TAI_LIEU_API_PUBLIC_CHO_APP.md)
