# SmartCall Web

Ứng dụng Web dùng Vue và Wazo cho thoại, gọi nhóm và danh bạ. Backend FastAPI xác thực Single ID, quản lý phiên qua Redis và lưu liên kết tài khoản Wazo trong SQLite. Nhánh phát triển của bản này là codex/refactor-architecture.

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

## Bật Single ID cho trang Admin

Để cấp Super Admin ban đầu từ `backend/.env`, thêm email công ty đầy đủ. Có thể khai báo nhiều email, cách nhau bằng dấu phẩy.

```env
SMARTCALL_ADMIN_SSO_ENABLED=true
SMARTCALL_SUPER_ADMIN_EMAILS=admin@example.test
```

Thay email ví dụ bằng email thuộc miền đang cấu hình trong `SMARTCALL_ALLOWED_EMAIL_DOMAINS`. Khởi động lại backend rồi mở `/admin`. Backend tạo dòng `super_admin` cho email mới, sau đó gắn `issuer` và `subject` ở lần đăng nhập Single ID đầu tiên nếu IdP gửi `email_verified: true`. Khi vào được bảng điều khiển, mở **Quản lý Admin** để cấp vai trò `admin` hoặc `super_admin`, thu hồi và cấp lại quyền.

Email đã tồn tại trong PostgreSQL giữ nguyên vai trò và trạng thái khi khởi động lại. Thu hồi trong tab quản lý có hiệu lực dù email vẫn nằm trong `.env`. Xóa email khỏi `.env` chỉ ngừng cấp từ cấu hình. Mỗi Super Admin phải nhờ Super Admin khác nếu cần thu hồi quyền của chính mình.

### Cấp quyền trực tiếp trong PostgreSQL

Khi IdP thiếu `email_verified: true`, dùng cặp `issuer` và `subject` đã xác minh. Nếu email đã được khởi tạo từ `.env` hoặc trang quản trị, dùng `UPDATE` cho dòng email và issuer đó để gắn `subject`, với điều kiện `subject IS NULL`. Khi email chưa có trong bảng, dùng các bước sau.

1. Khởi động backend để tạo bảng `smartcall.admin_users` trong schema đã cấu hình. Nếu tài khoản đã dùng Single ID trên Web, tra danh tính đã lưu theo email trong DBeaver.

   ```sql
   SELECT identity
   FROM smartcall.user_site_assignments
   WHERE LOWER(email) = LOWER('admin@example.test')
   UNION
   SELECT identity
   FROM smartcall.sso_registration_requests
   WHERE LOWER(email) = LOWER('admin@example.test');
   ```

   Danh tính Single ID có dạng `["issuer","subject"]`. Chọn dòng có `issuer` đúng với IdP hiện tại và sao chép nguyên giá trị thứ hai làm `subject`. Nếu chưa có dòng tương ứng, đăng nhập Web bằng Single ID hiện tại rồi tra lại, hoặc xin cặp `iss` và `sub` từ quản trị viên IdP. Thay `smartcall` nếu `SMARTCALL_PG_SCHEMA` dùng tên khác.

   Với email đã có trong `admin_users` và đang chờ liên kết, dùng câu sau rồi mở `/admin`.

   ```sql
   UPDATE smartcall.admin_users
   SET subject = '<subject đã xác minh>'
   WHERE email = LOWER('admin@example.test')
     AND issuer = '<issuer thực tế từ ID token>'
     AND subject IS NULL
   RETURNING email, role, enabled;
   ```

2. Thêm tài khoản vào bảng quyền. Dùng `admin` cho quyền vận hành hằng ngày hoặc `super_admin` để đánh dấu tài khoản quản trị cấp cao.

   ```sql
   INSERT INTO smartcall.admin_users (email, issuer, subject, role, created_by)
   VALUES (
       LOWER('admin@example.test'),
       '<issuer thực tế từ ID token>',
       '<subject của chính quản trị viên>',
       'super_admin',
       CURRENT_USER
   );
   ```

   Có thể để `subject` là `NULL` khi IdP gửi `email_verified: true`. Backend sẽ gắn `subject` sau lần đăng nhập đầu tiên bằng đúng email và issuer được cấp quyền. Nếu IdP thiếu claim này, dùng `subject` đã xác minh. Hiện tại cả hai vai trò đều dùng cùng các chức năng trong trang Admin.
3. Đặt `SMARTCALL_ADMIN_SSO_ENABLED=true` trong `backend/.env`, khởi động lại FastAPI rồi mở `/admin`. Trang dùng lại callback Single ID `/api/auth/callback` đã đăng ký. Khi có phiên Admin hợp lệ, trang vào thẳng bảng điều khiển.
4. Thử một người có quyền, một người không có quyền và một phiên Web thường đang mở ở tab khác. Khi cần thu hồi, đặt `enabled = false` cho đúng dòng. Lần gọi Admin tiếp theo sẽ bị từ chối.

Trong giai đoạn nghiệm thu, có thể đặt `SMARTCALL_ADMIN_SSO_ENABLED=false` và khởi động lại backend để dùng lại tài khoản Admin đã cấu hình. Sau khi xác nhận ổn định trên máy công ty sẽ gỡ form và biến mật khẩu cũ.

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
