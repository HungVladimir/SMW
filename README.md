# SmartCall Web

Ứng dụng Web dùng Vue và Wazo cho thoại, gọi nhóm và danh bạ. Backend FastAPI xác thực Single ID, quản lý phiên qua Redis và lưu liên kết tài khoản Wazo trong PostgreSQL. Nhánh phát triển của bản này là codex/refactor-architecture.

## Chạy frontend

Dùng Node theo phiên bản khai báo trong frontend/package.json. Tại thư mục gốc dự án:

~~~powershell
npm --prefix frontend ci
if (!(Test-Path frontend/.env)) { Copy-Item frontend/.env.example frontend/.env }
npm run dev
~~~

Đặt VITE_WAZO_HOST theo môi trường. Vite mặc định phục vụ Web tại http://localhost:8800 và chuyển request /api sang backend tại cổng 8801.

## Chạy backend cho Single ID

Cần Python và một Redis hỗ trợ GETDEL. Tạo môi trường Python một lần và giữ cấu hình hiện có khi cập nhật code.

~~~powershell
python -m venv backend/.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend/requirements.lock.txt
if (!(Test-Path backend/.env)) { Copy-Item backend/.env.example backend/.env }
.\backend\.venv\Scripts\python.exe -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8801
~~~

Điền cấu hình IdP, Redis và Wazo cho môi trường của bạn theo danh sách biến trong backend/.env.example. Origin Web và callback đăng ký với IdP phải khớp môi trường đang chạy. Mở Web trên origin đó rồi chọn đăng nhập Single ID.

## API danh bạ cho Web và App

Bốn URL ngắn dùng chung cho Postman, Android và Web gồm `GET /api/user`, `GET /api/department`, `GET /api/department/user` và `GET /api/favorite/user`. Xem cách truyền token, lấy từng trang và chọn nguồn Dird hoặc PostgreSQL. [Hướng dẫn và ví dụ tích hợp](doc/SMARTCALL_API_POSTMAN.md#bốn-api-danh-bạ-cho-app-và-web)

Gửi token Wazo của người đăng nhập trong header X-Auth-Token. App có thể bỏ source để backend lấy nguồn Wazo đầu tiên trong profile Dird của người đó. Khi chỉ định source, backend kiểm tra quyền đọc nguồn đó.

~~~http
GET /api/directory/contacts?term=nguyen%20an&limit=30&offset=0
X-Auth-Token: <WAZO_USER_TOKEN>
~~~

Route trả items, total, offset và có thể kèm notice về dữ liệu bộ phận. Các trường chung mỗi liên hệ gồm uuid, name, number, email, employee_id, department và department_state. Giữ number và employee_id dưới dạng chuỗi để bảo toàn số 0 đầu. department_state gồm confirmed, empty và unknown.

- Bỏ field để tìm cùng lúc theo tên, máy lẻ, email, mã nhân viên và bộ phận. Có thể gửi thêm department hoặc presence (online/offline). limit mặc định là 30, tối đa 50.
- GET /api/directory/departments dùng cùng header, source là tùy chọn và trả items, has_unassigned và notice.
- App gọi host HTTPS đã triển khai SmartCall. Trong môi trường dev trên máy tính, có thể gọi FastAPI ở cổng 8801.

## Test API Android trên Postman

Luồng Android bắt đầu bằng `POST /api/v1/auth`. Gửi payload từ launcher đã xác thực và dùng token trả về cho danh bạ, tìm kiếm và Yêu thích.
Xem [tài liệu API Android](doc/TAI_LIEU_API_PUBLIC_CHO_APP.md#3-test-trên-postman) và [Postman Collection](doc/postman/SmartCall_Open_Endpoints.postman_collection.json).

## Single ID cho trang Admin (Cách 1)

Cổng `/admin` xác thực hoàn toàn bằng Single ID (đã gỡ form và biến đăng nhập mật khẩu cũ). Khi mở `/admin`, trình duyệt tự kiểm tra phiên qua `GET /api/admin/me`; nếu chưa đăng nhập (`401 ADMIN_SINGLE_ID_REQUIRED`) hệ thống tự chuyển hướng tới `/api/admin/sso/login` để xác thực với IdP.

Để cấp Super Admin ban đầu từ `backend/.env`, khai báo địa chỉ email công ty hoặc phần tên tài khoản trước `@` (khi `SMARTCALL_ALLOWED_EMAIL_DOMAINS` chỉ cấu hình một domain), cách nhau bằng dấu phẩy:

```env
SMARTCALL_SUPER_ADMIN_EMAILS=admin1,admin2@example.test
```

Khởi động lại backend để tạo/nâng cấp bảng `smartcall.admin_users` (`email`, `role`, `grant_id`, `created_by`, `created_at`; tự xóa dòng `enabled = FALSE` cũ trước khi bỏ cột `enabled`, đồng thời bỏ qua các email vừa thu hồi đó trong lượt nâng cấp) và tự thêm các email chưa tồn tại từ `SMARTCALL_SUPER_ADMIN_EMAILS` với vai trò `super_admin` **khi bảng chưa có bất kỳ `super_admin` nào**. Khi đã có `super_admin` khác trong DB, xóa tài khoản `.env` qua giao diện sẽ được giữ nguyên sau khi khởi động lại (nếu xóa hết hoặc thu hồi `super_admin` ở bản cũ, nhớ gỡ email đó khỏi `SMARTCALL_SUPER_ADMIN_EMAILS`).

Khi đăng nhập IdP quay lại `/api/auth/callback`, `OidcClient.build_profile()` (`backend/oidc.py`) cho phép bỏ qua claim `email_verified` bị thiếu khi `SMARTCALL_IDP_REQUIRE_VERIFIED_EMAIL=false` (còn giá trị tường minh `email_verified: false` trong ID token vẫn bị chặn `403 EMAIL_NOT_VERIFIED`); sau khi qua xác thực ID token, cổng Admin đối chiếu trực tiếp `email` với bảng `smartcall.admin_users` mà không cần cột `subject`. Nếu không có tên trong bảng hoặc `grant_id` phiên không còn khớp, hệ thống từ chối truy cập với `ADMIN_ACCESS_DENIED`.

Khi đã vào bảng điều khiển với vai trò `super_admin`, mở tab **Quản lý Admin** để:

- Thêm tài khoản `admin` hoặc `super_admin` theo email hoặc tên tài khoản trước `@`.
- Xóa trực tiếp tài khoản khỏi `smartcall.admin_users` (`DELETE /api/admin/accounts/{email}`); hệ thống chặn tự xóa chính mình và chặn xóa `super_admin` cuối cùng, đồng thời từ chối phiên cũ ngay ở request kế tiếp.

### Cấp quyền trực tiếp trong PostgreSQL (tùy chọn)

Khi cần thêm thủ công trong DBeaver, chèn trực tiếp email viết thường vào `smartcall.admin_users` (thay `smartcall` nếu `SMARTCALL_PG_SCHEMA` dùng tên khác):

```sql
INSERT INTO smartcall.admin_users (email, role, created_by)
VALUES (LOWER('admin@example.test'), 'super_admin', CURRENT_USER)
ON CONFLICT (email) DO NOTHING;
```

Để gỡ quyền trực tiếp trong DB, dùng `DELETE FROM smartcall.admin_users WHERE email = LOWER('admin@example.test');`. Lần gọi API Admin tiếp theo của phiên đang mở sẽ lập tức trả `403 ADMIN_ACCESS_DENIED`.

## Đọc code từ đâu

| Muốn đọc | Bắt đầu ở đây |
| --- | --- |
| Màn hình và điều hướng | [router](frontend/src/router/index.js) và [views](frontend/src/views) |
| Cách các dịch vụ frontend kết nối với nhau | [createServices.js](frontend/src/services/createServices.js) |
| Danh bạ và cuộc gọi | [contactService.js](frontend/src/services/data/contactService.js), [callService.js](frontend/src/services/calls/callService.js), [groupCallService.js](frontend/src/services/calls/groupCallService.js) |
| API và phiên Single ID | [main.py](backend/main.py), [oidc.py](backend/oidc.py), [store.py](backend/store.py) |
| Cấp tài khoản và phiên tổng đài | [wazo.py](backend/wazo.py) |

Xem [mục lục tài liệu](doc/README.md), [sơ đồ và bảng tra API](doc/SO_DO_VA_TRA_CUU_SMARTCALL.md), hoặc [bàn giao backend](backend/doc/HANDOFF.md).

## Kiểm tra thay đổi

Trên bản clone mới (cả `frontend/tests/` và `backend/tests/` đều nằm trong `.gitignore`), chạy các lệnh kiểm tra tĩnh, kiến trúc và build frontend:

~~~powershell
npm --prefix frontend run lint
npm --prefix frontend run check:architecture
npm --prefix frontend run build
~~~

Khi máy đang phát triển có sẵn các thư mục test cục bộ (`backend/tests/`, `frontend/tests/` và `frontend/vitest.config.js`), chạy thêm bộ test backend, Vitest hoặc lệnh tổng hợp:

~~~powershell
.\backend\.venv\Scripts\python.exe -X utf8 -m unittest discover -s backend/tests
npm --prefix frontend test
npm run check
~~~

Frontend kiểm tra lint, import, build (và test Vitest nếu có tại máy). Bộ test backend dùng dữ liệu và dịch vụ mô phỏng. Khi kiểm tra triển khai, thử riêng callback Single ID, đăng ký SIP, thoại nhóm và ghi âm trên tổng đài.
