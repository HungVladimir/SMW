# Tài liệu API Public SmartCall cho Đội App & Hướng dẫn Test Postman

**Bắt đầu tích hợp:** xem [nguồn của từng biến](#nguon-bien-app), [request và response theo từng API](#hop-dong-api), [mẫu Android Java](#android-java) và [kịch bản Postman](#postman). Hai route `/api/wrapper*` cũ đã được gỡ. Nhóm `/api/register*` dùng khóa thử nghiệm và có thao tác có thể đổi mật khẩu Wazo. Chỉ chạy nhóm này với tài khoản và tenant kiểm thử được cấp. Backend chưa xác minh danh tính từ hệ thống quản lý mobile cho nhóm route này.

Tài liệu đối chiếu trực tiếp mã nguồn Backend FastAPI tại [backend/main.py](../backend/main.py), [backend/wazo.py](../backend/wazo.py), [backend/directory.py](../backend/directory.py), [backend/wazo_directory_db.py](../backend/wazo_directory_db.py), [backend/call_groups.py](../backend/call_groups.py), [backend/avatar.py](../backend/avatar.py) và [backend/postgres_store.py](../backend/postgres_store.py) trên nhánh `codex/refactor-architecture`. Khi cần thay URL đã công bố, xem [cách đổi đường dẫn API](#doi-duong-dan-api). Cấu hình tenant, dải máy lẻ và thao tác Admin nằm trong [hướng dẫn vận hành V1 / V3](HUONG_DAN_DA_SITE_V1_V3.md).

---

## Phần 1. Kiểm tra & Đánh giá lại các API Public và việc gỡ bỏ Wrapper Admin Wazo cũ

### 1.1. Bức tranh kiến trúc cơ sở dữ liệu hiện tại

Hiện nay Backend SmartCall đã chuyển toàn bộ lưu trữ nghiệp vụ khỏi SQLite sang **PostgreSQL (`asterisk`)** với 2 nhóm schema:

1. **Schema `public` của tổng đài Wazo (`WazoDirectoryDB`, chỉ đọc `SELECT`):**
   - Dùng cho danh bạ nội bộ khi bật `SMARTCALL_DIRECTORY_SOURCE=postgres` + `SMARTCALL_WAZO_DIRECTORY_SOURCE_UUID`.
   - Truy vấn JOIN trực tiếp 5 bảng `userfeatures`, `user_line`, `linefeatures`, `line_extension`, `extensions` để lấy danh sách nhân sự, số máy lẻ và trường `description` (tên bộ phận) mà **không cần mượn token Admin Wazo** đi qua API Confd/Dird nhiều trang như trước.
2. **Schema `smartcall` (`PostgresAppDB`, đọc-ghi):**
   - Các bảng nghiệp vụ gồm `identities`, `directory_employee_ids`, `sso_registration_requests`, `saved_call_groups`, `user_site_assignments` và `site_change_requests`.
   - Lưu danh sách nhóm gọi cá nhân (`saved_call_groups`), mã nhân viên (`directory_employee_ids`), liên kết tài khoản SSO và yêu cầu phê duyệt.

### 1.2. Đánh giá mức độ cần thiết của từng nhóm API trên Backend

Phần 2 liệt kê các API App và Postman được hướng dẫn trong tài liệu này. Sáu API Android v1 trước đó có hướng dẫn riêng. Danh sách route đang chạy có thể kiểm tra tại `/openapi.json` của backend. [API v1 cho Android](TAI_LIEU_API_V1_CHO_APP.md) · [API v2 đa site](#app-v2) · [backend/main.py](../backend/main.py)

| Nhóm route | Số lượng | Tình trạng & Đánh giá cần thiết khi đã đọc/ghi DB trực tiếp |
| --- | --- | --- |
| **1. Nội bộ Web SSO (`/api/auth/*`) & Cổng quản trị (`/api/admin/*`)** | Xem OpenAPI | Dành cho Web và quản trị SmartCall. |
| **2. API dành cho App và Postman** | 20 thao tác trong bảng 2.1 | Gồm tài khoản, danh bạ, nhóm gọi, avatar, health và site. |
| **3. Nhóm Wrapper Admin Wazo cũ (`/api/wrapper/contexts`, `/api/wrapper`)** | 0 route *(đã gỡ 2 route)* | **ĐÃ GỠ BỎ** khỏi `backend/main.py` và `backend/wazo.py` (`GET /api/wrapper/contexts` trả `404`; `POST /api/wrapper` trả `403 ORIGIN_INVALID` khi thiếu `Origin` và `404` khi qua kiểm tra `Origin`). Lý do chi tiết xem mục **1.3** bên dưới. |

### 1.3. Phân tích lý do đã gỡ bỏ nhóm Wrapper Admin cũ & điểm còn dùng `wazo_admin_token`

#### A. Hai API Wrapper cũ đã được gỡ bỏ vì sao?
1. **`GET /api/wrapper/contexts`** → **Đã gỡ bỏ.** Trước đây mở để thử nghiệm kiểm tra tên `context` SIP khi cấp phát tài khoản; App người dùng cuối không cần quản trị context của tổng đài.
2. **`POST /api/wrapper`** → **Đã gỡ bỏ.** Lý do:
   - Lý do chính khiến ngày trước phải viết `/api/wrapper` mượn `wazo_admin_token` là do token user thường bị Wazo Confd trả `403` khi đọc hồ sơ và `description` (bộ phận) của đồng nghiệp (`GET /api/confd/1.1/users` / `users/{uuid}`). Nay Backend đã đọc thẳng từ **PostgreSQL `asterisk.public`** qua `/api/user`, `/api/department`, `/api/department/user`, `/api/directory/*`.
   - Các API nghiệp vụ cá nhân khác của user trên Wazo (Presence Chatd, Favorite Dird, DND/Forward Confd `users/me`, Calld, CDR) đều gọi **trực tiếp tới máy chủ Wazo bằng `X-Auth-Token` của chính user**, không cần thông qua Wrapper Admin.
   - Đã xóa sạch cả 2 route (`wrapper_contexts`, `wrapper_command`), schema (`WazoWrapperQuery`, `WazoWrapperCommand`), ngoại lệ `native_client_route` cho `/api/wrapper` trong [backend/main.py](../backend/main.py) và toàn bộ hằng/hàm wrapper (`WRAPPER_METHODS`, `WRAPPER_ALLOWED_PREFIXES`, `WRAPPER_SENSITIVE_FIELDS`, `WRAPPER_DESTRUCTIVE_CONF_RESOURCES`, `WRAPPER_FORBIDDEN_CONF_ROOTS`, `WRAPPER_BLOCKED_FRAGMENTS`, `sanitize_wrapper_payload()`, `validate_wrapper_command()`, `list_wrapper_contexts()`, `execute_wrapper()`) trong [backend/wazo.py](../backend/wazo.py). Nếu sau này phát sinh nghiệp vụ quản trị chuyên biệt (như chỉnh `description` người khác hoặc đọc CDR toàn tenant), cần thiết kế endpoint riêng có xác định chủ sở hữu và phân quyền rõ ràng thay vì mở proxy tổng quát.

#### B. Phân biệt rõ: phần nào ĐÃ BỎ hẳn `wazo_admin_token`, phần nào VẪN BẮT BUỘC phải giữ `wazo_admin_token` ở Backend?

- **Danh bạ và bộ phận.** Với `SMARTCALL_DIRECTORY_SOURCE=postgres` và nguồn khớp `SMARTCALL_WAZO_DIRECTORY_SOURCE_UUID`, backend đọc bảng Wazo trong `asterisk.public` bằng kết nối chỉ đọc. Backend vẫn xác minh user token qua Wazo Auth và kiểm tra quyền đọc nguồn qua Dird. Nguồn khác, `/api/user` lọc `presence` ở chế độ phân trang, và tra `entry_ids` có thể đi qua Dird. Ở đường đọc Dird, backend có thể dùng admin token nội bộ để bổ sung bộ phận cho đúng các UUID đã được Dird cấp quyền.
- **Nhóm gọi cá nhân và mã nhân viên.** Dữ liệu nằm trong schema `smartcall`. Nhóm gọi xác định chủ và tenant từ Wazo user token, rồi đọc hoặc ghi PostgreSQL.
- **Yêu thích, trạng thái và gọi điện.** Wazo vẫn sở hữu dấu sao theo người dùng, trạng thái hiện diện và phiên gọi. `/api/favorite/user` đọc dấu sao bằng token người gọi, rồi bổ sung dữ liệu danh bạ nếu có.
- **Đăng nhập / Đăng ký App (`/api/register/check-email`, `POST /api/register`):**
  - **Vẫn BẮT BUỘC Backend dùng `wazo_admin_token`**, KHÔNG thể thay bằng câu lệnh SQL chọc thẳng DB vì:
    1. Tạo tài khoản Wazo mới (`_create_user_with_extension`) đòi hỏi Wazo Confd + Wazo Auth đồng bộ tạo User, Auth account, Line SIP, Extension, PJSIP WebRTC Endpoint và liên kết vào Asterisk realtime — không thể chỉ `INSERT` tay vào database Asterisk.
    2. Đặt lại mật khẩu khi tài khoản đã tồn tại nhưng sai mật khẩu (`_reset_user_password`) bắt buộc gọi `POST /api/auth/0.1/users/password/reset` bằng quyền quản trị Wazo.
  - App chỉ nhận token Wazo của người dùng. Các luồng đăng ký App dùng token quản trị ngắn hạn phía backend và cố gắng thu hồi sau thao tác. Cấp tài khoản Single ID Web cũng vẫn dùng quyền quản trị Wazo phía backend.

> ⚠️ **Lưu ý cấu hình `backend/.env` sau khi đã gỡ Wrapper:**
> Ba thao tác đăng nhập/đăng ký App nằm trên `register_router` và dùng `require_register_key()` để kiểm tra `X-SmartCall-Test-Key`. Tên cấu hình backend vẫn là `SMARTCALL_WAZO_WRAPPER_TEST_KEY`. [backend/main.py](../backend/main.py#L241-L300)
> - **KHÔNG xóa trống biến `SMARTCALL_WAZO_WRAPPER_TEST_KEY`** trong `backend/.env` nếu vẫn cần chạy kiểm thử 3 API `/api/register*` của App — nếu xóa trống biến này, cả 3 endpoint `/api/register*` sẽ trả về `404 WRAPPER_DISABLED`!

---

## Phần 2. Danh sách đầy đủ & Chi tiết cách gọi các API Public cho đội App

### 2.1. Bảng tổng hợp API Public cho App & Postman

| STT | Nhóm | Method & Endpoint | Xác thực | Mục đích chính | Trạng thái khuyên dùng |
| :---: | --- | --- | --- | --- | --- |
| 1 | Hệ thống | `GET /api/health` | Không cần | Kiểm tra Backend sống | Giữ dùng |
| 2 | Ảnh đại diện | `GET /api/avatar` | Không cần | Lấy ảnh đại diện nhân sự theo email / idKnox | Giữ dùng |
| 3 | Tài khoản App | `GET /api/register/check-email` | `X-SmartCall-Test-Key` | Kiểm tra email qua query và có thể cấp token | Chỉ kiểm thử, không reset mật khẩu |
| 4 | Tài khoản App | `POST /api/register/check-email` | `X-SmartCall-Test-Key` | Kiểm tra email qua JSON body và lấy token | Chỉ kiểm thử, ưu tiên hơn bản `GET` |
| 5 | Tài khoản App | `POST /api/register` | `X-SmartCall-Test-Key` | Tạo mới hoặc cập nhật bộ phận và cấp token | Chỉ kiểm thử |
| 6 | Danh bạ App | `GET /api/user` | `X-Auth-Token` | Danh bạ phân trang / tìm kiếm (alias của `/api/directory/contacts`) | **Khuyên dùng** |
| 7 | Danh bạ App | `GET /api/department` | `X-Auth-Token` | Danh sách tên toàn bộ bộ phận (alias của `/api/directory/departments`) | **Khuyên dùng** |
| 8 | Danh bạ App | `GET /api/department/user` | `X-Auth-Token` | Toàn bộ thành viên thuộc 1 bộ phận cụ thể | **Khuyên dùng** |
| 9 | Danh bạ App | `GET /api/favorite/user` | `X-Auth-Token` | Danh sách Yêu thích của chính chủ token (đã bù thông tin từ DB/Dird) | **Khuyên dùng** |
| 10 | Danh bạ mở rộng | `GET /api/directory/contacts` | `X-Auth-Token` | Giống `GET /api/user` (đường dẫn đầy đủ) | Tương thích Web |
| 11 | Danh bạ mở rộng | `GET /api/directory/departments` | `X-Auth-Token` | Giống `GET /api/department` (đường dẫn đầy đủ) | Tương thích Web |
| 12 | Danh bạ mở rộng | `GET /api/directory/members` | `X-Auth-Token` | Tra cứu hồ sơ mới nhất theo lô `ids` (UUID) hoặc `entry_ids` | **Khuyên dùng** (khi hiển thị nhóm gọi / lịch sử) |
| 13 | Nhóm gọi | `GET /api/call-groups` | `X-Auth-Token` | Lấy danh sách nhóm gọi đã lưu của user | **Khuyên dùng** |
| 14 | Nhóm gọi | `POST /api/call-groups` | `X-Auth-Token` | Tạo nhóm gọi mới trong PostgreSQL `smartcall` | **Khuyên dùng** |
| 15 | Nhóm gọi | `PUT /api/call-groups/{group}` | `X-Auth-Token` | Cập nhật tên/thành viên nhóm gọi | **Khuyên dùng** |
| 16 | Nhóm gọi | `DELETE /api/call-groups/{group}` | `X-Auth-Token` | Xóa nhóm gọi | **Khuyên dùng** |
| 17 | Site | `GET /api/sites` | Không cần | Lấy danh mục site để người dùng chọn site đích | **Khuyên dùng** |
| 18 | Site | `GET /api/v2/me/site` | `X-Auth-Token` | Xác định site hiện tại của chủ token | **Khuyên dùng** |
| 19 | Site | `POST /api/v2/me/site-change-requests` | `X-Auth-Token` | Gửi yêu cầu chuyển site để Admin duyệt | **Khuyên dùng** |
| 20 | Site | `GET /api/v2/me/site-change-requests/{request_id}` | `X-Auth-Token` | Theo dõi trạng thái yêu cầu của chủ token | **Khuyên dùng** |

> **Lưu ý về 2 route Wrapper cũ đã gỡ:** `GET /api/wrapper/contexts` và `POST /api/wrapper` **đã được gỡ bỏ** khỏi `backend/main.py` và `backend/wazo.py`, không còn mở trên Backend.

---

### 2.2. Quy tắc kết nối, Header, Origin & Định dạng lỗi chung

1. **Base URL:**
   - Chạy cùng máy local bằng `http://127.0.0.1:8801`. Android Emulator dùng `http://10.0.2.2:8801` nếu môi trường debug cho phép HTTP.
   - Bản triển khai dùng hostname HTTPS SmartCall do đội backend cấp. Trường `host` trong các response tài khoản là địa chỉ Wazo cho SDK và API Wazo trực tiếp.
2. **Header xác thực:**
   - Nhóm `/api/register*`: truyền `X-SmartCall-Test-Key: <SMARTCALL_WAZO_WRAPPER_TEST_KEY>`. *(Hai route `/api/wrapper*` cũ đã gỡ bỏ).*
   - Nhóm `/api/user`, `/api/department`, `/api/department/user`, `/api/favorite/user`, `/api/directory/*`, `/api/call-groups*` nhận `X-Auth-Token: <wazo_user_token>`. Lấy chuỗi token từ response đăng ký thử nghiệm hoặc một phiên Wazo user hợp lệ. ID token và access token của Single ID có phạm vi khác.
3. **Quy tắc header `Origin` (Middleware `protect_response`):**
   - Các client native (App Android/iOS, Postman, `curl`) **không cần gửi header `Origin`**. Các endpoint ghi dành cho native, gồm `POST /api/v2/me/site-change-requests` và các route đăng ký, đăng nhập v1, nhóm gọi được khai báo trong `protect_response`, chấp nhận yêu cầu không có `Origin`.
   - Tuyệt đối **không tự gắn header `Origin` giả** sai với `SMARTCALL_PUBLIC_ORIGIN`, nếu sai sẽ nhận `403`:
     ```json
     {"detail": {"code": "ORIGIN_INVALID", "message": "Origin không hợp lệ."}}
     ```
4. **3 dạng cấu trúc JSON lỗi từ Backend:**
   - **Lỗi nghiệp vụ có mã ổn định** (nhóm `/api/register*`, middleware `Origin`/Redis/IdentityConflict):
     ```json
     {"detail": {"code": "WAZO_USERNAME_EXISTS", "message": "Username đã tồn tại trên tổng đài Wazo."}}
     ```
    - **Lỗi có `detail` dạng chuỗi**, ví dụ khi không xác minh được Wazo token:
     ```json
     {"detail": "Không xác minh được phiên Wazo."}
     ```
   - **Lỗi Validate schema FastAPI/Pydantic (`422`):**
     ```json
     {"detail": [{"type": "missing", "loc": ["query", "department"], "msg": "Field required"}]}
     ```
5. **Ý nghĩa mã HTTP thường gặp:**
   - `401`: Sai `X-SmartCall-Test-Key`, thiếu `X-Auth-Token` hợp lệ, hoặc token Wazo hết hạn.
   - `403`: Tên miền email không thuộc danh sách cho phép (`SMARTCALL_ALLOWED_EMAIL_DOMAINS`), user bị khóa (`enabled=false`), khác `tenant_uuid`, không có quyền nguồn danh bạ, hoặc `Origin` không hợp lệ.
   - `404`: Route đã gỡ bỏ (`/api/wrapper/contexts`, `/api/wrapper` khi qua kiểm tra `Origin`), nhóm `/api/register*` chưa cấu hình `SMARTCALL_WAZO_WRAPPER_TEST_KEY` (`WRAPPER_DISABLED`), không có nhóm gọi thuộc chủ sở hữu, hoặc chưa có ảnh avatar.
   - `409`: Đang có luồng cấp phát khác giữ khóa Redis (`WAZO_PROVISION_BUSY`), trùng email/username trên Wazo, hoặc `SMARTCALL_WAZO_PROVISIONING_ENABLED=false`.
   - `422`: Thiếu trường bắt buộc, sai định dạng UUID, hoặc vượt giới hạn tham số (`limit`, `members`, `ids`).
   - `502` / `503` / `504`: Wazo/máy chủ ảnh/Redis/PostgreSQL đang lỗi hoặc timeout.

---

<a id="nguon-bien-app"></a>

### 2.3. Biến App cần có và lấy từ đâu

| Biến hoặc trường | Nguồn lấy | Dùng ở đâu |
| --- | --- | --- |
| `backendBase` | URL HTTPS SmartCall do đội backend cung cấp, ví dụ `https://smartcall.example.com`. Ở Postman trên máy chạy FastAPI có thể dùng `http://127.0.0.1:8801`. | Tất cả 16 thao tác trong tài liệu này. |
| `testKey` | Khóa do đội backend cấp riêng cho test, tương ứng `SMARTCALL_WAZO_WRAPPER_TEST_KEY`. | Header `X-SmartCall-Test-Key` ở ba thao tác `/api/register*`. |
| `email`, `firstname`, `lastname`, `department` khi đăng ký | Hồ sơ người dùng của App. Khi thử Postman, dùng hồ sơ test thuộc tenant và domain backend cho phép. | `email` dùng ở check-email và register. Họ và tên cần khi tạo mới. `department` tùy chọn. |
| `clientId` | App đặt mã cho client đang tạo phiên, ví dụ `smartcall-android` trong các mẫu. Giữ đúng giá trị đã dùng để cấp phiên khi SDK làm việc với token đó. | Query `client_id` ở bản GET hoặc trường JSON `client_id` ở bản POST. |
| `username`, `password` tùy chọn | `username` từ hồ sơ cấp phát nếu cần chỉ định. Bỏ trường này để backend sinh từ email. Bỏ `password` để backend dùng mật khẩu đã cấu hình cho môi trường test. | `username` chỉ có ở register. `password` có ở hai thao tác POST. |
| `wazoUserToken`, `refreshToken`, `wazoHost` | Các trường `token`, `refresh_token`, `host` khi response có `authenticated: true`, hoặc từ luồng Wazo user đã được đội backend cấp. | Gửi `token` thô bằng `X-Auth-Token` cho danh bạ và nhóm gọi. Dùng `host` và `refresh_token` cho phiên SDK Wazo. |
| `myUserUuid`, `extension` | Ở check-email đọc `user.user_uuid`, `user.extension`. Ở register đọc `user_uuid`, `extension` ngoài cùng. | Định danh tài khoản và máy lẻ trong App. |
| `departmentName` | Một chuỗi trong `GET /api/department` → `items`. | Query `department` khi lấy người dùng theo bộ phận. |
| `memberUuid` | `items[n].uuid` từ danh bạ hoặc UUID đối phương trong dữ liệu cuộc gọi. | `ids` trên `/api/directory/members` và `members` trong body nhóm gọi. |
| `sourceUuid`, `entryId` | `sourceUuid` từ `directory_source_uuid` nếu có, hoặc UUID do đội backend cung cấp cho nguồn Dird. `entryId` là ID của mục Dird trong đúng nguồn. | Khi tra `entry_ids`, phải gửi UUID nguồn. Khi chỉ tra `ids`, có thể bỏ `source`. |
| `groupId`, `avatarId` | `groupId` từ `id` sau khi tạo nhóm hoặc từ danh sách nhóm. `avatarId` là email liên hệ hoặc phần trước `@`. | `groupId` đi vào URL sửa/xóa nhóm. `avatarId` đi vào query `id` của avatar. |

Hai địa chỉ có vai trò khác nhau. `backendBase` phục vụ các route SmartCall trong bảng. `wazoHost` trong response đăng nhập chỉ dùng cho SDK và các request Wazo trực tiếp. App giữ access token và refresh token trong kho phiên của mình. Token quản trị là credential nội bộ backend.

<a id="hop-dong-api"></a>

### 2.4. Request và response theo từng API

#### 1) `GET /api/health` — Kiểm tra tình trạng Backend
- **Ví dụ:** `GET https://smartcall.example.com/api/health`.
- **Phạm vi:** Xác nhận tiến trình FastAPI đang trả lời. Để kiểm tra kết nối Wazo và PostgreSQL, chạy thêm API danh bạ và nhóm gọi với user token hợp lệ.
- **Headers:** Không cần.
- **Query / Body:** Không có.
- **Response `200 OK`:**
  ```json
  {
    "status": "ok"
  }
  ```

---

#### 2) `GET /api/avatar` — Proxy ảnh đại diện nhân sự nội bộ
- **Mục đích:** Tải ảnh đại diện từ máy chủ ảnh nội bộ về client qua HTTPS/HTTP an toàn (tránh Mixed Content và không lộ URL nội bộ).
- **Headers:** Không cần.
- **Query Params:**
  - `id` *(bắt buộc)*: Email đầy đủ hoặc phần tên trước `@` (tối đa 256 ký tự; sau khi cắt phần `@domain`, phải dài `1..128`, khác `.` và `..`, chỉ khớp `^[a-zA-Z0-9._-]+$`). Ví dụ: `test.user01@samsung.com` hoặc `test.user01`.
  - `size` *(tùy chọn, mặc định `"sm"`)*: Chỉ nhận `sm`, `md`, `lg`, `xl`, `org`.
- **Ví dụ Request:**
  ```http
  GET /api/avatar?id=test.user01@samsung.com&size=md HTTP/1.1
  ```
- **Response `200 OK`:** Khi có ảnh, trả dữ liệu nhị phân `image/*` tối đa 5 MiB và `Cache-Control: public, max-age=86400`. Kiểm tra `Content-Type` trước khi hiển thị vì backend cũng có thể chuyển tiếp JSON từ máy chủ ảnh với HTTP `200` hoặc `404`. Dùng avatar mặc định khi response không phải ảnh.
- **Lỗi thường gặp:**
  - `400`: `{"detail": "Invalid avatar id"}` hoặc `{"detail": "Invalid avatar size"}`.
  - `404`: `{"detail": "File not found"}` (nhân sự chưa có ảnh).
  - `502` / `503` / `504`: Máy chủ ảnh chưa cấu hình, lỗi định dạng, vượt quá `5 MB` hoặc timeout.

<a id="doi-duong-dan-api"></a>

##### Cách đổi đường dẫn API, ví dụ với avatar

Web hiện gọi `GET /api/v1/avatar`. Route `GET /api/avatar` vẫn hỗ trợ client cũ. Các đoạn dưới minh họa những vị trí cần xem khi đổi đường dẫn. Phương thức `GET`, query `id` và `size`, kiểu response và hàm tải ảnh giữ nguyên. Nếu chọn `/api/abc/def`, dùng đường dẫn đó ở cùng các vị trí.

1. **Backend — `backend/main.py`, decorator của `read_avatar`.** Đổi URL FastAPI đăng ký. Giữ nguyên thân `read_avatar` và code gọi máy chủ ảnh. [Route FastAPI](../backend/main.py) · [Hàm tải ảnh](../backend/avatar.py)

   ```diff
   -@avatar_router.get("/api/avatar")
   +@avatar_router.get("/api/v1/avatar")
    async def read_avatar(
   ```

2. **Backend — cùng file, điều kiện `is_cached_avatar`.** Đổi đường dẫn so sánh để response ảnh tiếp tục giữ `Cache-Control` do handler trả về. Nếu chỉ đổi decorator, API mới vẫn có thể trả ảnh nhưng middleware sẽ ghi đè cache thành `no-store`. [Middleware](../backend/main.py)

   ```diff
    is_cached_avatar = (
        request.method == "GET"
   -    and request.url.path == "/api/avatar"
   +    and request.url.path == "/api/v1/avatar"
        and response.status_code in (200, 404)
        and "cache-control" in response.headers
    )
   ```

3. **Web — `frontend/src/utils/avatar.js`, hàm `buildAvatarUrl()`.** Đổi URL trả về và cập nhật comment của hàm. Các màn hình dùng `UserAvatar` lấy URL từ đây. [buildAvatarUrl()](../frontend/src/utils/avatar.js)

   ```diff
   -  return `/api/avatar?id=${encodeURIComponent(knoxId)}&size=${encodeURIComponent(safeSize)}`
   +  return `/api/v1/avatar?id=${encodeURIComponent(knoxId)}&size=${encodeURIComponent(safeSize)}`
   ```

4. **Android — chỗ tạo URL ảnh trong dự án App.** Nếu dùng mẫu Java trong tài liệu này, đổi tham số đường dẫn trong `SmartCallHttp.avatar()`. `id` vẫn lấy từ email hoặc idKnox, còn `size` là kích thước App muốn hiển thị. [Mẫu Android Java](#android-java)

   ```java
   HttpURLConnection connection = open(
           "GET", "/api/v1/avatar", "image/*", null, null, "id", id, "size", size);
   ```

5. **Postman và tài liệu.** Sửa URL của request ảnh đã lưu. Giữ nguyên `backend_base` và tên các query param. Khi triển khai URL mới, cập nhật bảng API, ví dụ Java và kịch bản Postman trong tài liệu này cùng tài liệu Postman riêng. [Kịch bản Postman](#postman) · [Tài liệu Postman](SMARTCALL_API_POSTMAN.md)

   ```http
   GET {{backend_base}}/api/v1/avatar?id={{test_email}}&size=md
   ```

6. **Test — `backend/tests/test_avatar.py`.** Đổi URL trong các lời gọi `self.client.get(...)`. Chạy lại các ca ảnh hợp lệ, thiếu ảnh, sai đầu vào và kiểm tra cache. [Test avatar](../backend/tests/test_avatar.py)

   ```python
   res = await self.client.get(
       "/api/v1/avatar", params={"id": "person.demo@samsung.com", "size": "XL"}
   )
   ```

Vite đang chuyển tiếp các request có prefix `/api`, nên `/api/v1/avatar` và `/api/abc/def` dùng được với cấu hình hiện tại. Nếu chọn URL ngoài `/api`, ví dụ `/abc/def`, hãy thêm quy tắc chuyển tiếp ở Vite và kiểm tra reverse proxy của môi trường triển khai nếu có. [Cấu hình proxy Vite](../frontend/vite.config.js)

Với API khác, ghép `APIRouter(prefix=...)` với đường dẫn trong decorator để xác định URL đầy đủ. Kiểm tra cả middleware so khớp URL. Với các thao tác ghi của `register` và `call-groups`, cập nhật danh sách `native_client_route` nếu đổi URL, nếu không Android hoặc Postman gọi không có `Origin` có thể nhận `403 ORIGIN_INVALID`. [Router và middleware](../backend/main.py)

Nếu vẫn có phiên bản App gọi URL cũ, có thể đăng ký cả hai đường dẫn vào cùng handler trong giai đoạn chuyển đổi. Với avatar, điều kiện cache cần nhận cả hai đường dẫn.

---

#### 3) `GET /api/register/check-email` và `POST /api/register/check-email` — Kiểm tra email & đăng nhập lấy token nếu đã có tài khoản
- Hai biến thể check-email chạy riêng với phê duyệt Single ID Web. HTTP `200` chỉ xác nhận API xử lý xong. App phải xem cả `exists` lẫn `authenticated`.

| Thao tác | Khi email tồn tại và mật khẩu hiệu lực bị Wazo từ chối |
| --- | --- |
| `GET /api/register/check-email?email=test.user01%40samsung.com&client_id=smartcall-android` | Giữ mật khẩu. Trả `200`, `exists: true`, `authenticated: false`, `reason: "WAZO_CREDENTIALS_REQUIRED"` và token rỗng. |
| `POST /api/register/check-email` với body dưới đây | Luồng thử nghiệm có thể reset một lần rồi đăng nhập lại. Nếu đăng nhập thành công, trả token. Nếu Wazo vẫn từ chối hoặc có lỗi, App xử lý mã HTTP và `detail`. |

- **Khuyến nghị:** App nên dùng **`POST /api/register/check-email`** (tránh đưa email lên query URL log).
- **Headers:**
  - `X-SmartCall-Test-Key: <wrapper_test_key>` *(bắt buộc)*
  - `Content-Type: application/json` *(với `POST`)*
- **Đầu vào cho `GET /api/register/check-email` (Query Params):**
  - `email` *(bắt buộc, `3..256` ký tự)*: Ví dụ `test.user01@samsung.com` (domain phải nằm trong `SMARTCALL_ALLOWED_EMAIL_DOMAINS`).
  - `client_id` *(tùy chọn, mặc định `"smartcall-app"`, `3..100` ký tự, regex `^[a-zA-Z0-9_-]+$`)*: Mã định danh ứng dụng gọi lên Wazo Auth.
- **Đầu vào cho `POST /api/register/check-email` (JSON Body):**
  ```json
  {
    "email": "test.user01@samsung.com",
    "client_id": "smartcall-android"
  }
  ```
  - `email` *(bắt buộc)*: `3..256` ký tự.
  - `password` *(tùy chọn, mặc định `null`)*: Nếu bỏ qua/`null`, backend dùng `SMARTCALL_WAZO_DEFAULT_PASSWORD`.
  - `client_id` *(tùy chọn, mặc định `"smartcall-app"`)*: Chuỗi `^[a-zA-Z0-9_-]+$`.
  - *Lưu ý:* Schema đặt `extra="forbid"`, gửi thêm trường lạ sẽ trả `422`.
- **Response `200 OK` (Trường hợp 1 — Email CHƯA tồn tại trên Wazo):**
  ```json
  {
    "exists": false,
    "email": "test.user01@samsung.com",
    "authenticated": false,
    "reason": "",
    "token": "",
    "refresh_token": "",
    "host": "https://wazo.example.com:9443",
    "tenant_uuid": "a1b2c3d4-0000-0000-0000-000000000001",
    "user": null
  }
  ```
- **Response `200 OK` (Trường hợp 2 — Email ĐÃ tồn tại & đăng nhập thành công):**
  ```json
  {
    "exists": true,
    "email": "test.user01@samsung.com",
    "authenticated": true,
    "reason": "",
    "token": "11111111-2222-3333-4444-555555555555",
    "refresh_token": "66666666-7777-8888-9999-aaaaaaaaaaaa",
    "host": "https://wazo.example.com:9443",
    "tenant_uuid": "a1b2c3d4-0000-0000-0000-000000000001",
    "user": {
      "user_uuid": "99999999-aaaa-bbbb-cccc-dddddddddddd",
      "username": "test.user01",
      "email": "test.user01@samsung.com",
      "firstname": "Nguyen Van",
      "lastname": "A",
      "department": "AI Transformation Part",
      "description": "AI Transformation Part",
      "extension": "1024",
      "enabled": true,
      "host": "https://wazo.example.com:9443",
      "tenant_uuid": "a1b2c3d4-0000-0000-0000-000000000001"
    }
  }
  ```
- **Trường hợp tài khoản đã tồn tại nhưng đang bị khóa (`enabled=false`):** Vẫn trả HTTP `200`, nhưng `"exists": true`, `"authenticated": false`, `"reason": "WAZO_USER_DISABLED"`, `"token": ""`.
- Thiếu username hiệu lực có thể trả `200` với `authenticated: false` và `reason: "WAZO_USERNAME_MISSING"`. Không gọi đăng ký để xử lý hai trường hợp này. Khi đăng nhập thành công, `check-email` trả UUID trong `user.user_uuid`, còn `register` trả `user_uuid` ở cấp gốc.
- **Điều hướng trong App.** Chỉ chuyển sang register khi `exists=false`. Nếu `exists=true` và `authenticated=true`, dùng token trả về. Với bản GET trả `WAZO_CREDENTIALS_REQUIRED`, dừng luồng GET. Chỉ dùng bản POST nếu ca kiểm thử cho phép reset. Gọi check-email nhiều lần có thể cấp nhiều phiên Wazo.

Ví dụ trường hợp **GET** thấy tài khoản nhưng chưa xác thực được. Đoạn dưới rút gọn hồ sơ `user` để minh họa phần App cần đọc.

```json
{
  "exists": true,
  "email": "test.user01@samsung.com",
  "authenticated": false,
  "reason": "WAZO_CREDENTIALS_REQUIRED",
  "token": "",
  "refresh_token": "",
  "host": "https://wazo.example.com:9443",
  "tenant_uuid": "a1b2c3d4-0000-0000-0000-000000000001",
  "user": {
    "user_uuid": "99999999-aaaa-bbbb-cccc-dddddddddddd",
    "extension": "1024",
    "enabled": true
  }
}
```

---

#### 4) `POST /api/register` — Tạo tài khoản Wazo mới hoặc đăng nhập tài khoản hiện có theo Email
- **Mục đích:**
  - Nếu **email chưa tồn tại**: Tạo đồng bộ User + Auth + Line + Extension trống + SIP WebRTC endpoint trên Wazo, ghi bộ phận (`department` → `description`) và đăng nhập trả về `token`, `refresh_token`, `extension`.
  - Nếu **email đã tồn tại**: Giữ nguyên số máy lẻ cũ, đồng bộ cập nhật `description` (nếu có truyền `department` khác rỗng), tự reset mật khẩu nếu sai rồi đăng nhập trả `token` luôn (không báo lỗi trùng `409`).
- **Headers:**
  - `X-SmartCall-Test-Key: <wrapper_test_key>` *(bắt buộc)*
  - `Content-Type: application/json`
- **Request Body JSON:**
  ```json
  {
    "firstname": "Nguyen Van",
    "lastname": "A",
    "username": "test.user01",
    "email": "test.user01@samsung.com",
    "department": "AI Transformation Part",
    "client_id": "smartcall-android"
  }
  ```
  - `email` *(bắt buộc, `3..256` ký tự)*.
  - `firstname`, `lastname` *(bắt buộc khác rỗng khi tạo tài khoản mới; tối đa 128 ký tự. Nếu email đã có sẵn trên Wazo thì có thể bỏ trống)*.
  - `username` *(tùy chọn)*: Nếu không truyền, backend tự sinh từ phần trước `@` của `email`. Nếu truyền phải khớp `[a-z0-9][a-z0-9._+-]{0,255}`, không kết thúc bằng `.` và không chứa `..`.
  - `department` *(tùy chọn, tối đa 256 ký tự)*: Lưu vào `description` trên Wazo để đồng bộ bộ phận danh bạ.
  - `password` *(tùy chọn)*: Mặc định dùng `SMARTCALL_WAZO_DEFAULT_PASSWORD`.
  - `client_id` *(tùy chọn, mặc định `"smartcall-app"`)*.
- **Response `200 OK` (ví dụ vừa tạo mới):**
  ```json
  {
    "created": true,
    "exists": false,
    "authenticated": true,
    "reason": "",
    "user_uuid": "99999999-aaaa-bbbb-cccc-dddddddddddd",
    "username": "test.user01",
    "email": "test.user01@samsung.com",
    "firstname": "Nguyen Van",
    "lastname": "A",
    "department": "AI Transformation Part",
    "description": "AI Transformation Part",
    "extension": "1025",
    "enabled": true,
    "host": "https://wazo.example.com:9443",
    "tenant_uuid": "a1b2c3d4-0000-0000-0000-000000000001",
    "token": "11111111-2222-3333-4444-555555555555",
    "refresh_token": "66666666-7777-8888-9999-aaaaaaaaaaaa"
  }
  ```
  Với tài khoản đã tồn tại, response vẫn là `200` và cùng cấu trúc cấp gốc. Hai cờ đổi thành `"created": false`, `"exists": true`. Trường `exists` thể hiện tài khoản đã tồn tại **trước request**. Vì vậy `created: true, exists: false` là kết quả tạo mới thành công.
- **Lỗi thường gặp:** `403 EMAIL_NOT_ALLOWED`, `403 WAZO_USER_UNAVAILABLE`, `409 WAZO_DISABLED`, `409 WAZO_PROVISION_BUSY`, `409 WAZO_USERNAME_EXISTS`, `409 WAZO_EMAIL_CONFLICT`, `409 WAZO_EMAIL_OTHER_TENANT`, `422 REGISTER_NAME_INVALID` / `REGISTER_USERNAME_INVALID`.

---

#### 5) `GET /api/user` *(alias `GET /api/directory/contacts`)* — Danh bạ phân trang & Tìm kiếm có phạm vi
- **Mục đích:** Lấy danh bạ đồng nghiệp trong tenant (tự động loại bỏ chính tài khoản đang gọi API). Đọc từ **PostgreSQL `asterisk.public`** (khi `SMARTCALL_DIRECTORY_SOURCE=postgres`) hoặc **Wazo Dird** (`dird`).
- **Headers:** `X-Auth-Token: <wazo_user_token>` *(bắt buộc)*
- **Hai chế độ gọi trên cùng endpoint:**

`GET /api/directory/contacts?limit=50&offset=0` là alias, nhận cùng header và query, trả cùng cấu trúc như ví dụ `/api/user` bên dưới.

##### Chế độ A — Duyệt phân trang / Lọc tổng quát (KHÔNG truyền `field`)
- **Query Params:**
  - `offset` *(mặc định `0`, `0..10000`)*
  - `limit` *(mặc định `30`, `1..50`)*
  - `term` *(tùy chọn, tối đa 160 ký tự)*: Tìm không dấu tiếng Việt trên tên, máy lẻ, email, mã nhân viên, bộ phận.
  - `department` *(tùy chọn, tối đa 160 ký tự)*: Lọc theo đúng tên bộ phận; truyền `__unassigned__` để lọc người chưa có bộ phận (`department_state == "empty"`).
  - `presence` *(tùy chọn)*: Chỉ nhận `"online"` hoặc `"offline"` (chú ý: khi truyền `presence` ở chế độ này, backend gọi thêm Wazo Chatd và nạp danh sách từ Dird).
  - `source` *(tùy chọn, UUID)*: Nên bỏ trống để backend tự chọn nguồn mặc định của tenant.
  - `refresh` *(tùy chọn, `false` | `true`)*: Ép làm mới snapshot (giới hạn cooldown 30 giây/lượt).
- **Ví dụ Request:**
  ```http
  GET /api/user?limit=50&offset=0 HTTP/1.1
  X-Auth-Token: 11111111-2222-3333-4444-555555555555
  ```
- **Response `200 OK`:**
  ```json
  {
    "items": [
      {
        "id": "22222222-aaaa-bbbb-cccc-111111111111",
        "uuid": "22222222-aaaa-bbbb-cccc-111111111111",
        "firstname": "Tran Van",
        "lastname": "B",
        "name": "Tran Van B",
        "number": "1002",
        "email": "tran.b@samsung.com",
        "employee_id": "00001234",
        "description": "AI Transformation Part",
        "department": "AI Transformation Part",
        "department_state": "confirmed",
        "source": "wazo_user",
        "directory_source_uuid": "4f8c1d2e-9a3b-4c5d-8e7f-112233445566"
      }
    ],
    "total": 120,
    "offset": 0,
    "notice": "",
    "fetched_at": "2026-12-02T11:00:00+00:00",
    "refresh_state": "updated"
  }
  ```
  - **Cách đọc trang tiếp theo:** Khi `offset + items.length < total`, gọi tiếp với `offset = offset + items.length` cho tới khi `items` rỗng hoặc đủ `total`.
  - **Lưu ý kiểu dữ liệu:** Luôn đọc `number` và `employee_id` ở dạng **`string`** để không mất các số `0` đứng đầu (ví dụ `"00001234"`). Trường `directory_source_uuid` xuất hiện khi dữ liệu lấy từ PostgreSQL.

##### Chế độ B — Tìm kiếm theo trường cụ thể (CÓ truyền `field`)
- **Query Params:**
  - `field`: Chỉ nhận `"name"`, `"extension"`, `"employee_id"`, `"email"`, `"department"`.
  - `term` *(cho `name`, `extension`, `employee_id`, `email`)*:
    - Với `field=extension`: `term` phải là **đúng 4 hoặc 5 chữ số ASCII** (ví dụ `1002`). Nếu ngắn hơn/chứa chữ cái, trả về `{"items": [], "limited": false}` ngay sau khi kiểm tra quyền.
    - Với `field=name`, `employee_id`, `email`: `term` phải **từ 2 ký tự trở lên**.
  - `department` *(cho `field=department`)*: Tên bộ phận cần lọc (hoặc `__unassigned__`).
- **Ví dụ Request:**
  ```http
  GET /api/user?field=extension&term=1002 HTTP/1.1
  X-Auth-Token: 11111111-2222-3333-4444-555555555555
  ```
- **Response `200 OK`:**
  ```json
  {
    "items": [{"uuid": "22222222-aaaa-bbbb-cccc-111111111111", "name": "Tran Van B", "number": "1002"}],
    "limited": false,
    "notice": "",
    "fetched_at": "2026-12-02T11:00:00+00:00",
    "refresh_state": "cached"
  }
  ```
  *(Tìm theo `name`/`extension`/`employee_id`/`email` tối đa 50 kết quả, nếu còn nhiều hơn thì `"limited": true`; riêng `field=department` trả không giới hạn 50).*

---

#### 6) `GET /api/department` *(alias `GET /api/directory/departments`)* — Danh sách bộ phận
- **Ví dụ:** `GET /api/department` hoặc `GET /api/directory/departments` với `X-Auth-Token`. Hai URL trả cùng cấu trúc.
- **Mục đích:** Lấy danh sách tên toàn bộ bộ phận đã chuẩn hóa (gộp trùng hoa/thường) và sắp xếp theo bảng chữ cái.
- **Headers:** `X-Auth-Token: <wazo_user_token>` *(bắt buộc)*
- **Query Params:** `source` *(tùy chọn, UUID)*, `refresh` *(tùy chọn, `false` | `true`)*.
- **Response `200 OK`:**
  ```json
  {
    "items": [
      "AI Transformation Part",
      "Backend Platform Group",
      "QA Automation Part"
    ],
    "has_unassigned": true,
    "notice": "",
    "fetched_at": "2026-12-02T11:00:00+00:00",
    "refresh_state": "cached"
  }
  ```
  - `has_unassigned`: Nếu `true`, có nhân sự chưa khai báo bộ phận (`department="__unassigned__"`).

---

#### 7) `GET /api/department/user` — Toàn bộ thành viên trong một bộ phận
- **Mục đích:** Trả về toàn bộ liên hệ thuộc đúng một bộ phận mà không bị giới hạn 50 người/trang (loại bỏ chính tài khoản gọi API).
- **Headers:** `X-Auth-Token: <wazo_user_token>` *(bắt buộc)*
- **Query Params:**
  - `department` *(bắt buộc, `1..160` ký tự, không được chỉ toàn khoảng trắng)*: Tên bộ phận lấy từ `GET /api/department`, hoặc `"__unassigned__"` nếu `has_unassigned=true`.
  - `source` *(tùy chọn, UUID)*, `refresh` *(tùy chọn, `false` | `true`)*.
- **Ví dụ Request:**
  ```http
  GET /api/department/user?department=AI%20Transformation%20Part HTTP/1.1
  X-Auth-Token: 11111111-2222-3333-4444-555555555555
  ```
- **Response `200 OK`:**
  ```json
  {
    "items": [
      {
        "id": "22222222-aaaa-bbbb-cccc-111111111111",
        "uuid": "22222222-aaaa-bbbb-cccc-111111111111",
        "firstname": "Tran Van",
        "lastname": "B",
        "name": "Tran Van B",
        "number": "1002",
        "email": "tran.b@samsung.com",
        "employee_id": "00001234",
        "description": "AI Transformation Part",
        "department": "AI Transformation Part",
        "department_state": "confirmed",
        "source": "wazo_user",
        "directory_source_uuid": "4f8c1d2e-9a3b-4c5d-8e7f-112233445566"
      }
    ],
    "limited": false,
    "notice": "",
    "fetched_at": "2026-12-02T11:00:00+00:00",
    "refresh_state": "cached"
  }
  ```
- **Lỗi thường gặp:** `422` nếu thiếu `department` hoặc chỉ gửi dấu cách `"   "`.

---

#### 8) `GET /api/favorite/user` — Danh sách Yêu thích của chủ Token
- **Mục đích:** Đọc danh sách liên hệ Yêu thích từ Wazo Dird của chính chủ `X-Auth-Token`, đồng thời tự động tra bù các trường còn thiếu (`number`, `email`, `department`, `employee_id`, `uuid`) từ nguồn danh bạ (PostgreSQL hoặc Dird).
- **Headers:** `X-Auth-Token: <wazo_user_token>` *(bắt buộc)*
- **Query Params:** Không cần.
- **Ví dụ:** `GET /api/favorite/user` với `X-Auth-Token: <wazo_user_token>` và không có body.
- **Response `200 OK`:**
  ```json
  {
    "items": [
      {
        "id": "entry-1",
        "uuid": "22222222-aaaa-bbbb-cccc-111111111111",
        "name": "Tran Van B",
        "number": "1002",
        "email": "tran.b@samsung.com",
        "employee_id": "00001234",
        "description": "AI Transformation Part",
        "department": "AI Transformation Part",
        "department_state": "confirmed",
        "source": "wazo_user"
      }
    ]
  }
  ```
  - Nếu chưa gắn sao, trả `{"items": []}`. Nếu không tra bù được, các trường của mục có thể vẫn rỗng. Với mục thiếu `uuid`, dùng cặp `source` và `id` do Dird trả để nhận diện mục.
  - Để thêm hoặc bỏ sao, chuyển request sang **host Wazo**. Gọi `PUT` hoặc `DELETE /api/dird/0.1/directories/favorites/{source}/{entryId}` với cùng `X-Auth-Token`, không có body. `source` là tên nguồn chứa bản ghi, còn `entryId` là ID mục Dird trong nguồn đó. Nếu dữ liệu đến từ PostgreSQL, phân giải đúng mục Dird trước khi ghi. Dùng `source` và `id` của mục Dird đã xác minh thay cho UUID nguồn hoặc UUID người dùng. Khi Wazo xác nhận thành công, đọc lại `/api/favorite/user` trên SmartCall.

---

#### 9) `GET /api/directory/members` — Tra cứu hồ sơ mới nhất theo lô UUID / `entry_ids`
- **Mục đích:** Khi App đã lưu danh sách `members: [uuid1, uuid2]` trong nhóm gọi hoặc nhận danh sách UUID từ lịch sử cuộc gọi, gọi endpoint này để lấy lại tên, số máy lẻ, email, mã nhân viên và bộ phận mới nhất trong 1 request.
- **Headers:** `X-Auth-Token: <wazo_user_token>` *(bắt buộc)*
- **Query Params:**
  - `ids` *(lặp nhiều lần, tối đa 100 UUID)*: Ví dụ `?ids=uuid1&ids=uuid2`. Có thể **bỏ `source`** khi chỉ truyền `ids`.
   - `entry_ids` *(lặp nhiều lần, tối đa 100 mục)*: ID mục Dird từ 1 đến 160 ký tự; **bắt buộc truyền kèm `source=<source_uuid>`** (thiếu `source` → trả `422`).
  - `source` *(tùy chọn, UUID)*: Bắt buộc khi có `entry_ids`.
- **Ví dụ Request:**
  ```http
  GET /api/directory/members?ids=22222222-aaaa-bbbb-cccc-111111111111&ids=33333333-aaaa-bbbb-cccc-111111111111 HTTP/1.1
  X-Auth-Token: 11111111-2222-3333-4444-555555555555
  ```
- **Response `200 OK`:**
  ```json
  {
    "items": [
      {
        "id": "22222222-aaaa-bbbb-cccc-111111111111",
        "uuid": "22222222-aaaa-bbbb-cccc-111111111111",
        "firstname": "Tran Van",
        "lastname": "B",
        "name": "Tran Van B",
        "number": "1002",
        "email": "tran.b@samsung.com",
        "employee_id": "00001234",
        "description": "AI Transformation Part",
        "department": "AI Transformation Part",
        "department_state": "confirmed",
        "source": "wazo_user",
        "directory_source_uuid": "4f8c1d2e-9a3b-4c5d-8e7f-112233445566"
      }
    ]
  }
  ```

---

#### 10) `/api/call-groups*` — CRUD Nhóm gọi cá nhân (PostgreSQL `smartcall.saved_call_groups`)

Tất cả 4 thao tác đều xác định chủ sở hữu (`owner`) và `tenant` trực tiếp từ `X-Auth-Token` trên server. App lấy UUID thành viên từ danh bạ. Endpoint lưu cấu hình nhóm cá nhân. Để hiển thị hồ sơ hiện tại, dùng `/api/directory/members`. Để thực hiện cuộc gọi, dùng SDK hoặc API thoại Wazo tương ứng.

| Method & Path | Headers | Body JSON | Response `200 OK` |
| --- | --- | --- | --- |
| `GET /api/call-groups` | `X-Auth-Token` | Không có | `{"items": [...]}`. Mỗi item có cùng cấu trúc với nhóm được trả về sau khi tạo hoặc sửa. Khi chưa có nhóm, `items` là mảng rỗng. |
| `POST /api/call-groups` | `X-Auth-Token`<br>`Content-Type: application/json` | JSON tạo nhóm bên dưới | Trả `id`, `name`, `members` ở cấp gốc |
| `PUT /api/call-groups/{group}` | `X-Auth-Token`<br>`Content-Type: application/json` | Cùng cấu trúc POST, ví dụ đổi `name` thành `"Nhóm trực chiều"` | Cùng cấu trúc POST, `id` là của nhóm vừa sửa |
| `DELETE /api/call-groups/{group}` | `X-Auth-Token` | Không có | `{"deleted": true}` |

Ví dụ body gửi lên `POST /api/call-groups`. Hai UUID lấy từ trường `items[n].uuid` của danh bạ.

```json
{
  "name": "Nhóm trực ca",
  "members": [
    "22222222-aaaa-bbbb-cccc-111111111111",
    "33333333-aaaa-bbbb-cccc-111111111111"
  ]
}
```

Ví dụ response `200`. Dùng `id` trả về để gọi `PUT /api/call-groups/790c8031-6eeb-4cbd-b488-39be0bc9bd20` hoặc `DELETE` cùng URL.

```json
{
  "id": "790c8031-6eeb-4cbd-b488-39be0bc9bd20",
  "name": "Nhóm trực ca",
  "members": [
    "22222222-aaaa-bbbb-cccc-111111111111",
    "33333333-aaaa-bbbb-cccc-111111111111"
  ]
}
```

`GET /api/call-groups` bọc các object nhóm như trên trong `items`. `PUT` dùng cùng body như `POST` và trả `name` sau khi đổi. `DELETE` trả `{"deleted": true}`.

- **Ràng buộc dữ liệu:**
  - `name`: `1..100` ký tự (tự gộp khoảng trắng thừa; rỗng → `422`).
  - `members`: Mảng `2..100` UUID hợp lệ. Server tự lọc trùng và loại bỏ UUID của chính người tạo; sau khi lọc phải còn **ít nhất 2 đồng nghiệp khác nhau** (nếu < 2 → `422`: `"Chọn ít nhất hai đồng nghiệp khác nhau."`).
  - `{group}` trên URL `PUT` / `DELETE` phải đúng định dạng UUID (`422`), nếu không tồn tại hoặc thuộc về người khác → `404` (`"Không tìm thấy nhóm gọi."`).

---

<a id="app-v2"></a>

#### Android v2 — Đăng nhập và danh bạ theo site

Android đang chạy trên tenant cũ tiếp tục dùng [sáu API v1](TAI_LIEU_API_V1_CHO_APP.md). Khi chuyển Android sang V1/V3, dùng nhóm URL dưới đây. Khóa site `v1` là khu vực, còn `/api/v1` là phiên bản API.

| API | Header | Dữ liệu gửi và kết quả |
| --- | --- | --- |
| `GET /api/v2/sites` | — | Trả danh sách `items` và `default_site`. Dùng `items[].key` để gửi trường `site` hoặc `to_site`. |
| `GET /api/v2/register/check-email` | `X-SmartCall-Test-Key` | Query `email`, `site` tùy chọn. Trả `exists`, `authenticated`, `reason` và thông tin site. |
| `POST /api/v2/register/check-email` | `X-SmartCall-Test-Key` | JSON gồm `email`, `site` tùy chọn, kèm các trường ở phần 3. |
| `POST /api/v2/login` | `X-SmartCall-Test-Key` | JSON ví dụ `{"email":"an.nguyen@example.com","site":"v3"}`. Khi đăng nhập thành công lấy `token` và `site` ở cấp gốc. |
| `POST /api/v2/register` | `X-SmartCall-Test-Key` | JSON ví dụ `{"email":"an.nguyen@example.com","firstname":"An","lastname":"Nguyễn Văn","site":"v3"}`. Đọc `exists` để phân biệt tài khoản đã có và tài khoản vừa tạo. |
| `GET /api/v2/users` | `X-Auth-Token` | Cùng tham số và cấu trúc phân trang với `GET /api/user`. |
| `GET /api/v2/search?keyword=10003` | `X-Auth-Token` | Trả `status`, `count`, `query`, `data` theo tenant và quyền đọc nguồn nội bộ. |
| `GET /api/v2/favorite/user` | `X-Auth-Token` | Trả `status`, `count`, `data` gồm các liên hệ yêu thích của chủ token. |

Nếu user thuộc site khác site đã chọn, check-email và login trả `authenticated: false`, `reason: "SITE_CHANGE_REQUIRED"`, `site` hiện tại và `requested_site`. Register từ chối bằng `409 SITE_CHANGE_REQUIRED`. Muốn gửi yêu cầu từ app, đăng nhập đúng site nguồn trước để lấy token. Ảnh đại diện vẫn dùng `GET /api/v1/avatar`.

<a id="chuyen-site-app"></a>

#### 11) `GET /api/v2/me/site` — Đọc site đang đăng nhập

- **Headers:** `X-Auth-Token: <wazo_user_token>`. Lấy trường `token` từ phiên đăng nhập App thành công, ví dụ response của `POST /api/v2/login`.
- **Query / Body:** Không có. Backend xác minh token và lấy site từ tenant của phiên.
- **Response `200 OK`:**

  ```json
  {"site":{"key":"v1","label":"V1","extension_digits":5}}
  ```

- `key` dùng để đối chiếu với `items[].key` của `GET /api/sites`. `label` dùng để hiển thị. `extension_digits` là số chữ số máy lẻ cấu hình cho site hiện tại.

#### 12) `POST /api/v2/me/site-change-requests` — Gửi yêu cầu chuyển site

- **Headers:** `X-Auth-Token: <wazo_user_token>`, `Content-Type: application/json`.
- **Body:**

  ```json
  {"to_site":"v3","reason":"Chuyển nơi làm việc"}
  ```

- `to_site` là `items[].key` từ `GET /api/sites`, khác `site.key` hiện tại. `reason` có thể bỏ qua, tối đa 500 ký tự. Backend lấy user, site nguồn và hồ sơ từ phiên đã xác thực và tổng đài.
- **Response `200 OK`:**

  ```json
  {
    "created": true,
    "request": {
      "id": "90568446-faf6-41d4-9bff-cd2e821fe921",
      "from_site": "v1",
      "from_site_label": "V1",
      "to_site": "v3",
      "to_site_label": "V3",
      "status": "pending",
      "created_at": "2026-12-03T08:00:00+00:00",
      "updated_at": "2026-12-03T08:00:00+00:00"
    }
  }
  ```

- Lưu `request.id` để tra cứu sau. Nếu cùng tuyến còn đang chờ, gửi lại trả cùng ID và `created: false`. Yêu cầu xuất hiện trong tab **Chuyển site** của Admin. User tiếp tục dùng site hiện tại trong lúc chờ. Với `SITE_CHANGE_REQUIRED` khi đăng nhập site đích, dùng token còn hợp lệ ở site nguồn để gửi yêu cầu.

#### 13) `GET /api/v2/me/site-change-requests/{request_id}` — Theo dõi trạng thái

- **Headers:** `X-Auth-Token: <wazo_user_token>`. **Path:** `request_id` là UUID lấy từ `request.id` ở bước trên. Không cần body.
- **Ví dụ:** `GET /api/v2/me/site-change-requests/90568446-faf6-41d4-9bff-cd2e821fe921`.
- **Response `200 OK`:** Trả `{"request": {...}}` với cùng các trường `id`, `from_site`, `from_site_label`, `to_site`, `to_site_label`, `status`, `created_at`, `updated_at` như phần 12.

  | `request.status` | Cách hiển thị |
  | --- | --- |
  | `pending` | Đang chờ Admin duyệt |
  | `rejected` | Admin đã từ chối |
  | `migration_partial` | Đang hoàn tất cấp tài khoản site đích. Trong bước này, token cũ có thể đã mất hiệu lực. |
  | `approved` | Đã chuyển site. Đọc bằng token mới sau khi đăng nhập site đích. |

- Khi token site cũ trả `401`, đăng nhập lại. Sau khi được chuyển, đăng nhập site đích rồi dùng token mới với cùng `request_id`, vì tài khoản cũ có thể đã bị thu hồi.

| HTTP | Trường hợp cần xử lý |
| --- | --- |
| `400` · `SITE_INVALID` | Site đích không hợp lệ. Nạp lại danh mục từ `GET /api/sites`. |
| `401` / `403` | Token thiếu, hết hiệu lực hoặc tenant của token ngoài cấu hình. |
| `404` · `SITE_CHANGE_NOT_FOUND` | ID không tồn tại hoặc không thuộc tài khoản của token. |
| `404` · `SITE_ASSIGNMENT_NOT_FOUND` | Tài khoản nguồn không còn hoạt động. |
| `409` · `SITE_ALREADY_ASSIGNED`, `SITE_CHANGE_CONFLICT`, `SITE_CHANGE_BUSY` | Chọn site khác hoặc đọc lại site/trạng thái trước khi thử lại. |
| `409` · `SITE_CHANGE_EMAIL_REQUIRED` | Tài khoản chưa có email xác thực chính trên tổng đài. |
| `422` | Body hoặc UUID sai định dạng. |

#### 14) Ghi chú về 2 endpoint Wrapper cũ (`GET /api/wrapper/contexts`, `POST /api/wrapper` — ĐÃ GỠ BỎ)
- Hai endpoint này **đã được gỡ bỏ hoàn toàn** khỏi [backend/main.py](../backend/main.py) và [backend/wazo.py](../backend/wazo.py) (không còn mở trên Backend; `GET /api/wrapper/contexts` trả `404`, `POST /api/wrapper` trả `403 ORIGIN_INVALID` nếu thiếu `Origin` hoặc `404` khi qua kiểm tra `Origin`).
- Đội App sử dụng trực tiếp bộ API danh bạ `/api/user`, `/api/department`, `/api/department/user`, `/api/directory/members` thay thế cho các thao tác đọc hồ sơ/bộ phận trước đây.

---

<a id="postman"></a>

## Phần 3. Hướng dẫn test từng bước trên Postman

### 3.1. Chuẩn bị Postman (làm 1 lần duy nhất)

1. Dùng **Postman Desktop** để gọi localhost hoặc mạng nội bộ. Với HTTPS nội bộ, giữ xác minh TLS và nạp CA do IT cung cấp trong **Settings → Certificates** nếu máy chưa tin cậy CA.
2. **Import bộ file có sẵn trong repo (tùy chọn để chạy nhanh hơn):**
   - Collection: [SmartCall_Open_Endpoints.postman_collection.json](postman/SmartCall_Open_Endpoints.postman_collection.json)
   - Environment: [SmartCall_Local.postman_environment.json](postman/SmartCall_Local.postman_environment.json)
   - Collection cũ vẫn có thể còn các request wrapper (đã gỡ khỏi backend và không còn hoạt động). Chạy từng request theo kịch bản 10 bước bên dưới để kiểm chứng luồng App; nếu dùng runner, bỏ chọn các request wrapper và các thao tác ghi không nằm trong ca test.
3. Chọn environment test và cung cấp các biến sau. Chỉ lưu test key và token trong giá trị cục bộ rồi xóa sau khi test. Khi tài liệu được chia sẻ, để các giá trị này trống.

| Tên biến | Giá trị ví dụ | Cách lấy / Mục đích |
| --- | --- | --- |
| `backend_base` | `http://127.0.0.1:8801` | URL gốc Backend FastAPI (hoặc URL HTTPS server test) |
| `wrapper_test_key` | *(chuỗi bí mật)* | Giá trị `SMARTCALL_WAZO_WRAPPER_TEST_KEY` trong `backend/.env` |
| `test_email` | `postman.test01@samsung.com` | Email hợp lệ thuộc `SMARTCALL_ALLOWED_EMAIL_DOMAINS` |
| `test_department` | *(để trống ban đầu)* | Tự điền sau khi chạy Bước 5 (`GET /api/department`) |
| `wazo_user_token` | *(để trống ban đầu)* | Tự động lưu ở Bước 2 hoặc Bước 3 (`token`) |
| `user_uuid` | *(để trống ban đầu)* | Tự động lưu ở Bước 2 hoặc Bước 3 |
| `member_a` | *(để trống ban đầu)* | UUID đồng nghiệp 1 lấy từ Bước 4 (`GET /api/user`) |
| `member_b` | *(để trống ban đầu)* | UUID đồng nghiệp 2 lấy từ Bước 4 (`GET /api/user`) |
| `group_id` | *(để trống ban đầu)* | UUID nhóm gọi lấy từ Bước 9 (`POST /api/call-groups`) |
| `source_uuid` | *(để trống, chỉ dùng nếu test `entry_ids`)* | Lấy từ `directory_source_uuid` ở Bước 4 nếu nguồn SQL trả trường này. Nếu không, hỏi đội backend UUID nguồn Dird chứa mục cần tra. |

> **Lưu ý Postman Header:** Đảm bảo Postman **không tự gửi header `Origin` giả** ở các bước `POST` / `PUT` / `DELETE` (hoặc nếu bật gửi `Origin` thủ công thì phải khớp chính xác `SMARTCALL_PUBLIC_ORIGIN`).

---

### 3.2. Kịch bản Test tuần tự 10 bước trên Postman

#### Bước 1 — Kiểm tra Backend sống (`GET /api/health`)
- **URL:** `GET {{backend_base}}/api/health`
- **Headers / Body:** Không cần.
- **Kỳ vọng:** `200 OK` → `{"status": "ok"}`.

#### Bước 2 — Kiểm tra Email trước khi đăng nhập (`POST /api/register/check-email`)
- **URL:** `POST {{backend_base}}/api/register/check-email`
- **Headers:** `X-SmartCall-Test-Key: {{wrapper_test_key}}`, `Content-Type: application/json`
- **Body (`raw → JSON`):**
  ```json
  {
    "email": "{{test_email}}",
    "client_id": "postman-lab"
  }
  ```
- **Tab Scripts → Post-response** *(dán vào để tự lưu `wazo_user_token` nếu email đã tồn tại)*:
  ```javascript
   pm.environment.unset("wazo_user_token")
   pm.environment.unset("user_uuid")
   if (pm.response.code === 200) {
     const data = pm.response.json()
     if (data.authenticated === true && data.token && data.user?.user_uuid) {
       pm.environment.set("wazo_user_token", data.token)
       pm.environment.set("user_uuid", data.user.user_uuid)
     }
   }
  ```
- **Kỳ vọng:**
  - Chưa có email: `exists: false`, `token: ""` → chuyển sang **Bước 3**.
  - Đã có email: `exists: true`, `authenticated: true`, có `token` và `user.extension` → đã sẵn sàng nhảy thẳng **Bước 4** (hoặc vẫn test tiếp **Bước 3** để xác minh đồng bộ bộ phận).

#### Bước 3 — Đăng ký mới hoặc Cập nhật bộ phận + Lấy Token (`POST /api/register`)
- **URL:** `POST {{backend_base}}/api/register`
- **Headers:** `X-SmartCall-Test-Key: {{wrapper_test_key}}`, `Content-Type: application/json`
- **Body (`raw → JSON`):**
  ```json
  {
    "firstname": "Postman",
    "lastname": "User 01",
    "email": "{{test_email}}",
    "department": "AI Transformation Part",
    "client_id": "postman-lab"
  }
  ```
- **Tab Scripts → Post-response:**
  ```javascript
   pm.environment.unset("wazo_user_token")
   pm.environment.unset("user_uuid")
   const data = pm.response.json()
   pm.test("HTTP 200 và có token Wazo", function checkRegisteredSession() {
     pm.response.to.have.status(200)
     pm.expect(data.authenticated).to.eql(true)
     pm.expect(data.token).to.be.a("string").and.not.empty
   })
   if (pm.response.code === 200 && data.authenticated === true && data.token && data.user_uuid) {
     pm.environment.set("wazo_user_token", data.token)
     pm.environment.set("user_uuid", data.user_uuid)
   }
  ```

#### Bước 4 — Lấy Danh bạ trang đầu & 2 UUID đồng nghiệp (`GET /api/user`)
- **URL:** `GET {{backend_base}}/api/user?limit=50&offset=0`
- **Headers:** `X-Auth-Token: {{wazo_user_token}}`
- **Tab Scripts → Post-response:** *(tự lưu 2 UUID đầu tiên khác mình vào `member_a`, `member_b` và `source_uuid`)*:
  ```javascript
  const data = pm.response.json();
  pm.test("HTTP 200 & trả danh sách items", () => {
    pm.response.to.have.status(200);
    pm.expect(data.items).to.be.an("array");
  });
  if (data.items.length >= 2) {
    pm.environment.set("member_a", data.items[0].uuid);
    pm.environment.set("member_b", data.items[1].uuid);
    if (data.items[0].directory_source_uuid) {
      pm.environment.set("source_uuid", data.items[0].directory_source_uuid);
    }
  }
  ```
- **Test thêm trường tìm kiếm nhanh:**
  - `GET {{backend_base}}/api/user?field=extension&term=1002` *(đủ 4-5 số)*
  - `GET {{backend_base}}/api/user?field=name&term=an` *(>= 2 ký tự)*
  - `GET {{backend_base}}/api/user?presence=online&limit=20&offset=0` *(lọc trạng thái online)*

#### Bước 5 — Lấy Danh sách Bộ phận (`GET /api/department`)
- **URL:** `GET {{backend_base}}/api/department`
- **Headers:** `X-Auth-Token: {{wazo_user_token}}`
- **Tab Scripts → Post-response:**
  ```javascript
  const data = pm.response.json();
  pm.test("HTTP 200 & có items bộ phận", () => {
    pm.response.to.have.status(200);
    pm.expect(data.items).to.be.an("array");
  });
  if (data.items.length > 0) {
    pm.environment.set("test_department", data.items[0]);
  }
  ```

#### Bước 6 — Lấy toàn bộ nhân sự thuộc 1 Bộ phận (`GET /api/department/user`)
- **URL:** `GET {{backend_base}}/api/department/user?department={{test_department}}`
- **Headers:** `X-Auth-Token: {{wazo_user_token}}`
- **Test lỗi kỳ vọng:** Gửi `?department=%20%20%20` → phải trả HTTP `422`.
- **Test người chưa phân bộ phận** *(nếu Bước 5 có `has_unassigned: true`)*: `?department=__unassigned__`.

#### Bước 7 — Lấy Danh sách Yêu thích (`GET /api/favorite/user`)
- **URL:** `GET {{backend_base}}/api/favorite/user`
- **Headers:** `X-Auth-Token: {{wazo_user_token}}`
- **Kỳ vọng:** `200 OK`, trả `{"items": [...]}`. Nếu chưa có liên hệ yêu thích nào, `items` là mảng rỗng `[]`.

#### Bước 8 — Kiểm tra Proxy Ảnh đại diện (`GET /api/avatar`)
- **URL:** `GET {{backend_base}}/api/avatar?id={{test_email}}&size=md`
- **Headers:** Không cần.
- **Kỳ vọng:** Nếu máy chủ có ảnh, `200 OK` với `Content-Type: image/*` và có ảnh trong Preview. Nếu chưa có ảnh, kiểm tra `404` hoặc phản hồi JSON của máy chủ ảnh. Thử `size=invalid` để kiểm tra `400`.

#### Bước 9 — Kiểm tra CRUD Nhóm gọi & Tra cứu thành viên (`/api/call-groups` & `/api/directory/members`)
1. **Tạo nhóm mới:** `POST {{backend_base}}/api/call-groups`
   - **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Content-Type: application/json`
   - **Body:**
     ```json
     {
       "name": "Nhom Test Postman",
       "members": ["{{member_a}}", "{{member_b}}"]
     }
     ```
   - **Tab Scripts → Post-response:**
     ```javascript
     const data = pm.response.json();
     if (data.id) pm.environment.set("group_id", data.id);
     ```
2. **Xem danh sách nhóm:** `GET {{backend_base}}/api/call-groups` (Header `X-Auth-Token`) → thấy nhóm vừa tạo.
3. **Tra cứu thông tin thành viên nhóm:** `GET {{backend_base}}/api/directory/members?ids={{member_a}}&ids={{member_b}}` (Header `X-Auth-Token`) → trả về đủ thông tin mới nhất của 2 đồng nghiệp mà không cần `source`.
4. **Sửa tên nhóm:** `PUT {{backend_base}}/api/call-groups/{{group_id}}` với Body:
   ```json
   {
     "name": "Nhom Test Postman (Updated)",
     "members": ["{{member_a}}", "{{member_b}}"]
   }
   ```
5. **Xóa nhóm:** `DELETE {{backend_base}}/api/call-groups/{{group_id}}` → `200 OK` `{"deleted": true}`. Bấm **Send** lần 2 → phải trả `404`.

#### Bước 10 — Test các trường hợp bảo mật & sai đầu vào *(khuyến nghị)*
- Bỏ header `X-Auth-Token` khi gọi `GET /api/user` hoặc `GET /api/call-groups` → `401`.
- Dùng token sai / hết hạn → `401`.
- Gọi `POST /api/register/check-email` với `email` ngoài miền cho phép (vd `user@gmail.com`) → `403 EMAIL_NOT_ALLOWED`.
- Gọi `POST /api/call-groups` chỉ có 1 UUID trong `members` (hoặc trùng UUID bản thân) → `422`.
- Với tài khoản test đã có mật khẩu khác cấu hình, chạy **GET** check-email với `email`, `client_id` và test key. Kỳ vọng `200` cùng `exists: true`, `authenticated: false`, `reason: "WAZO_CREDENTIALS_REQUIRED"` và token rỗng.
- Trước mỗi lần đổi tài khoản, xóa giá trị `wazo_user_token` đã lưu để request danh bạ sau đó không chạy bằng tài khoản thử trước. [Biến môi trường Postman](https://learning.postman.com/docs/use/send-requests/variables/environment-variables/)

<a id="android-java"></a>

### 3.3. Test luồng chuyển site trên Postman

1. Đăng nhập tài khoản test ở V1 bằng `POST {{backend_base}}/api/v2/login` với `"site": "v1"`; lưu trường `token` thành `wazo_user_token`. Gửi `GET {{backend_base}}/api/v2/me/site` với header `X-Auth-Token: {{wazo_user_token}}`, kiểm tra `site.key = v1`.
2. Gửi `POST {{backend_base}}/api/v2/me/site-change-requests` với cùng header, `Content-Type: application/json` và body `{"to_site":"v3","reason":"Kiểm thử chuyển site"}`. Trong tab **Scripts → Post-response**, lưu ID bằng `pm.environment.set('site_change_request_id', pm.response.json().request.id)`.
3. Gửi `GET {{backend_base}}/api/v2/me/site-change-requests/{{site_change_request_id}}` với token V1. Kiểm tra `request.status = pending`. Gửi lại POST cùng tuyến để kiểm tra trả cùng ID và `created: false`.
4. Dùng token của tài khoản test khác với cùng ID để kiểm tra `404 SITE_CHANGE_NOT_FOUND`. Sau đó dùng Admin duyệt yêu cầu trên tenant test, đăng nhập V3 và dùng token V3 mới đọc lại cùng ID. Kết quả mong đợi là `approved` khi tổng đài đã tạo xong tài khoản đích. Duyệt trên Admin sẽ xóa tài khoản và dữ liệu SmartCall ở site nguồn theo luồng chuyển site.

## Phần 4. Mẫu tích hợp Android Java

### 4.1. Thiết lập và helper HTTP

Mẫu dùng `HttpURLConnection`, `android.net.Uri` và `org.json` của Android. Thêm quyền `INTERNET` dưới thẻ `<manifest>` trong `AndroidManifest.xml`. Gọi các phương thức dưới đây từ executor hoặc luồng nền do App quản lý. Chuyển kết quả về luồng UI để cập nhật màn hình. Với môi trường công ty, dùng HTTPS và cấu hình CA theo chính sách thiết bị. [Android Developers về kết nối mạng](https://developer.android.com/develop/connectivity/network-ops/connecting)

```xml
<uses-permission android:name="android.permission.INTERNET" />
```

`SmartCallHttp.java` thực hiện request tới **SmartCall**, mã hóa query UTF-8 và đọc ba kiểu lỗi `detail` hiện có. Các tham số query được truyền theo cặp tên và giá trị để dùng được cả `ids` hoặc `entry_ids` lặp.

```java
import android.net.Uri;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

public final class SmartCallHttp {
    private final Uri backendBase;

    // Nhận URL SmartCall theo môi trường, ví dụ https://smartcall.example.com.
    public SmartCallHttp(String backendBase) {
        this.backendBase = Uri.parse(backendBase);
    }

    // Mở kết nối đến một route SmartCall và mã hóa từng tham số query trước khi gửi.
    private HttpURLConnection open(
            String method, String route, String accept, String wazoToken, String testKey,
            String... queryPairs) throws IOException {
        if (queryPairs.length % 2 != 0) {
            throw new IllegalArgumentException("Query phải gồm từng cặp tên và giá trị");
        }
        Uri.Builder url = backendBase.buildUpon();
        for (String segment : route.split("/")) {
            if (!segment.isEmpty()) {
                url.appendPath(segment);
            }
        }
        for (int index = 0; index < queryPairs.length; index += 2) {
            String value = queryPairs[index + 1];
            if (value != null) {
                url.appendQueryParameter(queryPairs[index], value);
            }
        }

        HttpURLConnection connection =
                (HttpURLConnection) new URL(url.build().toString()).openConnection();
        // Chỉ gửi credential đến host đã cấu hình, kể cả khi server trả HTTP redirect.
        connection.setInstanceFollowRedirects(false);
        connection.setRequestMethod(method);
        connection.setConnectTimeout(10000);
        connection.setReadTimeout(15000);
        connection.setRequestProperty("Accept", accept);
        if (wazoToken != null) {
            connection.setRequestProperty("X-Auth-Token", wazoToken);
        }
        if (testKey != null) {
            connection.setRequestProperty("X-SmartCall-Test-Key", testKey);
        }
        return connection;
    }

    // Đọc dữ liệu từ stream và đóng stream sau khi hoàn tất.
    private static byte[] readBytes(InputStream stream) throws IOException {
        if (stream == null) {
            return new byte[0];
        }
        try (InputStream input = stream; ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[4096];
            int count;
            while ((count = input.read(buffer)) != -1) {
                output.write(buffer, 0, count);
            }
            return output.toByteArray();
        }
    }

    // Đọc lỗi JSON có mã, lỗi dạng chuỗi và lỗi validation mà không ghi payload vào log.
    private static ApiError readError(HttpURLConnection connection, int status) throws IOException {
        String errorBody = new String(
                readBytes(connection.getErrorStream()), StandardCharsets.UTF_8);
        String code = "";
        String message = "SmartCall trả HTTP " + status;
        try {
            Object detail = new JSONObject(errorBody).opt("detail");
            if (detail instanceof JSONObject) {
                JSONObject error = (JSONObject) detail;
                code = error.optString("code", "");
                message = error.optString("message", message);
            } else if (detail instanceof String) {
                message = (String) detail;
            } else if (detail instanceof JSONArray) {
                message = "Dữ liệu gửi lên SmartCall chưa hợp lệ.";
            }
        } catch (JSONException ignored) {
            // Proxy có thể trả lỗi không phải JSON, giữ thông báo theo mã HTTP.
        }
        return new ApiError(status, code, message);
    }

    // Gửi body khi route yêu cầu và trả đối tượng JSON của response thành công.
    public JSONObject json(
            String method, String route, String wazoToken, String testKey, JSONObject body,
            String... queryPairs) throws IOException, JSONException {
        HttpURLConnection connection = open(
                method, route, "application/json", wazoToken, testKey, queryPairs);
        try {
            if (body != null) {
                byte[] payload = body.toString().getBytes(StandardCharsets.UTF_8);
                connection.setDoOutput(true);
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                connection.setFixedLengthStreamingMode(payload.length);
                try (OutputStream output = connection.getOutputStream()) {
                    output.write(payload);
                }
            }
            int status = connection.getResponseCode();
            if (status < 200 || status >= 300) {
                throw readError(connection, status);
            }
            return new JSONObject(new String(
                    readBytes(connection.getInputStream()), StandardCharsets.UTF_8));
        } finally {
            connection.disconnect();
        }
    }

    // Tải ảnh và trả null khi người này chưa có ảnh hoặc server trả JSON thay cho ảnh.
    public byte[] avatar(String id, String size) throws IOException {
        HttpURLConnection connection = open(
                "GET", "/api/avatar", "image/*", null, null, "id", id, "size", size);
        try {
            int status = connection.getResponseCode();
            if (status == 404) {
                return null;
            }
            if (status < 200 || status >= 300) {
                throw readError(connection, status);
            }
            String contentType = connection.getContentType();
            if (contentType == null || !contentType.startsWith("image/")) {
                return null;
            }
            return readBytes(connection.getInputStream());
        } finally {
            connection.disconnect();
        }
    }

    // Giữ mã HTTP và mã nghiệp vụ để màn hình có thể phân biệt từng lỗi.
    public static final class ApiError extends IOException {
        public final int status;
        public final String code;

        // Tạo lỗi từ response HTTP đã đọc, không lưu raw body.
        public ApiError(int status, String code, String message) {
            super(message);
            this.status = status;
            this.code = code;
        }
    }
}
```

### 4.2. Luồng đăng nhập hoặc tạo tài khoản thử nghiệm

`SmartCallAccount.java` nhận email, họ tên và bộ phận từ hồ sơ test. App truyền `testKey` qua cấu hình của phiên kiểm thử, không nhúng khóa vào APK phát hành. Mẫu dùng `POST check-email` và bỏ trường `password` để backend dùng cấu hình test. Khi email chưa có tài khoản, mẫu dùng cùng email và `client_id` để gọi register. Nếu API đã trả token cho tài khoản có sẵn, mẫu kết thúc ở bước đó.

```java
import java.io.IOException;
import org.json.JSONException;
import org.json.JSONObject;

public final class SmartCallAccount {
    // Gom thông tin từ hai kiểu response để các màn hình App chỉ cần một kiểu phiên.
    public static final class Session {
        public final String token;
        public final String refreshToken;
        public final String wazoHost;
        public final String userUuid;
        public final String extension;

        // Lấy token ở cấp gốc, lấy UUID và máy lẻ từ cấp chứa hồ sơ tương ứng.
        Session(JSONObject response, JSONObject user) throws JSONException, IOException {
            this.token = response.getString("token");
            this.refreshToken = response.optString("refresh_token", "");
            this.wazoHost = response.getString("host");
            this.userUuid = user.getString("user_uuid");
            this.extension = user.optString("extension", "");
            if (token.isEmpty() || userUuid.isEmpty()) {
                throw new IOException("SmartCall chưa trả đủ thông tin phiên Wazo");
            }
        }
    }

    // Đăng nhập thử bằng email trên tenant test. Chỉ tạo tài khoản khi Wazo chưa có email đó.
    public static Session loginOrCreateForTest(
            SmartCallHttp api, String testKey, String clientId, String email,
            String firstname, String lastname, String department)
            throws IOException, JSONException {
        JSONObject check = api.json(
                "POST", "/api/register/check-email", null, testKey,
                new JSONObject().put("email", email).put("client_id", clientId));

        if (check.getBoolean("exists")) {
            if (!check.optBoolean("authenticated")) {
                throw new IOException("Chưa cấp được phiên Wazo: " + check.optString("reason"));
            }
            return new Session(check, check.getJSONObject("user"));
        }

        JSONObject request = new JSONObject()
                .put("email", email)
                .put("firstname", firstname)
                .put("lastname", lastname)
                .put("client_id", clientId);
        if (department != null && !department.trim().isEmpty()) {
            request.put("department", department);
        }
        JSONObject registered = api.json("POST", "/api/register", null, testKey, request);
        if (!registered.optBoolean("authenticated")) {
            throw new IOException("Đăng ký chưa cấp được phiên Wazo");
        }
        return new Session(registered, registered);
    }
}
```

Ví dụ gọi trên luồng nền. `testKey` và `email` do môi trường test cung cấp. Sau lời gọi này, `token` là giá trị thực sẽ dùng cho các API tiếp theo.

```java
SmartCallHttp api = new SmartCallHttp("https://smartcall.example.com");
SmartCallAccount.Session session = SmartCallAccount.loginOrCreateForTest(
        api, testKey, "smartcall-android", email, "An", "Nguyễn", "Nhóm trực ca");
String token = session.token;
```

Ví dụ nếu email đã tồn tại, `session.userUuid` đến từ `check.user.user_uuid`. Nếu vừa tạo tài khoản, `session.userUuid` đến từ `registered.user_uuid`. App chỉ hiển thị màn hình đã đăng nhập sau khi hàm trả `Session` hợp lệ. Nếu bắt `ApiError`, dùng `status` và `code` để xử lý lỗi theo bảng ở phần 2.2.

### 4.3. Gọi từng API từ Java

Trong bảng dưới, `api` là `SmartCallHttp`, `token` là `session.token`, `testKey` là khóa môi trường test. Với `json(method, route, token, testKey, body, ...)`, dùng `null` cho header hoặc body mà route không yêu cầu. Các biến `emailBody`, `registrationBody`, `memberA`, `memberB`, `groupBody` và `groupId` lấy từ các ví dụ ngay sau bảng.

| API | Lời gọi Java mẫu | Đọc kết quả |
| --- | --- | --- |
| `GET /api/health` | `api.json("GET", "/api/health", null, null, null)` | `result.getString("status")` bằng `"ok"`. |
| `GET /api/avatar` | `api.avatar(contactEmail, "sm")` | `byte[]` để hiển thị ảnh, `null` để dùng ảnh mặc định. |
| `GET /api/register/check-email` | `api.json("GET", "/api/register/check-email", null, testKey, null, "email", email, "client_id", clientId)` | Đọc `exists`, `authenticated`, `reason`. Nếu thành công, token ở cấp gốc và hồ sơ trong `user`. |
| `POST /api/register/check-email` | `api.json("POST", "/api/register/check-email", null, testKey, emailBody)` | Cùng cấu trúc bản GET. Nếu chưa có, `user` là JSON `null`. |
| `POST /api/register` | `api.json("POST", "/api/register", null, testKey, registrationBody)` | Đọc `created`, `authenticated`, `token`, `refresh_token`, `user_uuid`, `extension`. |
| `GET /api/user` | `api.json("GET", "/api/user", token, null, null, "limit", "50", "offset", "0")` | `items` là mảng liên hệ. Đọc `total` và `offset` để tải trang sau. |
| `GET /api/department` | `api.json("GET", "/api/department", token, null, null)` | `items` là mảng chuỗi. `has_unassigned` cho biết có thể chọn nhóm chưa phân bộ phận. |
| `GET /api/department/user` | `api.json("GET", "/api/department/user", token, null, null, "department", departmentName)` | `items` là mảng liên hệ của bộ phận. |
| `GET /api/favorite/user` | `api.json("GET", "/api/favorite/user", token, null, null)` | `items` là các mục sao của chính chủ token. |
| `GET /api/directory/contacts` | `api.json("GET", "/api/directory/contacts", token, null, null, "field", "extension", "term", "1002")` | Alias của `/api/user`. Mẫu này dùng chế độ theo trường, kết quả gồm `items` và `limited`. |
| `GET /api/directory/departments` | `api.json("GET", "/api/directory/departments", token, null, null)` | Alias của `/api/department`. |
| `GET /api/directory/members` | `api.json("GET", "/api/directory/members", token, null, null, "ids", memberA, "ids", memberB)` | Đọc `items` và ghép lại bằng `uuid`. Có thể thiếu mục đã xóa hoặc ngoài quyền truy cập. |
| `GET /api/call-groups` | `api.json("GET", "/api/call-groups", token, null, null)` | Mỗi phần tử `items` có `id`, `name`, `members`. |
| `POST /api/call-groups` | `api.json("POST", "/api/call-groups", token, null, groupBody)` | Lấy `result.getString("id")` để sửa hoặc xóa. |
| `PUT /api/call-groups/{group}` | `api.json("PUT", "/api/call-groups/" + groupId, token, null, updatedGroupBody)` | Trả thông tin nhóm đã lưu, gồm `id`, `name`, `members`. |
| `DELETE /api/call-groups/{group}` | `api.json("DELETE", "/api/call-groups/" + groupId, token, null, null)` | Khi thành công, `result.getBoolean("deleted")` bằng `true`. |

**Luồng site trên Android.** Dùng helper `SmartCallHttp` trên luồng nền. `token` lấy từ phiên đang đăng nhập, còn `selectedSiteKey` là khóa người dùng chọn từ `GET /api/sites`. Lưu `requestId` cùng tài khoản đang dùng để đọc lại sau khi đăng nhập site đích.

```java
JSONObject site = api.json("GET", "/api/v2/me/site", token, null, null)
        .getJSONObject("site");
String currentSite = site.getString("key");

// Chỉ gửi khi người dùng đã chọn site khác currentSite và xác nhận.
JSONObject body = new JSONObject()
        .put("to_site", selectedSiteKey)
        .put("reason", "Chuyển nơi làm việc");
JSONObject response = api.json("POST", "/api/v2/me/site-change-requests", token, null, body);
String requestId = response.getJSONObject("request").getString("id");

// Dùng token mới nếu người dùng đã đăng nhập lại tại site đích.
JSONObject tracked = api.json(
        "GET", "/api/v2/me/site-change-requests/" + requestId, token, null, null);
String status = tracked.getJSONObject("request").getString("status");
```

**Body tài khoản**. Đặt `email`, `clientId` theo [bảng nguồn biến](#nguon-bien-app).

```java
JSONObject emailBody = new JSONObject()
        .put("email", email)
        .put("client_id", clientId);
JSONObject registrationBody = new JSONObject()
        .put("email", email)
        .put("firstname", "An")
        .put("lastname", "Nguyễn")
        .put("department", "Nhóm trực ca")
        .put("client_id", clientId);
```

**Lấy dữ liệu cho dropdown và trang sau**. Ví dụ dưới giả định có ít nhất một bộ phận. Trong App, nếu `items` rỗng thì để dropdown rỗng hoặc hiển thị trạng thái không có dữ liệu.

```java
JSONObject departments = api.json("GET", "/api/department", token, null, null);
JSONArray names = departments.getJSONArray("items");
String departmentName = names.getString(0);
JSONObject membersInDepartment = api.json(
        "GET", "/api/department/user", token, null, null, "department", departmentName);

JSONObject firstPage = api.json(
        "GET", "/api/user", token, null, null, "limit", "50", "offset", "0");
int offset = firstPage.getInt("offset");
int pageSize = firstPage.getJSONArray("items").length();
int nextOffset = offset + pageSize;
if (pageSize > 0 && nextOffset < firstPage.getInt("total") && nextOffset <= 10000) {
    JSONObject nextPage = api.json(
            "GET", "/api/user", token, null, null,
            "limit", "50", "offset", String.valueOf(nextOffset));
}
```

Nếu cần tra theo ID mục Dird, gửi `sourceUuid` và `entryId` của **cùng nguồn**, ví dụ `api.json("GET", "/api/directory/members", token, null, null, "source", sourceUuid, "entry_ids", entryId)`.

**Tạo, sửa và xóa nhóm kiểm thử**. `memberA` và `memberB` là hai UUID khác nhau được người dùng chọn từ `items[n].uuid`. Đoạn dưới minh họa cả ba thao tác ghi, khi làm màn hình thật chỉ gọi thao tác tương ứng với nút người dùng bấm.

```java
JSONArray selectedMembers = new JSONArray().put(memberA).put(memberB);
JSONObject groupBody = new JSONObject()
        .put("name", "Nhóm trực ca").put("members", selectedMembers);
JSONObject created = api.json("POST", "/api/call-groups", token, null, groupBody);
String groupId = created.getString("id");
JSONObject updatedGroupBody = new JSONObject()
        .put("name", "Nhóm trực chiều").put("members", selectedMembers);
JSONObject updated = api.json(
        "PUT", "/api/call-groups/" + groupId, token, null, updatedGroupBody);
JSONObject deleted = api.json(
        "DELETE", "/api/call-groups/" + groupId, token, null, null);
```
