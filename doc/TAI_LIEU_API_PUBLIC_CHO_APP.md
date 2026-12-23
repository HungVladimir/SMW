# Tài liệu API Public SmartCall cho Android và Postman

Android dùng bốn API dưới `/api/v1`. Đặt `backend_base` thành HTTPS origin của SmartCall, không thêm `/api` ở cuối. Luồng Web và cổng quản trị có hướng dẫn riêng. [Vận hành đa site](HUONG_DAN_DA_SITE_V1_V3.md)

## 1. Bảng tổng hợp

| Method và đường dẫn | Xác thực | Mục đích |
| --- | --- | --- |
| `POST /api/v1/auth` | Payload AES-256-GCM do Android gửi | Đăng nhập, cấp mới hoặc chuyển site rồi mở phiên |
| `GET /api/v1/users` | `X-Auth-Token` | Danh bạ theo site, hỗ trợ phân trang |
| `GET /api/v1/search?keyword=...` | `X-Auth-Token` | Tìm trong nguồn danh bạ nội bộ của site hiện tại |
| `GET /api/v1/favorite/user` | `X-Auth-Token` | Yêu thích của chính chủ token |

Android và Postman gửi trực tiếp đến SmartCall. `host` trả từ API auth dùng cho SDK tổng đài. Giữ `extension` dưới dạng chuỗi vì nó là số máy lẻ. Khi backend trả lỗi, đọc cả mã HTTP và `detail`. Một số lỗi cũ của danh bạ trả `detail` dạng chuỗi.

<a id="hop-dong-api"></a>

## 2. Request và response

### 2.1. Đăng nhập bằng payload

```http
POST /api/v1/auth
Content-Type: application/json

{"payload":"<payload Base64 do Android cung cấp>"}
```

App chỉ gửi trường `payload`. Không cần `X-Auth-Token`, test key, cookie, trường `site` hay mật khẩu trong body HTTP. Dùng dữ liệu từ điện thoại đã được công ty cấp. Backend xác minh payload, tra package theo PostgreSQL và dùng email xác thực để tìm tài khoản.

| Trường trong payload đã giải mã | Lấy từ đâu |
| --- | --- |
| `email` | Email công ty của nhân viên, dùng để tra tài khoản |
| `package_name` | Package được hệ thống cấp cho điện thoại, khớp chính xác với bảng mapping |
| `first_name`, `last_name` | Theo hợp đồng launcher, `first_name` là họ và tên đệm, `last_name` là tên gọi. Backend lưu lần lượt vào `lastname` và `firstname`. |
| `client_id` | Định danh client của phiên SDK, 3–100 ký tự gồm chữ, số, `_` và `-` |
| `department_name` | Tên bộ phận từ launcher, tối đa 256 ký tự. Có thể gửi bằng tên `deptName`. Khi có cả hai trường, backend dùng `department_name`. |
| `iat`, `exp` | Unix timestamp nguyên theo giây. Tạo payload mới cho mỗi lần gọi. |

`user_name` và `department_code` có thể có trong payload của launcher. SmartCall dùng username thực tế của tổng đài với tài khoản đã tồn tại và suy ra username từ email khi cấp mới.

Backend khởi tạo bảng `smartcall.app_package_sites` với hai mapping `com.display.launchv1 → v1` và `com.display.launchv3 → v3`. `site_key` phải trỏ vào một site có trong `SMARTCALL_SITES_JSON`. Package demo dùng ở Postman cần mapping riêng trên tenant test nếu khác tên trên.

Khi tài khoản đang ở đúng site, backend cập nhật bộ phận sau khi xác thực tài khoản. Ví dụ tài khoản đang lưu `IT`, App gửi `"department_name": "QA"` trong payload trước khi mã hóa thì `department` và `description` đều trả `QA`. UUID và máy lẻ giữ nguyên. Nếu bỏ trống trường này, backend giữ bộ phận đã lưu. Khi tổng đài từ chối ghi bộ phận mới, API trả lỗi thay cho phản hồi đăng nhập thành công.

**Ví dụ HTTP 200 khi đăng nhập lại ở đúng site**

```json
{
  "created": false,
  "exists": true,
  "email": "an.nguyen@example.test",
  "authenticated": true,
  "reason": "",
  "token": "<wazo-user-token>",
  "refresh_token": "<wazo-refresh-token>",
  "host": "https://pbx.example.test:9443",
  "tenant_uuid": "11111111-1111-4111-8111-111111111111",
  "user_uuid": "22222222-2222-4222-8222-222222222222",
  "username": "an.nguyen",
  "sip_username": "an.nguyen_10003",
  "sip_password": "<sip-password>",
  "firstname": "An",
  "lastname": "Nguyễn Văn",
  "department": "QA",
  "description": "QA",
  "extension": "10003",
  "enabled": true,
  "site": "v1",
  "site_label": "V1",
  "extension_digits": 5
}
```

| Ca thành công | `created` | `exists` |
| --- | --- | --- |
| Email chưa có tài khoản, vừa cấp mới | `true` | `false` |
| Tài khoản ở đúng site, đăng nhập lại | `false` | `true` |
| Tài khoản ở site khác, vừa tạo tài khoản đích | `true` | `true` |

Phiên đăng nhập dùng được khi `authenticated` bằng `true` và `token` có giá trị. Site đích ngoài mapping bị từ chối. Nếu tài khoản nằm ở site nguồn đã cấu hình, Android chuyển tự động theo package đã cấp. Token của site nguồn bị thu hồi khi chuyển. Nếu bước cấp site đích lỗi, tạo payload mới để đăng nhập lại cùng package, backend tiếp tục bước dở dang. Tài khoản thuộc tenant ngoài danh sách cấu hình cần vận hành xử lý riêng.

| Trường dùng cho SIP | App sử dụng |
| --- | --- |
| `sip_username` và `sip_password` | Đọc nguyên văn từ response và truyền vào hàm đăng ký SIP. Backend đọc hai trường từ cấu hình hiệu lực của line chính thuộc user tại site đã xác thực. |
| `host` | Địa chỉ tổng đài của site hiện tại. App tham chiếu dùng WebSocket `/api/asterisk/ws` trên host này. Ví dụ `https://pbx.example.test:9443` tương ứng `wss://pbx.example.test:9443/api/asterisk/ws`. SIP domain trong App tham chiếu lấy phần hostname, `pbx.example.test` trong ví dụ. |
| `user_uuid` và `extension` | Dùng để nhận diện phiên và hiển thị máy lẻ. Client tham chiếu có thể gắn `userUuid` từ `user_uuid` vào URL WebSocket SIP. |

Khi có đủ hai trường SIP, App đăng ký bằng SIP `REGISTER` từ thiết bị. Chỉ bật nghe gọi khi SIP báo đã đăng ký. Nếu tổng đài thiếu cấu hình hoặc tạm lỗi khi đọc, hai trường SIP đều là `null`. App vẫn có thể vào danh bạ, giữ kênh thoại ở trạng thái chưa sẵn sàng và dùng luồng thử lại phù hợp. Giữ bí mật `sip_password`, `token` và `refresh_token` khi ghi log hoặc chia sẻ kết quả Postman.

Ở phía App, phản hồi SIP `401/407` đầu tiên có challenge hợp lệ có thể được trả lời trong cùng lượt đăng ký. Nếu yêu cầu đã mang xác thực vẫn bị từ chối, dừng lượt đăng ký và kiểm tra cấu hình SIP của site đang dùng trước khi mở lượt mới. Với mất kết nối tạm thời, giới hạn số lần thử và tăng khoảng chờ giữa các lần. Khi host hoặc tài khoản đổi sau khi chuyển site, dừng lượt thử của phiên cũ và dùng thông tin SIP của phiên mới.

| HTTP | Mã lỗi tiêu biểu | App xử lý |
| --- | --- | --- |
| 400 / 422 | `APP_PAYLOAD_INVALID` | Kiểm tra JSON và định dạng payload. |
| 401 | `APP_PAYLOAD_UNVERIFIED`, `APP_PAYLOAD_EXPIRED` | Lấy payload mới. Nếu tiếp tục lỗi, kiểm tra cấu hình giữa hai bên. |
| 403 | `APP_PACKAGE_FORBIDDEN`, `EMAIL_NOT_ALLOWED`, `WAZO_USER_UNAVAILABLE` | Hiện thông báo người dùng chưa được cấp quyền hoặc tài khoản bị khóa. |
| 409 | `WAZO_PROVISION_BUSY` | Nếu kho số đang bận, backend thử lấy khóa lần đầu ngay lập tức rồi thử lại tối đa 11 lần trong cùng request. Tổng thời gian chờ giữa các lượt là 15 giây, cộng thời gian Redis và Wazo xử lý. Nếu vẫn nhận `409`, App chờ ngắn rồi đăng nhập lại bằng payload mới từ Launcher vì payload cũ đã được dùng. |
| 409 | `APP_PAYLOAD_REPLAYED`, `APP_AUTH_BUSY`, `SITE_CHANGE_CONFLICT`, `WAZO_EMAIL_OTHER_TENANT` | Payload cũ không được dùng lại. Với xung đột site hoặc tenant, báo người vận hành. |
| 502 / 503 | Lỗi tổng đài, DB hoặc cấu hình xác thực | Cho phép thử lại bằng payload mới sau khi hệ thống sẵn sàng. |

### Thống kê hoạt động trên Android

SmartCall đếm mỗi lần `/api/v1/auth` cấp phiên thành công theo site và ngày Việt Nam. Backend ghi online từ sự kiện đường thoại của tổng đài. App tiếp tục gọi API đăng nhập và đăng ký SIP theo luồng trên.

### 2.2. Danh bạ

```http
GET /api/v1/users?limit=30&offset=0
X-Auth-Token: <token nhận từ auth>
```

`limit` mặc định 30, tối đa 50. Bắt đầu `offset=0`, tải trang tiếp khi `offset + count < total`. Có thể truyền `term`, `department`, `presence`, `source`, `refresh` hoặc `field`. Tra cứu bằng `field` trả `limited` thay cho tổng và offset.

Backend lấy site từ token và xác minh quyền đọc nguồn nội bộ của site. Mỗi lần tải danh bạ, backend truy vấn PostgreSQL mới. `refresh` vẫn được chấp nhận để tương thích và không cần gửi. Nếu truyền `source`, dùng UUID nguồn nội bộ của site hiện tại. Thiếu cấu hình nguồn nội bộ hoặc mất kết nối DB thì API trả `503`.

API lọc UUID của chủ token trước khi tính `total` và phân trang. Ví dụ site V3 chỉ có người đang đăng nhập thì `count` và `total` đều bằng `0`, `data` là `[]`. Khi thêm một người có máy lẻ hoạt động vào V3, lần gọi tiếp theo trả người đó. Kết quả trang danh bạ thông thường có `fetched_at` và `refresh_state: "updated"` sau khi đọc thành công. Tùy chọn `presence` kiểm tra thêm trạng thái qua tổng đài.

```json
{
  "status": "ok",
  "count": 1,
  "data": [
    {"uuid":"33333333-3333-4333-8333-333333333333","name":"Lê Văn Bình","number":"10004","department":"QA"}
  ],
  "total": 1,
  "offset": 0
}
```

### 2.3. Tìm kiếm

```http
GET /api/v1/search?keyword=10004
X-Auth-Token: <token nhận từ auth>
```

`keyword` dài 1–100 ký tự, lấy từ ô tìm kiếm và encode khi ghép URL. Backend xác minh token và quyền đọc nguồn nội bộ, rồi tìm trong PostgreSQL theo tenant của phiên.

- Tìm qua email cần khớp toàn bộ phần trước `@` hoặc toàn bộ địa chỉ, bỏ khoảng trắng đầu/cuối và không phân biệt hoa thường. Ví dụ `abc` và `abc@samsung.com` khớp `abc@samsung.com`. `ab` và `@samsung.com` không khớp qua email.
- Tên và bộ phận tìm theo một phần, có hoặc không có dấu tiếng Việt. `dung` và `Dũng` đều tìm được tên `Nguyễn Văn Dũng`. Máy lẻ cũng tìm theo một phần. UUID của chủ token luôn bị loại khỏi kết quả.

```json
{
  "status": "ok",
  "count": 1,
  "query": "10004",
  "data": [
    {"id":7,"uuid":"33333333-3333-4333-8333-333333333333","firstname":"Bình","lastname":"Lê Văn","number":"10004","department":"QA","source":"wazo_user"}
  ]
}
```

### 2.4. Yêu thích

```http
GET /api/v1/favorite/user
X-Auth-Token: <token nhận từ auth>
```

Không cần query hoặc body. `id` của một mục yêu thích là ID mục Dird trong `source`, còn `uuid` là mã tài khoản tổng đài. API đọc dấu sao từ tổng đài và có thể bổ sung thông tin từ danh bạ.

```json
{"status":"ok","count":1,"data":[{"id":"<dird-entry-id>","uuid":"33333333-3333-4333-8333-333333333333","source":"wazo_user","name":"Lê Văn Bình","number":"10004"}]}
```

Cả ba API đọc trả danh sách rỗng qua `data: []` khi không có kết quả.

<a id="postman"></a>

## 3. Test trên Postman

Import [collection SmartCall](postman/SmartCall_Open_Endpoints.postman_collection.json) và [environment](postman/SmartCall_Local.postman_environment.json), rồi chọn thư mục **Android v1**.

1. Đặt `backend_base` thành origin SmartCall và lấy payload **mới** cho tài khoản test từ bản Android hoặc launcher tương ứng.
2. Gửi `POST {{backend_base}}/api/v1/auth` với body raw JSON `{"payload":"{{mobile_payload}}"}`. Ở **Scripts → Post-response**, lưu token khi xác thực thành công.

   ```javascript
   const result = pm.response.json()
   if (pm.response.code === 200 && result.authenticated && result.token) {
     pm.environment.set('wazo_user_token', result.token)
   }
   ```

3. Gọi users, search và favorite với header `X-Auth-Token: {{wazo_user_token}}`. Kiểm tra cả ba đều có `data` và thuộc site vừa đăng nhập.
4. Gửi lại cùng payload để kiểm tra `409 APP_PAYLOAD_REPLAYED`. Thử bỏ token khỏi API danh bạ để kiểm tra `401`.
5. Để nghiệm thu chuyển site, dùng một tài khoản **test** đang ở V1 và payload mới được cấp cho V3. Kiểm tra login trả token V3, UUID mới, dấu sao theo tài khoản mới và token V1 cũ hết hiệu lực. Luồng này xóa tài khoản và dữ liệu SmartCall của site nguồn.
6. Để kiểm tra danh bạ mới, dùng token của người gọi V3 và gửi `GET /api/v1/users` trước và sau khi xóa một liên hệ test V3. Sau khi thay đổi đã được ghi vào PostgreSQL, liên hệ biến mất ở lần gọi kế tiếp dù bỏ `refresh`.
7. Để kiểm tra tìm email, dùng một liên hệ test có email khác với tên hiển thị. Ví dụ gọi `/api/v1/search?keyword=abc`, `/api/v1/search?keyword=ab` và `/api/v1/search?keyword=abc%40samsung.com` với liên hệ `abc@samsung.com`. Lượt đầu và lượt cuối tìm được liên hệ qua email. Lượt giữa chỉ có thể trả kết quả khớp tên, bộ phận hoặc máy lẻ.

### 3.1. Xử lý `502 Bad Gateway` hoặc `http proxy error: /api/v1/auth`

Trên **máy chạy Web/FastAPI**, thử gọi thẳng backend trước khi kiểm tra payload. Trong repo, Vite mặc định phục vụ Web ở cổng `8800` và chuyển `/api` đến `http://127.0.0.1:8801`. Nếu máy công ty dùng HTTPS ở cổng `6688`, đó là URL phía trước proxy. Vị trí FastAPI phải khớp với đích proxy trên máy đó.

1. Gửi `GET http://127.0.0.1:8801/api/health`. Nếu không kết nối được, kiểm tra terminal backend hoặc chạy từ thư mục gốc repo:

   ```powershell
   .\backend\.venv\Scripts\python.exe -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8801
   ```

2. Gửi `POST http://127.0.0.1:8801/api/v1/auth`, header `Content-Type: application/json` và body `{}`. Bản hiện tại trả `422 APP_PAYLOAD_INVALID`. Đây là cách xác nhận đã đến đúng route mà không gọi tổng đài hoặc dùng payload thật. Nếu trả `404`, kiểm tra phiên bản backend đang chạy và có khởi động lại sau khi pull hay chưa.
3. Lặp lại hai request qua URL HTTPS đã triển khai. Nếu gọi thẳng thành công mà URL HTTPS báo `502`, xem log proxy và đối chiếu host, port và giao thức của đích FastAPI. Nếu log ghi `ECONNREFUSED ::1:8801` trong khi FastAPI lắng nghe IPv4, dùng đích `http://127.0.0.1:8801` thay cho `localhost` và khởi động lại Vite.
4. Khi cả hai đường đều đã đến đúng route, thử lại bằng payload mới. `401 APP_PAYLOAD_EXPIRED` là lỗi thời hạn. `503 APP_AUTH_UNAVAILABLE` là thiếu hoặc sai khóa AES, hoặc chưa cấu hình site Android. Nếu FastAPI ghi nhận `POST /api/v1/auth` và trả JSON `502` có `detail.code` như `UPSTREAM_UNAVAILABLE` hoặc `WAZO_REQUEST_FAILED`, dùng dòng log FastAPI tương ứng để xác định lỗi kết nối, TLS hoặc bước tổng đài bị từ chối.

<a id="android-java"></a>

## 4. Ví dụ Android Java

Ví dụ dùng OkHttp. Chạy các lời gọi mạng trên luồng nền. `encodedPayload` là chuỗi mới từ luồng đăng nhập của App.

```java
MediaType jsonType = MediaType.get("application/json");
JSONObject body = new JSONObject().put("payload", encodedPayload);
Request login = new Request.Builder()
        .url(backendBase + "/api/v1/auth")
        .post(RequestBody.create(body.toString(), jsonType))
        .build();

String token;
try (Response response = client.newCall(login).execute()) {
    if (!response.isSuccessful() || response.body() == null) {
        throw new IOException("SmartCall HTTP " + response.code());
    }
    JSONObject session = new JSONObject(response.body().string());
    token = session.optString("token");
    if (!session.optBoolean("authenticated") || token.isEmpty()) {
        throw new IOException("Phiên SmartCall chưa hợp lệ");
    }
    // Dùng session.getString("host") cùng token, refresh_token để cấu hình SDK.
    // Dùng host của phiên cho SIP thay vì địa chỉ tổng đài cố định trong App tham chiếu.
    if (!session.isNull("sip_username") && !session.isNull("sip_password")) {
        String sipUsername = session.getString("sip_username");
        String sipPassword = session.getString("sip_password");
        // Truyền vào trình đăng ký SIP của App. Bật gọi sau khi REGISTER thành công.
    }
}

Request users = new Request.Builder()
        .url(backendBase + "/api/v1/users?limit=30&offset=0")
        .header("X-Auth-Token", token)
        .build();
try (Response response = client.newCall(users).execute()) {
    if (!response.isSuccessful() || response.body() == null) {
        throw new IOException("SmartCall HTTP " + response.code());
    }
    JSONArray contacts = new JSONObject(response.body().string()).getJSONArray("data");
    // Đưa contacts về giao diện đã đăng nhập.
}
```

Dùng cùng header cho `/api/v1/search` và `/api/v1/favorite/user`. Khi tạo URL search, thêm `keyword` bằng `HttpUrl.Builder.addQueryParameter()`. Nếu token hết hạn, thực hiện lại luồng đăng nhập hoặc refresh đúng theo SDK đang dùng.

### Đối chiếu Yêu thích trên Android khi gặp HTTP 409

Trong `ContactFragment`, nút **Thêm vào danh bạ** gọi `addFavoriteContact()` bằng `PUT`, còn nút bỏ gọi `removeFavoriteContact()` bằng `DELETE`. Cả hai gửi tới `host` của phiên tổng đài với đường dẫn `/api/dird/0.1/directories/favorites/{directory}/{contact}`. Dùng `source` làm `directory` và `source_entry_id` của chính nguồn đó làm `contact`. Nếu kết quả tìm kiếm chỉ có UUID người dùng hoặc ID PostgreSQL, tra bản ghi trong nguồn tổng đài để lấy đúng `source_entry_id` trước khi ghi.

Với cả hai thao tác, phản hồi `2xx` xác nhận đã ghi thành công. Nếu nhận `409`, đọc lại `GET /api/v1/favorite/user` đúng một lần qua `backendBase`, dùng cùng token và đối chiếu cặp `source` + `id`. Thêm cần thấy mục trong danh sách. Bỏ cần danh sách đọc thành công, có đủ thông tin đối chiếu và mục đã biến mất.

Ví dụ helper OkHttp dưới đây chạy trên luồng nền. Trong callback của `addFavoriteContact()` hoặc `removeFavoriteContact()`, chỉ gọi helper sau `409`, truyền `shouldBeFavorite` lần lượt là `true` hoặc `false`. Cập nhật dấu sao nếu helper trả `true` và phiên gọi API vẫn là phiên hiện tại. Nếu helper trả `false` hoặc ném lỗi mạng hay lỗi JSON thì giữ dấu sao và báo chưa xác nhận được thao tác.

```java
// Đọc một lượt để xác nhận trạng thái Yêu thích sau xung đột.
static boolean confirmFavoriteState(OkHttpClient client, String backendBase, String token,
        String source, String entryId, boolean shouldBeFavorite) throws IOException, JSONException {
    Request request = new Request.Builder()
            .url(backendBase + "/api/v1/favorite/user")
            .header("X-Auth-Token", token)
            .header("Cache-Control", "no-cache")
            .build();

    try (Response response = client.newCall(request).execute()) {
        if (!response.isSuccessful() || response.body() == null) return false;

        JSONArray favorites = new JSONObject(response.body().string()).getJSONArray("data");
        boolean allEntriesIdentified = true;
        for (int index = 0; index < favorites.length(); index++) {
            JSONObject item = favorites.getJSONObject(index);
            if (item.isNull("source") || item.isNull("id")) {
                allEntriesIdentified = false;
                continue;
            }
            String itemSource = item.getString("source");
            String itemId = item.getString("id");
            if (source.equals(itemSource) && entryId.equals(itemId)) return shouldBeFavorite;
            if (itemSource.isEmpty() || itemId.isEmpty()) allEntriesIdentified = false;
        }
        return !shouldBeFavorite && allEntriesIdentified;
    }
}
```

Khi kiểm thử, gửi lại cùng lệnh `PUT` với một mục đã có. Nếu nhận `409`, kiểm tra lượt đọc xác nhận chỉ chạy một lần và dấu sao vẫn bật. Với `DELETE 409`, giả lập hai lượt đọc, một có mục và một đã mất mục, để kiểm tra App chỉ tắt dấu sao ở lượt thứ hai.

## 5. Cấu hình backend

- `SMARTCALL_AUTH_AES_KEY_BASE64` nhận khóa 32 byte sau giải mã Base64. Lấy khóa từ kênh nội bộ được cấp quyền và nạp qua biến môi trường. Không đưa khóa mẫu vào Git.
- `SMARTCALL_AUTH_PAYLOAD_MAX_TTL_SECONDS` mặc định 60. Test payload có `exp - iat` lớn hơn giá trị này sẽ bị từ chối.
- Format hiện tại là Base64 của `nonce 12 byte || ciphertext || tag 16 byte`, AAD UTF-8 `smartcall:auth:v1`. Luôn tạo nonce mới cho mỗi payload. Redis chặn dùng lại nonce giữa các tiến trình trong thời gian payload còn hiệu lực.
- Luồng tin dữ liệu package do hệ thống công ty cấp. Bảo vệ quyền phát hành payload và khóa ở môi trường quản lý điện thoại, vì một payload hợp lệ có thể mở phiên và kích hoạt chuyển site.
- Route Web, Admin và proxy ảnh dùng chung tiếp tục có đường dẫn riêng. [Hướng dẫn đa site và vận hành](HUONG_DAN_DA_SITE_V1_V3.md)
