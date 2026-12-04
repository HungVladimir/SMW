# Tài liệu API SmartCall & Hướng dẫn Test chi tiết trên Postman

**Hợp đồng Android hiện hành:** dùng [Tài liệu API Public cho Android](TAI_LIEU_API_PUBLIC_CHO_APP.md), [collection cập nhật](postman/SmartCall_Open_Endpoints.postman_collection.json) và [environment](postman/SmartCall_Local.postman_environment.json). Các ví dụ về wrapper và đăng ký bằng test key bên dưới thuộc luồng đã gỡ. Những phần còn lại cung cấp tham chiếu tổng đài và Web.

Tài liệu được tách rạch ròi theo **5 phần chính** để người mới đọc có thể hiểu ngay và mở Postman test theo từng bước:
1. **Phần 0 — Chuẩn bị Postman & Cách lấy từng biến đầu vào từ số 0**
2. **Phần 1 — Các API có sẵn của tổng đài Wazo** đang được Web và Backend gọi (chia theo nghiệp vụ & Method `GET / POST / PUT / DELETE / HEAD / WSS`)
3. **Phần 2 — Các API SmartCall tự viết & Public cho App / Web** (bao gồm **Mục 2.10** chi tiết về các phương thức PostgreSQL Wazo cho danh bạ, cách App/Web/Postman gọi, giải thích từng biến, **toàn bộ quy tắc Validate đang chặn**, và **nếu bỏ hết Validate thì sẽ gọi được những gì**)
4. **Phần 3 — API nội bộ luồng trình duyệt Single ID (OIDC)** và **Phần 4 — Trình tự test liên hoàn trên Postman**

Tài liệu tham khảo thêm:
- Thông số gốc toàn bộ API nền tảng Wazo: [WAZO_API_REFERENCE.md](WAZO_API_REFERENCE.md)
- Sơ đồ tuần tự và tên hàm tương ứng: [SO_DO_VA_TRA_CUU_SMARTCALL.md](SO_DO_VA_TRA_CUU_SMARTCALL.md)
- Postman Collection import sẵn: [SmartCall_Open_Endpoints.postman_collection.json](postman/SmartCall_Open_Endpoints.postman_collection.json) · [SmartCall_Local.postman_environment.json](postman/SmartCall_Local.postman_environment.json)

---

## Bốn API danh bạ cho App và Web

Import collection và environment mẫu, chọn thư mục **API danh bạ cho App** rồi điền `backend_base` và `wazo_user_token`. Cả bốn request gửi `X-Auth-Token: {{wazo_user_token}}` tới SmartCall.

| GET | Tham số | Kết quả |
| --- | --- | --- |
| `/api/user` | `limit=50&offset=0` | `items`, `total`, `offset`. `limit` mặc định 30, tối đa 50. Lấy từng trang đến khi đủ `total`. |
| `/api/department` | Không bắt buộc | `items` là tên các bộ phận. `has_unassigned` cho biết có liên hệ chưa khai báo bộ phận. |
| `/api/department/user` | `department={{test_department}}` | `items` gồm toàn bộ liên hệ thuộc bộ phận. Lấy đúng tên từ `/api/department`. Có thể gửi `__unassigned__` khi `has_unassigned=true`. Thiếu tên hoặc tên trống trả `422`. |
| `/api/favorite/user` | Không bắt buộc | `items` là danh sách Yêu thích của chủ token. `uuid` có thể rỗng đối với mục Dird thiếu liên kết tài khoản. `id` và `source` giữ định danh mục khi Dird cung cấp. |

Các danh sách người dùng từ `/api/user` và `/api/department/user` bỏ qua chính tài khoản gọi API, theo hành vi danh bạ hiện tại. Ba route danh bạ đầu tiên hỗ trợ `source` và `refresh` như API danh bạ hiện hành.

Mỗi liên hệ có `uuid`, `name`, `number`, `email`, `employee_id`, `department` và `department_state`. Đọc `number` và `employee_id` dưới dạng chuỗi để giữ số 0 đầu. Danh sách Yêu thích có thể thiếu số máy lẻ, mã nhân viên hoặc UUID tùy dữ liệu Wazo Dird trả về. `items: []` là kết quả hợp lệ. Với `401`, làm mới phiên Wazo hoặc đăng nhập lại. Với `403`, kiểm tra tenant và quyền token. `502` báo lỗi khi đọc Wazo, còn `503` trên route dùng PostgreSQL báo nguồn DB đang gián đoạn.

### Postman

1. Import [Collection](postman/SmartCall_Open_Endpoints.postman_collection.json) và [Environment mẫu](postman/SmartCall_Local.postman_environment.json). Chọn environment vừa import, đặt `backend_base` thành `http://127.0.0.1:8801` khi chạy local hoặc URL HTTPS SmartCall đã triển khai.
2. Điền `wazo_user_token` bằng token người dùng Wazo còn hiệu lực. Bốn request trong thư mục **API danh bạ cho App** đã cài sẵn header và có kiểm tra HTTP `200` cùng mảng `items`.
3. Gọi **Danh sách người dùng**, bắt đầu `offset=0`. Nếu `offset + items.length < total`, gọi tiếp với `offset` bằng tổng đó. Dừng khi `items` rỗng hoặc đã đủ `total`.
4. Gọi **Danh sách bộ phận**, sao chép một tên trong `items` vào biến `test_department`, rồi gọi **Người dùng thuộc bộ phận**. Gọi **Người dùng yêu thích của tài khoản** bằng cùng token để xem các liên hệ đã đánh dấu sao.

### App Android bằng Java và Retrofit

Dùng base URL HTTPS của **SmartCall**, có dấu `/` cuối, cùng Gson converter trong Retrofit. Với Android Emulator chạy cùng máy backend, có thể dùng `http://10.0.2.2:8801/` trong bản debug đã cho phép HTTP. Truyền token Wazo của phiên hiện tại vào từng lời gọi. Retrofit tự mã hóa tên bộ phận qua `@Query`.

```java
import com.google.gson.JsonObject;
import retrofit2.Call;
import retrofit2.http.GET;
import retrofit2.http.Header;
import retrofit2.http.Query;

interface SmartCallDirectoryApi {
    // Lấy một trang danh bạ và đọc total, offset để tải tiếp.
    @GET("api/user")
    Call<JsonObject> listUsers(@Header("X-Auth-Token") String token,
                              @Query("limit") int limit, @Query("offset") int offset);

    // Lấy danh sách tên bộ phận để hiển thị trong bộ chọn.
    @GET("api/department")
    Call<JsonObject> listDepartments(@Header("X-Auth-Token") String token);

    // Lấy đủ liên hệ thuộc bộ phận mà người dùng đã chọn.
    @GET("api/department/user")
    Call<JsonObject> listDepartmentUsers(@Header("X-Auth-Token") String token,
                                        @Query("department") String department);

    // Lấy danh sách Yêu thích của chủ token.
    @GET("api/favorite/user")
    Call<JsonObject> listFavoriteUsers(@Header("X-Auth-Token") String token);
}
```

Khởi tạo interface bằng `retrofit.create(SmartCallDirectoryApi.class)`. Gọi `listUsers(token, 50, 0)` cho trang đầu, `listDepartments(token)` để nạp bộ chọn, `listDepartmentUsers(token, selectedDepartment)` khi chọn bộ phận và `listFavoriteUsers(token)` khi mở Yêu thích. Dùng `enqueue()` và chỉ đọc `response.body().getAsJsonArray("items")` sau khi đã kiểm tra `response.isSuccessful()` và body có dữ liệu. Dùng `response.code()` để xử lý lỗi HTTP.

### Web SmartCall

Trong service frontend, lấy token bằng `authService.getToken()` và dùng `requestSmartCall` từ `services/common/smartCallApi.js`. Helper tự thêm `/api/` và header `X-Auth-Token`. Vite chuyển `/api` từ cổng `8800` sang FastAPI cổng `8801`. Khi triển khai Web, các đường dẫn tương đối dưới đây cần được phục vụ qua cùng origin của Web.

```js
// Ví dụ trong service có sẵn requestSmartCall và authService.
const token = authService.getToken()
const usersPage = await requestSmartCall('user?limit=50&offset=0', token)
const departments = await requestSmartCall('department', token)

// Gọi khi người dùng chọn một tên trong departments.items.
const departmentQuery = new URLSearchParams({ department: selectedDepartment })
const departmentUsers = await requestSmartCall(`department/user?${departmentQuery}`, token)

// Gọi khi người dùng mở danh sách Yêu thích.
const favorites = await requestSmartCall('favorite/user', token)
```

Các màn hình Web hiện tại vẫn gọi `/api/directory/*` cho danh bạ và Wazo Dird cho Yêu thích. Ví dụ trên dành cho Web muốn tích hợp bốn URL ngắn. [Helper Web](../frontend/src/services/common/smartCallApi.js)

### Chọn nguồn Dird hoặc PostgreSQL

Trong `backend/.env`, đặt `SMARTCALL_DIRECTORY_SOURCE=dird` để lấy danh bạ từ API Wazo Dird. Với `SMARTCALL_DIRECTORY_SOURCE=postgres`, điền `SMARTCALL_WAZO_DIRECTORY_SOURCE_UUID` và các biến `SMARTCALL_WAZO_PG_*`, sau đó khởi động lại backend. Ba route danh bạ đầu tiên đọc PostgreSQL khi nguồn được phân giải khớp UUID nội bộ đã cấu hình. Backend vẫn kiểm tra token, tenant và quyền đọc nguồn qua Wazo. Nguồn khác và truy vấn `/api/user` dùng lọc `presence` ở chế độ phân trang vẫn đi qua Dird. `/api/favorite/user` luôn dùng Dird để đọc dấu sao của chủ token. [Cấu hình và nghiệm thu nguồn PostgreSQL](refactor/KE_HOACH_DOC_DANH_BA_POSTGRESQL_WAZO.md)

## Phân biệt nhanh 2 nhóm máy chủ khi gọi API

| Nhóm URL gốc | Biến Postman | Đường đi của request | Khi nào dùng |
| --- | --- | --- | --- |
| **Backend SmartCall (FastAPI mới thêm)** | `{{smartcall_origin}}` (qua Vite proxy `http://localhost:8800`) hoặc `{{backend_base}}` (trực tiếp `http://127.0.0.1:8801`) | Postman / App / Web → FastAPI SmartCall (có thể gọi tiếp Wazo hoặc đọc SQLite/Redis/PostgreSQL Wazo chỉ đọc/máy chủ ảnh) | Test toàn bộ **API public cho App/Web** (Phần 2), **chế độ đọc danh bạ PostgreSQL** (Mục 2.10) và **Single ID SSO** (Phần 3). |
| **Tổng đài Wazo gốc** | `{{wazo_base}}` (`https://<wazo-host>:9443`) và `{{wazo_ws}}` (`wss://<wazo-host>:9443`) | Postman / Web (`fetch`, `@wazo/sdk`) → thẳng Wazo server | Test trực tiếp các **API Wazo có sẵn** như Auth, DND, Dird, Chatd, Calld, CDR, WebSocket (Phần 1). |

---

## Phần 0. Chuẩn bị môi trường Postman & Cách lấy giá trị đầu vào

### 0.1. Tạo Postman Environment & Nơi lấy từng biến

Vào **Postman → Environments → Create Environment** (hoặc import file [SmartCall_Local.postman_environment.json](postman/SmartCall_Local.postman_environment.json)) và khai báo các biến sau:

| Biến Postman | Giá trị mẫu / Kiểu dữ liệu | Lấy giá trị ở đâu (chi tiết từng bước) | Dùng cho API nào |
| --- | --- | --- | --- |
| `smartcall_origin` | `http://localhost:8800` *(dev)* hoặc `https://<domain>` | Là cổng chạy Vite trong [frontend/vite.config.js](../frontend/vite.config.js) (hoặc domain production), khớp `SMARTCALL_PUBLIC_ORIGIN` trong `backend/.env`. | Header `Origin` khi giả lập trình duyệt, gọi qua proxy Vite. |
| `backend_base` | `http://127.0.0.1:8801` | Cổng `uvicorn` trong [backend/main.py](../backend/main.py). Có thể gọi thẳng vào `8801` hoặc qua Vite `8800` (Vite tự forward `/api/*` sang `8801`). | URL gốc cho các API SmartCall tự viết (Phần 2 & 3). |
| `wazo_base` | `https://107.126.11.126:9443` | Lấy từ `SMARTCALL_WAZO_URL` trong `backend/.env` (không có dấu `/` ở cuối). | URL gốc cho các API Wazo có sẵn (Phần 1). |
| `wazo_ws` | `wss://107.126.11.126:9443` | Thay `https://` của `wazo_base` thành `wss://`. | Kênh WebSocket `/api/websocketd/` và WebRTC. |
| `wrapper_test_key` | Chuỗi khóa thử nghiệm | Lấy đúng giá trị biến `SMARTCALL_WAZO_WRAPPER_TEST_KEY` đặt trong `backend/.env` hoặc PowerShell khi bật backend. | Header `X-SmartCall-Test-Key` cho `/api/wrapper*` và `/api/register*`. |
| `tenant_uuid` | UUID tenant Wazo | Lấy đúng giá trị `SMARTCALL_WAZO_TENANT_UUID` trong `backend/.env` (hoặc lấy trường `data.metadata.tenant_uuid` khi đăng nhập token). | Header `Wazo-Tenant` cho API Confd/Auth quản trị trực tiếp lên Wazo. |
| `auth_tenant_uuid` | *(Để trống nếu admin ở tenant gốc)* | Lấy từ `SMARTCALL_WAZO_AUTH_TENANT_UUID` trong `backend/.env`. | Chỉ gắn `Wazo-Tenant` lúc gọi `POST /api/auth/0.1/token` của Wazo nếu cần chỉ định tenant xác thực. |
| `wazo_admin_username`, `wazo_admin_password` | Tài khoản admin cấp phát Wazo | Lấy từ `SMARTCALL_WAZO_ADMIN_USERNAME` và `SMARTCALL_WAZO_ADMIN_PASSWORD` trong `backend/.env`. | Dùng trong tab **Authorization → Basic Auth** để xin `{{wazo_admin_token}}` khi test trực tiếp Confd. |
| `wazo_admin_token` | Chuỗi UUID token | Chạy `POST {{wazo_base}}/api/auth/0.1/token` bằng Basic Auth admin → copy `data.token` trong JSON trả về. *(Không dùng trên trình duyệt Web)*. | Gọi các API quản trị trực tiếp lên Wazo Confd/Auth (Mục 1.3). |
| `wazo_user_username`, `wazo_user_password` | Tài khoản thử nghiệm thường | Dùng tài khoản user tạo bằng `/api/register` (mặc định password lấy từ `SMARTCALL_WAZO_DEFAULT_PASSWORD`, ví dụ `12345`) hoặc tài khoản thử sẵn có. | Đăng nhập lấy token user thường. |
| `wazo_user_token`, `wazo_refresh_token` | Chuỗi token phiên user | **Cách 1 (nhanh nhất):** Chạy `POST {{backend_base}}/api/register` hoặc `check-email` → copy `token` và `refresh_token`.<br>**Cách 2:** Chạy `POST {{wazo_base}}/api/auth/0.1/token` bằng Basic Auth user → copy `data.token` và `data.refresh_token`. | Gắn `X-Auth-Token: {{wazo_user_token}}` vào mọi API người dùng (Directory, Call Groups, Calld, Dird, Chatd, CDR). |
| `user_uuid` | UUID của chính user đang test | Lấy từ trường `user_uuid` trong kết quả `/api/register`, hoặc `data.metadata.pbx_user_uuid` khi login Wazo Auth. | Dùng cho các URL có `users/{{user_uuid}}` (sessions, tokens, password, presences). |
| `test_email` | `postman.test01@samsung.com` | Email thử nghiệm hợp lệ theo domain `SMARTCALL_ALLOWED_EMAIL_DOMAINS` (mặc định `samsung.com`). | Test `/api/register/check-email` và `/api/register`. |
| `test_department` | `AI Transformation Part(SDV)` | Chuỗi tên bộ phận bất kỳ để test ghi `description`. | Body của `/api/register` hoặc `PUT` user qua `/api/wrapper`. |
| `source_uuid`, `source_name` | UUID nguồn Dird (ví dụ `wazo_user`) | Gọi `GET {{wazo_base}}/api/dird/0.1/directories/default/sources?backend=wazo` (với `X-Auth-Token: {{wazo_user_token}}`) → copy `items[0].uuid` và `items[0].name`. Khi bật PostgreSQL danh bạ, `{{source_uuid}}` này cũng dùng cho biến backend `SMARTCALL_WAZO_DIRECTORY_SOURCE_UUID`. | Tham số `source={{source_uuid}}` (tùy chọn với tra UUID/tìm kiếm mặc định, bắt buộc với `entry_ids`) và `favorites/{{source_name}}/...`. |
| `target_user_uuid`, `member_a`, `member_b` | UUID đồng nghiệp trong tenant | Gọi `GET {{backend_base}}/api/directory/contacts?term=a` (hoặc `POST {{backend_base}}/api/wrapper` gọi `GET /api/confd/1.1/users`) → copy `items[].uuid` (lấy 2 UUID khác mình và khác nhau cho `member_a`, `member_b`). | Tạo/sửa nhóm gọi (`/api/call-groups`), lọc `/api/directory/members`, xem chi tiết user qua Wrapper. |
| `group_id` | UUID nhóm gọi vừa lưu | Gọi `POST {{backend_base}}/api/call-groups` (hoặc `GET /api/call-groups`) → copy `id`. | Sửa (`PUT`) hoặc xóa (`DELETE`) nhóm gọi cá nhân. |
| `endpoint_uuid`, `line_id` | UUID SIP endpoint & ID line | Gọi `GET {{wazo_base}}/api/confd/1.1/users/{{user_uuid}}` (lấy `lines[0].id` cho `line_id`) hoặc `.../lines/main/associated/endpoints/sip?view=merged` (lấy `uuid` cho `endpoint_uuid`). | Kiểm tra và sửa tên SIP endpoint (Mục 1.3). |
| `call_id`, `other_call_id`, `conference_id` | ID cuộc gọi Calld & ID hội nghị | Mở 2 máy Web/App gọi nhau thật, lúc đang đàm thoại gọi `GET {{wazo_base}}/api/calld/1.0/users/me/calls` → copy `items[0].call_id` (`call_id`) và `items[1].call_id` (`other_call_id`). Tạo hội nghị `POST .../adhoc` → copy `conference_id`. | Test gọi nhóm Ad-hoc, ghi âm `/record/start`, `/record/stop`, cúp máy Calld. |
| `cdr_id`, `recording_uuid` | ID CDR & UUID file ghi âm | Gọi `GET {{wazo_base}}/api/call-logd/1.0/users/me/cdr?limit=20&order=start&direction=desc` → copy `items[0].id` (`cdr_id`) và `items[0].recordings[0].uuid` (`recording_uuid`). | Tải file ghi âm cuộc gọi (Mục 1.6). |
| `smartcall_session`, `csrf_token` | Cookie phiên SSO & mã CSRF | Đăng nhập Single ID trên trình duyệt tại `{{smartcall_origin}}/login` → mở DevTools (`F12 → Application → Cookies`) copy Value của `smartcall_session` → gọi `GET /api/auth/user_info` để lấy `csrf_token`. | Test riêng luồng Single ID trình duyệt (Phần 3). |

---

### 0.2. Thiết lập Postman bắt buộc trước khi bấm Send

1. **Chứng chỉ HTTPS nội bộ (TLS/CA):** Wazo thường dùng chứng chỉ tự ký/CA nội bộ. Trong Postman vào **Settings (biểu tượng bánh răng) → General → SSL certificate verification = OFF** khi test ở lab (hoặc vào **Certificates → CA Certificates** nạp đúng file `.pem` khớp `SMARTCALL_TLS_CA_FILE`).
2. **Cách chọn Body trong Postman:**
   - Gửi JSON (hầu hết các API): tab **Body → raw → JSON** (Postman tự thêm header `Content-Type: application/json`).
   - Đổi `authorization_code` tới IdP: tab **Body → x-www-form-urlencoded**.
   - Các API `GET`, `HEAD`, `DELETE` thông thường: **Body → none** (không gửi kèm body JSON).
3. **Quy tắc header `Origin` giữa Postman / App Android / Trình duyệt:**
   - Postman mặc định **không gửi** header `Origin`. Các cổng mở cho App/Postman (`POST /api/wrapper`, `POST /api/register`, `GET|POST /api/register/check-email`, `POST /api/call-groups`, `PUT|DELETE /api/call-groups/{group}`) được backend cho phép đi qua khi không có `Origin` (`origin is None`).
   - Tuy nhiên, nếu bạn bật chế độ tự gửi `Origin` trên Postman (hoặc test từ trình duyệt), hoặc gọi các API Single ID trình duyệt (`POST /api/auth/wazo-session`, `POST /api/auth/logout`, `POST /api/auth/idp-logout`), backend bắt buộc `Origin` phải khớp chính xác `{{smartcall_origin}}` (nếu gửi sai như `Origin: http://127.0.0.1:8801` sẽ nhận `403 ORIGIN_INVALID`).
4. **Với các API `302 Redirect` (`/api/auth/login`, `/api/auth/idp-logout/continue`):** mở tab **Settings** ngay trên request đó trong Postman và đặt **Automatically follow redirects = OFF** để nhìn rõ mã `302`, header `Location` và `Set-Cookie`.

---

### 0.3. Lộ trình 5 bước chạy lần đầu để lấy đủ biến test

1. **Bước 1 — Bật Backend thử nghiệm (nếu test Phần 2):**
   ```powershell
   $env:SMARTCALL_WAZO_WRAPPER_TEST_KEY = "khoa-thu-nghiem-ngau-nhien"
   .\backend\.venv\Scripts\python.exe -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8801
   ```
   Kiểm tra `GET {{backend_base}}/api/health` → trả `200 OK` `{"status": "ok"}`.
2. **Bước 2 — Có token user & `user_uuid`:**
   Chạy `POST {{backend_base}}/api/register` (hoặc `POST {{wazo_base}}/api/auth/0.1/token`) → lấy `token` lưu vào `{{wazo_user_token}}`, `refresh_token` vào `{{wazo_refresh_token}}`, `user_uuid` vào `{{user_uuid}}`.
3. **Bước 3 — Lấy `source_uuid` & 2 UUID đồng nghiệp (`member_a`, `member_b`):**
   - Chạy `GET {{wazo_base}}/api/dird/0.1/directories/default/sources?backend=wazo` → lấy `{{source_uuid}}` và `{{source_name}}`.
   - Chạy `GET {{backend_base}}/api/directory/contacts?source={{source_uuid}}&limit=20&offset=0` → lấy `uuid` của 2 đồng nghiệp khác mình lưu vào `{{member_a}}`, `{{member_b}}`.
4. **Bước 4 — Test Nhóm gọi (`group_id`):**
   Chạy `POST {{backend_base}}/api/call-groups` với `["{{member_a}}", "{{member_b}}"]` → lấy `{{group_id}}`.
5. **Bước 5 — Test Cuộc gọi thật, Ghi âm & CDR (`call_id`, `conference_id`, `cdr_id`, `recording_uuid`):**
   Dùng Web/App thực hiện cuộc gọi thật, gọi `GET {{wazo_base}}/api/calld/1.0/users/me/calls` lấy `{{call_id}}`, sau đó test ghi âm và `GET {{wazo_base}}/api/call-logd/1.0/users/me/cdr` lấy `{{cdr_id}}`, `{{recording_uuid}}`.

---

## Phần 1. Các API có sẵn của Wazo đang dùng trong dự án (`{{wazo_base}}` & `{{wazo_ws}}`)

Toàn bộ các API dưới đây thuộc nền tảng tổng đài Wazo gốc. Trình duyệt Web và Backend SmartCall gọi trực tiếp tới chúng (không phải endpoint mới tự viết). Được chia theo **6 nhóm nghiệp vụ** và sắp xếp theo Method bên trong từng nhóm.

### 1.1. Xác thực, Token, Phiên thiết bị & Mật khẩu (`/api/auth/0.1/...`)

| Method & Endpoint | Mục đích & Nơi code gọi | Headers & Cách lấy giá trị truyền vào | Params / Body & Ví dụ cụ thể trên Postman |
| --- | --- | --- | --- |
| `POST /api/auth/0.1/token` *(Đăng nhập mới)* | Tạo access token + `refresh_token`.<br>• Backend: `WazoClient.token()` ([wazo.py](../backend/wazo.py))<br>• Web: `sdk.Auth.logIn()` ([authService.js](../frontend/src/services/auth/authService.js)) | • **Authorization tab:** chọn `Basic Auth`, nhập `{{wazo_user_username}}` / `{{wazo_user_password}}` (hoặc credential admin nếu lấy admin token).<br>• **Headers:** `Content-Type: application/json`; chỉ thêm `Wazo-Tenant: {{auth_tenant_uuid}}` nếu biến này có giá trị. | **Body (raw JSON):**<br>```json<br>{"backend": "wazo_user", "expiration": 3600, "access_type": "offline", "client_id": "postman-lab"}<br>```<br>**Response `200 OK`:** trả `data.token` (`{{wazo_user_token}}`), `data.refresh_token` (`{{wazo_refresh_token}}`), `data.metadata.pbx_user_uuid` (`{{user_uuid}}`). *(Nếu xin admin token thì bỏ `access_type` và `client_id`)*. |
| `POST /api/auth/0.1/token` *(Refresh token)* | Xin token mới khi token cũ sắp hết hạn mà không cần mật khẩu.<br>• Web: `AuthService.refreshAccessToken()` ([authService.js](../frontend/src/services/auth/authService.js)) | • **Authorization tab:** `No Auth`<br>• **Headers:** `Content-Type: application/json`, `Accept: application/json`.<br>• **Lưu ý:** `client_id` phải khớp đúng `client_id` lúc tạo `{{wazo_refresh_token}}`. | **Body (raw JSON):**<br>```json<br>{"client_id": "postman-lab", "refresh_token": "{{wazo_refresh_token}}", "expiration": 604800}<br>```<br>**Response `200 OK`:** trả cặp `data.token` và `data.refresh_token` mới. |
| `POST /api/auth/0.1/users/password/reset?user_uuid={{user_uuid}}` *(Admin đồng bộ mật khẩu)* | Đặt lại mật khẩu cho user cũ bằng quyền quản trị.<br>• Backend: `WazoClient._reset_user_password()` ([wazo.py](../backend/wazo.py)) khi chạy `/api/register` cho user cũ có mật khẩu khác mặc định. | • **Headers:** `X-Auth-Token: {{wazo_admin_token}}`, `Wazo-Tenant: {{tenant_uuid}}`, `Content-Type: application/json`.<br>• **Query `user_uuid`:** lấy từ `uuid` của user tìm thấy qua Confd. | **Params:** `user_uuid={{user_uuid}}`<br>**Body (raw JSON):** `{"password": "12345"}`<br>**Response:** `204 No Content`. *(Chỉ thử với tài khoản test, không thử lên tài khoản thật đang dùng mật khẩu riêng)*. |
| `GET /api/auth/0.1/token/{{wazo_user_token}}` | Kiểm tra token còn hợp lệ và đọc metadata `pbx_user_uuid`, `tenant_uuid`.<br>• Backend: `Directory.actor()` ([directory.py](../backend/directory.py))<br>• Web: `sdk.Auth.validateToken()` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`.<br>• Đường dẫn gắn chính token vừa nhận từ bước login. | **Body:** `none`<br>**Response `200 OK`:** `{"data": {"token": "...", "metadata": {"pbx_user_uuid": "...", "tenant_uuid": "..."}}}`.<br>Token hết hạn hoặc đã logout → `401` hoặc `404`. |
| `GET /api/auth/0.1/users/{{user_uuid}}` | Tra `username` Wazo Auth từ `user_uuid`.<br>• Backend: `WazoClient.resolve_account_username()` & `_read_user_detail()` ([wazo.py](../backend/wazo.py)) | • **Headers:** `X-Auth-Token: {{wazo_admin_token}}`, `Wazo-Tenant: {{tenant_uuid}}`, `Accept: application/json`. | **Body:** `none`<br>**Response `200 OK`:** JSON chứa `"uuid"`, `"username"`, `"emails"`, `"enabled"`. |
| `GET /api/auth/0.1/users/{{user_uuid}}/sessions` | Liệt kê tất cả phiên đăng nhập đang sống của user (kể cả thiết bị khác).<br>• Web: `AuthService.revokeOtherDeviceSessions()` ([authService.js](../frontend/src/services/auth/authService.js)) | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`. | **Body:** `none`<br>**Response `200 OK`:** `{"items": [{"uuid": "<session_uuid>", "tenant_uuid": "..."}], "total": 1}`. Copy `items[].uuid` nếu muốn đá phiên ở thiết bị khác bằng `DELETE` bên dưới. |
| `GET /api/auth/0.1/users/{{user_uuid}}/tokens` | Liệt kê danh sách `refresh_token` theo `client_id` của user.<br>• Web: `AuthService.revokeOtherDeviceSessions()` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`. | **Body:** `none`<br>**Response `200 OK`:** `{"items": [{"client_id": "postman-lab", "user_uuid": "..."}]}`. |
| `GET /api/auth/0.1/users/password/reset` | Yêu cầu Wazo gửi email đặt lại mật khẩu (nút Quên mật khẩu).<br>• Web: `AuthService.resetPassword()` ([authService.js](../frontend/src/services/auth/authService.js)) | • **Headers:** `Accept: application/json` *(không cần token)*. | **Params (chỉ truyền 1 trong 2):** `email={{test_email}}` **hoặc** `username=postman.test01`.<br>**Response:** `204 No Content` / `200 OK` nếu Wazo có cấu hình SMTP. |
| `HEAD /api/auth/0.1/token/{{wazo_user_token}}` | Kiểm tra nhanh token còn sống hay đã bị thu hồi khi đăng nhập máy khác.<br>• Web: `AuthService.verifySessionHealth()` (chạy định kỳ 30 giây & khi WS ngắt) | • Không cần header bắt buộc (Web gọi thuần `HEAD` vào URL kèm token). | **Body:** `none`<br>**Response:** `204 No Content` hoặc `200 OK` nếu còn sống; `401`/`404` nếu đã hết hạn hoặc bị đá phiên. |
| `HEAD /api/auth/0.1/status` | Probe kiểm tra server Auth hỗ trợ header `X-User-UUID`.<br>• Web: `@wazo/sdk` gọi lúc bootstrap. | • **Headers:** `X-User-UUID: {{user_uuid}}`. | **Body:** `none`<br>**Response:** `200` / `204` / `405` tùy phiên bản Wazo. |
| `PUT /api/auth/0.1/users/{{user_uuid}}/password` | Đổi mật khẩu đăng nhập Wazo của chính user.<br>• Web: `AuthService.changePassword()` tại Cài đặt. | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Content-Type: application/json`. | **Body (raw JSON):** `{"old_password": "<mk_cu>", "new_password": "<mk_moi>"}`<br>**Response:** `204 No Content`. *(Chỉ thử với tài khoản test)*. |
| `DELETE /api/auth/0.1/token/{{wazo_user_token}}` | Thu hồi 1 access token cụ thể (đăng xuất).<br>• Backend: thu hồi admin token tạm sau khi xong việc.<br>• Web: `sdk.Auth.logout()` | • Không cần token khác (hoặc kèm chính token đó ở `X-Auth-Token`). | **Body:** `none`<br>**Response:** `200` / `204`. Kiểm tra lại bằng `HEAD` ở trên sẽ trả `404`/`401`. |
| `DELETE /api/auth/0.1/users/{{user_uuid}}/sessions/{session_uuid}` | Thu hồi phiên trên thiết bị khác (ép máy cũ `401` ngay).<br>• Web: `AuthService.revokeOtherDeviceSessions()` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`.<br>• `{session_uuid}` lấy từ `GET .../sessions`. | **Body:** `none`<br>**Response:** `204 No Content`. |
| `DELETE /api/auth/0.1/users/{{user_uuid}}/tokens/{client_id}` | Xóa `refresh_token` theo `client_id` để chặn tự gia hạn.<br>• Backend: `WazoClient.revoke_session()`<br>• Web: `AuthService.revokeOtherDeviceSessions()` & `sdk.Auth.logout()` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`.<br>• `{client_id}` lấy từ `GET .../tokens` (ví dụ `postman-lab`). | **Body:** `none`<br>**Response:** `204 No Content`. Sau bước này gọi refresh bằng token cũ sẽ báo lỗi. |

---

### 1.2. Hồ sơ cá nhân, DND & Chuyển tiếp cuộc gọi (`/api/confd/1.1/...`)

| Method & Endpoint | Mục đích & Nơi code gọi | Headers & Cách lấy giá trị truyền vào | Params / Body & Ví dụ cụ thể trên Postman |
| --- | --- | --- | --- |
| `GET /api/confd/1.1/infos` | Lấy thông tin phiên bản tổng đài (`wazo_version`).<br>• Web: `@wazo/sdk` gọi lúc khởi tạo. | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`. | **Body:** `none`<br>**Response `200 OK`:** `{"uuid": "...", "wazo_version": "24.x"}`. |
| `GET /api/confd/1.1/users/me` | Đọc nhanh hồ sơ Wazo của chính token hiện tại (khi không có UUID hoặc làm fallback).<br>• Web: `AuthService.changePassword()` ([authService.js](../frontend/src/services/auth/authService.js)) | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`. | **Body:** `none`<br>**Response `200 OK`:** JSON hồ sơ gồm `uuid`, `username`, `firstname`, `lastname`, `email`, `description`, `lines`. |
| `GET /api/confd/1.1/users/{{user_uuid}}` | Đọc chi tiết hồ sơ theo UUID (lấy `description` phòng ban, `lines[0].extensions[0].exten`).<br>• Web: `AuthService.synchronizeUserProfile()`<br>• Backend: `WazoClient.find_provisioning_user()` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}` (đọc chính mình) hoặc `{{wazo_admin_token}}` + `Wazo-Tenant: {{tenant_uuid}}` (đọc user khác). | **Body:** `none`<br>**Response `200 OK`:** trả chi tiết user; kiểm tra `description` là tên bộ phận và `lines[0].extensions[0].exten` là số máy lẻ. |
| `GET /api/confd/1.1/users` *(Tra `description` danh bạ theo lô)* | Bổ sung trường `description` (bộ phận) cho danh sách UUID từ danh bạ.<br>• Backend: `Directory._read_descriptions()` ([directory.py](../backend/directory.py)) (ưu tiên dùng admin token)<br>• Web: `ContactService.enrichPageDepartments()` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}` (hoặc `{{wazo_admin_token}}`), `Wazo-Tenant: {{tenant_uuid}}`, `Accept: application/json`.<br>• `{{member_a}}`, `{{member_b}}` lấy từ danh bạ. | **Params:** `view=directory&uuid={{member_a}},{{member_b}}&limit=2&recurse=false`<br>**Response `200 OK`:** `{"items": [{"uuid": "...", "description": "AI Transformation Part(SDV)"}]}` *(Nếu user thường bị chặn ACL Confd ở môi trường chặt, Wazo trả `403`, khi đó backend dùng admin token đọc hộ)*. |
| `GET /api/confd/1.1/users/me/services/dnd` | Đọc trạng thái Không làm phiền (DND) hiện tại.<br>• Web: `SettingsService.loadCallServices()` ([settingsService.js](../frontend/src/services/data/settingsService.js)) | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`. | **Body:** `none`<br>**Response `200 OK`:** `{"enabled": false}`. |
| `GET /api/confd/1.1/users/me/forwards` | Đọc 3 cấu hình chuyển tiếp (`busy`, `noanswer`, `unconditional`).<br>• Web: `SettingsService.loadCallServices()` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`. | **Body:** `none`<br>**Response `200 OK`:**<br>```json<br>{"busy": {"enabled": false, "destination": null}, "noanswer": {"enabled": false, "destination": null}, "unconditional": {"enabled": false, "destination": null}}<br>``` |
| `PUT /api/confd/1.1/users/me/services/dnd` | Bật/tắt chế độ Không làm phiền.<br>• Web: `SettingsService.saveCallServices()` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Content-Type: application/json`. | **Body (raw JSON):** `{"enabled": true}` *(hoặc `false` để tắt)*<br>**Response:** `204 No Content`. |
| `PUT /api/confd/1.1/users/me/forwards/{type}` | Bật/tắt chuyển tiếp theo từng loại (`{type}` = `busy`, `noanswer`, hoặc `unconditional`).<br>• Web: `SettingsService.saveCallServices()` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Content-Type: application/json`.<br>• `destination` là số máy lẻ đồng nghiệp (ví dụ `"1002"`). | **URL mẫu:** `.../forwards/busy`<br>**Body bật:** `{"enabled": true, "destination": "1002"}`<br>**Body tắt:** `{"enabled": false, "destination": null}`<br>**Response:** `204 No Content`. |

---

### 1.3. Cấp phát tài khoản & Hạ tầng SIP Wazo (`/api/confd/1.1/...`, quyền Admin / Script)

> Toàn bộ API ở mục 1.3 đòi hỏi `X-Auth-Token: {{wazo_admin_token}}` + `Wazo-Tenant: {{tenant_uuid}}` (trừ nhánh `lines/{{line_id}}/associated/endpoints/sip?view=merged` mà `@wazo/sdk` dùng bằng user token lúc khởi tạo WebRTC).

| Method & Endpoint | Mục đích & Nơi code gọi | Headers & Cách lấy giá trị truyền vào | Params / Body & Ví dụ cụ thể trên Postman |
| --- | --- | --- | --- |
| `GET /api/confd/1.1/users` *(Tìm theo email)* | Admin tìm user theo email trên toàn tenant.<br>• Backend: `WazoClient.find_email()` ([wazo.py](../backend/wazo.py)) & `seed_wazo_test_users.py` | • **Headers:** `X-Auth-Token: {{wazo_admin_token}}`, `Wazo-Tenant: {{tenant_uuid}}`, `Accept: application/json`. | **Params:** `search={{test_email}}&recurse=true&limit=100&offset=0`<br>**Response `200 OK`:** `{"items": [...], "total": ...}`. |
| `GET /api/confd/1.1/contexts` | Đọc `name`, `tenant_uuid`, `enabled` và `user_ranges` (dải số máy lẻ).<br>• Backend: `WazoClient.load_provisioning_context()` & `list_wrapper_contexts()` | • **Headers:** `X-Auth-Token: {{wazo_admin_token}}`, `Wazo-Tenant: {{tenant_uuid}}`. | **Params:** `recurse=true&limit=100&offset=0`<br>**Response `200 OK`:** xem `items[].name` (khớp `SMARTCALL_WAZO_CONTEXT`) và `items[].user_ranges` (`start`, `end`) để biết dải số được phép cấp. |
| `GET /api/confd/1.1/endpoints/sip/templates` | Đổi nhãn `global`, `webrtc` thành UUID template thật.<br>• Backend: `WazoClient.load_sip_templates()` | • **Headers:** `X-Auth-Token: {{wazo_admin_token}}`, `Wazo-Tenant: {{tenant_uuid}}`. | **Params:** `recurse=true&limit=100&offset=0`<br>**Response `200 OK`:** lọc `items[]` có `label == "global"` và `label == "webrtc"` để lấy `uuid`. |
| `GET /api/confd/1.1/extensions` | Liệt kê tất cả máy lẻ đã cấp trong context để chọn số còn trống.<br>• Backend: `WazoClient.choose_extension_number()` | • **Headers:** `X-Auth-Token: {{wazo_admin_token}}`, `Wazo-Tenant: {{tenant_uuid}}`. | **Params:** `recurse=true&limit=100&offset=0` *(lặp tăng `offset` đến hết `total`)*<br>**Response `200 OK`:** lọc `context == "<tên_context>"`, tập `exten` đã tồn tại. |
| `GET /api/confd/1.1/users/{{user_uuid}}/lines/main/associated/endpoints/sip` *(hoặc `.../lines/{{line_id}}/associated/endpoints/sip`)* | Đọc cấu hình endpoint SIP chính (tên endpoint PJSIP, SIP `username`).<br>• Backend: `WazoClient.repair_managed_sip_name()`<br>• Web: `@wazo/sdk` dùng nhánh `lines/{line_id}/...` để kết nối WebRTC. | • **Headers:** `X-Auth-Token: {{wazo_admin_token}}` (hoặc `{{wazo_user_token}}` cho chính mình), `Wazo-Tenant: {{tenant_uuid}}`. | **Params:** `view=merged`<br>**Response `200 OK`:** trả `uuid` (`{{endpoint_uuid}}`), `name` và `auth_section_options` chứa `["username", "<sip_user>"]`. *(Không chia sẻ giá trị `password` SIP)*. |
| `POST /api/confd/1.1/users` | Tạo đồng bộ: User + Auth + Line + Extension + SIP Endpoint.<br>• Backend: `WazoClient._create_user_with_extension()` & `seed_wazo_test_users.py` | • **Headers:** `X-Auth-Token: {{wazo_admin_token}}`, `Wazo-Tenant: {{tenant_uuid}}`, `Content-Type: application/json`.<br>• Các giá trị `<...>` lấy từ 3 API `GET` `contexts`, `templates`, `extensions` ở trên. | **Khuyến nghị cho người mới:** Dùng `POST {{backend_base}}/api/register` để backend tự chọn số trống và template.<br>**Nếu test thẳng Confd:** Dùng mẫu JSON ở **Mục 1.3.1** ngay dưới bảng.<br>**Response:** `201 Created` trả JSON chứa `uuid` mới; trùng email/username/exten → `409` / `400`. |
| `PUT /api/confd/1.1/users/{{user_uuid}}` | Ghi/cập nhật bộ phận vào trường `description` của user Wazo.<br>• Backend: `WazoClient.synchronize_department_description()` | • **Headers:** `X-Auth-Token: {{wazo_admin_token}}`, `Wazo-Tenant: {{tenant_uuid}}`, `Content-Type: application/json`. | **Body (raw JSON):** `{"description": "AI Transformation Part(SDV)"}` *(chỉ gửi 1 trường, không đụng auth/line)*.<br>**Response:** `204 No Content`. |
| `PUT /api/confd/1.1/endpoints/sip/{{endpoint_uuid}}` | Đồng bộ tên endpoint `name` khớp với SIP `username`.<br>• Backend: `WazoClient.repair_managed_sip_name()` | • **Headers:** `X-Auth-Token: {{wazo_admin_token}}`, `Wazo-Tenant: {{tenant_uuid}}`, `Content-Type: application/json`.<br>• `{{endpoint_uuid}}` lấy từ `GET .../associated/endpoints/sip`. | **Body (raw JSON):** `{"name": "<sip_username_tu_buoc_GET>"}`<br>**Response:** `204 No Content`. |

#### 1.3.1. Mẫu Body JSON đầy đủ cho `POST /api/confd/1.1/users`

```json
{
  "firstname": "Test",
  "lastname": "User Lab",
  "email": "user.lab@samsung.com",
  "description": "AI Transformation Part(SDV)",
  "userfield": "smartcall:register:<sha256_email>",
  "auth": {
    "username": "user.lab",
    "password": "12345",
    "email_address": "user.lab@samsung.com",
    "firstname": "Test",
    "lastname": "User Lab",
    "purpose": "user"
  },
  "lines": [
    {
      "context": "<ten_context_tu_GET_contexts>",
      "extensions": [
        {
          "exten": "<so_may_le_chua_su_dung>",
          "context": "<ten_context_tu_GET_contexts>"
        }
      ],
      "endpoint_sip": {
        "name": "user.lab_<so_may_le>",
        "templates": [
          { "uuid": "<uuid_template_global>" },
          { "uuid": "<uuid_template_webrtc>" }
        ],
        "auth_section_options": [
          ["username", "user.lab_<so_may_le>"],
          ["password", "<sip_secret_ngau_nhien>"]
        ]
      }
    }
  ]
}
```

---

### 1.4. Danh bạ, Yêu thích & Trạng thái Presence (`/api/dird/0.1/...`, `/api/chatd/1.0/...`)

| Method & Endpoint | Mục đích & Nơi code gọi | Headers & Cách lấy giá trị truyền vào | Params / Body & Ví dụ cụ thể trên Postman |
| --- | --- | --- | --- |
| `GET /api/dird/0.1/directories/default/sources` | Lấy danh sách nguồn danh bạ Wazo mà user được phép xem.<br>• Backend: `Directory.contacts()` ([directory.py](../backend/directory.py))<br>• Web: `ContactService.getDirectorySource()` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`. | **Params:** `backend=wazo`<br>**Response `200 OK`:** `{"items": [{"uuid": "...", "name": "wazo_user"}]}` → lưu `items[0].uuid` vào `{{source_uuid}}`, `items[0].name` vào `{{source_name}}`. |
| `GET /api/dird/0.1/backends/wazo/sources/{{source_uuid}}/contacts` | Đọc từng trang danh bạ theo nguồn.<br>• Backend: `Directory.load_rows()` (quét từng trang `limit=100`)<br>• Web: `ContactService.readDirectoryPage()` & `hydrateContactsByUuid()` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`.<br>• `{{source_uuid}}` lấy từ API `sources` ngay trên. | **Params:** `limit=30&offset=0` *(hoặc thêm `search=1001`, hoặc `uuid={{member_a}},{{member_b}}`)*<br>**Response `200 OK`:** `{"items": [...], "total": ..., "filtered": ...}`. Nếu user không có quyền đọc nguồn → `403`. |
| `GET /api/dird/0.1/directories/lookup/default` | Tra chính xác một số máy lẻ thuộc UUID nào ngay trước khi quay số.<br>• Web: `ContactService.verifyDirectoryExtension()` ([contactService.js](../frontend/src/services/data/contactService.js)) | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`. | **Params:** `term=1002` *(thay bằng số máy lẻ có thật)*<br>**Response `200 OK`:** trả cấu trúc `column_types` + `results[].relations.user_uuid` (hoặc `items`). |
| `GET /api/dird/0.1/directories/favorites/default` | Đọc danh sách liên hệ Yêu thích của user.<br>• Web: `ContactService.fetchFavorites()` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`. | **Body:** `none`<br>**Response `200 OK`:** trả `column_types` + `results[]` (chứa `relations.source_entry_id` / `user_uuid`, `source`). |
| `GET /api/chatd/1.0/users/presences` | Đọc trạng thái online/busy/ringing/DND/offline theo danh sách UUID.<br>• Backend: `Directory.status()` (tối đa 60 UUID / `<= 2800` byte)<br>• Web: `ContactService.loadPresencesForContacts()` (lô tối đa 30 UUID) | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`.<br>• `{{member_a}}`, `{{member_b}}` lấy từ danh bạ. | **Params:** `user_uuid={{member_a}},{{member_b}}`<br>**Response `200 OK`:** `{"items": [{"uuid": "...", "state": "available", "do_not_disturb": false, "connected": true, "lines": [{"state": "available"}], "status": "..."}]}`. |
| `PUT /api/dird/0.1/directories/favorites/{{source_name}}/{contact_id}` | Gắn dấu sao Yêu thích cho một đồng nghiệp.<br>• Web: `ContactService.setContactFavorite()` (tự thử lần lượt `source`, `wazo_user`, `wazo`, `source_uuid`, `personal` nếu gặp `404`). | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`.<br>• `{{source_name}}` lấy từ API `sources`; `{contact_id}` là `uuid` (hoặc `rawId`) của đồng nghiệp. | **Body:** `none`<br>**Response:** `204 No Content` (hoặc `200`). Gọi lại `GET .../favorites/default` xác nhận đã xuất hiện. |
| `PUT /api/chatd/1.0/users/{{user_uuid}}/presences` | Đổi trạng thái hiển thị cá nhân & phát tín hiệu điều phối gọi nhóm.<br>• Web: `AuthService.updatePresence()`, `GroupCallService` (`[GROUP:...]`, `[GROUP_STATE:...]`, `[ADD_REQ:...]`, `[LEFT:...]`). | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Content-Type: application/json`.<br>• `{{user_uuid}}` là UUID của chính mình. | **Body mẫu 1 (đổi trạng thái thường):**<br>`{"state": "available", "status": "Sẵn sàng-smartcall-web-postman"}`<br>*(Giá trị `state`: `available`, `away`, `dnd`, `unavailable`)*<br>**Body mẫu 2 (tín hiệu gọi nhóm):**<br>`{"state": "available", "status": "[GROUP:1000:1000,1001,1002][GROUP_STATE:room1:2:1000,1001]"}`<br>**Response:** `204 No Content`. |
| `DELETE /api/dird/0.1/directories/favorites/{{source_name}}/{contact_id}` | Bỏ dấu sao Yêu thích.<br>• Web: `ContactService.setContactFavorite(..., false)` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`. | **Body:** `none`<br>**Response:** `204 No Content`. |

---

### 1.5. Cuộc gọi, Gọi nhóm & Hội nghị Ad-hoc (`/api/calld/1.0/...` & `@wazo/sdk`)

> Lưu ý để test Postman: Các API `calld` yêu cầu **đang có cuộc gọi diễn ra thật** (mở 2–3 máy Web/App bấm gọi trước). Trong lúc cuộc gọi đang kết nối, gọi `GET .../users/me/calls` để lấy `call_id` thật rồi mới chạy `POST`/`PUT`/`DELETE` tiếp theo. *(Calld `call_id` khác với SIP `Call-ID` và khác với `cdr_id`)*.

| Method & Endpoint | Mục đích & Nơi code gọi | Headers & Cách lấy giá trị truyền vào | Params / Body & Ví dụ cụ thể trên Postman |
| --- | --- | --- | --- |
| `GET /api/calld/1.0/users/me/calls` | Lấy danh sách toàn bộ nhánh cuộc gọi đang diễn ra của tài khoản.<br>• Web: `CallControlApi.listActiveCalls()` ([callApi.js](../frontend/src/services/calls/callApi.js)), `RecordingService` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`. | **Body:** `none`<br>**Response `200 OK`:**<br>```json<br>{"items": [{"call_id": "173...-10", "sip_call_id": "...", "status": "Up", "bridges": [], "talking_to": {"173...-11": "<peer_uuid>"}}]}<br>```<br>Copy `call_id` nhánh 1 vào `{{call_id}}` và nhánh 2 vào `{{other_call_id}}`. |
| `POST /api/calld/1.0/users/me/conferences/adhoc` | Host ghép các nhánh đã nhấc máy thành hội nghị Ad-hoc.<br>• Web: `CallControlApi.createConference()` trong `GroupCallService` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Content-Type: application/json`.<br>• `{{call_id}}`, `{{other_call_id}}` lấy từ `GET .../users/me/calls` ở trên. | **Body (raw JSON):**<br>```json<br>{"host_call_id": "{{call_id}}", "participant_call_ids": ["{{other_call_id}}"]}<br>```<br>**Response `201 Created` / `200 OK`:** `{"conference_id": "<conf_uuid>"}` → lưu vào `{{conference_id}}`. |
| `PUT /api/calld/1.0/users/me/conferences/adhoc/{{conference_id}}/participants/{{other_call_id}}` | Ghép thêm nhánh mới vào hội nghị Ad-hoc đang mở.<br>• Web: `CallControlApi.addConferenceParticipant()` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`.<br>• `{{conference_id}}` lấy từ `POST .../adhoc`; `{{other_call_id}}` là `call_id` của người mới nghe máy. | **Body:** `none`<br>**Response:** `204 No Content`. Kiểm tra qua WebSocket sự kiện `adhoc_conference_participant_joined`. |
| `DELETE /api/calld/1.0/users/me/conferences/adhoc/{{conference_id}}` | Giải tán toàn bộ hội nghị Ad-hoc (ngắt tất cả nhánh tham gia khi host cúp máy).<br>• Web: `CallControlApi.deleteConference()` & `cleanupSessionCalls()` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`. | **Body:** `none`<br>**Response:** `204 No Content`. |
| `DELETE /api/calld/1.0/users/me/calls/{{call_id}}` | Ngắt/cúp một nhánh cuộc gọi cụ thể trên server.<br>• Web: `CallControlApi.hangupServerCall()` & `cleanupSessionCalls()` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`. | **Body:** `none`<br>**Response:** `204 No Content`. Gọi lại `GET .../users/me/calls` để thấy `call_id` đó biến mất. |
| **WebRTC SDK `@wazo/sdk`** + `WSS {{wazo_ws}}/api/asterisk/ws` | Mở đường tiếng WebRTC, đăng ký SIP, nghe/gọi/DTMF.<br>• Web: `CallService` (`Phone.connect`, `call(ext, false)`, `accept`, `reject`, `hangup`, `mute`, `unmute`, `sendDTMF`) | Không test được bằng Postman HTTP vì cần SDP/RTP âm thanh trình duyệt. | Theo dõi trực tiếp tại **DevTools → Network → WS** trên tab `/calls` (filter `asterisk/ws`) để xem gói SIP INVITE / 200 OK / BYE. |

---

### 1.6. Ghi âm, Lịch sử cuộc gọi (CDR) & WebSocket Realtime

| Method & Endpoint | Mục đích & Nơi code gọi | Headers & Cách lấy giá trị truyền vào | Params / Body & Ví dụ cụ thể trên Postman |
| --- | --- | --- | --- |
| `PUT /api/calld/1.0/users/me/calls/{{call_id}}/record/start` *(Fallback `PUT /api/calld/1.0/calls/{{call_id}}/record/start`)* | Bắt đầu ghi âm cuộc gọi trên Asterisk.<br>• Web: `RecordingService.startRecording()` ([recordingService.js](../frontend/src/services/audio/recordingService.js)) — gọi `/users/me/calls/...` trước, gặp `404` tự fallback sang `/calls/...`. | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`.<br>• `{{call_id}}` lấy từ `GET .../users/me/calls` lúc đang nói chuyện. | **Body:** `none`<br>**Response:** `204 No Content` / `200 OK`. Nếu tài khoản thiếu quyền `calld.calls.record` → trả `403`. |
| `PUT /api/calld/1.0/users/me/calls/{{call_id}}/record/stop` *(Fallback `PUT /api/calld/1.0/calls/{{call_id}}/record/stop`)* | Dừng ghi âm cuộc gọi.<br>• Web: `RecordingService.stopRecording()` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`. | **Body:** `none`<br>**Response:** `204 No Content` / `200 OK`. |
| `GET /api/call-logd/1.0/users/me/cdr` | Tải lịch sử cuộc gọi (CDR) kèm metadata file ghi âm.<br>• Web: `HistoryService.getHistory()` ([historyService.js](../frontend/src/services/data/historyService.js)) tải `limit=100`. | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: application/json`. | **Params:** `limit=20&order=start&direction=desc`<br>**Response `200 OK`:** trả `items[]` có `id` (`{{cdr_id}}`), `start`, `duration`, `answered`, `call_direction`, `source_extension`, `destination_extension`, `source_user_uuid`, `destination_user_uuid`, `recordings[0].uuid` (`{{recording_uuid}}`). |
| `GET /api/call-logd/1.0/users/me/cdr/{{cdr_id}}/recordings/{{recording_uuid}}/media` | Tải luồng audio file ghi âm về phát hoặc lưu.<br>• Web: `RecordingService.getAudioUrlForCall()` & `downloadRecordingForCall()` | • **Headers:** `X-Auth-Token: {{wazo_user_token}}`, `Accept: */*`.<br>• `{{cdr_id}}` & `{{recording_uuid}}` lấy từ API CDR ngay trên. | **Thao tác Postman:** Bấm mũi tên cạnh nút Send → **Send and Download** để lưu file âm thanh.<br>**Response:** `200 OK`, header `Content-Type: audio/...`. |
| `WSS {{wazo_ws}}/api/websocketd/?token={{wazo_user_token}}&version=2` | Kênh WebSocket nhận toàn bộ sự kiện cuộc gọi, hội nghị, presence theo thời gian thực.<br>• Web: `EventConnection` ([wazoEvents.js](../frontend/src/services/realtime/wazoEvents.js)) | • Mở trong Postman bằng **New → WebSocket**.<br>• Token truyền thẳng trên query `token={{wazo_user_token}}`. | Sau khi bấm **Connect**, gửi lần lượt:<br>1) `{"op":"subscribe","data":{"event_name":"<ten_event>"}}` cho 12 event app lắng nghe: `call_created`, `call_answered`, `call_updated`, `call_ended`, `adhoc_conference_created`, `adhoc_conference_deleted`, `adhoc_conference_participant_joined`, `adhoc_conference_participant_left`, `conference_user_participant_joined`, `conference_user_participant_left`, `chatd_presence_updated`, `chatd_user_presence_updated`.<br>2) Cuối cùng gửi `{"op":"start"}` rồi thao tác cuộc gọi trên Web/App để xem JSON event đẩy về. |

---

## Phần 2. Các API SmartCall tự viết & Public cho App / Web (`{{backend_base}}/api/...`)

Tất cả endpoint dưới đây do Backend FastAPI trong thư mục `backend/` viết thêm và công bố để App Android / Web Client / Postman gọi tới.

### 2.1. Tổng quan toàn bộ cổng đang public + Khác biệt với cổng nội bộ trình duyệt

| Nhóm API | Các Endpoint | Ai gọi & Yêu cầu xác thực | Chú ý `Origin` (Middleware `protect_response`) |
| --- | --- | --- | --- |
| **Kiểm tra dịch vụ** | `GET /api/health` | Mọi client (không cần token/key). | Phương thức `GET` không kiểm tra `Origin`. |
| **Proxy Ảnh đại diện** | `GET /api/avatar` | Web (`<UserAvatar>`) và App Android. Không bắt buộc header token. | Phương thức `GET` không kiểm tra `Origin`. |
| **Cổng Wrapper Admin & Đăng ký nhanh** | `GET /api/wrapper/contexts`<br>`POST /api/wrapper`<br>`GET \| POST /api/register/check-email`<br>`POST /api/register` | App Android, Web thử nghiệm, Postman.<br>Bắt buộc `X-SmartCall-Test-Key: {{wrapper_test_key}}`. | **Postman / App Android:** không gửi `Origin` (`origin is None`) → backend **cho đi qua**.<br>**Trình duyệt:** `Origin` bắt buộc bằng `{{smartcall_origin}}`, sai → `403 ORIGIN_INVALID`. |
| **Danh bạ SmartCall** | `GET /api/directory/contacts`<br>`GET /api/directory/departments`<br>`GET /api/directory/members` | App Android & Web (`ContactService`).<br>Bắt buộc `X-Auth-Token: {{wazo_user_token}}`. | Phương thức `GET` không kiểm tra `Origin`. |
| **URL danh bạ ngắn** | `GET /api/user`<br>`GET /api/department`<br>`GET /api/department/user`<br>`GET /api/favorite/user` | App Android, Web và Postman. Bắt buộc `X-Auth-Token: {{wazo_user_token}}`. [Hướng dẫn tích hợp](#bốn-api-danh-bạ-cho-app-và-web) | Phương thức `GET` không kiểm tra `Origin`. |
| **Nhóm gọi cá nhân** | `GET \| POST /api/call-groups`<br>`PUT \| DELETE /api/call-groups/{group}` | App Android & Web (`CallGroupsView`).<br>Bắt buộc `X-Auth-Token: {{wazo_user_token}}`. | **Postman / App Android:** `POST`, `PUT`, `DELETE` được phép khi `origin is None`.<br>**Trình duyệt:** bắt buộc `Origin == {{smartcall_origin}}`. |
| **Single ID OIDC *(chỉ dành cho trình duyệt Web)*** | `GET /api/auth/login`, `callback`, `user_info`, `idp-logout/continue`; `POST /api/auth/wazo-session`, `logout`, `idp-logout` | Chỉ trình duyệt Web SSO (dùng Cookie `smartcall_session` + `X-CSRF-Token`). | Xem chi tiết ở **Phần 3**. |

> **Cảnh báo chung về CORS/Method HTTP ở tầng FastAPI:** Nếu gửi một HTTP method mà FastAPI không khai báo `@router.<method>` cho URL đó (ví dụ gửi `GET /api/wrapper` hay `DELETE /api/avatar`), FastAPI trả ngay **`405 Method Not Allowed`** trước khi vào hàm xử lý. Riêng `POST /api/wrapper` lại mang method Wazo thực tế nằm bên trong **body JSON** (`"method": "GET" | "POST" | ...`) — đây là nơi tập trung nhiều quy tắc validate/cấm nhất.

---

### 2.2. `GET /api/health` — Kiểm tra tình trạng Backend

#### A. Cách dùng & Test
| Method & URL | Mô tả | Web / App / Postman | Request & Response mẫu |
| --- | --- | --- | --- |
| `GET {{backend_base}}/api/health` | Kiểm tra FastAPI (và Vite proxy nếu gọi `{{smartcall_origin}}/api/health`) đang chạy. | Không cần header xác thực. | **Request:** Không params, không body.<br>**Response `200 OK`:** `{"status": "ok"}`, header `Cache-Control: no-store`. |

#### B. Validate & Method bị cấm / Nếu bỏ hết Validate
- **Hiện đang cấm:** Chỉ hỗ trợ `GET`. Gửi `POST / PUT / DELETE / PATCH` trả `405 Method Not Allowed`.
- **Nếu bỏ validate:** Không ảnh hưởng rủi ro dữ liệu vì endpoint chỉ trả `{"status": "ok"}` tĩnh (vốn đã không đọc DB hay lộ cấu hình).

---

### 2.3. `GET /api/avatar` — Proxy tải ảnh đại diện nội bộ ([backend/avatar.py](../backend/avatar.py))

#### A. Method hỗ trợ, Cách lấy biến & Ví dụ Postman / Web / App
- **Cách hoạt động:** Do máy chủ ảnh nội bộ (`SMARTCALL_AVATAR_BASE_URL`, mặc định `http://oneai.sdv.com`) chạy HTTP dễ bị trình duyệt chặn Mixed Content trên HTTPS, backend SmartCall tải hộ ảnh và trả thẳng nhị phân ảnh kèm header cache `public, max-age=86400`.
- **Cách lấy giá trị truyền vào:**
  - `id`: lấy từ **email** của user hoặc đồng nghiệp (ví dụ `test.user@samsung.com` hoặc phần trước `@` là `test.user`). Hàm `parse_avatar_id()` sẽ tự cắt phần trước `@` thành `clean_id`.
  - `size`: chọn 1 trong 5 kích thước `sm`, `md`, `lg`, `xl`, `org` (mặc định `sm`).
- **Gọi trên Web:** `<img src="/api/avatar?id=test.user&size=sm">` (dùng qua `buildAvatarUrl(email, size)` trong [frontend/src/utils/avatar.js](../frontend/src/utils/avatar.js)).
- **Gọi trên App Android (Glide/Coil/Picasso):** trỏ URL ảnh tới `https://<smartcall-domain>/api/avatar?id=test.user&size=md` (không cần `X-Auth-Token`).
- **Test trên Postman:**
  - **Method & URL:** `GET {{backend_base}}/api/avatar?id=test.user@samsung.com&size=md`
  - **Headers:** Không cần.
  - **Response `200 OK`:** trả binary ảnh (`Content-Type: image/jpeg` hoặc `image/png`, `X-Content-Type-Options: nosniff`).
  - **Response `404 Not Found`:** `{"detail": "File not found"}` (hoặc JSON từ máy chủ ảnh) nếu nhân viên chưa có ảnh.

#### B. Các Validate & Trường hợp đang bị CẤM hiện tại
| Kiểm tra đang bật trong [avatar.py](../backend/avatar.py) | Điều kiện hợp lệ | Nếu vi phạm trả lỗi gì |
| --- | --- | --- |
| Method HTTP | Chỉ hỗ trợ `GET`. | `405 Method Not Allowed` với `POST/PUT/DELETE`. |
| Kiểm tra `id` (`parse_avatar_id`) | Sau khi bỏ phần `@domain`: dài `1..128`, khác `.` và `..`, chỉ khớp regex `^[a-zA-Z0-9._-]+$` (cấm `/`, `\`, `?`, `#`, khoảng trắng, `%`). | `400 Bad Request` (`Invalid avatar id`). |
| Kiểm tra `size` (`parse_avatar_size`) | Chỉ nhận `sm`, `md`, `lg`, `xl`, `org` (chữ thường sau khi trim). | `400 Bad Request` (`Invalid avatar size`). |
| Kiểu file trả về từ máy chủ ảnh (`ALLOWED_IMAGE_TYPES`) | Chỉ nhận `image/jpeg`, `image/jpg`, `image/png`, `image/webp`, `image/gif` (hoặc `404` / `application/json` lỗi). | `502 Bad Gateway` (`Avatar upstream error`) nếu trả về HTML/JS/binary lạ. |
| Dung lượng tối đa (`MAX_AVATAR_BYTES`) | Tối đa `5 MB` (`5 * 1024 * 1024` bytes). | `502 Bad Gateway` (`Avatar image too large`). |

#### C. Nếu BỎ HẾT Validate trên `/api/avatar` thì gọi được những gì?
1. **Path Traversal / SSRF nội bộ:** Người gọi có thể truyền `id=../../../admin/secret` hoặc chèn `?param=...` / `#` vào URL gọi tới `avatar_base_url` (`http://oneai.sdv.com/api/file_handle/get_file/avatar/...`), đọc các endpoint/file khác nằm trên máy chủ nội bộ đó thay vì chỉ đọc ảnh avatar!
2. **Stored/Reflected XSS hoặc tải file khổng lồ:** Nếu bỏ lọc `ALLOWED_IMAGE_TYPES` và `MAX_AVATAR_BYTES`, một file HTML/SVG chứa script hoặc file hàng trăm MB từ upstream sẽ bị proxy trả thẳng về trình duyệt Web cùng domain SmartCall.
> **Kết luận khuyến nghị:** Nên **giữ nguyên validate** trên `/api/avatar` (chỉ có 2 check nhẹ không gây cản trở test: regex `id` + whitelist `size` + check MIME ảnh).

---

### 2.4. `GET /api/wrapper/contexts` — Cổng đọc nhanh Context (bản tương thích pilot)

#### A. Cách dùng & Test
| Method & URL | Mục đích & Cách lấy biến | Headers & Params | Response mẫu |
| --- | --- | --- | --- |
| `GET {{backend_base}}/api/wrapper/contexts` | Đọc nhanh danh sách context trên Wazo bằng token quản trị backend (chỉ xuất 5 trường công khai `uuid`, `name`, `label`, `type`, `enabled`). | • **Headers:** `X-SmartCall-Test-Key: {{wrapper_test_key}}`, `Accept: application/json`<br>• **Params:** `limit=30&offset=0` | **Response `200 OK`:**<br>```json<br>{"items": [{"uuid": "...", "name": "internal", "label": "Incall/Internal", "type": "internal", "enabled": true}], "total": 2, "offset": 0}<br>``` |

#### B. Validate đang bật & Nếu bỏ hết Validate
- **Hiện đang cấm:** chỉ hỗ trợ `GET`; thiếu `SMARTCALL_WAZO_WRAPPER_TEST_KEY` → `404`; sai key → `401`; `limit` ngoài `1..50` hoặc `offset` ngoài `0..10000` → `422`; chỉ gọi `recurse=False` và tự lọc bỏ mọi field ngoài 5 field nêu trên.
- **Nếu bỏ hết validate:** ai ngoài mạng cũng gọi được không cần key, có thể truyền `limit=100000`, và đọc được toàn bộ `user_ranges` hay các field nội bộ khác của context.

---

### 2.5. `POST /api/wrapper` — Cổng Proxy Admin Wazo ([backend/main.py](../backend/main.py), [backend/wazo.py](../backend/wazo.py))

> Đây là API linh hoạt nhất dành cho App/Web/Postman khi cần gọi sang Wazo bằng **token quản trị hệ thống** (ví dụ đọc `description` hoặc hồ sơ user khác mà token user thường bị Wazo trả `403`).

#### A. Các Method hỗ trợ & Cách test trên Postman / Web / App

- **Method HTTP ngoài vỏ endpoint:** Chỉ nhận **`POST {{backend_base}}/api/wrapper`** (nếu gọi `GET`, `PUT`, `DELETE`, `PATCH` trực tiếp vào URL `/api/wrapper` sẽ nhận `405 Method Not Allowed`).
- **Method Wazo truyền trong JSON (`body.method`):** Hỗ trợ **`GET`**, **`POST`**, **`PUT`**, **`DELETE`**, **`PATCH`**.
- **5 nhánh Wazo được mở (`WRAPPER_ALLOWED_PREFIXES`):**
  1. `/api/confd/1.1/...`
  2. `/api/dird/0.1/...`
  3. `/api/chatd/1.0/...`
  4. `/api/calld/1.0/...`
  5. `/api/call-logd/1.0/...`

| Thao tác qua `POST /api/wrapper` (`method` bên trong JSON) | Cách lấy giá trị truyền vào & Ví dụ Body JSON trên Postman | Response kỳ vọng |
| --- | --- | --- |
| **`GET` — Đọc danh sách user Confd** | Không cần biến ngoài; chạy bước này để lấy `uuid` (`{{target_user_uuid}}`, `{{member_a}}`, `{{member_b}}`).<br>```json<br>{"method": "GET", "path": "/api/confd/1.1/users", "query": {"limit": 20, "offset": 0, "recurse": true}}<br>``` | `200 OK`: trả `items[]` gồm `uuid`, `firstname`, `lastname`, `email`, `description`, `lines`, đã tự lọc bỏ `auth`, `password`, `userfield`. |
| **`GET` — Đọc hồ sơ + `description` của user khác** | `{{target_user_uuid}}` lấy từ `items[].uuid` ở request trên.<br>```json<br>{"method": "GET", "path": "/api/confd/1.1/users/{{target_user_uuid}}", "query": {"view": "directory"}}<br>``` | `200 OK`: trả thông tin user mục tiêu (user thường gọi thẳng Wazo sẽ `403`, gọi qua Wrapper thành công `200`). |
| **`GET` — Đọc `contexts` / `SIP templates` / `extensions` / `Dird` / `Chatd` / `Calld` / `CDR`** | Đổi `path` tương ứng:<br>• Contexts: `"/api/confd/1.1/contexts"` *(bắt buộc `query` khớp `limit 1..50`, `offset 0..10000`)*<br>• SIP Templates *(nhánh duy nhất của `endpoints/sip` được mở)*: `"/api/confd/1.1/endpoints/sip/templates"`<br>• Nguồn Dird: `"/api/dird/0.1/backends/wazo/sources"`<br>• Presence: `"/api/chatd/1.0/users/presences"` với `"query": {"user_uuid": "{{member_a}}"}`<br>• Cuộc gọi đang chạy: `"/api/calld/1.0/calls"` | `200 OK` (đã lọc bỏ trường nhạy cảm và lọc giữ bản ghi thuộc đúng `tenant_uuid`). |
| **`POST` — Gọi lệnh tạo/thao tác Wazo nằm trong vùng mở** | Ví dụ gọi qua Calld / Confd không thuộc nhóm bị chặn (không dùng `path` chứa `/auth/` hay `/password`):<br>```json<br>{"method": "POST", "path": "/api/confd/1.1/users/{{target_user_uuid}}/services/dnd", "body": {"enabled": true}}<br>``` *(hoặc tạo tài nguyên Confd/Dird khác ngoài danh sách chặn)*. | `200` / `201` hoặc `{"ok": true, "status": 204}`. |
| **`PUT` / `PATCH` — Cập nhật `description` hoặc cấu hình không nhạy cảm** | `{{target_user_uuid}}` lấy từ bước `GET users`. **Lưu ý không gửi key `auth`, `password`, `secret`, `userfield` trong `body`.**<br>```json<br>{"method": "PUT", "path": "/api/confd/1.1/users/{{target_user_uuid}}", "body": {"description": "AI Transformation Part(SDV)"}}<br>``` | `200 OK` với JSON `{"ok": true, "status": 204}` (khi Wazo trả `204`). |
| **`DELETE` — Xóa tài nguyên phụ (không nằm trong danh sách bảo vệ)** | Ví dụ xóa mục ngoài `/users`, `/contexts`, `/extensions`, `/tenants`, `/trunks`...: ví dụ cắt một cuộc gọi `DELETE /api/calld/1.0/calls/{{call_id}}` hoặc xóa favorite Dird.<br>```json<br>{"method": "DELETE", "path": "/api/calld/1.0/calls/{{call_id}}"}<br>``` | `200 OK` với JSON `{"ok": true, "status": 204}`. |

- **Cách gọi từ Web (`fetch`):**
  ```js
  const res = await fetch('/api/wrapper', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-SmartCall-Test-Key': testKey },
    body: JSON.stringify({ method: 'GET', path: `/api/confd/1.1/users/${uuid}`, query: { view: 'directory' } }),
  })
  ```
- **Cách gọi từ Android (Java Retrofit):** `@POST("api/wrapper") Call<JsonElement> callWrapper(@Header("X-SmartCall-Test-Key") String testKey, @Body WrapperRequest body);` (chi tiết đầy đủ xem tại **Mục 2.9**).

#### B. Toàn bộ các quy tắc Validate & Những thứ đang bị CẤM ở `POST /api/wrapper`

| Lớp kiểm tra ([main.py](../backend/main.py), [wazo.py](../backend/wazo.py)) | Cái gì đang bị CẤM / Chặn ngay hiện tại | Mã lỗi trả về |
| --- | --- | --- |
| **1. Key & Origin** | • Chưa cấu hình `SMARTCALL_WAZO_WRAPPER_TEST_KEY` trên backend.<br>• Sai header `X-SmartCall-Test-Key`.<br>• Có gửi header `Origin` nhưng khác `SMARTCALL_PUBLIC_ORIGIN` (chặn CSRF trình duyệt lạ). | • `404 WRAPPER_DISABLED`<br>• `401 WRAPPER_KEY_INVALID`<br>• `403 ORIGIN_INVALID` |
| **2. Schema ngoài (`WazoWrapperCommand`)** | • Gửi thừa key ngoài `{method, path, query, body}` (`extra="forbid"`).<br>• `query` có `> 50` tham số, key dài `> 100`, hoặc value là object/mảng lồng nhau.<br>• Truyền body JSON cho `method = "GET"` hoặc `"HEAD"`. | • `422 ValidationError`<br>• `422 WRAPPER_QUERY_TOO_LARGE`<br>• `422 WRAPPER_INVALID_QUERY`<br>• `422 WRAPPER_INVALID_BODY` |
| **3. Method bên trong JSON (`WRAPPER_METHODS`)** | Cấm mọi method ngoài `{GET, POST, PUT, DELETE, PATCH}` (ví dụ `HEAD`, `OPTIONS`, `TRACE`). | `403 WRAPPER_OPERATION_FORBIDDEN` |
| **4. Chống giả mạo đường dẫn** | Cấm `path` không bắt đầu bằng `/`, chứa `//`, `?`, `#`, `\`, `://`, ký tự điều khiển, `.` hoặc `..` (kể cả URL-encode 2 lớp như `%252e%252e`). Tham số query phải đưa vào field `"query"`, không ghép `?a=b` vào `"path"`. | `403 WRAPPER_OPERATION_FORBIDDEN` |
| **5. Chặn toàn bộ dịch vụ Wazo ngoài 5 prefix** | **Cấm hoàn toàn** `/api/auth/0.1/*` (Auth), `/api/websocketd/*`, `/api/webhookd/*`, `/api/provd/*`, `/api/amid/*`, `/api/agentd/*`, `/api/setupd/*`... | `403 WRAPPER_OPERATION_FORBIDDEN` |
| **6. Cấm đọc/sửa/xóa SIP Endpoint (`/endpoints/sip`)** | Cấm toàn bộ `GET/POST/PUT/DELETE/PATCH` vào `/api/confd/1.1/endpoints/sip*`, **ngoại trừ duy nhất** `GET /api/confd/1.1/endpoints/sip/templates` và `.../templates/...`. | `403 WRAPPER_OPERATION_FORBIDDEN` |
| **7. Cấm đường dẫn xác thực phụ (`WRAPPER_BLOCKED_FRAGMENTS`)** | Cấm mọi `path` có chứa `/password`, `/tokens`, hoặc `/sessions` ở bất kỳ microservice nào. | `403 WRAPPER_OPERATION_FORBIDDEN` |
| **8. Cấm hạ tầng tổng đài (`WRAPPER_FORBIDDEN_CONF_ROOTS`)** | Cấm mọi `GET/POST/PUT/DELETE/PATCH` vào `/api/confd/1.1/tenants`, `/trunks`, `/registers`, `/wizard`, `/incalls`, `/outcalls` (và mọi sub-path dưới chúng). | `403 WRAPPER_OPERATION_FORBIDDEN` |
| **9. Bảo vệ tài khoản User khi `PUT` / `PATCH`** | Khi `PUT` hoặc `PATCH` vào `/api/confd/1.1/users` hoặc `/users/{id}`, cấm gửi trong `body` bất kỳ key nào thuộc: `auth`, `password`, `secret`, `auth_section_options`, `userfield`, `token`, `refresh_token`, `session_uuid`. | `403 WRAPPER_OPERATION_FORBIDDEN` |
| **10. Cấm `DELETE` tài nguyên cốt lõi (`WRAPPER_DESTRUCTIVE_CONF_RESOURCES`)** | Cấm `DELETE` vào `/api/confd/1.1/users`, `/contexts`, `/extensions` (và `/{id}` ngay dưới chúng). | `403 WRAPPER_OPERATION_FORBIDDEN` |
| **11. Ngoại lệ `GET /api/confd/1.1/contexts`** | Nếu gọi đường dẫn này qua `/api/wrapper`, backend chặn lại và chuyển về `list_wrapper_contexts()` (chỉ cho `limit` `1..50`, `offset` `0..10000`, ép `recurse=False` và chỉ trả 5 field). | `422` nếu truyền thêm query như `recurse=true`. |
| **12. Lọc dữ liệu trả về (`sanitize_wrapper_payload`)** | Tự động xóa khỏi JSON trả về các key: `auth`, `password`, `secret`, `auth_section_options`, `userfield`, `token`, `refresh_token`, `session_uuid`. Tự loại hoặc chặn `403 WRAPPER_TENANT_FORBIDDEN` nếu dữ liệu trả về khác `SMARTCALL_WAZO_TENANT_UUID`. | `403 WRAPPER_TENANT_FORBIDDEN` hoặc tự xóa key khỏi response. |

#### C. Nếu BỎ HẾT Validate ở `POST /api/wrapper` thì ta gọi được những gì?

> Đây là câu trả lời trực tiếp để bạn cân nhắc nên giữ chặn gì và mở gì: vì Wrapper chạy bằng **token Admin tối cao của Wazo**, nếu bỏ toàn bộ validate (`validate_wrapper_command`, `sanitize_wrapper_payload`, check `tenant_uuid` và check `X-SmartCall-Test-Key`), chỉ gửi key (hoặc thậm chí bỏ luôn key) là Wrapper biến thành **cổng Admin toàn quyền thẳng vào tổng đài Wazo**:

| Nếu bỏ validate mục nào | Sẽ gọi thêm được những gì (quyền thực tế trên Wazo) | Mức độ rủi ro khi vận hành thật |
| --- | --- | --- |
| **Bỏ chặn prefix `/api/auth/0.1/*` + `/tokens` + `/sessions` + `/password`** | • Tạo/đọc/xóa token & session của **bất kỳ user nào trên Wazo** (kể cả admin khác).<br>• Đặt lại mật khẩu của bất kỳ user nào (`POST /api/auth/0.1/users/password/reset`).<br>• Đọc/sửa ACL Policy, Group quyền admin trên Wazo. | **Rất cao:** ai gọi được Wrapper sẽ chiếm quyền bất kỳ tài khoản nào hoặc tự tạo token admin vĩnh viễn. |
| **Bỏ chặn `/endpoints/sip` & bỏ `sanitize_wrapper_payload`** | • Đọc thẳng **`password` / `secret` SIP PJSIP** của tất cả nhân viên.<br>• Dùng SIP credential đó cấu hình phần mềm SIP bên ngoài để **giả danh máy lẻ của người khác gọi ra/nghe lén cuộc gọi đến**.<br>• Sửa cấu hình transport/codec làm mất tiếng WebRTC. | **Rất cao:** lộ credential SIP của toàn công ty. |
| **Bỏ chặn `/tenants`, `/trunks`, `/incalls`, `/outcalls`, `/registers`, `/wizard`** | • Đọc/sửa/xóa cấu hình **đầu nối SIP viễn thông (Trunk)**, định tuyến gọi ra ngoài (`outcalls`), định tuyến số hotline gọi vào (`incalls`), tạo/xóa `tenant`. | **Rất cao:** có thể làm sập toàn bộ luồng gọi ra/vào của tổng đài hoặc lộ thông tin kết nối viễn thông. |
| **Bỏ chặn `DELETE` `/users`, `/contexts`, `/extensions`** | • Xóa sạch tài khoản nhân viên (`DELETE /api/confd/1.1/users/{uuid}`), xóa dải số máy lẻ, xóa context đang dùng. | **Cao:** mất tài khoản thật & cấu hình máy lẻ đang chạy. *(Lưu ý: hiện tại `POST /api/confd/1.1/users` và `PUT/DELETE /api/confd/1.1/lines/{id}` vẫn chưa bị chặn nếu gọi qua Wrapper)*. |
| **Bỏ chặn key nhạy cảm khi `PUT/PATCH /users`** | • Đổi `auth.password` hoặc ghi đè `userfield` (`smartcall:sso:...`) của tài khoản người khác để cướp liên kết Single ID. | **Cao:** chiếm quyền liên kết tài khoản SSO. |
| **Bỏ kiểm tra `tenant_uuid` & path traversal (`..`, `?`, `#`)** | • Nếu server Wazo phục vụ nhiều tenant (nhiều đơn vị/phòng thử), có thể dùng `..` hoặc truyền query sang tenant khác đọc/sửa dữ liệu ngoài phạm vi tenant được cấp. | **Trung bình – Cao** (tùy tổng đài có nhiều tenant hay chỉ 1 tenant). |
| **Bỏ `X-SmartCall-Test-Key`** | • Bất kỳ ai truy cập được URL backend đều có toàn quyền Admin Wazo mà không cần đăng nhập hay khóa bí mật. | **Tuyệt đối không nên bỏ** ở môi trường công ty/public (trừ khi đã thay bằng chữ ký/JWT riêng của App). |

---

### 2.6. `GET / POST /api/register/check-email` và `POST /api/register` — Kiểm tra email & Đăng ký / Lấy token nhanh ([backend/wazo.py](../backend/wazo.py))

#### A. Các Method hỗ trợ, Cách lấy biến & Ví dụ Postman / Web / App

| Method & URL | Chức năng & Cách lấy biến | Headers & Params/Body mẫu | Response kỳ vọng |
| --- | --- | --- | --- |
| `GET {{backend_base}}/api/register/check-email` | Kiểm tra nhanh `email` đã có trên Wazo chưa qua query URL; nếu đã có và active thì **tự đăng nhập trả luôn `token`, `refresh_token`**.<br>• `{{test_email}}`: email thử theo domain cho phép (ví dụ `postman.test01@samsung.com`). | • **Headers:** `X-SmartCall-Test-Key: {{wrapper_test_key}}`, `Accept: application/json`<br>• **Params:** `email={{test_email}}&client_id=postman-lab` *(hỗ trợ `GET`, không truyền `password` qua query URL)*. | **Chưa có email (`200 OK`):**<br>`{"exists": false, "email": "...", "authenticated": false, "reason": "", "token": "", "refresh_token": "", "user": null}`<br>**Đã có email (`200 OK`):**<br>`{"exists": true, "authenticated": true, "token": "...", "refresh_token": "...", "user": {"user_uuid", "username", "email", "firstname", "lastname", "department", "description", "extension", "enabled"}}` |
| `POST {{backend_base}}/api/register/check-email` | Giống `GET` ở trên nhưng truyền JSON qua Body để không lộ email lên access log và hỗ trợ gửi thêm `"password"` (tùy chọn). | • **Headers:** `X-SmartCall-Test-Key: {{wrapper_test_key}}`, `Content-Type: application/json`<br>• **Body (raw JSON):**<br>`{"email": "{{test_email}}", "client_id": "smartcall-android"}` *(tùy chọn thêm `"password": "..."`)*. | Giống `GET check-email`. Nếu user đang bị khóa (`enabled=false`) trả `exists: true, authenticated: false, reason: "WAZO_USER_DISABLED", token: ""`. |
| `POST {{backend_base}}/api/register` | • **Nếu email chưa có:** Tạo mới đồng bộ User + Auth + Line + Extension trống + Endpoint SIP WebRTC + ghi `description` + đăng nhập trả `token`.<br>• **Nếu email đã có:** Giữ nguyên số máy lẻ cũ, cập nhật `description` (nếu có gửi `department`) và trả thông tin + `token` để dùng ngay (không bị `409`). | • **Headers:** `X-SmartCall-Test-Key: {{wrapper_test_key}}`, `Content-Type: application/json`<br>• **Body tạo mới (raw JSON):**<br>```json<br>{<br>  "firstname": "Test",<br>  "lastname": "User 01",<br>  "username": "postman.test01",<br>  "email": "{{test_email}}",<br>  "department": "{{test_department}}",<br>  "client_id": "smartcall-android"<br>}<br>```<br>*(Có thể bỏ `username` để tự lấy phần trước `@`. Nếu email đã có sẵn, chỉ cần gửi `{"email": "{{test_email}}"}`)*. | **Tạo mới (`200 OK`):** trả `created: true, exists: false, authenticated: true, user_uuid, username, extension, description, token, refresh_token`.<br>**Đã tồn tại (`200 OK`):** trả `created: false, exists: true, authenticated: true` cùng thông tin & token.<br>**Email mới nhưng trùng `username` của user khác:** trả `409 WAZO_USERNAME_EXISTS`. |

- **Cách gọi từ Web / App Android:** tương tự `POST /api/wrapper`, gọi `/api/register/check-email` và `/api/register` kèm header `X-SmartCall-Test-Key` (và không hardcode test key lên bản phát hành chính thức).

#### B. Validate & Method bị cấm hiện tại
- **Method bị cấm:**
  - `/api/register/check-email`: chỉ hỗ trợ `GET`, `POST`. Gửi `PUT`, `DELETE`, `PATCH` → `405 Method Not Allowed`.
  - `/api/register`: chỉ hỗ trợ `POST`. Gửi `GET`, `PUT`, `DELETE`, `PATCH` → `405 Method Not Allowed`.
- **Các validate đang bật:**
  1. `X-SmartCall-Test-Key` bắt buộc (`401`/`404`) và `Origin` nếu có phải khớp `SMARTCALL_PUBLIC_ORIGIN` (`403`).
  2. `extra="forbid"`: gửi field lạ ngoài schema (`CheckRegisterEmailRequest`, `RegisterUserRequest`) → `422`.
  3. Email phải hợp lệ và tên miền phải thuộc `SMARTCALL_ALLOWED_EMAIL_DOMAINS` (mặc định `samsung.com`), sai → `403 EMAIL_NOT_ALLOWED`.
  4. `SMARTCALL_WAZO_PROVISIONING_ENABLED` phải bật (`409 WAZO_DISABLED`).
  5. Khi tạo mới trên `/api/register`: bắt buộc đủ `firstname` và `lastname` khác rỗng (`422 REGISTER_NAME_INVALID`); `username` chỉ cho `a-z0-9._+-`, không kết thúc bằng `.`, không chứa `..` (`422 REGISTER_USERNAME_INVALID`); `client_id` khớp `^[a-zA-Z0-9_-]+$` dài `3..100`.
  6. Chống tranh chấp: dùng **Redis lock** theo tenant (`409 WAZO_PROVISION_BUSY` nếu đang cấp phát song song); chặn tài khoản bị khóa `enabled=false` hoặc khác tenant (`403 WAZO_USER_UNAVAILABLE` trên `/register`); chặn trùng email nhiều user (`409 WAZO_EMAIL_CONFLICT`), khác tenant (`409 WAZO_EMAIL_OTHER_TENANT`), trùng username (`409 WAZO_USERNAME_EXISTS`).

#### C. Nếu BỎ HẾT Validate ở `/api/register*` thì gọi được những gì?
1. **Cấp tài khoản và token cho bất kỳ email bên ngoài nào:** Nếu bỏ check `allowed_email_domains`, ai có key (hoặc nếu bỏ cả key) có thể tạo hàng loạt user/exten với email ngoài công ty (`@gmail.com`...) làm cạn sạch kho số máy lẻ `SMARTCALL_WAZO_EXTENSION_MIN..MAX`.
2. **Đặc biệt lưu ý cơ chế reset password ngầm (`_resolve_existing_user_session`):** Khi tài khoản Wazo đã có sẵn mật khẩu riêng khác mật khẩu mặc định, cả `check-email` và `/api/register` dùng **admin token gọi `POST /api/auth/0.1/users/password/reset`** để đặt lại mật khẩu về `wazo_default_password` rồi lấy `token`! Nếu bỏ `X-SmartCall-Test-Key` hoặc bỏ kiểm tra `enabled=false` / `tenant_uuid`, bất kỳ ai chỉ cần biết email là **lấy được token đăng nhập + đổi mật khẩu tài khoản Wazo của người đó**!
3. **Nếu bỏ Redis lock & kiểm tra `firstname/lastname/username`:** 2 request gửi cùng lúc có thể bốc trùng 1 số máy lẻ trống gây lỗi tạo user dở dang, hoặc tạo user không tên/username sai chuẩn Wazo làm fail ở tầng Confd (`502`).

---

### 2.7. `/api/directory/*` — Danh bạ, Bộ phận & Tra cứu thành viên ([backend/directory.py](../backend/directory.py), [backend/wazo_directory_db.py](../backend/wazo_directory_db.py))

`field=employee_id` tìm mã `employeeNumber` của nhân viên. Backend lập chỉ mục theo UUID Wazo (`directory_employee_ids`) sau khi đăng nhập Single ID thành công hoặc khi nạp báo cáo import CSV có cột `ID` chứa mã nhân viên. Giữ mã ở dạng chuỗi để bảo toàn số 0 đầu. Chi tiết về lớp đọc PostgreSQL Wazo, biến cấu hình và ví dụ từng client xem tại **[Mục 2.10](#210-cơ-chế--các-phương-thức-postgresql-wazo-cho-danh-bạ-backendwazo_directory_dbpy)**.

#### A. Các Method hỗ trợ, Cách lấy biến & Ví dụ Postman / Web / App

Tất cả 3 endpoint đều chỉ hỗ trợ **`GET`**, dùng `X-Auth-Token: {{wazo_user_token}}` (không cần `X-SmartCall-Test-Key`, không cần `Origin`).

Backend tự chọn nguồn mặc định. Để thử PostgreSQL, đặt `SMARTCALL_DIRECTORY_SOURCE=postgres` và `SMARTCALL_WAZO_DIRECTORY_SOURCE_UUID` bằng UUID nguồn Dird nội bộ đã đối chiếu với tenant. Nguồn được cấp quyền khác, mục Yêu thích theo `entry_ids` và lọc `presence` (khi không có `field`) vẫn dùng Dird. PostgreSQL gián đoạn trả `503` trên lượt cần truy vấn DB. Một tenant rỗng trả `200` cùng `items: []`. Đổi về `dird` và khởi động lại backend để thử đường quay về.

| Method & URL | Chức năng & Cách lấy giá trị truyền vào | Params & Ví dụ Postman | Response mẫu |
| --- | --- | --- | --- |
| `GET {{backend_base}}/api/directory/contacts` *(Chế độ 1: Tìm theo `field` có phạm vi)* | Tìm theo tên, máy lẻ, mã nhân viên, email hoặc lấy trọn 1 bộ phận.<br>• `source` (tùy chọn): UUID nguồn Dird (lấy ở Bước 3 Phần 0, nếu bỏ trống backend chọn nguồn mặc định).<br>• Web gọi ở `ContactService.listPublishedContacts()` (bỏ `source`). | **Params:**<br>• Theo tên: `?field=name&term=Test`<br>• Theo máy lẻ (phải đủ 4 hoặc 5 số): `?field=extension&term=1001`<br>• Theo mã NV: `?field=employee_id&term=000007`<br>• Theo email: `?field=email&term=postman.test01`<br>• Theo bộ phận: `?field=department&department={{test_department}}` *(hoặc `department=__unassigned__` để xem người chưa có bộ phận)*<br>• Bổ sung `&refresh=true` khi cần ép làm mới snapshot. | **Response `200 OK`:**<br>```json<br>{"items": [{"id": "...", "uuid": "...", "name": "Test User", "number": "1001", "email": "...", "employee_id": "000007", "description": "...", "department": "...", "department_state": "confirmed", "source": "wazo_user", "directory_source_uuid": "<source_uuid>"}], "limited": false, "notice": "", "fetched_at": "...", "refresh_state": "cached"}<br>``` *(Trường `directory_source_uuid` chỉ có trên thẻ đọc từ PostgreSQL).* |
| `GET {{backend_base}}/api/directory/contacts` *(Chế độ 2: Duyệt phân trang không truyền `field`)* | Duyệt từng trang danh bạ kèm bộ lọc trạng thái `online` / `offline` (hiện App hoặc tab duyệt trang có thể dùng).<br>• Lưu ý: khi truyền `presence=online\|offline` (không `field`), backend giữ luồng **Dird + Chatd** kể cả khi bật PostgreSQL. | **Params:** `?term=test&department=&presence=online&offset=0&limit=30`<br>*(Bỏ `presence` nếu không cần lọc online/offline; `limit` từ `1..50`)*. | **Response `200 OK`:**<br>`{"items": [...], "total": 120, "offset": 0, "notice": "", "fetched_at": "...", "refresh_state": "cached"}` |
| `GET {{backend_base}}/api/directory/departments` | Lấy danh sách tên toàn bộ bộ phận đã chuẩn hóa & sắp xếp A–Z từ nguồn danh bạ user có quyền (gộp bộ phận chỉ khác hoa/thường như `A part` và `A Part`).<br>• Web gọi ở `ContactService.listDepartments()` (bỏ `source`). | **Params:** bỏ trống *(hoặc `?source={{source_uuid}}`, thêm `&refresh=true` nếu ép làm mới)*. | **Response `200 OK`:**<br>`{"items": ["A part", "AI Transformation Part(SDV)", "..."], "notice": "", "has_unassigned": false, "fetched_at": "...", "refresh_state": "cached"}` |
| `GET {{backend_base}}/api/directory/members` | Phân giải danh sách UUID / `entry_ids` thành hồ sơ danh bạ mới nhất (kể cả khi nằm ở trang khác).<br>• `ids`: UUID đồng nghiệp (lấy từ danh bạ hoặc `/api/call-groups`), **bỏ `source` được** ở cả `dird` và `postgres`.<br>• `entry_ids`: ID mục Yêu thích trên nguồn Dird (**bắt buộc kèm `source`**).<br>• Web gọi ở `ContactService.getSavedGroupMembers()`, `hydrateContactsByUuid()`, `loadFavoriteNumbers()` & `HistoryView.hydrateHistoryDepartments()`. | **Params:**<br>`?ids={{member_a}}&ids={{member_b}}`<br>`?source={{source_uuid}}&entry_ids={{entry_id}}` cho mục Yêu thích theo nguồn. | **Response `200 OK`:**<br>`{"items": [{"id": "...", "uuid": "{{member_a}}", "name": "...", "number": "1002", "email": "...", "employee_id": "...", "department": "...", "source": "wazo_user", "directory_source_uuid": "<source_uuid>"}]}` |

#### B. Validate & Method bị cấm hiện tại
- **Method bị cấm:** Chỉ hỗ trợ `GET`. `POST / PUT / DELETE / PATCH` → `405 Method Not Allowed`.
- **Các validate đang bật:**
  1. `X-Auth-Token` bắt buộc phải là UUID hợp lệ và còn hiệu lực với Wazo Auth (`401`), đồng thời phải thuộc đúng `SMARTCALL_WAZO_TENANT_UUID` (`403`) và nguồn Dird user có quyền (`403`).
  2. `/contacts`: `field` chỉ nhận `name|extension|employee_id|email|department`; `presence` chỉ nhận `online|offline`; `limit` từ `1..50`; `offset` từ `0..10000`; `term` & `department` tối đa `160` ký tự.
  3. Tìm theo `field`: `extension` bắt buộc dài `4` hoặc `5` chữ số ASCII (nhập 1–3 số hoặc chữ trả về `{"items": [], "limited": false}` sau khi kiểm tra quyền nguồn); `name`/`employee_id`/`email` phải tối thiểu `2` ký tự; tìm kiếm `field != department` bị cắt tối đa `50` mục (`limited: true`), riêng `field=department` trả cả bộ phận không trần `50`.
  4. Tự động loại bỏ chính user đang gọi (`owner`) khỏi danh sách trả về; chỉ xuất các trường công khai qua `public_contact()`; làm mới tay (`refresh=true`) có thời gian nghỉ `30` giây (`cooldown`); luồng Dird quét nguồn tối đa `10.000` liên hệ (`503`).
  5. `/members`: `source` kiểu `UUID`, bắt buộc khi có `entry_ids` (thiếu trả `422`) và có thể bỏ khi chỉ gửi `ids`; `ids` và `entry_ids` mỗi mảng tối đa `100` phần tử (`> 100` trả `422`), chỉ trả về các UUID thực sự nằm trong nguồn/tenant user có quyền. Khi bật PostgreSQL và DB gián đoạn/timeout, các lượt cần SQL trả `503` (không dùng cache cũ làm fallback).

#### C. Nếu BỎ HẾT Validate trên `/api/directory/*` thì gọi được những gì?
1. **Nếu bỏ `actor(X-Auth-Token)`:** Người ngoài không cần đăng nhập cũng tải được toàn bộ danh bạ công ty (họ tên, email, mã nhân viên, số máy lẻ nội bộ, phòng ban) và đọc được trạng thái đang online hay bận của từng nhân viên.
2. **Nếu bỏ giới hạn `limit`, `term >= 2`, `50` kết quả và `100` `ids`:** Client có thể gửi `limit=10000` hoặc search `term="a"` ở mỗi phím gõ để kéo toàn bộ danh bạ hàng nghìn người, hoặc gửi hàng nghìn `user_uuid` làm nghẽn Chatd (`URL > 2800` byte bị proxy tổng đài chặn) và chậm backend.
3. **Nếu bỏ lọc nguồn & tenant:** User không thuộc directory profile hoặc ở tenant khác vẫn đọc được danh bạ qua snapshot cache trong RAM backend.

---

### 2.8. `/api/call-groups/*` — Lưu & Quản lý Nhóm gọi cá nhân ([backend/call_groups.py](../backend/call_groups.py))

#### A. Các Method hỗ trợ, Cách lấy biến & Ví dụ Postman / Web / App

- **Kho dữ liệu:** Lưu trong SQLite backend (`SMARTCALL_DATABASE_PATH`, bảng `saved_call_groups`), tách biệt tuyệt đối theo `(tenant, owner)` — tức là mỗi user chỉ nhìn thấy và sửa/xóa nhóm của chính mình.
- **Headers chung:** `X-Auth-Token: {{wazo_user_token}}`. *(App Android / Postman không cần `Origin`; trình duyệt Web bắt buộc `Origin: {{smartcall_origin}}` với `POST`/`PUT`/`DELETE`)*.

| Method & URL | Mục đích & Cách lấy biến | Params / Body mẫu | Response mẫu |
| --- | --- | --- | --- |
| `GET {{backend_base}}/api/call-groups` | Lấy toàn bộ nhóm gọi đã lưu của chính tài khoản đang đăng nhập.<br>• Web: `listCallGroups()` ([callGroupsService.js](../frontend/src/services/data/callGroupsService.js)). | **Body:** `none` | **Response `200 OK`:**<br>```json<br>{"items": [{"id": "c7a1...", "name": "Nhom Truc Ca", "members": ["{{member_a}}", "{{member_b}}"]}]}<br>```<br>*(Đổi token sang user B gọi cùng API sẽ trả `{"items": []}`)*. |
| `POST {{backend_base}}/api/call-groups` | Tạo nhóm mới (từ 2 đồng nghiệp trở lên).<br>• `{{member_a}}`, `{{member_b}}`: lấy `uuid` từ `/api/directory/contacts`. | **Body (raw JSON):**<br>```json<br>{"name": "Nhom Truc Ca", "members": ["{{member_a}}", "{{member_b}}"]}<br>``` | **Response `200 OK`:**<br>`{"id": "c7a1...", "name": "Nhom Truc Ca", "members": ["...", "..."]}` → lưu `id` vào `{{group_id}}`. |
| `PUT {{backend_base}}/api/call-groups/{{group_id}}` | Đổi tên hoặc danh sách thành viên của nhóm đã lưu.<br>• `{{group_id}}`: lấy từ `POST` hoặc `GET /api/call-groups`. | **Body (raw JSON):**<br>```json<br>{"name": "Nhom Truc Chieu", "members": ["{{member_a}}", "{{member_b}}"]}<br>``` | **Response `200 OK`:** trả `{id, name, members}` sau khi cập nhật. Nếu dùng token user khác gọi `PUT` vào `{{group_id}}` → `404`. |
| `DELETE {{backend_base}}/api/call-groups/{{group_id}}` | Xóa nhóm khỏi SQLite (không ngắt cuộc gọi đang chạy trên tổng đài).<br>• `{{group_id}}`: lấy từ `POST` / `GET`. | **Body:** `none` | **Response `200 OK`:** `{"deleted": true}`. Gửi `DELETE` lần 2 → `404 Không tìm thấy nhóm gọi.`. |

- **Cách gọi từ Web (`fetch`):** qua `requestSmartCall('call-groups', token, { method: 'POST', body })` trong [smartCallApi.js](../frontend/src/services/common/smartCallApi.js).

#### B. Validate & Method bị cấm hiện tại
- **Method bị cấm:**
  - Trên `/api/call-groups`: chỉ nhận `GET`, `POST` (`PUT / DELETE / PATCH` → `405`).
  - Trên `/api/call-groups/{group}`: chỉ nhận `PUT`, `DELETE` (`GET / POST / PATCH` → `405`).
- **Các validate đang bật:**
  1. `X-Auth-Token` bắt buộc hợp lệ qua `directory.actor()` (`401`/`403`). **Chủ sở hữu (`owner`) luôn trích từ token trên server, không bao giờ nhận `owner` từ body.**
  2. `Origin` nếu gửi lên từ trình duyệt phải khớp `SMARTCALL_PUBLIC_ORIGIN` (`403`).
  3. `name`: dài `1..100` ký tự, tự gộp khoảng trắng, nếu chỉ toàn dấu cách → `422`.
  4. `members`: danh sách từ `2..100` chuỗi `UUID` hợp lệ; server tự loại bỏ UUID của chính `owner` và khử phần tử trùng; nếu sau khi lọc còn `< 2` thành viên khác nhau → `422` (`Chọn ít nhất hai đồng nghiệp khác nhau.`).
  5. `PUT` / `DELETE`: tham số `{group}` phải đúng kiểu `UUID` (`422`), và câu SQL khóa chặt `WHERE id=? AND tenant=? AND owner=?` (không khớp trả `404`).

#### C. Nếu BỎ HẾT Validate trên `/api/call-groups` thì gọi được những gì?
1. **Nếu bỏ xác thực `owner`/`tenant` từ `X-Auth-Token`:** Người dùng A có thể truyền ID nhóm của người dùng B để **xem, đổi tên/thay thành viên hoặc xóa nhóm của B**, thậm chí làm mất toàn bộ bảng nếu thiếu điều kiện sở hữu.
2. **Nếu bỏ validate `members` & `name`:** Có thể lưu nhóm tên rỗng, nhóm `0` hoặc `1` người, chứa chính bản thân mình, hoặc nhét hàng nghìn chuỗi không phải UUID vào `members` khiến giao diện Web/App lỗi khi quay số nhóm hay gọi `/api/directory/members`.

---

### 2.9. Hướng dẫn tích hợp chi tiết cho bên App Android (Java / Retrofit & OkHttp)

Mục này tổng hợp trọn bộ những gì bên App cần cấu hình và truyền vào khi gọi các API SmartCall đã public ở **Phần 2** (từ `2.2` đến `2.8`).

#### 2.9.1. Cấu hình URL máy chủ & Header bắt buộc trên App

| Tình huống chạy App | `BASE_URL` cần cấu hình trong App | Lưu ý chạy Backend & Bảo mật Android |
| --- | --- | --- |
| **Chạy trên Android Emulator (cùng máy dev)** | `http://10.0.2.2:8801/` | `10.0.2.2` trỏ về `127.0.0.1` của máy tính đang chạy `uvicorn`. Nếu test qua Vite proxy dùng `8800` nhưng gọi thẳng `8801` nhanh và ổn định hơn. |
| **Chạy trên điện thoại Android thật (cùng Wi-Fi/LAN)** | `http://<IP_LAN_MAY_CHU>:8801/` | Khởi động FastAPI với `--host 0.0.0.0 --port 8801` (không dùng `127.0.0.1`). Cần bật `android:usesCleartextTraffic="true"` ở bản debug vì chạy HTTP. |
| **Chạy trên môi trường công ty (HTTPS)** | `https://<domain-smartcall>/` | Nếu server dùng chứng chỉ CA nội bộ, cần cấu hình `network_security_config.xml` tin cậy file CA đó cho App. |

**Quy tắc 2 loại Header trên App (rất dễ nhầm nếu dùng chung Interceptor):**
1. **Nhóm Admin/Register (`/api/wrapper/contexts`, `/api/wrapper`, `/api/register/check-email`, `/api/register`):**
   - Truyền `X-SmartCall-Test-Key: <gia_tri_SMARTCALL_WAZO_WRAPPER_TEST_KEY>` + `Content-Type: application/json` (khi gửi `POST`).
2. **Nhóm User (`/api/directory/*`, `/api/call-groups*`):**
   - Truyền `X-Auth-Token: <token_lay_tu_register_hoac_check_email>` + `Content-Type: application/json` (khi `POST`/`PUT`).
   - Không cần gửi `X-SmartCall-Test-Key` cho nhóm này.
3. **Nhóm không cần Token/Key (`/api/health`, `/api/avatar`):**
   - Chỉ gọi URL kèm query (`?id=...&size=...`), không bắt buộc header xác thực.
4. **Quan trọng về `Origin`:** App Android (OkHttp/Retrofit) mặc định **không gửi header `Origin`**, và backend đã mở ngoại lệ cho phép đi qua khi `origin == null`. **Không tự gán `Origin` giả** vào OkHttp Interceptor; nếu tự gán chuỗi `Origin` khác `SMARTCALL_PUBLIC_ORIGIN` sẽ bị middleware `protect_response` chặn `403 ORIGIN_INVALID`.

#### 2.9.2. Bảng tóm tắt tham số App cần truyền theo từng API

| API Public | Method | App phải truyền những gì | Lấy giá trị đó ở đâu trong luồng App |
| --- | --- | --- | --- |
| `api/register/check-email` | `GET` hoặc `POST` *(khuyến nghị `POST`)* | Header `X-SmartCall-Test-Key`; Body `{ email, client_id = "smartcall-android", password? }` | `email` nhập từ màn đăng nhập / SSO của App. Nếu tài khoản đã tồn tại (sai pass `401` sẽ tự reset về `SMARTCALL_WAZO_DEFAULT_PASSWORD`), nhận ngay `token`, `refresh_token`, `user.user_uuid`, `user.extension`. |
| `api/register` | `POST` | Header `X-SmartCall-Test-Key`; Body `{ firstname, lastname, email, username?, department?, password?, client_id }` | Nếu `check-email` trả `exists = false` → nhập thêm `firstname`, `lastname` (bắt buộc) và `department` rồi gọi `/register`. Nếu `exists = true` → vẫn trả lại `token` và cập nhật `department` nếu có gửi. |
| `api/wrapper/contexts` | `GET` | Header `X-SmartCall-Test-Key`; Query `limit` (`1..50`), `offset` (`0..10000`) | Dùng lúc App cần xem danh sách context trên tổng đài. |
| `api/wrapper` | `POST` | Header `X-SmartCall-Test-Key`; Body `{ method, path, query?, body? }` | Truyền `method` (`GET`/`POST`/`PUT`/`DELETE`/`PATCH`), `path` bắt đầu bằng 1 trong 5 prefix Wazo được mở (`/api/confd/1.1/`, `/api/dird/0.1/`, `/api/chatd/1.0/`, `/api/calld/1.0/`, `/api/call-logd/1.0/`). Tham số query tách riêng vào object `query` (không nối `?` vào `path`). |
| `api/directory/contacts` | `GET` | Header `X-Auth-Token`; Query `field`, `term`, `department`, `presence`, `source`, `offset`, `limit`, `refresh` | Dùng để tìm theo `field=name\|extension\|employee_id\|email\|department` hoặc duyệt phân trang (bỏ `field`). Lưu ý `field=extension` phải đủ 4 hoặc 5 số; `name`/`email`/`employee_id` tối thiểu 2 ký tự; khuyến nghị truyền `source = null` để backend tự chọn nguồn mặc định (`postgres` hoặc `dird`). |
| `api/directory/departments` | `GET` | Header `X-Auth-Token`; Query tùy chọn `source`, `refresh` | Đổ vào danh sách lọc bộ phận trên màn Danh bạ của App (`source` nên để `null`). Nếu `has_unassigned = true`, hiển thị thêm mục `"Chưa có bộ phận"` và lọc bằng `department="__unassigned__"`. |
| `api/directory/members` | `GET` | Header `X-Auth-Token`; Query lặp `ids` (`?ids=u1&ids=u2`). Chỉ gửi `source` khi tra theo `entry_ids` | Dùng khi mở chi tiết 1 nhóm đã lưu hoặc bổ sung thông tin theo UUID (`source` có thể truyền `null` khi chỉ gửi `ids`, giúp bỏ qua bước hỏi `/sources` trước khi vào màn nhóm). |
| `api/call-groups` | `GET`, `POST` | Header `X-Auth-Token`; `POST` thêm Body `{ name, members }` | `members` là `List<String>` chứa **từ 2 đến 100 UUID đồng nghiệp khác nhau** (lấy từ `/api/directory/contacts`, khác chính mình). Không cần truyền `owner` vì server đọc từ `X-Auth-Token`. |
| `api/call-groups/{group}` | `PUT`, `DELETE` | Header `X-Auth-Token`; Path `group` (UUID nhóm); `PUT` thêm Body `{ name, members }` | `group` lấy từ `id` trong `GET` hoặc `POST api/call-groups`. |
| `api/avatar` | `GET` | Query `id` (email hoặc phần trước `@`), `size` (`sm\|md\|lg\|xl\|org`) | Nạp trực tiếp URL `<BASE_URL>api/avatar?id=${email}&size=md` vào thư viện ảnh Glide / Coil. |

#### 2.9.3. Code Java mẫu đầy đủ cho App (DTO + Retrofit Interface + Luồng gọi mẫu)

```java
import com.google.gson.JsonElement;
import com.google.gson.annotations.SerializedName;
import java.util.List;
import java.util.Map;
import retrofit2.Call;
import retrofit2.http.Body;
import retrofit2.http.DELETE;
import retrofit2.http.GET;
import retrofit2.http.Header;
import retrofit2.http.POST;
import retrofit2.http.PUT;
import retrofit2.http.Path;
import retrofit2.http.Query;

// ================== 1. JAVA DTO MODELS (GSON) ==================

public class WrapperRequest {
    public String method; // "GET", "POST", "PUT", "DELETE", "PATCH"
    public String path;   // Ví dụ: "/api/confd/1.1/users"
    public Map<String, Object> query;
    public Object body;

    public WrapperRequest(String method, String path, Map<String, Object> query, Object body) {
        this.method = method;
        this.path = path;
        this.query = query;
        this.body = body;
    }
}

public class CheckEmailRequest {
    public String email;
    public String password; // Tùy chọn (có thể để null)
    @SerializedName("client_id")
    public String clientId = "smartcall-android";

    public CheckEmailRequest(String email) {
        this.email = email;
    }
}

public class PublicUserSummary {
    @SerializedName("user_uuid")
    public String userUuid;
    public String username;
    public String email;
    public String firstname;
    public String lastname;
    public String department;
    public String description;
    public String extension;
    public boolean enabled;
    public String host;
    @SerializedName("tenant_uuid")
    public String tenantUuid;
}

public class CheckEmailResponse {
    public boolean exists;
    public String email;
    public boolean authenticated;
    public String reason;
    public String token;
    @SerializedName("refresh_token")
    public String refreshToken;
    public String host;
    @SerializedName("tenant_uuid")
    public String tenantUuid;
    public PublicUserSummary user;
}

public class RegisterRequest {
    public String firstname = "";
    public String lastname = "";
    public String username; // Để null nếu tự lấy phần trước @ của email
    public String email;
    public String department = "";
    public String password; // Để null để dùng mật khẩu mặc định backend
    @SerializedName("client_id")
    public String clientId = "smartcall-android";

    public RegisterRequest(String firstname, String lastname, String email, String department) {
        this.firstname = firstname;
        this.lastname = lastname;
        this.email = email;
        this.department = department;
    }
}

public class RegisterResponse {
    public boolean created;
    public boolean exists;
    public boolean authenticated;
    public String reason;
    @SerializedName("user_uuid")
    public String userUuid;
    public String username;
    public String email;
    public String firstname;
    public String lastname;
    public String department;
    public String description;
    public String extension;
    public boolean enabled;
    public String host;
    @SerializedName("tenant_uuid")
    public String tenantUuid;
    public String token;
    @SerializedName("refresh_token")
    public String refreshToken;
}

public class DirectoryContactItem {
    public String id;
    public String uuid;
    public String name;
    public String number;
    public String email;
    @SerializedName("employee_id")
    public String employeeId;
    public String description;
    public String department;
    @SerializedName("department_state")
    public String departmentState;
    public String source;
    @SerializedName("directory_source_uuid")
    public String directorySourceUuid; // Khác rỗng khi dữ liệu đến từ PostgreSQL Wazo
}

public class DirectoryContactsResponse {
    public List<DirectoryContactItem> items;
    public Integer total;
    public Integer offset;
    public Boolean limited;
    public String notice;
    @SerializedName("fetched_at")
    public String fetchedAt;
    @SerializedName("refresh_state")
    public String refreshState;
}

public class DepartmentsResponse {
    public List<String> items;
    public String notice;
    @SerializedName("has_unassigned")
    public boolean hasUnassigned;
}

public class CallGroupRequest {
    public String name;
    public List<String> members; // Ít nhất 2 UUID đồng nghiệp khác nhau

    public CallGroupRequest(String name, List<String> members) {
        this.name = name;
        this.members = members;
    }
}

public class CallGroupItem {
    public String id;
    public String name;
    public List<String> members;
}

public class CallGroupsListResponse {
    public List<CallGroupItem> items;
}

public class DeleteCallGroupResponse {
    public boolean deleted;
}

// ================== 2. RETROFIT INTERFACE (JAVA) ==================

public interface SmartCallApiService {

    // --- Nhóm Wrapper & Register (cần X-SmartCall-Test-Key) ---

    @GET("api/wrapper/contexts")
    Call<JsonElement> getWrapperContexts(
        @Header("X-SmartCall-Test-Key") String testKey,
        @Query("limit") int limit,
        @Query("offset") int offset
    );

    @POST("api/wrapper")
    Call<JsonElement> callWrapper(
        @Header("X-SmartCall-Test-Key") String testKey,
        @Body WrapperRequest request
    );

    @POST("api/register/check-email")
    Call<CheckEmailResponse> checkEmail(
        @Header("X-SmartCall-Test-Key") String testKey,
        @Body CheckEmailRequest request
    );

    @GET("api/register/check-email")
    Call<CheckEmailResponse> checkEmailQuery(
        @Header("X-SmartCall-Test-Key") String testKey,
        @Query("email") String email,
        @Query("client_id") String clientId
    );

    @POST("api/register")
    Call<RegisterResponse> register(
        @Header("X-SmartCall-Test-Key") String testKey,
        @Body RegisterRequest request
    );

    // --- Nhóm Danh bạ & Nhóm gọi (cần X-Auth-Token của user) ---

    @GET("api/directory/contacts")
    Call<DirectoryContactsResponse> searchContactsByField(
        @Header("X-Auth-Token") String wazoToken,
        @Query("field") String field, // "name" | "extension" | "employee_id" | "email" | "department"
        @Query("term") String term,
        @Query("department") String department,
        @Query("source") String sourceUuid, // Có thể truyền null
        @Query("refresh") boolean refresh
    );

    @GET("api/directory/contacts")
    Call<DirectoryContactsResponse> getContactsPage(
        @Header("X-Auth-Token") String wazoToken,
        @Query("term") String term,
        @Query("department") String department,
        @Query("presence") String presence, // null | "online" | "offline"
        @Query("offset") int offset,
        @Query("limit") int limit,
        @Query("source") String sourceUuid
    );

    @GET("api/directory/departments")
    Call<DepartmentsResponse> getDepartments(
        @Header("X-Auth-Token") String wazoToken,
        @Query("source") String sourceUuid,
        @Query("refresh") boolean refresh
    );

    @GET("api/directory/members")
    Call<DirectoryContactsResponse> getMembersByIds(
        @Header("X-Auth-Token") String wazoToken,
        @Query("source") String sourceUuid, // Truyền null khi chỉ gửi ids; bắt buộc khi có entry_ids
        @Query("ids") List<String> memberUuids // Retrofit tự chuyển thành ?ids=a&ids=b
    );

    @GET("api/call-groups")
    Call<CallGroupsListResponse> getCallGroups(
        @Header("X-Auth-Token") String wazoToken
    );

    @POST("api/call-groups")
    Call<CallGroupItem> createCallGroup(
        @Header("X-Auth-Token") String wazoToken,
        @Body CallGroupRequest request
    );

    @PUT("api/call-groups/{groupId}")
    Call<CallGroupItem> updateCallGroup(
        @Header("X-Auth-Token") String wazoToken,
        @Path("groupId") String groupId,
        @Body CallGroupRequest request
    );

    @DELETE("api/call-groups/{groupId}")
    Call<DeleteCallGroupResponse> deleteCallGroup(
        @Header("X-Auth-Token") String wazoToken,
        @Path("groupId") String groupId
    );
}
```

**Ví dụ chuỗi gọi mẫu trong Java (chạy trên background thread / `ExecutorService` hoặc dùng `.enqueue(new Callback<...>())`):**
```java
Retrofit retrofit = new Retrofit.Builder()
    .baseUrl("http://10.0.2.2:8801/") // Hoặc IP LAN / domain HTTPS công ty
    .addConverterFactory(GsonConverterFactory.create())
    .build();

SmartCallApiService api = retrofit.create(SmartCallApiService.class);

String testKey = BuildConfig.SMARTCALL_TEST_KEY;
String email = "test.user01@samsung.com";

// 1) Kiểm tra email trước khi đăng ký hoặc đăng nhập (nếu có sẽ thử login, sai pass 401 tự reset rồi trả token)
Response<CheckEmailResponse> checkRes = api.checkEmail(testKey, new CheckEmailRequest(email)).execute();
String wazoToken = "";
if (checkRes.isSuccessful() && checkRes.body() != null
        && checkRes.body().exists && checkRes.body().authenticated) {
    wazoToken = checkRes.body().token; // Đã có tài khoản -> lấy token đăng nhập Wazo luôn
} else {
    // 2) Chưa có -> gọi /api/register truyền đủ firstname, lastname, email, department để tạo mới user + máy lẻ + lấy token
    RegisterRequest req = new RegisterRequest(
        "Test",
        "User 01",
        email,
        "AI Transformation Part(SDV)"
    );
    Response<RegisterResponse> regRes = api.register(testKey, req).execute();
    if (regRes.isSuccessful() && regRes.body() != null) {
        wazoToken = regRes.body().token;
    }
}

// 3) Dùng token vừa nhận để tải bộ phận, tìm danh bạ và tạo nhóm gọi
Response<DepartmentsResponse> deptRes = api.getDepartments(wazoToken, null, false).execute();
Response<DirectoryContactsResponse> searchRes = api.searchContactsByField(
    wazoToken, "name", "Test", "", null, false
).execute();

if (searchRes.isSuccessful() && searchRes.body() != null && searchRes.body().items.size() >= 2) {
    List<DirectoryContactItem> items = searchRes.body().items;
    List<String> memberIds = Arrays.asList(items.get(0).uuid, items.get(1).uuid);
    Response<CallGroupItem> createdGroup = api.createCallGroup(
        wazoToken,
        new CallGroupRequest("Nhom Truc Ca", memberIds)
    ).execute();

    // 3b) Tra lại hồ sơ mới nhất của nhóm bằng danh sách UUID (bỏ source = null được ở cả chế độ dird/postgres)
    Response<DirectoryContactsResponse> membersRes = api.getMembersByIds(
        wazoToken, null, memberIds
    ).execute();
} else if (searchRes.code() == 503) {
    // PostgreSQL danh bạ tạm gián đoạn -> báo thử lại sau (tránh hiểu nhầm là danh bạ trống)
}

// 4) Tải ảnh đại diện bằng Glide không cần token
String avatarUrl = "http://10.0.2.2:8801/api/avatar?id=" + Uri.encode(email) + "&size=md";
// Glide.with(context).load(avatarUrl).into(imageView);

// 5) Nếu cần đọc hồ sơ + description của user khác qua Wrapper
Map<String, Object> query = new HashMap<>();
query.put("view", "directory");
Response<JsonElement> userDetail = api.callWrapper(
    testKey,
    new WrapperRequest("GET", "/api/confd/1.1/users/" + targetUserUuid, query, null)
).execute();
```

#### 2.9.4. Cách App đọc 3 định dạng JSON lỗi trả về từ Backend

Khi HTTP status >= 400 (`401`, `403`, `404`, `409`, `422`, `502`, `503`), FastAPI có thể trả một trong 3 kiểu JSON dưới đây, bên App nên viết một hàm parser chung đọc `detail`:
1. **Dạng object `{code, message}`** *(từ `/api/wrapper`, `/api/register*`, `/api/auth/*`)*:
   ```json
   { "detail": { "code": "EMAIL_NOT_ALLOWED", "message": "Email không thuộc phạm vi được cấp tài khoản SmartCall." } }
   ```
   *(Riêng lỗi `4xx` từ Wazo qua `/api/wrapper` có thêm `"status": 4xx`, `"code": "WAZO_CLIENT_ERROR"`).*
2. **Dạng chuỗi đơn** *(từ `/api/directory/*`, `/api/call-groups*`, `/api/avatar`)*:
   ```json
   { "detail": "Chọn ít nhất hai đồng nghiệp khác nhau." }
   ```
3. **Dạng mảng lỗi schema Pydantic (`422`)**:
   ```json
   { "detail": [ { "loc": ["body", "members"], "msg": "List should have at least 2 items after validation, not 1", "type": "too_short" } ] }
   ```

> **Lưu ý phát hành App chính thức:** `X-SmartCall-Test-Key` là khóa thử nghiệm dùng chung trong giai đoạn kiểm thử luồng. Trước khi đóng gói APK phát hành rộng rãi, cần thay thế hoặc bọc thêm lớp xác thực ứng dụng / SSO cho App để tránh lộ khóa test trong file APK.

---

### 2.10. Cơ chế & Các phương thức PostgreSQL Wazo cho Danh bạ ([backend/wazo_directory_db.py](../backend/wazo_directory_db.py))

> **Nguyên tắc kiến trúc quan trọng:** **App Android, trình duyệt Web và Postman KHÔNG BAO GIỜ kết nối thẳng tới cổng PostgreSQL `15432`.** Mọi client vẫn gọi qua **3 API REST quen thuộc** (`GET /api/directory/contacts`, `GET /api/directory/departments`, `GET /api/directory/members`). Chỉ riêng **Backend FastAPI** mới mở pool `asyncpg` chỉ đọc tới database `asterisk` của Wazo để tăng tốc tải danh bạ (tránh quét nhiều trang Dird + lỗi `403` Confd khi lấy trường `description` bộ phận).

```text
App Android / Web / Postman
   │  GET /api/directory/contacts | departments | members  (Header: X-Auth-Token)
   ▼
FastAPI Backend (directory.py + main.py)
   ├─ 1) directory.actor(X-Auth-Token) ──▶ Wazo Auth (/api/auth/0.1/token/{token}) -> xác minh tenant_uuid (401/403)
   ├─ 2) directory.authorize_source()  ──▶ Wazo Dird (/sources + /contacts?limit=1) -> xác minh quyền đọc nguồn (403)
   └─ 3) Rẽ nhánh theo cấu hình & tham số:
         ├─ SMARTCALL_DIRECTORY_SOURCE=postgres
         │  VÀ đúng SMARTCALL_WAZO_DIRECTORY_SOURCE_UUID
         │  VÀ KHÔNG phải presence=online|offline (khi không field)
         │  VÀ KHÔNG phải nhánh entry_ids của /members
         │     └──▶ WazoDirectoryDB (asyncpg READ-ONLY pool -> PostgreSQL Wazo `asterisk`:15432)
         │          + ghép `employee_id` từ SQLite `directory_employee_ids`
         │          (Nếu DB lỗi/timeout -> HTTP 503, không dùng cache cũ)
         └─ Ngược lại (dird | nguồn khác | presence=online/offline | entry_ids)
               └──▶ Wazo Dird + Confd + Chatd (giữ nguyên luồng REST chuẩn)
```

#### 2.10.1. Toàn bộ biến cấu hình PostgreSQL & Cách thiết lập ([backend/config.py](../backend/config.py), `backend/.env`)

| Biến môi trường (`backend/.env`) | Kiểu / Mặc định | Giải thích & Cách lấy giá trị | Ràng buộc Validate trong `Settings` |
| --- | --- | --- | --- |
| `SMARTCALL_DIRECTORY_SOURCE` | `dird` *(mặc định)* \| `postgres` | Công tắc chuyển nguồn đọc danh bạ nội bộ. Đặt `dird` để dùng REST Dird cũ; đặt `postgres` để bật tầng đọc SQL; cần khởi động lại backend sau khi đổi. | Chuẩn hóa chữ thường; khác `dird`/`postgres` → lỗi startup ngay. |
| `SMARTCALL_WAZO_DIRECTORY_SOURCE_UUID` | `""` *(rỗng)* | **Bắt buộc có khi muốn bật PostgreSQL.** Đây là UUID nguồn danh bạ nội bộ `wazo` của cả tenant (không phải UUID của riêng một user). Xem 3 cách lấy cụ thể ngay bên dưới bảng. Nếu để trống, backend **luôn đi qua Dird** dù đang đặt `postgres`. | Phải rỗng hoặc đúng định dạng UUID chuẩn. |
| `SMARTCALL_WAZO_PG_HOST` | `""` *(vd `107.126.11.126`)* | IP/hostname máy chủ PostgreSQL Wazo. Lấy theo hạ tầng tổng đài đang chạy. | Tự trim khoảng trắng; thiếu khi cần mở pool → `503`. |
| `SMARTCALL_WAZO_PG_PORT` | `5432` *(mẫu `15432`)* | Cổng TCP PostgreSQL Wazo (mỗi server lab/nội bộ có thể ánh xạ port khác như `15432`). | Số nguyên từ `1` đến `65535`. |
| `SMARTCALL_WAZO_PG_DB` | `"asterisk"` | Tên database trên PostgreSQL Wazo chứa các bảng `userfeatures`, `user_line`, `linefeatures`, `line_extension`, `extensions`. | Không được rỗng khi mở pool (`503`). |
| `SMARTCALL_WAZO_PG_USER` | `""` *(vd `wazo_readonly`)* | Tài khoản PostgreSQL **chỉ có quyền `SELECT`** (tối thiểu trên 5 bảng danh bạ, không cấp quyền ghi/xóa). | Không được rỗng khi mở pool (`503`). |
| `SMARTCALL_WAZO_PG_PASSWORD` | `""` | Mật khẩu tài khoản PostgreSQL. *(Lưu ý: `backend/.env` hiện được Git theo dõi; nếu đẩy lên kho dùng chung cần chuyển mật khẩu sang biến môi trường lúc chạy hoặc kho bí mật trước khi commit)*. | Tuyệt đối không in vào exception hoặc log (`test_validation_rejects_invalid_values_without_leaking_password`). |
| `SMARTCALL_WAZO_PG_SSLMODE` | `"prefer"` | Chế độ TLS kết nối tới PostgreSQL. Nếu chọn `verify-ca` hoặc `verify-full`, backend dùng thêm `SMARTCALL_TLS_CA_FILE` để kiểm tra chứng chỉ. | Chỉ nhận `disable`, `allow`, `prefer`, `require`, `verify-ca`, `verify-full`. |
| `SMARTCALL_WAZO_PG_POOL_MIN` | `1` | Số kết nối giữ tối thiểu trong pool cho **mỗi worker FastAPI**. | Số nguyên `>= 0` và `<= pool_max`. |
| `SMARTCALL_WAZO_PG_POOL_MAX` | `5` | Số kết nối tối đa mỗi worker FastAPI được mở tới PostgreSQL (nếu chạy `N` worker Uvicorn thì tổng kết nối tối đa là `N * pool_max`). | Số nguyên `1..100` và `>= pool_min`. |
| `SMARTCALL_WAZO_PG_TIMEOUT_SECONDS` | `5.0` | Timeout tối đa (giây) cho bước mở pool, thực thi truy vấn và `statement_timeout` trên PostgreSQL (`timeout * 1000` ms). | Số thực hữu hạn trong `0.5..60.0` giây. |

##### 3 cách lấy `SMARTCALL_WAZO_DIRECTORY_SOURCE_UUID` cụ thể (lấy của tài khoản nào?)

- **Nguyên tắc:** Giá trị này dùng chung cho **toàn bộ một tenant**, nên **lấy bằng tài khoản nhân viên thường nào thuộc đúng `SMARTCALL_WAZO_TENANT_UUID` cũng ra cùng một UUID nguồn nội bộ**. Nên ưu tiên dùng token của **user thường** thuộc tenant đó (thay vì tài khoản admin ở tenant gốc) để vừa lấy đúng UUID của tenant, vừa xác nhận user thường thật sự đọc được nguồn đó.

1. **Cách 1 — Lấy bằng Postman với token user thường (Khuyên dùng):**
   - **Bước 1:** Đăng nhập lấy `{{wazo_user_token}}` của 1 tài khoản thường thuộc đúng `SMARTCALL_WAZO_TENANT_UUID` (qua `POST {{backend_base}}/api/register/check-email` hoặc `POST {{wazo_base}}/api/auth/0.1/token`).
   - **Bước 2:** Gửi `GET {{wazo_base}}/api/dird/0.1/directories/default/sources?backend=wazo` kèm header `X-Auth-Token: {{wazo_user_token}}`.
   - **Bước 3:** Copy `uuid` của nguồn nội bộ (ví dụ `"name": "wazo_user"`):
     ```json
     {
       "items": [
         {
           "uuid": "4f8c1d2e-9a3b-4c5d-8e7f-112233445566",
           "name": "wazo_user",
           "backend": "wazo"
         }
       ],
       "total": 1
     }
     ```
     Điền vào `backend/.env`:
     ```env
     SMARTCALL_DIRECTORY_SOURCE=postgres
     SMARTCALL_WAZO_DIRECTORY_SOURCE_UUID=4f8c1d2e-9a3b-4c5d-8e7f-112233445566
     ```
   - **Bước 4 (Xác nhận phạm vi toàn tenant trước khi bật):** Dùng chính `{{wazo_user_token}}` đó gọi `GET {{wazo_base}}/api/dird/0.1/backends/wazo/sources/4f8c1d2e-9a3b-4c5d-8e7f-112233445566/contacts?limit=1&offset=0`. Nếu trả `200 OK` và `"total"` khớp tổng số nhân viên của tenant (ví dụ `837` trên `lancompany`), chắc chắn UUID này là nguồn nội bộ toàn tenant.

2. **Cách 2 — Lấy bằng Postman qua cổng `/api/wrapper` (khi chưa tiện đăng nhập user thường):**
   - Gửi `POST {{backend_base}}/api/wrapper` (kèm `X-SmartCall-Test-Key: {{wrapper_test_key}}`, `Content-Type: application/json`) với body:
     ```json
     {
       "method": "GET",
       "path": "/api/dird/0.1/backends/wazo/sources"
     }
     ```
   - Wrapper tự gắn `Wazo-Tenant: {{tenant_uuid}}` nên chỉ trả về các nguồn `wazo` thuộc đúng tenant đang cấu hình (`items[].uuid`, `items[].name`).

3. **Cách 3 — Xem thẳng trên PostgreSQL bằng DBeaver:**
   - Do tài khoản `wazo_readonly` đọc được bảng `dird_source` trong DB `asterisk`, có thể chạy trực tiếp:
     ```sql
     SELECT * FROM dird_source LIMIT 50;
     ```
   - Đối chiếu dòng khớp `tenant_uuid` đang dùng và `backend = 'wazo'`, rồi lấy cột `uuid`.

> **Lưu ý khi chuyển tenant:** Mỗi tenant trên Wazo (ví dụ chuyển từ `lancompany` sang tenant mới dải `10000–30000`) có một `SMARTCALL_WAZO_DIRECTORY_SOURCE_UUID` riêng. Khi đổi `SMARTCALL_WAZO_TENANT_UUID`, bắt buộc phải lấy và cập nhật lại `SMARTCALL_WAZO_DIRECTORY_SOURCE_UUID` tương ứng (nếu giữ UUID của tenant cũ, các API danh bạ sẽ báo `403`).

---

#### 2.10.2. Câu SQL chuẩn & Chi tiết từng phương thức PostgreSQL trong Backend

##### A. Hai câu truy vấn SQL cố định trong `backend/wazo_directory_db.py`

1. **`TENANT_DIRECTORY_SQL`** — Tải toàn bộ danh bạ hoạt động có máy lẻ của đúng một tenant (dùng cho `/api/directory/contacts` & `/api/directory/departments`):
   ```sql
   SELECT
       u.uuid AS user_uuid,
       u.firstname,
       u.lastname,
       u.email,
       u.description,
       e.exten
   FROM userfeatures u
   JOIN user_line ul ON u.id = ul.user_id
   JOIN linefeatures l ON ul.line_id = l.id AND l.commented = 0
   JOIN line_extension le ON l.id = le.line_id
   JOIN extensions e ON le.extension_id = e.id
       AND e.commented = 0
       AND BTRIM(e.exten) <> ''
   WHERE u.tenant_uuid = $1
       AND u.commented = 0
   ORDER BY u.id ASC;
   ```
   - **Ý nghĩa từng điều kiện:**
     - `INNER JOIN` qua 5 bảng theo quy tắc đã chốt **mỗi user có đúng 1 máy lẻ hoạt động**, loại bỏ user chưa có line/số hợp lệ.
     - `u.tenant_uuid = $1`: bind tham số UUID tenant đã đối chiếu với `X-Auth-Token`, chặn tuyệt đối việc đọc chéo sang tenant khác.
     - `u.commented = 0`, `l.commented = 0`, `e.commented = 0`, `BTRIM(e.exten) <> ''`: bỏ qua user/line/số máy lẻ đã khóa mềm hoặc rỗng trên Wazo.

2. **`TENANT_MEMBERS_SQL`** — Tra nhanh theo lô `UUID` trong đúng tenant (dùng cho nhánh `ids` của `/api/directory/members`):
   ```sql
   SELECT
       u.uuid AS user_uuid,
       u.firstname,
       u.lastname,
       u.email,
       u.description,
       e.exten
   FROM userfeatures u
   JOIN user_line ul ON u.id = ul.user_id
   JOIN linefeatures l ON ul.line_id = l.id AND l.commented = 0
   JOIN line_extension le ON l.id = le.line_id
   JOIN extensions e ON le.extension_id = e.id
       AND e.commented = 0
       AND BTRIM(e.exten) <> ''
   WHERE u.tenant_uuid = $1
       AND u.commented = 0
       AND u.uuid::text = ANY($2::text[])
   ORDER BY u.id ASC;
   ```
   - **`$2::text[]`:** Mảng các UUID đã khử trùng trong `fetch_tenant_members()`. Nhờ lọc thẳng trên PostgreSQL bằng `ANY($2::text[])`, API `/members` không cần tải toàn bộ danh bạ của tenant khi chỉ cần xem thông tin vài thành viên nhóm.

##### B. Bảng giải thích từng phương thức trong `wazo_directory_db.py`, `directory.py` và `main.py`

| Tên lớp / Phương thức | Tham số đầu vào | Giá trị trả về & Tác dụng cụ thể | Khi nào được gọi |
| --- | --- | --- | --- |
| `resolve_directory_rows(records, source_name)` *(hàm thuần trong `wazo_directory_db.py`)* | • `records`: danh sách dòng từ SQL.<br>• `source_name`: tên nguồn (mặc định `"wazo_user"`). | Trả `list[dict]` chuẩn hóa gồm `{id, uuid, firstname, lastname, email, description, number, department_state, source}`:<br>• `id` tạm gán bằng `user_uuid` (để sau đó Web tra lại `sourceEntryId` Dird thật trước khi bấm sao).<br>• `department_state` là `"confirmed"` nếu `description` có nội dung, `"empty"` nếu rỗng. | Tự động chạy sau mỗi lần thực thi `TENANT_DIRECTORY_SQL` hoặc `TENANT_MEMBERS_SQL`. |
| `WazoDirectoryDB.start()` & `close()` | Không có (dùng `self.settings`). | • `start()`: mở pool `asyncpg` kèm `default_transaction_read_only = on` và `statement_timeout`. **Nếu DB tắt lúc khởi động**, hàm chỉ ghi cảnh báo và **không ném lỗi** để app FastAPI vẫn lên, giúp `/api/health`, đăng nhập và gọi điện không bị chết theo.<br>• `close()`: đóng pool sạch sẽ khi tắt server. | Chạy trong `lifespan()` của [backend/main.py](../backend/main.py). `start()` chỉ chạy khi `SMARTCALL_DIRECTORY_SOURCE=postgres`. |
| `WazoDirectoryDB._acquire_pool()` & `_fetch_records(query, *args)` | • `query`: `TENANT_DIRECTORY_SQL` hoặc `TENANT_MEMBERS_SQL`.<br>• `*args`: `$1` (`tenant_uuid`), tùy chọn `$2` (`uuids`). | Kết nối lười nếu pool chưa mở (hoặc đã tự reset sau lỗi kết nối), ép timeout từ `wazo_pg_timeout_seconds` và chạy truy vấn tham số hóa. Mọi lỗi thiếu config / mất mạng / timeout / lỗi SQL đều đổi thành `DirectoryDatabaseUnavailable` → FastAPI trả **HTTP `503`**. | Mỗi khi đọc DB từ `fetch_tenant_directory()` hoặc `fetch_tenant_members()`. |
| `WazoDirectoryDB.pool_status()` | Không có. | Trả dict chẩn đoán `{directory_source, configured, connected, host, port, database, sslmode, pool_min, pool_max, timeout_seconds, last_error, pool_size?, idle_size?}` — **không chứa mật khẩu** và **tách khỏi `/api/health`**. | Dùng cho kiểm thử/chẩn đoán nội bộ backend khi cần soi trạng thái pool. |
| `WazoDirectoryDB.fetch_tenant_directory(tenant_uuid, source_name)` | • `tenant_uuid`: từ `settings.wazo_tenant_uuid` (sau khi `actor()` đã xác nhận token thuộc tenant đó).<br>• `source_name`: tên nguồn Dird đã phân giải. | Trả toàn bộ danh bạ hoạt động của tenant (`list[dict]`). Nếu `tenant_uuid` trống trả `[]`. | Khi `Directory._load_postgres_snapshot()` cần nạp hoặc làm mới snapshot nguồn nội bộ. |
| `WazoDirectoryDB.fetch_tenant_members(tenant_uuid, uuids, source_name)` | • `tenant_uuid`: UUID tenant.<br>• `uuids`: danh sách UUID cần tra (`ids` từ `/api/directory/members`).<br>• `source_name`: tên nguồn. | Khử trùng `uuids`; nếu danh sách rỗng **trả `[]` ngay mà không chạm DB**. Ngược lại chạy `TENANT_MEMBERS_SQL` và trả các user hợp lệ thuộc đúng tenant (UUID đã xóa hoặc ở tenant khác không được trả). | Khi `Directory.members()` nhận `ids` trên nguồn nội bộ ở chế độ `postgres`. |
| `Directory._resolve_source(sources, requested)` & `authorize_source(source, token, key)` | • `sources`: kết quả `/directories/default/sources`.<br>• `requested`: param `source` (hoặc `None`).<br>• `token`, `key`: token user & SHA-256 hash. | Trả `(resolved_uuid, resolved_name, is_internal, path)`. **Quy tắc then chốt:** nếu client bỏ `source`, ưu tiên chọn `wazo_directory_source_uuid` (hoặc nguồn đầu tiên nếu chưa cấu hình); `is_internal` chỉ `True` khi `source_id == wazo_directory_source_uuid`. Sau đó probe `GET .../contacts?limit=1&offset=0` lên Dird trước mọi lượt SQL/cache. | Đầu mỗi request vào `/api/directory/contacts`, `/departments`, `/members` (kể cả khi `term` quá ngắn ở `/contacts`). |
| `Directory._load_postgres_snapshot(...)` & `_attach_employee_ids(...)` | • `tenant_uuid`, `resolved_uuid`, `resolved_name`, `refresh`. | Khóa theo `scope = ("postgres", tenant_uuid, resolved_uuid, resolved_name)`, tái sử dụng cache trong `120s` (`SNAPSHOT_TTL`), giữ cooldown `30s` khi `refresh=true`, gán thêm `row["directory_source_uuid"] = resolved_uuid` và ghép `employee_id` từ SQLite `directory_employee_ids` **trước** khi lọc/xếp hạng/cắt trang. | Khi `Directory.contacts()` chạy ở chế độ `postgres`, `is_internal=True` và không thuộc nhánh `use_dird=True`. |
| `Directory.members(source, token, key, ids, entry_ids)` | • `source`: `str \| None`.<br>• `ids`: list UUID.<br>• `entry_ids`: list entry ID Dird. | • Chế độ `dird` hoặc nguồn ngoài: dùng Dird snapshot.<br>• Chế độ `postgres` + nguồn nội bộ: tra `ids` qua `fetch_tenant_members()`, còn `entry_ids` vẫn tra qua Dird; nếu trùng `uuid` thì giữ hồ sơ SQL mới nhất nhưng **bảo toàn `id` và `source` gốc của Dird** để Web ghép đúng mục Yêu thích thiếu UUID. | Endpoint `GET /api/directory/members`. |

---

#### 2.10.3. Cách App Android, Web và Postman gọi & tương tác (kèm ví dụ trực quan)

##### 1. Bên App Android (Java / Retrofit)
- **Không cần đổi endpoint hay tự mở kết nối DB:** App chỉ cần dùng đúng các endpoint HTTP `/api/directory/contacts`, `/api/directory/departments`, `/api/directory/members`.
- **Giải thích từng biến App cần truyền:**
  - `wazoToken` (`Header X-Auth-Token`): token lấy từ `/api/register` hoặc `/api/register/check-email`.
  - `sourceUuid` (`Query source`): **nên truyền `null`** cho `searchContactsByField`, `getContactsPage`, `getDepartments` và `getMembersByIds` (khi chỉ gửi `ids`) để backend tự chọn nhất quán nguồn nội bộ mặc định (`postgres` hoặc `dird`). **Chỉ truyền `sourceUuid`** khi App gửi `entry_ids` hoặc muốn ép đọc một nguồn Dird cụ thể.
  - `presence`: chỉ truyền `"online"` hoặc `"offline"` ở `getContactsPage` (khi cần lọc trạng thái thật — backend sẽ tự đi Dird + Chatd). Để `null` nếu muốn tra nhanh toàn bộ danh bạ qua PostgreSQL.
  - `refresh`: đặt `false` ở luồng thường để dùng cache 120s; chỉ đặt `true` khi người dùng chủ động kéo làm mới danh bạ (nếu gọi lại trước `30s`, `refreshState` trả `"cooldown"`).
- **Ví dụ Java trực quan phân biệt 3 tình huống kết quả thực tế (Thành công / Tenant rỗng / DB lỗi `503`):**
  ```java
  // 1) Tải danh sách bộ phận (bỏ source = null -> backend tự chọn nguồn PostgreSQL đã cấu hình)
  Response<DepartmentsResponse> deptRes = api.getDepartments(wazoToken, null, false).execute();
  if (deptRes.code() == 503) {
      // PostgreSQL đang gián đoạn -> hiện thông báo thử lại, KHÔNG lưu cache rỗng và vẫn giữ gọi điện/đăng nhập
      showRetryBanner("Hệ thống danh bạ đang tạm gián đoạn (503).");
  } else if (deptRes.isSuccessful() && deptRes.body() != null) {
      List<String> departments = deptRes.body().items; // Ví dụ ["A part", "AI Transformation Part(SDV)"]
      boolean hasUnassigned = deptRes.body().hasUnassigned;
      // Nếu hasUnassigned == true, App có thể thêm lựa chọn "Chưa có bộ phận" và gọi với department = "__unassigned__"
  }

  // 2) Tìm theo mã nhân viên 000007 hoặc bộ phận tiếng Hàn / gộp hoa thường
  Response<DirectoryContactsResponse> searchRes = api.searchContactsByField(
      wazoToken,
      "employee_id", // Hoặc "extension" (4-5 số), "name", "email", "department"
      "000007",
      "",
      null,          // Bỏ source -> backend dùng SMARTCALL_WAZO_DIRECTORY_SOURCE_UUID
      false
  ).execute();

  if (searchRes.isSuccessful() && searchRes.body() != null) {
      List<DirectoryContactItem> contacts = searchRes.body().items;
      if (contacts.isEmpty()) {
          // HTTP 200 items=[] -> tenant mới chưa có user hoặc không khớp từ khóa (khác với 503 ở trên)
      } else {
          DirectoryContactItem first = contacts.get(0);
          // Khi bật PostgreSQL, first.directorySourceUuid != null; first.number luôn là máy lẻ 1-1 mới nhất
      }
  }

  // 3) Nạp lại chi tiết nhóm gọi đã lưu chỉ bằng list UUID (không cần gọi GET /sources trước)
  Response<DirectoryContactsResponse> membersRes = api.getMembersByIds(
      wazoToken,
      null,
      Arrays.asList(memberUuidA, memberUuidB)
  ).execute();
  ```

##### 2. Bên Web Frontend ([contactService.js](../frontend/src/services/data/contactService.js), [contactMapper.js](../frontend/src/utils/contactMapper.js))
- **Luồng đọc thống nhất theo Backend (không còn phụ thuộc màn hình mở trước):**
  - `listPublishedContacts(...)` → gọi thẳng `GET /api/directory/contacts?term=...&department=...&field=...` (**không gọi `getDirectorySource()` trước**, không truyền `source` để không lệch nguồn với `/members`).
  - `listDepartments(...)` → gọi thẳng `GET /api/directory/departments` (không truyền `source`).
  - `getSavedGroupMembers(ids)` và `hydrateContactsByUuid(uuids)` → đều gọi `readPublishedMembers(ids, context)` gửi `GET /api/directory/members?ids=...` (chỉ truyền `source` khi `entryIds.length > 0` hoặc `loadFavoriteNumbers()` truyền sẵn `favoriteSource` để tra mục Yêu thích thiếu UUID).
- **Cơ chế đặc biệt cho nút bấm sao Yêu thích trên thẻ SQL (tránh dùng nhầm UUID làm ID Dird):**
  1. Thẻ trả về từ PostgreSQL mang `directory_source_uuid` (được `mapDirectoryContactItem()` map vào `contact.directorySourceUuid`).
  2. Khi người dùng bấm sao (`toggleFavorite()` → `setContactFavorite()`): vì `contact.directorySourceUuid` khác rỗng và chưa có `contact.dirdFavoriteEntry`, Web **gọi `_resolveVerifiedDirdFavoriteEntry()`** tới `/api/dird/0.1/backends/wazo/sources/{directorySourceUuid}/contacts?uuid={contact.uuid}&limit=2` **trước khi gửi bất kỳ lệnh `PUT`/`DELETE` nào**.
  3. Lấy được `{ id: member.sourceEntryId, source: member.source }` rồi mới gửi `PUT`/`DELETE /api/dird/0.1/directories/favorites/{source}/{id}`.
  4. `rememberDirectoryContacts()` giữ lại `directorySourceUuid`, `source` và `dirdFavoriteEntry` xuyên suốt cả khi gọi `getOrLookupContact()` (`/directories/lookup/default`) lẫn khi tìm kiếm/làm mới lại từ SQL trên cùng `directorySourceUuid` (nếu đổi sang nguồn khác thì tự xóa để xác minh lại).

##### 3. Ví dụ test trực quan trên Postman khi bật PostgreSQL

Chuẩn bị: trong `backend/.env` đặt `SMARTCALL_DIRECTORY_SOURCE=postgres` và `SMARTCALL_WAZO_DIRECTORY_SOURCE_UUID={{source_uuid}}`, rồi khởi động lại `uvicorn`.

| Kịch bản test trên Postman | Request gửi đi | Kết quả kỳ vọng để xác nhận chạy đúng |
| --- | --- | --- |
| **1. Tìm theo `field` qua SQL (bỏ `source`)** | `GET {{backend_base}}/api/directory/contacts?field=name&term=nguyen`<br>Header: `X-Auth-Token: {{wazo_user_token}}` | `200 OK`: `items[]` có `directory_source_uuid = "{{source_uuid}}"`, `refresh_state = "updated"` ở lần đầu và `"cached"` ở lần 2; `notice = ""`. |
| **2. Tìm bộ phận không giới hạn 50 & bộ phận trống** | `GET {{backend_base}}/api/directory/departments` → kiểm tra `has_unassigned`.<br>Thử `GET {{backend_base}}/api/directory/contacts?field=department&department=__unassigned__` | `/departments` gộp `A part` + `A Part`; nhánh `field=department` trả đủ cả bộ phận kể cả `> 50` người (`limited: false`). |
| **3. Tra thành viên nhóm bằng UUID không cần `source`** | `GET {{backend_base}}/api/directory/members?ids={{member_a}}&ids={{member_b}}` | `200 OK`: trả đủ 2 người thuộc tenant, bỏ qua nếu truyền UUID ngoài tenant hoặc đã xóa mềm; **không quét các trang Dird**. |
| **4. Kiểm tra ràng buộc `entry_ids` thiếu `source` và trộn `ids` + `entry_ids`** | • Gửi `GET .../members?entry_ids=314`<br>• Gửi `GET .../members?source={{source_uuid}}&ids={{member_a}}&entry_ids=314` | • Thiếu `source` trả **`422`** (`"Cần source khi tra entry_ids của Dird."`).<br>• Có `source` trả `200 OK`: gộp theo UUID, lấy hồ sơ mới từ SQL nhưng giữ `id` (`314`) và `source` gốc của Dird. |
| **5. Lọc `presence=online` dùng Dird/Chatd kể cả khi DB tắt** | Tạm ngắt mạng tới PostgreSQL (hoặc điền sai `SMARTCALL_WAZO_PG_PORT=15999` lúc test) rồi gọi:<br>`GET {{backend_base}}/api/directory/contacts?presence=online&limit=30&offset=0` | `200 OK`: vẫn lọc và trả kết quả bình thường từ Dird + Chatd (`total` & `offset` tính sau khi lọc trạng thái). |
| **6. Kiểm tra chịu lỗi `503` khi PostgreSQL gián đoạn** | Trong lúc DB không kết nối được:<br>• Gọi `GET {{backend_base}}/api/health`<br>• Gọi `GET {{backend_base}}/api/directory/contacts?refresh=true` (hoặc `/departments`, `/members?ids=...`) | • `/api/health` vẫn **`200 OK`** (`{"status": "ok"}`), các API `/api/auth/*`, `/api/call-groups` vẫn chạy.<br>• API cần SQL trả **`503 Service Unavailable`**: `{"detail": "Không kết nối được cơ sở dữ liệu danh bạ Wazo."}`. |

---

#### 2.10.4. Validate đang bật & Nếu BỎ HẾT Validate ở tầng PostgreSQL thì rủi ro gì?

| Validate đang khóa ở tầng SQL & Điều phối | Nếu bỏ qua validate này sẽ xảy ra hậu quả gì? |
| --- | --- |
| **1. Khóa `WHERE u.tenant_uuid = $1` (lấy từ `settings.wazo_tenant_uuid` đã đối chiếu với `actor`)** | Bảng `userfeatures` chứa chung mọi tenant trên server Wazo → nếu bỏ lọc hoặc nhận `tenant_uuid` từ client, một tài khoản ở tenant thử nghiệm có thể đọc toàn bộ danh bạ nhân viên của tenant chính công ty. |
| **2. Chỉ bật SQL khi `resolved_uuid == SMARTCALL_WAZO_DIRECTORY_SOURCE_UUID` + qua `authorize_source()`** | Một nguồn Dird phụ hoặc user bị thu hồi quyền đọc nguồn vẫn sẽ đọc thẳng cả bảng `userfeatures` của toàn tenant trong PostgreSQL (leo thang từ quyền 1 nguồn/bị thu hồi thành đọc cả tenant). |
| **3. Dùng truy vấn tham số hóa `$1`, `$2::text[]`** | Nếu ghép trực tiếp chuỗi query `term`/`ids` từ HTTP vào câu SQL sẽ tạo lỗ hổng SQL Injection đọc các bảng khác trong database `asterisk` (`auth_user`, `endpoint_sip`, `call_logd_*`, v.v.). |
| **4. Ép `commented = 0`, `BTRIM(e.exten) <> ''` và `INNER JOIN`** | Trả lẫn cả tài khoản đã xóa mềm/khóa, line đã vô hiệu hóa hoặc bản ghi thiếu máy lẻ làm người dùng gọi vào số chết/sai người. |
| **5. Tài khoản DB chỉ có `SELECT` + phiên pool `default_transaction_read_only = on` + `statement_timeout`** | Nếu dùng tài khoản có quyền ghi hoặc bỏ `read_only` + bỏ `timeout`, một truy vấn treo hoặc lỗi code ghi nhầm có thể làm khóa bảng Asterisk/Wazo thật và ảnh hưởng trực tiếp luồng tổng đài. |

---

## Phần 3. API nội bộ luồng Single ID OIDC cho Trình duyệt Web (`/api/auth/...` & IdP)

Các API này phục vụ luồng đăng nhập SSO doanh nghiệp trên trình duyệt Web (`LoginView` → `CallbackView`). Người test **App Android** dùng API `/api/register/check-email` → `/api/register` ở Phần 2; khi test phần Single ID trên Postman cần lấy `smartcall_session` và `csrf_token` từ trình duyệt trước.

### 3.1. Các API Single ID trên Backend SmartCall (`{{smartcall_origin}}/api/auth/...`)

Trường `profile.employee_id` chứa claim `employeeNumber` từ ID token đã xác minh. Trường để trống nếu IdP chưa cấp claim này.

| Method & URL | Mục đích & Nơi code gọi | Headers / Cookies & Cách lấy giá trị | Settings / Body / Kỳ vọng Postman |
| --- | --- | --- | --- |
| `GET {{smartcall_origin}}/api/auth/login` | Khởi tạo giao dịch OIDC Authorization Code & redirect trình duyệt sang IdP.<br>• Web: `LoginView` (`window.location.assign('/api/auth/login')`) | Không cần header/cookie. | **Settings Postman:** Tắt *Automatically follow redirects*.<br>**Response `302 Found`:** header `Location` trỏ về IdP (có `state`, `nonce`, `code_challenge`), `Set-Cookie: smartcall_oidc_state=<...>; HttpOnly; Path=/api/auth; Max-Age=300`. |
| `GET {{smartcall_origin}}/api/auth/callback` | Nhận `code` & `state` từ IdP sau khi user nhập tài khoản SSO, xác minh `id_token`, tạo cookie `smartcall_session` rồi `302` về `/callback`. | Cần cookie `smartcall_oidc_state` khớp đúng `state` trên URL. | **Test bảo mật Postman:** Gọi `?code=fake&state=fake` (thiếu cookie) → `400 STATE_INVALID`.<br>**Test luồng thật:** Thực hiện qua trình duyệt vì `code` OIDC chỉ dùng 1 lần. |
| `GET {{smartcall_origin}}/api/auth/user_info` | Trả về `profile` Single ID (7 trường), `csrf_token`, `wazo_user_uuid` đã liên kết và `expires_at`.<br>• Web: `CallbackView` gọi khi mount. | • **Headers:** `Accept: application/json`, `Cookie: smartcall_session={{smartcall_session}}` *(lấy từ DevTools `F12 → Application → Cookies` sau khi login SSO trên trình duyệt)*. | **Response `200 OK`:**<br>`{"profile": {"name", "email", "department", "employee_id", "subject", "firstname", "lastname"}, "csrf_token": "...", "wazo_user_uuid": "...", "expires_at": ...}`.<br>Copy `csrf_token` vào `{{csrf_token}}`. Thiếu/hết hạn cookie → `401 SESSION_EXPIRED`. |
| `GET {{smartcall_origin}}/api/auth/idp-logout/continue` | Tiêu thụ vé một lần (`GETDEL`) và redirect trình duyệt sang IdP để đăng xuất SSO. | • **Headers:** `Cookie: smartcall_logout=<ticket>` (lấy từ `Set-Cookie` của bước `POST /api/auth/idp-logout`). | **Settings Postman:** Tắt *Automatically follow redirects*.<br>**Response `302 Found`:** trỏ về `end_session_endpoint`. Bấm **Send** lần 2 với cùng ticket → `400 IDP_LOGOUT_EXPIRED`. |
| `POST {{smartcall_origin}}/api/auth/wazo-session` | Tìm/liên kết/tạo mới user Wazo từ `session["profile"]`, đồng bộ `description` và trả `token` Wazo.<br>• Web: `AuthService.completeSingleIdLogin()` | • **Headers:** `Origin: {{smartcall_origin}}`, `Content-Type: application/json`, `X-CSRF-Token: {{csrf_token}}`, `Cookie: smartcall_session={{smartcall_session}}`. | **Body (raw JSON):** `{"client_id": "postman-lab"}`<br>**Response `200 OK`:** trả `token`, `refresh_token`, `user_uuid`, `username`, `host`, `created`, `profile`. Khi bật `SMARTCALL_WAZO_SSO_AUTO_LINK_OLD_ISSUER` / `SMARTCALL_WAZO_SSO_RESET_PASSWORD` cho tenant cũ, tự chuyển issuer (`dev.idp` → `ssodev.idp`) và reset 1 lần nếu `401` (không reset `403`). |
| `POST {{smartcall_origin}}/api/auth/logout` | Xóa phiên `smartcall_session` khỏi Redis (không đăng xuất trên IdP). | • **Headers:** `Origin: {{smartcall_origin}}`, `X-CSRF-Token: {{csrf_token}}`, `Cookie: smartcall_session={{smartcall_session}}`. | **Body:** `none`<br>**Response `200 OK`:** `{"status": "logged_out"}`. Gọi lại `GET /api/auth/user_info` ngay sau đó → `401`. |
| `POST {{smartcall_origin}}/api/auth/idp-logout` | Xóa phiên `smartcall_session` và cấp vé 1 lần `smartcall_logout` dùng cho bước `/continue`.<br>• Web: `AuthService.logoutSingleId()` | • **Headers:** `Origin: {{smartcall_origin}}`, `X-CSRF-Token: {{csrf_token}}`, `Cookie: smartcall_session={{smartcall_session}}`. | **Body:** `none`<br>**Response `200 OK`:** `{"redirect_url": "/api/auth/idp-logout/continue"}` kèm `Set-Cookie: smartcall_logout=<ticket>`. |

- **Các chốt chặn bảo mật ở nhóm `/api/auth/*`:**
  - `POST` bắt buộc đủ 3 lớp: `Origin == SMARTCALL_PUBLIC_ORIGIN` (`403`), Cookie phiên hợp lệ trong Redis (`401`), và `X-CSRF-Token` khớp `session["csrf_token"]` (`403`).
  - `callback` ràng buộc `state` khớp cookie `smartcall_oidc_state` và tiêu thụ nguyên tử bằng `GETDEL` chống replay (`400`).
  - `user_info` tuyệt đối không trả `id_token`/`access_token` của IdP ra trình duyệt.

### 3.2. Các endpoint IdP OIDC mà Backend giao tiếp ([backend/oidc.py](../backend/oidc.py))

| Method & URL | Mục đích & Nơi code gọi | Cách test trên Postman |
| --- | --- | --- |
| `GET {{idp_discovery_url}}` (`{{idp_issuer}}/.well-known/openid-configuration`) | Lấy metadata URL xác thực, token, JWKS, logout (`OidcClient.metadata()`, cache 3600s). | Gửi trực tiếp `GET`, kiểm tra HTTP `200` và các URL HTTPS trả về. |
| `GET {{authorization_endpoint}}` | Trang đăng nhập SSO doanh nghiệp (backend `302` trình duyệt tới đây). | Kiểm tra gián tiếp qua `GET /api/auth/login` (tắt redirect) rồi soi query header `Location`. |
| `POST {{token_endpoint}}` | Đổi `authorization_code` + `code_verifier` PKCE lấy `id_token` và `access_token` (`OidcClient.exchange_code()`). | **Body (`x-www-form-urlencoded`):** `grant_type=authorization_code`, `code`, `redirect_uri={{smartcall_origin}}/api/auth/callback`, `client_id`, `client_secret`, `code_verifier`. |
| `GET {{jwks_uri}}` | Lấy bộ khóa công khai RSA kiểm tra chữ ký `id_token` (`OidcClient.signing_key(kid)`). | Gửi trực tiếp `GET`, kiểm tra JSON `{"keys": [...]}` chứa `kid`, `kty: "RSA"`. |
| `GET {{end_session_endpoint}}` | Đăng xuất phiên SSO trên IdP. | Test qua cặp `POST /api/auth/idp-logout` → `GET /api/auth/idp-logout/continue` rồi mở link trên trình duyệt. |
| `GET {{userinfo_endpoint}}` *(Khảo sát)* | App chưa gọi endpoint này; dùng để kiểm tra xem IdP có trả thêm trường nhân sự ngoài `id_token` không. | Header `Authorization: Bearer {{idp_access_token}}`, `Accept: application/json`. |

> **Mẹo kiểm tra trường dữ liệu IdP trả về không cần `token_endpoint`:** Bật `$env:SMARTCALL_IDP_LOG_CLAIM_SCHEMA = "true"` trước khi chạy `uvicorn`, đăng nhập thử Single ID trên trình duyệt rồi xem log `Single ID field schema` (chỉ in tên trường cấp 1 và kiểu dữ liệu, không lộ giá trị nhạy cảm).

---

## Phần 4. Bộ Postman Collection sẵn có & Thứ tự chạy kiểm thử liền mạch

### 4.1. Import Collection có sẵn trong repo

Mở Postman → **Import → Files** và chọn 2 file:
- [SmartCall_Open_Endpoints.postman_collection.json](postman/SmartCall_Open_Endpoints.postman_collection.json) (gồm sẵn mục `0. Health`, `1. Wrapper Admin & Register` gồm 16 request mẫu, `2. API SmartCall dùng User Token`)
- [SmartCall_Local.postman_environment.json](postman/SmartCall_Local.postman_environment.json)

### 4.2. Kịch bản chạy thử toàn luồng từ đầu đến cuối

1. **Test cổng Backend SmartCall (Phần 2):**
   - `GET /api/health` → `200 OK`.
   - `POST /api/register/check-email` với `{{test_email}}` → `exists: false`.
   - `POST /api/register` tạo `{{test_email}}` → nhận `{{wazo_user_token}}`, `user_uuid`, `extension`.
   - `POST /api/register/check-email` lại cùng email → xác nhận chuyển sang `exists: true, authenticated: true`.
   - `GET /api/avatar?id={{test_email}}&size=md` → xác nhận nhận được ảnh (`200`) hoặc `404 File not found` nếu nhân sự test chưa có ảnh (nhưng không lỗi `400`/`502`).
   - `POST /api/wrapper` (`GET /api/confd/1.1/users`, rồi `GET /users/{{target_user_uuid}}`, rồi `PUT` đổi `description`) → đối chiếu `description` đổi thành công nhưng không lộ `password`/`userfield`, và thử gọi `/api/auth/0.1/token` qua Wrapper để thấy chặn `403`.
2. **Test Danh bạ & Nhóm gọi (Phần 2 & Mục 2.10):**
   - `GET {{wazo_base}}/api/dird/0.1/directories/default/sources?backend=wazo` → lấy `{{source_uuid}}`, `{{source_name}}`.
   - `GET /api/directory/departments` và `GET /api/directory/contacts?limit=20&offset=0` (bỏ `source` để test nguồn mặc định `dird` hoặc `postgres`) → lấy `{{member_a}}`, `{{member_b}}`.
   - `GET /api/directory/members?ids={{member_a}}&ids={{member_b}}` (không cần `source`), rồi thử `GET /api/directory/members?entry_ids={{entry_id}}` (phải trả `422`) và `?source={{source_uuid}}&entry_ids={{entry_id}}` (trả `200`).
   - `POST /api/call-groups` tạo nhóm → `GET /api/call-groups` → `PUT /api/call-groups/{{group_id}}` → đổi sang token user B thử `PUT`/`DELETE` (phải bị `404`) → dùng token chủ nhóm để `DELETE`.
3. **Test Nghiệp vụ Wazo trực tiếp (Phần 1):**
   - `GET /api/confd/1.1/users/me/services/dnd` & `PUT` đổi thử rồi trả lại giá trị cũ.
   - `GET /api/chatd/1.0/users/presences?user_uuid={{member_a}},{{member_b}}`.
   - Mở 2 máy Web/App thực hiện cuộc gọi thật → gọi `GET /api/calld/1.0/users/me/calls` lấy `{{call_id}}` → thử `PUT .../record/start` và `.../stop` → cúp máy → gọi `GET /api/call-logd/1.0/users/me/cdr` lấy `{{cdr_id}}`, `{{recording_uuid}}` → tải audio bằng `GET .../media`.
4. **Test Single ID & Dọn dẹp cuối cùng (Phần 3):**
   - Đăng nhập Single ID trên trình duyệt → test `GET /api/auth/user_info` → `POST /api/auth/idp-logout` → `GET /api/auth/idp-logout/continue` → kiểm tra lại `GET /api/auth/user_info` phải trả `401`.
   - Nếu có xin `{{wazo_admin_token}}` thủ công khi test Confd, gọi `DELETE {{wazo_base}}/api/auth/0.1/token/{{wazo_admin_token}}` để dọn sạch token tạm.
