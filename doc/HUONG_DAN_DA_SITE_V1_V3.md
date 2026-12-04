# Hướng dẫn kiến trúc, luồng chạy và cấu hình đa khu vực V1 / V3

Hướng dẫn này dành cho người vận hành Web, Admin, tổng đài và cơ sở dữ liệu. Đội Android xem hợp đồng, mẫu Java và cách test Postman tại [Tài liệu API App, mục chuyển site](TAI_LIEU_API_PUBLIC_CHO_APP.md#chuyen-site-app).

Tài liệu này tổng hợp toàn bộ thay đổi sau đợt triển khai hỗ trợ **đa khu vực (multi-site: V1 / V3, máy lẻ 5 chữ số)** trên `Smart_Call_Web_Refactor` (nhánh `codex/refactor-architecture`), kèm hướng dẫn chỉnh `.env`, ví dụ JSON trực quan và bảng đối chiếu trạng thái toàn bộ API để bạn nghiệm thu trực tiếp.

---

## 1. Tổng quan thay đổi & Lý do thiết kế

### 1.1. Hai site V1 / V3 đang cấu hình

| Site key | Nhãn hiển thị | Tenant UUID trên Wazo | Context nội bộ | Dải máy lẻ (độ dài) | Nguồn Dird nội bộ (`auto_wazo_*`) |
| --- | --- | --- | --- | --- | --- |
| `v1` | **V1** | `5ec8898d-4f07-4ce1-a5ee-313bb6e6b820` | `ctx-v1-internal-b3c5eddd-298c-4168-ab34-c17c146990b6` | `10000`–`30000` (**5 số**) | `a3abac3b-2345-46f5-8597-ecc18e258b84` |
| `v3` | **V3** | `9162a1d7-53b2-46d4-b3d0-1ffe0a313e27` | `ctx-v3-internal-2ddfd3aa-e6b8-4a05-9717-265df2ddd70e` | `30001`–`60000` (**5 số**) | `e94c8d58-493c-4146-bff9-2f88eb333db5` |

### 1.2. Cấu trúc Database PostgreSQL (`schema smartcall`)
**Không tách 2 database hay nhân đôi bảng V1/V3.** Các bảng cũ (`identities`, `directory_employee_ids`, `sso_registration_requests`, `saved_call_groups`) đều đã có sẵn cột `tenant`. Hệ thống bổ sung thêm **2 bảng mới** trong [backend/postgres_store.py](../backend/postgres_store.py):

| Bảng mới | Khóa & Ràng buộc | Lưu gì & dùng để làm gì? |
| --- | --- | --- |
| `smartcall.user_site_assignments` | `identity` (PK), index `(tenant_uuid, email)`, `(site_key)` | Ghi nhận mỗi người dùng đang thuộc site nào (`site_key`, `tenant_uuid`, `user_uuid`, `status`: `'active'` hoặc `'pending_provision'`). |
| `smartcall.site_change_requests` | `id` (PK), partial unique index `(identity) WHERE status IN ('pending', 'migration_partial')` | Lưu yêu cầu chuyển site (`from_site` → `to_site`, `reason`, `status`: `'pending'` / `'approved'` / `'rejected'` / `'migration_partial'`, `error_detail`). Mỗi người chỉ có tối đa 1 yêu cầu đang mở. |

> [!IMPORTANT]
> **Vì sao khi duyệt chuyển site hệ thống XÓA user Wazo cũ ở site đi rồi TẠO MỚI ở site đến?**
> Trong Wazo PostgreSQL, `public.auth_email` (`auth_email_address_key`) và `public.auth_user` (`auth_user_username_key`) là **chỉ mục duy nhất toàn cục trên cả máy chủ Wazo (không tách theo `tenant_uuid`)**. Nếu chỉ khóa (`enabled = false`) mà giữ nguyên email/username ở `V1`, Wazo sẽ từ chối tạo tài khoản cùng email/username ở `V3` (`409 Conflict`). Vì vậy khi Admin duyệt `V1 → V3`, backend thu hồi phiên cũ + xóa user/line/SIP/extension cũ ở `V1` + dọn dữ liệu SmartCall ở tenant cũ rồi tạo user mới ở `V3`.

---

## 2. Chi tiết luồng hoạt động (Web, Admin & Chuyển site)

### 2.1. Luồng người dùng Web: Chọn site → Check TLS → Single ID → Vào gọi

```mermaid
flowchart TD
    A["Mở SmartCall (chưa đăng nhập)"] --> B["App.vue tải GET /api/sites"]
    B --> C{"Có từ 2 site trở lên?"}
    C -- Có --> D["Hiện SiteSelectorShell.vue: Chọn V1 hoặc V3"]
    C -- Không / lỗi 404 legacy --> E["Redirect thẳng /api/auth/login"]
    D --> F["Bấm Tiếp tục -> set authService.host = wazo_url của site"]
    F --> G["useCertificateTrust kiểm tra TLS tới Wazo"]
    G -- Chưa tin cậy --> H["Hiện nút Xác nhận chứng chỉ tổng đài + popup watcher"]
    H -- Đã tin cậy --> I["Chuyển sang /api/auth/login?site=v1 hoặc v3"]
    G -- Tin cậy sẵn --> I
    I --> J["Đăng nhập Single ID -> /api/auth/callback lưu selected_site vào Redis session"]
    J --> K["CallbackView.vue gọi POST /api/auth/wazo-session"]
    K --> L{"Backend kiểm tra user_site_assignments"}
    L -- "Chưa có site & chưa duyệt" --> M["403 WAZO_APPROVAL_REQUIRED -> Chờ Admin duyệt tại /admin"]
    L -- "Đúng site hoặc đã được duyệt" --> N["Cấp/đăng nhập Wazo đúng tenant -> Lưu siteKey/extensionDigits -> Vào /calls"]
    L -- "Đang thuộc site khác (vd V1 nhưng chọn V3)" --> O["409 SITE_CHANGE_REQUIRED -> Hiện 2 nút"]
    O --> P["Nút 1: Vào lại V1 ngay (không cần qua IdP lại)"]
    O --> Q["Nút 2: Nhập lý do & Gửi yêu cầu chuyển sang V3"]
```

**Ví dụ trực quan kịch bản 1 — Người mới đăng nhập lần đầu chọn `V3`:**
1. Mở Web → thấy màn hình chọn khu vực (**V1 — Máy lẻ 5 chữ số**, **V3 — Máy lẻ 5 chữ số**).
2. Chọn **V3** → bấm **Tiếp tục** → Web kiểm tra chứng chỉ TLS của `https://107.126.11.126:9443`. Nếu trình duyệt chưa tin cậy thì bấm **Xác nhận chứng chỉ tổng đài**, chấp nhận chứng chỉ, đóng popup là Web tự chuyển sang Single ID.
3. Đăng nhập Single ID xong → quay về `/callback` → backend nhận thấy tài khoản chưa có ở `v1` hay `v3` và chưa được duyệt → ghi vào `sso_registration_requests` gắn với `tenant_uuid` của **V3** (`9162a1d7-...`) và báo `403 WAZO_APPROVAL_REQUIRED`.
4. Admin mở `/admin` → tab **Phê duyệt** thấy thẻ yêu cầu gắn nhãn **`V3`** → bấm **Phê duyệt**.
5. Người dùng tải lại `/callback` (hoặc mở lại SmartCall chọn **V3**) → backend cấp tài khoản Wazo tại tenant `v3` với máy lẻ ngẫu nhiên trong dải `30001–60000`, lưu `user_site_assignments = v3` và vào `/calls`. Trên thanh tiêu đề góc trên hiện badge **`V3`**.

**Ví dụ trực quan kịch bản 2 — Đang thuộc `V1` nhưng bấm nhầm hoặc muốn chuyển sang `V3`:**
1. Người dùng mở Web ở máy khác (hoặc sau khi hết phiên), chọn **V3** và đăng nhập Single ID.
2. Backend đối chiếu `user_site_assignments` thấy đang thuộc `v1` → **KHÔNG** tạo tài khoản hay cấp token `v3`, trả về `409 SITE_CHANGE_REQUIRED` kèm `{ current_site: V1, requested_site: V3, pending_request: null }`.
3. Màn hình `/callback` hiện rõ: *"Tài khoản hiện đang thuộc **V1**. Để chuyển sang **V3**, cần quản trị viên phê duyệt."* kèm 2 nút:
   - **Vào lại V1**: đổi ngay về `v1` và gọi `POST /api/auth/wazo-session` với `{"site": "v1"}` để vào làm việc ngay ở `V1` mà **không phải đăng nhập lại IdP**.
   - **Gửi yêu cầu chuyển sang V3**: nhập lý do (tùy chọn, vd *"Chuyển bộ phận sang nhà máy V3"*) → gọi `POST /api/auth/site-change-request`. Trong lúc chờ Admin duyệt, người dùng vẫn bấm **Vào dùng V1** bình thường.

### 2.2. Luồng Admin duyệt chuyển site (`AdminView.vue` + `execute_site_change`)

Trang `/admin` có **3 tab**: **Tìm kiếm** (có bộ chọn `V1`/`V3`), **Phê duyệt** (lọc theo site + hiện nhãn site), và **Chuyển site** (nằm cạnh Phê duyệt, có badge đếm số yêu cầu đang chờ).

```mermaid
flowchart LR
    A["Admin bấm Phê duyệt chuyển (V1 -> V3)"] --> B["Khóa Redis identity & tenant đích V3"]
    B --> C["1. Thu hồi mọi session/token của user ở V1"]
    C --> D["2. Xóa user + line/SIP/extension cũ ở V1 (trả số về kho V1)"]
    D --> E["3. Xóa dữ liệu SmartCall ở tenant V1 (identities, employee_ids, call_groups, approvals)"]
    E --> F["4. Ghi trạng thái trung gian migration_partial + assignment V3 (pending_provision)"]
    F --> G["5. Đánh dấu sẵn duyệt ở V3 + Tạo user mới dải 30001..60000"]
    G -- Thành công --> H["Cập nhật assignment active + site_change_requests = approved"]
    G -- "Lỗi Wazo/hết số ở bước 5" --> I["Lưu error_detail -> UI Admin hiện nút Thử lại tạo tài khoản đích"]
```

- **Chống tạo trùng & phục hồi khi lỗi giữa chừng:** Nếu bước 1–3 ở `V1` đã xong nhưng bước 5 tạo acc ở `V3` gặp lỗi mạng hoặc Wazo từ chối, bản ghi giữ trạng thái `migration_partial`. Admin sửa xong nguyên nhân trên Wazo rồi bấm **Thử lại tạo tài khoản đích** (hoặc user tự đăng nhập lại vào `V3`), hệ thống đi thẳng bước 5 mà không xóa nhầm hay tạo trùng.

### 2.3. Cô lập dữ liệu & Logic đổi số 4/5 chữ số
- **Danh bạ & Nhóm gọi ([backend/directory.py](../backend/directory.py))**: `Directory.actor_with_site(x_auth_token)` xác minh `X-Auth-Token` với Wazo Auth và kiểm tra `tenant_uuid` của token phải khớp một site đang cấu hình. Mọi cache (`tenant_samples`, `samples`, `presence`, `refresh_after`, `user_refresh_after`) và bảng nhóm gọi `saved_call_groups` đều tách riêng theo `site.tenant_uuid` → người dùng `V1` chỉ nhìn thấy và lưu nhóm với người `V1`, không lẫn sang `V3`.
- **Độ dài máy lẻ (5 chữ số động theo site)**: [directorySearch.js](../frontend/src/utils/directorySearch.js) nhận `extensionDigits` từ phiên đăng nhập (`userSessionState.extensionDigits`) hoặc từ site đang chọn ở Admin (`AdminView.vue`), chỉ rơi về `VITE_DIRECTORY_EXTENSION_DIGITS` khi thiếu thông tin site. Nếu sau này bạn thêm một site thứ 3 dùng 4 số hoặc 5 số thì giao diện Web tự khớp mà không cần sửa code.

---

## 3. Hướng dẫn chỉnh sửa file `.env`

### 3.1. Phía Backend ([backend/.env](../backend/.env) & [backend/.env.example](../backend/.env.example))
Hiện tôi đã điền sẵn cấu hình `V1` và `V3` theo kết quả SQL của bạn vào cuối file [backend/.env](../backend/.env):

```dotenv
# Site mặc định khi client App bỏ trống trường site hoặc khi Web chưa nhận ?site=...
SMARTCALL_DEFAULT_SITE=v1

# Danh sách toàn bộ khu vực (hỗ trợ 2, 3+ site mà không cần sửa code)
SMARTCALL_SITES_JSON='[{"key":"v1","label":"V1","wazo_url":"https://107.126.11.126:9443","tenant_uuid":"5ec8898d-4f07-4ce1-a5ee-313bb6e6b820","context":"ctx-v1-internal-b3c5eddd-298c-4168-ab34-c17c146990b6","extension_min":10000,"extension_max":30000,"extension_digits":5,"template_labels":"global,webrtc","directory_source_uuid":"a3abac3b-2345-46f5-8597-ecc18e258b84","default_for_app":true},{"key":"v3","label":"V3","wazo_url":"https://107.126.11.126:9443","tenant_uuid":"9162a1d7-53b2-46d4-b3d0-1ffe0a313e27","context":"ctx-v3-internal-2ddfd3aa-e6b8-4a05-9717-265df2ddd70e","extension_min":30001,"extension_max":60000,"extension_digits":5,"template_labels":"global,webrtc","directory_source_uuid":"e94c8d58-493c-4146-bff9-2f88eb333db5","default_for_app":false}]'
```

**Giải thích từng trường trong `SMARTCALL_SITES_JSON` và những điểm cần lưu ý khi chạy thật:**
1. **`key` / `label`**: `key` viết thường (`v1`, `v3`, sau thêm `v4` chỉ cần nối thêm 1 object vào mảng JSON); `label` là chữ hiện trên Web và Admin (`V1`, `V3`).
2. **`wazo_url`**: hiện cả 2 site dùng chung `https://107.126.11.126:9443`. Nếu sau này tách ra 2 máy chủ Wazo riêng, chỉ cần sửa `wazo_url` của site tương ứng (Web và Backend tự dùng đúng host theo từng site).
3. **`extension_min` / `extension_max` / `extension_digits`**: đặt khớp `user_ranges` trong Wazo (`10000–30000` cho `v1`, `30001–60000` cho `v3`, đều `5` chữ số).
4. **`SMARTCALL_DIRECTORY_SOURCE`**:
   - Hiện [backend/.env](../backend/.env#L39) đang để `dird` (đọc danh bạ qua API Wazo Dird).
   - Khi muốn chuyển sang đọc thẳng PostgreSQL cho nhanh: đổi `SMARTCALL_DIRECTORY_SOURCE=postgres` (UUID nguồn `a3abac3b-...` và `e94c8d58-...` đã có sẵn trong `SMARTCALL_SITES_JSON`!).
5. **Lưu ý cực kỳ quan trọng về PostgreSQL & 2 cờ SSO trong [backend/.env](../backend/.env)**:
   - **Quyền ghi PostgreSQL (`SMARTCALL_WAZO_PG_USER`)**: Hiện đang là `wazo_readonly`. Nếu `wazo_readonly` chưa được cấp quyền `CREATE/INSERT/UPDATE/DELETE` trên schema `smartcall`, khi khởi động backend hoặc tạo bảng mới `user_site_assignments` / `site_change_requests` sẽ báo lỗi quyền ghi (`503`). Nhờ DB admin cấp quyền đọc-ghi schema `smartcall` cho user này (hoặc trỏ sang user có quyền ghi trên `smartcall`).
   - **2 cờ chuyển đổi SSO cũ (`SMARTCALL_WAZO_SSO_AUTO_LINK_OLD_ISSUER` và `SMARTCALL_WAZO_SSO_RESET_PASSWORD`)**: Trên `backend/.env` hiện đang là `true` (để chuyển mượt user cũ của tenant test). Với 2 tenant mới `v1`/`v3` sạch chưa có user cũ từ IdP cũ, bạn có thể để `false` (khuyến nghị an toàn hơn) hoặc giữ `true` nếu muốn tự reset khi sai mật khẩu thử nghiệm.
   - **Quay về chế độ 1 site cũ**: chỉ cần xóa/comment 2 dòng `SMARTCALL_DEFAULT_SITE` và `SMARTCALL_SITES_JSON`, backend tự đọc lại nhóm biến `SMARTCALL_WAZO_*` đơn lẻ phía trên.

### 3.2. Phía Frontend ([frontend/.env](../frontend/.env) & [frontend/.env.example](../frontend/.env.example))
- Trong [frontend/.env](../frontend/.env):
  ```dotenv
  VITE_WAZO_HOST=localhost:9443
  ```
- Trong [frontend/.env.example](../frontend/.env.example) đã đổi mặc định tham khảo thành `VITE_DIRECTORY_EXTENSION_DIGITS=5`.
- **Lưu ý:** Sau khi đăng nhập qua Single ID, Web **ưu tiên dùng `wazo_url` và `extension_digits` từ site vừa đăng nhập** (lưu ở `smartcall_wazo_host` và `smartcall_extension_digits` trong `localStorage`), nên `VITE_WAZO_HOST` ở `frontend/.env` chỉ đóng vai trò fallback lúc chưa từng chọn site nào. Nếu muốn chắc chắn fallback khi build là 5 số, bạn có thể thêm `VITE_DIRECTORY_EXTENSION_DIGITS=5` vào `frontend/.env` trước khi chạy `npm --prefix frontend run build`.

---

## 4. Kiểm tra toàn bộ API: Còn hoạt động không? Thay đổi gì?

### 4.1. Bảng tổng hợp trạng thái toàn bộ API

| Nhóm API | Endpoint | Trạng thái với code mới | Chi tiết thay đổi (nếu có) |
| --- | --- | --- | --- |
| **Hệ thống & Site** | `GET /api/health` | **Giữ nguyên** | Không đổi (`{"status": "ok"}`). |
| **Hệ thống & Site** | `GET /api/sites` | **Mới (Public)** | Trả danh sách site (`key`, `label`, `wazo_url`, `extension_digits`) và `default_site`. |
| **Ảnh đại diện** | `GET /api/avatar`, `GET /api/v1/avatar` | **Giữ nguyên** | Không đổi. |
| **App Đăng ký / Kiểm tra** | `GET /api/register/check-email`, `POST /api/register/check-email` | Khóa thử nghiệm | `site` là tùy chọn. Nếu tìm thấy tài khoản ở site khác site đã chọn, phản hồi `200` có `reason: "SITE_CHANGE_REQUIRED"` và `authenticated: false`. |
| **App Đăng ký / Login đa site** | `POST /api/v2/login`, `POST /api/v2/register` | Khóa thử nghiệm | Khi chọn sai site, login trả `200` với `reason: "SITE_CHANGE_REQUIRED"`, còn register trả `409 SITE_CHANGE_REQUIRED`. Đăng ký email mới mà bỏ `site` sẽ dùng site mặc định. |
| **App & Web Danh bạ** | `GET /api/user`, `GET /api/department`, `GET /api/department/user`, `GET /api/favorite/user`, `GET /api/directory/contacts`, `GET /api/directory/members`, `GET /api/directory/departments`, `GET /api/v2/users`, `GET /api/v2/search`, `GET /api/v2/favorite/user` | `X-Auth-Token` | Backend xác minh tenant từ token và giới hạn dữ liệu theo site của phiên. |
| **App & Web Nhóm gọi** | `GET / POST /api/call-groups`, `PUT / DELETE /api/call-groups/{group}` | **Hoạt động & Không đổi đầu vào** | Tự động lưu và lọc theo `site.tenant_uuid` suy ra từ `X-Auth-Token`. |
| **Web SSO** | `GET /api/auth/login`, `GET /api/auth/callback`, `GET /api/auth/user_info`, `POST /api/auth/wazo-session`, `POST /api/auth/logout` | **Hoạt động (có mở rộng)** | `login` nhận `?site=...` (tùy chọn); `user_info` trả thêm `selected_site`, `assigned_site`, `site`; `wazo-session` nhận `site` tùy chọn, trả thêm `site` hoặc `409 SITE_CHANGE_REQUIRED` nếu lệch site. |
| **Web Chuyển site** | `POST /api/auth/site-change-request` | **Mới (Web Session + CSRF)** | Tạo yêu cầu chuyển từ site hiện tại sang `to_site` kèm `reason`. |
| **App Chuyển site** | Nhóm `/api/v2/me/*` | `X-Auth-Token` | Đọc site hiện tại, gửi và theo dõi yêu cầu của chính chủ token. Admin duyệt ở cùng tab **Chuyển site**. [Hợp đồng API App](TAI_LIEU_API_PUBLIC_CHO_APP.md#chuyen-site-app) |
| **App phiên bản cũ** | Nhóm `/api/v1/*` | Theo từng API | Login, register, users, search và favorite dùng lại cấu hình tổng đài đơn `SMARTCALL_WAZO_*` theo hợp đồng Android v1. [Hợp đồng API v1](TAI_LIEU_API_V1_CHO_APP.md) |
| **Admin** | `GET /api/admin/sites`, `GET /api/admin/site-changes`, `POST /api/admin/site-changes/{id}/approve`, `POST /api/admin/site-changes/{id}/reject` | **Mới (Admin Session)** | Quản lý và duyệt chuyển site. |
| **Admin phê duyệt và danh bạ** | `GET /api/admin/approvals`, `POST /api/admin/approvals/approve`, `POST /api/admin/approvals/reject`, `GET /api/admin/directory/contacts`, `GET /api/admin/directory/departments` | Phiên Admin | Dùng `?site=` trên các route đọc để lọc/chọn site. Thẻ phê duyệt có `site_key` và `site_label`. |

---

### 4.2. Ví dụ JSON trực quan các API quan trọng

#### 1) Lấy danh sách site: `GET /api/sites`
- **Response `200 OK`:**
  ```json
  {
    "items": [
      {
        "key": "v1",
        "label": "V1",
        "wazo_url": "https://107.126.11.126:9443",
        "extension_digits": 5
      },
      {
        "key": "v3",
        "label": "V3",
        "wazo_url": "https://107.126.11.126:9443",
        "extension_digits": 5
      }
    ],
    "default_site": "v1"
  }
  ```

#### 2) Web gọi vào `V3` khi tài khoản đang thuộc `V1`: `POST /api/auth/wazo-session`
- **Request:**
  ```json
  {
    "client_id": "web_a1b2c3d4",
    "site": "v3"
  }
  ```
- **Response `409 Conflict`:**
  ```json
  {
    "detail": {
      "code": "SITE_CHANGE_REQUIRED",
      "message": "Tài khoản hiện thuộc V1. Bạn cần được phê duyệt để chuyển sang V3.",
      "current_site": {
        "key": "v1",
        "label": "V1",
        "wazo_url": "https://107.126.11.126:9443",
        "extension_digits": 5
      },
      "requested_site": {
        "key": "v3",
        "label": "V3",
        "wazo_url": "https://107.126.11.126:9443",
        "extension_digits": 5
      },
      "pending_request": null
    }
  }
  ```

#### 3) Người dùng bấm gửi yêu cầu chuyển site: `POST /api/auth/site-change-request`
- **Headers:** Cookie `smartcall_session`, `X-CSRF-Token: <csrf_token>`
- **Request:**
  ```json
  {
    "to_site": "v3",
    "reason": "Điều chuyển công tác sang khu vực V3"
  }
  ```
- **Response `200 OK`:**
  ```json
  {
    "created": true,
    "request": {
      "id": "8c5d9f3a-...",
      "email": "nhanvien@samsung.com",
      "from_site": "v1",
      "from_site_label": "V1",
      "to_site": "v3",
      "to_site_label": "V3",
      "reason": "Điều chuyển công tác sang khu vực V3",
      "status": "pending"
    }
  }
  ```

#### 4) App kiểm tra email không truyền `site` (tự dò site cho đội App): `POST /api/register/check-email`
- **Headers:** `X-SmartCall-Test-Key: <key>`
- **Request (tối giản như cũ, không truyền `site`):**
  ```json
  {
    "email": "nhanvien@samsung.com",
    "client_id": "smartcall-android"
  }
  ```
- **Response `200 OK` (nếu user đang ở V3):**
  ```json
  {
    "exists": true,
    "email": "nhanvien@samsung.com",
    "authenticated": true,
    "reason": "",
    "token": "<wazo_user_token_cua_v3>",
    "refresh_token": "<refresh_token>",
    "host": "https://107.126.11.126:9443",
    "tenant_uuid": "9162a1d7-53b2-46d4-b3d0-1ffe0a313e27",
    "site": "v3",
    "site_label": "V3",
    "extension_digits": 5,
    "user": {
      "user_uuid": "...",
      "username": "nhanvien",
      "extension": "34567"
    }
  }
  ```
- Sau khi có `token`, App gọi tiếp `GET /api/user`, `GET /api/department`, `GET /api/favorite/user`, `GET /api/call-groups` với `X-Auth-Token: <token>` **y hệt trước đây**, backend tự động trả đúng danh bạ và nhóm gọi của **V3**.

---

## 5. Lưu ý khi bạn test thực tế ngay sau khi pull về

1. **Tài khoản test đã từng tạo ở `lancompany` hoặc `sdvsmartca`**: Do `auth_email` / `auth_user` là duy nhất toàn cụm Wazo, nếu bạn dùng lại đúng email test cũ đã tồn tại ở `lancompany` để thử vào `v1`/`v3`, Wazo sẽ báo trùng (`WAZO_EMAIL_OTHER_TENANT`). Hãy xóa user test đó khỏi tenant cũ trên Wazo trước, hoặc dùng email test chưa từng tạo trên `lancompany`/`sdvsmartca`.
2. **Kiểm tra gọi chéo Wazo**: Sau khi có 1 máy ở `v1` (số `1xxxx`) và 1 máy ở `v3` (số `3xxxx`), thử bấm bàn phím gọi tay từ `1xxxx` → `3xxxx` để xác nhận tổng đài Wazo chặn gọi chéo giữa 2 context nội bộ.
3. **Kiểm tra xóa user trên Wazo khi duyệt chuyển site**: Thử duyệt `V1 → V3`, kiểm tra trên Wazo DB/Admin xem máy lẻ cũ ở `V1` đã được giải phóng chưa, rồi thử xin chuyển ngược `V3 → V1`.

---

## 6. Hướng dẫn đổi sang test trên các Tenant khác (Cần sửa gì & ở đâu?)

Khi bạn muốn test sang một hoặc nhiều tenant khác (ví dụ quay lại test `lancompany`/`sdvsmartca`, thay `v1`/`v3` bằng tenant mới, hoặc thêm tenant thứ 3 như `v2`), **bạn không cần sửa bất kỳ dòng code Python hay Vue nào** — chỉ cần lấy thông số từ DB Wazo và chỉnh file cấu hình theo đúng 4 bước dưới đây.

### Bước 1: Lấy 6 thông số của tenant muốn test từ PostgreSQL Wazo (`asterisk`)

Chạy 2 câu SQL sau trong DBeaver/psql để lấy đủ thông số cho tenant đích:

```sql
-- A. Lấy tenant_uuid, context_name và dải số (ext_min..ext_max)
SELECT
    t.uuid AS tenant_uuid,
    t.slug AS tenant_slug,
    c.name AS context_name,
    cn.numberbeg AS ext_min,
    cn.numberend AS ext_max
FROM tenant t
JOIN context c ON c.tenant_uuid = t.uuid AND c.commented = 0 AND c.contexttype = 'internal'
JOIN contextnumbers cn ON cn.context = c.name AND cn.type = 'user'
ORDER BY t.slug, c.name;

-- B. Lấy directory_source_uuid (chỉ bắt buộc nếu dùng SMARTCALL_DIRECTORY_SOURCE=postgres)
--    và kiểm tra chắc chắn tenant đó đã có sẵn 2 SIP template 'global' + 'webrtc'
SELECT ds.tenant_uuid, ds.uuid AS directory_source_uuid, ds.name AS source_name
FROM dird_source ds
WHERE ds.backend = 'wazo'
ORDER BY ds.name;

SELECT st.tenant_uuid, st.label AS template_label, st.name
FROM endpoint_sip st
WHERE st.template = TRUE AND st.label IN ('global', 'webrtc')
ORDER BY st.tenant_uuid, st.label;
```

### Bước 2: Chỉnh file [backend/.env](../backend/.env) theo đúng kịch bản test

#### Kịch bản A — Test **nhiều tenant cùng lúc** (thay tenant khác vào `v1`/`v3` hoặc thêm site mới `v2`)
Sửa biến **`SMARTCALL_SITES_JSON`** (và **`SMARTCALL_DEFAULT_SITE`**) ở cuối file [backend/.env](../backend/.env):

| Trường trong mỗi object JSON | Đổi thành gì? | Ví dụ (test `lancompany` 4 số + `sdvsmartca` 5 số) |
| --- | --- | --- |
| `key` | Tên mã viết thường (a-z, 0-9, `-`, `_`) | `"v1"`, `"v3"`, `"v2"` |
| `label` | Tên hiển thị trên Web & Admin | `"LAN Company"`, `"SDV SmartCall"` |
| `wazo_url` | URL tổng đài Wazo chứa tenant đó | `"https://107.126.11.126:9443"` |
| `tenant_uuid` | `tenant_uuid` từ Query A | `"0e9ab2d3-5a36-4c35-b1de-91e06ddde771"` |
| `context` | `context_name` từ Query A | `"ctx-lancompany-internal-45609ff7-078d-4513-ba32-2f89e8cf7bf5"` |
| `extension_min` / `extension_max` | `ext_min` / `ext_max` từ Query A | `1000` / `1999` (hoặc `10000` / `30000`) |
| `extension_digits` | `4` (dải 4 số) hoặc `5` (dải 5 số) | `4` hoặc `5` |
| `template_labels` | Thường giữ `"global,webrtc"` (khớp Query B) | `"global,webrtc"` |
| `directory_source_uuid` | `directory_source_uuid` từ Query B (hoặc `""` nếu để chế độ `dird`) | UUID nguồn `auto_wazo_*` của tenant đó |
| `default_for_app` | `true` cho 1 site mặc định nếu App bỏ trống `site` | `true` / `false` |

**Ví dụ mẫu 1 — Thêm tenant thứ 3 (`v2`, dải `60001–80000`, 5 số) chạy song song với `v1` & `v3`:**
Chỉ cần chèn thêm 1 phần tử vào mảng `SMARTCALL_SITES_JSON` trong [backend/.env](../backend/.env):
```dotenv
SMARTCALL_SITES_JSON='[{"key":"v1",...},{"key":"v3",...},{"key":"v2","label":"V2","wazo_url":"https://107.126.11.126:9443","tenant_uuid":"<UUID_V2>","context":"<CONTEXT_V2>","extension_min":60001,"extension_max":80000,"extension_digits":5,"template_labels":"global,webrtc","directory_source_uuid":"<SOURCE_UUID_V2>","default_for_app":false}]'
```

**Ví dụ mẫu 2 — Muốn test tạm lại cặp tenant cũ `lancompany` (4 số) & `sdvsmartca` (5 số):**
Đổi `SMARTCALL_SITES_JSON` thành 2 object ứng với `lancompany` (`extension_digits: 4`, `1000–1999`) và `sdvsmartca` (`extension_digits: 5`, `10000–30000`). Web sẽ tự kiểm tra **4 số** khi vào `lancompany` và **5 số** khi vào `sdvsmartca` mà **không cần build lại Frontend**.

#### Kịch bản B — Test **chỉ 1 tenant duy nhất** (tắt màn hình chọn site, quay về luồng vào thẳng SSO)
1. Xóa hoặc comment (`#`) 2 dòng `SMARTCALL_DEFAULT_SITE` và `SMARTCALL_SITES_JSON` trong [backend/.env](../backend/.env).
2. Sửa lại 5 biến đơn site ngay trong [backend/.env](../backend/.env):
   - `SMARTCALL_WAZO_TENANT_UUID=<tenant_uuid muốn test>`
   - `SMARTCALL_WAZO_CONTEXT=<context_name của tenant đó>`
   - `SMARTCALL_WAZO_EXTENSION_MIN=<số đầu>` (vd `1000` hoặc `10000`)
   - `SMARTCALL_WAZO_EXTENSION_MAX=<số cuối>` (vd `1999` hoặc `30000`)
   - `SMARTCALL_WAZO_DIRECTORY_SOURCE_UUID=<UUID nguồn Dird nếu dùng postgres, hoặc để trống nếu dùng dird>`
   - *(Nếu đổi sang máy chủ Wazo khác)*: sửa thêm `SMARTCALL_WAZO_URL`, `SMARTCALL_WAZO_ADMIN_USERNAME`, `SMARTCALL_WAZO_ADMIN_PASSWORD`.

### Bước 3: Phía Frontend ([frontend/.env](../frontend/.env)) — có cần sửa không?
- **Khi chạy Web qua cùng backend ở Bước 2 (Kịch bản A):** **KHÔNG cần sửa `frontend/.env` hay build lại**. Web tự lấy danh sách site, `wazo_url` và `extension_digits` (`4` hoặc `5`) trực tiếp từ `/api/sites` và `/api/auth/wazo-session`.
- **Chỉ sửa [frontend/.env](../frontend/.env) rồi chạy `npm --prefix frontend run build` khi:**
  - Chạy Kịch bản B (1 tenant 4 số hoặc 5 số) và muốn đồng bộ giá trị dự phòng `VITE_DIRECTORY_EXTENSION_DIGITS=4` (hoặc `5`), hoặc
  - Đổi fallback `VITE_WAZO_HOST` lúc chưa gọi qua backend.

### Bước 4: 3 việc bắt buộc làm để test không bị dính cache/dữ liệu tenant cũ
1. **Khởi động lại backend (`uvicorn`)** sau mỗi lần sửa [backend/.env](../backend/.env) để `Settings` nạp cấu hình mới.
2. **Xóa phiên trình duyệt cũ (hoặc mở tab Ẩn danh)**: nếu trước đó trình duyệt đã đăng nhập tenant cũ, xóa `localStorage` (`smartcall_wazo_token`, `smartcall_wazo_refreshToken`, `smartcall_user_uuid`, `smartcall_wazo_host`, `smartcall_site_key`, `smartcall_logged_in`) để tránh gửi token của tenant cũ sang tenant mới.
3. **Dọn bảng `smartcall` nếu giữ nguyên tên key site nhưng trỏ sang `tenant_uuid` khác**: nếu tài khoản Single ID của bạn từng đăng nhập với `key="v1"` ở `tenant_uuid` A, sau đó bạn đổi `key="v1"` sang `tenant_uuid` B trong `.env` để test lại, cần xóa dòng test cũ của user đó trong `smartcall.user_site_assignments` (và `smartcall.identities` / `smartcall.sso_registration_requests` nếu muốn test lại từ bước chờ Admin duyệt).
   - Đồng thời lưu ý **Wazo Auth kiểm tra trùng `email` và `username` toàn cục** giữa các tenant: không dùng lại email đang còn tồn tại trên tenant khác nếu chưa xóa user đó trên Wazo.
