# Vận hành SmartCall trên server mới

Hướng dẫn này xử lý hai việc. Phần đầu xóa tài khoản trong tenant `lan-company` và dọn dữ liệu tài khoản còn dư trong schema SmartCall. Phần sau giúp xác định nguyên nhân trang Admin hoạt động lúc đầu, sau đó các tab cùng báo lỗi và dùng lại được sau khi F5.

## 1. Xóa toàn bộ tài khoản trong lan-company

Tenant, context và dải số vẫn có thể dùng sau khi dọn. Đặt lịch tạm ngừng cấp tài khoản mới vào `lan-company` trong lúc chạy để tránh Web hoặc App tạo lại tài khoản. Chuẩn bị bản sao lưu của database Wazo trước khi xóa. Các câu SQL dưới đây chạy trên database `asterisk` mà backend SmartCall của môi trường này đang kết nối. Nếu backend dùng schema khác `smartcall`, thay tên schema trong đoạn dọn DB ở bước 1.3. [Cấu hình site](../backend/config.py) · [Sao lưu PostgreSQL](https://www.postgresql.org/docs/current/app-pgdump.html)

### 1.1. Xóa theo lô qua phiên SmartCall Admin

Chạy câu sau trong DBeaver để lấy cả user chưa có máy lẻ hoặc đã bị tắt. Kết quả trả sẵn một mảng JSON `user_uuids` để dán vào mã chạy lô. Dùng UUID đọc từ database đang mở vì UUID của tenant trên server mới có thể khác server cũ.

```sql
SELECT
    t.uuid AS tenant_uuid,
    t.name AS tenant_name,
    COUNT(u.uuid) AS user_count,
    COALESCE(
        json_agg(u.uuid::text ORDER BY u.uuid) FILTER (WHERE u.uuid IS NOT NULL),
        '[]'::json
    ) AS user_uuids
FROM public.auth_tenant AS t
LEFT JOIN public.userfeatures AS u ON u.tenant_uuid::text = t.uuid::text
WHERE t.slug = 'lancompany'
GROUP BY t.uuid, t.name;
```

Nếu mảng là `[]`, chuyển thẳng sang bước 1.2. Nếu có tài khoản, mở trang `/admin`, đăng nhập bằng phiên quản trị có quyền xóa và mở **F12 → Console**. Dán `tenant_uuid` và mảng `user_uuids` vào hai biến đầu. Mã sẽ dùng cookie của phiên đang mở, đối chiếu UUID với site do backend trả về và hiển thị số tài khoản trước khi chạy. Kiểm tra lại site và số lượng rồi nhập `XOA <UUID tenant>` để bắt đầu. Tài khoản Wazo mà backend dùng để thực hiện thao tác quản trị cần nằm ngoài lô đang xóa, chẳng hạn thuộc tenant cha có quyền quản lý `lan-company`. [API SmartCall Admin](../backend/main.py) · [Luồng xóa theo site và UUID](../backend/wazo.py)

```javascript
// Dán UUID tenant lan-company và mảng user_uuid lấy trực tiếp từ SQL trước khi chạy.
const tenantUuid = '<UUID_LAN_COMPANY>'
const userUuids = []

/** Dùng phiên Admin hiện tại để xóa tuần tự đúng các UUID đã chốt trên một tenant. */
async function deleteLanCompanyUsers() {
  const uuidPattern = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i
  if (!uuidPattern.test(tenantUuid) || !userUuids.length || userUuids.some(uuid => !uuidPattern.test(uuid))) {
    throw new Error('Điền UUID tenant và mảng UUID từ kết quả SQL trước khi chạy.')
  }
  if (location.pathname.replace(/\/$/, '') !== '/admin') {
    throw new Error('Mở trang /admin của SmartCall trước khi chạy.')
  }
  const requestOptions = { credentials: 'same-origin', cache: 'no-store', redirect: 'error' }
  const [meResponse, sitesResponse] = await Promise.all([
    fetch('/api/admin/me', requestOptions),
    fetch('/api/admin/sites', requestOptions),
  ])
  if (!meResponse.ok || !sitesResponse.ok) throw new Error('Phiên Admin chưa có hiệu lực.')
  const [me, sites] = await Promise.all([meResponse.json(), sitesResponse.json()])
  const site = sites.items.find(item => item.tenant_uuid.toLowerCase() === tenantUuid.toLowerCase())
  if (!site || !me.authenticated || !me.csrf_token) {
    throw new Error('Không xác nhận được tenant trong cấu hình SmartCall hoặc thiếu phiên Admin.')
  }
  const uuids = [...new Set(userUuids.map(uuid => uuid.toLowerCase()))]
  const confirmation = 'XOA ' + tenantUuid
  if (prompt('Site ' + site.key + ', số tài khoản: ' + uuids.length + '\nGõ ' + confirmation + ' để xác nhận.') !== confirmation) return

  for (const [index, uuid] of uuids.entries()) {
    try {
      const response = await fetch('/api/admin/sites/' + encodeURIComponent(site.key) + '/users/' + uuid, {
        ...requestOptions,
        method: 'DELETE',
        headers: { Accept: 'application/json', 'X-CSRF-Token': me.csrf_token },
      })
      const body = await response.json()
      // Dừng nếu backend chưa xác nhận xóa đúng UUID và đúng site để có thể chạy lại danh sách còn lại.
      if (!response.ok || body.deleted !== true || body.uuid !== uuid || body.site !== site.key) {
        throw new Error('HTTP ' + response.status + ' ' + (body.detail?.code || body.code || '') + ' · ' + (response.headers.get('X-Request-ID') || ''))
      }
      console.info('Đã xóa ' + (index + 1) + '/' + uuids.length, uuid)
    } catch (error) {
      console.error('Dừng tại ' + uuid, error.message)
      console.info('Dãy UUID chưa có xác nhận, dùng khi cần thử lại:', JSON.stringify(uuids.slice(index)))
      return
    }
  }
  console.info('Backend đã xác nhận xóa ' + uuids.length + ' tài khoản trong site ' + site.key + '.')
}

void deleteLanCompanyUsers().catch(error => console.error(error.message))
```

Mỗi dòng **Đã xóa** tương ứng backend đã xác nhận đúng UUID và site. API xử lý user điện thoại, Auth Identity cùng UUID, line/SIP/máy lẻ liên quan và dữ liệu tài khoản SmartCall. Các lượt xóa chạy tuần tự vì backend giữ khóa cập nhật theo tenant. [Luồng thu hồi tài khoản](../backend/wazo.py) · [Dọn dữ liệu tài khoản trong SmartCall](../backend/store.py)

- Nếu mã dừng vì `WAZO_PROVISION_BUSY`, đợi thao tác tài khoản đang chạy xong rồi dùng mảng UUID chưa có xác nhận trong Console.
- Nếu gặp `SITE_CHANGE_BUSY`, kiểm tra yêu cầu chuyển site đang chạy hoặc đang dở của người đó trong Admin trước khi thử lại.
- Nếu gặp `502` khi Wazo đã xóa một phần, giữ UUID gốc và mã `X-Request-ID`. Backend có thể dùng dữ liệu dọn dở đã lưu để thử lại theo UUID gốc. Dùng mảng còn lại trong Console để tiếp tục sau khi xử lý nguyên nhân.
- Nếu Console báo không xác nhận được tenant, đối chiếu `GET /api/admin/sites` với UUID vừa lấy. Tài khoản thuộc tenant con chỉ bị đưa vào lô nếu UUID của tenant con được chọn riêng. [Kiểm tra quyền và tenant trước khi xóa](../backend/main.py) · [Khóa và dữ liệu dọn dở](../backend/wazo.py)

### 1.2. Dọn Auth Identity còn sót

Chạy câu sau sau khi lô SmartCall đã hoàn tất. Bảng `auth_user` có thể vẫn chứa Identity của người từng bị xóa tay khỏi danh sách user điện thoại.

```sql
SELECT uuid::text AS user_uuid, username
FROM public.auth_user
WHERE tenant_uuid::text = '<UUID_LAN_COMPANY>'
ORDER BY username;
```

Nếu kết quả rỗng, chuyển sang bước 1.3. Nếu còn dòng, dùng token **Wazo Auth** của tài khoản quản trị có quyền trên đúng tenant. Kiểm tra danh sách với request đọc này trước:

```http
GET {{wazo_url}}/api/auth/0.1/users?recurse=false&limit=100&offset=0
Wazo-Tenant: {{lan_tenant_uuid}}
X-Auth-Token: {{wazo_auth_token}}
```

Đọc các trang tiếp theo nếu cần. Chỉ lấy UUID thuộc `lan_tenant_uuid`. Export cột `user_uuid` từ câu SQL thành CSV, rồi dùng **Postman Collection Runner → Local** để gửi request dưới đây cho danh sách còn lại. Có thể thử trước một UUID. Wazo trả `204` khi xóa thành công. [API Wazo Auth](https://wazo-platform.org/documentation/api/authentication.html) · [Dùng CSV cục bộ trong Postman](https://learning.postman.com/docs/tests-and-scripts/running-collections/test-data/working-with-data-files/)

```http
DELETE {{wazo_url}}/api/auth/0.1/users/{{user_uuid}}
Wazo-Tenant: {{lan_tenant_uuid}}
X-Auth-Token: {{wazo_auth_token}}
```

Xác nhận lô SmartCall đã xử lý hết UUID và hai số đếm sau đều về `0`:

```sql
SELECT
    t.uuid AS tenant_uuid,
    (SELECT COUNT(*) FROM public.userfeatures AS u
     WHERE u.tenant_uuid::text = t.uuid::text) AS confd_users,
    (SELECT COUNT(*) FROM public.auth_user AS a
     WHERE a.tenant_uuid::text = t.uuid::text) AS auth_users
FROM public.auth_tenant AS t
WHERE t.slug = 'lancompany'
  AND t.uuid::text = '<UUID_LAN_COMPANY>';
```

Không có dòng trả về nghĩa là UUID nhập vào không khớp tenant trên DB đang mở. Mỗi số đếm lớn hơn `0` cho biết cần quay lại lô tương ứng.

### 1.3. Dọn phần dư trong các bảng SmartCall

Chạy đoạn dưới trên cùng database với tài khoản DB có quyền ghi vào schema SmartCall. Đoạn SQL xác nhận slug và UUID khớp `lancompany`, chặn thao tác khi Wazo vẫn còn tài khoản hoặc còn yêu cầu chuyển site dở đã xác định được từ mapping của tenant. Nó dọn các bảng lưu liên kết danh tính, mã nhân viên, nhóm đã lưu, site đang gắn và các yêu cầu đăng ký có liên kết còn sót. Cột `remaining_registration_requests` có thể gồm yêu cầu đăng ký chưa từng được gắn tài khoản. [Schema SmartCall](../backend/postgres_store.py) · [Quy tắc dọn dữ liệu của backend](../backend/store.py)

Thay `<UUID_LAN_COMPANY>` đúng một lần ở câu `set_config`. Trong **cùng một cửa sổ SQL Editor**, chạy nguyên khối, xem bảng kết quả rồi chạy riêng `COMMIT;` để lưu hoặc `ROLLBACK;` để hủy. Nếu một câu báo lỗi, chạy `ROLLBACK;` trước khi thử lại. [Giao dịch PostgreSQL](https://www.postgresql.org/docs/current/tutorial-transactions.html)

```sql
-- Chạy trên DB asterisk mà backend SmartCall đang dùng sau khi đã dọn Confd và Auth.
-- Dán UUID tenant lan-company ở đúng một chỗ. Nếu schema khác smartcall, đổi tên schema trước khi chạy.
-- Dùng một SQL Editor, chạy toàn bộ file để xem kết quả và chốt bằng COMMIT hoặc ROLLBACK trên cùng kết nối.
BEGIN;

SELECT set_config('smartcall.cleanup_tenant_uuid', '<UUID_LAN_COMPANY>', true);

DO $cleanup$
DECLARE
    target_tenant text := current_setting('smartcall.cleanup_tenant_uuid');
BEGIN
    -- Bắt buộc UUID khớp slug lancompany trên chính DB đang mở để tránh dọn nhầm tenant.
    IF NOT EXISTS (
        SELECT 1 FROM public.auth_tenant
        WHERE uuid::text = target_tenant AND slug = 'lancompany'
    ) THEN
        RAISE EXCEPTION 'UUID không khớp tenant lancompany trên DB hiện tại';
    END IF;

    -- Chỉ dọn phần dư SmartCall sau khi tổng đài đã hết cả user điện thoại lẫn Auth Identity.
    IF EXISTS (SELECT 1 FROM public.userfeatures WHERE tenant_uuid::text = target_tenant)
       OR EXISTS (SELECT 1 FROM public.auth_user WHERE tenant_uuid::text = target_tenant) THEN
        RAISE EXCEPTION 'Tenant còn tài khoản Wazo; cần hoàn tất lượt xóa qua API trước';
    END IF;

    -- Một yêu cầu chuyển site dở còn gắn với tài khoản tenant này cần được xử lý trước.
    IF EXISTS (
        SELECT 1
        FROM smartcall.site_change_requests AS request
        JOIN smartcall.user_site_assignments AS assignment
          ON assignment.identity = request.identity AND assignment.site_key = request.from_site
        WHERE assignment.tenant_uuid = target_tenant AND request.status = 'migration_partial'
    ) THEN
        RAISE EXCEPTION 'Còn yêu cầu chuyển site dở; xử lý trên Admin trước khi dọn mapping';
    END IF;
END;
$cleanup$;

-- Chỉ dọn phê duyệt còn liên kết với tài khoản cũ. Yêu cầu chưa có liên kết vẫn nằm trong hàng chờ.
DELETE FROM smartcall.sso_registration_requests AS registration
WHERE registration.tenant = current_setting('smartcall.cleanup_tenant_uuid')
  AND (
      EXISTS (
          SELECT 1 FROM smartcall.identities AS account
          WHERE account.tenant = registration.tenant AND account.identity = registration.identity
      )
      OR EXISTS (
          SELECT 1 FROM smartcall.user_site_assignments AS assignment
          WHERE assignment.tenant_uuid = registration.tenant AND assignment.user_uuid <> ''
            AND (assignment.identity = registration.identity OR assignment.email = registration.email)
      )
  );

-- Đóng đúng yêu cầu chuyển từ những tài khoản đang dọn và giữ lịch sử đã xử lý.
UPDATE smartcall.site_change_requests AS request
SET status = 'rejected', error_detail = '', updated_at = CURRENT_TIMESTAMP::text
WHERE request.status = 'pending'
  AND EXISTS (
      SELECT 1 FROM smartcall.user_site_assignments AS assignment
      WHERE assignment.tenant_uuid = current_setting('smartcall.cleanup_tenant_uuid')
        AND assignment.identity = request.identity AND assignment.site_key = request.from_site
  );

DELETE FROM smartcall.user_site_assignments
WHERE tenant_uuid = current_setting('smartcall.cleanup_tenant_uuid');

DELETE FROM smartcall.identities
WHERE tenant = current_setting('smartcall.cleanup_tenant_uuid');

DELETE FROM smartcall.directory_employee_ids
WHERE tenant = current_setting('smartcall.cleanup_tenant_uuid');

DELETE FROM smartcall.saved_call_groups
WHERE tenant = current_setting('smartcall.cleanup_tenant_uuid');

SELECT
    current_setting('smartcall.cleanup_tenant_uuid') AS tenant_uuid,
    (SELECT COUNT(*) FROM smartcall.identities WHERE tenant = current_setting('smartcall.cleanup_tenant_uuid')) AS identities,
    (SELECT COUNT(*) FROM smartcall.directory_employee_ids WHERE tenant = current_setting('smartcall.cleanup_tenant_uuid')) AS employee_ids,
    (SELECT COUNT(*) FROM smartcall.saved_call_groups WHERE tenant = current_setting('smartcall.cleanup_tenant_uuid')) AS saved_call_groups,
    (SELECT COUNT(*) FROM smartcall.user_site_assignments WHERE tenant_uuid = current_setting('smartcall.cleanup_tenant_uuid')) AS site_assignments,
    (SELECT COUNT(*) FROM smartcall.sso_registration_requests WHERE tenant = current_setting('smartcall.cleanup_tenant_uuid')) AS remaining_registration_requests;

-- Sau khi đối chiếu kết quả, chạy riêng COMMIT; để lưu hoặc ROLLBACK; để hủy.
```

## 2. Admin mất kết nối sau một lúc và F5 dùng lại được

Các tab Quản lý Admin, Sự cố, Phiên bản App, Chuyển site và Phê duyệt gọi những endpoint khác nhau, nhưng mỗi request đều đi qua cùng bước đọc phiên ở **Redis** rồi đọc lại vai trò và `grant_id` ở **PostgreSQL**. Nếu proxy mất đường tới FastAPI, Redis mất kết nối hoặc PostgreSQL lỗi, nhiều tab có thể cùng hiện thông báo dự phòng. F5 khởi tạo lại trang và gửi lại request. Nếu cookie còn hợp lệ, trang dùng phiên cũ. Nếu phiên đã hết hạn, mã `401 ADMIN_SINGLE_ID_REQUIRED` dẫn sang Single ID để lấy phiên mới. Hiện chưa có phản hồi HTTP của server mới vào đúng thời điểm lỗi, nên chưa chốt được tầng nào đang lỗi. [Luồng xác thực Admin và ánh xạ lỗi](../backend/main.py) · [Xử lý lỗi trên AdminView](../frontend/src/views/AdminView.vue)

Phiên Admin hiện mặc định **12 giờ** qua `SMARTCALL_ADMIN_SESSION_TTL=43200`. Thời hạn này dùng cho cookie, Redis và trường `expires_at` của phiên Admin. ID token Single ID được xác minh lúc callback và có thời hạn riêng. Nếu vừa vào Admin rồi vài phút đã lỗi, kiểm tra phản hồi và cấu hình thực tế của server trước khi thay TTL. [Cấu hình thời hạn phiên](../backend/config.py) · [Kiểm thử thời hạn phiên](refactor/VERIFICATION.md)

### 2.1. Lấy bằng chứng trước khi F5

1. Trong **F12 → Network**, bật **Preserve log**. Khi xuất hiện lỗi, giữ nguyên tab rồi bấm lại **Sự cố** hoặc **Phê duyệt** để có một request lỗi mới.
2. Với `GET /api/admin/incidents` hoặc `GET /api/admin/approvals`, ghi lại **thời điểm**, **Status**, mã `detail.code` nếu có và header phản hồi **X-Request-ID**. Với lỗi `(failed)`, ghi lại dòng `net::ERR_...`. Ghi thêm F5 có gọi `/api/admin/sso/login` hay chỉ tải lại dữ liệu bằng phiên hiện tại.
3. Trong Console của cùng trang Admin, có thể chạy đoạn đọc dưới đây ngay lúc lỗi. Nó in trạng thái ba endpoint cùng origin, mã lỗi và mã tra cứu. Payload phiên Admin có CSRF token nên đoạn này chỉ lấy các trường cần chẩn đoán.

```javascript
/** Đọc trạng thái một endpoint cùng origin để đối chiếu đường tới backend và phiên Admin. */
async function checkAdminEndpoint(path) {
  const startedAt = performance.now()
  try {
    const response = await fetch(path, {
      credentials: 'same-origin',
      cache: 'no-store',
      signal: AbortSignal.timeout(10000),
    })
    const contentType = response.headers.get('content-type') || ''
    const data = contentType.includes('application/json')
      ? await response.json().catch(() => null)
      : null
    return {
      path,
      status: response.status,
      code: data?.detail?.code || data?.code || '',
      requestId: response.headers.get('X-Request-ID') || '',
      contentType,
      redirected: response.redirected,
      durationMs: Math.round(performance.now() - startedAt),
    }
  } catch (error) {
    return {
      path,
      status: error.name,
      message: error.message,
      durationMs: Math.round(performance.now() - startedAt),
    }
  }
}

console.table(await Promise.all([
  '/api/health',
  '/api/admin/me',
  '/api/admin/incidents?page=1&days=7',
].map(checkAdminEndpoint)))
```

### 2.2. Đọc kết quả và tìm log của backend

| Kết quả lúc lỗi | Kiểm tra tiếp |
| --- | --- |
| `/api/health` fail hoặc trả `502`, `504` hay trang HTML | Kiểm tra proxy/Ingress và FastAPI phía sau. Endpoint `/api/health` chỉ xác nhận tiến trình FastAPI trả lời, nên dùng nó để tách lỗi đường truyền khỏi lỗi kho dữ liệu. Nếu F5 có kèm deploy hoặc pod restart, đối chiếu thời điểm đó. |
| `/api/admin/me` trả `401 ADMIN_SINGLE_ID_REQUIRED` | Kiểm tra cookie `smartcall_admin_session` của request có được gửi và còn hạn hay không. Nếu có nhiều instance backend sau cùng một URL, đối chiếu chúng dùng cùng Redis, database Redis và `SMARTCALL_REDIS_PREFIX`. |
| API trả `503 SESSION_STORE_UNAVAILABLE` | Tìm `[REDIS 503]`. Kiểm tra kết nối Redis từ môi trường của tiến trình backend, cấu hình `SMARTCALL_REDIS_URL` và thời điểm Redis restart. |
| API trả `503` với nội dung lỗi PostgreSQL hoặc log có `[PG-STORAGE 503]` | Kiểm tra kết nối PostgreSQL từ backend. Đối chiếu `SMARTCALL_WAZO_PG_HOST`, DB, schema và lỗi timeout hay ngắt kết nối đúng thời điểm. Backend hiện có thể trả `detail` dạng chuỗi cho lỗi này, vì vậy mã tra cứu và log quan trọng hơn câu báo trên màn hình. |
| API trả `403 ADMIN_ACCESS_DENIED` | Đối chiếu quyền Admin và `grant_id` trong đúng database đang phục vụ phiên. Trường hợp này khác lỗi mất kết nối và khác xác thực JWT của IdP. |
| `/api/admin/me` trả `200` nhưng một API dữ liệu lỗi | Phiên hợp lệ tại thời điểm kiểm tra. Theo mã tra cứu của endpoint dữ liệu để tìm lỗi truy vấn, timeout hoặc phản hồi từ proxy. |

Các nhánh `401`, `403`, Redis và PostgreSQL trong bảng dựa trên cách backend hiện xử lý trong [main.py](../backend/main.py). Việc frontend dùng thông báo dự phòng khi gặp lỗi HTTP hay lỗi mạng nằm trong [adminApi.js](../frontend/src/services/auth/adminApi.js) và [AdminView.vue](../frontend/src/views/AdminView.vue).

Nếu backend chạy trên Kubernetes, lọc log theo mã vừa lấy. Dùng namespace và pod **của SmartCall backend**:

```powershell
$smartcallNamespace = '<namespace>'
$smartcallBackendPod = '<smartcall-backend-pod>'
$smartcallRequestId = '<X-Request-ID>'
kubectl logs -n $smartcallNamespace $smartcallBackendPod --since=20m |
  Select-String -SimpleMatch -Pattern $smartcallRequestId, '[REDIS 503]', '[PG-STORAGE 503]'
```

Nếu có nhiều pod, kiểm tra các pod phục vụ cùng môi trường vào đúng mốc thời gian. Nếu request thất bại trước khi có phản hồi và không có mã tra cứu, đối chiếu log proxy và backend bằng **thời điểm, đường dẫn và HTTP status** nếu proxy ghi được.

## Kiểm chứng

Đoạn JavaScript chạy lô đã được kiểm tra với HTTP mô phỏng, gồm sai tenant, hủy ở bước xác nhận, lỗi giữa lô và xóa tuần tự thành công. SQL dọn phần dư đã chạy trên PostgreSQL WASM với dữ liệu mô phỏng, kiểm tra chặn sai tenant, chặn khi còn tài khoản Auth và xác nhận rollback. Hai ca backend dành cho thời hạn phiên Admin và HTTP `503` khi PostgreSQL gián đoạn đều đạt. Nguyên nhân trên server mới cần đối chiếu bằng phản hồi lấy trước khi F5.
